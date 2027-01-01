"""The token limit: notice answers that it cut off, and suggest a better limit for the model."""
from typing import Any, Dict, Optional, Tuple
from urllib.parse import urlsplit

import httpx

from app.config import settings as app_settings
from app.logger import get_logger
from app.services.json_helper import parse_json

logger = get_logger(__name__)

# How the services say that the answer ran into the limit: OpenAI-compatible, Anthropic, Gemini.
CUT = {"length", "max_tokens", "model_context_window_exceeded"}

# Measured with qwen3:8b in Vietnamese, thinking included. The longest single answer, five
# characters, took 3450 tokens; NEED leaves half as much again for longer stories.
NEED = 5200
# The prompt shares the model's memory with the answer. The longest one seen took 7000 tokens.
PROMPT = 7000
STEPS = (2048, 4096, 8192, 16384, 32768)

# Field names for the two limits in the model descriptions of the services that give them.
CONTEXT_KEYS = ("context_length", "max_model_len", "context_window", "max_input_tokens", "inputTokenLimit")
OUTPUT_KEYS = ("max_completion_tokens", "max_output_tokens", "outputTokenLimit")


class TruncatedReply(ValueError):
    """The answer hit the token limit. Asking again with the same limit would only end the same way.

    The client finds the number in this text, also in stored tasks: see truncatedReply.ts.
    """

    def __init__(self, limit: int):
        self.limit = limit
        super().__init__(f"AI的回答在 {limit} 个 Token 处被截断。请调高最大 Token 数，或减少每次生成的数量后重试")


def require_complete(text: str, finish_reason: Optional[str], limit: int) -> None:
    """Raise when a JSON answer was cut off. One that closed its JSON before the limit is fine."""
    if (finish_reason or "").lower() not in CUT:
        return
    try:
        parse_json(text or "")
    except Exception:
        raise TruncatedReply(limit) from None


def _first(entry: Dict[str, Any], keys: Tuple[str, ...]) -> Optional[int]:
    for source in (entry, entry.get("top_provider")):
        for key in keys if isinstance(source, dict) else ():
            value = source.get(key)
            if isinstance(value, (int, float)) and value > 0:
                return int(value)
    return None


async def _ollama_context(client: httpx.AsyncClient, url: str, model: str) -> Optional[int]:
    """Ollama reserves less memory than the model could use, and its /v1 address does not say how much."""
    root = url.rstrip("/").removesuffix("/v1")
    response = await client.post(f"{root}/api/show", json={"model": model})
    response.raise_for_status()
    shown = response.json()
    context = None
    for line in (shown.get("parameters") or "").splitlines():
        name, _, value = line.strip().partition(" ")
        if name == "num_ctx" and value.strip().isdigit():
            context = int(value)
    if not context and urlsplit(url).hostname == "ollama":  # the service in docker-compose.yml
        context = app_settings.ollama_context_length
    if not context:
        response = await client.get(f"{root}/api/ps")
        response.raise_for_status()
        running = {m.get("name"): m.get("context_length") for m in response.json().get("models") or []}
        context = running.get(model) or running.get(f"{model}:latest")
    longest = next((v for k, v in (shown.get("model_info") or {}).items() if k.endswith(".context_length")), None)
    return min(context, longest) if context and longest else context


async def model_limits(provider: str, api_key: str, url: str, model: str) -> Tuple[Optional[int], Optional[int]]:
    """The model's memory and its longest answer, in tokens. None for what the service does not say."""
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            if provider == "ollama":
                return await _ollama_context(client, url, model), None
            root = url.rstrip("/")
            if provider == "gemini":
                response = await client.get(f"{root}/models/{model}", params={"key": api_key})
            elif provider == "anthropic":
                response = await client.get(
                    f"{root}/v1/models/{model}", headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"}
                )
            else:
                response = await client.get(f"{root}/models", headers={"Authorization": f"Bearer {api_key}"})
            response.raise_for_status()
            entry = response.json()
            if provider not in {"gemini", "anthropic"}:
                entry = next((m for m in entry.get("data") or [] if m.get("id") == model), {})
            output = entry.get("max_tokens") if provider == "anthropic" else None
            return _first(entry, CONTEXT_KEYS), output or _first(entry, OUTPUT_KEYS)
    except Exception as e:  # only the type: the address can carry the key
        logger.warning(f"读取模型的 Token 上限失败: {type(e).__name__}")
        return None, None


def suggest(context: Optional[int], output: Optional[int] = None, cut_at: int = 0) -> Dict[str, Optional[int]]:
    """A limit that fits the app's longest answers and the model. ``cut_at`` is a limit that was too low."""
    room = None
    if context:
        room = context - PROMPT if context >= 2 * PROMPT else context // 2
    ceiling = min((value for value in (room, output) if value), default=None)
    target = max(NEED, cut_at + 1)
    suggested = None
    if ceiling or cut_at:  # without the model's limits there is no number to give beforehand
        suggested = next((step for step in STEPS if target <= step <= (ceiling or step)), None)
    if not suggested and ceiling and ceiling > cut_at * 1.25:
        suggested = max(ceiling // 512 * 512, min(ceiling, 512))
    return {"suggested": suggested, "need": NEED, "ceiling": ceiling, "context": context}
