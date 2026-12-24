"""Shared, dependency-light helpers used across OmniTrace."""

from __future__ import annotations

import base64
import dataclasses
import datetime as dt
import hashlib
import json
import math
import mimetypes
import os
import re
from pathlib import Path
from typing import Any, Iterable

SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
URL_RE = re.compile(r"\b(?:https?://|www\.)[^\s<>\"'\)\]]+", re.IGNORECASE)
PHONE_RE = re.compile(
    r"(?<!\w)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,4}\)?[\s.-]?){2,4}\d{2,4}(?!\w)"
)


def utc_now_iso() -> str:
    """Return the current UTC timestamp in ISO-8601 form."""
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def local_now_iso() -> str:
    """Return the current local time with offset in ISO-8601 form."""
    return dt.datetime.now().astimezone().replace(microsecond=0).isoformat()


def timestamp_to_iso(value: Any) -> str | None:
    """Convert common timestamp representations to an ISO-8601 string.

    Returns ``None`` when a value cannot be interpreted. Pure numbers are
    treated as Unix epoch seconds (the convention used by EXIF/media tools).
    """
    if value is None or value == "":
        return None
    try:
        if isinstance(value, dt.datetime):
            if value.tzinfo is None:
                value = value.replace(tzinfo=dt.timezone.utc)
            return value.isoformat()
        if isinstance(value, dt.date):
            return dt.datetime(value.year, value.month, value.day, tzinfo=dt.timezone.utc).isoformat()
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if math.isnan(value) or math.isinf(value):
                return None
            # Heuristic: large values are milliseconds.
            seconds = float(value) / 1000.0 if abs(float(value)) > 1e11 else float(value)
            return dt.datetime.fromtimestamp(seconds, tz=dt.timezone.utc).isoformat()
        if isinstance(value, str):
            text = value.strip()
            if not text:
                return None
            if re.fullmatch(r"-?\d+(?:\.\d+)?", text):
                return timestamp_to_iso(float(text))
            # EXIF style: "2024:05:17 14:22:10"
            exif_match = re.fullmatch(
                r"(\d{4}):(\d{2}):(\d{2})[ T](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:Z|([+-]\d{2}:?\d{2}))?",
                text,
            )
            if exif_match:
                y, mo, d, h, mi, s = (int(exif_match.group(i)) for i in range(1, 7))
                tz_raw = exif_match.group(7)
                tz = dt.timezone.utc
                if tz_raw:
                    sign = 1 if tz_raw[0] == "+" else -1
                    digits = tz_raw[1:].replace(":", "")
                    tz = dt.timezone(sign * dt.timedelta(hours=int(digits[:2]), minutes=int(digits[2:4])))
                return dt.datetime(y, mo, d, h, mi, s, tzinfo=tz).isoformat()
            normalized = text.replace("Z", "+00:00")
            try:
                parsed = dt.datetime.fromisoformat(normalized)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=dt.timezone.utc)
                return parsed.isoformat()
            except ValueError:
                pass
            for fmt in ("%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%d/%m/%Y %H:%M:%S", "%Y-%m-%d"):
                try:
                    parsed = dt.datetime.strptime(text, fmt).replace(tzinfo=dt.timezone.utc)
                    return parsed.isoformat()
                except ValueError:
                    continue
            # RFC 2822 (PDF/email dates)
            try:
                from email.utils import parsedate_to_datetime

                parsed = parsedate_to_datetime(text)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=dt.timezone.utc)
                return parsed.isoformat()
            except (TypeError, ValueError, IndexError):
                return None
    except (OverflowError, OSError, ValueError):
        return None
    return None


