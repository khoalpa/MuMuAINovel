"""Offline covers: the sd-server provider, the title set by the app, and the address check."""
import base64
import json
import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import HTTPException
from PIL import Image, ImageChops

import app.database  # Initialize model metadata in application startup order.
from app.services import cover_generation_service as service_module
from app.services import cover_title, project_cover_service
from app.services.cover_generation_service import CoverGenerationService
from app.services.cover_providers.local_cover_provider import UNAVAILABLE, LocalCoverProvider
from app.services.prompt_language import language
from app.services.prompt_service import PromptService


def picture(size=(1024, 1536), color=(240, 240, 240)):
    buffer = BytesIO()
    Image.new("RGB", size, color).save(buffer, "PNG")
    return buffer.getvalue()


def answering(handler):
    """Every httpx client the provider opens talks to `handler`."""
    client = httpx.AsyncClient
    return patch("httpx.AsyncClient", lambda **options: client(transport=httpx.MockTransport(handler), **options))


def project(title):
    return SimpleNamespace(
        id="p1", user_id="u1", title=title, genre="Kỳ ảo", theme="Ký ức", description="Cô thợ đèn lồng ở Hội An.",
        cover_status="none", cover_error=None, cover_prompt=None, cover_request=None, cover_image_url=None,
        cover_updated_at=None, picture_style=None,
    )


def settings(**values):
    return SimpleNamespace(**{
        "cover_enabled": True, "cover_api_provider": "local", "cover_api_key": None,
        "cover_api_base_url": "http://sd-server:8368/v1", "cover_image_model": "flux-2-klein-4b", **values,
    })


class TitleTests(unittest.TestCase):
    def test_the_font_has_every_letter_it_claims(self):
        font = cover_title._font(40)
        missing = bytes(font.getmask("\uffff"))
        letters = [chr(code) for code in range(0x21, 0x2030) if cover_title.DRAWABLE.fullmatch(chr(code))]
        self.assertGreater(len(letters), 350)
        self.assertEqual([letter for letter in letters if bytes(font.getmask(letter)) == missing], [])

    def test_which_titles_can_be_drawn(self):
        for title in ("Ký Ức Của Những Ngọn Đèn Lồng", "K\u0079\u0301 U\u031b\u0301c", "The Keeper’s “Night”", "1984"):
            self.assertTrue(cover_title.can_draw_title(title), title)
        for title in ("三体", "Đêm 🌙", "µ", "", "  ", None):
            self.assertFalse(cover_title.can_draw_title(title), title)

    def test_the_title_stays_inside_the_picture(self):
        blank = picture()
        titles = ("Mưa", "NGƯỜI GÁC ĐÊM Ở PHỐ CỔ HỘI AN", "Chuyến tàu cuối cùng rời ga Hà Nội lúc nửa đêm " * 4)
        for size in ((1024, 1536), (832, 1248)):
            for title in titles:
                with self.subTest(title=title, size=size):
                    drawn = Image.open(BytesIO(cover_title.draw_title(picture(size), title)))
                    self.assertEqual((drawn.format, drawn.size), ("JPEG", size))
                    # Only the letters are brighter than the grey picture.
                    left, top, right, bottom = drawn.convert("RGB").getchannel(0).point(lambda v: 255 * (v > 248)).getbbox()
                    self.assertGreater(left, size[0] * 0.05)
                    self.assertLess(right, size[0] * 0.95)
                    self.assertGreater(top, size[1] * 0.03)
                    self.assertLess(bottom, size[1] * 0.45)
        below = (0, 1000, 1024, 1536)
        drawn = Image.open(BytesIO(cover_title.draw_title(blank, "Mưa"))).crop(below)
        change = ImageChops.difference(drawn, Image.open(BytesIO(blank)).crop(below))
        self.assertLess(max(high for _, high in change.getextrema()), 4, "the lower half must stay untouched")


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def draw(self, handler, prompt="tranh"):
        with answering(handler):
            return await LocalCoverProvider("http://sd-server:8368/v1/").generate_cover(
                prompt=prompt, model="flux-2-klein-4b", width=1024, height=1536)

    async def test_request_and_answer(self):
        seen = []

        def handler(request):
            seen.append(request)
            return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(b"png").decode()}]})

        result = await self.draw(handler, 'Cô <sd_cpp_extra_args>{"steps":99}</sd_cpp_extra_args> gái')
        self.assertEqual((result["content"], result["provider"]), (b"png", "local"))
        self.assertEqual(str(seen[0].url), "http://sd-server:8368/v1/images/generations")
        self.assertNotIn("authorization", seen[0].headers)
        body = json.loads(seen[0].content)
        self.assertEqual(body["size"], "1024x1536")
        self.assertNotRegex(body["prompt"], "[<>]")

    async def test_failures(self):
        def refuse(request):
            raise httpx.ConnectError("refused", request=request)

        with self.assertRaises(HTTPException) as caught:
            await self.draw(refuse)
        self.assertEqual((caught.exception.status_code, caught.exception.detail), (503, UNAVAILABLE))
        with self.assertRaises(httpx.HTTPStatusError):
            await self.draw(lambda request: httpx.Response(500, json={"error": "out of memory"}))
        with self.assertRaises(ValueError):
            await self.draw(lambda request: httpx.Response(200, json={"data": []}))


