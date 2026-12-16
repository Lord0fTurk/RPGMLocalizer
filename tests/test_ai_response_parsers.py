"""Response parsers must survive what small models really return."""
from __future__ import annotations

import unittest

from src.core.ai_translator import _parse_json_batch, _parse_scene_batch, _parse_xml_batch


class XmlParserTests(unittest.TestCase):
    def test_unescaped_placeholder_tags_keep_the_whole_item(self) -> None:
        xml = '<translations><item id="0">Merhaba <ph id="1">\\C[2]</ph> dünya <ph id="2">\\C[0]</ph>!</item></translations>'
        self.assertEqual(_parse_xml_batch(xml, 1)[0], 'Merhaba <ph id="1">\\C[2]</ph> dünya <ph id="2">\\C[0]</ph>!')

    def test_out_of_range_and_negative_ids_are_ignored(self) -> None:
        xml = '<translations><item id="-1">x</item><item id="9">y</item><item id="1">ok</item></translations>'
        self.assertEqual(_parse_xml_batch(xml, 2), [None, "ok"])

    def test_regex_fallback_for_broken_xml(self) -> None:
        self.assertEqual(_parse_xml_batch('<item id="0">a & b</item><item id="1">c</item>', 2), ["a & b", "c"])


class SceneParserTests(unittest.TestCase):
    def test_colon_inside_the_dialogue_is_kept(self) -> None:
        out = _parse_scene_batch("[0] Dinle: gidiyoruz", 1, ["Mother"], ["Listen: we go"])
        self.assertEqual(out, ["Dinle: gidiyoruz"])

    def test_translated_speaker_label_is_stripped_when_source_has_no_colon(self) -> None:
        out = _parse_scene_batch("[0] Anne: Merhaba", 1, ["Mother"], ["Hello"])
        self.assertEqual(out, ["Merhaba"])

    def test_original_speaker_label_is_stripped(self) -> None:
        self.assertEqual(_parse_scene_batch("[0] Mother: Merhaba", 1, ["Mother"], ["Hello"]), ["Merhaba"])


class JsonParserTests(unittest.TestCase):
    def test_one_based_ids_and_fences(self) -> None:
        text = '```json\n{"translations":[{"id":1,"translated_text":"a"},{"id":2,"translated_text":"b"}]}\n```'
        self.assertEqual(_parse_json_batch(text, 2), ["a", "b"])


if __name__ == "__main__":
    unittest.main()
