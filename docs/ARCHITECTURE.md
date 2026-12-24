# OmniTrace Architecture

## Pipeline overview

```text
Path / URL
   |
   v
FileDetector (magic bytes + container inspection + extension fallback)
   |
   v
Dispatcher (built-in extractors + local plugins + workflow step filter)
   |
   +--> Extractor.run(context) -> ModuleResult -> ExtractorReport
   |       (each extractor is isolated; errors become report status, not crashes)
   |
   v
MetadataManager (unified metadata, field provenance, sections, text, tables, links, warnings, missing fields)
   |
   +--> Hash stage (streaming, read-only)
   +--> TimestampAnalyzer (filesystem facts + embedded events + timeline + comparisons)
   |
   v
ExtractionResult (Pydantic model, JSON-serialisable)
   |
   +--> JSON / CSV / TXT / HTML reports
   +--> BatchItem / BatchSummary
   +--> WorkflowRun
   +--> Metadata comparison
```

## Core modules (`omnitrace_toolkit/core/`)

| Module | Responsibility |
|---|---|
| `engine.py` | `OmniTraceEngine.analyze()` and `analyze_url()`; builds runtime options from layered config; runs extractors in order; computes hashes/timestamps; assembles the final result; records per-step status. |
| `dispatcher.py` | Maps detected kind/category to ordered extractor instances; adds optional extractors when requested (transcription, frames, scene description); appends plugin extractors; reports plugin name conflicts. |
| `file_detector.py` | Signature database and container inspection (ZIP/OOXML/ODF/EPUB, OLE, ISO-BMFF, text formats). Produces `FileTypeInfo` including `extension_matches`. |
| `metadata_manager.py` | Merges normalized metadata with provenance precedence (`embedded` > `filesystem` > `external` > `ocr` > `computed` > `inferred`), de-duplicates links, selects primary text, computes missing expected fields. |
| `models.py` | Pydantic contracts: `FileTypeInfo`, `ArtifactInfo`, `ExtractorReport`, `ExtractionResult`, `BatchSummary`, `WorkflowRun`, etc. |
| `workflow.py` | Built-in and custom workflows, TOML persistence, validation, `WorkflowRunner`. |
| `plugin_manager.py` | Local plugin discovery, validation, enable/disable persistence, starter template. |
| `config_manager.py` | TOML loading, deep merge, dotted-key access, user persistence, reset. |
| `theme_manager.py` | Theme TOML loading/validation, Rich style mapping, custom themes, no-color handling. |
| `logger.py` | Structured JSON file logging and secret redaction. |
| `constants.py` / `utils.py` | Branding, time/JSON helpers, entity extraction, path safety. |

## Extractors (`omnitrace_toolkit/extractors/`)

Every extractor subclasses `BaseExtractor` and implements `extract(context) -> ModuleResult`.

- `ExtractionContext` carries: read-only path, detected `FileTypeInfo`, flat runtime options, optional output directory, and `prior` results (so GPS can fall back to XMP, PDF OCR can use the shared OCR helper, etc.).
- `BaseExtractor.run()` handles availability checks, timing, `DependencyUnavailable`, and unexpected exceptions, converting them into `ModuleResult` statuses.
- `ModuleResult.finalize()` produces the serialisable `ExtractorReport` stored in `ExtractionResult.extractors`.
- Extractor `steps` tuples determine workflow matching. A `*` step is a wildcard (used by full workflows and always-on plugins).

### Data shapes

Each extractor provides:

- `data`: full structured section stored under `result.sections[extractor.name]`
- `metadata`: flat, report-ready normalized fields merged into `result.metadata`
- `text`: primary textual content (PDF/DOCX/OCR/etc.)
- `tables`: list of table dictionaries (headers, rows, counts, source metadata)
- `links`: list of link dictionaries
- `warnings` / `errors`: isolated diagnostics
- `provenance`: semantic origin of the extractor's metadata

## Provenance model

`ExtractionResult.field_provenance` maps each normalized metadata key to one of:

| Provenance | Meaning |
|---|---|
| `embedded` | Original metadata stored in the file/container |
| `filesystem` | OS-provided timestamps or filesystem facts |
| `computed` | Derived by OmniTrace (dimensions, hashes, technical media properties, transcripts) |
| `ocr` | Text recognized from visible pixels |
| `external` | Explicitly fetched content or analyst sidecar notes |
| `inferred` | AI-generated/inferred observations (optional scene description) |

The report layer renders these labels explicitly. OCR text is also placed in `result.ocr` with engine, confidence, words, and entities. AI captions carry an explicit warning and are never mixed into embedded metadata.

## Timestamp semantics

`omnitrace_toolkit/tools/timestamp_analyzer.py` separates:

- filesystem `mtime` (content modification on this copy)
- filesystem `atime` (last access; may be lazy/disabled)
- filesystem `ctime` (POSIX inode change time — **not** creation time; on Windows it is creation time)
- `st_birthtime` where the platform exposes it
- embedded metadata timestamps (EXIF original/digitized/DateTime, XMP, Office, PDF, media `creation_time`, GPS UTC time)

It builds a chronological timeline and comparisons with explanatory notes. Differences are reported as observations, not proof of tampering.

## Security boundaries

- Originals are opened read-only. SQLite is copied to a temporary snapshot (with WAL/SHM when present) before querying.
- Archive extraction validates member paths, skips links/special/encrypted members, enforces entry/size/ratio limits, refuses non-empty destinations, and never overwrites.
- XML parsing refuses DTD/ENTITY declarations and uses `defusedxml` when available.
- URL fetching is explicit, rejects embedded credentials, blocks private/loopback addresses by default, validates content types, caps size/redirects, rate-limits, and sends no credentials/cookies.
- HTML reports escape all untrusted values and contain no external scripts/styles.

## Adding an extractor

1. Create a module under the appropriate `omnitrace_toolkit/extractors/<category>/` directory.
2. Subclass `BaseExtractor`; set `name`, `category`, `provenance`, `description`, `steps`, and availability requirements.
3. Implement `extract(context)` and return `self._result(...)`.
4. Route it in `omnitrace_toolkit/core/dispatcher.py` (or register it as a plugin).
5. Add tests and, if needed, a built-in workflow in `omnitrace_toolkit/core/workflow.py`.

See `docs/DEVELOPMENT.md` for a walkthrough.
