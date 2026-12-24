"""Digital Forensics section."""

from __future__ import annotations

from pathlib import Path

from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.text import Text

from omnitrace_toolkit.core.file_detector import detect_file
from omnitrace_toolkit.tools.duplicate_detector import find_duplicates
from omnitrace_toolkit.tools.file_hash import compute_hashes, normalize_algorithms, verify_hash
from omnitrace_toolkit.tools.location_parser import parse_location
from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import error, info, kv_table, make_table, muted, print_header, success, warning
from omnitrace_toolkit.ui.sections.common import ask_file, clean_path, run_analysis_interactive, run_batch_interactive, section_menu


def signature_flow(ctx: AppContext) -> None:
    path = ask_file(ctx, "File to inspect")
    if not path:
        return
    try:
        info_obj = detect_file(path)
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Signature detection failed: {exc}")
        return
    rows = [
        ("File", str(path.resolve())),
        ("Detected type", f"{info_obj.description} ({info_obj.kind})"),
        ("Category", info_obj.category),
        ("MIME type", info_obj.mime_type),
        ("Signature", info_obj.signature or "no strong signature matched"),
        ("First bytes", info_obj.signature_hex or "n/a"),
        ("Detected by", info_obj.detected_by),
        ("Confidence", str(info_obj.confidence)),
        ("Expected extensions", ", ".join(info_obj.expected_extensions) or "n/a"),
        ("Actual extension", path.suffix.lower() or "(none)"),
        ("Extension match", {True: "MATCH", False: "MISMATCH — signature and extension disagree", None: "not determined"}.get(info_obj.extension_matches, "not determined")),
    ]
    if info_obj.notes:
        rows.append(("Notes", "; ".join(info_obj.notes)))
    ctx.console.print(kv_table(ctx, rows, title="File Signature Identification"))
    if info_obj.extension_matches is False:
        warning(ctx, "Extension mismatch detected. Trust the byte signature and verify provenance before opening the file.")


def hash_flow(ctx: AppContext) -> None:
    path = ask_file(ctx, "File to hash")
    if not path:
        return
    alg_raw = Prompt.ask("Hash algorithms", default=",".join(ctx.engine._build_options({}).get("hash_algorithms", ["sha256", "sha1", "md5"])), console=ctx.console)
    try:
        algorithms = normalize_algorithms([a.strip() for a in alg_raw.split(",") if a.strip()])
        results = compute_hashes(path, algorithms)
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Hashing failed: {type(exc).__name__}: {exc}")
        return
    rows = [[algo.upper(), result.digest] for algo, result in results.items()]
    ctx.console.print(make_table(ctx, f"Integrity Hashes — {path.name}", ["Algorithm", "Digest"], rows))
    if Confirm.ask("Verify against an expected digest?", default=False, console=ctx.console):
        expected = Prompt.ask("Expected hex digest", password=False, console=ctx.console).strip()
        if not expected:
            return
        # Use the already-computed digest when its algorithm matches the expected length.
        from omnitrace_toolkit.tools.file_hash import infer_algorithm

        inferred = infer_algorithm(expected)
        if inferred and inferred in results:
            import hmac

            matches = hmac.compare_digest(results[inferred].digest.lower(), expected.strip().lower())
            verification = {"verified": matches, "algorithm": inferred, "computed": results[inferred].digest, "expected": expected.strip().lower(), "status": "match" if matches else "mismatch"}
        else:
            verification = verify_hash(path, expected)
        if verification.get("verified"):
            success(ctx, f"VERIFIED: {verification.get('algorithm', '').upper()} digest matches the expected value.")
        else:
            error(ctx, f"NOT VERIFIED: {verification.get('status')} — {verification.get('error') or 'digest mismatch'}")
        if verification.get("computed"):
            muted(ctx, f"Computed: {verification.get('computed')}")
        muted(ctx, "Digest equality confirms byte identity for that algorithm; it does not establish authenticity or provenance.")


