# Security and Privacy

OmniTrace is a local-first forensic and metadata toolkit. This document describes its privacy posture, safeguards, and residual risks.

## Privacy principles

1. **Local processing by default.** Files are read and analysed locally. OmniTrace does not upload files, metadata, OCR text, hashes, or reports anywhere.
2. **No telemetry.** There is no analytics, update check, or background network call.
3. **Network only on explicit request.** The only outbound network operation is the `web` command / interactive URL action / `engine.analyze_url()`, after explicit authorization.
4. **No secret logging.** Log messages and tracebacks pass through redaction for passwords, tokens, API keys, Bearer values, and URL credentials. Supplied PDF passwords are never logged or stored in results; runtime options with secret-like names are excluded from `result.engine["options"]`.
5. **Originals are not modified.** File opens are read-only. Reports, frames, extracted attachments, sheet exports, and archive extraction write only to user-selected output paths and never overwrite existing files.
6. **Explicit provenance.** Embedded metadata, filesystem facts, OCR text, external sidecars, computed values, and AI-inferred descriptions are clearly labelled. Missing fields are reported, never invented.

## URL fetching safeguards

Implemented in `omnitrace_toolkit/extractors/web/fetch.py`:

- Only `http://` and `https://` schemes are accepted.
- URLs with embedded credentials (`user:pass@host`) are rejected.
- Private, loopback, link-local, reserved, multicast, and unspecified addresses are **blocked by default** (`web.allow_private_addresses=false`). `--allow-private` is an explicit opt-in for trusted local testing only.
- Requests use a dedicated `requests.Session` with `trust_env = False` so ambient proxy/auth environment configuration is not unexpectedly applied.
- No cookies, Authorization headers, or credentials are sent. Response `Set-Cookie` and auth-related headers are not stored.
- Timeout, maximum response size, and maximum redirects are enforced.
- Only text-like content types are accepted (`text/html`, XHTML, XML, JSON, JSON-LD, plain text, RSS/Atom). Binary content types are refused.
- HTTP 401/403 produces an access-denied error; OmniTrace does not attempt to bypass logins, paywalls, or access controls. HTTP 429 is reported with `Retry-After` if present.
- Requests are rate-limited (`web.requests_per_minute`, default 30).
- TLS certificate verification uses `requests` defaults (system CA bundle).
- Redirects to non-HTTP(S) schemes are refused.

**Residual risk:** DNS rebinding is not fully prevented because name resolution and connection are not pinned to a single address. The default private-address block covers normal cases; for high-assurance environments run in a network namespace or egress-filtered container.

## Archive safety

Implemented in `omnitrace_toolkit/extractors/archives/common.py`:

- Member paths are checked for absolute paths, Windows drive paths, `..` traversal, and NUL bytes.
- Safe extraction preflights entry count, total uncompressed size, and compression ratio, then enforces remaining byte budget while writing.
- Output directory must be new or empty; existing files are never overwritten.
- ZIP symlink members (`S_IFLNK`), encrypted members, TAR symlinks/hardlinks, and device/FIFO/special files are skipped.
- RAR encrypted and symlink members are skipped.
- Member names are sanitized through `safe_join()`; resolved targets must stay inside the extraction root.
- Extracted content is untrusted data and is never executed.

**Limitations:** archive inspection reads central-directory metadata; it does not attempt password cracking. Nested archives are detected and listed, not recursively unpacked during listing. Batch archive expansion expands one level; nested archives inside members are analysed as archive files (not recursively extracted).

## XML security

- Raw XML is checked for `<!DOCTYPE` and `<!ENTITY` declarations before parsing; such files are refused.
- `defusedxml` is used when installed.
- External entities are never resolved.

## Spreadsheet and document safety

- Macros/VBA are never executed. `.xlsm`/VBA presence is detected via ZIP member inspection and reported.
- Formulas are reported as text; nothing is recalculated.
- PDF attachments are materialized only on explicit user action, with sanitized names and no overwrites.
- Encrypted PDFs without a password are not decrypted; a supplied password that fails is rejected without storage/logging.
- DOCX/PPTX embedded objects are hashed/listed, not executed.

## SQLite safety

- Databases are copied to a temporary directory (including `-wal`/`-shm` sidecars if present) and queried there. The original file is never opened writable.
- Only schema introspection, `PRAGMA` facts, `COUNT(*)`, and bounded `SELECT * ... LIMIT` samples are executed.
- Identifiers are quoted with doubled double-quotes.
- No arbitrary user SQL is accepted by the CLI/UI.
- Virtual tables are listed; SQLite built-in query handling may be used to sample them, with warnings when present.

## Report safety

- HTML reports escape all untrusted values (artifact names, metadata, OCR text, warnings, section JSON).
- HTML reports contain embedded CSS only: no external stylesheets, scripts, fonts, or images.
- Map links are ordinary links and are not opened automatically.
- CSV/TXT/JSON reports are data files; treat them as potentially sensitive because they can contain metadata, GPS, OCR text, and document content.

## Logging

- Structured JSON file logging is opt-in via `logging.file`; default is no log file.
- Secrets are redacted before formatting, including `password=...`, `token=...`, `Authorization: Bearer ...`, and URL userinfo.
- Do not log raw file contents or extracted metadata through custom plugins.

## Permissions and system trust

OmniTrace runs with the invoking user's permissions. It does not request elevation, install system packages, or modify system configuration. External binaries (`ffmpeg`, `ffprobe`, `tesseract`, `unrar`, `antiword`, `catppt`, `exiftool`) are invoked as local subprocesses with argument lists (no shell) and bounded timeouts.

## Reporting security issues

This is a local open-source project by `@explorefaith`. Report suspected vulnerabilities privately via GitHub: <https://github.com/explorefaith>.
