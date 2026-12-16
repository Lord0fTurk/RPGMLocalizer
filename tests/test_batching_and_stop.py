"""Regression tests: request chunking per engine, Gemini language, DeepL tags, Stop behaviour."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import types
import unittest

from aiohttp import web

from src.core.cache import reset_cache
from src.core.translation_pipeline import TranslationPipeline
from src.core.translators.base import TranslationResult
from src.core.translators.services import DeepLTranslator, OpenAICompatibleTranslator


def _requests(count: int) -> list[dict]:
    return [
        {"text": f"Sword number {i}", "source_lang": "en", "target_lang": "tr", "metadata": {"key": str(i)}}
        for i in range(count)
    ]


class ChunkingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.llm_sizes: list[int] = []
        self.deepl_sizes: list[int] = []
        self.deepl_texts: list[str] = []

        async def chat(request: web.Request) -> web.Response:
            payload = await request.json()
            items = json.loads(payload["messages"][1]["content"])
            self.llm_sizes.append(len(items))
            return web.json_response({"choices": [{"message": {"content": json.dumps([f"TR {x}" for x in items])}}]})

        async def deepl(request: web.Request) -> web.Response:
            form = await request.post()
            texts = form.getall("text")
            self.deepl_sizes.append(len(texts))
            self.deepl_texts.extend(texts)
            return web.json_response({"translations": [{"text": t} for t in texts]})

        app = web.Application()
        app.router.add_post("/v1/chat/completions", chat)
        app.router.add_post("/v2/translate", deepl)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.port = site._server.sockets[0].getsockname()[1]

    async def asyncTearDown(self) -> None:
        await self.runner.cleanup()

    async def test_llm_requests_respect_batch_size(self) -> None:
        translator = OpenAICompatibleTranslator(
            api_key="k", model="m", base_url=f"http://127.0.0.1:{self.port}/v1", batch_size=15, concurrency=4
        )
        results = await translator.translate_batch(_requests(100))
        await translator.close()
        self.assertEqual(len(results), 100)
        self.assertTrue(all(r.success for r in results))
        self.assertEqual(results[42].translated_text, "TR Sword number 42")
        self.assertTrue(self.llm_sizes and max(self.llm_sizes) <= 15, self.llm_sizes)
        self.assertEqual(sum(self.llm_sizes), 100)

    async def test_llm_progress_counts_every_request_once(self) -> None:
        translator = OpenAICompatibleTranslator(
            api_key="k", model="m", base_url=f"http://127.0.0.1:{self.port}/v1", batch_size=10
        )
        done: list[int] = []
        reqs = _requests(25) + [{"text": "\\C[2]", "metadata": {}}]
        await translator.translate_batch(reqs, progress_callback=done.append)
        await translator.close()
        self.assertEqual(sum(done), 26)

    async def test_deepl_requests_are_chunked_and_escaped(self) -> None:
        translator = DeepLTranslator(api_key="key")
        translator.base_url_paid = f"http://127.0.0.1:{self.port}/v2/translate"
        reqs = _requests(120)
        reqs[0]["text"] = "Salt & Pepper < 5 gold"
        results = await translator.translate_batch(reqs)
        await translator.close()
        self.assertEqual(len(results), 120)
        self.assertEqual(sum(self.deepl_sizes), 120)
        self.assertLessEqual(max(self.deepl_sizes), 50)
        self.assertIn("Salt &amp; Pepper &lt; 5 gold", self.deepl_texts)
        self.assertEqual(results[0].translated_text, "Salt & Pepper < 5 gold")

    def test_deepl_cleanup_keeps_closing_tag_slash(self) -> None:
        cleaned = DeepLTranslator._clean_deepl_rpgm_codes("< b >Merhaba</ b > <WordWrap>")
        self.assertEqual(cleaned, "<b>Merhaba</b> <WordWrap>")


class GeminiTests(unittest.IsolatedAsyncioTestCase):
    async def test_batch_uses_metadata_languages_and_chunks(self) -> None:
        from src.core import ai_translator

        if not ai_translator._GEMINI_AVAILABLE:
            self.skipTest("google-genai not installed")
        translator = ai_translator.GeminiTranslator(api_key="x", batch_size=10)
        prompts: list[str] = []
        sizes: list[int] = []

        def fake_config(**kwargs):
            prompts.append(kwargs["system_prompt"])

        translator._build_content_config = fake_config

        class Models:
            async def generate_content(self, **kwargs):
                contents = kwargs["contents"]
                count = contents.count("<t ") or contents.count("<item")
                sizes.append(count)
                raise RuntimeError("stop here")

        translator._client = types.SimpleNamespace(aio=types.SimpleNamespace(models=Models()))
        translator.set_fallback_translator(None)
        reqs = [
            {"text": f"line {i}", "metadata": {"source_lang": "ja", "target_lang": "tr"}} for i in range(35)
        ]
        await asyncio.wait_for(translator.translate_batch(reqs), 60)
        batch_prompts = [p for p in prompts if "from Japanese into Turkish" in p]
        self.assertTrue(batch_prompts)
        self.assertTrue(all("Turkish" in p and "Japanese" in p for p in batch_prompts), batch_prompts[0])


class StopTests(unittest.TestCase):
    def setUp(self) -> None:
        reset_cache()
        self.tmp = tempfile.mkdtemp(prefix="rpgml_stop_")
        self.addCleanup(reset_cache)

    def _pipeline(self) -> TranslationPipeline:
        return TranslationPipeline({
            "engine": "google", "project_path": self.tmp, "target_lang": "tr", "source_lang": "en",
            "cache_dir": os.path.join(self.tmp, "cache"), "backup_enabled": False,
        })

    def _entries(self, count: int) -> list[tuple[str, str, str, str]]:
        path = os.path.join(self.tmp, "Items.json")
        return [(path, f"{i}.description", f"Sword number {i} of fate", "description") for i in range(count)]

    def test_stop_keeps_finished_window_and_skips_next(self) -> None:
        pipeline = self._pipeline()
        pipeline.TRANSLATE_WINDOW_SIZE = 10
        calls: list[int] = []

        async def fake(requests, progress_callback=None):
            calls.append(len(requests))
            out = [
                TranslationResult(
                    original_text=r["text"], translated_text="TR " + r["text"], source_lang="en",
                    target_lang="tr", success=True, metadata=r["metadata"],
                )
                for r in requests
            ]
            pipeline.stop()  # Stop arrives while the first window is finishing
            return out

        pipeline.translator.translate_batch = fake
        results = pipeline._translate_entries(self._entries(40), "en", "tr")
        self.assertEqual(calls, [10], "later windows must not start after Stop")
        self.assertEqual(len(results), 10, "results of the finished window must be kept")
        for index in range(10):
            self.assertEqual(
                pipeline.cache.get(f"Sword number {index} of fate", "en", "tr"), f"TR Sword number {index} of fate"
            )

    def test_stop_cancels_in_flight_request(self) -> None:
        pipeline = self._pipeline()
        state = {"cancelled": False}

        async def slow(requests, progress_callback=None):
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                state["cancelled"] = True
                raise
            return []

        pipeline.translator.translate_batch = slow
        import threading
        import time

        threading.Timer(0.5, pipeline.stop).start()
        begin = time.monotonic()
        results = pipeline._translate_entries(self._entries(5), "en", "tr")
        self.assertLess(time.monotonic() - begin, 5, "Stop must interrupt a running request")
        self.assertTrue(state["cancelled"])
        self.assertEqual(results, {})


if __name__ == "__main__":
    unittest.main()
