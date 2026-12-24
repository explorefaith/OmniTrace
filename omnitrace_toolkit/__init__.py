"""OmniTrace Toolkit — Universal Data Extraction & Digital Forensics.

Explore. Extract. Understand.

Public library entry point::

    import omnitrace_toolkit as ot

    result = ot.analyze("photo.jpg")
    print(result.metadata["camera_model"])
    print(result.gps["latitude"], result.gps["longitude"])
    ot.generate_report(result, "reports", ("json", "html"))

CLI entry points::

    omnitrace-toolkit                 # interactive terminal UI
    omnitrace-toolkit scan photo.jpg  # direct command
    python -m omnitrace_toolkit --help
"""

from __future__ import annotations

from omnitrace_toolkit.api import (
    OmniTrace,
    analyze,
    analyze_timestamps,
    analyze_url,
    batch_analyze,
    compare_files,
    detect_file_type,
    extract_archive,
    extract_metadata,
    find_duplicates,
    generate_report,
    hash_file,
    list_themes,
    list_workflows,
    parse_location,
    run_workflow,
    scan,
    verify_file,
)
from omnitrace_toolkit.core.config_manager import ConfigManager
from omnitrace_toolkit.core.constants import (
    APP_NAME,
    ASCII_LOGO,
    CREATOR,
    GITHUB_URL,
    INSTAGRAM_URL,
    TAGLINE,
    VERSION,
)
from omnitrace_toolkit.core.engine import OmniTraceEngine
from omnitrace_toolkit.core.models import (
    ArtifactInfo,
    BatchItem,
    BatchSummary,
    ExtractionResult,
    ExtractorReport,
    FileTypeInfo,
    HashResult,
    WorkflowRun,
    WorkflowStepResult,
)
from omnitrace_toolkit.core.plugin_manager import PluginManager
from omnitrace_toolkit.core.theme_manager import Theme, ThemeManager
from omnitrace_toolkit.core.workflow import Workflow, WorkflowError, WorkflowManager, WorkflowRunner

__version__ = VERSION

__all__ = [
    "__version__",
    "APP_NAME",
    "ASCII_LOGO",
    "CREATOR",
    "GITHUB_URL",
    "INSTAGRAM_URL",
    "TAGLINE",
    "VERSION",
    "OmniTrace",
    "OmniTraceEngine",
    "ConfigManager",
    "PluginManager",
    "Theme",
    "ThemeManager",
    "Workflow",
    "WorkflowError",
    "WorkflowManager",
    "WorkflowRunner",
    "ArtifactInfo",
    "BatchItem",
    "BatchSummary",
    "ExtractionResult",
    "ExtractorReport",
    "FileTypeInfo",
    "HashResult",
    "WorkflowRun",
    "WorkflowStepResult",
    "analyze",
    "scan",
    "extract_metadata",
    "detect_file_type",
    "hash_file",
    "verify_file",
    "compare_files",
    "generate_report",
    "batch_analyze",
    "run_workflow",
    "analyze_url",
    "extract_archive",
    "find_duplicates",
    "analyze_timestamps",
    "parse_location",
    "list_workflows",
    "list_themes",
]
