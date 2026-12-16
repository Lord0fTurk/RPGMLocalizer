"""Theme settings, theme-token integrity and a clean QML load in both themes."""
import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from src.backend.settings_backend import ACCENT_PRESETS, THEME_MODES, SettingsBackend

ROOT = Path(__file__).resolve().parents[1]
QML_ROOT = ROOT / "src" / "gui" / "qml"


class TestThemeSettings(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.patchers = [
            patch("src.utils.settings_store.get_settings_path", return_value=Path(self.temp_dir.name) / "config.json"),
            patch("src.utils.settings_store.SettingsStore._find_legacy_settings", return_value=None),
        ]
        for patcher in self.patchers:
            patcher.start()

    def tearDown(self) -> None:
        for patcher in self.patchers:
            patcher.stop()
        self.temp_dir.cleanup()

    def test_defaults_are_dark_and_cyan(self) -> None:
        settings = SettingsBackend()
        self.assertEqual(settings.themeMode, "obsidian")
        self.assertEqual(settings.accentPreset, "cyan_teal")

    def test_valid_choices_are_stored_and_persisted(self) -> None:
        settings = SettingsBackend()
        settings.themeMode = "daylight"
        settings.accentPreset = "amber"

        reloaded = SettingsBackend()
        self.assertEqual(reloaded.themeMode, "daylight")
        self.assertEqual(reloaded.accentPreset, "amber")

    def test_unknown_values_are_rejected_or_fall_back(self) -> None:
        settings = SettingsBackend()
        settings.themeMode = "neon-pink"
        settings.accentPreset = "chartreuse"
        self.assertEqual(settings.themeMode, "obsidian")
        self.assertEqual(settings.accentPreset, "cyan_teal")

        # An old or hand-edited file with an unknown id must not break the UI.
        settings._data["theme_mode"] = "cyber_neon"
        settings._data["accent_preset"] = "red"
        self.assertEqual(settings.themeMode, "obsidian")
        self.assertEqual(settings.accentPreset, "cyan_teal")

    def test_theme_ids_match_theme_qml(self) -> None:
        theme_qml = (QML_ROOT / "components" / "Theme.qml").read_text(encoding="utf-8")
        for mode in THEME_MODES:
            self.assertIn(f'"{mode}"', theme_qml)
        for preset in ACCENT_PRESETS:
            self.assertIn(f'"{preset}"', theme_qml)


class TestThemeTokens(unittest.TestCase):
    def test_every_theme_token_used_in_qml_exists(self) -> None:
        theme_qml = (QML_ROOT / "components" / "Theme.qml").read_text(encoding="utf-8")
        defined = set(re.findall(r"(?:readonly )?property \w+ (\w+)", theme_qml))
        defined |= set(re.findall(r"function (\w+)\(", theme_qml))

        used: dict[str, set[str]] = {}
        for path in QML_ROOT.rglob("*.qml"):
            if path.name == "Theme.qml":
                continue
            text = re.sub(r"(?m)(^|\s)//.*$", "", path.read_text(encoding="utf-8"))  # ignore comments
            for name in re.findall(r"\bTheme\.([A-Za-z0-9_]+)", text):
                used.setdefault(name, set()).add(path.name)

        missing = {name: sorted(files) for name, files in used.items() if name not in defined}
        self.assertFalse(missing, f"Theme tokens used but not defined in Theme.qml: {missing}")

    def test_no_hardcoded_colors_outside_theme(self) -> None:
        """A literal colour breaks the light theme and the accent presets; use a Theme token."""
        pattern = re.compile(r'"#[0-9A-Fa-f]{3,8}"|"white"|"black"|Qt\.rgba\(')
        offenders: list[str] = []
        for path in sorted(QML_ROOT.rglob("*.qml")):
            if path.name == "Theme.qml":
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                code = re.sub(r"(^|\s)//.*$", "", line)
                if pattern.search(code):
                    offenders.append(f"{path.relative_to(QML_ROOT)}:{number}: {line.strip()[:90]}")
        self.assertFalse(offenders, "hard-coded colours (use Theme tokens):\n" + "\n".join(offenders))

    def test_every_component_is_registered_in_qmldir(self) -> None:
        components = QML_ROOT / "components"
        registered = {line.split()[-1] for line in (components / "qmldir").read_text(encoding="utf-8").splitlines() if line.strip()}
        files = {path.name for path in components.glob("*.qml")}
        self.assertEqual(files - registered, set(), "components missing from components/qmldir")


_LOAD_SCRIPT = r"""
import json, os, sys, tempfile, time
from pathlib import Path
from unittest.mock import patch

root = sys.argv[1]
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QML_DISABLE_DISK_CACHE"] = "1"
sys.path.insert(0, root)
os.chdir(root)
tmp = tempfile.mkdtemp()
patch("src.utils.settings_store.get_settings_path", return_value=Path(tmp) / "c.json").start()
patch("src.utils.settings_store.SettingsStore._find_legacy_settings", return_value=None).start()

from src.utils.qt_bootstrap import apply_qt_application_attributes, bootstrap_qt_environment

bootstrap_qt_environment()  # selects the Material style, exactly like main.py
from PyQt6.QtCore import QCoreApplication, QUrl, qInstallMessageHandler
from PyQt6.QtQml import QQmlApplicationEngine
from PyQt6.QtWidgets import QApplication

messages = []
qInstallMessageHandler(lambda mode, ctx, msg: messages.append(msg))
apply_qt_application_attributes()
app = QApplication(sys.argv[:1])

from src.backend.app_backend import AppBackend
from src.backend.editor_backend import EditorBackend
from src.backend.locale_manager import LocaleManager
from src.backend.settings_backend import SettingsBackend

settings = SettingsBackend()
locale = LocaleManager(settings)
backend = AppBackend(settings)
editor = EditorBackend(backend, settings)
engine = QQmlApplicationEngine()
ctx = engine.rootContext()
for name, obj in (("appBackend", backend), ("settingsBackend", settings), ("editorBackend", editor), ("localeManager", locale)):
    ctx.setContextProperty(name, obj)
engine.addImportPath(os.path.join(root, "src", "gui", "qml"))
engine.load(QUrl.fromLocalFile(os.path.join(root, "src", "gui", "qml", "Main.qml")))

from PyQt6 import sip
from PyQt6.QtCore import QMetaObject, QObject, Qt
from PyQt6.QtQuick import QQuickWindow

loaded = bool(engine.rootObjects())


def pump(seconds):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        time.sleep(0.01)


def find_item(item, name):
    if item.objectName() == name:
        return item
    for child in item.childItems():
        hit = find_item(child, name)
        if hit is not None:
            return hit
    return None


window = sip.cast(engine.rootObjects()[0], QQuickWindow) if loaded else None
for mode in ("obsidian", "daylight"):
    settings.themeMode = mode
    pump(0.2)
    # Visit every page: some are created lazily and would hide binding errors.
    for index in range(6):
        button = find_item(window.contentItem(), "nav_%d" % index)
        if button is None:
            messages.append("navigation button nav_%d not found" % index)
            continue
        QMetaObject.invokeMethod(button, "click", Qt.ConnectionType.DirectConnection)
        pump(0.6)  # lazy pages load through an asynchronous Loader
# The language pickers open a searchable popup: make sure it instantiates without warnings.
def find_all(item, name, out):
    if item.objectName() == name:
        out.append(item)
    for child in item.childItems():
        find_all(child, name, out)
    return out


nav0 = find_item(window.contentItem(), "nav_0")
QMetaObject.invokeMethod(nav0, "click", Qt.ConnectionType.DirectConnection)
pump(0.4)
pickers = find_all(window.contentItem(), "langTrigger", [])
if len(pickers) != 2:
    messages.append("expected 2 language pickers on the home page, found %d" % len(pickers))
else:
    QMetaObject.invokeMethod(pickers[0], "click", Qt.ConnectionType.DirectConnection)
    pump(0.5)
backend._quality_issues = [{
    "file": "data/Map001.json", "key": "events.1", "original": "Welcome!",
    "candidate": "Merhaba!", "reason": "game codes changed",
}]
backend.qualityIssuesChanged.emit()
for name in ("translationReviewDialog", "patchDiagnosticsDialog"):
    dialog = window.findChild(QObject, name)
    if dialog is None:
        messages.append("missing dialog " + name)
        continue
    QMetaObject.invokeMethod(dialog, "open", Qt.ConnectionType.DirectConnection)
    pump(0.25)
    if not dialog.property("visible"):
        messages.append("dialog did not open: " + name)
    if name == "translationReviewDialog":
        row = find_item(window.contentItem(), "translationReviewSelect")
        retry = find_item(window.contentItem(), "translationReviewRetry")
        if row is None or retry is None:
            messages.append("review row or retry button missing")
        else:
            selections = []
            backend.startPipeline = lambda: selections.append(backend._review_selection)
            QMetaObject.invokeMethod(row, "click", Qt.ConnectionType.DirectConnection)
            if not retry.property("enabled"):
                messages.append("selecting a row did not enable retry")
            QMetaObject.invokeMethod(retry, "click", Qt.ConnectionType.DirectConnection)
            if not selections or len(selections[0] or []) != 1 or next(iter(selections[0]))[1] != "events.1":
                messages.append("retry did not pass the selected row to the backend")
    QMetaObject.invokeMethod(dialog, "close", Qt.ConnectionType.DirectConnection)
    pump(0.25)
print(json.dumps({"loaded": loaded, "messages": messages}))
"""


class TestQmlLoadsCleanly(unittest.TestCase):
    def test_main_qml_loads_without_warnings_in_both_themes(self) -> None:
        proc = subprocess.run(
            [sys.executable, "-c", _LOAD_SCRIPT, str(ROOT)],
            capture_output=True, text=True, timeout=120, cwd=str(ROOT),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
        result = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(result["loaded"], "Main.qml failed to load")
        noisy = [
            m for m in result["messages"]
            if "font directory" not in m and "Cannot find font" not in m
        ]
        self.assertEqual(noisy, [], "QML warnings:\n" + "\n".join(noisy))


if __name__ == "__main__":
    unittest.main()
