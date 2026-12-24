"""Streaming cryptographic hashing and integrity verification."""

from __future__ import annotations

import hashlib
import hmac
import re
from pathlib import Path
from typing import Any, Callable, Iterable

from omnitrace_toolkit.core.models import HashResult
from omnitrace_toolkit.core.utils import human_size

SUPPORTED_ALGORITHMS = ("sha256", "sha1", "md5", "sha512", "sha384", "sha3_256", "blake2b")
DEFAULT_ALGORITHMS = ("sha256", "sha1", "md5")
HEX_RE = re.compile(r"^[0-9a-fA-F]+$")

AlgorithmCallback = Callable[[str, int, int], None] | None


def normalize_algorithms(algorithms: Iterable[str] | None) -> list[str]:
    raw = list(algorithms) if algorithms else list(DEFAULT_ALGORITHMS)
    normalized: list[str] = []
    for algorithm in raw:
        name = str(algorithm).strip().lower().replace("-", "_")
        aliases = {"sha_1": "sha1", "sha_256": "sha256", "sha_512": "sha512", "sha3": "sha3_256", "md_5": "md5"}
        name = aliases.get(name, name)
        if name not in SUPPORTED_ALGORITHMS:
            raise ValueError(f"Unsupported hash algorithm: {algorithm!r}. Supported: {', '.join(SUPPORTED_ALGORITHMS)}")
        if name not in normalized:
            normalized.append(name)
    if not normalized:
        raise ValueError("At least one hash algorithm is required")
    return normalized


def compute_hashes(
    path: str | Path,
    algorithms: Iterable[str] | None = None,
    *,
    chunk_size: int = 1_048_576,
    progress: AlgorithmCallback = None,
) -> dict[str, HashResult]:
    """Compute multiple digests in one streaming pass.

    The source file is opened read-only and is never modified. Memory use is
    bounded by ``chunk_size`` regardless of file size.
    """
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"File not found: {target}")
    if not target.is_file():
        raise IsADirectoryError(f"Not a regular file: {target}")
    names = normalize_algorithms(algorithms)
    chunk_size = max(4096, int(chunk_size))
    hashers = {name: hashlib.new(name) for name in names}
    total = target.stat().st_size
    read_total = 0
    with target.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            for hasher in hashers.values():
                hasher.update(chunk)
            read_total += len(chunk)
            if progress is not None:
                progress(target.name, read_total, total)
    return {
        name: HashResult(algorithm=name, digest=hasher.hexdigest(), bytes_read=read_total)
        for name, hasher in hashers.items()
    }


def compute_hash_dict(
    path: str | Path,
    algorithms: Iterable[str] | None = None,
    *,
    chunk_size: int = 1_048_576,
    progress: AlgorithmCallback = None,
) -> dict[str, str]:
    """Convenience wrapper returning ``{algorithm: hex_digest}``."""
    results = compute_hashes(path, algorithms, chunk_size=chunk_size, progress=progress)
    return {name: result.digest for name, result in results.items()}


def infer_algorithm(expected: str) -> str | None:
    digest = expected.strip().lower()
    if not HEX_RE.match(digest):
        return None
    length_map = {32: "md5", 40: "sha1", 64: "sha256", 96: "sha384", 128: "sha512"}
    return length_map.get(len(digest))


def verify_hash(
    path: str | Path,
    expected: str,
    algorithm: str | None = None,
    *,
    chunk_size: int = 1_048_576,
    progress: AlgorithmCallback = None,
) -> dict[str, Any]:
    """Compare a file's digest with an expected hex digest.

    ``algorithm`` may be provided explicitly or inferred from digest length.
    Comparison is constant-time via ``hmac.compare_digest``. The expected value
    is never logged or echoed into errors.
    """
    expected_clean = (expected or "").strip().lower()
    if expected_clean.startswith("0x"):
        expected_clean = expected_clean[2:]
    selected = algorithm.lower().replace("-", "_") if algorithm else infer_algorithm(expected_clean)
    if not selected:
        return {
            "verified": False,
            "status": "invalid",
            "algorithm": None,
            "expected_length": len(expected_clean),
            "error": "Could not infer algorithm from digest. Supply --algorithm explicitly.",
            "path": str(path),
        }
    if selected not in SUPPORTED_ALGORITHMS:
        raise ValueError(f"Unsupported hash algorithm: {selected}")
    if not HEX_RE.match(expected_clean):
        return {
            "verified": False,
            "status": "invalid",
            "algorithm": selected,
            "error": "Expected digest is not hexadecimal.",
            "path": str(path),
        }
    result = compute_hashes(path, [selected], chunk_size=chunk_size, progress=progress)[selected]
    matches_length = len(result.digest) == len(expected_clean)
    verified = hmac.compare_digest(result.digest, expected_clean)
    return {
        "verified": verified,
        "status": "match" if verified else ("length_mismatch" if not matches_length else "mismatch"),
        "algorithm": selected,
        "computed": result.digest,
        "expected": expected_clean,
        "bytes_read": result.bytes_read,
        "file_size": Path(path).stat().st_size,
        "path": str(Path(path).resolve()),
        "note": "Digest equality confirms byte identity for this algorithm; it does not establish provenance or authenticity.",
    }


def format_hash_table(results: dict[str, HashResult] | dict[str, str]) -> str:
    lines = []
    for algorithm, value in results.items():
        digest = value.digest if isinstance(value, HashResult) else value
        lines.append(f"{algorithm.upper():<8} {digest}")
    return "\n".join(lines)


def human_file_size(path: str | Path) -> str:
    return human_size(Path(path).stat().st_size)
