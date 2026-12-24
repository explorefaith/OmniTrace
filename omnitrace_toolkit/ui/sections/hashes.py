"""Hash & Integrity Tools section."""

from __future__ import annotations

from pathlib import Path

from rich.panel import Panel
from rich.prompt import Confirm, Prompt

from omnitrace_toolkit.core.utils import human_size
from omnitrace_toolkit.tools.batch_processor import collect_files
from omnitrace_toolkit.tools.file_hash import compute_hashes, normalize_algorithms, verify_hash
from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import error, info, kv_table, make_table, muted, print_header, success, warning
from omnitrace_toolkit.ui.sections.common import ask_file, clean_path, section_menu


def hash_inputs_flow(ctx: AppContext) -> None:
    raw = Prompt.ask("[primary]File(s) or directory[/primary] (comma-separated)", console=ctx.console).strip()
    if not raw:
        return
    inputs = [clean_path(part) for part in raw.replace(";", ",").split(",") if part.strip()]
    files, errors = collect_files(inputs, recursive=True, follow_symlinks=False)
    for message in errors:
        warning(ctx, message)
    if not files:
        warning(ctx, "No files found to hash.")
        return
    default_algorithms = ",".join(ctx.engine._build_options({}).get("hash_algorithms", ["sha256", "sha1", "md5"]))
    alg_raw = Prompt.ask("Hash algorithms", default=default_algorithms, console=ctx.console).strip()
    try:
        algorithms = normalize_algorithms([a.strip() for a in alg_raw.split(",") if a.strip()])
    except ValueError as exc:
        error(ctx, str(exc))
        return
    rows = []
    for path in files:
        try:
            results = compute_hashes(path, algorithms)
        except Exception as exc:  # noqa: BLE001
            error(ctx, f"{path}: {type(exc).__name__}: {exc}")
            continue
        row = [str(path), human_size(path.stat().st_size)]
        for algorithm in algorithms:
            row.append(results[algorithm].digest)
        rows.append(row)
    if rows:
        for row in rows:
            path_str, size_str, *digests = row
            ctx.console.print(f"[primary]{path_str}[/primary]  ({size_str})", soft_wrap=True)
            for algorithm, digest in zip(algorithms, digests):
                ctx.console.print(f"  {algorithm.upper():<8} {digest}", soft_wrap=True)
        success(ctx, f"Hashed {len(rows)} file(s). Files were opened read-only and not modified.")


def verify_flow(ctx: AppContext) -> None:
    path = ask_file(ctx, "File to verify")
    if not path:
        return
    expected = Prompt.ask("[primary]Expected hex digest[/primary]", console=ctx.console).strip()
    if not expected:
        return
    algorithm_raw = Prompt.ask("Algorithm (blank = infer from digest length)", default="", console=ctx.console).strip()
    try:
        result = verify_hash(path, expected, algorithm=algorithm_raw or None)
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Verification failed: {type(exc).__name__}: {exc}")
        return
    rows = [
        ("File", str(path.resolve())),
        ("Algorithm", result.get("algorithm") or "unknown"),
        ("Status", result.get("status")),
        ("Expected", result.get("expected", "")),
        ("Computed", result.get("computed", "")),
        ("Verified", "YES" if result.get("verified") else "NO"),
    ]
    if result.get("error"):
        rows.append(("Detail", result["error"]))
    ctx.console.print(kv_table(ctx, rows, title="Integrity Verification"))
    if result.get("verified"):
        success(ctx, "Digest matches the expected value for the selected algorithm.")
    else:
        error(ctx, "Digest does NOT match the expected value (or input was invalid).")
    muted(ctx, result.get("note", "Digest equality confirms byte identity for this algorithm; it does not establish authenticity."))


def compare_hashes_flow(ctx: AppContext) -> None:
    left = ask_file(ctx, "First file")
    if not left:
        return
    right = ask_file(ctx, "Second file")
    if not right:
        return
    try:
        left_hashes = compute_hashes(left, ["sha256", "sha1", "md5"])
        right_hashes = compute_hashes(right, ["sha256", "sha1", "md5"])
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Hashing failed: {type(exc).__name__}: {exc}")
        return
    rows = []
    all_same = True
    for algorithm in ("sha256", "sha1", "md5"):
        same = left_hashes[algorithm].digest == right_hashes[algorithm].digest
        all_same = all_same and same
        rows.append([algorithm.upper(), left_hashes[algorithm].digest, right_hashes[algorithm].digest, "MATCH" if same else "DIFFERENT"])
    ctx.console.print(make_table(ctx, f"Hash Comparison — {left.name} vs {right.name}", ["Algorithm", "Left", "Right", "Result"], rows))
    if all_same:
        success(ctx, "All compared digests match: files are byte-identical (assuming cryptographic integrity).")
    else:
        warning(ctx, "Digests differ: files are not byte-identical.")


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Hash & Integrity Tools",
        "Streaming MD5, SHA-1, SHA-256 and extended digests with constant-time verification.",
        breadcrumb="OmniTrace > Hash & Integrity Tools",
    )
    info(ctx, "Hashing streams the file in bounded chunks; the original file is never modified.")
    while True:
        choice = section_menu(
            ctx,
            [
                ("Hash file(s)", "Compute one or more digests for files or directories"),
                ("Verify against expected digest", "Constant-time comparison; algorithm inferred from digest length or supplied"),
                ("Compare two files", "Quick SHA-256/SHA-1/MD5 equality check"),
            ],
        )
        if choice == "0":
            return
        if choice == "1":
            hash_inputs_flow(ctx)
        elif choice == "2":
            verify_flow(ctx)
        elif choice == "3":
            compare_hashes_flow(ctx)
