"""HTML table extraction with bounded row/column expansion."""

from __future__ import annotations

from typing import Any

from bs4 import BeautifulSoup


def _span(cell: Any, attribute: str, maximum: int) -> int:
    try:
        value = int(str(cell.get(attribute) or "1").strip())
    except (TypeError, ValueError):
        return 1
    return max(1, min(value, maximum))


def _table_to_grid(table: Any, max_rows: int, max_cols: int = 100) -> tuple[list[list[str]], bool]:
    grid: list[list[str]] = []
    pending: dict[tuple[int, int], str] = {}
    truncated = False
    rows = table.find_all("tr")
    for row_index, tr in enumerate(rows):
        if row_index >= max_rows:
            truncated = True
            break
        # Ensure current row exists.
        while len(grid) <= row_index:
            grid.append([])
        col = 0
        cells = tr.find_all(["th", "td"], recursive=False)
        if not cells:
            # Some malformed tables nest cells in implicit rows.
            cells = tr.find_all(["th", "td"])
        for cell in cells:
            # Skip columns already occupied by a rowspan from above.
            while (row_index, col) in pending:
                if col >= max_cols:
                    break
                value = pending.pop((row_index, col))
                while len(grid[row_index]) <= col:
                    grid[row_index].append("")
                grid[row_index][col] = value
                col += 1
            if col >= max_cols:
                truncated = True
                break
            colspan = _span(cell, "colspan", max_cols)
            rowspan = _span(cell, "rowspan", max_rows)
            text = " ".join(cell.get_text(" ", strip=True).split())
            for r_offset in range(rowspan):
                target_row = row_index + r_offset
                if target_row >= max_rows:
                    truncated = True
                    break
                while len(grid) <= target_row:
                    grid.append([])
                for c_offset in range(colspan):
                    target_col = col + c_offset
                    if target_col >= max_cols:
                        truncated = True
                        break
                    while len(grid[target_row]) <= target_col:
                        grid[target_row].append("")
                    if r_offset == 0 and c_offset == 0:
                        grid[target_row][target_col] = text
                    elif r_offset > 0 and c_offset == 0:
                        pending[(target_row, target_col)] = text
                    else:
                        # Occupied continuation cells are left blank.
                        pending.pop((target_row, target_col), None)
            col += colspan
        # Fill any pending cells at row end.
        while (row_index, col) in pending and col < max_cols:
            value = pending.pop((row_index, col))
            while len(grid[row_index]) <= col:
                grid[row_index].append("")
            grid[row_index][col] = value
            col += 1
    # Normalise widths and strip fully-empty trailing rows.
    width = max((len(r) for r in grid), default=0)
    width = min(width, max_cols)
    grid = [r[:width] + [""] * (width - len(r[:width])) for r in grid if any(str(v).strip() for v in r)]
    return grid, truncated


def extract_tables(soup: BeautifulSoup, *, max_rows: int = 500, max_tables: int = 100) -> list[dict[str, Any]]:
    tables: list[dict[str, Any]] = []
    for index, table in enumerate(soup.find_all("table")):
        if len(tables) >= max_tables:
            break
        # Skip layout tables with no rows.
        if not table.find("tr"):
            continue
        grid, truncated = _table_to_grid(table, max_rows)
        if not grid:
            continue
        caption = ""
        caption_tag = table.find("caption")
        if caption_tag is not None:
            caption = " ".join(caption_tag.get_text(" ", strip=True).split())
        first_row_cells = table.find("tr").find_all(["th", "td"], recursive=False) if table.find("tr") else []
        has_header_row = bool(first_row_cells) and all(cell.name == "th" for cell in first_row_cells)
        headers = grid[0] if has_header_row else []
        data_rows = grid[1:] if has_header_row else grid
        tables.append(
            {
                "index": index + 1,
                "caption": caption or None,
                "row_count": len(grid),
                "column_count": max((len(r) for r in grid), default=0),
                "headers": headers,
                "rows": data_rows,
                "all_rows": grid,
                "header_row_detected": has_header_row,
                "truncated": truncated,
                "table_id": table.get("id"),
                "table_class": " ".join(table.get("class") or []) or None,
            }
        )
    return tables
