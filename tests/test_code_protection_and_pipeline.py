"""Tests for unified RPGM code protection, glossary matching, Google remnants, and pipeline hardening."""
from __future__ import annotations

import asyncio
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any

from src.core.cache import reset_cache
from src.core.editor.syntax_checker import extract_escape_codes, validate_codes
from src.core.glossary import Glossary
from src.core.parsers.json_parser import JsonParser
from src.core.syntax_guard_rpgm import (
    _compute_salt,
    _stage45_positional_recovery,
    protect_rpgm_syntax,
    restore_rpgm_syntax,
)
from src.core.text_segmenter import (
    SegmentType,
    clean_text,
    reassemble,
    segment_text,
)
from src.core.translation_pipeline import TranslationPipeline
from src.core.translation_quality import translation_issues
from src.core.translators.base import BaseTranslator, TranslationResult
from src.core.translators.google import GoogleTranslator


class _MergedFailThenRetryTranslator(BaseTranslator):
    """Fake translator that fails merged chunks and translates unmerged entries."""

    def __init__(self) -> None:
        super().__init__()
        self.batch_size = 10
        self.seen_merged_flags: list[bool] = []

    async def translate_batch(self, requests, progress_callback=None):
        results: list[TranslationResult] = []
        for req in requests:
            meta = req.get("metadata", {})
            is_merged = bool(meta.get("is_merged"))
            self.seen_merged_flags.append(is_merged)
            orig = meta.get("original_text") or req["text"]
            if is_merged:
                results.append(
                    TranslationResult(
                        original_text=orig,
                        translated_text=orig,
                        source_lang="en",
                        target_lang="tr",
                        success=False,
                        error="simulated merged failure",
                        metadata=meta,
                    )
                )
            else:
                results.append(
                    TranslationResult(
                        original_text=orig,
                        translated_text=f"TR:{req['text']}",
                        source_lang="en",
                        target_lang="tr",
                        success=True,
                        metadata=meta,
                    )
                )
        if progress_callback:
            progress_callback(len(results))
        return results

    async def close(self) -> None:
        return


class _CorruptListJsonParser:
    """Fake parser whose output structurally mutates JSON list length."""

    def apply_translation(self, fp: str, changes: dict, original_data: Any = None):
        return []


class _CorruptWolfParser:
    """Fake parser returning corrupted binary bytes for a .mps file."""

    def apply_translation(self, fp: str, changes: dict, original_data: Any = None):
        return b"NOT_A_VALID_WOLF_MAP"