def json_safe(value: Any, *, max_depth: int = 24, _depth: int = 0) -> Any:
    """Recursively convert arbitrary values into JSON-serialisable structures."""
    if _depth > max_depth:
        return "<max-depth-reached>"
    if value is None or isinstance(value, (str, int, float, bool)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        return value
    if isinstance(value, bytes):
        try:
            decoded = value.decode("utf-8")
            if decoded.isprintable() or "\n" in decoded or "\t" in decoded:
                return decoded
        except UnicodeDecodeError:
            pass
        return {"encoding": "base64", "length": len(value), "data": base64.b64encode(value[:256]).decode("ascii")}
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): json_safe(v, max_depth=max_depth, _depth=_depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [json_safe(v, max_depth=max_depth, _depth=_depth + 1) for v in value]
    if dataclasses.is_dataclass(value):
        return json_safe(dataclasses.asdict(value), max_depth=max_depth, _depth=_depth + 1)
    if hasattr(value, "model_dump"):
        return json_safe(value.model_dump(), max_depth=max_depth, _depth=_depth + 1)
    if hasattr(value, "tolist"):
        return json_safe(value.tolist(), max_depth=max_depth, _depth=_depth + 1)
    if hasattr(value, "item"):
        try:
            return json_safe(value.item(), max_depth=max_depth, _depth=_depth + 1)
        except (ValueError, TypeError):
            pass
    return str(value)


def human_size(num_bytes: int | float | None) -> str:
    """Format a byte count in a human-readable IEC-style unit."""
    if num_bytes is None:
        return "n/a"
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if abs(size) < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} TB"


def safe_filename(name: str, default: str = "artifact") -> str:
    """Reduce an arbitrary string to a safe single path component."""
    cleaned = SAFE_NAME_RE.sub("_", str(name or "")).strip("._-")
    return cleaned[:120] or default


def safe_join(root: Path, member_name: str) -> Path:
    """Join an archive member path to a root, rejecting traversal and abs paths."""
    normalized = member_name.replace("\\", "/")
    if normalized.startswith("/") or re.match(r"^[A-Za-z]:", normalized):
        raise ValueError(f"Absolute path rejected: {member_name!r}")
    parts = [p for p in normalized.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise ValueError(f"Path traversal rejected: {member_name!r}")
    if not parts:
        raise ValueError("Empty member path")
    target = (root / Path(*parts)).resolve()
    root_resolved = root.resolve()
    if target != root_resolved and root_resolved not in target.parents:
        raise ValueError(f"Path escapes extraction root: {member_name!r}")
    return target


def flatten_mapping(data: dict[str, Any], prefix: str = "", *, max_items: int = 1000) -> dict[str, Any]:
    """Flatten nested dicts/lists into dotted keys, truncating huge collections."""
    out: dict[str, Any] = {}
    for key, value in data.items():
        full = f"{prefix}.{key}" if prefix else str(key)
        if len(out) >= max_items:
            break
        if isinstance(value, dict) and len(value) <= 40:
            out.update(flatten_mapping(value, full, max_items=max_items - len(out)))
        elif isinstance(value, list):
            out[full] = json_safe(value[:50])
        else:
            out[full] = json_safe(value)
    return out


def extract_entities(text: str) -> dict[str, list[str]]:
    """Find emails, URLs and phone-like numbers in text."""
    emails: list[str] = []
    urls: list[str] = []
    phones: list[str] = []
    for email in EMAIL_RE.findall(text or ""):
        if email not in emails:
            emails.append(email)
    for url in URL_RE.findall(text or ""):
        cleaned = url.rstrip(".,;:")
        if cleaned not in urls:
            urls.append(cleaned)
    # Require at least 7 digits to avoid matching years or random noise.
    for match in PHONE_RE.findall(text or ""):
        candidate = match.strip()
        digits = re.sub(r"\D", "", candidate)
        if 7 <= len(digits) <= 15 and candidate not in phones:
            phones.append(candidate)
    return {"emails": emails, "urls": urls, "phone_numbers": phones}


def guess_mime(path: str | Path) -> str | None:
    return mimetypes.guess_type(str(path))[0]


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


def truncate_text(text: str, limit: int = 2_000_000) -> str:
    """Bound text stored in a result to avoid runaway memory use."""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated {len(text) - limit} characters]"


def unique_preserve(values: Iterable[Any]) -> list[Any]:
    seen: set[str] = set()
    out: list[Any] = []
    for value in values:
        key = json.dumps(json_safe(value), sort_keys=True, default=str)
        if key not in seen:
            seen.add(key)
            out.append(value)
    return out


def read_limited(path: Path, limit: int = 65536) -> bytes:
    with path.open("rb") as handle:
        return handle.read(limit)


def ensure_within(path: Path, root: Path) -> bool:
    """True when resolved path equals or is inside resolved root."""
    try:
        resolved = path.resolve()
        base = root.resolve()
        return resolved == base or base in resolved.parents
    except OSError:
        return False


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}
