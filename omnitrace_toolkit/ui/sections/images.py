"""Image Intelligence section."""

from __future__ import annotations

from omnitrace_toolkit.ui.context import AppContext
from omnitrace_toolkit.ui.display import info, muted, print_header
from omnitrace_toolkit.ui.sections.common import ask_file, require_category, run_analysis_interactive, run_custom_steps, section_menu

IMAGE_CATEGORIES = {"image"}


def run(ctx: AppContext) -> None:
    print_header(
        ctx,
        "Image Intelligence",
        "EXIF, GPS, XMP, IPTC, image properties, OCR, hashes and embedded timestamps.",
        breadcrumb="OmniTrace > Image Intelligence",
    )
    info(ctx, "Embedded metadata is kept separate from filesystem facts, OCR output and computed observations.")
    while True:
        choice = section_menu(
            ctx,
            [
                ("Full image intelligence", "Properties + EXIF + XMP + IPTC + GPS + OCR + timestamps + hashes"),
                ("Metadata only (no OCR)", "Fast embedded-metadata and GPS extraction without Tesseract"),
                ("OCR focus", "Image properties plus visible-text OCR and detected emails/phones/URLs"),
                ("Custom step pipeline", "Choose exactly which image steps run"),
                ("GPS & map links", "Extract embedded coordinates, altitude, GPS time and map links only"),
                ("Visual scene description (optional)", "Optional local AI captioning; clearly marked as inferred, requires transformers + torch"),
                ("Find duplicate / similar images", "Exact SHA-256 duplicates plus perceptual dHash similarity for image folders"),
            ],
        )
        if choice == "0":
            return
        if choice == "7":
            from omnitrace_toolkit.ui.sections.forensics import duplicates_flow

            duplicates_flow(ctx)
            continue
        path = ask_file(ctx, "Image file")
        if not path:
            continue
        if not require_category(ctx, path, IMAGE_CATEGORIES, "an image"):
            continue
        if choice == "1":
            run_analysis_interactive(ctx, path, workflow="image_full")
        elif choice == "2":
            run_analysis_interactive(ctx, path, workflow="image_metadata")
        elif choice == "3":
            run_analysis_interactive(ctx, path, workflow="image_ocr")
        elif choice == "4":
            run_custom_steps(ctx, path, categories=["image"])
        elif choice == "5":
            from omnitrace_toolkit.core.workflow import Workflow

            workflow = Workflow(
                name="image_gps_inline",
                title="Image GPS",
                description="GPS and location metadata only.",
                steps=["properties", "exif", "xmp", "iptc", "gps", "timestamp", "hash", "metadata", "report"],
                categories=["image"],
            )
            run_analysis_interactive(ctx, path, workflow=workflow)
        elif choice == "6":
            run_analysis_interactive(ctx, path, workflow="image_scene")
