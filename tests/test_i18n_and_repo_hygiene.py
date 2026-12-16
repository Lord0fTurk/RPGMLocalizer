"""Locale completeness, backend message translation, CI test job and removal of dead UI code."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
I18N = ROOT / "src" / "gui" / "i18n"
PLACEHOLDER = re.compile(r"\{[a-z_]+\}")


def _flatten(data: dict, prefix: str = "") -> dict[str, str]:
    flat: dict[str, str] = {}
    for key, value in data.items():
        if isinstance(value, dict):
            flat.update(_flatten(value, f"{prefix}{key}."))
        else:
            flat[f"{prefix}{key}"] = value
    return flat


def _load(code: str) -> dict[str, str]:
    return _flatten(json.loads((I18N / f"{code}.json").read_text(encoding="utf-8")))


class LocaleCompletenessTests(unittest.TestCase):
    def test_every_locale_has_every_english_key(self) -> None:
        english = _load("en")
        for path in sorted(I18N.glob("*.json")):
            missing = sorted(set(english) - set(_load(path.stem)))
            self.assertEqual(missing, [], f"{path.name} lacks keys")

    def test_backend_placeholders_match_english(self) -> None:
        english = {k: v for k, v in _load("en").items() if k.startswith("backend.")}
        self.assertGreater(len(english), 20)
        for path in sorted(I18N.glob("*.json")):
            locale = _load(path.stem)
            for key, text in english.items():
                self.assertEqual(
                    sorted(PLACEHOLDER.findall(text)), sorted(PLACEHOLDER.findall(locale[key])),
                    f"{path.name}:{key} changes placeholders",
                )


class BackendMessageTests(unittest.TestCase):
    def test_tr_formats_and_never_raises_on_broken_templates(self) -> None:
        from src.utils import i18n

        self.assertEqual(i18n.tr("backend.scan_loaded", "x {count}", count=5), "5 texts loaded.")
        self.assertEqual(i18n.tr("backend.does_not_exist", "fallback {n}", n=3), "fallback 3")
        self.assertEqual(i18n.tr("backend.does_not_exist", "no placeholders", n=3), "no placeholders")

    def test_editor_warnings_use_the_locale_table(self) -> None:
        from src.core.editor.syntax_checker import validate_codes

        warnings = validate_codes("\\C[2]Hello", "\\C[2Merhaba")
        self.assertTrue(any("Unclosed escape code bracket" in w for w in warnings), warnings)


class RepoHygieneTests(unittest.TestCase):
    def test_workflows_run_the_test_suite_before_building(self) -> None:
        release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
        self.assertIn("python -m pytest", release)
        self.assertIn("needs: test", release)
        self.assertIn("python -m pytest", (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8"))

    def test_nothing_depends_on_the_removed_widget_ui(self) -> None:
        # The directory itself is not asserted: a stray local folder (bytecode, an old checkout)
        # must not fail the suite. What matters is that no code imports it.
        offenders = []
        for path in list((ROOT / "src").rglob("*.py")) + [ROOT / "main.py"]:
            if "src" in path.relative_to(ROOT).parts[:1] and path.relative_to(ROOT).parts[1:2] == ("ui",):
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if re.search(r"^\s*(from|import)\s+(src\.ui|qfluentwidgets)\b", text, re.MULTILINE):
                offenders.append(str(path.relative_to(ROOT)))
        self.assertEqual(offenders, [])
        self.assertNotIn("Fluent", (ROOT / "requirements.txt").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
