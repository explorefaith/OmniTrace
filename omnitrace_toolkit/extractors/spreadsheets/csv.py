"""CSV / TSV delimited data extraction."""

from __future__ import annotations

import csv
import io
from typing import Any

from omnitrace_toolkit.core.utils import extract_entities, truncate_text
from omnitrace_toolkit.extractors.base import BaseExtractor, ExtractionContext, ModuleResult
from omnitrace_toolkit.extractors.documents.txt import decode_text_bytes


def detect_csv_delimiter(sample: str, ext_kind: str = "csv") -> str:
    if ext_kind == "tsv":
        return "\t"
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        return dialect.delimiter
    except csv.Error:
        # Fall back to the delimiter with the most consistent occurrence.
        first_line = next((line for line in sample.splitlines() if line.strip()), "")
        counts = {d: first_line.count(d) for d in (",", ";", "\t", "|")}
        best = max(counts, key=counts.get)
        return best if counts[best] > 0 else ","


class CsvExtractor(BaseExtractor):
    name = "csv"
    display_name = "CSV / TSV Data"
    category = "spreadsheet"
    provenance = "embedded"
    description = "Delimited text structure, headers, data rows, encoding and field statistics."
    steps = ("csv", "tsv", "spreadsheet", "text", "tables", "metadata")

    def extract(self, context: ExtractionContext) -> ModuleResult:
        result = self._result(provenance="embedded")
        raw = context.path.read_bytes()
        max_bytes = int(context.option("max_file_size_mb", 512) or 512) * 1024 * 1024
        if len(raw) > max_bytes:
            raw = raw[:max_bytes]
            result.warn(f"CSV file truncated to {max_bytes} bytes for analysis.")
        sample_bytes = raw[:65536]
        _, encoding, lossy = decode_text_bytes(sample_bytes)
        # Prefer UTF-8 if the sample decodes cleanly; decode full buffer for consistent field values.
        if encoding == "utf-8-sig":
            full_text = raw.decode("utf-8-sig", errors="replace")
        else:
            try:
                full_text = raw.decode("utf-8")
                encoding = "utf-8"
                lossy = False
            except UnicodeDecodeError:
                full_text = raw.decode(encoding, errors="replace")
        if lossy:
            result.warn(f"CSV was not valid UTF-8; decoded using {encoding}. Encoding-related value corruption is possible.")
        if "\x00" in full_text[:4096] and encoding not in {"utf-16", "utf-32"}:
            raise RuntimeError("File contains NUL bytes; not a readable delimited text file.")

        delimiter = detect_csv_delimiter(full_text[:65536], context.file_type.kind)
        reader = csv.reader(io.StringIO(full_text, newline=""), delimiter=delimiter)
        max_total_rows = int(context.option("csv_max_rows", 500_000) or 500_000)
        max_preview_rows = context.max_table_rows
        max_preview_cols = int(context.option("spreadsheet_max_columns", 100) or 100)
        all_rows_preview: list[list[str]] = []
        total_rows = 0
        max_columns = 0
        ragged_rows = 0
        empty_rows = 0
        previous_width: int | None = None
        for row in reader:
            total_rows += 1
            width = len(row)
            max_columns = max(max_columns, width)
            if width == 0 or not any(cell.strip() for cell in row):
                empty_rows += 1
            if previous_width is not None and width != previous_width:
                ragged_rows += 1
            previous_width = width
            if len(all_rows_preview) < max_preview_rows:
                trimmed = row[:max_preview_cols]
                if width > max_preview_cols:
                    trimmed = trimmed + [f"... ({width - max_preview_cols} more columns)"]
                all_rows_preview.append(trimmed)
            if total_rows >= max_total_rows:
                result.warn(f"Row counting capped at {max_total_rows} rows.")
                break

        headers = all_rows_preview[0] if all_rows_preview else []
        data_preview = all_rows_preview[1:] if len(all_rows_preview) > 1 else []
        if max_columns > max_preview_cols:
            result.warn(f"CSV has {max_columns} columns; preview fields are capped at {max_preview_cols}.")
        if total_rows > max_preview_rows:
            result.warn(f"CSV has {total_rows} rows; only the first {max_preview_rows} rows were kept in the preview.")
        if ragged_rows:
            result.warn(f"{ragged_rows} row(s) have a different field count than the previous row (ragged data).")

        preview_text = truncate_text(
            "\n".join(delimiter.join(str(cell) for cell in row) for row in all_rows_preview[:200]),
            min(context.max_text_chars, 200_000),
        )
        # Field-level non-empty counts for the preview columns.
        field_stats: list[dict[str, Any]] = []
        for index in range(min(max_columns, max_preview_cols)):
            name = headers[index].strip() if index < len(headers) and headers[index].strip() else f"column_{index + 1}"
            values = [row[index] for row in data_preview if index < len(row)]
            non_empty = sum(1 for value in values if str(value).strip())
            field_stats.append(
                {
                    "index": index,
                    "name": name,
                    "non_empty_preview_values": non_empty,
                    "empty_preview_values": len(values) - non_empty,
                    "sample_values": [v for v in values[:3] if str(v).strip()],
                }
            )
        entities = extract_entities(preview_text)
        table = {
            "name": context.path.stem,
            "row_count": total_rows,
            "data_row_count": max(0, total_rows - (1 if headers else 0)),
            "column_count": max_columns,
            "headers": headers,
            "rows": data_preview,
            "truncated": total_rows > max_preview_rows or max_columns > max_preview_cols,
            "delimiter": delimiter,
        }
        result.data = {
            "encoding": encoding,
            "lossy_decoding": lossy,
            "delimiter": delimiter,
            "quotechar": '"',
            "total_rows": total_rows,
            "data_rows": max(0, total_rows - (1 if headers else 0)),
            "column_count": max_columns,
            "empty_rows": empty_rows,
            "ragged_rows": ragged_rows,
            "headers": headers,
            "header_note": "The first record is treated as the header row.",
            "rows": data_preview,
            "field_statistics": field_stats,
            "tables": [table],
            "entities": entities,
            "preview_truncated": total_rows > max_preview_rows,
            "text_truncated": total_rows > max_preview_rows,
            "csv_dialect": {"delimiter": delimiter, "quotechar": '"', "doublequote": True},
        }
        result.tables = [table]
        result.links = []
        for url in entities.get("urls", []):
            result.links.append({"url": url, "text": "", "type": "csv_value"})
        result.metadata = {}
        if total_rows <= 1:
            result.warn("CSV contains no data rows." if total_rows == 1 else "CSV is empty.")
        return result
