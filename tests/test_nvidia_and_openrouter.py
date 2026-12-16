"""NVIDIA Riva and OpenRouter engines against local fake servers."""
from __future__ import annotations

import json
import re
import unittest

from aiohttp import web
from aiohttp.test_utils import TestServer

from src.core.translators.manager import create_translator
from src.core.translators.nvidia import NvidiaTranslator, riva_language_code, riva_pair
from src.core.translators.services import OPENROUTER_DEFAULT_MODEL, OpenRouterTranslator

TAG = re.compile(r"<s(\d+)>(.*?)</s\1>", re.S)


async def serve(handler) -> TestServer:
    app = web.Application()
    app.router.add_post("/v1/chat/completions", handler)
    server = TestServer(app)
    await server.start_server()
    return server


def completion(text: str) -> web.Response:
    return web.json_response({"choices": [{"finish_reason": "stop", "message": {"content": text}}]})


class NvidiaTests(unittest.IsolatedAsyncioTestCase):
    def test_language_codes(self) -> None:
        self.assertEqual(riva_language_code("tr"), "tr")
        self.assertEqual(riva_language_code("pt"), "pt-BR")
        self.assertIsNone(riva_language_code("xx"))
        self.assertEqual(riva_pair("en", "es-ES"), "en-es")

    async def _make(self, handler) -> tuple[NvidiaTranslator, TestServer, list[dict]]:
        calls: list[dict] = []

        async def wrapped(request: web.Request) -> web.Response:
            body = await request.json()
            calls.append(body)
            return await handler(body)

        server = await serve(wrapped)
        t = NvidiaTranslator(api_key="nvapi-x", base_url=str(server.make_url("/v1")))
        t.limiter.rpm = 100000  # no pacing in tests
        t.sleep = lambda *_: __import__("asyncio").sleep(0)
        return t, server, calls

    async def test_lines_share_one_request_and_codes_survive(self) -> None:
        async def handler(body: dict) -> web.Response:
            user = body["messages"][1]["content"]
            out = " ".join(f"<s{k}>[{v.upper()}]</s{k}>" for k, v in TAG.findall(user))
            return completion(out)

        t, server, calls = await self._make(handler)
        try:
            reqs = [{"text": f"\\C[2]line {i}\\C[0]", "metadata": {"source_lang": "en", "target_lang": "tr"}} for i in range(6)]
            res = await t.translate_batch(reqs)
        finally:
            await t.close()
            await server.close()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["messages"][0]["content"], "en-tr")
        self.assertTrue(all(r.success for r in res), [r.error for r in res])
        self.assertEqual(res[3].translated_text, "[\\C[2]LINE 3\\C[0]]")

    async def test_multiline_text_is_split_and_rejoined(self) -> None:
        async def handler(body: dict) -> web.Response:
            user = body["messages"][1]["content"]
            return completion(" ".join(f"<s{k}>{v}!</s{k}>" for k, v in TAG.findall(user)))

        t, server, _ = await self._make(handler)
        try:
            res = await t.translate_batch([{"text": "one\ntwo", "source_lang": "en", "target_lang": "tr"}])
        finally:
            await t.close()
            await server.close()
        self.assertEqual(res[0].translated_text, "one!\ntwo!")

    async def test_a_missing_line_is_asked_again_alone(self) -> None:
        async def handler(body: dict) -> web.Response:
            user = body["messages"][1]["content"]
            tags = TAG.findall(user)
            if len(tags) > 1:  # drop the middle line from group replies
                return completion(" ".join(f"<s{k}>{v}</s{k}>" for k, v in tags if k != "1"))
            return completion(user.upper())

        t, server, calls = await self._make(handler)
        try:
            reqs = [{"text": w, "source_lang": "en", "target_lang": "tr"} for w in ("aa", "bb", "cc")]
            res = await t.translate_batch(reqs)
        finally:
            await t.close()
            await server.close()
        self.assertEqual([r.translated_text for r in res], ["aa", "BB", "cc"])
        self.assertEqual(len(calls), 2)

    async def test_rejected_key_stops_everything(self) -> None:
        async def handler(body: dict) -> web.Response:
            return web.Response(status=401, text="bad key")

        t, server, calls = await self._make(handler)
        try:
            reqs = [{"text": f"x{i}", "source_lang": "en", "target_lang": "tr"} for i in range(40)]
            res = await t.translate_batch(reqs)
        finally:
            await t.close()
            await server.close()
        self.assertTrue(all(not r.success for r in res))
        self.assertIn("HTTP 401", res[0].error or "")
        self.assertLessEqual(len(calls), 3)  # only the requests already in flight

    async def test_unsupported_target_language_fails_cleanly(self) -> None:
        t = NvidiaTranslator(api_key="k")
        res = await t.translate_batch([{"text": "hi", "source_lang": "en", "target_lang": "xx"}])
        self.assertFalse(res[0].success)
        self.assertIn("does not support", res[0].error or "")
        await t.close()

    def test_factory_builds_the_engine(self) -> None:
        t = create_translator({"engine": "nvidia", "nvidia_api_key": "nvapi-x"})
        self.assertIsInstance(t, NvidiaTranslator)


class OpenRouterTests(unittest.IsolatedAsyncioTestCase):
    def test_factory_and_default_model(self) -> None:
        t = create_translator({"engine": "openrouter", "openrouter_api_key": "k", "openrouter_model": "gpt-4o"})
        self.assertIsInstance(t, OpenRouterTranslator)
        self.assertEqual(t.model, OPENROUTER_DEFAULT_MODEL)  # not a vendor/model id
        self.assertTrue(t.endpoint.startswith("https://openrouter.ai/api/v1"))
        custom = create_translator({"engine": "openrouter", "openrouter_model": "anthropic/claude-sonnet"})
        self.assertEqual(custom.model, "anthropic/claude-sonnet")

    async def test_reasoning_is_turned_off_and_dropped_when_refused(self) -> None:
        bodies: list[dict] = []

        async def handler(request: web.Request) -> web.Response:
            body = await request.json()
            bodies.append(body)
            if "reasoning" in body:
                return web.Response(status=400, text="reasoning not supported")
            return completion(json.dumps(["Merhaba"]))

        server = await serve(handler)
        try:
            t = OpenRouterTranslator(api_key="k", model="a/b", base_url=str(server.make_url("/v1")))
            res = await t.translate_batch([{"text": "Hello", "source_lang": "en", "target_lang": "tr"}])
            again = await t.translate_batch([{"text": "Hi", "source_lang": "en", "target_lang": "tr"}])
        finally:
            await t.close()
            await server.close()
        self.assertEqual(res[0].translated_text, "Merhaba")
        self.assertEqual(again[0].translated_text, "Merhaba")
        self.assertEqual(bodies[0]["reasoning"], {"effort": "none"})
        self.assertNotIn("reasoning", bodies[1])
        self.assertNotIn("reasoning", bodies[2])  # remembered for the next request


if __name__ == "__main__":
    unittest.main()
