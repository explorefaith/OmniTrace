"""Routes detected file types to ordered built-in and plugin extractors."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from omnitrace_toolkit.core.config_manager import ConfigManager
from omnitrace_toolkit.core.models import FileTypeInfo
from omnitrace_toolkit.core.plugin_manager import PluginManager
from omnitrace_toolkit.extractors.base import BaseExtractor

IMAGE_KINDS = {"jpeg", "png", "gif", "bmp", "tiff", "webp", "heic", "avif", "ico", "psd", "svg"}
DOCUMENT_KINDS = {"pdf", "docx", "pptx", "txt", "markdown", "rtf", "odt", "odp", "epub", "doc", "ppt"}
SPREADSHEET_KINDS = {"xlsx", "xls", "ods", "csv", "tsv"}
AUDIO_KINDS = {"mp3", "wav", "flac", "ogg", "m4a", "aiff", "midi"}
VIDEO_KINDS = {"mp4", "mkv", "mov", "avi", "flv", "wmv", "mpeg", "ts"}
ARCHIVE_KINDS = {"zip", "tar", "rar", "gz", "bz2", "xz", "zstd", "7z", "iso", "jar", "apk"}
WEB_KINDS = {"html"}
DATABASE_KINDS = {"sqlite", "json", "xml"}


@dataclass
class DispatchDecision:
    category: str
    kind: str
    extractors: list[BaseExtractor] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    plugin_extractors: list[str] = field(default_factory=list)

    def names(self) -> list[str]:
        return [extractor.name for extractor in self.extractors]


class Dispatcher:
    """Selects extractor instances for a detected file type."""

    def __init__(self, config: ConfigManager | None = None, plugin_manager: PluginManager | None = None) -> None:
        self.config = config or ConfigManager()
        self.plugin_manager = plugin_manager or PluginManager(self.config)

    def _options(self, runtime_options: dict[str, Any] | None = None) -> dict[str, Any]:
        merged = self.config.data
        flat: dict[str, Any] = {}
        for section, values in merged.items():
            if isinstance(values, dict):
                for key, value in values.items():
                    flat[f"{section}_{key}"] = value
        # Also expose commonly used un-prefixed keys from extraction section.
        for key, value in (merged.get("extraction") or {}).items():
            flat.setdefault(key, value)
        flat.update(runtime_options or {})
        return flat

    def _builtin_for(
        self,
        kind: str,
        category: str,
        options: dict[str, Any],
        requested_steps: list[str] | None,
        extra_extractors: list[str] | None,
    ) -> tuple[list[BaseExtractor], list[str]]:
        notes: list[str] = []
        steps = {str(s).strip().lower() for s in (requested_steps or [])}
        extras = {str(e).strip().lower() for e in (extra_extractors or [])}

        if category == "image":
            if kind == "svg":
                from omnitrace_toolkit.extractors.images.svg import SvgExtractor

                return [SvgExtractor()], notes
            from omnitrace_toolkit.extractors.images.exif import ExifExtractor
            from omnitrace_toolkit.extractors.images.gps import GpsExtractor
            from omnitrace_toolkit.extractors.images.image_properties import ImagePropertiesExtractor
            from omnitrace_toolkit.extractors.images.iptc import IptcExtractor
            from omnitrace_toolkit.extractors.images.ocr import OcrExtractor
            from omnitrace_toolkit.extractors.images.xmp import XmpExtractor

            image_extractors: list[BaseExtractor] = [
                ImagePropertiesExtractor(),
                ExifExtractor(),
                XmpExtractor(),
                IptcExtractor(),
                GpsExtractor(),
                OcrExtractor({"tesseract_cmd": options.get("ocr_tesseract_cmd", "")}),
            ]
            scene_steps = {"scene", "caption", "describe", "visual_description", "scene_description"}
            if (
                bool(options.get("scene_description_enabled"))
                or steps & scene_steps
                or extras & scene_steps
            ):
                from omnitrace_toolkit.extractors.images.scene import SceneDescriptionExtractor

                image_extractors.append(SceneDescriptionExtractor())
            return image_extractors, notes

        if category == "document":
            if kind == "pdf":
                from omnitrace_toolkit.extractors.documents.pdf import PdfExtractor

                return [PdfExtractor()], notes
            if kind == "docx":
                from omnitrace_toolkit.extractors.documents.docx import DocxExtractor

                return [DocxExtractor()], notes
            if kind == "pptx":
                from omnitrace_toolkit.extractors.documents.pptx import PptxExtractor

                return [PptxExtractor()], notes
            if kind in {"txt", "markdown", "rtf"}:
                from omnitrace_toolkit.extractors.documents.txt import TxtExtractor

                return [TxtExtractor()], notes
            if kind in {"odt", "odp", "epub"}:
                from omnitrace_toolkit.extractors.documents.other import OdfDocumentExtractor

                return [OdfDocumentExtractor()], notes
            if kind == "doc":
                from omnitrace_toolkit.extractors.documents.other import DocLegacyExtractor

                return [DocLegacyExtractor()], notes
            if kind == "ppt":
                from omnitrace_toolkit.extractors.documents.other import PptLegacyExtractor

                return [PptLegacyExtractor()], notes
            notes.append(f"No document extractor is registered for kind {kind!r}.")
            return [], notes

        if category == "spreadsheet":
            if kind == "xlsx":
                from omnitrace_toolkit.extractors.spreadsheets.xlsx import XlsxExtractor

                return [XlsxExtractor()], notes
            if kind == "xls":
                from omnitrace_toolkit.extractors.spreadsheets.xls import XlsExtractor

                return [XlsExtractor()], notes
            if kind == "ods":
                from omnitrace_toolkit.extractors.spreadsheets.ods import OdsExtractor

                return [OdsExtractor()], notes
            if kind in {"csv", "tsv"}:
                from omnitrace_toolkit.extractors.spreadsheets.csv import CsvExtractor

                return [CsvExtractor()], notes
            notes.append(f"No spreadsheet extractor is registered for kind {kind!r}.")
            return [], notes

        if category == "audio":
            from omnitrace_toolkit.extractors.audio.metadata import AudioMetadataExtractor

            extractors: list[BaseExtractor] = [AudioMetadataExtractor(options)]
            if bool(options.get("transcribe_enabled")) or steps & {"transcribe", "transcription", "speech"} or extras & {"transcription", "transcribe", "audio_transcription"}:
                from omnitrace_toolkit.extractors.audio.transcription import AudioTranscriptionExtractor

                extractors.append(AudioTranscriptionExtractor())
            return extractors, notes

        if category == "video":
            from omnitrace_toolkit.extractors.video.metadata import VideoMetadataExtractor
            from omnitrace_toolkit.extractors.video.subtitles import SubtitleExtractor

            extractors = [VideoMetadataExtractor(), SubtitleExtractor()]
            if bool(options.get("extract_frames")) or steps & {"frames", "frame_extraction", "thumbnails"} or extras & {"frames", "frame_extraction"}:
                from omnitrace_toolkit.extractors.video.frames import FramesExtractor

                extractors.append(FramesExtractor())
            return extractors, notes

        if category == "archive":
            if kind == "zip":
                from omnitrace_toolkit.extractors.archives.zip import ZipExtractor

                return [ZipExtractor()], notes
            if kind == "tar":
                from omnitrace_toolkit.extractors.archives.tar import TarExtractor

                return [TarExtractor()], notes
            if kind == "rar":
                from omnitrace_toolkit.extractors.archives.rar import RarExtractor

                return [RarExtractor()], notes
            if kind in {"gz", "bz2", "xz", "zstd"}:
                from omnitrace_toolkit.extractors.archives.stream import CompressedStreamExtractor

                return [CompressedStreamExtractor()], notes
            if kind in {"7z"}:
                notes.append("7-Zip archive inspection requires an optional 7z backend that is not bundled with this build.")
                return [], notes
            if kind == "iso":
                notes.append("ISO optical disc images are detected but not parsed by the archive engine.")
                return [], notes
            if kind in {"jar", "apk"}:
                notes.append(f"{kind.upper()} containers are ZIP-compatible, but are not routed to the ZIP explorer in this build.")
                return [], notes
            return [], notes

        if category == "web":
            from omnitrace_toolkit.extractors.web.html import WebPageExtractor

            return [WebPageExtractor()], notes

        if category == "database":
            if kind == "sqlite":
                from omnitrace_toolkit.extractors.databases.sqlite import SqliteExtractor

                return [SqliteExtractor()], notes
            if kind == "json":
                from omnitrace_toolkit.extractors.databases.json import JsonExtractor

                return [JsonExtractor()], notes
            if kind == "xml":
                from omnitrace_toolkit.extractors.databases.xml import XmlExtractor

                return [XmlExtractor()], notes
            notes.append(f"No database/structured-data extractor is registered for kind {kind!r}.")
            return [], notes

        notes.append(f"No extractor route is registered for category {category!r}.")
        return [], notes

    def route(
        self,
        file_type: FileTypeInfo,
        *,
        runtime_options: dict[str, Any] | None = None,
        requested_steps: list[str] | None = None,
        extra_extractors: list[str] | None = None,
    ) -> DispatchDecision:
        """Build the ordered extractor list for a detected file."""
        options = self._options(runtime_options)
        extractors, notes = self._builtin_for(
            file_type.kind, file_type.category, options, requested_steps, extra_extractors
        )
        names = {extractor.name for extractor in extractors}
        plugin_names: list[str] = []
        try:
            plugin_candidates = self.plugin_manager.extractors_for(file_type.category, file_type.kind)
        except Exception as exc:  # noqa: BLE001
            plugin_candidates = []
            notes.append(f"Plugin extractors could not be loaded: {type(exc).__name__}: {exc}")
        for plugin_extractor in plugin_candidates:
            if plugin_extractor.name in names:
                notes.append(f"Plugin extractor {plugin_extractor.name!r} conflicts with a built-in extractor and was skipped.")
                continue
            extractors.append(plugin_extractor)
            plugin_names.append(plugin_extractor.name)
            names.add(plugin_extractor.name)
        return DispatchDecision(
            category=file_type.category,
            kind=file_type.kind,
            extractors=extractors,
            notes=notes,
            plugin_extractors=plugin_names,
        )

    def catalog(self) -> list[dict[str, Any]]:
        """Return availability information for all built-in extractor classes."""
        from omnitrace_toolkit.extractors.archives.rar import RarExtractor
        from omnitrace_toolkit.extractors.archives.stream import CompressedStreamExtractor
        from omnitrace_toolkit.extractors.archives.tar import TarExtractor
        from omnitrace_toolkit.extractors.archives.zip import ZipExtractor
        from omnitrace_toolkit.extractors.audio.metadata import AudioMetadataExtractor
        from omnitrace_toolkit.extractors.audio.transcription import AudioTranscriptionExtractor
        from omnitrace_toolkit.extractors.databases.json import JsonExtractor
        from omnitrace_toolkit.extractors.databases.sqlite import SqliteExtractor
        from omnitrace_toolkit.extractors.databases.xml import XmlExtractor
        from omnitrace_toolkit.extractors.documents.docx import DocxExtractor
        from omnitrace_toolkit.extractors.documents.other import DocLegacyExtractor, OdfDocumentExtractor, PptLegacyExtractor
        from omnitrace_toolkit.extractors.documents.pdf import PdfExtractor
        from omnitrace_toolkit.extractors.documents.pptx import PptxExtractor
        from omnitrace_toolkit.extractors.documents.txt import TxtExtractor
        from omnitrace_toolkit.extractors.images.exif import ExifExtractor
        from omnitrace_toolkit.extractors.images.gps import GpsExtractor
        from omnitrace_toolkit.extractors.images.image_properties import ImagePropertiesExtractor
        from omnitrace_toolkit.extractors.images.iptc import IptcExtractor
        from omnitrace_toolkit.extractors.images.ocr import OcrExtractor
        from omnitrace_toolkit.extractors.images.svg import SvgExtractor
        from omnitrace_toolkit.extractors.images.xmp import XmpExtractor
        from omnitrace_toolkit.extractors.spreadsheets.csv import CsvExtractor
        from omnitrace_toolkit.extractors.spreadsheets.ods import OdsExtractor
        from omnitrace_toolkit.extractors.spreadsheets.xls import XlsExtractor
        from omnitrace_toolkit.extractors.spreadsheets.xlsx import XlsxExtractor
        from omnitrace_toolkit.extractors.video.frames import FramesExtractor
        from omnitrace_toolkit.extractors.video.metadata import VideoMetadataExtractor
        from omnitrace_toolkit.extractors.video.subtitles import SubtitleExtractor
        from omnitrace_toolkit.extractors.web.html import WebPageExtractor

        classes = [
            ImagePropertiesExtractor, ExifExtractor, XmpExtractor, IptcExtractor, GpsExtractor, OcrExtractor, SvgExtractor,
            PdfExtractor, DocxExtractor, PptxExtractor, TxtExtractor, OdfDocumentExtractor, DocLegacyExtractor, PptLegacyExtractor,
            XlsxExtractor, XlsExtractor, OdsExtractor, CsvExtractor,
            AudioMetadataExtractor, AudioTranscriptionExtractor, VideoMetadataExtractor, SubtitleExtractor, FramesExtractor,
            ZipExtractor, TarExtractor, RarExtractor, CompressedStreamExtractor,
            WebPageExtractor, SqliteExtractor, JsonExtractor, XmlExtractor,
        ]
        out = []
        for cls in classes:
            try:
                instance = cls()
                out.append(instance.info())
            except Exception as exc:  # noqa: BLE001
                out.append({"name": getattr(cls, "name", cls.__name__), "display_name": getattr(cls, "display_name", cls.__name__), "category": getattr(cls, "category", "unknown"), "available": False, "availability": f"initialisation error: {exc}"})
        return out
