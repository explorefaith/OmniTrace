"""Optional local AI visual scene description.

This extractor is intentionally opt-in and clearly labels its output as an
AI-generated / inferred observation. It never fabricates a description when a
local model/runtime is unavailable, and by default refuses to download model
weights from the network (local_files_only=True).
"""

from __future__ import annotations

import importlib.util

from omnitrace_toolkit.extractors.base import BaseExtractor, DependencyUnavailable, ExtractionContext, ModuleResult
from omnitrace_toolkit.extractors.images.common import open_image

DEFAULT_MODEL = "Salesforce/blip-image-captioning-base"


class SceneDescriptionExtractor(BaseExtractor):
    name = "scene_description"
    display_name = "Visual Scene Description (Optional Local AI)"
    version = "1.0.0"
    category = "image"
    provenance = "inferred"
    description = "Optional local image captioning with a Hugging Face transformers model; output is AI-inferred, not authoritative."
    steps = ("scene", "caption", "describe", "visual_description")

    def availability(self) -> tuple[bool, str]:
        missing = [module for module in ("transformers", "torch") if importlib.util.find_spec(module) is None]
        if missing:
            return (
                False,
                "Optional scene description requires 'transformers' and 'torch' (pip install transformers torch) "
                "plus a locally cached image-captioning model. No model is downloaded automatically.",
            )
        return True, "ready (local model required)"

    def extract(self, context: ExtractionContext) -> ModuleResult:
        if importlib.util.find_spec("transformers") is None or importlib.util.find_spec("torch") is None:
            raise DependencyUnavailable(
                "transformers + torch",
                "optional local scene description (install transformers and torch; no model is downloaded automatically)",
            )
        result = self._result(provenance="inferred")
        model_name = str(context.option("image_scene_model") or DEFAULT_MODEL)
        local_only = bool(context.option("image_scene_local_only", True))
        max_new_tokens = int(context.option("image_scene_max_new_tokens", 30) or 30)
        device_option = context.option("image_scene_device", -1)
        try:
            device = int(device_option)
        except (TypeError, ValueError):
            device = -1
        try:
            from transformers import pipeline  # type: ignore

            captioner = pipeline(
                "image-to-text",
                model=model_name,
                device=device,
                local_files_only=local_only,
            )
        except Exception as exc:  # noqa: BLE001 - missing local weights / runtime issue
            # A locally cached model is required when local_files_only is enabled.
            hint = (
                "No model weights were downloaded. Pre-cache the model (e.g. huggingface-cli download "
                f"{model_name}) or set image_scene_local_only=false explicitly to allow a download."
                if local_only
                else "Check the model name and local runtime installation."
            )
            raise DependencyUnavailable(
                f"local model '{model_name}' ({type(exc).__name__}: {str(exc)[:200]}). {hint}",
                "optional local scene description",
            ) from exc
        try:
            with open_image(context.path) as image:
                image.load()
                rgb = image.convert("RGB")
                outputs = captioner(rgb, max_new_tokens=max_new_tokens)
        except Exception as exc:  # noqa: BLE001
            raise RuntimeError(f"Local scene description failed: {type(exc).__name__}: {exc}") from exc
        caption = ""
        if isinstance(outputs, list) and outputs:
            first = outputs[0]
            if isinstance(first, dict):
                caption = str(first.get("generated_text") or first.get("summary_text") or "").strip()
            else:
                caption = str(first).strip()
        if not caption:
            result.warn("The local scene-description model returned no caption.")
            result.data = {"caption": "", "model": model_name, "local_files_only": local_only, "is_ai_generated": True}
            return result
        result.data = {
            "caption": caption,
            "model": model_name,
            "local_files_only": local_only,
            "is_ai_generated": True,
            "provenance": "inferred",
            "note": "AI-generated visual description. It is an inference, may be wrong, and is not original embedded metadata.",
        }
        result.metadata = {"scene_description": caption}
        result.warn("Scene description is AI-generated (provenance: inferred) and must not be treated as ground truth.")
        return result
