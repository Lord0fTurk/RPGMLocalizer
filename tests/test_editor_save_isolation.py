"""Saving from the editor must isolate conflicting WOLF archives for the active project."""
from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QCoreApplication, QObject, pyqtSignal

from src.backend.editor_backend import EditorBackend, EditorTableModel


class FakeAppBackend(QObject):
    projectPathChanged = pyqtSignal(str)
    finished = pyqtSignal(bool, str)
    cacheAboutToBeCleared = pyqtSignal()

    def __init__(self, project_path: str) -> None:
        super().__init__()
        self.projectPath = project_path

    def setProjectPath(self, path: str) -> None:
        self.projectPath = path
        self.projectPathChanged.emit(path)


class FakeSettingsBackend:
    def get_dict(self) -> dict:
        return {"use_cache": False}


def _pump_until(predicate, timeout: float = 30.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.02)
    return False


class EditorSaveIsolationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QCoreApplication.instance() or QCoreApplication([])

    def test_save_isolates_wolf_archives_for_the_project(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            game = Path(tmp) / "Game"
            data = game / "www" / "data"
            data.mkdir(parents=True)
            (data / "Actors.json").write_text(
                json.dumps([None, {"id": 1, "name": "Eileen", "nickname": "", "profile": "Harbor keeper.", "note": ""}]),
                encoding="utf-8",
            )

            with patch("src.utils.app_paths.get_data_dir", return_value=Path(tmp) / "appdata"):
                editor = EditorBackend(FakeAppBackend(str(game)), FakeSettingsBackend())
                editor.setProjectPath(str(game))
                self.assertTrue(
                    _pump_until(lambda: editor.projectLoaded and not editor.isScanning),
                    "editor did not finish scanning the demo project",
                )

                model = editor.tableModel
                self.assertGreater(model.rowCount(), 0)
                entry_id = model.data(model.index(0, 0), EditorTableModel.IdRole)
                editor.selectEntryById(entry_id)
                editor.updateSelectedTranslation("Translated")

                with patch(
                    "src.core.parsers.wolf_isolation.isolate_conflicting_wolf_archives", return_value=[]
                ) as isolate:
                    editor.saveChanges()

                isolate.assert_called_once_with(str(game))


if __name__ == "__main__":
    unittest.main()
