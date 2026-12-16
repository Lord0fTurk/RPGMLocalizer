"""Sampling-parameter learning, 429 cooldown and honest failure results for the OpenAI-style engines."""
from __future__ import annotations

import asyncio
import types
import unittest

from src.core import ai_translator
from src.core.ai_translator import OpenAITranslator


def _status_error(status: int, text: str, headers: dict | None = None):
    response = types.SimpleNamespace(status_code=status, headers=headers or {}, request=None)
    err = ai_translator.APIStatusError.__new__(ai_translator.APIStatusError)
    Exception.__init__(err, text)
    err.status_code = status
    err.response = response
    return err


def _ok(text: str):
    msg = types.SimpleNamespace(content=text)
    return types.SimpleNamespace(choices=[types.SimpleNamespace(finish_reason="stop", message=msg)])


class FakeClient:
    def __init__(self, script):
        self.script = list(script)
        self.calls: list[dict] = []
        self.chat = types.SimpleNamespace(completions=types.SimpleNamespace(create=self.create))

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make(script, **kw):
    t = OpenAITranslator(api_key="k", model=kw.pop("model", "gpt-4o-mini"), **kw)
    t._client = FakeClient(script)
    return t


@unittest.skipUnless(ai_translator._OPENAI_AVAILABLE, "openai not installed")
class CallRobustnessTests(unittest.IsolatedAsyncioTestCase):
    async def test_temperature_rejection_is_learned_once(self) -> None:
        t = make([_status_error(400, "Unsupported value: 'temperature' does not support 0.2"), _ok("hi"), _ok("again")])
        self.assertEqual(await t._call_api("sys", "x"), "hi")
        self.assertIn("temperature", t._client.calls[0])
        self.assertNotIn("temperature", t._client.calls[1])
        await t._call_api("sys", "y")
        self.assertNotIn("temperature", t._client.calls[2])

    async def test_official_openai_uses_max_completion_tokens(self) -> None:
        t = make([_ok("hi")])
        await t._call_api("sys", "x")
        self.assertIn("max_completion_tokens", t._client.calls[0])
        self.assertNotIn("max_tokens", t._client.calls[0])

    async def test_compatible_server_keeps_max_tokens_until_told_otherwise(self) -> None:
        t = make([_status_error(400, "use max_completion_tokens instead"), _ok("hi")], base_url="http://localhost:1234/v1")
        await t._call_api("sys", "x")
        self.assertIn("max_tokens", t._client.calls[0])
        self.assertIn("max_completion_tokens", t._client.calls[1])

    async def test_empty_account_is_not_retried_and_reports_credit(self) -> None:
        t = make([_status_error(429, "insufficient_quota: you exceeded your quota")])
        self.assertIsNone(await t._call_api("sys", "x"))
        self.assertEqual(len(t._client.calls), 1)
        self.assertTrue(t._last_call_quota_exceeded)

    async def test_rate_limit_waits_for_the_cooldown(self) -> None:
        t = make([_status_error(429, "slow down", {"retry-after": "0.3"}), _ok("ok")])
        loop = asyncio.get_running_loop()
        start = loop.time()
        self.assertEqual(await t._call_api("sys", "x"), "ok")
        self.assertGreaterEqual(loop.time() - start, 0.25)

    async def test_failed_request_is_reported_not_silently_skipped(self) -> None:
        t = make([_status_error(401, "bad key")])
        res = await t.translate_single({"text": "Hello", "metadata": {"source_lang": "en", "target_lang": "tr"}})
        self.assertFalse(res.success)
        self.assertIn("401", res.error or "")


if __name__ == "__main__":
    unittest.main()


class PipelineFatalErrorTests(unittest.TestCase):
    def test_fatal_error_markers_match_what_the_engine_reports(self) -> None:
        from src.core.translation_pipeline import TranslationPipeline

        t = OpenAITranslator(api_key="k")
        for marker_error in (
            t._describe_api_error(_status_error(401, "bad key")),
            t._describe_api_error(_status_error(402, "pay up")),
        ):
            self.assertTrue(any(m in marker_error for m in TranslationPipeline.FATAL_AI_ERRORS), marker_error)
