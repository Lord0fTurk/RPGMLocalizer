import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from src.backend.app_backend import AppBackend
from src.backend.settings_backend import SettingsBackend


class TestAppBackendProgressAndStop(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.patcher = patch(
            "src.utils.settings_store.get_settings_path",
            return_value=Path(self.temp_dir.name) / "config.json",
        )
        self.patcher.start()
        self.legacy_patcher = patch(
            "src.utils.settings_store.SettingsStore._find_legacy_settings", return_value=None
        )
        self.legacy_patcher.start()
        self.backend = AppBackend(SettingsBackend())

    def tearDown(self) -> None:
        self.legacy_patcher.stop()
        self.patcher.stop()
        self.temp_dir.cleanup()

    def test_new_stage_resets_previous_progress(self) -> None:
        self.backend._on_progress_updated(50, 50, "Translating... 50/50")
        self.backend._on_stage_changed("saving", "Saving files...")

        self.assertEqual(self.backend.stageText, "Saving")
        self.assertEqual(self.backend.progressTotal, 0)
        self.assertEqual(self.backend.progressCurrent, 0)
        self.assertEqual(self.backend.progressText, "Saving files...")

    def test_completed_stage_reports_full_bar(self) -> None:
        self.backend._on_stage_changed("completed", "Done!")

        self.assertEqual(self.backend.progressCurrent, 1)
        self.assertEqual(self.backend.progressTotal, 1)

    def test_stage_without_message_keeps_previous_text(self) -> None:
        self.backend._on_progress_updated(1, 3, "Parsing files... 1/3")
        self.backend._on_stage_changed("translating")

        self.assertEqual(self.backend.progressText, "Parsing files... 1/3")
        self.assertEqual(self.backend.progressTotal, 0)

    def test_stop_marks_stopping_once_and_finish_clears_it(self) -> None:
        pipeline = MagicMock()
        self.backend._pipeline = pipeline
        self.backend._is_running = True
        changes: list[bool] = []
        self.backend.isStoppingChanged.connect(lambda: changes.append(self.backend.isStopping))

        self.backend.stopPipeline()
        self.backend.stopPipeline()  # second click must be a no-op

        self.assertTrue(self.backend.isStopping)
        pipeline.stop.assert_called_once()
        self.assertEqual(changes, [True])

        with patch.object(self.backend, "_show_system_notification"):
            self.backend._on_pipeline_finished(False, "Stopped")

        self.assertFalse(self.backend.isStopping)
        self.assertFalse(self.backend.isRunning)
        self.assertEqual(changes, [True, False])

    def test_stop_is_ignored_when_nothing_is_running(self) -> None:
        self.backend._pipeline = MagicMock()
        self.backend._is_running = False

        self.backend.stopPipeline()

        self.assertFalse(self.backend.isStopping)
        self.backend._pipeline.stop.assert_not_called()


if __name__ == "__main__":
    unittest.main()
