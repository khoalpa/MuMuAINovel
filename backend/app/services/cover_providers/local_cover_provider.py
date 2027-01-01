"""Offline cover provider: the sd-server of stable-diffusion.cpp (docker-compose.cover.yml)."""
from __future__ import annotations

import base64
import re
from typing import Sequence

import httpx
from fastapi import HTTPException

from app.logger import get_logger, safe_preview
from app.services.cover_providers.base_cover_provider import BaseCoverProvider, CoverGenerationResult

logger = get_logger(__name__)

DEFAULT_BASE_URL = "http://sd-server:8368/v1"
UNAVAILABLE = "无法连接本地绘图服务，请确认 sd-server 已启动"
# The first image also loads about 7 GB of weights from disk.
TIMEOUT = httpx.Timeout(600.0, connect=10.0)


class LocalCoverProvider(BaseCoverProvider):
    """Needs no API key. The small local model misspells words, so the app sets the title itself."""

    draws_title = False

    def __init__(self, base_url: str = ""):
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")

    async def generate_cover(
        self,
        *,
        prompt: str,
        model: str,
        width: int,
        height: int,
        references: Sequence[bytes] = (),
    ) -> CoverGenerationResult:
        payload = {
            "model": model,
            # sd-server reads <sd_cpp_extra_args> and <image:ID> tags in a prompt as commands.
            "prompt": re.sub(r"[<>]", " ", prompt),
            "n": 1,
            "size": f"{width}x{height}",
            "output_format": "png",
        }
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT, trust_env=False) as client:
                if references:
                    response = await client.post(
                        f"{self.base_url}/images/edits",
                        data={key: str(value) for key, value in payload.items()},
                        files=[("image[]", (f"{i}.jpg", item, "image/jpeg")) for i, item in enumerate(references)],
                    )
                else:
                    response = await client.post(f"{self.base_url}/images/generations", json=payload)
            response.raise_for_status()
        except httpx.ConnectError as exc:
            raise HTTPException(status_code=503, detail=UNAVAILABLE) from exc
        except httpx.HTTPStatusError as exc:
            logger.error(
                "sd-server cover error: status=%s response=%s",
                exc.response.status_code,
                safe_preview(exc.response.text, 500),
            )
            raise

        images = response.json().get("data") or []
        if not images or not images[0].get("b64_json"):
            raise ValueError("本地绘图服务未返回图片")
        return {
            "content": base64.b64decode(images[0]["b64_json"]),
            "mime_type": "image/png",
            "file_extension": "png",
            "revised_prompt": None,
            "provider": "local",
            "model": model,
        }