class CodeProtectionAndPipelineTests(unittest.TestCase):
    def tearDown(self) -> None:
        reset_cache()

    def test_plain_ui_brackets_are_translatable_while_flavor_tags_stay_protected(self) -> None:
        src = "[Quest Completed] You earned 100 G."
        segs = segment_text(src)
        self.assertEqual([(SegmentType.TEXT, src)], [(s.type, s.content) for s in segs])

        protected, token_map = protect_rpgm_syntax(src)
        self.assertEqual(src, protected)
        self.assertEqual({}, token_map)

        self.assertEqual([], extract_escape_codes(src))
        self.assertEqual([], validate_codes(src, "[Görev Tamamlandı] 100 G kazandın."))
        self.assertEqual([], translation_issues(src, "[Görev Tamamlandı] 100 G kazandın."))

        flavor = "[sad]Wait for me!"
        self.assertEqual(["[sad]"], extract_escape_codes(flavor))
        flavor_clean, flavor_segs = clean_text(flavor)
        self.assertEqual("Wait for me!", flavor_clean)
        self.assertEqual("[sad]Beni bekle!", reassemble("Beni bekle!", flavor_segs))

    def test_speaker_wrappers_split_for_translation_while_fn_hc_remain_atomic(self) -> None:
        jp_line = r"\n<村人A>こんにちは"
        segs = segment_text(jp_line, merge_adjacent_codes=False)
        self.assertEqual(
            [
                (SegmentType.CODE, r"\n<"),
                (SegmentType.TEXT, "村人A"),
                (SegmentType.CODE, ">"),
                (SegmentType.TEXT, "こんにちは"),
            ],
            [(s.type, s.content) for s in segs],
        )

        clean_jp, clean_segs = clean_text(jp_line)
        self.assertEqual("村人A|||TXTSEG|||こんにちは", clean_jp)
        self.assertEqual(
            r"\n<Köylü A>Merhaba",
            reassemble("Köylü A|||TXTSEG|||Merhaba", clean_segs),
        )

        # Nested formatting inside speaker tag
        colored = r"\nc<\C[2]Hero\C[0]>Hello"
        clean_colored, colored_segs = clean_text(colored)
        self.assertEqual("Hero|||TXTSEG|||Hello", clean_colored)
        self.assertEqual(
            r"\nc<\C[2]Kahraman\C[0]>Merhaba",
            reassemble("Kahraman|||TXTSEG|||Merhaba", colored_segs),
        )

        # SyntaxGuard protects \n< and > separately while exposing speaker text
        p_txt, p_map = protect_rpgm_syntax(jp_line)
        self.assertIn("村人A", p_txt)
        self.assertIn("こんにちは", p_txt)
        self.assertEqual({r"\n<", ">"}, set(p_map.values()))
        tok_iter = list(p_map.keys())
        simulated = p_txt.replace("村人A", "Köylü A").replace("こんにちは", "Merhaba")
        self.assertEqual(r"\n<Köylü A>Merhaba", restore_rpgm_syntax(simulated, p_map, original_text=jp_line))

        # Quality check & editor codes recognize atomic vs wrapper tokens consistently
        self.assertEqual([r"\n<", ">"], extract_escape_codes(jp_line))
        self.assertEqual([], translation_issues(jp_line, r"\n<Köylü A>Merhaba"))

        # Font/hex color angle tags stay atomic CODE
        atomic = r"\fn<Arial>\hc<#ff0000>Alert"
        atomic_segs = segment_text(atomic, merge_adjacent_codes=False)
        self.assertEqual(
            [
                (SegmentType.CODE, r"\fn<Arial>"),
                (SegmentType.CODE, r"\hc<#ff0000>"),
                (SegmentType.TEXT, "Alert"),
            ],
            [(s.type, s.content) for s in atomic_segs],
        )

    def test_percent_parameters_protected_and_turkish_percentages_not_flagged(self) -> None:
        param_orig = "%1 dealt %2 damage!"
        p_txt, p_map = protect_rpgm_syntax(param_orig)
        self.assertEqual(["%1", "%2"], list(p_map.values()))
        # Dropping middle critical %2 must trigger Stage 5 fallback to original
        toks = list(p_map.keys())
        corrupted = p_txt.replace(toks[1], "50")
        self.assertEqual(param_orig, restore_rpgm_syntax(corrupted, p_map, original_text=param_orig))
        self.assertIn("game codes or tags changed", translation_issues(param_orig, "Kahraman %2 hasar verdi!"))

        # Natural Turkish percentage reversal ("5%" -> "%5") must not raise false issues
        pct_orig = "Increases ATK by 5% and 50%."
        pct_trans = "Saldırıyı %5 ve %50 artırır."
        self.assertEqual([], translation_issues(pct_orig, pct_trans))

    def test_code_only_reassemble_and_empty_segment_split_preservation(self) -> None:
        code_only = r"\C[2]\V[1]"
        segs = segment_text(code_only)
        self.assertEqual(code_only, reassemble("", segs))

        # Empty leading TEXT preserved when exact separator count matches
        clean, multi_segs = clean_text(r"A\C[1]B")
        self.assertEqual("A|||TXTSEG|||B", clean)
        self.assertEqual(r"\C[1]İkinci", reassemble("|||TXTSEG|||İkinci", multi_segs))

    def test_stage45_positional_recovery_handles_duplicate_codes(self) -> None:
        orig = r"\C[2]Fire\C[0] and \C[2]Ice\C[0]"
        p_txt, p_map = protect_rpgm_syntax(orig)
        tokens = list(p_map.keys())
        # First pair restored, second pair missing from translated output
        rem = {tokens[2]: p_map[tokens[2]], tokens[3]: p_map[tokens[3]]}
        partial = r"\C[2]Ateş\C[0] ve Buz"
        recovered, rem_after = _stage45_positional_recovery(
            partial, rem, orig, all_placeholders=p_map
        )
        self.assertEqual({}, rem_after)
        self.assertEqual(2, recovered.count(r"\C[2]"))
        self.assertEqual(2, recovered.count(r"\C[0]"))

    def test_glossary_matches_cjk_inline_and_survives_protection(self) -> None:
        glossary = Glossary()
        glossary.add_term("スライム", "Balçık")
        glossary.add_term("スライムキング", "Kral Balçık")
        glossary.add_term("HP", "Can")

        protected, gmap = glossary.protect_terms("スライムキングとスライムが現れた! SHIP has HP.")
        self.assertIn("SHIP has", protected)
        self.assertNotIn("S〈", protected)
        restored = glossary.restore_terms(protected, gmap)
        self.assertEqual("Kral BalçıkとBalçıkが現れた! SHIP has Can.", restored)

        # Verify 〈TERM_N〉 survives text_segmenter and syntax_guard_rpgm
        segs = segment_text(protected)
        self.assertTrue(any(s.type == SegmentType.CODE and s.content.startswith("〈TERM_") for s in segs))
        g_txt, g_map = protect_rpgm_syntax(protected)
        self.assertTrue(any(v.startswith("〈TERM_") for v in g_map.values()))
        self.assertEqual(protected, restore_rpgm_syntax(g_txt, g_map, original_text=protected))

    def test_google_remnant_guard_and_single_request_glossary_handling(self) -> None:
        self.assertFalse(GoogleTranslator._has_batch_separator_remnant("Bir|||RPGMSEP_M|||İki"))
        self.assertFalse(GoogleTranslator._has_batch_separator_remnant("Satır1|||RPGMSEP_I|||Satır2"))
        self.assertTrue(GoogleTranslator._has_batch_separator_remnant("Oops |||RPGMSEP_S||| Oops"))
        self.assertTrue(GoogleTranslator._has_batch_separator_remnant("Oops SEP777"))
        self.assertTrue(GoogleTranslator._has_batch_separator_remnant("Oops TXTSEG"))
        self.assertTrue(GoogleTranslator._has_batch_separator_remnant("Stray ||| pipes"))

        translator = GoogleTranslator(use_multi_endpoint=False, enable_lingva_fallback=False)
        sent_payloads: list[str] = []

        async def _fake_try_translate(text: str, src: str, tgt: str, expected_count: int = 1):
            sent_payloads.append(text)
            return [text.replace("Buy ", "Satın al ")]

        translator._try_translate = _fake_try_translate  # type: ignore[method-assign]

        async def _run() -> TranslationResult:
            try:
                return await translator._translate_single_request(
                    {
                        "text": "Buy 〈TERM_0〉",
                        "source_lang": "en",
                        "target_lang": "tr",
                        "metadata": {"original_text": "Buy Elixir", "file": "Items.json", "key": "1.name"},
                    }
                )
            finally:
                await translator.close()

        res = asyncio.run(_run())
        self.assertTrue(res.success)
        self.assertEqual("Buy Elixir", res.original_text)
        self.assertEqual("Satın al 〈TERM_0〉", res.translated_text)
        self.assertTrue(sent_payloads and "〈TERM_0〉" not in sent_payloads[0])

    def test_pipeline_collects_nested_locales_and_retries_failed_merged_batches(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            data_dir = root / "www" / "data"
            data_dir.mkdir(parents=True)
            (data_dir / "Map001.json").write_text("{}", encoding="utf-8")
            nested_locale = root / "www" / "locales" / "en" / "ui.json"
            nested_locale.parent.mkdir(parents=True)
            nested_locale.write_text('{"menu": "Menu"}', encoding="utf-8")
            backup_locale = root / "www" / "locales" / ".rpgm_backup" / "ignored.json"
            backup_locale.parent.mkdir(parents=True)
            backup_locale.write_text('{"old": "Old"}', encoding="utf-8")

            pipeline = TranslationPipeline({"use_cache": False, "backup_enabled": False})
            collected = pipeline._collect_files(str(data_dir))
            normalized = {os.path.normpath(p) for p in collected}
            self.assertIn(os.path.normpath(str(nested_locale)), normalized)
            self.assertNotIn(os.path.normpath(str(backup_locale)), normalized)

            fake_translator = _MergedFailThenRetryTranslator()
            pipeline.translator = fake_translator
            map_path = str(data_dir / "Map001.json")
            entries = [
                (map_path, "events.1.pages.0.list.1.parameters.0", "Line one.", "message_dialogue"),
                (map_path, "events.1.pages.0.list.2.parameters.0", "Line two.", "message_dialogue"),
            ]
            results = pipeline._translate_entries(entries, "en", "tr")
            self.assertIn(True, fake_translator.seen_merged_flags)
            self.assertEqual("TR:Line one.", results[(map_path, "events.1.pages.0.list.1.parameters.0")])
            self.assertEqual("TR:Line two.", results[(map_path, "events.1.pages.0.list.2.parameters.0")])
            self.assertEqual([], pipeline.quality_issues)

    def test_pipeline_visu_wordwrap_and_prewrite_json_and_wolf_validation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            map_path = root / "Map001.json"
            map_data = {
                "displayName": "Town",
                "events": [
                    None,
                    {
                        "id": 1,
                        "name": "NPC",
                        "pages": [
                            {
                                "conditions": {"switch1Valid": False},
                                "list": [
                                    {"code": 101, "indent": 0, "parameters": ["Actor1", 0, 0, 2, "Guide"]},
                                    {"code": 401, "indent": 0, "parameters": ["First line of box one."]},
                                    {"code": 401, "indent": 0, "parameters": ["Second line of box one."]},
                                    {"code": 101, "indent": 0, "parameters": ["", 0, 0, 2, ""]},
                                    {"code": 401, "indent": 0, "parameters": ["First line of box two."]},
                                    {"code": 105, "indent": 0, "parameters": [2, False]},
                                    {"code": 405, "indent": 0, "parameters": ["Scroll line."]},
                                    {"code": 0, "indent": 0, "parameters": []},
                                ],
                            }
                        ],
                    },
                ],
            }
            map_path.write_text(json.dumps(map_data), encoding="utf-8")

            parser = JsonParser()
            entries = parser.extract_text(str(map_path))
            pipeline = TranslationPipeline(
                {"use_cache": False, "backup_enabled": False, "visustella_wordwrap": True}
            )
            # Deliberately leave _parsed_data_cache empty so disk fallback must load original JSON
            translations = {
                (str(map_path), "events.1.pages.0.list.1.parameters.0"): "Birinci kutunun ilk satırı.",
                (str(map_path), "events.1.pages.0.list.2.parameters.0"): "Birinci kutunun ikinci satırı.",
                (str(map_path), "events.1.pages.0.list.4.parameters.0"): "İkinci kutunun ilk satırı.",
                (str(map_path), "events.1.pages.0.list.6.parameters.0"): "Kayan metin satırı.",
            }
            pipeline._save_translations({str(map_path): (parser, entries)}, translations)

            saved = json.loads(map_path.read_text(encoding="utf-8"))
            cmds = saved["events"][1]["pages"][0]["list"]
            self.assertEqual("<WordWrap>Birinci kutunun ilk satırı.", cmds[1]["parameters"][0])
            self.assertEqual("Birinci kutunun ikinci satırı.", cmds[2]["parameters"][0])
            self.assertEqual("<WordWrap>İkinci kutunun ilk satırı.", cmds[4]["parameters"][0])
            self.assertEqual("Kayan metin satırı.", cmds[6]["parameters"][0])

            # Corrupt JSON payload must be blocked by pre-write validation even with empty cache
            bad_json_path = root / "Items.json"
            original_items_text = '[{"id": 1, "name": "Potion"}]'
            bad_json_path.write_text(original_items_text, encoding="utf-8")
            pipeline_bad = TranslationPipeline({"use_cache": False, "backup_enabled": False})
            logs: list[tuple[str, str]] = []
            pipeline_bad.log_message.connect(lambda lvl, msg: logs.append((lvl, msg)))
            pipeline_bad._save_translations(
                {str(bad_json_path): (_CorruptListJsonParser(), [("0.name", "Potion", "name")])},
                {(str(bad_json_path), "0.name"): "İksir"},
            )
            self.assertEqual(original_items_text, bad_json_path.read_text(encoding="utf-8"))
            self.assertTrue(any("Pre-write validation failed" in msg for _lvl, msg in logs))

            # Corrupt WOLF .mps bytes must be blocked before writing to disk
            wolf_map = root / "Map001.mps"
            original_mps = b"ORIGINAL_MPS_BYTES"
            wolf_map.write_bytes(original_mps)
            wolf_logs: list[tuple[str, str]] = []
            pipeline_bad.log_message.connect(lambda lvl, msg: wolf_logs.append((lvl, msg)))
            pipeline_bad._save_translations(
                {str(wolf_map): (_CorruptWolfParser(), [("0", "Hi", "dialogue")])},
                {(str(wolf_map), "0"): "Merhaba"},
            )
            self.assertEqual(original_mps, wolf_map.read_bytes())
            self.assertTrue(any("Pre-write WOLF validation failed" in msg for _lvl, msg in wolf_logs))

    def test_numeric_salt_and_rli_tag_protection(self) -> None:
        import re

        for sample in [
            "Hello world",
            "\\RLI[50]\\C[11]LEVEL UP!!! %1",
            "\\C[27]May gain critical hit from someone.",
        ]:
            salt = _compute_salt(sample)
            self.assertRegex(salt, r"^\d{6}$")

        src = "\\RLI[50]\\C[11]LEVEL UP!!! \\REM_DESC[skill_1] %1"
        protected, token_map = protect_rpgm_syntax(src)
        self.assertRegex(protected, r"⟦RLPH\d{6}_0⟧")
        self.assertNotIn("\\RLI[50]", protected)
        restored = restore_rpgm_syntax(protected, token_map, original_text=src)
        self.assertEqual(src, restored)


if __name__ == "__main__":
    unittest.main()
