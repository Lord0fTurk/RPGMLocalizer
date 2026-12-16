"""
Editor Backend Module
=====================
PyQt6 bridge integrating EditorStore, QAbstractTableModel virtualization,
background project scanning, escape code safety, and surgical save operations.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional

from PyQt6.QtCore import (
    QAbstractTableModel,
    QByteArray,
    QModelIndex,
    QObject,
    Qt,
    QThread,
    pyqtProperty,
    pyqtSignal,
    pyqtSlot,
)

from src.core.editor.editor_store import CATEGORY_LABELS, EditorStore
from src.core.editor.syntax_checker import extract_escape_codes
from src.core.patcher import OverlayFileEntry, PatchManager, manifest_path as get_patch_manifest_path, resolve_mv_mz_web_root
from src.utils.backup import BackupManager
from src.utils.file_ops import safe_write
from src.utils.i18n import tr
from src.utils.path_manager import get_cache_dir, get_project_id
from src.utils.paths import local_path_from_url


def _extract_entries_from_backup(
    file_path: str,
    backup_path: str,
    settings: dict[str, Any],
) -> list[tuple[str, str, str]]:
    """Extract text entries from a backup copy of *file_path*.

    Parsers key their extraction rules on the basename (e.g. ``Actors.json``), so the
    timestamped backup is first staged under its original name in a temp directory.
    Returns an empty list on any failure so scanning never aborts.
    """
    import shutil
    import tempfile
    from src.core.parser_factory import get_parser

    try:
        with tempfile.TemporaryDirectory(prefix="rpgm_editor_bak_") as tmp_dir:
            staged = os.path.join(tmp_dir, os.path.basename(file_path))
            shutil.copy2(backup_path, staged)

            # Stage companion .project schema for WOLF .dat databases so extraction succeeds
            if file_path.lower().endswith(".dat"):
                orig_project = os.path.splitext(file_path)[0] + ".project"
                bak_project = os.path.splitext(backup_path)[0] + ".project"
                staged_project = os.path.splitext(staged)[0] + ".project"
                if os.path.isfile(orig_project):
                    shutil.copy2(orig_project, staged_project)
                elif os.path.isfile(bak_project):
                    shutil.copy2(bak_project, staged_project)

            parser = get_parser(file_path, settings)
            if not parser:
                return []
            return list(parser.extract_text(staged))
    except Exception as exc:
        logging.getLogger("EditorBackend").debug(
            "Backup extraction failed for %s (%s): %s", file_path, backup_path, exc
        )
        return []


def _resolve_staged_rel_dir(file_path: str, web_root: str | None) -> str:
    """Compute a relative directory path preserving nested locale structure when staging."""
    if web_root:
        try:
            abs_file = os.path.abspath(file_path)
            abs_root = os.path.abspath(web_root)
            if os.path.commonpath([os.path.normcase(abs_root), os.path.normcase(abs_file)]) == os.path.normcase(abs_root):
                rel_dir = os.path.dirname(os.path.relpath(abs_file, abs_root))
                if rel_dir and not rel_dir.startswith("..") and rel_dir != ".":
                    return rel_dir
        except (ValueError, OSError):
            pass
    return os.path.basename(os.path.dirname(os.path.abspath(file_path))) or "data"


def _extract_entries_from_overlay(
    file_path: str,
    overlay_path: str,
    settings: dict[str, Any],
    web_root: str | None = None,
) -> list[tuple[str, str, str]]:
    """Extract translated entries from an overlay file preserving parent folder semantics."""
    import shutil
    import tempfile
    from src.core.parser_factory import get_parser

    try:
        rel_dir = _resolve_staged_rel_dir(file_path, web_root)
        with tempfile.TemporaryDirectory(prefix="rpgm_editor_ov_") as tmp_dir:
            staged_dir = os.path.join(tmp_dir, rel_dir)
            os.makedirs(staged_dir, exist_ok=True)
            staged = os.path.join(staged_dir, os.path.basename(file_path))
            shutil.copy2(overlay_path, staged)

            parser = get_parser(staged, settings)
            if not parser:
                return []
            return list(parser.extract_text(staged))
    except Exception as exc:
        logging.getLogger("EditorBackend").debug(
            "Overlay extraction failed for %s (%s): %s", file_path, overlay_path, exc
        )
        return []



class EditorTableModel(QAbstractTableModel):
    """Virtualized table model providing O(1) data access to QML views."""

    IdRole = Qt.ItemDataRole.UserRole + 1
    FileNameRole = Qt.ItemDataRole.UserRole + 2
    JsonPathRole = Qt.ItemDataRole.UserRole + 3
    TagRole = Qt.ItemDataRole.UserRole + 4
    CategoryRole = Qt.ItemDataRole.UserRole + 5
    CategoryLabelRole = Qt.ItemDataRole.UserRole + 6
    OriginalTextRole = Qt.ItemDataRole.UserRole + 7
    TranslatedTextRole = Qt.ItemDataRole.UserRole + 8
    PrevContextRole = Qt.ItemDataRole.UserRole + 9
    NextContextRole = Qt.ItemDataRole.UserRole + 10
    IsModifiedRole = Qt.ItemDataRole.UserRole + 11
    LineCountRole = Qt.ItemDataRole.UserRole + 12
    HasWarningRole = Qt.ItemDataRole.UserRole + 13
    WarningMsgRole = Qt.ItemDataRole.UserRole + 14

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._rows: list[dict[str, Any]] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 1  # List-style row representation with role properties

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole) -> Any:
        if not index.isValid() or not (0 <= index.row() < len(self._rows)):
            return None

        row = self._rows[index.row()]

        if role == self.IdRole:
            return row.get("id", 0)
        elif role == self.FileNameRole:
            return row.get("file_name", "")
        elif role == self.JsonPathRole:
            return row.get("json_path", "")
        elif role == self.TagRole:
            return row.get("tag", "")
        elif role == self.CategoryRole:
            return row.get("category", "")
        elif role == self.CategoryLabelRole:
            return CATEGORY_LABELS.get(row.get("category", "other"), "Diğer")
        elif role == self.OriginalTextRole:
            return row.get("original_text", "")
        elif role == self.TranslatedTextRole:
            return row.get("translated_text", "")
        elif role == self.PrevContextRole:
            return row.get("prev_context", "")
        elif role == self.NextContextRole:
            return row.get("next_context", "")
        elif role == self.IsModifiedRole:
            return bool(row.get("is_modified", 0))
        elif role == self.LineCountRole:
            return row.get("line_count", 1)
        elif role == self.HasWarningRole:
            return bool(row.get("has_warning", 0))
        elif role == self.WarningMsgRole:
            return row.get("warning_msg", "")
        elif role == Qt.ItemDataRole.DisplayRole:
            return row.get("original_text", "")

        return None

    def roleNames(self) -> dict[int, QByteArray]:
        return {
            self.IdRole: QByteArray(b"entryId"),
            self.FileNameRole: QByteArray(b"fileName"),
            self.JsonPathRole: QByteArray(b"jsonPath"),
            self.TagRole: QByteArray(b"tag"),
            self.CategoryRole: QByteArray(b"category"),
            self.CategoryLabelRole: QByteArray(b"categoryLabel"),
            self.OriginalTextRole: QByteArray(b"originalText"),
            self.TranslatedTextRole: QByteArray(b"translatedText"),
            self.PrevContextRole: QByteArray(b"prevContext"),
            self.NextContextRole: QByteArray(b"nextContext"),
            self.IsModifiedRole: QByteArray(b"isModified"),
            self.LineCountRole: QByteArray(b"lineCount"),
            self.HasWarningRole: QByteArray(b"hasWarning"),
            self.WarningMsgRole: QByteArray(b"warningMsg"),
        }

    def set_rows(self, rows: list[dict[str, Any]]) -> None:
        """Replace model rows atomically."""
        self.beginResetModel()
        self._rows = list(rows)
        self.endResetModel()

    def update_row_by_id(self, entry_id: int, updated_dict: dict[str, Any]) -> None:
        """Update a specific row in the model by primary ID."""
        for idx, row in enumerate(self._rows):
            if row.get("id") == entry_id:
                self._rows[idx] = dict(updated_dict)
                top_left = self.index(idx, 0)
                self.dataChanged.emit(top_left, top_left)
                break


class ScanWorker(QThread):
    """Background worker for non-blocking project scanning and database indexing."""

    progress = pyqtSignal(int, int, str)
    finished = pyqtSignal(bool, str, int)

    def __init__(
        self,
        project_path: str,
        store: EditorStore,
        settings: dict[str, Any],
        force_rescan: bool = False,
    ) -> None:
        super().__init__()
        self.project_path = project_path
        self.store = store
        self.settings = settings
        self.force_rescan = force_rescan

    def run(self) -> None:
        try:
            from src.core.translation_pipeline import TranslationPipeline
            pipeline = TranslationPipeline(self.settings)

            self.progress.emit(0, 100, tr("backend.scan_files", "Scanning files..."))

            target_path = self.project_path
            if os.path.isfile(target_path):
                target_path = os.path.dirname(target_path)

            data_dir = pipeline._find_data_dir(target_path)
            if data_dir:
                files = pipeline._collect_files(data_dir)
            else:
                try:
                    files = pipeline._collect_files(target_path)
                except Exception:
                    files = []

            if not files:
                has_wolf_archive = False
                try:
                    search_dirs = [target_path]
                    if data_dir and os.path.isdir(data_dir):
                        search_dirs.append(data_dir)
                    for d in ("data", "Data"):
                        sub_d = os.path.join(target_path, d)
                        if os.path.isdir(sub_d) and sub_d not in search_dirs:
                            search_dirs.append(sub_d)

                    for sdir in search_dirs:
                        if os.path.isdir(sdir):
                            if any(f.lower().endswith(".wolf") for f in os.listdir(sdir)):
                                has_wolf_archive = True
                                break
                except Exception:
                    pass

                from src.backend.locale_manager import LocaleManager
                if has_wolf_archive:
                    msg = LocaleManager.get_text(
                        "status_encrypted_wolf",
                        default=(
                            "Bu WOLF RPG oyunu paketli/şifreli (.wolf) arşiv içeriyor. "
                            "Çeviri yapabilmek için lütfen önce arşivleri 'Data' klasörüne çıkartın.<br><br>"
                            "👉 <a href=\"https://github.com/Sinflower/UberWolf/releases\" style=\"color: #9d8dfc; text-decoration: underline;\">"
                            "UberWolf aracını buradan indirin (GitHub)</a>"
                        ),
                    )
                else:
                    msg = LocaleManager.get_text(
                        "status_no_data",
                        default="Geçerli bir RPG Maker veya WOLF RPG veri klasörü (.json, .rxdata, .mps, .dat vb.) bulunamadı.",
                    )

                self.finished.emit(False, msg, 0)
                return

            web_root = resolve_mv_mz_web_root(target_path)
            patch_mgr = PatchManager(web_root) if web_root else None
            patch_installed = patch_mgr.is_installed() if patch_mgr else False

            manifest_stale = False
            if patch_installed and web_root and self.store.db_path != ":memory:":
                mpath = get_patch_manifest_path(web_root)
                ui_path = os.path.join(os.path.dirname(mpath), "ui_strings.json")
                try:
                    db_mtime = os.path.getmtime(self.store.db_path) if os.path.isfile(self.store.db_path) else 0.0
                    manifest_mtime = os.path.getmtime(mpath) if os.path.isfile(mpath) else 0.0
                    ui_mtime = os.path.getmtime(ui_path) if os.path.isfile(ui_path) else 0.0
                    manifest_stale = max(manifest_mtime, ui_mtime) > db_mtime
                except OSError:
                    manifest_stale = True

            # Check if persistent cache is valid for instant load (<50ms)
            if not self.force_rescan and not manifest_stale and self.store.is_cache_valid(files, target_lang=self.settings.get("target_lang", "tr")):
                self.progress.emit(100, 100, tr("backend.scan_cache_instant", "Loaded instantly from cache."))
                cur = self.store.conn.cursor()
                cur.execute("SELECT COUNT(*) FROM entries")
                total = cur.fetchone()[0]
                self.finished.emit(True, tr("backend.scan_cache_done", "Loaded from cache."), total)
                return

            def on_extract_progress(curr: int, total: int, msg: str) -> None:
                pct = 15 + int((curr / max(total, 1)) * 55)
                self.progress.emit(pct, 100, msg)

            self.progress.emit(15, 100, tr("backend.scan_parsing", "Parsing {count} files...", count=len(files)))
            all_entries, parsed_files, _ = pipeline._extract_all_text(files, progress_callback=on_extract_progress)

            # Build extracted dict for store
            extracted_dict: dict[str, list[tuple[str, str, str]]] = {}
            for fp, (_parser, entries) in parsed_files.items():
                extracted_dict[fp] = entries
            # Files without translatable text still count as "scanned": otherwise the stored
            # file list never equals the project's and the instant cache load never applies.
            for fp in files:
                extracted_dict.setdefault(os.path.normpath(fp), [])

            # Attempt to resolve vanilla (pre-translation) text from the oldest backup
            # in each file's `.rpgm_backup/` folder — the same location the pipeline uses.
            backup_dict: dict[str, dict[str, str]] = {}
            backup_mgr = BackupManager()
            for fp in parsed_files:
                backups = backup_mgr.get_backups_for_file(fp)
                if not backups:
                    continue
                orig_entries = _extract_entries_from_backup(fp, backups[0], self.settings)
                if orig_entries:
                    backup_dict[fp] = {p: t for p, t, _ in orig_entries}

            overlay_dict: dict[str, dict[str, str]] = {}
            if patch_installed and patch_mgr is not None:
                ui_strings_map = patch_mgr.read_ui_strings()
                for fp, (_parser, entries) in parsed_files.items():
                    if fp.lower().endswith(".js") and os.path.basename(fp).lower() != "plugins.js":
                        if ui_strings_map:
                            js_ov = {
                                path: ui_strings_map[orig]
                                for path, orig, _tag in entries
                                if orig in ui_strings_map and ui_strings_map[orig] != orig
                            }
                            if js_ov:
                                overlay_dict[fp] = js_ov
                        continue
                    ov_path = patch_mgr.get_overlay_path(fp)
                    if not ov_path:
                        continue
                    ov_entries = _extract_entries_from_overlay(fp, ov_path, pipeline.settings, web_root=web_root)
                    if ov_entries:
                        overlay_dict[fp] = {p: t for p, t, _ in ov_entries}

            self.progress.emit(70, 100, tr("backend.scan_indexing", "Indexing database..."))
            total_loaded = self.store.load_entries(
                extracted_dict,
                backup_files=backup_dict,
                cache_resolver=pipeline.cache,
                target_lang=self.settings.get("target_lang", "tr"),
                source_lang=self.settings.get("source_lang", "auto"),
                overlay_translations=overlay_dict,
            )

            self.progress.emit(100, 100, tr("backend.scan_complete", "Done!"))
            self.finished.emit(True, tr("backend.scan_loaded", "{count} texts loaded.", count=total_loaded), total_loaded)
        except Exception as exc:
            self.finished.emit(False, tr("backend.scan_error", "Scan error: {error}", error=exc), 0)



class AutoTranslateWorker(QThread):
    """Background worker that auto-translates untranslated editor entries.

    Accelerated with TextMerger to pack consecutive dialogues into high-throughput
    blocks and scoped to optional file, category, or search filters.
    """

    progress = pyqtSignal(int, int, str)   # (completed, total, status_msg)
    finished = pyqtSignal(int, str, bool)  # (translated_count, message, ok)

    _BATCH_SIZE = 100  # entries fetched per page from DB

    def __init__(
        self,
        store: "EditorStore",
        settings: dict,
        file_filter: str = "all",
        category_filter: str = "all",
        search_query: str = "",
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.store = store
        self.settings = settings
        self.file_filter = file_filter
        self.category_filter = category_filter
        self.search_query = search_query
        self._cancel = False

    def cancel(self) -> None:
        """Request graceful cancellation; the worker checks this flag between batches."""
        self._cancel = True

    def run(self) -> None:  # noqa: C901
        import asyncio
        from src.core.translator import create_translator
        from src.core.translators.base import TranslationRequest
        from src.core.text_segmenter import SegmentType, clean_text, reassemble
        from src.core.text_merger import TextMerger
        from src.core.glossary import Glossary
        from src.core.translation_quality import translation_issues

        source_lang: str = self.settings.get("source_lang", "auto")
        target_lang: str = self.settings.get("target_lang", "tr")

        # Count total untranslated entries for the specific scope
        total_untranslated: int = self.store.get_untranslated_count(
            file_filter=self.file_filter,
            category_filter=self.category_filter,
            search_query=self.search_query,
        )
        if total_untranslated == 0:
            self.finished.emit(0, tr("backend.auto_nothing", "No texts to translate."), True)
            return

        translator = create_translator(self.settings)
        glossary_path = self.settings.get("glossary_path", "")
        glossary = Glossary(glossary_path) if self.settings.get("use_glossary") and glossary_path and os.path.isfile(glossary_path) else None
        from src.core.translators.services import HyMT2Translator
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        completed = 0
        translated_count = 0
        last_id = 0

        try:
            if isinstance(translator, HyMT2Translator):
                loop.run_until_complete(translator.verify_connection())
            started_at = time.monotonic()
            while not self._cancel:
                batch = self.store.get_untranslated_batch(
                    last_id=last_id,
                    limit=self._BATCH_SIZE,
                    file_filter=self.file_filter,
                    category_filter=self.category_filter,
                    search_query=self.search_query,
                )
                if not batch:
                    break

                # Advance last_id to highest entry id in this batch
                last_id = max(entry["id"] for entry in batch)

                # Segment each entry and package through TextMerger
                segments_by_id: dict[int, list] = {}
                pairs: list[tuple[int, str]] = []
                merger = TextMerger(batch_size=1 if isinstance(translator, HyMT2Translator) else 15)

                clean_by_id: dict[int, str] = {}
                terms_by_id: dict[int, dict] = {}
                original_by_id: dict[int, str] = {}

                for entry in batch:
                    orig: str = entry["original_text"]
                    protected, term_map = glossary.protect_terms(orig) if glossary else (orig, {})
                    clean, segs = clean_text(protected)
                    has_translatable_text = any(
                        any(c.isalnum() for c in s.content)
                        for s in segs if s.type == SegmentType.TEXT
                    )
                    if not has_translatable_text:
                        # Code-only or pure punctuation string – nothing to translate, leave untouched
                        continue

                    segments_by_id[entry["id"]] = segs
                    clean_by_id[entry["id"]] = clean
                    terms_by_id[entry["id"]] = term_map
                    original_by_id[entry["id"]] = orig
                    merger.add(
                        key=str(entry["id"]),
                        text=clean,
                        context_info=entry.get("tag", ""),
                    )

                def _apply(eid_raw: Any, translated: str) -> None:
                    try:
                        eid = int(eid_raw)
                    except (ValueError, TypeError):
                        return
                    segs = segments_by_id.get(eid)
                    if any(token not in translated for token in terms_by_id.get(eid, {})):
                        return
                    restored = reassemble(translated, segs) if segs else translated
                    if glossary:
                        restored = glossary.restore_terms(restored, terms_by_id.get(eid, {}))
                    if translation_issues(original_by_id[eid], restored):
                        if eid not in retry_ids:
                            retry_ids.append(eid)
                        return
                    pairs.append((eid, restored))

                merged_requests = merger.get_requests()
                retry_ids: list[int] = []
                if merged_requests:
                    batch_progress = 0

                    def on_item_done(count: int = 1) -> None:
                        nonlocal batch_progress
                        batch_progress += count
                        current = min(total_untranslated, completed + batch_progress)
                        elapsed = max(time.monotonic() - started_at, 0.001)
                        speed = current / elapsed
                        eta = int((total_untranslated - current) / speed) if speed > 0 else 0
                        minutes, seconds = divmod(eta, 60)
                        pct = min(100, int(current / total_untranslated * 100))
                        self.progress.emit(
                            pct, 100,
                            f"{current}/{total_untranslated} · {speed:.1f} metin/sn · kalan {minutes}dk {seconds}sn",
                        )

                    req_objs = [
                        TranslationRequest(
                            text=req["text"],
                            source_lang=source_lang,
                            target_lang=target_lang,
                        )
                        for req in merged_requests
                    ]
                    results = loop.run_until_complete(
                        translator.translate_batch(req_objs, progress_callback=on_item_done)
                    )

                    for req, res in zip(merged_requests, results):
                        if not res.success or not res.translated_text:
                            continue
                        meta = req.get("metadata", {})
                        if meta.get("is_merged"):
                            original_entries = meta.get("original_entries", [])
                            split_results, mismatch = merger.split_merged_result_checked(
                                res.translated_text, original_entries
                            )
                            if mismatch:
                                # Separator lost/duplicated by the engine — a padded split
                                # would corrupt entries, so retry this block unmerged
                                # (same policy as TranslationPipeline).
                                for _ctx, key_str, _txt in original_entries:
                                    try:
                                        retry_ids.append(int(key_str))
                                    except (ValueError, TypeError):
                                        pass
                                continue
                            for key_str, split_text in split_results:
                                _apply(key_str, split_text)
                        else:
                            _apply(meta.get("key", 0), res.translated_text)

                if retry_ids and not self._cancel:
                    retry_reqs = [
                        TranslationRequest(
                            text=clean_by_id[eid],
                            source_lang=source_lang,
                            target_lang=target_lang,
                        )
                        for eid in retry_ids if eid in clean_by_id
                    ]
                    retry_results = loop.run_until_complete(
                        translator.translate_batch(retry_reqs)
                    )
                    for eid, res in zip([e for e in retry_ids if e in clean_by_id], retry_results):
                        if res.success and res.translated_text:
                            _apply(eid, res.translated_text)

                if pairs:
                    self.store.bulk_apply_auto_translations(pairs)
                    translated_count += len(pairs)

                completed += len(batch)
                pct = min(100, int(completed / max(total_untranslated, 1) * 100))
                self.progress.emit(
                    pct, 100,
                    f"{completed}/{total_untranslated} · {completed / max(time.monotonic() - started_at, 0.001):.1f} metin/sn",
                )

        except Exception as exc:
            self.finished.emit(translated_count, tr("backend.auto_error", "Auto-translate error: {error}", error=exc), False)
            return
        finally:
            loop.run_until_complete(translator.close())
            loop.close()

        if self._cancel:
            self.finished.emit(translated_count, tr("backend.auto_cancelled", "Cancelled. {count} texts translated.", count=translated_count), True)
        else:
            self.finished.emit(translated_count, tr("backend.auto_done", "Done! {count} texts translated.", count=translated_count), True)


class EditorBackend(QObject):
    """Main controller for the in-app translation editor tab."""

    projectLoadedChanged = pyqtSignal()
    isScanningChanged = pyqtSignal()
    scanProgressChanged = pyqtSignal(int, int, str)
    scanStatusMessageChanged = pyqtSignal()
    filtersChanged = pyqtSignal()
    statsChanged = pyqtSignal()
    selectedEntryChanged = pyqtSignal()
    hasUnsavedChangesChanged = pyqtSignal()
    saveFinished = pyqtSignal(bool, str)
    isSavingChanged = pyqtSignal()
    _saveWorkDone = pyqtSignal(object)
    batchReplaceFinished = pyqtSignal(int, str)
    autoTranslateProgressChanged = pyqtSignal()
    autoTranslateFinished = pyqtSignal(bool, str)   # (success, message)
    scanFinished = pyqtSignal(bool, str, int)       # (success, message, count)

    def __init__(
        self,
        app_backend: Any,
        settings_backend: Any,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self.logger = logging.getLogger(self.__class__.__name__)
        self.app_backend = app_backend
        self.settings_backend = settings_backend

        self._table_model = EditorTableModel(self)
        self._store: EditorStore | None = None
        self._scan_worker: ScanWorker | None = None
        self._auto_translate_worker: AutoTranslateWorker | None = None

        self._is_auto_translating: bool = False
        self._is_saving: bool = False
        self._auto_translate_progress: int = 0
        self._auto_translate_status: str = ""

        self._project_loaded: bool = False
        self._scan_attempted: bool = False
        self._is_scanning: bool = False
        self._scan_progress_current: int = 0
        self._scan_progress_total: int = 100
        self._scan_progress_text: str = ""
        self._scan_status_message: str = ""

        # Filters and search state
        self._search_query: str = ""
        self._selected_category: str = "all"
        self._selected_file: str = "all"
        self._selected_status: str = "all"

        # Pagination state
        self._current_page: int = 1
        self._page_size: int = 50
        self._total_count: int = 0
        self._total_pages: int = 1

        # Stats
        self._total_project_count: int = 0
        self._modified_count: int = 0
        self._warning_count: int = 0
        self._untranslated_count: int = 0

        # Detail selection
        self._selected_entry_id: int = 0
        self._selected_entry: dict[str, Any] = {}

        # Concurrency safety hooks
        if hasattr(self.app_backend, "projectPathChanged"):
            self.app_backend.projectPathChanged.connect(self._on_project_path_changed)
        if hasattr(self.app_backend, "finished"):
            self.app_backend.finished.connect(self._on_pipeline_finished)
        if hasattr(self.app_backend, "cacheAboutToBeCleared"):
            self.app_backend.cacheAboutToBeCleared.connect(self._on_cache_about_to_be_cleared)
        self._saveWorkDone.connect(self._finish_save, Qt.ConnectionType.QueuedConnection)
        self.app_backend.editor_backend = self

    # --- Properties ---

    @pyqtProperty(QObject, constant=True)
    def tableModel(self) -> EditorTableModel:
        return self._table_model

    @pyqtProperty(bool, notify=projectLoadedChanged)
    def projectLoaded(self) -> bool:
        return self._project_loaded

    @pyqtProperty(bool, notify=projectLoadedChanged)
    def scanAttempted(self) -> bool:
        return self._scan_attempted

    @pyqtProperty(bool, notify=isScanningChanged)
    def isScanning(self) -> bool:
        return self._is_scanning

    @pyqtProperty(int, notify=scanProgressChanged)
    def scanProgressCurrent(self) -> int:
        return self._scan_progress_current

    @pyqtProperty(int, notify=scanProgressChanged)
    def scanProgressTotal(self) -> int:
        return self._scan_progress_total

    @pyqtProperty(str, notify=scanProgressChanged)
    def scanProgressText(self) -> str:
        return self._scan_progress_text

    @pyqtProperty(str, notify=filtersChanged)
    def searchQuery(self) -> str:
        return self._search_query

    @pyqtProperty(str, notify=filtersChanged)
    def selectedCategory(self) -> str:
        return self._selected_category

    @pyqtProperty(str, notify=filtersChanged)
    def selectedFile(self) -> str:
        return self._selected_file

    @pyqtProperty(str, notify=filtersChanged)
    def selectedStatus(self) -> str:
        return self._selected_status

    @pyqtProperty(int, notify=filtersChanged)
    def currentPage(self) -> int:
        return self._current_page

    @pyqtProperty(int, notify=filtersChanged)
    def pageSize(self) -> int:
        return self._page_size

    @pyqtProperty(int, notify=filtersChanged)
    def totalCount(self) -> int:
        return self._total_count

    @pyqtProperty(int, notify=filtersChanged)
    def totalPages(self) -> int:
        return self._total_pages

    @pyqtProperty(int, notify=statsChanged)
    def modifiedCount(self) -> int:
        return self._modified_count

    @pyqtProperty(int, notify=statsChanged)
    def warningCount(self) -> int:
        return self._warning_count

    @pyqtProperty(int, notify=statsChanged)
    def untranslatedCount(self) -> int:
        return self._untranslated_count

    @pyqtProperty(bool, notify=hasUnsavedChangesChanged)
    def hasUnsavedChanges(self) -> bool:
        return self._modified_count > 0

    @pyqtProperty("QVariantMap", notify=selectedEntryChanged)
    def selectedEntry(self) -> dict[str, Any]:
        return self._selected_entry

    @pyqtProperty("QVariantList", notify=projectLoadedChanged)
    def categories(self) -> list[dict[str, str]]:
        """Return category chips for UI filtering."""
        return [
            {"key": k, "label": v}
            for k, v in CATEGORY_LABELS.items()
        ]

    @pyqtProperty("QVariantList", notify=filtersChanged)
    def fileList(self) -> list[str]:
        """Return available files scoped to the currently selected category."""
        if not self._store:
            return ["Tüm Dosyalar"]

        cat_map = self._store.get_categories_and_files()
        if self._selected_category == "all":
            all_files = sorted({fn for files in cat_map.values() for fn in files})
            return ["Tüm Dosyalar"] + all_files

        cat_files = cat_map.get(self._selected_category, [])
        return ["Tüm Dosyalar"] + cat_files

    @pyqtProperty(str, notify=filtersChanged)
    def activeFileFilter(self) -> str:
        return self._selected_file

    @pyqtProperty(str, notify=filtersChanged)
    def activeCategoryFilter(self) -> str:
        return self._selected_category

    @pyqtProperty(str, notify=filtersChanged)
    def activeSearchQuery(self) -> str:
        return self._search_query

    @pyqtProperty(str, notify=projectLoadedChanged)
    def projectPath(self) -> str:
        return getattr(self.app_backend, "projectPath", "")

    @pyqtProperty(str, notify=projectLoadedChanged)
    def projectName(self) -> str:
        path = getattr(self.app_backend, "projectPath", "")
        if not path:
            return ""
        return os.path.basename(os.path.normpath(path))

    @pyqtProperty(int, notify=statsChanged)
    def totalProjectCount(self) -> int:
        return self._total_project_count

    @pyqtProperty(str, notify=scanStatusMessageChanged)
    def scanStatusMessage(self) -> str:
        return self._scan_status_message

    @pyqtProperty(bool, notify=autoTranslateProgressChanged)
    def isAutoTranslating(self) -> bool:
        return self._is_auto_translating

    @pyqtProperty(int, notify=autoTranslateProgressChanged)
    def autoTranslateProgress(self) -> int:
        return self._auto_translate_progress

    @pyqtProperty(str, notify=autoTranslateProgressChanged)
    def autoTranslateStatus(self) -> str:
        return self._auto_translate_status

    # --- Slots ---

    @pyqtSlot(result=str)
    def selectGameFolder(self) -> str:
        """Open native directory dialog to select RPG Maker game directory."""
        from PyQt6.QtWidgets import QFileDialog
        current_path = getattr(self.app_backend, "projectPath", "")
        folder = QFileDialog.getExistingDirectory(
            None, tr("backend.pick_folder", "Select the RPG Maker game folder"), current_path or ""
        )
        if folder:
            self.setProjectPath(folder)
            return folder
        return ""

    @pyqtSlot(str)
    def setProjectPath(self, path: str) -> None:
        """Select a folder in the editor and load it on this explicit action."""
        if not path:
            return
        cleaned = os.path.normpath(local_path_from_url(path))
        if os.path.isfile(cleaned):
            cleaned = os.path.dirname(cleaned)

        current_path = getattr(self.app_backend, "projectPath", "")
        if current_path == cleaned:
            self.loadProject(force_rescan=False)
        else:
            if hasattr(self.app_backend, "setProjectPath"):
                self.app_backend.setProjectPath(cleaned)
            elif hasattr(self.app_backend, "projectPath"):
                self.app_backend.projectPath = cleaned
            self.loadProject(force_rescan=False)

    @pyqtSlot()
    def closeStore(self) -> None:
        """Release the active SQLite store, abort workers, and reset table model."""
        self._on_cache_about_to_be_cleared()

    def _on_cache_about_to_be_cleared(self) -> None:
        """Release SQLite store, abort background workers, and clear table rows prior to cache deletion."""
        self.logger.info("Releasing editor store and background workers for cache clearing")
        if self._scan_worker and self._scan_worker.isRunning():
            self._scan_worker.terminate()
            self._scan_worker.wait(1000)
            self._scan_worker = None
        if self._auto_translate_worker and self._auto_translate_worker.isRunning():
            self._auto_translate_worker.cancel()
            self._auto_translate_worker.wait(1000)
            self._auto_translate_worker = None

        if self._store:
            try:
                self._store.close()
            except Exception as exc:
                self.logger.warning(f"Error closing EditorStore: {exc}")
            finally:
                self._store = None

        self._project_loaded = False
        self._scan_attempted = False
        self._table_model.set_rows([])
        self._set_selected_entry_dict({})
        self._total_project_count = 0
        self._modified_count = 0
        self._warning_count = 0
        self._untranslated_count = 0
        self.statsChanged.emit()
        self.hasUnsavedChangesChanged.emit()
        self.projectLoadedChanged.emit()
        self.isScanningChanged.emit()

    @pyqtSlot()
    def scanOrLoadProject(self) -> None:
        """Trigger project scan or load using current appBackend project path."""
        self.loadProject(force_rescan=False)

    @pyqtSlot(bool)
    def loadProject(self, force_rescan: bool = False) -> None:
        """Load or rescan strings for the current active project path."""
        project_path = getattr(self.app_backend, "projectPath", "")
        if not project_path or not os.path.exists(project_path):
            return

        if self._is_scanning or self._is_saving:
            return

        self._stop_auto_translate()
        self._scan_attempted = True
        self.projectLoadedChanged.emit()

        project_id = get_project_id(project_path)
        db_dir = get_cache_dir(project_id)
        os.makedirs(db_dir, exist_ok=True)
        db_path = os.path.join(db_dir, "editor_strings.db")

        if self._store:
            self._store.close()
        self._store = EditorStore(db_path)

        self._is_scanning = True
        self.isScanningChanged.emit()

        settings = self.settings_backend.get_dict() if hasattr(self.settings_backend, "get_dict") else {}
        self._scan_worker = ScanWorker(project_path, self._store, settings, force_rescan=force_rescan)
        self._scan_worker.progress.connect(self._on_scan_progress)
        self._scan_worker.finished.connect(self._on_scan_finished)
        self._scan_worker.start()

    def _on_scan_progress(self, curr: int, total: int, msg: str) -> None:
        self._scan_progress_current = curr
        self._scan_progress_total = total
        self._scan_progress_text = msg
        self.scanProgressChanged.emit(curr, total, msg)

    def _on_scan_finished(self, success: bool, msg: str, count: int) -> None:
        self._is_scanning = False
        self.isScanningChanged.emit()
        self._scan_status_message = msg
        self.scanStatusMessageChanged.emit()

        if success:
            self._project_loaded = True
            self.projectLoadedChanged.emit()
            self._current_page = 1
            self._refresh_page()
            self._refresh_stats()
            self.logger.info(f"Editor loaded {count} strings successfully.")
        else:
            self._project_loaded = False
            self.projectLoadedChanged.emit()
            self._table_model.set_rows([])
            self._total_count = 0
            self._total_project_count = 0
            self._refresh_stats()
            self.logger.warning(f"Editor scan failed: {msg}")

        self.scanFinished.emit(success, msg, count)

    def _refresh_page(self) -> None:
        """Fetch current page rows from store and update table model."""
        if not self._store:
            return

        file_filt = "all" if self._selected_file in ("Tüm Dosyalar", "all", "") else self._selected_file
        rows, total = self._store.query_page(
            search_query=self._search_query,
            category_filter=self._selected_category,
            file_filter=file_filt,
            status_filter=self._selected_status,
            page=self._current_page,
            page_size=self._page_size,
        )

        self._total_count = total
        self._total_pages = max(1, (total + self._page_size - 1) // self._page_size)

        if self._current_page > self._total_pages:
            self._current_page = self._total_pages
            rows, _ = self._store.query_page(
                search_query=self._search_query,
                category_filter=self._selected_category,
                file_filter=file_filt,
                status_filter=self._selected_status,
                page=self._current_page,
                page_size=self._page_size,
            )

        self._table_model.set_rows(rows)
        self.filtersChanged.emit()

        # If previously selected row is in new rows, refresh selection
        if self._selected_entry_id > 0:
            matching = [r for r in rows if r["id"] == self._selected_entry_id]
            if matching:
                self._set_selected_entry_dict(matching[0])
            elif rows:
                self._set_selected_entry_dict(rows[0])
            else:
                self._set_selected_entry_dict({})
        elif rows:
            self._set_selected_entry_dict(rows[0])

    def _refresh_stats(self) -> None:
        """Update statistical counters from store."""
        if not self._store:
            self._total_project_count = 0
            self._modified_count = 0
            self._warning_count = 0
            self._untranslated_count = 0
            self.statsChanged.emit()
            self.hasUnsavedChangesChanged.emit()
            return
        stats = self._store.get_stats()
        self._total_project_count = stats.get("total", 0)
        self._modified_count = stats.get("modified", 0)
        self._warning_count = stats.get("warnings", 0)
        self._untranslated_count = stats.get("untranslated", 0)
        self.statsChanged.emit()
        self.hasUnsavedChangesChanged.emit()

    def _set_selected_entry_dict(self, entry: dict[str, Any]) -> None:
        """Extract codes and set entry payload for the detail editor."""
        if entry:
            self._selected_entry_id = entry.get("id", 0)
            entry_copy = dict(entry)
            orig = entry.get("original_text", "")
            codes = extract_escape_codes(orig)
            entry_copy["escape_codes"] = list(dict.fromkeys(codes))  # unique preserving order
            self._selected_entry = entry_copy
        else:
            self._selected_entry_id = 0
            self._selected_entry = {}
        self.selectedEntryChanged.emit()

    @pyqtSlot(str)
    def setSearchQuery(self, val: str) -> None:
        if self._search_query != val:
            self._search_query = val
            self._current_page = 1
            self._refresh_page()

    @pyqtSlot(str)
    def setSelectedCategory(self, val: str) -> None:
        if self._selected_category != val:
            self._selected_category = val
            self._selected_file = "all"  # reset file filter on category change
            self._current_page = 1
            self._refresh_page()

    @pyqtSlot(str)
    def setSelectedFile(self, val: str) -> None:
        actual_val = "all" if val in ("Tüm Dosyalar", "all", "") else val
        if self._selected_file != actual_val:
            self._selected_file = actual_val
            self._current_page = 1
            self._refresh_page()

    @pyqtSlot(str)
    def setSelectedStatus(self, val: str) -> None:
        if self._selected_status != val:
            self._selected_status = val
            self._current_page = 1
            self._refresh_page()

    @pyqtSlot(int)
    def setPage(self, page: int) -> None:
        p = max(1, min(page, self._total_pages))
        if self._current_page != p:
            self._current_page = p
            self._refresh_page()

    @pyqtSlot(int)
    def setPageSize(self, size: int) -> None:
        s = max(10, min(size, 500))
        if self._page_size != s:
            self._page_size = s
            self._current_page = 1
            self._refresh_page()

    @pyqtSlot(int)
    def selectEntryById(self, entry_id: int) -> None:
        if not self._store or entry_id <= 0:
            return
        row = self._store.get_entry(entry_id)
        if row:
            self._set_selected_entry_dict(row)

    @pyqtSlot(str)
    def updateSelectedTranslation(self, new_text: str) -> None:
        """Update translation for the currently selected detail item."""
        if not self._store or self._selected_entry_id <= 0:
            return
        updated = self._store.update_entry(self._selected_entry_id, new_text)
        if updated:
            self._set_selected_entry_dict(updated)
            self._table_model.update_row_by_id(self._selected_entry_id, updated)
            self._refresh_stats()

    @pyqtSlot()
    def revertSelectedEntry(self) -> None:
        """Revert currently selected translation to original text."""
        if not self._store or self._selected_entry_id <= 0:
            return
        reverted = self._store.revert_entry(self._selected_entry_id)
        if reverted:
            self._set_selected_entry_dict(reverted)
            self._table_model.update_row_by_id(self._selected_entry_id, reverted)
            self._refresh_stats()

    @pyqtSlot(str, str, str, str, bool)
    def batchReplace(
        self,
        search_term: str,
        replace_term: str,
        file_filter: str = "all",
        category_filter: str = "all",
        match_case: bool = False,
    ) -> None:
        """Perform escape-code safe batch replacement across translations."""
        if not self._store or not search_term:
            self.batchReplaceFinished.emit(0, tr("backend.replace_empty", "The search term cannot be empty."))
            return

        filt_f = "all" if file_filter in ("Tüm Dosyalar", "all", "") else file_filter
        count = self._store.batch_replace(
            search_term,
            replace_term,
            file_filter=filt_f,
            category_filter=category_filter,
            match_case=match_case,
        )

        self._refresh_page()
        self._refresh_stats()
        msg = (
            tr("backend.replace_done", "{count} texts updated safely.", count=count)
            if count > 0
            else tr("backend.replace_none", "No matches found to replace.")
        )
        self.batchReplaceFinished.emit(count, msg)

    @pyqtSlot(str, result=int)
    def getScopeUntranslatedCount(self, scope: str) -> int:
        """Return untranslated entry count for the specified scope ('all', 'file', 'category', 'filtered')."""
        if not self._store:
            return 0
        if scope == "file":
            return self._store.get_untranslated_count(file_filter=self._selected_file)
        elif scope == "category":
            return self._store.get_untranslated_count(category_filter=self._selected_category)
        elif scope == "filtered":
            return self._store.get_untranslated_count(
                file_filter=self._selected_file,
                category_filter=self._selected_category,
                search_query=self._search_query,
            )
        return self._store.get_untranslated_count()

    @pyqtSlot()
    def startAutoTranslate(
        self,
        file_filter: str = "all",
        category_filter: str = "all",
        search_query: str = "",
    ) -> None:
        """Launch AutoTranslateWorker to translate untranslated strings in the editor database."""
        if not self._store or not self._project_loaded:
            self.autoTranslateFinished.emit(False, tr("backend.auto_not_scanned", "The project has not been scanned yet."))
            return
        if self._is_auto_translating or self._is_scanning or self._is_saving:
            return

        self._is_auto_translating = True
        self._auto_translate_progress = 0
        self._auto_translate_status = tr("backend.auto_starting", "Starting…")
        self.autoTranslateProgressChanged.emit()

        settings = self.settings_backend.get_dict() if hasattr(self.settings_backend, "get_dict") else {}
        self._auto_translate_worker = AutoTranslateWorker(
            self._store,
            settings,
            file_filter=file_filter,
            category_filter=category_filter,
            search_query=search_query,
            parent=self,
        )
        self._auto_translate_worker.progress.connect(self._on_auto_translate_progress)
        self._auto_translate_worker.finished.connect(self._on_auto_translate_finished)
        self._auto_translate_worker.start()

    @pyqtSlot("QVariantMap")
    def startAutoTranslateWithOptions(self, options: dict[str, Any]) -> None:
        """Apply custom translation options, persist engine config, and start scoped auto-translation."""
        if options and hasattr(self.settings_backend, "_data"):
            for k, v in options.items():
                if v is not None and str(v).strip() and k not in ("scope", "scope_file", "scope_category", "scope_search"):
                    self.settings_backend._data[k] = v
            if hasattr(self.settings_backend, "save"):
                self.settings_backend.save()
            if hasattr(self.settings_backend, "settingsChanged"):
                self.settings_backend.settingsChanged.emit()

        scope = options.get("scope", "all") if options else "all"
        f_filter = "all"
        c_filter = "all"
        s_query = ""

        if scope == "file":
            f_filter = self._selected_file
        elif scope == "category":
            c_filter = self._selected_category
        elif scope == "filtered":
            f_filter = self._selected_file
            c_filter = self._selected_category
            s_query = self._search_query

        self.startAutoTranslate(file_filter=f_filter, category_filter=c_filter, search_query=s_query)

    @pyqtSlot()
    def cancelAutoTranslate(self) -> None:
        """Request graceful cancellation of the running auto-translate job."""
        if self._auto_translate_worker and self._auto_translate_worker.isRunning():
            self._auto_translate_worker.cancel()

    def _on_auto_translate_progress(self, pct: int, _total: int, msg: str) -> None:
        self._auto_translate_progress = pct
        self._auto_translate_status = msg
        self.autoTranslateProgressChanged.emit()

    def _on_auto_translate_finished(self, count: int, msg: str, ok: bool = True) -> None:
        self._is_auto_translating = False
        self._auto_translate_progress = 100 if count > 0 else 0
        self._auto_translate_status = msg
        self.autoTranslateProgressChanged.emit()

        success = ok
        self.autoTranslateFinished.emit(success, msg)

        if count > 0:
            self._refresh_page()
            self._refresh_stats()

        self._auto_translate_worker = None

    @pyqtProperty(bool, notify=isSavingChanged)
    def isSaving(self) -> bool:
        return self._is_saving

    def _prepare_save(self) -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]] | None:
        """Collect pending edits on the UI thread; return None when there is nothing to save."""
        if not self._store or self._modified_count == 0:
            self.saveFinished.emit(True, tr("backend.save_nothing", "No changes to save."))
            return None
        changes_by_file, originals_by_file = self._store.get_modified_entries()
        if not changes_by_file:
            self.saveFinished.emit(True, tr("backend.save_nothing", "No changes to save."))
            return None
        return changes_by_file, originals_by_file

    @pyqtSlot()
    def saveChanges(self) -> None:
        """Save modified files and wait for the result (blocking; used by tests and scripts)."""
        job = self._prepare_save()
        if job is not None:
            self._finish_save(self._run_save(*job))

    @pyqtSlot()
    def saveChangesInBackground(self) -> None:
        """Save on a worker thread so parsing, validation and disk writes never freeze the UI."""
        if self._is_saving:
            return
        job = self._prepare_save()
        if job is None:
            return
        self._is_saving = True
        self.isSavingChanged.emit()

        def work() -> None:
            try:
                result = self._run_save(*job)
            except Exception as exc:  # setup failures happen before _run_save's own guard
                self.logger.error(f"Editor save failed: {exc}")
                result = {"saved": [], "failed": [], "refresh_patch": False, "error": str(exc)}
            self._saveWorkDone.emit(result)

        threading.Thread(target=work, name="EditorSave", daemon=True).start()

    def _finish_save(self, result: dict[str, Any]) -> None:
        """Apply a save result on the UI thread: refresh views and notify."""
        if self._is_saving:
            self._is_saving = False
            self.isSavingChanged.emit()
        if result.get("refresh_patch") and hasattr(self.app_backend, "_refresh_patch_status"):
            self.app_backend._refresh_patch_status()
        error = result.get("error")
        if error:
            self.saveFinished.emit(False, tr("backend.save_error", "Save error: {error}", error=error))
            return
        if self._store is not None:
            self._refresh_page()
            self._refresh_stats()
        saved_files = result.get("saved", [])
        failed_files = result.get("failed", [])
        if failed_files:
            names = ", ".join(os.path.basename(path) for path in failed_files[:5])
            more = " ..." if len(failed_files) > 5 else ""
            self.saveFinished.emit(
                False,
                tr(
                    "backend.save_partial",
                    "{saved} files saved, {failed} could not be saved: {names}. "
                    "Your edits are kept; see the log for details.",
                    saved=len(saved_files), failed=len(failed_files), names=names + more,
                ),
            )
        else:
            self.saveFinished.emit(True, tr("backend.save_ok", "{count} files saved and backed up.", count=len(saved_files)))

    def _run_save(
        self,
        changes_by_file: dict[str, dict[str, str]],
        originals_by_file: dict[str, dict[str, str]],
    ) -> dict[str, Any]:
        """Surgically save modified files, take atomic backups, and update translation cache.

        Safe to run off the UI thread: it touches no Qt view state and returns a result dict.
        """
        settings = self.settings_backend.get_dict() if hasattr(self.settings_backend, "get_dict") else {}
        target_lang = settings.get("target_lang", "tr")
        source_lang = settings.get("source_lang", "auto")

        from src.core.parsers.localization_surfaces import discover_external_localization_surfaces
        from src.core.translation_pipeline import TranslationPipeline
        pipeline = TranslationPipeline(settings)
        data_dir = pipeline._find_data_dir(self.projectPath) if self.projectPath else None
        if data_dir:
            project_root = os.path.dirname(data_dir)
            plugin_js = pipeline._find_file_in_subdir_case_insensitive(project_root, "js", "plugins.js")
            if not plugin_js:
                plugin_js = pipeline._find_file_in_subdir_case_insensitive(
                    os.path.dirname(project_root), "js", "plugins.js"
                )
            discovery = discover_external_localization_surfaces(project_root, plugin_js, settings)
            settings.update(discovery.settings_updates)
        # Default backup dir (.rpgm_backup next to each file) — never the game folder itself.
        backup_mgr = BackupManager()
        saved_files: list[str] = []
        failed_files: list[str] = []
        refresh_patch = False

        web_root = resolve_mv_mz_web_root(self.projectPath)
        patch_mgr = PatchManager(web_root) if web_root else None
        use_patch_mode = bool(
            patch_mgr is not None
            and (patch_mgr.is_installed() or settings.get("mv_mz_patch_mode", True))
        )
        patch_overlay_entries: dict[str, OverlayFileEntry] = {}
        patch_ui_strings: dict[str, str] = {}

        try:
            for fp, changes in changes_by_file.items():
                if not os.path.exists(fp):
                    failed_files.append(fp)
                    continue

                file_ext = os.path.splitext(fp)[1].lower()
                from src.core.parser_factory import get_parser
                parser = get_parser(fp, settings)
                if not parser:
                    failed_files.append(fp)
                    continue

                rel_url = patch_mgr.to_rel_url(fp) if (use_patch_mode and patch_mgr) else None
                if (
                    use_patch_mode
                    and patch_mgr is not None
                    and rel_url
                    and file_ext == ".js"
                    and os.path.basename(fp).lower() != "plugins.js"
                ):
                    orig_file_map = originals_by_file.get(fp, {})
                    ui_updates = self._extract_ui_string_updates(changes, orig_file_map)
                    if ui_updates:
                        patch_ui_strings.update(ui_updates)
                        if pipeline.cache:
                            for orig_text, trans_text in ui_updates.items():
                                pipeline.cache.set(orig_text, trans_text, source_lang, target_lang)
                        saved_files.append(fp)
                    continue
                if use_patch_mode and patch_mgr is not None and rel_url and file_ext != ".js":
                    try:
                        existing_overlay = patch_mgr.get_overlay_path(fp)
                        if existing_overlay:
                            with patch_mgr.stage_overlay(fp, existing_overlay) as staged_path:
                                new_data = parser.apply_translation(staged_path, changes)
                        else:
                            new_data = parser.apply_translation(fp, changes)
                        if new_data is None:
                            reason = getattr(parser, "last_apply_error", None)
                            self.logger.warning(f"Failed to apply translations to {fp}: {reason or 'no data'}")
                            failed_files.append(fp)
                            continue

                        payload = self._serialize_for_write(fp, file_ext, parser, new_data)
                        overlay_entry = patch_mgr.write_overlay_file(fp, payload)
                        patch_overlay_entries[rel_url] = overlay_entry

                        if pipeline.cache:
                            orig_file_map = originals_by_file.get(fp, {})
                            for jp, trans_text in changes.items():
                                orig_text = orig_file_map.get(jp, trans_text)
                                pipeline.cache.set(orig_text, trans_text, source_lang, target_lang)

                        saved_files.append(fp)
                    except Exception as file_exc:
                        self.logger.error(f"Error saving overlay for {fp}: {file_exc}")
                        failed_files.append(fp)
                    continue

                # 1. Take atomic backup
                backup_mgr.create_backup(fp)

                try:
                    # 2. Apply translation using parser
                    new_data = parser.apply_translation(fp, changes)
                    if new_data is None:
                        reason = getattr(parser, "last_apply_error", None)
                        self.logger.warning(f"Failed to apply translations to {fp}: {reason or 'no data'}")
                        failed_files.append(fp)
                        continue

                    # 3. Pre-write validation & serialization (same guards as the pipeline)
                    payload = self._serialize_for_write(fp, file_ext, parser, new_data)

                    # 4. Write atomically via safe_write
                    with safe_write(fp, "wb") as f:
                        f.write(payload)

                    # 5. Synchronize into TranslationCache with real original text, keyed the
                    #    same way ScanWorker looks entries up (settings source_lang).
                    if pipeline.cache:
                        orig_file_map = originals_by_file.get(fp, {})
                        for jp, trans_text in changes.items():
                            orig_text = orig_file_map.get(jp, trans_text)
                            pipeline.cache.set(orig_text, trans_text, source_lang, target_lang)

                    saved_files.append(fp)
                except Exception as file_exc:
                    self.logger.error(f"Error saving {fp}: {file_exc}")
                    failed_files.append(fp)
                    backups = backup_mgr.get_backups_for_file(fp)
                    if backups:
                        backup_mgr.restore_backup(backups[-1], fp)
                        self.logger.info(f"Restored {fp} from backup following save error")

            if patch_mgr is not None and (patch_overlay_entries or patch_ui_strings):
                engine_code = getattr(self.app_backend, "detectedEngineCode", "") or (
                    "mv" if os.path.basename(patch_mgr.web_root).lower() == "www" else "mz"
                )
                ui_rel = patch_mgr.write_ui_strings(patch_ui_strings) if patch_ui_strings else None
                patch_mgr.register_runtime_plugin(backup_mgr)
                patch_mgr.finalize_manifest(
                    patch_overlay_entries,
                    engine=engine_code,
                    target_lang=target_lang,
                    ui_strings_file=ui_rel,
                    merge_existing=True,
                )
                refresh_patch = True

            if pipeline.cache:
                pipeline.cache.save()

            if saved_files:
                backup_mgr.create_session_manifest()
                self._store.mark_saved(
                    saved_files,
                    saved_changes={fp: changes_by_file[fp] for fp in saved_files if fp in changes_by_file},
                )

                # Automatically isolate conflicting WOLF archives if WOLF project was saved
                try:
                    from src.core.parsers.wolf_isolation import isolate_conflicting_wolf_archives
                    isolated = isolate_conflicting_wolf_archives(self.projectPath)
                    if isolated:
                        self.logger.info("Isolated %d conflicting WOLF archive(s): %s", len(isolated), ", ".join(isolated))
                except Exception as iso_err:
                    self.logger.warning("Failed to isolate WOLF archives during save: %s", iso_err)

            return {"saved": saved_files, "failed": failed_files, "refresh_patch": refresh_patch}
        except Exception as exc:
            self.logger.error(f"Error during editor save: {exc}")
            return {"saved": saved_files, "failed": failed_files, "refresh_patch": refresh_patch, "error": str(exc)}

    @staticmethod
    def _extract_ui_string_updates(
        changes: dict[str, str],
        orig_file_map: dict[str, str],
    ) -> dict[str, str]:
        """Map changed JS UI entry keys back to original->translated pairs."""
        updates: dict[str, str] = {}
        for json_path, trans_text in changes.items():
            orig_text = orig_file_map.get(json_path)
            if (
                isinstance(orig_text, str)
                and isinstance(trans_text, str)
                and orig_text
                and trans_text
                and orig_text != trans_text
            ):
                updates[orig_text] = trans_text
        return updates

    @staticmethod
    def _serialize_for_write(fp: str, file_ext: str, parser: Any, new_data: Any) -> bytes:
        """Validate *new_data* against the on-disk original and return the bytes to write.

        Mirrors TranslationPipeline's pre-write guards: JSON structural roundtrip,
        tree-sitter JS syntax check, and Ruby Marshal roundtrip. Raises ValueError on
        any validation failure so the caller's backup-restore path handles it.
        """
        import orjson
        from src.core.validation import Validator
        from src.core.parsers.ts_adv_scenario_parser import TS_SCENARIO_EXTENSION

        if file_ext == ".json":
            try:
                with open(fp, "rb") as src:
                    original_json = orjson.loads(src.read())
            except Exception:
                original_json = None
            if original_json is not None:
                val_res = Validator.validate_json_roundtrip(original_json, new_data)
                if not val_res.is_valid:
                    raise ValueError(f"Pre-write JSON validation failed: {', '.join(val_res.errors)}")
                serialized = val_res.metadata.get("serialized_bytes")
                if serialized is not None:
                    return serialized
            return orjson.dumps(new_data)

        if file_ext == ".js":
            if isinstance(new_data, str):
                js_text = new_data
            else:
                prefix = getattr(parser, "_js_prefix", "var $plugins = \n")
                suffix = getattr(parser, "_js_suffix", ";\n")
                js_text = f"{prefix}{orjson.dumps(new_data).decode('utf-8')}{suffix}"
            val_res = Validator.validate_js_syntax(js_text)
            if not val_res.is_valid:
                raise ValueError(f"Pre-write JS validation failed: {', '.join(val_res.errors)}")
            return js_text.encode("utf-8")

        if file_ext in (".rvdata2", ".rxdata", ".rvdata"):
            val_res = Validator.validate_ruby_roundtrip(new_data)
            if not val_res.is_valid:
                raise ValueError(f"Pre-write Ruby validation failed: {', '.join(val_res.errors)}")
            if isinstance(new_data, bytes):
                return new_data
            import io
            import rubymarshal.writer
            buf = io.BytesIO()
            rubymarshal.writer.write(buf, new_data)
            return buf.getvalue()

        if file_ext in (".txt", ".csv", TS_SCENARIO_EXTENSION):
            return new_data.encode("utf-8") if isinstance(new_data, str) else bytes(new_data)

        if file_ext in (".mps", ".dat"):
            if not isinstance(new_data, (bytes, bytearray)):
                raise ValueError(f"Pre-write WOLF validation failed: Expected bytes payload, got {type(new_data)}")
            raw_bytes = bytes(new_data)
            val_res = Validator.validate_wolf_roundtrip(raw_bytes, file_ext, fp)
            if not val_res.is_valid:
                raise ValueError(f"Pre-write WOLF validation failed: {', '.join(val_res.errors)}")
            return raw_bytes

        raise ValueError(f"Unsupported extension for editor save: {file_ext}")

    def _stop_auto_translate(self) -> None:
        """Cancel a running auto-translate job before its SQLite store is closed or replaced."""
        worker = self._auto_translate_worker
        if worker is not None and worker.isRunning():
            worker.cancel()
            worker.wait(5000)
        self._auto_translate_worker = None
        if self._is_auto_translating:
            self._is_auto_translating = False
            self.autoTranslateProgressChanged.emit()

    def _on_project_path_changed(self, new_path: str = "") -> None:
        """Clear stale editor state when another tab changes the active folder."""
        self._stop_auto_translate()
        if self._scan_worker and self._scan_worker.isRunning():
            try:
                self._scan_worker.progress.disconnect()
                self._scan_worker.finished.disconnect()
            except Exception:
                pass
            self._scan_worker.wait(1000)
            self._is_scanning = False
            self.isScanningChanged.emit()

        if self._store:
            self._store.close()
            self._store = None
        self._project_loaded = False
        self._scan_attempted = False
        self._selected_entry = {}
        self._selected_entry_id = 0
        self._table_model.set_rows([])
        self._total_count = 0
        self._total_project_count = 0
        self.projectLoadedChanged.emit()
        self.selectedEntryChanged.emit()
        self._refresh_stats()

    def _on_pipeline_finished(self, success: bool, _summary: str) -> None:
        """When automatic translation pipeline finishes, refresh editor database."""
        if success and self._project_loaded:
            self.loadProject(force_rescan=True)
