"""Application-wide constants and branding for OmniTrace."""

from __future__ import annotations

APP_NAME = "OmniTrace"
APP_DISPLAY_NAME = "OMNITRACE"
VERSION = "1.0.0"
TAGLINE = "Explore. Extract. Understand."
SUBTITLE = "Universal Data Intelligence Toolkit"
CREATOR = "@explorearafat"
GITHUB_URL = "https://github.com/explorearafat"
INSTAGRAM_URL = "https://instagram.com/explorearafat"
LICENSE_NAME = "MIT License"
SCHEMA_VERSION = "1.0"

ASCII_LOGO = r"""+--------------------------------------------------+
|                                                  |
|    OMNITRACE                                     |
|    UNIVERSAL DATA INTELLIGENCE                   |
|                                                  |
|    [ FILE ] ---> [ SCAN ] ---> [ ANALYZE ]       |
|                                                  |
|    Explore. Extract. Understand.                 |
|                                                  |
+--------------------------------------------------+"""

COMPACT_LOGO = r"""+--------------------------------------+
|  OMNITRACE  |  Explore. Extract.     |
|             |  Understand.           |
+--------------------------------------+"""

ABOUT_LOGO = r"""OMNITRACE
Universal Data Intelligence Toolkit

Version: 1.0.0
Creator: @explorearafat

GitHub: github.com/explorearafat
Instagram: instagram.com/explorearafat

Explore. Extract. Understand."""

CATEGORIES = (
    "image",
    "document",
    "spreadsheet",
    "audio",
    "video",
    "archive",
    "web",
    "database",
    "unknown",
)

CATEGORY_LABELS = {
    "image": "Image Intelligence",
    "document": "Document Intelligence",
    "spreadsheet": "Spreadsheet Intelligence",
    "audio": "Audio Intelligence",
    "video": "Video Intelligence",
    "archive": "Archive Explorer",
    "web": "Web Data Intelligence",
    "database": "Database Explorer",
    "unknown": "Unknown / Binary",
}

PROVENANCE_LABELS = {
    "embedded": "Embedded metadata (original file)",
    "filesystem": "Filesystem metadata (OS-provided)",
    "computed": "Computed by OmniTrace",
    "ocr": "OCR / visible text extraction",
    "external": "External source (explicitly authorized)",
    "inferred": "Inferred observation (not authoritative)",
    "unknown": "Unknown provenance",
}

# Fields most users expect in a complete extraction. Missing ones are reported
# explicitly rather than filled with fabricated values.
COMMON_EXPECTED_FIELDS = (
    "title",
    "author",
    "created",
    "modified",
)

IMAGE_EXPECTED_FIELDS = (
    "camera_make",
    "camera_model",
    "gps_latitude",
    "gps_longitude",
    "created",
    "ocr_text",
)

REPORT_MISSING_FIELD_HINTS = {
    "gps_latitude": "No GPS latitude was embedded in the file.",
    "gps_longitude": "No GPS longitude was embedded in the file.",
    "camera_make": "No camera manufacturer field was found.",
    "camera_model": "No camera model field was found.",
    "author": "No author/creator field was found.",
    "created": "No embedded creation timestamp was found.",
    "modified": "No embedded modification timestamp was found.",
    "title": "No title field was found.",
    "ocr_text": "OCR did not find visible text.",
}
