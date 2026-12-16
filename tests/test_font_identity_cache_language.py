"""Regression tests: patch font hooks, project ids, engine-scoped cache, target-language switches."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from src.core.cache import TranslationCache
from src.core.editor.editor_store import EditorStore
from src.core.patcher import PatchManager
from src.core.patcher.patch_manifest import load_manifest
from src.utils.app_paths import get_project_id

FONT_NODE_SCRIPT = r"""
const fs = require('fs');
const vm = require('vm');
const code = fs.readFileSync(process.argv[1], 'utf8');
const styles = [];
const log = { loadFont: null, startLoading: null };
const sandbox = {
    window: { location: { protocol: 'file:', pathname: '/index.html', href: 'file:///index.html' } },
    document: {
        head: { appendChild(el) { styles.push(el.textContent); } },
        createElement() { return {}; },
    },
    Graphics: { loadFont(name, url) { log.loadFont = [name, url]; } },
    XMLHttpRequest: function () {},
    require: (id) => require(id),
    process: { platform: process.platform, cwd: () => process.argv[2] },
    Map, Set, Object, Array, JSON, RegExp, String, Boolean, Error, setTimeout, decodeURIComponent, encodeURI, console,
};
if (process.argv[3] === 'mz') {
    sandbox.Utils = { RPGMAKER_NAME: 'MZ' };
    sandbox.FontManager = { startLoading(family, url) { log.startLoading = [family, url]; } };
}
sandbox.globalThis = sandbox;
vm.runInNewContext(code, sandbox);
sandbox.Graphics.loadFont('GameFont', 'fonts/mplus.ttf');
if (sandbox.FontManager) sandbox.FontManager.startLoading('rmmz-mainfont', 'fonts/mplus.ttf');
process.stdout.write(JSON.stringify({ styles, log }));
"""


def _make_web_root(root: Path) -> Path:
    (root / "data").mkdir(parents=True)
    (root / "js" / "plugins").mkdir(parents=True)
    (root / "js" / "plugins.js").write_text('var $plugins =\n[{"name":"Foo","status":true,"description":"","parameters":{"a":"Hi"}}];\n', encoding="utf-8")
    for name in ("Map001.json", "Map002.json"):
        (root / "data" / name).write_text("{}", encoding="utf-8")
    return root


class PatchFontTests(unittest.TestCase):
    def _run(self, engine: str) -> dict:
        if not shutil.which("node"):
            self.skipTest("Node.js not installed")
        with tempfile.TemporaryDirectory() as tmp:
            www = _make_web_root(Path(tmp) / "www")
            font = Path(tmp) / "Noto Sans.ttf"
            font.write_bytes(b"FAKE_TTF")
            mgr = PatchManager(str(www))
            font_rel = mgr.install_font(str(font))
            mgr.register_runtime_plugin()
            mgr.finalize_manifest({}, engine=engine, target_lang="tr", font_file=font_rel, font_family="Noto Sans")
            proc = subprocess.run(
                ["node", "-e", FONT_NODE_SCRIPT, str(mgr.runtime_plugin_path), str(www), engine],
                capture_output=True, encoding="utf-8", timeout=15, check=False,
            )
            self.assertEqual(0, proc.returncode, msg=proc.stderr)
            return json.loads(proc.stdout)

    def test_font_is_registered_under_the_games_family_names(self) -> None:
        data = self._run("mv")
        css = "\n".join(data["styles"])
        self.assertIn("font-family: 'GameFont'", css)
        self.assertIn("Noto%20Sans.ttf", css)
        self.assertEqual(data["log"]["loadFont"], ["GameFont", "rpgmlocalizer_patch/fonts/Noto%20Sans.ttf"])

    def test_mz_main_font_loader_is_redirected(self) -> None:
        data = self._run("mz")
        self.assertIn("font-family: 'rmmz-mainfont'", "\n".join(data["styles"]))
        self.assertEqual(data["log"]["startLoading"], ["rmmz-mainfont", "rpgmlocalizer_patch/fonts/Noto%20Sans.ttf"])


class ProjectIdTests(unittest.TestCase):
    def _game(self, package: dict, title: str) -> str:
        root = tempfile.mkdtemp(prefix="rpgml_pid_")
        self.addCleanup(shutil.rmtree, root, True)
        os.makedirs(os.path.join(root, "data"))
        Path(root, "package.json").write_text(json.dumps(package), encoding="utf-8")
        Path(root, "data", "System.json").write_text(json.dumps({"gameTitle": title}), encoding="utf-8")
        return root

    def test_template_package_names_do_not_merge_different_games(self) -> None:
        for name in ("rmmz-game", "KADOKAWA/RMMV"):
            package = {"name": name, "window": {"title": ""}}
            first = get_project_id(self._game(package, "Alpha Quest"))
            second = get_project_id(self._game(package, "Beta Saga"))
            self.assertNotEqual(first, second, name)
            self.assertEqual(first, "Alpha Quest")

    def test_window_title_and_custom_names_still_win(self) -> None:
        self.assertEqual(get_project_id(self._game({"name": "x", "window": {"title": "Real Title"}}, "Other")), "Real Title")
        self.assertEqual(get_project_id(self._game({"name": "my-unique-rpg"}, "Other")), "my-unique-rpg")


class EngineScopedCacheTests(unittest.TestCase):
    def test_entries_from_another_engine_are_ignored(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = TranslationCache(cache_dir=tmp)
            cache.set("Good morning everyone", "GOOGLE", "en", "tr", engine="google")
            self.assertEqual(cache.get("Good morning everyone", "en", "tr", engine="google"), "GOOGLE")
            self.assertIsNone(cache.get("Good morning everyone", "en", "tr", engine="openai"))
            self.assertEqual(cache.get("Good morning everyone", "en", "tr"), "GOOGLE")

    def test_untagged_entries_match_every_engine(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cache = TranslationCache(cache_dir=tmp)
            cache.set("Manual edit text", "ELLE", "en", "tr")
            self.assertEqual(cache.get("Manual edit text", "en", "tr", engine="openai"), "ELLE")


class PipelineEngineSwitchTests(unittest.TestCase):
    def test_switching_engine_retranslates_instead_of_reusing_old_engine_output(self) -> None:
        from src.core.cache import reset_cache
        from src.core.translation_pipeline import TranslationPipeline
        from src.core.translators.base import TranslationResult

        with tempfile.TemporaryDirectory() as tmp:
            def make(engine: str) -> TranslationPipeline:
                reset_cache()
                return TranslationPipeline({
                    "engine": engine, "openai_api_key": "k", "project_path": tmp, "target_lang": "tr",
                    "source_lang": "en", "cache_dir": os.path.join(tmp, "cache"), "backup_enabled": False,
                })

            entries = [(os.path.join(tmp, "Items.json"), "0.description", "Good morning everyone", "description")]
            google = make("google")
            google.cache.set("Good morning everyone", "GOOGLE", "en", "tr", engine="google")
            google.cache.save()

            llm = make("openai")
            calls: list[int] = []

            async def fake(requests, progress_callback=None):
                calls.append(len(requests))
                return [
                    TranslationResult(original_text=r["text"], translated_text="LLM", source_lang="en",
                                      target_lang="tr", success=True, metadata=r["metadata"])
                    for r in requests
                ]

            llm.translator.translate_batch = fake
            result = llm._translate_entries(entries, "en", "tr")
            self.assertEqual(calls, [1])
            self.assertEqual(list(result.values()), ["LLM"])
            reset_cache()


class TargetLanguageSwitchTests(unittest.TestCase):
    def _publish(self, mgr: PatchManager, root: Path, files: list[str], lang: str, ui: dict[str, str], *, replace: bool) -> None:
        entries = {
            name: mgr.write_overlay_file(str(root / name), json.dumps({"lang": lang}).encode())
            for name in files
        }
        ui_rel = mgr.write_ui_strings(ui, replace=replace)
        mgr.register_runtime_plugin()
        mgr.finalize_manifest(entries, engine="mz", target_lang=lang, ui_strings_file=ui_rel, replace_content=replace)
        if replace:
            mgr.prune_unreferenced()

    def test_patch_does_not_mix_languages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_web_root(Path(tmp) / "www")
            mgr = PatchManager(str(root))
            self._publish(mgr, root, ["data/Map001.json", "data/Map002.json"], "tr", {"Save": "Kaydet", "Load": "Yükle"}, replace=False)
            self._publish(mgr, root, ["data/Map001.json"], "de", {"Save": "Speichern"}, replace=True)
            manifest = load_manifest(str(root))
            self.assertEqual(manifest.target_lang, "de")
            self.assertEqual(sorted(manifest.overlay), ["data/Map001.json"])
            self.assertEqual(mgr.read_ui_strings(), {"Save": "Speichern"})
            self.assertFalse((Path(mgr.overlay_dir) / "data" / "Map002.json").exists())

    def test_stale_plugin_params_are_dropped_on_language_switch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_web_root(Path(tmp) / "www")
            mgr = PatchManager(str(root))
            original = [{"name": "Foo", "parameters": {"a": "Hi"}}]
            params = mgr.write_plugin_params([{"name": "Foo", "parameters": {"a": "Merhaba"}}], original)
            mgr.register_runtime_plugin()
            mgr.finalize_manifest({}, engine="mz", target_lang="tr", plugin_params_file=params)
            self.assertIsNone(mgr.write_plugin_params([], original, replace=True))
            mgr.finalize_manifest({}, engine="mz", target_lang="de", replace_content=True)
            mgr.prune_unreferenced()
            self.assertFalse((Path(mgr.patch_dir) / "plugin_params.json").exists())
            self.assertIsNone(load_manifest(str(root)).plugin_params_file)

    def test_editor_cache_is_rejected_for_another_language(self) -> None:
        class Resolver:
            def get(self, *_args, **_kwargs):
                return "Merhaba"

        with tempfile.TemporaryDirectory() as tmp:
            game_file = os.path.join(tmp, "Map001.json")
            Path(game_file).write_text("{}", encoding="utf-8")
            store = EditorStore(os.path.join(tmp, "editor.db"))
            store.load_entries({game_file: [("p", "Hello", "name")]}, cache_resolver=Resolver(), target_lang="tr")
            self.assertTrue(store.is_cache_valid([game_file], target_lang="tr"))
            self.assertFalse(store.is_cache_valid([game_file], target_lang="de"))
            store.close()

    def test_unsaved_edits_do_not_cross_languages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            game_file = os.path.join(tmp, "Map001.json")
            Path(game_file).write_text("{}", encoding="utf-8")
            store = EditorStore(os.path.join(tmp, "editor.db"))
            store.load_entries({game_file: [("p", "Hello", "name")]}, target_lang="tr")
            row = store.query_page()[0][0]
            store.update_entry(row["id"], "Merhaba dünya")
            store.load_entries({game_file: [("p", "Hello", "name")]}, target_lang="tr")
            self.assertEqual(store.query_page()[0][0]["translated_text"], "Merhaba dünya")
            store.load_entries({game_file: [("p", "Hello", "name")]}, target_lang="de")
            after = store.query_page()[0][0]
            self.assertEqual(after["translated_text"], "Hello")
            self.assertEqual(after["is_modified"], 0)
            store.close()


if __name__ == "__main__":
    unittest.main()
