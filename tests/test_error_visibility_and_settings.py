"""Regression tests: surfaced errors, effective settings, editor save/cancel, Phase-1 context."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path

from aiohttp import web
from PyQt6.QtCore import QCoreApplication, QObject

from src.core.cache import reset_cache
from src.core.translation_pipeline import TranslationPipeline
from src.core.translators.manager import create_translator
from src.core.translators.services import OpenAICompatibleTranslator

_APP = QCoreApplication.instance() or QCoreApplication([])


def _pipeline(tmp: str, **extra) -> TranslationPipeline:
    reset_cache()
    settings = {
        "engine": "google", "project_path": tmp, "target_lang": "tr", "source_lang": "en",
        "cache_dir": os.path.join(tmp, "cache"), "backup_enabled": False,
    }
    settings.update(extra)
    return TranslationPipeline(settings)


class PipelineVisibilityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.addCleanup(reset_cache)
        self.tmp = tempfile.mkdtemp(prefix="rpgml_vis_")
        data = Path(self.tmp, "data")
        data.mkdir()
        (data / "Items.json").write_text(json.dumps([None, {"id": 1, "name": "Potion", "description": "Heals you", "note": ""}]), encoding="utf-8")

    def test_unparseable_file_is_reported_in_the_log(self) -> None:
        import src.core.translation_pipeline as module

        class Broken:
            def extract_text(self, _path):
                raise ValueError("boom")

        pipeline = _pipeline(self.tmp)
        logs: list[tuple[str, str]] = []
        pipeline.log_message.connect(lambda level, msg: logs.append((level, msg)))
        original = module.get_parser
        module.get_parser = lambda *_a: Broken()
        try:
            pipeline._extract_all_text([os.path.join(self.tmp, "data", "Items.json")])
        finally:
            module.get_parser = original
        warnings = [msg for level, msg in logs if level == "warning"]
        self.assertTrue(any("Items.json" in msg and "boom" in msg for msg in warnings), warnings)
        self.assertTrue(any("could not be parsed" in msg for msg in warnings), warnings)

    def test_stop_during_parsing_reports_stopped_not_success(self) -> None:
        pipeline = _pipeline(self.tmp)
        results: list[tuple[bool, str]] = []
        pipeline.finished.connect(lambda ok, msg: results.append((ok, msg)))
        original = pipeline._extract_all_text

        def stop_then_extract(*args, **kwargs):
            pipeline.stop()
            return original(*args, **kwargs)

        pipeline._extract_all_text = stop_then_extract
        pipeline.run_pipeline()
        self.assertEqual(results, [(False, "Stopped by user")])


class SettingsWiringTests(unittest.TestCase):
    def test_persisted_timeout_and_retries_reach_the_translators(self) -> None:
        google = create_translator({"engine": "google", "request_timeout": 45, "max_retries": 5})
        self.assertEqual((google.timeout_seconds, google.max_retries), (45, 5))
        llm = create_translator({"engine": "openai", "request_timeout": 60, "max_retries": 2, "openai_api_key": "k"})
        self.assertEqual((llm.timeout_seconds, llm.max_retries), (60, 2))
        override = create_translator({"engine": "google", "timeout_seconds": 20, "request_timeout": 45})
        self.assertEqual(override.timeout_seconds, 20)

    def test_default_wrap_sliders_count_as_untouched_and_follow_font_metrics(self) -> None:
        from src.core.font_manager import FontMetrics
        from src.core.engine_profiler import ProjectProfile

        pipeline = _pipeline(tempfile.mkdtemp(), wordwrap_limit_standard=50, wordwrap_limit_portrait=38)
        profile = ProjectProfile.__new__(ProjectProfile)
        profile.window_width = 1280
        pipeline._project_profile = profile
        pipeline.log_message.connect(lambda *_a: None)
        pipeline._recalibrate_wordwrap_from_metrics(FontMetrics("Test", 20.0, 25.0, -6.0, 1000, 400))
        self.assertNotEqual(pipeline.settings["wordwrap_limit_standard"], 50)

        custom = _pipeline(tempfile.mkdtemp(), wordwrap_limit_standard=60, wordwrap_limit_portrait=40)
        custom._project_profile = profile
        custom.log_message.connect(lambda *_a: None)
        custom._recalibrate_wordwrap_from_metrics(FontMetrics("Test", 20.0, 25.0, -6.0, 1000, 400))
        self.assertEqual(custom.settings["wordwrap_limit_standard"], 60)


class LlmErrorAndContextTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.status = 401
        self.prompts: list[str] = []

        async def chat(request: web.Request) -> web.Response:
            payload = await request.json()
            self.prompts.append(payload["messages"][0]["content"])
            if self.status != 200:
                return web.Response(status=self.status, text='{"error":"Incorrect API key provided"}')
            items = json.loads(payload["messages"][1]["content"])
            return web.json_response({"choices": [{"message": {"content": json.dumps([f"TR {x}" for x in items])}}]})

        app = web.Application()
        app.router.add_post("/v1/chat/completions", chat)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.url = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}/v1"

    async def asyncTearDown(self) -> None:
        await self.runner.cleanup()

    async def test_bad_api_key_is_reported_once_with_its_reason(self) -> None:
        translator = OpenAICompatibleTranslator(api_key="bad", model="m", base_url=self.url, max_retries=3)
        results = await translator.translate_batch([{"text": "Hello there", "metadata": {}}])
        await translator.close()
        self.assertFalse(results[0].success)
        self.assertIn("HTTP 401", results[0].error)
        self.assertIn("API key", results[0].error)
        self.assertEqual(len(self.prompts), 1, "401 must not be retried")

    async def test_phase1_names_reach_the_system_prompt_only_when_relevant(self) -> None:
        self.status = 200
        translator = OpenAICompatibleTranslator(api_key="k", model="m", base_url=self.url)
        context = {"Potion": "İksir", "Dragon": "Ejderha"}
        await translator.translate_batch([
            {"text": "Drink the Potion now", "metadata": {"dynamic_context": context}},
        ])
        await translator.close()
        self.assertIn("Potion => İksir", self.prompts[0])
        self.assertNotIn("Dragon", self.prompts[0])


class EditorSaveTests(unittest.TestCase):
    def test_partial_save_failure_is_not_reported_as_success(self) -> None:
        from src.backend.editor_backend import EditorBackend
        from src.core.editor.editor_store import EditorStore

        class App(QObject):
            projectPath = ""

        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp, "data", "Items.json")
            good.parent.mkdir()
            good.write_text(json.dumps([None, {"id": 1, "name": "Potion", "description": "Heals", "note": ""}]), encoding="utf-8")
            missing = str(Path(tmp, "data", "Gone.json"))

            app_backend = App()
            app_backend.projectPath = tmp

            class Settings:
                def get_dict(self_inner):
                    return {"target_lang": "tr", "source_lang": "en", "mv_mz_patch_mode": False,
                            "cache_dir": os.path.join(tmp, "cache"), "use_cache": True}

            backend = EditorBackend(app_backend, Settings())
            store = EditorStore(":memory:")
            store.load_entries({
                str(good): [("1.description", "Heals", "description")],
                missing: [("1.description", "Gone", "description")],
            })
            for row in store.query_page()[0]:
                store.update_entry(row["id"], "Değiştirildi")
            backend._store = store
            backend._modified_count = 2
            outcomes: list[tuple[bool, str]] = []
            backend.saveFinished.connect(lambda ok, msg: outcomes.append((ok, msg)))
            backend.saveChanges()
            reset_cache()
            self.assertEqual(len(outcomes), 1)
            self.assertFalse(outcomes[0][0], outcomes)
            self.assertIn("Gone.json", outcomes[0][1])
            self.assertEqual(store.get_stats()["modified"], 1, "unsaved edit must stay pending")

    def test_project_change_cancels_running_auto_translate(self) -> None:
        from src.backend.editor_backend import EditorBackend
        from PyQt6.QtCore import QObject

        class App(QObject):
            projectPath = ""

        class Worker:
            cancelled = False
            waited = False

            def isRunning(self_inner) -> bool:
                return True

            def cancel(self_inner) -> None:
                self_inner.cancelled = True

            def wait(self_inner, _ms: int) -> bool:
                self_inner.waited = True
                return True

        backend = EditorBackend(App(), object())
        worker = Worker()
        backend._auto_translate_worker = worker
        backend._is_auto_translating = True
        backend._on_project_path_changed("elsewhere")
        self.assertTrue(worker.cancelled and worker.waited)
        self.assertFalse(backend._is_auto_translating)
        self.assertIsNone(backend._auto_translate_worker)


if __name__ == "__main__":
    unittest.main()
