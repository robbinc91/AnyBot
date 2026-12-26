"""Curated vision-capability matcher per adapter with optional provider overrides (§13)."""

import fnmatch
import re
from typing import Any

# Patterns are matched case-insensitively against the model ID.
_OPENAI_VISION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^gpt-4o(?:$|[-.])"),
    re.compile(r"^gpt-4\.1(?:$|[-.])"),
    re.compile(r"^gpt-4\.5(?:$|[-.])"),
    re.compile(r"^gpt-5(?:$|[-.])"),
    re.compile(r"^gpt-4-turbo(?:$|[-.])"),
    re.compile(r"^gpt-4-vision"),
    re.compile(r"^chatgpt-4o"),
    re.compile(r"^o1(?:$|-(?!mini\b|preview\b))"),
    re.compile(r"^o3(?:$|-(?!mini\b))"),
    re.compile(r"^o4-mini(?:$|[-.])"),
)

_OPENAI_NON_VISION_SUBSTRINGS = (
    "embedding",
    "whisper",
    "tts-",
    "dall-e",
    "audio-preview",
    "realtime-preview",
    "transcribe",
)

_ANTHROPIC_VISION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^claude-3(?:$|[-.])"),
    re.compile(r"^claude-4(?:$|[-.])"),
    re.compile(r"^claude-(?:opus|sonnet|haiku)-4(?:$|[-.])"),
    re.compile(r"^claude-(?:opus|sonnet|haiku)-3(?:$|[-.])"),
)

_XAI_VISION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"vision"),
    re.compile(r"^grok-2-vision"),
    re.compile(r"^grok-4(?:$|[-.])"),
)

_OLLAMA_VISION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"vision"),
    re.compile(r"(?:^|/|[-_])llava"),
    re.compile(r"(?:^|/|[-_])bakllava"),
    re.compile(r"(?:^|/|[-_])moondream"),
    re.compile(r"(?:^|/|[-_])minicpm-v"),
    re.compile(r"(?:^|/|[-_])qwen2(?:\.5)?-vl"),
    re.compile(r"(?:^|/|[-_])qwen3-vl"),
    re.compile(r"(?:^|/|[-_])pixtral"),
    re.compile(r"(?:^|/|[-_])gemma3(?:$|:|[-_])"),
    re.compile(r"(?:^|/|[-_])mistral-small3\.1"),
    re.compile(r"(?:^|/|[-_])granite3\.2-vision"),
)

_COMPAT_VISION_PATTERNS: tuple[re.Pattern[str], ...] = (
    *_OPENAI_VISION_PATTERNS,
    *_ANTHROPIC_VISION_PATTERNS,
    *_XAI_VISION_PATTERNS,
    *_OLLAMA_VISION_PATTERNS,
    re.compile(r"(?:^|/)gemini-1\.5"),
    re.compile(r"(?:^|/)gemini-2(?:\.|[-])"),
    re.compile(r"(?:^|/)gemini-3(?:\.|[-])"),
)


def _match_override_list(model_lower: str, patterns: Any) -> bool:
    if not isinstance(patterns, list):
        return False
    for raw in patterns:
        if not isinstance(raw, str):
            continue
        pat = raw.strip().lower()
        if not pat:
            continue
        if fnmatch.fnmatch(model_lower, pat) or model_lower == pat:
            return True
    return False


def supports_vision(
    provider_type: str,
    model_id: str,
    extra_config: dict[str, Any] | None = None,
) -> bool:
    """Return True if model_id supports image inputs for provider_type.

    Optional extra_config overrides:
      - vision_models: list[str] (glob or exact IDs forced True)
      - non_vision_models: list[str] (glob or exact IDs forced False)
      - supports_vision: bool (provider-wide default override)
    """
    model_lower = model_id.strip().lower()
    if not model_lower:
        return False

    cfg = extra_config or {}
    if _match_override_list(model_lower, cfg.get("non_vision_models")):
        return False
    if _match_override_list(model_lower, cfg.get("vision_models")):
        return True
    if isinstance(cfg.get("supports_vision"), bool):
        return cfg["supports_vision"]

    # Strip optional vendor prefix like "openai/gpt-4o" when checking OpenAI-family models.
    bare_model = model_lower.split("/", 1)[-1]

    if provider_type == "openai":
        if any(tok in bare_model for tok in _OPENAI_NON_VISION_SUBSTRINGS):
            return False
        return any(p.search(bare_model) for p in _OPENAI_VISION_PATTERNS)

    if provider_type == "anthropic":
        return any(p.search(bare_model) for p in _ANTHROPIC_VISION_PATTERNS)

    if provider_type == "xai":
        return any(p.search(bare_model) for p in _XAI_VISION_PATTERNS)

    if provider_type == "ollama":
        return any(p.search(model_lower) for p in _OLLAMA_VISION_PATTERNS)

    # openai-compatible: check both full and stripped names against common vision patterns.
    if any(tok in bare_model for tok in _OPENAI_NON_VISION_SUBSTRINGS):
        return False
    return any(p.search(model_lower) or p.search(bare_model) for p in _COMPAT_VISION_PATTERNS)