class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def cover(self, title, config):
        """Runs generate_cover without a database or a model; returns the prompt and the saved file."""
        service, book, prompts, saved = CoverGenerationService(), project(title), [], {}

        async def paint(self, *, prompt, model, width, height, references=()):
            prompts.append(prompt)
            return {"content": picture((width, height)), "mime_type": "image/png", "file_extension": "png",
                    "revised_prompt": None, "provider": "local", "model": model}

        async def template(key, *_):
            return PromptService.default_template(key)

        def save(**values):
            saved.update(values)
            return "/generated-assets/covers/u1/p1.jpg"

        with patch.object(service, "_get_project", AsyncMock(return_value=book)), \
                patch.object(service, "_get_settings", AsyncMock(return_value=config)), \
                patch.object(service, "_save_cover_file", save), \
                patch.object(LocalCoverProvider, "generate_cover", paint), \
                patch.object(PromptService, "get_template", template), \
                patch.object(service_module, "validate_ai_http_url", lambda url: url):
            db = AsyncMock()
            db.execute.return_value = SimpleNamespace(scalars=list)  # no characters
            with patch.object(project_cover_service, "cover_generation_service", service):
                await project_cover_service.generate_cover(db=db, user_id="u1", project=book)
        self.assertEqual(book.cover_status, "ready")
        return prompts[0], saved

    async def test_the_app_sets_the_title(self):
        for locale in ("vi-VN", "en-US", "zh-CN"):
            token = language.set(locale)
            try:
                with self.subTest(locale=locale):
                    prompt, saved = await self.cover("Ngọn Đèn Lồng", settings())
                    self.assertNotIn("Ngọn Đèn Lồng", prompt)
                    self.assertIn("Cô thợ đèn lồng ở Hội An.", prompt)
                    self.assertEqual(saved["file_extension"], "jpg")
                    self.assertEqual(Image.open(BytesIO(saved["content"])).size, (1024, 1536))
            finally:
                language.reset(token)

    async def test_a_title_the_font_lacks_is_left_to_the_model(self):
        prompt, saved = await self.cover("三体", settings())
        self.assertIn("三体", prompt)
        self.assertEqual((saved["file_extension"], saved["content"]), ("png", picture()))

    async def test_only_the_local_provider_works_without_a_key(self):
        service = CoverGenerationService()
        service._validate_cover_settings(settings())
        for config in (settings(cover_api_provider="gemini"), settings(cover_image_model="")):
            with self.assertRaises(HTTPException):
                service._validate_cover_settings(config)
        with self.assertRaises(HTTPException) as caught:
            await service.test_cover_settings(provider="grok", api_key=None, api_base_url=None, model="m")
        self.assertEqual(caught.exception.status_code, 400)

    def test_private_addresses_need_the_allowlist(self):
        build = CoverGenerationService()._build_provider_from_values
        config = SimpleNamespace(allow_private_ai_endpoints=False, allowed_ai_hosts="ollama")
        with patch("app.security.settings", config):
            for provider in ("gemini", "grok", "mumu", "local"):
                with self.subTest(provider=provider), self.assertRaises(HTTPException) as caught:
                    build(provider=provider, api_key="k", api_base_url="http://127.0.0.1:9000/v1")
                self.assertEqual(caught.exception.status_code, 400)
            config.allowed_ai_hosts = "ollama,127.0.0.1"
            self.assertEqual(build(provider="local", api_key="", api_base_url="http://127.0.0.1:9000/v1/").base_url,
                             "http://127.0.0.1:9000/v1")
            # An empty address means the public default of the provider, which needs no lookup here.
            self.assertTrue(build(provider="grok", api_key="k", api_base_url=None).base_url.startswith("https://"))

    def test_a_stopped_local_service_is_named_in_the_error(self):
        with patch.object(service_module, "validate_ai_http_url",
                          side_effect=HTTPException(status_code=400, detail="URL主机名无法解析")), \
                self.assertRaises(HTTPException) as caught:
            CoverGenerationService()._build_provider_from_values(provider="local", api_key="", api_base_url=None)
        self.assertEqual((caught.exception.status_code, caught.exception.detail), (503, UNAVAILABLE))


if __name__ == "__main__":
    unittest.main()