def duplicates_flow(ctx: AppContext) -> None:
    raw = Prompt.ask("[primary]Directory or comma-separated paths[/primary]", console=ctx.console).strip()
    if not raw:
        return
    inputs = [clean_path(part) for part in raw.replace(";", ",").split(",") if part.strip()]
    if not all(p.exists() for p in inputs):
        error(ctx, "One or more paths do not exist.")
        return
    recursive = Confirm.ask("Recurse into subdirectories?", default=True, console=ctx.console)
    include_images = Confirm.ask("Include perceptual similarity check for images (dHash)?", default=True, console=ctx.console)
    threshold_raw = Prompt.ask("Perceptual Hamming threshold (0-64, lower = stricter)", default=str(ctx.config.get("duplicates.perceptual_threshold", 8)), console=ctx.console).strip()
    try:
        threshold = max(0, min(64, int(threshold_raw)))
    except ValueError:
        threshold = 8
    from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn, TimeElapsedColumn

    theme = ctx.theme
    with Progress(SpinnerColumn(style=theme.style("primary")), TextColumn("[progress.description]{task.description}"), BarColumn(complete_style=theme.style("primary"), style=theme.style("border")), TextColumn("{task.completed}/{task.total}"), TimeElapsedColumn(), console=ctx.console) as progress:
        task = progress.add_task("Scanning for duplicates", total=1)

        def callback(current: int, total: int, path: str) -> None:
            progress.update(task, total=max(total, 1), completed=current, description=f"Hashing {Path(path).name}")

        result = find_duplicates(inputs, recursive=recursive, include_images=include_images, perceptual_threshold=threshold, progress=callback)
        progress.update(task, completed=max(1, progress.tasks[task].total or 1), description="Duplicate scan complete")
    ctx.console.print()
    info(ctx, f"Scanned {result['scanned_files']} file(s); exact duplicate groups: {result['exact_duplicate_groups']}; potential wasted space: {result['wasted_human']}")
    if result["exact_groups"]:
        rows = []
        for index, group in enumerate(result["exact_groups"], start=1):
            rows.append([str(index), group["sha256"][:16] + "…", group["size_human"], str(group["file_count"]), group["wasted_human"], "\n".join(group["files"])])
        ctx.console.print(make_table(ctx, "Exact Duplicate Groups (SHA-256)", ["#", "SHA-256", "Size each", "Copies", "Wasted", "Files"], rows))
    else:
        muted(ctx, "No byte-identical duplicate groups were found.")
    if result["similar_image_groups"]:
        rows = []
        for index, group in enumerate(result["similar_image_groups"], start=1):
            rows.append([str(index), str(group["file_count"]), str(group["max_pairwise_distance"]), "\n".join(group["files"])])
        ctx.console.print(make_table(ctx, "Perceptually Similar Image Groups (dHash)", ["#", "Images", "Max distance", "Files"], rows))
        muted(ctx, "Perceptual similarity is approximate and is not proof of identical bytes.")
    for note in result.get("notes") or []:
        muted(ctx, note)
    for message in result.get("errors") or []:
        warning(ctx, message)


def coordinates_flow(ctx: AppContext) -> None:
    raw = Prompt.ask("[primary]Coordinates[/primary] (e.g. 34.0522, -118.2437 or 34°3'30\"N 118°15'0\"W)", console=ctx.console).strip()
    if not raw:
        return
    try:
        parsed = parse_location(raw)
    except Exception as exc:  # noqa: BLE001
        error(ctx, f"Could not parse coordinates: {exc}")
        return
    rows = [
        ("Latitude", f"{parsed['latitude']}  ({parsed['latitude_dms']})"),
        ("Longitude", f"{parsed['longitude']}  ({parsed['longitude_dms']})"),
        ("Decimal", parsed["decimal"]),
    ]
    for name, url in parsed["map_links"].items():
        rows.append((f"Map ({name})", Text(url, style=ctx.theme.style("accent"))))
    ctx.console.print(kv_table(ctx, rows, title="Parsed Coordinates"))
    muted(ctx, "Map links are generated locally and are not opened automatically. Opening one shares the coordinates with that service.")


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Digital Forensics",
        "Signature identification, hashing, duplicate detection, timestamp and provenance triage.",
        breadcrumb="OmniTrace > Digital Forensics",
    )
    info(ctx, "Filesystem timestamps describe this copy, not necessarily original creation. OmniTrace never fabricates missing facts.")
    while True:
        choice = section_menu(
            ctx,
            [
                ("File signature & extension mismatch", "Magic-byte identification and extension agreement check"),
                ("Hash & verify integrity", "SHA-256/SHA-1/MD5 etc. with optional expected-digest verification"),
                ("Duplicate finder", "Exact SHA-256 duplicate groups plus perceptual image similarity"),
                ("Timestamp triage", "Filesystem facts, embedded timestamps, timeline and comparisons"),
                ("Full provenance analysis", "All applicable extractors with provenance labels and hashes"),
                ("Coordinate parser", "Parse decimal/DMS/geo/map-link coordinates and build map links"),
                ("Batch metadata triage", "Process many files with error isolation"),
            ],
        )
        if choice == "0":
            return
        if choice == "1":
            signature_flow(ctx)
        elif choice == "2":
            hash_flow(ctx)
        elif choice == "3":
            duplicates_flow(ctx)
        elif choice == "4":
            path = ask_file(ctx, "File for timestamp triage")
            if path:
                run_analysis_interactive(ctx, path, workflow="forensic_triage", options={"ocr_enabled": False})
        elif choice == "5":
            path = ask_file(ctx, "File for provenance analysis")
            if path:
                run_analysis_interactive(ctx, path)
        elif choice == "6":
            coordinates_flow(ctx)
        elif choice == "7":
            run_batch_interactive(ctx)
