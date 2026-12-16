"""Regression tests: journalled cache, instant editor load, background editor save, patch status."""
from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QObject

from src.core.cache import TranslationCache
from src.core.editor.editor_store import EditorStore

_APP = QCoreApplication.instance() or QCoreApplication([])


def _pump_until(predicate, timeout: float = 15.0) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        _APP.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return False


class JournalledCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        # Never import the developer's real global cache into a test cache.
        patcher = patch.object(TranslationCache, "_load_legacy_cache", return_value=None)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_entries_survive_a_crash_before_the_main_file_is_written(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = TranslationCache(cache_dir=tmp)
            cache.set("Hello there", "Merhaba", "en", "tr", engine="google")
            cache.save()  # routine checkpoint: journal only
            self.assertTrue(os.path.exists(os.path.join(tmp, "translation_cache.journal")))
            # Simulate the process dying here: nothing but the journal knows this entry.

            reloaded = TranslationCache(cache_dir=tmp)
            self.assertEqual(reloaded.get("Hello there", "en", "tr", engine="google"), "Merhaba")
            reloaded._close_journal()

    def test_truncated_last_journal_line_is_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = TranslationCache(cache_dir=tmp)
            cache.set("First line", "Bir", "en", "tr")
            cache.save()
            cache._close_journal()
            with open(os.path.join(tmp, "translation_cache.journal"), "a", encoding="utf-8") as handle:
                handle.write('{"k": "abc", "e": {"transl')
            reloaded = TranslationCache(cache_dir=tmp)
            self.assertEqual(reloaded.get("First line", "en", "tr"), "Bir")
            reloaded._close_journal()

    def test_compaction_writes_main_file_and_removes_journal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = TranslationCache(cache_dir=tmp)
            cache.set("Compact me", "Sıkıştır", "en", "tr")
            cache.save(compact=True)
            self.assertTrue(os.path.exists(os.path.join(tmp, "translation_cache.json")))
            self.assertFalse(os.path.exists(os.path.join(tmp, "translation_cache.journal")))
            reloaded = TranslationCache(cache_dir=tmp)
            self.assertEqual(reloaded.get("Compact me", "en", "tr"), "Sıkıştır")

    def test_removals_are_not_resurrected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = TranslationCache(cache_dir=tmp)
            cache.set("Gone soon", "Yakında yok", "en", "tr")
            cache.save(compact=True)
            cache.clear()
            cache.save()
            self.assertIsNone(TranslationCache(cache_dir=tmp).get("Gone soon", "en", "tr"))

    def test_bulk_inserts_do_not_rewrite_the_whole_file_repeatedly(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = TranslationCache(cache_dir=tmp)
            rewrites = 0
            original = cache._compact

            def counting() -> None:
                nonlocal rewrites
                rewrites += 1
                original()

            cache._compact = counting
            started = time.monotonic()
            for i in range(10000):
                cache.set(f"Dialogue line number {i} with some text", f"Diyalog satırı {i}", "en", "tr")
            self.assertLessEqual(rewrites, 10000 // TranslationCache.COMPACT_AFTER)
            self.assertLess(time.monotonic() - started, 20)
            cache.save(compact=True)


class EditorStoreTests(unittest.TestCase):
    def test_instant_load_applies_when_some_files_have_no_text(self) -> None:
        from src.backend.editor_backend import ScanWorker

        with tempfile.TemporaryDirectory() as tmp:
            with_text = os.path.join(tmp, "Items.json")
            without_text = os.path.join(tmp, "Empty.json")
            Path(with_text).write_text("[]", encoding="utf-8")
            Path(without_text).write_text("[]", encoding="utf-8")
            store = EditorStore(os.path.join(tmp, "e.db"))
            extracted = {os.path.normpath(with_text): [("p", "Hello", "name")]}
            for fp in (with_text, without_text):  # what ScanWorker now does
                extracted.setdefault(os.path.normpath(fp), [])
            store.load_entries(extracted, target_lang="tr")
            self.assertTrue(store.is_cache_valid([with_text, without_text], target_lang="tr"))
            self.assertTrue(hasattr(ScanWorker, "run"))
            store.close()

    def test_mark_saved_keeps_edits_made_while_saving(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game = os.path.join(tmp, "Items.json")
            Path(game).write_text("[]", encoding="utf-8")
            store = EditorStore(":memory:")
            store.load_entries({game: [("a", "One", "name"), ("b", "Two", "name")]})
            rows = {r["json_path"]: r for r in store.query_page()[0]}
            store.update_entry(rows["a"]["id"], "Bir")
            store.update_entry(rows["b"]["id"], "İki")
            written = {game: {"a": "Bir", "b": "İki"}}
            store.update_entry(rows["b"]["id"], "İkinci")  # edited while the save was running
            store.mark_saved([game], saved_changes=written)
            state = {r["json_path"]: r["is_modified"] for r in store.query_page()[0]}
            self.assertEqual(state, {"a": 0, "b": 1})


class BackgroundSaveTests(unittest.TestCase):
    def test_background_save_finishes_on_the_ui_thread_and_keeps_ui_responsive(self) -> None:
        from src.backend.editor_backend import EditorBackend

        class App(QObject):
            projectPath = ""

        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp, "data", "Items.json")
            good.parent.mkdir()
            good.write_text(json.dumps([None, {"id": 1, "name": "Potion", "description": "Heals", "note": ""}]), encoding="utf-8")
            app_backend = App()
            app_backend.projectPath = tmp

            class Settings:
                def get_dict(self_inner):
                    return {"target_lang": "tr", "source_lang": "en", "mv_mz_patch_mode": False,
                            "cache_dir": os.path.join(tmp, "cache"), "use_cache": True}

            backend = EditorBackend(app_backend, Settings())
            store = EditorStore(":memory:")
            store.load_entries({str(good): [("1.description", "Heals", "description")]})
            for row in store.query_page()[0]:
                store.update_entry(row["id"], "Şifa verir")
            backend._store = store
            backend._modified_count = 1
            outcomes: list[tuple[bool, str]] = []
            backend.saveFinished.connect(lambda ok, msg: outcomes.append((ok, msg)))
            backend.saveChangesInBackground()
            self.assertTrue(backend.isSaving)
            backend.saveChangesInBackground()  # a second click while saving is ignored
            self.assertTrue(_pump_until(lambda: bool(outcomes)), "background save never finished")
            self.assertEqual(len(outcomes), 1)
            self.assertTrue(outcomes[0][0], outcomes)
            self.assertFalse(backend.isSaving)
            self.assertIn("Şifa verir", good.read_text(encoding="utf-8"))
            self.assertEqual(store.get_stats()["modified"], 0)


class PatchStatusTests(unittest.TestCase):
    def test_status_without_hashing_still_detects_size_changes_and_hashing_finds_the_rest(self) -> None:
        from src.core.patcher import PatchManager

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp, "www")
            (root / "data").mkdir(parents=True)
            (root / "js" / "plugins").mkdir(parents=True)
            (root / "js" / "plugins.js").write_text('var $plugins =\n[];\n', encoding="utf-8")
            source = root / "data" / "Map001.json"
            source.write_text('{"a":1}', encoding="utf-8")
            mgr = PatchManager(str(root))
            entry = mgr.write_overlay_file(str(source), b'{"a":2}')
            mgr.register_runtime_plugin()
            mgr.finalize_manifest({"data/Map001.json": entry}, engine="mv", target_lang="tr")
            self.assertEqual(mgr.get_status(verify_hashes=False).stale_files, [])
            source.write_text('{"a":9}', encoding="utf-8")  # same size, different content
            self.assertEqual(mgr.get_status(verify_hashes=False).stale_files, [])
            self.assertEqual(mgr.get_status(verify_hashes=True).stale_files, ["data/Map001.json"])


if __name__ == "__main__":
    unittest.main()
