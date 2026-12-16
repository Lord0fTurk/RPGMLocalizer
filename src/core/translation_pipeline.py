"""
Translation Pipeline for RPGMLocalizer.
Orchestrates the entire translation workflow including:
- File discovery and parsing
- Text extraction and protection
- Batch translation with caching
- File backup and writing
"""
import os
import shutil
import json
import asyncio
import concurrent.futures
import logging
import re
import time
import tempfile
import hashlib
import threading

import orjson
from collections import Counter
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import QObject, pyqtSignal as Signal

from .translator import GoogleTranslator, TranslationRequest, create_translator
from .translators.services import HyMT2Translator
from .parser_factory import get_parser
from .parsers.js_ast_extractor import JavaScriptAstAuditExtractor
from .parsers.hendrix_csv_parser import HENDRIX_CSV_FILENAME
from .parsers.localization_surfaces import (
    discover_external_localization_surfaces,
    is_external_locale_file,
    looks_like_json_document,
)
from .parsers.plain_text_parser import SUPPORTED_TEXT_FILENAMES
from .parsers.remtairy_js_ui_parser import remtairy_text_manager_filename
from .parsers.remtairy_loc_parser import is_remtairy_loc_file, resolve_remtairy_language
from .parsers.ts_adv_scenario_parser import TS_SCENARIO_EXTENSION
from .glossary import Glossary
from .cache import TranslationCache, get_cache
from src.utils.app_paths import get_cache_dir, get_project_id
from .export_import import TranslationExporter, TranslationImporter
from src.utils.backup import BackupManager, get_backup_manager
from .validation import Validator
from .translation_quality import quality_issue_key, read_quality_issues, translation_issues
from .enums import PipelineStage
from src.utils.file_ops import read_text_file, safe_write
from src.utils.i18n import tr
from .text_merger import TextMerger
from .text_segmenter import SegmentType, segment_text
from .constants import (
    DEFAULT_BATCH_SIZE,
    DEFAULT_CONCURRENCY,
    DEFAULT_REQUEST_DELAY_MS,
    DEFAULT_TIMEOUT_SECONDS,
    DEFAULT_MAX_RETRIES,
    DEFAULT_USE_MULTI_ENDPOINT,
    DEFAULT_ENABLE_LINGVA_FALLBACK
)
from .engine_profiler import EngineProfiler, ProjectProfile, RpgMakerEngine
from .patcher import OverlayFileEntry, PatchManager, load_manifest, resolve_mv_mz_web_root
from .patcher.patch_manifest import compute_file_sha256

def _looks_untranslated(original: str, candidate: str, tag: str, source: str, target: str) -> bool:
    """Flag unchanged dialogue as a warning, allowing names and short UI labels."""
    if source == target or not tag.startswith(("message_dialogue", "scroll_text")):
        return False
    if original.strip() != candidate.strip():
        return False
    visible = " ".join(segment.content for segment in segment_text(original) if segment.type == SegmentType.TEXT)
    return len(re.findall(r"[^\W\d_]+", visible)) > 1 or len(re.findall(r"[ぁ-ヿ一-鿿가-힣]", visible)) >= 4


# The settings UI ships 50/38; older builds used 54/44. A slider still sitting on one of
# these values counts as "untouched" and is replaced by the resolution/font-aware estimate.
DEFAULT_WRAP_STANDARD = 50
DEFAULT_WRAP_PORTRAIT = 38
UNTOUCHED_WRAP_STANDARD = (50, 54)
UNTOUCHED_WRAP_PORTRAIT = (38, 44)

_COMMAND_PARAM0_PATH_RE = re.compile(r"^(?P<prefix>.+\.list)\.(?P<idx>\d+)\.parameters\.0$")


def _is_continuation_dialogue_path(path: str, tag_lookup: dict[str, str]) -> bool:
    """Return True when *path* follows an earlier Show Text (`401`) command in the same list."""
    match = _COMMAND_PARAM0_PATH_RE.match(path)
    if not match:
        return False
    idx = int(match.group("idx"))
    if idx <= 0:
        return False
    prev_path = f"{match.group('prefix')}.{idx - 1}.parameters.0"
    return tag_lookup.get(prev_path, "").startswith("message_dialogue")


_JS_EXTRACTION_LOCK = threading.Lock()


class TranslationPipeline(QObject):
    """
    Main translation pipeline that orchestrates the entire workflow.
    """

    RAW_JS_AUDIT_EXCLUDED_DIRS = {"libs"}
    RAW_JS_AUDIT_EXCLUDED_FILES = {"plugins.js"}
    RAW_JS_AUDIT_TOP_SAMPLE_LIMIT = 8
    IGNORED_DATA_FILE_SUFFIXES = (
        "_backup.json",
        ".backup.json",
        ".bak.json",
    )
    TRANSLATE_WINDOW_SIZE = 200  # requests per translator call; bounds work lost on Stop
    # Errors that no retry can fix (see AsyncBaseAITranslator._describe_api_error).
    FATAL_AI_ERRORS = ("HTTP 401", "No credit left")
    HENDRIX_PLUGIN_NAME = "Hendrix_Localization"
    TS_DECODE_PLUGIN_NAME = "TS_Decode"
    CUSTOM_SURFACE_KEYS = {
        "hendrix_csv": "Hendrix Localization CSV",
        "ts_adv_scenarios": "TS_ADV scenarios",
        "remtairy_loc": "Remtairy loc JSON",
        "external_locales": "External locale JSON",
    }
    
    # Signals for UI updates
    stage_changed = Signal(str, str)     # stage_value, message
    progress_updated = Signal(int, int, str)  # current, total, text
    log_message = Signal(str, str)       # level, message
    finished = Signal(bool, str)         # success, message

    def __init__(self, settings: dict):
        """
        Initialize the pipeline.
        
        Args:
            settings: Dictionary containing:
                - project_path: Path to RPG Maker project
                - target_lang: Target language code (e.g., 'tr')
                - source_lang: Source language code (e.g., 'en', 'auto')
                - glossary_path: Optional path to glossary file
                - use_cache: Whether to use translation cache
                - backup_enabled: Whether to create backups
        """
        super().__init__()
        self.settings = settings
        self.should_stop = False
        
        # Get performance settings (defaults from constants.py: 12 concurrent, 100 batch)
        concurrency = self.settings.get("concurrent_requests", DEFAULT_CONCURRENCY)
        batch_size = self.settings.get("batch_size", DEFAULT_BATCH_SIZE)
        
        self.translator = create_translator(self.settings)
        self.merger = TextMerger(batch_size=1 if isinstance(self.translator, HyMT2Translator) else batch_size)
        self.logger = logging.getLogger("Pipeline")
        self.js_ast_audit_extractor = JavaScriptAstAuditExtractor()
        
        # Optional components
        self.glossary: Glossary | None = None
        self.cache: TranslationCache | None = None
        self.backup_manager: BackupManager | None = None
        self.importer: TranslationImporter = TranslationImporter()
        # Progress throttling
        self._last_progress_update: float = 0
        self._progress_throttle_ms: int = self.settings.get("progress_throttle_ms", 250)
        
        # Engine profiling
        self._project_profile: ProjectProfile | None = None
        
        # Store parsed data for deferred backup (avoid re-parsing)
        self._parsed_data_cache: dict[str, Any] = {}
        self.quality_issues: list[dict[str, str]] = []
        self._defer_quality_report = False
        self._pending_patch_font_path: str | None = None
        self._pending_patch_font_family: str | None = None
        self._cache_engine = self._normalize_cache_engine(self.settings.get("engine", "google"))
        
        # Initialize optional components based on settings
        self._init_components()

    def _init_components(self):
        """Initialize optional components based on settings."""
        # Glossary
        glossary_path = self.settings.get('glossary_path')
        if self.settings.get('use_glossary', False) and glossary_path and os.path.exists(glossary_path):
            self.glossary = Glossary(glossary_path)
            self.logger.info(f"Loaded glossary with {len(self.glossary)} terms")
        
        # Cache
        if self.settings.get('use_cache', True):
            cache_dir = self.settings.get('cache_dir')
            project_path = self.settings.get('project_path')
            target_lang = self.settings.get('target_lang', 'tr')
            project_id = get_project_id(project_path) if project_path else None
            self.cache = get_cache(cache_dir=cache_dir, project_id=project_id, target_lang=target_lang)
            if project_id:
                self.logger.info(f"Using translation cache: [{project_id}] ({target_lang})")
            else:
                self.logger.info("Translation cache enabled (global)")

        # Backup
        if self.settings.get('backup_enabled', True):
            backup_dir = self.settings.get('backup_dir')
            self.backup_manager = BackupManager(backup_dir)
            self.logger.info("Backup system enabled")

    @staticmethod
    def _normalize_cache_engine(engine: Any) -> str:
        """Map engine aliases to one id so equivalent engines share cached translations."""
        name = str(engine or "google").lower().strip()
        if name in ("lingva", "google"):
            return "google"
        if name in ("ollama", "local", "lmstudio", "local_llm"):
            return "local_llm"
        return name

    def _cache_source_lang(self, source_lang: str) -> str:
        """Keep Hy-MT2 jobs with different model, glossary or style apart."""
        if not isinstance(self.translator, HyMT2Translator):
            return source_lang
        glossary_path = self.settings.get("glossary_path", "")
        glossary_data = b""
        if self.glossary and glossary_path and os.path.isfile(glossary_path):
            with open(glossary_path, "rb") as file:
                glossary_data = file.read()
        context = "\x00".join((
            self.translator.model, self.translator.style,
            self.translator.base_url,
        )).encode("utf-8") + glossary_data
        return source_lang + "#hy:" + hashlib.sha256(context).hexdigest()[:16]

    def _quality_report_path(self) -> str:
        custom_cache = self.settings.get("cache_dir")
        if custom_cache:
            return os.path.join(os.fspath(custom_cache), "quality_review.json")
        if self.cache:
            return os.path.join(self.cache.cache_dir, "quality_review.json")
        project_id = get_project_id(self.settings.get("project_path", ""))
        return os.path.join(os.fspath(get_cache_dir(project_id=project_id, target_lang=self.settings.get("target_lang", "tr"))), "quality_review.json")

    def _save_quality_report(self) -> None:
        if self._defer_quality_report:
            return
        path = self._quality_report_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with safe_write(path, "w", encoding="utf-8") as file:
            json.dump({
                "version": 1,
                "project_id": get_project_id(self.settings.get("project_path", "")),
                "target_lang": self.settings.get("target_lang", "tr"),
                "issues": self.quality_issues,
            }, file, ensure_ascii=False, indent=2)
        if self.quality_issues:
            self.log_message.emit("warning", f"{len(self.quality_issues)} translations need review: {path}")

    def run(self):
        """Main entry point - runs the pipeline."""
        try:
            self.run_pipeline()
        except Exception as e:
            self.logger.exception("Pipeline Error")
            self.finished.emit(False, str(e))

    def stop(self):
        """Request pipeline stop."""
        self.should_stop = True

    def run_pipeline(self):
        """Execute the translation pipeline."""
        project_path = self.settings.get("project_path")
        target_lang = self.settings.get("target_lang", "tr")
        source_lang = self.settings.get("source_lang", "auto")

        # Validation
        if not project_path or not os.path.exists(project_path):
            self.finished.emit(False, "Project path not found")
            return

        self.stage_changed.emit(PipelineStage.VALIDATING.value, "Scanning project...")
        engine_id = self.settings.get("engine", "google")
        self.log_message.emit("info", f"Translation engine: {engine_id} ({type(self.translator).__name__})")
        self.log_message.emit("info", f"Project: {project_path}")
        if self.cache:
            self.log_message.emit("info", f"Translation cache directory: {self.cache.cache_dir}")
        if self.backup_manager:
            self.log_message.emit("info", "Backup system enabled (original game files will be backed up before modification)")
        
        # Find Data folder
        data_dir = self._find_data_dir(project_path)
        if not data_dir:
            self.finished.emit(False, "Data folder not found. Is this an RPG Maker project?")
            return

        self.log_message.emit("info", f"Data folder: {data_dir}")
        
        # Engine profiling for project analysis
        try:
            self._project_profile = EngineProfiler(project_path).profile()
            self._log_engine_profile()
        except Exception as e:
            self.logger.warning(f"Engine profiling failed: {e}")
        
        # Word-wrap compatibility hint
        if self._project_profile and self._project_profile.has_wordwrap_plugins:
            if not self.settings.get("auto_wordwrap", False) and not self.settings.get("visustella_wordwrap", False):
                self.log_message.emit("info", "💡 Tip: Detected Message/WordWrap plugins. You might want to enable 'Auto Word-Wrap' in settings for better dialogue formatting.")

        # Resolution-aware word-wrap hint
        if self._project_profile and self._project_profile.window_width > 0:
            est_std = self._project_profile.estimated_char_limit()
            est_portrait = self._project_profile.estimated_portrait_char_limit()
            self.log_message.emit(
                "info",
                f"🖥️ Detected game resolution {self._project_profile.window_width}×{self._project_profile.window_height} — "
                f"auto word-wrap limits: {est_std} chars (standard) / {est_portrait} chars (portrait)",
            )

        # Font installation (pre-translation)
        patch_web_root = self._resolve_patch_web_root(project_path)
        self._pending_patch_font_path = None
        self._pending_patch_font_family = None
        resolved_font_path = self.settings.get("font_path", "")
        review_only = self.settings.get("retry_review_only", False)
        if review_only and patch_web_root:
            manifest = load_manifest(patch_web_root)
            if manifest is not None and manifest.target_lang != target_lang:
                self.finished.emit(False, "The installed patch uses a different target language.")
                return
        if not review_only and not resolved_font_path and self.settings.get("font_use_noto", False):
            from src.core.font_manager import download_noto_sans
            noto = download_noto_sans(
                progress_callback=lambda msg: self.log_message.emit("info", msg),
            )
            if noto:
                resolved_font_path = str(noto)

        if resolved_font_path and not review_only:
            if patch_web_root:
                self._stage_patch_font(resolved_font_path)
            else:
                self._install_project_font(resolved_font_path, project_path)
        
        # Collect files
        files = self._collect_files(data_dir)
        if not files:
            # Check if this project contains packaged/encrypted WOLF archives
            has_wolf_archive = False
            try:
                search_dirs = [project_path]
                if data_dir and os.path.isdir(data_dir):
                    search_dirs.append(data_dir)
                for d in ("data", "Data"):
                    sub_d = os.path.join(project_path, d)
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
                self.log_message.emit("warning", msg)
                self.finished.emit(False, msg)
            else:
                msg = LocaleManager.get_text(
                    "status_no_translatable_files",
                    default="No translatable files found in the project data directory.",
                )
                self.finished.emit(False, msg)
            return

        self._emit_custom_surface_summary(files)

        coverage_requested = self.settings.get("coverage_audit", False) or bool(self.settings.get("coverage_report_path"))
        if coverage_requested:
            try:
                coverage_report = self._build_coverage_report(project_path, data_dir, files)
                self._emit_coverage_audit(coverage_report)

                coverage_report_path = self.settings.get("coverage_report_path")
                if coverage_report_path:
                    self._write_coverage_report(coverage_report, coverage_report_path)
            except Exception as error:
                self.logger.warning(f"Coverage audit skipped: {error}")
                self.log_message.emit("warning", f"Coverage audit skipped: {error}")

        self.log_message.emit("info", f"Found {len(files)} files to process")

        previous_issues: dict[tuple[str, str], dict[str, str]] = {}
        wanted: dict[tuple[str, str], dict[str, str]] = {}
        if review_only:
            report_issues = read_quality_issues(
                self._quality_report_path(), project_id=get_project_id(project_path), target_lang=target_lang
            )
            previous_issues = {quality_issue_key(issue): issue for issue in report_issues}
            selection = self.settings.get("review_selection")
            wanted = previous_issues if selection is None else {
                key: previous_issues[key] for key in selection if key in previous_issues
            }
            wanted_files = {path for path, _ in wanted}
            files = [path for path in files if os.path.normcase(os.path.normpath(path)) in wanted_files]

        self.stage_changed.emit(PipelineStage.PARSING.value, "Extracting text...")
        self.progress_updated.emit(0, len(files), f"Parsing files... 0/{len(files)}")
        all_entries, parsed_files, all_listed = self._extract_all_text(
            files,
            progress_callback=lambda current, total, _message: self.progress_updated.emit(
                current, total, f"Parsing files... {current}/{total}"
            ),
        )
        
        if self.should_stop:
            self.finished.emit(False, "Stopped by user")
            return

        if not review_only and not all_entries and not all_listed:
            self.finished.emit(True, "No text found to translate.")
            return

        total = len(all_entries)
        self.log_message.emit("info", f"Extracted {total} text entries ({len(all_listed)} listed for review)")
        ready_to_save: dict[tuple[str, str], str] = {}
        if review_only:
            selected_entries = []
            for entry in all_entries:
                path, key, original, _tag = entry
                issue = wanted.get((os.path.normcase(path), key))
                if not issue or issue["original"] != original:
                    continue
                selected_entries.append(entry)
                if issue.get("kind") == "save" and not translation_issues(original, issue["candidate"]):
                    ready_to_save[(path, key)] = issue["candidate"]
            all_entries = selected_entries
            total = len(all_entries)
            if not all_entries:
                self.finished.emit(False, "No matching review entries. The source text may have changed.")
                return
            self.log_message.emit("info", f"Retrying {total} review entries")
        
        # Export option (if requested)
        export_path = self.settings.get('export_path')
        if export_path and not review_only:
            is_distinct = self.settings.get('export_distinct', False)
            self._export_entries(all_entries, export_path, distinct=is_distinct, listed=all_listed)
            if self.settings.get('export_only', False):
                self.finished.emit(True, f"Exported {total} entries (Distinct: {is_distinct}) to {export_path}")
                return

        # Initialize Importer
        self.importer = TranslationImporter()
        
        # Check for import file
        import_path = self.settings.get('import_path')
        if not review_only and import_path and os.path.exists(import_path):
            self.importer.import_file(import_path)
            stats = self.importer.get_stats()
            self.log_message.emit("info", f"Imported {stats['imported']} translations (Global rules: {stats['global_rules']})")
        
        # Translate remaining entries
        self.stage_changed.emit(PipelineStage.TRANSLATING.value, f"Processing {total} entries...")
        self._defer_quality_report = True
        try:
            to_translate = [entry for entry in all_entries if entry[:2] not in ready_to_save]
            results_map = (
                self._translate_entries(to_translate, source_lang, target_lang) if to_translate else {}
            )
            results_map.update(ready_to_save)

            if self.should_stop:
                self.finished.emit(False, "Stopped by user")
                return

            # Apply and Save
            self.stage_changed.emit(PipelineStage.SAVING.value, "Saving files...")
            failed_files = self._save_translations(parsed_files, results_map)
            if review_only:
                for file, key, _original, _tag in all_entries:
                    previous_issues.pop((os.path.normcase(file), key), None)
            previous_issues.update((quality_issue_key(issue), issue) for issue in self.quality_issues)
            for file, key, original, tag in all_entries:
                candidate = results_map.get((file, key))
                if candidate is None and not review_only:
                    candidate = self.importer.get_translation(file, key, original)
                issue_key = (os.path.normcase(file), key)
                if not candidate:
                    previous_issues.setdefault(issue_key, {
                        "file": file, "key": key, "original": original, "candidate": "",
                        "reason": "", "kind": "missing",
                    })
                elif file in failed_files:
                    previous_issues[issue_key] = {
                        "file": file, "key": key, "original": original, "candidate": candidate,
                        "reason": failed_files[file], "kind": "save",
                    }
                elif _looks_untranslated(original, candidate, tag, source_lang, target_lang):
                    previous_issues[issue_key] = {
                        "file": file, "key": key, "original": original, "candidate": candidate,
                        "reason": "", "kind": "unchanged",
                    }
            self.quality_issues = list(previous_issues.values())
        finally:
            self._defer_quality_report = False
            if self.cache:
                self.cache.save(compact=True)
                stats = self.cache.get_stats()
                self.log_message.emit("info", f"Cache stats: {stats['hits']} hits, {stats['misses']} misses ({stats['hit_rate']})")

        self._save_quality_report()
        if self.should_stop:
            self.finished.emit(False, "Stopped by user")
        elif failed_files:
            self.finished.emit(False, f"{len(failed_files)} file(s) could not be saved. See the log and review list.")
        else:
            self.stage_changed.emit(PipelineStage.COMPLETED.value, "Done!")
            self.finished.emit(True, f"Translation completed! Processed {total} entries.")

    def _find_child_case_insensitive(self, parent_dir: str, target_name: str, must_be_dir: bool) -> Optional[str]:
        """Find a direct child by name, tolerating case differences on case-sensitive filesystems."""
        if not parent_dir or not os.path.isdir(parent_dir):
            return None

        target_lower = target_name.lower()
        try:
            with os.scandir(parent_dir) as entries:
                for entry in entries:
                    if entry.name.lower() != target_lower:
                        continue
                    if must_be_dir and entry.is_dir():
                        return entry.path
                    if not must_be_dir and entry.is_file():
                        return entry.path
        except OSError:
            return None
        return None

    def _find_file_in_subdir_case_insensitive(self, base_dir: str, subdir_name: str, filename: str) -> Optional[str]:
        """Find `base_dir/subdir_name/filename` using case-insensitive matching for both path segments."""
        subdir_path = self._find_child_case_insensitive(base_dir, subdir_name, must_be_dir=True)
        if not subdir_path:
            return None
        return self._find_child_case_insensitive(subdir_path, filename, must_be_dir=False)

    def _find_data_dir(self, project_path: str) -> Optional[str]:
        """Find the Data directory in an RPG Maker project."""
        # MV/MZ web export structure
        candidates = [
            os.path.join(project_path, "www", "data"),
            os.path.join(project_path, "data"),
            os.path.join(project_path, "Data"),  # VX Ace
        ]
        
        for path in candidates:
            if os.path.exists(path) and os.path.isdir(path):
                return path

        # Case-insensitive fallback for Linux/macOS.
        www_dir = self._find_child_case_insensitive(project_path, "www", must_be_dir=True)
        if www_dir:
            www_data = self._find_child_case_insensitive(www_dir, "data", must_be_dir=True)
            if www_data:
                return www_data

        root_data = self._find_child_case_insensitive(project_path, "data", must_be_dir=True)
        if root_data:
            return root_data
        
        return None

    def _collect_files(self, data_dir: str) -> List[str]:
        """Collect translatable files from data directory and other sources."""
        extensions = ('.json', '.rvdata2', '.rxdata', '.rvdata')
        files = []
        
        # Standard Data folder
        with os.scandir(data_dir) as entries:
            for entry in entries:
                if not entry.is_file() or not entry.name.lower().endswith(extensions):
                    continue
                if self._should_skip_data_file(entry.name):
                    self.logger.debug("Skipping backup data file: %s", entry.name)
                    continue
                if entry.name.lower().endswith('.json') and not self._looks_like_json_document(entry.path):
                    self.logger.debug("Skipping non-JSON sidecar: %s", entry.name)
                    continue
                files.append(entry.path)

        # WOLF RPG Editor support (Data/MapData/**/*.mps, Data/BasicData/CommonEvent.dat, Data/BasicData/*.dat)
        wolf_map_dir = self._find_child_case_insensitive(data_dir, "MapData", must_be_dir=True)
        if wolf_map_dir:
            for root, _, filenames in os.walk(wolf_map_dir):
                for fn in sorted(filenames):
                    if fn.lower().endswith(".mps"):
                        files.append(os.path.join(root, fn))

        wolf_basic_dir = self._find_child_case_insensitive(data_dir, "BasicData", must_be_dir=True)
        if wolf_basic_dir:
            for root, _, filenames in os.walk(wolf_basic_dir):
                for fn in sorted(filenames):
                    fn_lower = fn.lower()
                    if fn_lower.endswith(".dat"):
                        if fn_lower in ("game.dat", "sysdatabasebasic.dat"):
                            continue
                        if fn_lower == "commonevent.dat":
                            files.append(os.path.join(root, fn))
                        else:
                            # Database file: only include if companion .project exists
                            proj_fn = os.path.splitext(fn)[0] + ".project"
                            if os.path.isfile(os.path.join(root, proj_fn)):
                                files.append(os.path.join(root, fn))

        # WOLF RPG Editor external scenario texts (Data/Evtext/**/*.txt)
        wolf_evtext_dir = self._find_child_case_insensitive(data_dir, "Evtext", must_be_dir=True)
        if wolf_evtext_dir:
            for root, _, filenames in os.walk(wolf_evtext_dir):
                for fn in sorted(filenames):
                    if fn.lower().endswith(".txt"):
                        files.append(os.path.join(root, fn))

        # Check for direct .mps or .dat files in data_dir (e.g. flat directory layouts)
        with os.scandir(data_dir) as entries:
            for entry in entries:
                if not entry.is_file():
                    continue
                name_lower = entry.name.lower()
                if name_lower.endswith(".mps"):
                    if entry.path not in files:
                        files.append(entry.path)
                elif name_lower.endswith(".dat") and name_lower not in ("game.dat", "sysdatabasebasic.dat"):
                    if name_lower == "commonevent.dat":
                        if entry.path not in files:
                            files.append(entry.path)
                    else:
                        proj_file = os.path.splitext(entry.path)[0] + ".project"
                        if os.path.isfile(proj_file) and entry.path not in files:
                            files.append(entry.path)
        
        # MV Plugin configuration (js/plugins.js)
        # Search relative to data_dir (e.g. data is www/data, so js is ../js)
        project_root = os.path.dirname(data_dir)
        plugin_js = self._find_file_in_subdir_case_insensitive(project_root, "js", "plugins.js")
        if not plugin_js:
            # Try sibling of Data
            plugin_js = self._find_file_in_subdir_case_insensitive(os.path.dirname(project_root), "js", "plugins.js")

        if plugin_js and os.path.exists(plugin_js):
            if self.settings.get("translate_plugins_js", False):
                files.append(plugin_js)
            else:
                self.log_message.emit("info", "Skipping js/plugins.js translation (disabled in settings)")

        discovery = discover_external_localization_surfaces(project_root, plugin_js, self.settings)
        self.settings.update(discovery.settings_updates)
        for level, msg in discovery.logs:
            self.log_message.emit(level, msg)

        if plugin_js and os.path.exists(plugin_js):
            # Plugin JS UI extraction runs after surface discovery so remtairy_language is known.
            self._maybe_collect_plugin_js_ui_files(project_root, files)

        seen_paths = {os.path.normcase(os.path.abspath(p)) for p in files}
        for ext_path in discovery.files:
            norm_ext = os.path.normcase(os.path.abspath(ext_path))
            if norm_ext not in seen_paths:
                seen_paths.add(norm_ext)
                files.append(ext_path)

        files.extend(self._collect_safe_text_files(data_dir))
            
        # Sort files to ensure DB files come first (not strictly necessary but good for logs)
        def _sort_key(f):
            name = os.path.basename(f).lower()
            db_files = ['system.json', 'actors.json', 'classes.json', 'skills.json', 'items.json', 'weapons.json', 'armors.json', 'enemies.json', 'states.json']
            for i, dbf in enumerate(db_files):
                if dbf in name: return i
            return 100
            
        files.sort(key=lambda x: (_sort_key(x), x))
        return files

    def _looks_like_json_document(self, file_path: str) -> bool:
        """Return True when a `.json` file appears to contain a JSON object/array."""
        return looks_like_json_document(file_path)

    def _should_skip_data_file(self, filename: str) -> bool:
        """Return True for obvious backup/duplicate data JSON files."""
        if not isinstance(filename, str):
            return False
        filename_lower = filename.lower()
        if filename_lower.endswith(self.IGNORED_DATA_FILE_SUFFIXES):
            return True
        return bool(re.search(r" - copy(?: \(\d+\))?\.json$", filename_lower))

    def _collect_custom_translation_files(self, project_root: str, plugin_js: Optional[str]) -> List[str]:
        """Collect supported non-standard translation surfaces discovered from plugins."""
        discovery = discover_external_localization_surfaces(project_root, plugin_js, self.settings)
        self.settings.update(discovery.settings_updates)
        return discovery.files

    def _read_ts_decode_key(self, plugin_entry: Dict[str, Any]) -> int:
        """Read the TS_Decode XOR key from plugin parameters."""
        params = plugin_entry.get("parameters")
        if not isinstance(params, dict):
            return 255
        try:
            return int(params.get("Key", 255))
        except (TypeError, ValueError):
            return 255

    def _get_active_plugin(self, plugin_js_path: str, plugin_name: str) -> Optional[Dict[str, Any]]:
        """Return the active plugin entry from `plugins.js` when present."""
        try:
            with open(plugin_js_path, "r", encoding="utf-8-sig") as handle:
                payload = handle.read()
        except OSError:
            return None

        try:
            start = payload.find("[")
            end = payload.rfind("]")
            if start < 0 or end < 0:
                return None
            plugins = json.loads(payload[start : end + 1])
        except (json.JSONDecodeError, OSError, TypeError, ValueError):
            return None

        for plugin in plugins:
            if not isinstance(plugin, dict):
                continue
            if plugin.get("name") == plugin_name and plugin.get("status") is True:
                return plugin
        return None

    def _has_active_plugin(self, plugin_js_path: str, plugin_name: str) -> bool:
        """Return True when `plugins.js` contains an enabled plugin entry."""
        return self._get_active_plugin(plugin_js_path, plugin_name) is not None

    def _emit_custom_surface_summary(self, files: List[str]) -> None:
        """Log detected custom translation surfaces for user visibility."""
        counts = self._custom_surface_counts(files)
        if not counts:
            return

        formatted = ", ".join(
            f"{self.CUSTOM_SURFACE_KEYS.get(key, key)}: {count}"
            for key, count in counts.items()
        )
        self.log_message.emit("info", f"Detected custom translation surfaces -> {formatted}")

    def _custom_surface_counts(self, files: List[str]) -> Dict[str, int]:
        """Count known non-standard translation surfaces in the collected file list."""
        counts: Dict[str, int] = {}
        extra_dirs = self.settings.get("external_locale_dirs")
        for file_path in files:
            basename = os.path.basename(file_path).lower()
            extension = os.path.splitext(file_path)[1].lower()
            if basename == HENDRIX_CSV_FILENAME:
                counts["hendrix_csv"] = counts.get("hendrix_csv", 0) + 1
            elif extension == TS_SCENARIO_EXTENSION:
                counts["ts_adv_scenarios"] = counts.get("ts_adv_scenarios", 0) + 1
            elif is_remtairy_loc_file(file_path):
                counts["remtairy_loc"] = counts.get("remtairy_loc", 0) + 1
            elif is_external_locale_file(file_path, extra_dir_names=extra_dirs):
                counts["external_locales"] = counts.get("external_locales", 0) + 1
        return counts

    def analyze_project_coverage(self, project_path: str) -> Dict[str, Any]:
        """Analyze which safe and audit-only text surfaces exist in a project."""
        data_dir = self._find_data_dir(project_path)
        if not data_dir:
            raise FileNotFoundError(f"Data folder not found under project path: {project_path}")

        collected_files = self._collect_files(data_dir)
        coverage_report = self._build_coverage_report(project_path, data_dir, collected_files)
        self._emit_coverage_audit(coverage_report)

        coverage_report_path = self.settings.get("coverage_report_path")
        if coverage_report_path:
            self._write_coverage_report(coverage_report, coverage_report_path)

        return coverage_report

    def _collect_safe_text_files(self, data_dir: str) -> List[str]:
        """Collect explicitly allowlisted text files from the data directory."""
        safe_files: List[str] = []

        try:
            with os.scandir(data_dir) as entries:
                for entry in entries:
                    if not entry.is_file():
                        continue
                    if entry.name.lower() in SUPPORTED_TEXT_FILENAMES:
                        safe_files.append(entry.path)
        except OSError as error:
            self.logger.warning(f"Failed to scan safe text files in {data_dir}: {error}")

        return safe_files

    def _find_plugin_js_dir(self, project_root: str) -> Optional[str]:
        """Return the `js/plugins` directory path if present under *project_root*."""
        js_dir = self._find_child_case_insensitive(project_root, "js", must_be_dir=True)
        if not js_dir:
            js_dir = self._find_child_case_insensitive(os.path.dirname(project_root), "js", must_be_dir=True)
        if not js_dir:
            return None
        plugin_js_dir = self._find_child_case_insensitive(js_dir, "plugins", must_be_dir=True)
        return plugin_js_dir if plugin_js_dir and os.path.isdir(plugin_js_dir) else None

    def _collect_remtairy_ui_js_files(self, plugin_js_dir: str, files: List[str], seen_paths: set[str]) -> None:
        """Append Remtairy UI JS sources in patch mode for `ui_strings.json` extraction."""
        tm_default = self._find_child_case_insensitive(plugin_js_dir, "RemtairyTextManager.js", must_be_dir=False)
        rem_lang = self.settings.get("remtairy_language")
        if not rem_lang and not tm_default:
            return

        resolved_lang = rem_lang or resolve_remtairy_language(self.settings.get("source_lang", "auto"), None)
        target_names = (remtairy_text_manager_filename(resolved_lang), "RemtairyMisc.js")
        for target_name in target_names:
            found = self._find_child_case_insensitive(plugin_js_dir, target_name, must_be_dir=False)
            if not found:
                continue
            norm = os.path.normcase(os.path.abspath(found))
            if norm not in seen_paths:
                seen_paths.add(norm)
                files.append(found)
                self.log_message.emit("info", f"Added Remtairy UI JS surface for runtime patch ({resolved_lang}): {os.path.basename(found)}")

    def _maybe_collect_plugin_js_ui_files(self, project_root: str, files: List[str]) -> None:
        """Conditionally collect plugin JS files for non-destructive runtime UI extraction."""
        enable_ui_extraction = self.settings.get("plugin_js_ui_extraction", True)
        in_patch_mode = bool(self.settings.get("mv_mz_patch_mode", True))
        if not enable_ui_extraction and not in_patch_mode:
            return

        plugin_js_dir = self._find_plugin_js_dir(project_root)
        if not plugin_js_dir:
            return

        seen_paths = {os.path.normcase(os.path.abspath(p)) for p in files}
        if in_patch_mode:
            self._collect_remtairy_ui_js_files(plugin_js_dir, files, seen_paths)

        if not enable_ui_extraction:
            return

        if self._project_profile:
            should_activate = (
                self._project_profile.has_shop_signals
                or self._project_profile.has_quest_signals
                or self._project_profile.is_ui_heavy
            )
            if not should_activate:
                self.log_message.emit("debug", "Plugin JS UI extraction skipped: no shop/quest/UI-heavy signals")
                return

        try:
            with os.scandir(plugin_js_dir) as entries:
                for entry in entries:
                    if not entry.is_file() or not entry.name.lower().endswith('.js'):
                        continue
                    norm = os.path.normcase(os.path.abspath(entry.path))
                    if norm in seen_paths:
                        continue
                    if self._is_safe_plugin_js_file(entry.name):
                        seen_paths.add(norm)
                        files.append(entry.path)
                        self.log_message.emit("debug", f"Added plugin JS for UI extraction: {entry.name}")
        except OSError as error:
            self.logger.warning(f"Failed to scan plugin JS directory: {error}")

    def _is_safe_plugin_js_file(self, filename: str) -> bool:
        """Check if plugin JS file should be scanned for safe UI strings."""
        filename_lower = filename.lower()
        excluded_exact = {
            "rpgmlocalizer_patch.js",
            "dktools.js",
            "saba_tachie.js",
            "yep_coreengine.js",
            "yep_battleenginecore.js",
            "yep_x_coreupdatesopt.js",
        }
        if filename_lower in excluded_exact or filename_lower.startswith("remtairytextmanager"):
            return False

        safe_patterns = [
            r'shop', r'merchant', r'buy', r'sell', r'trade',
            r'quest', r'mission', r'objective', r'journal',
            r'ui_', r'uielement', r'menu',
        ]
        if self.settings.get("mv_mz_patch_mode", True):
            safe_patterns.extend([r'title', r'hud', r'status', r'tooltip'])

        for pattern in safe_patterns:
            if re.search(pattern, filename_lower):
                return True
        return False

    def _build_coverage_report(self, project_path: str, data_dir: str, collected_files: List[str]) -> Dict[str, Any]:
        """Build a coverage report for known text surfaces and audit-only JS files."""
        normalized_project_path = os.path.normpath(project_path)
        collected_set = {os.path.normpath(path) for path in collected_files}

        collected_by_extension: Dict[str, int] = {}
        for file_path in collected_files:
            extension = os.path.splitext(file_path)[1].lower() or "<no_ext>"
            collected_by_extension[extension] = collected_by_extension.get(extension, 0) + 1

        safe_text_files = self._collect_safe_text_files(data_dir)
        raw_js_files = self._collect_raw_js_audit_files(data_dir)
        raw_js_candidates: List[Dict[str, Any]] = []
        total_raw_js_candidates = 0
        raw_js_engines: Dict[str, int] = {}
        raw_js_bucket_totals: Counter[str] = Counter()
        raw_js_readiness: Counter[str] = Counter()
        raw_js_promising_files: List[str] = []

        for js_path in raw_js_files:
            entries, engine, audit_meta = self._extract_entries_for_audit(js_path)
            raw_js_engines[engine] = raw_js_engines.get(engine, 0) + 1
            raw_js_bucket_totals.update(audit_meta.get("confidence_buckets", {}))
            write_readiness = audit_meta.get("write_readiness")
            if write_readiness:
                raw_js_readiness.update([write_readiness])
            if not entries:
                continue

            relative_path = self._to_relative_project_path(normalized_project_path, js_path)
            total_raw_js_candidates += len(entries)
            raw_js_candidates.append({
                "path": relative_path,
                "engine": engine,
                "candidate_entries": len(entries),
                "confidence_buckets": audit_meta.get("confidence_buckets", {}),
                "write_readiness": write_readiness,
                "top_score": audit_meta.get("top_score"),
                "samples": [text[:120] for _path, text, _tag in entries[:3]],
            })
            if write_readiness == "promising":
                raw_js_promising_files.append(relative_path)

        raw_js_candidates.sort(key=lambda item: (-item["candidate_entries"], item["path"]))

        return {
            "project_path": normalized_project_path,
            "data_dir": os.path.normpath(data_dir),
            "collected": {
                "total_files": len(collected_files),
                "by_extension": collected_by_extension,
                "files": [
                    self._to_relative_project_path(normalized_project_path, path)
                    for path in sorted(collected_set)
                ],
            },
            "safe_text_surfaces": {
                "supported_filenames": sorted(SUPPORTED_TEXT_FILENAMES),
                "collected": [
                    self._to_relative_project_path(normalized_project_path, path)
                    for path in sorted(safe_text_files)
                    if os.path.normpath(path) in collected_set
                ],
                "missed": [
                    self._to_relative_project_path(normalized_project_path, path)
                    for path in sorted(safe_text_files)
                    if os.path.normpath(path) not in collected_set
                ],
            },
            "custom_surfaces": {
                "detected": self._custom_surface_counts(collected_files),
            },
            "raw_js_audit": {
                "total_files": len(raw_js_files),
                "engines": raw_js_engines,
                "confidence_buckets": dict(raw_js_bucket_totals),
                "write_readiness": dict(raw_js_readiness),
                "promising_files": sorted(raw_js_promising_files),
                "files_with_candidates": len(raw_js_candidates),
                "candidate_entries": total_raw_js_candidates,
                "files": raw_js_candidates,
            },
        }

    def _collect_raw_js_audit_files(self, data_dir: str) -> List[str]:
        """Collect engine/plugin JS files for audit-only coverage checks."""
        js_dir = self._find_js_dir(data_dir)
        if not js_dir:
            return []

        audit_files: List[str] = []
        for root, dirs, files in os.walk(js_dir):
            dirs[:] = [name for name in dirs if name.lower() not in self.RAW_JS_AUDIT_EXCLUDED_DIRS]
            relative_root = os.path.relpath(root, js_dir).replace("\\", "/")

            for filename in files:
                if not filename.lower().endswith(".js"):
                    continue
                if filename.lower() in self.RAW_JS_AUDIT_EXCLUDED_FILES:
                    continue

                relative_path = filename if relative_root == "." else f"{relative_root}/{filename}"
                lower_relative_path = relative_path.lower()
                lower_filename = filename.lower()

                if lower_relative_path.startswith("plugins/") or lower_filename.startswith("rpg_") or lower_filename == "main.js":
                    audit_files.append(os.path.join(root, filename))

        audit_files.sort()
        return audit_files

    def _find_js_dir(self, data_dir: str) -> Optional[str]:
        """Find the JS directory associated with a data directory."""
        project_root = os.path.dirname(data_dir)
        js_dir = self._find_child_case_insensitive(project_root, "js", must_be_dir=True)
        if js_dir:
            return js_dir
        return self._find_child_case_insensitive(os.path.dirname(project_root), "js", must_be_dir=True)

    def _extract_entries_for_audit(
        self,
        file_path: str,
    ) -> Tuple[List[Tuple[str, str, str]], str, Dict[str, Any]]:
        """Extract entries for coverage auditing without affecting the main pipeline."""
        if file_path.lower().endswith(".js"):
            candidates, engine = self.js_ast_audit_extractor.extract_audit_candidates(file_path)
            filtered_candidates = [
                candidate
                for candidate in candidates
                if self._should_keep_extracted_text(candidate.text)
            ]
            summary = self.js_ast_audit_extractor.summarize_candidates(filtered_candidates, engine)
            return (
                [(item.path, item.text, item.tag) for item in filtered_candidates],
                engine,
                summary,
            )

        parser = get_parser(file_path, self.settings)
        if not parser:
            return [], "none", {"confidence_buckets": {}, "write_readiness": "none", "top_score": None}

        try:
            entries = parser.extract_text(file_path)
        except Exception as error:
            self.logger.warning(f"Coverage audit skipped {os.path.basename(file_path)}: {error}")
            return [], "parser", {"confidence_buckets": {}, "write_readiness": "none", "top_score": None}

        filtered_entries = [
            (path, text, tag)
            for path, text, tag in entries
            if self._should_keep_extracted_text(text)
        ]
        return (
            filtered_entries,
            "parser",
            {
                "confidence_buckets": {"parser": len(filtered_entries)} if filtered_entries else {},
                "write_readiness": "unsupported" if filtered_entries else "none",
                "top_score": None,
            },
        )

    def _emit_coverage_audit(self, coverage_report: Dict[str, Any]) -> None:
        """Log a compact coverage summary for visibility."""
        collected = coverage_report.get("collected", {})
        safe_text = coverage_report.get("safe_text_surfaces", {})
        custom_surfaces = coverage_report.get("custom_surfaces", {})
        raw_js = coverage_report.get("raw_js_audit", {})

        self.log_message.emit(
            "info",
            (
                "Coverage audit: "
                f"{collected.get('total_files', 0)} collected surfaces "
                f"{collected.get('by_extension', {})}"
            ),
        )

        if safe_text.get("collected"):
            self.log_message.emit(
                "info",
                f"Coverage audit: safe text files in pipeline -> {', '.join(safe_text['collected'])}"
            )

        if safe_text.get("missed"):
            self.log_message.emit(
                "warning",
                f"Coverage audit: safe text files still missed -> {', '.join(safe_text['missed'])}"
            )

        if custom_surfaces.get("detected"):
            formatted_custom = ", ".join(
                f"{self.CUSTOM_SURFACE_KEYS.get(key, key)}={value}"
                for key, value in custom_surfaces["detected"].items()
            )
            self.log_message.emit(
                "info",
                f"Coverage audit: custom surfaces -> {formatted_custom}"
            )

        candidate_files = raw_js.get("files", [])
        raw_js_engines = raw_js.get("engines", {})
        if raw_js_engines:
            self.log_message.emit(
                "info",
                f"Coverage audit: raw JS engines -> {raw_js_engines}",
            )
        raw_js_buckets = raw_js.get("confidence_buckets", {})
        if raw_js_buckets:
            self.log_message.emit(
                "info",
                f"Coverage audit: raw JS confidence buckets -> {raw_js_buckets}",
            )
        raw_js_readiness = raw_js.get("write_readiness", {})
        if raw_js_readiness:
            self.log_message.emit(
                "info",
                f"Coverage audit: raw JS write readiness -> {raw_js_readiness}",
            )
        if candidate_files:
            top_candidates = candidate_files[:self.RAW_JS_AUDIT_TOP_SAMPLE_LIMIT]
            formatted = ", ".join(
                (
                    f"{item['path']} [{item.get('engine', 'unknown')}/"
                    f"{item.get('write_readiness', 'unknown')}] ({item['candidate_entries']})"
                )
                for item in top_candidates
            )
            self.log_message.emit(
                "info",
                (
                    "Coverage audit: raw JS candidate surfaces -> "
                    f"{raw_js.get('candidate_entries', 0)} entries across "
                    f"{raw_js.get('files_with_candidates', 0)} files. Top: {formatted}"
                ),
            )
        promising_files = raw_js.get("promising_files", [])
        if promising_files:
            formatted_promising = ", ".join(promising_files[:self.RAW_JS_AUDIT_TOP_SAMPLE_LIMIT])
            self.log_message.emit(
                "info",
                f"Coverage audit: promising JS allowlist candidates -> {formatted_promising}",
            )

    def _log_engine_profile(self) -> None:
        """Log engine detection profile with confidence score and evidence."""
        if not self._project_profile:
            return
        
        profile = self._project_profile
        ep = profile.engine_profile
        
        confidence_pct = ep.confidence * 100
        evidence_count = len(ep.evidence)
        
        self.log_message.emit("info", (
            f"Engine profile: {ep.engine.value.upper()} "
            f"(confidence: {confidence_pct:.0f}%, level: {ep.confidence_level}, "
            f"evidence: {evidence_count})"
        ))
        
        for evidence in ep.evidence[:5]:
            self.log_message.emit("debug", (
                f"  Evidence: [{evidence.source}] {evidence.description} "
                f"(weight: {evidence.weight})"
            ))
        
        if ep.risk_labels:
            sorted_risks = ", ".join(ep.risk_labels[:5])
            self.log_message.emit("info", f"  Risk signals: {sorted_risks}")
        
        if profile.visu_stella_plugins:
            count = len(profile.visu_stella_plugins)
            self.log_message.emit("info", f"  VisuStella plugins: {count}")
        
        self.log_message.emit("info", (
            f"  Project signals: plugins={profile.plugin_count}, "
            f"active={profile.active_plugin_count}, "
            f"ui_heavy={profile.is_ui_heavy}, "
            f"workers={profile.suggested_worker_count}, "
            f"strategy={profile.suggested_batch_strategy}"
        ))

    def _recalibrate_wordwrap_from_metrics(self, metrics: Any) -> None:
        """Recalculate automatic word-wrap column limits from measured font metrics."""
        from src.core.font_manager import calculate_wrap_limits

        self.log_message.emit(
            "info",
            f"🔤 Font installed: {metrics.family_name} "
            f"({metrics.avg_char_width_px} px/char @ 28px, weight={metrics.weight})",
        )
        if self._project_profile and self._project_profile.window_width > 0:
            std, portrait = calculate_wrap_limits(
                self._project_profile.window_width, metrics,
            )
            if self.settings.get("wordwrap_limit_standard", DEFAULT_WRAP_STANDARD) in UNTOUCHED_WRAP_STANDARD:
                self.settings["wordwrap_limit_standard"] = std
            if self.settings.get("wordwrap_limit_portrait", DEFAULT_WRAP_PORTRAIT) in UNTOUCHED_WRAP_PORTRAIT:
                self.settings["wordwrap_limit_portrait"] = portrait
            self.log_message.emit(
                "info",
                f"📏 Wrap limits recalibrated: {std} chars standard / {portrait} chars portrait",
            )

    def _stage_patch_font(self, font_path: str) -> None:
        """Measure *font_path* and queue it for runtime patch bundling without modifying CSS."""
        from src.core.font_manager import measure_font_metrics

        if not os.path.isfile(font_path):
            self.log_message.emit("warning", f"Font file not found for patch bundling: {font_path}")
            return
        self._pending_patch_font_path = font_path
        metrics = measure_font_metrics(font_path)
        if metrics is not None:
            self._pending_patch_font_family = metrics.family_name
            self._recalibrate_wordwrap_from_metrics(metrics)
        self.log_message.emit(
            "info",
            f"Bundling font into runtime patch instead of gamefont.css: {os.path.basename(font_path)}",
        )

    def _resolve_patch_web_root(
        self,
        project_path: str | None = None,
        candidate_files: Any = None,
    ) -> str | None:
        """Return MV/MZ web_root when non-destructive runtime patch mode applies."""
        if not self.settings.get("mv_mz_patch_mode", True):
            return None
        if self._project_profile is not None:
            if self._project_profile.engine_profile.engine not in (RpgMakerEngine.MV, RpgMakerEngine.MZ):
                return None

        explicit = project_path or self.settings.get("project_path")
        if explicit:
            resolved = resolve_mv_mz_web_root(explicit)
            if resolved:
                return resolved

        if candidate_files:
            for fp in candidate_files:
                cur = os.path.dirname(os.path.abspath(fp))
                for _ in range(4):
                    resolved = resolve_mv_mz_web_root(cur)
                    if resolved:
                        return resolved
                    parent = os.path.dirname(cur)
                    if parent == cur:
                        break
                    cur = parent
        return None

    def _install_project_font(self, font_path: str, project_path: str) -> None:
        """Install a replacement font into the project before translation."""
        from src.core.font_manager import install_font_to_game

        metrics = install_font_to_game(
            font_path,
            project_path,
            log_callback=lambda msg: self.log_message.emit("info", msg),
        )
        if metrics is None:
            self.log_message.emit("warning", f"Failed to install font: {font_path}")
            return

        self._recalibrate_wordwrap_from_metrics(metrics)

    def _write_coverage_report(self, coverage_report: Dict[str, Any], output_path: str) -> None:
        """Write a JSON coverage report to disk."""
        os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
        with safe_write(output_path, "w", encoding="utf-8") as handle:
            json.dump(coverage_report, handle, ensure_ascii=False, indent=2)

    def _to_relative_project_path(self, project_path: str, file_path: str) -> str:
        """Return a stable project-relative path for reports."""
        return os.path.relpath(file_path, project_path).replace("\\", "/")

    def _extract_all_text(
        self,
        files: List[str],
        progress_callback: Optional[Any] = None,
    ) -> Tuple[List[Tuple], Dict, List[Tuple]]:
        """Extract text from all files using parallel processing."""
        all_entries = []  # (file, path_key, text)
        all_listed = []  # (file, path_key, text) — uncertain, exported but not auto-translated
        parsed_files = {}  # file -> (parser, entries)
        
        from concurrent.futures import ThreadPoolExecutor, as_completed
        
        # Determine worker count based on project profile
        if self._project_profile:
            max_workers = self._project_profile.suggested_worker_count
        else:
            max_workers = os.cpu_count() or 4
        # Large map JSON files are fully materialized while being parsed. Keep
        # concurrent copies bounded so a busy game cannot exhaust desktop RAM.
        max_workers = max(1, min(max_workers, 4))
        if any(os.path.getsize(path) >= 4 * 1024 * 1024 for path in files):
            max_workers = min(max_workers, 2)
        
        extraction_failures: list[str] = []

        def process_file(file_path):
            if self.should_stop:
                return None
                
            parser = get_parser(file_path, self.settings)
            if not parser:
                return None
            
            filename = os.path.basename(file_path)
            self.logger.debug(f"[extract] start: {filename}")
            t_extract = time.monotonic()
            
            try:
                if file_path.lower().endswith(".js"):
                    # Concurrent plugin parsing triggered a native AST access
                    # violation on Windows. Keep JS files serial within a scan.
                    with _JS_EXTRACTION_LOCK:
                        entries = parser.extract_text(file_path)
                else:
                    entries = parser.extract_text(file_path)
                elapsed = time.monotonic() - t_extract
                if entries:
                    filtered = [
                        (path, text, tag)
                        for path, text, tag in entries
                        if self._should_keep_extracted_text(text)
                    ]
                    listed = getattr(parser, '_listed_entries', None) or []
                    listed = [
                        (path, text, tag)
                        for path, text, tag in listed
                        if self._should_keep_extracted_text(text)
                    ]
                    self.logger.debug(f"[extract] done: {filename} in {elapsed:.2f}s ({len(filtered)} entries, {len(listed)} listed)")
                    return file_path, parser, filtered, listed, getattr(parser, '_last_loaded_data', None)
                self.logger.debug(f"[extract] done (empty): {filename} in {elapsed:.2f}s")
                return None
            except Exception as e:
                elapsed = time.monotonic() - t_extract
                self.logger.error(f"[extract] failed: {filename} in {elapsed:.2f}s — {e}")
                self.log_message.emit("warning", f"Could not parse {filename}: {e}")
                extraction_failures.append(f"{filename} ({e})")
                return None

        self.log_message.emit("info", f"Starting parallel extraction with {max_workers} workers...")

        _EXTRACT_PER_FILE_SEC = 30
        _EXTRACT_TOTAL_SEC = min(_EXTRACT_PER_FILE_SEC * max(len(files), 1), 300)

        _extract_executor = ThreadPoolExecutor(max_workers=max_workers)
        results = []
        completed_count = 0
        total_files = len(files)
        regular_files = [path for path in files if not path.lower().endswith(".js")]
        js_files = [path for path in files if path.lower().endswith(".js")]

        def report_completed(path: str) -> None:
            nonlocal completed_count
            completed_count += 1
            if progress_callback:
                try:
                    progress_callback(
                        completed_count, total_files,
                        f"Parsing: {os.path.basename(path)} ({completed_count}/{total_files})",
                    )
                except Exception:
                    pass

        try:
            _extract_futures = {_extract_executor.submit(process_file, fp): fp for fp in regular_files}
            for fut in as_completed(_extract_futures, timeout=_EXTRACT_TOTAL_SEC):
                fp = _extract_futures[fut]
                report_completed(fp)
                try:
                    results.append(fut.result())
                except Exception as _e:
                    self.logger.error(f"Extraction future error on {fp}: {_e}")
                    results.append(None)
        except TimeoutError:
            self.logger.error(f"Extraction total timeout ({_EXTRACT_TOTAL_SEC}s)")
            self.log_message.emit("warning", f"Extraction timed out after {_EXTRACT_TOTAL_SEC}s.")
        finally:
            _extract_executor.shutdown(wait=True, cancel_futures=True)

        # Native JS AST parsing can crash when it overlaps other extraction
        # workers on Windows. Process plugin scripts only after they finish.
        for fp in js_files:
            if self.should_stop:
                break
            results.append(process_file(fp))
            report_completed(fp)

        for res in results:
            if res:
                f_path, parser, entries, listed, raw_data = res
                norm_path = os.path.normpath(f_path)
                parsed_files[norm_path] = (parser, entries)
                
                # Store raw data for Ruby files to avoid double-loading
                if raw_data is not None:
                    self._parsed_data_cache[norm_path] = raw_data
                
                for path, text, tag in entries:
                    all_entries.append((norm_path, path, text, tag))
                for path, text, tag in listed:
                    all_listed.append((norm_path, path, text, tag))
        
        if extraction_failures:
            shown = ", ".join(extraction_failures[:8]) + (" ..." if len(extraction_failures) > 8 else "")
            self.log_message.emit(
                "warning", f"{len(extraction_failures)} file(s) could not be parsed and were skipped: {shown}"
            )
        self.log_message.emit("info", f"Extraction completed. Found {len(all_entries)} items ({len(all_listed)} listed) across {len(parsed_files)} files.")
        return all_entries, parsed_files, all_listed

    def _should_keep_extracted_text(self, text: str) -> bool:
        """Filter blank entries without dropping valid single-character localized text."""
        stripped = text.strip()
        if not stripped:
            return False
        if len(stripped) > 1:
            return True
        return any(ord(char) > 127 for char in stripped)

    def _translate_entries(self, entries: List[Tuple], source_lang: str, target_lang: str) -> Dict:
        """Translate all entries using the translation engine with robust error handling."""
        results_map = {}  # (file, path) -> translated_text
        total = len(entries)
        cache_source_lang = self._cache_source_lang(source_lang)
        pending_issues: dict[tuple[str, str], dict[str, str]] = {}

        retry_entries: List[Tuple[str, str, str, str]] = []  # (file, path, text, tag)
        retry_seen = set()

        def _queue_retry(file_path: str, original_entries: List[Tuple[str, str, str]]):
            for tag, path, text in original_entries:
                key = (file_path, path)
                if key in retry_seen:
                    continue
                retry_seen.add(key)
                retry_entries.append((file_path, path, text, tag))

        def _mark_issue(file_path: str, path: str, original: str, candidate: str, reason: str) -> None:
            pending_issues[(file_path, path)] = {
                "file": file_path, "key": path, "original": original,
                "candidate": candidate, "reason": reason,
            }
        
        # 1. Pre-merge Cache Check on Individual Entries
        uncached_entries: List[Tuple[str, str, str, str]] = []
        cache_hits = 0
        if self.cache and not self.settings.get("retry_review_only"):
            for file_path, path, text, tag in entries:
                if not text or not text.strip():
                    continue
                cached = self.cache.get(text, cache_source_lang, target_lang, engine=self._cache_engine)
                if cached is not None and not translation_issues(text, cached):
                    results_map[(file_path, path)] = cached
                    cache_hits += 1
                else:
                    uncached_entries.append((file_path, path, text, tag))
            if cache_hits > 0:
                self.log_message.emit("info", f"Loaded {cache_hits} translations directly from cache.")
        else:
            uncached_entries = list(entries)

        if not uncached_entries:
            self.log_message.emit("info", "All entries found in cache!")
            self.quality_issues = []
            self._save_quality_report()
            return results_map

        # Determine efficient batching strategy via TextMerger for remaining uncached entries
        requests_list, merged_map = self.merger.create_merged_requests(uncached_entries)
        
        final_requests = []
        
        for req in requests_list:
            text = req['text']
            meta = req['metadata']
            
            # Cache Check
            if self.cache and not self.settings.get("retry_review_only"):
                cached = self.cache.get(text, cache_source_lang, target_lang, engine=self._cache_engine)
                if cached and not translation_issues(text, cached):
                    # Handle Cache Hit
                    if meta.get('is_merged'):
                        original_entries = merged_map.get(f"{meta['file']}::{meta['key']}")
                        if original_entries: # Valid merge data
                             split_results, mismatch = self.merger.split_merged_result_checked(cached, original_entries)
                             if mismatch:
                                 self.logger.warning(
                                     f"Merged cache mismatch for {meta['file']}::{meta['key']}. Retrying without merge."
                                 )
                                 _queue_retry(meta['file'], original_entries)
                                 continue
                             for sp_key, sp_text in split_results:
                                 results_map[(meta['file'], sp_key)] = sp_text
                    else:
                        results_map[(meta['file'], meta['key'])] = cached
                    continue

            # Glossary Protection
            protected_text = text
            glossary_map = {}
            if self.glossary:
                protected_text, glossary_map = self.glossary.protect_terms(text)
            
            # RPGM Code Protection: Handled by Translator
            rpgn_codes = []
            
            # Prepare Final Request
            # Add language codes and glossary_map to metadata
            # IMPORTANT: Store original unprotected text in metadata so translator can use it for cache consistency
            meta['glossary_map'] = glossary_map
            meta['source_lang'] = source_lang
            meta['target_lang'] = target_lang
            meta['original_text'] = text  # Store before protection for cache
            meta['rpgn_codes'] = rpgn_codes  # Store RPGM codes for restoration
            
            # We strictly use Dict structure as expected by new Translator
            final_requests.append({
                'text': protected_text,
                'metadata': meta
            })

        if not final_requests:
            self.log_message.emit("info", "All entries found in cache!")
            self.quality_issues = []
            self._save_quality_report()
            return results_map

        # PHASE SPLIT (Database first, then Maps/Events)
        db_files = {'system.json', 'actors.json', 'classes.json', 'skills.json', 'items.json', 'weapons.json', 'armors.json', 'enemies.json', 'states.json'}
        phase1_requests = []
        phase2_requests = []
        
        for req in final_requests:
            filename = os.path.basename(req['metadata']['file']).lower()
            if filename in db_files:
                phase1_requests.append(req)
            else:
                phase2_requests.append(req)

        self.log_message.emit("info", f"Execution Plan: Phase 1 (DB): {len(phase1_requests)} reqs | Phase 2 (Maps/Events): {len(phase2_requests)} reqs")

        # 2. Async Execution (Result Pattern)
        async def process_all():
            if isinstance(self.translator, HyMT2Translator):
                await self.translator.verify_connection()
            processed_count = 0
            total_reqs = len(final_requests)
            self.progress_updated.emit(0, total_reqs, f"Translating... 0/{total_reqs}")
            
            def on_progress(count: int = 1):
                nonlocal processed_count
                processed_count += (count if count is not None else 1)
                visible_count = min(processed_count, total_reqs)
                self.progress_updated.emit(visible_count, total_reqs, f"Translating... {visible_count}/{total_reqs}")

            success_total, fail_total = 0, 0
            dynamic_glossary = {}

            async def process_results_batch(batch_results):
                suc, fal = 0, 0
                # A wrong key or an empty account fails every request the same way: stop and say so
                # instead of sending the rest of the project through the same error.
                for res in batch_results:
                    if not res.success and any(m in (res.error or "") for m in self.FATAL_AI_ERRORS):
                        self.logger.error("Stopping: %s", res.error)
                        self.log_message.emit("error", f"Stopping: {res.error}")
                        self.should_stop = True
                        break
                # Never drop results that already arrived: a Stop pressed mid-window must
                # not discard finished translations (they also feed the persistent cache).
                for res in batch_results:
                    meta = res.metadata
                    if not meta: continue
                    if res.success:
                        translated_text = res.translated_text
                        glossary_map = meta.get('glossary_map', {})
                        if glossary_map and any(token not in translated_text for token in glossary_map):
                            raw_orig = meta.get('original_text') or res.original_text
                            if meta.get('is_merged'):
                                original_entries = merged_map.get(f"{meta['file']}::{meta['key']}", [])
                                _queue_retry(meta['file'], original_entries)
                            else:
                                _mark_issue(meta['file'], meta['key'], raw_orig, translated_text, "glossary marker missing")
                                _queue_retry(meta['file'], [(meta.get('description', ''), meta['key'], raw_orig)])
                            fal += 1
                            continue
                        if self.glossary and glossary_map:
                            translated_text = self.glossary.restore_terms(translated_text, glossary_map)

                        if meta.get('is_merged'):
                            lookup_key = f"{meta['file']}::{meta['key']}"
                            original_entries = merged_map.get(lookup_key)
                            if original_entries:
                                split_pairs, mismatch = self.merger.split_merged_result_checked(translated_text, original_entries)
                                if mismatch:
                                    self.logger.warning(f"Merged translation mismatch for {lookup_key}. Retrying without merge.")
                                    _queue_retry(meta['file'], original_entries)
                                else:
                                    merged_valid = True
                                    for idx, (sp_key, sp_text) in enumerate(split_pairs):
                                        orig_single = original_entries[idx][2]
                                        reasons = translation_issues(orig_single, sp_text)
                                        if reasons:
                                            merged_valid = False
                                            _mark_issue(meta['file'], sp_key, orig_single, sp_text, "; ".join(reasons))
                                            _queue_retry(meta['file'], [original_entries[idx]])
                                            continue
                                        results_map[(meta['file'], sp_key)] = sp_text
                                        if self.cache and idx < len(original_entries):
                                            if orig_single and orig_single.strip():
                                                self.cache.set(orig_single, sp_text, cache_source_lang, target_lang, engine=self._cache_engine)
                                    # Also cache the full merged block for whole-block cache lookups
                                    raw_orig_block = meta.get('original_text') or res.original_text
                                    if merged_valid and self.cache and raw_orig_block:
                                        self.cache.set(raw_orig_block, translated_text, cache_source_lang, target_lang, engine=self._cache_engine)
                                    suc += 1
                            else:
                                self.logger.error(f"Missing merge map for key: {lookup_key}")
                        else:
                            raw_orig = meta.get('original_text') or res.original_text
                            reasons = translation_issues(raw_orig, translated_text)
                            if reasons:
                                _mark_issue(meta['file'], meta['key'], raw_orig, translated_text, "; ".join(reasons))
                                _queue_retry(meta['file'], [(meta.get('description', ''), meta['key'], raw_orig)])
                                fal += 1
                                continue
                            if self.cache and raw_orig:
                                self.cache.set(raw_orig, translated_text, cache_source_lang, target_lang, engine=self._cache_engine)
                            results_map[(meta['file'], meta['key'])] = translated_text
                            suc += 1
                    else:
                        fal += 1
                        self.logger.warning(f"Translation Failed: {meta.get('key')} - {res.error}")
                        raw_orig = meta.get('original_text') or res.original_text
                        if meta.get('is_merged'):
                            lookup_key = f"{meta['file']}::{meta['key']}"
                            original_entries = merged_map.get(lookup_key, [])
                            if original_entries:
                                _queue_retry(meta['file'], original_entries)
                            else:
                                _mark_issue(meta['file'], meta['key'], raw_orig, "", res.error or "translation failed")
                        else:
                            _mark_issue(meta['file'], meta['key'], raw_orig, "", res.error or "translation failed")
                            _queue_retry(meta['file'], [(meta.get('description', ''), meta['key'], raw_orig)])
                if self.cache and self.cache._modified:
                    self.cache.save()
                return suc, fal

            async def await_unless_stopped(coro):
                """Await *coro*, cancelling it (and its HTTP requests) as soon as Stop is pressed."""
                task = asyncio.ensure_future(coro)
                while not task.done():
                    await asyncio.wait({task}, timeout=0.2)
                    if self.should_stop and not task.done():
                        task.cancel()
                        try:
                            await task
                        except (asyncio.CancelledError, Exception):
                            pass
                        return []
                return task.result()

            async def run_phase(requests: list[dict]) -> tuple[list, int, int]:
                results = []
                success = failed = 0
                # Windows bound the work lost on Stop/crash: each finished window is
                # validated, cached and persisted before the next one starts.
                window_size = (
                    max(1, min(100, self.translator.batch_size))
                    if isinstance(self.translator, HyMT2Translator)
                    else self.TRANSLATE_WINDOW_SIZE
                )
                for start in range(0, len(requests), window_size):
                    if self.should_stop:
                        break
                    window_results = await await_unless_stopped(self.translator.translate_batch(
                        requests[start:start + window_size], progress_callback=on_progress
                    ))
                    results.extend(window_results)
                    window_success, window_failed = await process_results_batch(window_results)
                    success += window_success
                    failed += window_failed
                return results, success, failed

            # Execute Phase 1
            if phase1_requests:
                self.log_message.emit("info", "Running Phase 1: Database Lexicon Translation")
                p1_results, s1, f1 = await run_phase(phase1_requests)
                success_total += s1
                fail_total += f1
                
                # Build dynamic glossary context from Phase 1 name translations
                for res in p1_results:
                    if res.success and res.original_text and res.metadata:
                        tag = res.metadata.get('description', '')
                        if 'name' in tag or 'system' in tag:
                            clean_orig = res.original_text.strip()
                            clean_trans = res.translated_text.strip()
                            if len(clean_orig) > 1 and len(clean_trans) > 1:
                                dynamic_glossary[clean_orig] = clean_trans
                                
                if dynamic_glossary:
                    self.log_message.emit("info", f"Extracted {len(dynamic_glossary)} context terms for Phase 2!")

            # Inject Dynamic Glossary context into Phase 2 metadata
            if dynamic_glossary and phase2_requests:
                for req in phase2_requests:
                    req['metadata']['dynamic_context'] = dynamic_glossary

            # Execute Phase 2
            if phase2_requests and not self.should_stop:
                self.log_message.emit("info", "Running Phase 2: Maps and Events Translation")
                _p2_results, s2, f2 = await run_phase(phase2_requests)
                success_total += s2
                fail_total += f2

            # Retry mismatched merged blocks as single entries
            if retry_entries and not self.should_stop:
                self.logger.info(f"Retrying {len(retry_entries)} entries without merge...")

                retry_requests = []
                for file_path, path, text, tag in retry_entries:
                    protected_text = text
                    glossary_map = {}
                    if self.glossary:
                        protected_text, glossary_map = self.glossary.protect_terms(text)
                    # RPGM Code Protection: Handled by Translator
                    rpgn_codes = []

                    retry_requests.append({
                        'text': protected_text,
                        'metadata': {
                            'file': file_path,
                            'key': path,
                            'description': tag,
                            'is_merged': False,
                            'glossary_map': glossary_map,
                            'source_lang': source_lang,
                            'target_lang': target_lang,
                            'original_text': text,
                            'rpgn_codes': rpgn_codes
                        }
                    })

                retry_results = await await_unless_stopped(
                    self.translator.translate_batch(retry_requests, progress_callback=on_progress)
                )

                for res in retry_results:
                    meta = res.metadata
                    if not meta:
                        continue
                    if res.success:
                        translated_text = res.translated_text
                        glossary_map = meta.get('glossary_map', {})
                        if glossary_map and any(token not in translated_text for token in glossary_map):
                            raw_orig = meta.get('original_text') or res.original_text
                            _mark_issue(meta['file'], meta['key'], raw_orig, translated_text, "glossary marker missing")
                            fail_total += 1
                            continue
                        if self.glossary and glossary_map:
                            translated_text = self.glossary.restore_terms(translated_text, glossary_map)
                        # Restoration handled by Translator

                        raw_orig = meta.get('original_text') or res.original_text
                        reasons = translation_issues(raw_orig, translated_text)
                        if reasons:
                            _mark_issue(meta['file'], meta['key'], raw_orig, translated_text, "; ".join(reasons))
                            fail_total += 1
                            continue
                        if self.cache and raw_orig:
                            self.cache.set(raw_orig, translated_text, cache_source_lang, target_lang, engine=self._cache_engine)

                        results_map[(meta['file'], meta['key'])] = translated_text
                        pending_issues.pop((meta['file'], meta['key']), None)
                    else:
                        self.logger.warning(f"Retry Translation Failed: {meta.get('key')} - {res.error}")
                        raw_orig = meta.get('original_text') or res.original_text
                        _mark_issue(meta['file'], meta['key'], raw_orig, "", res.error or "retry failed")
                        fail_total += 1

                if self.cache and self.cache._modified:
                    self.cache.save()
            
            self.log_message.emit("info", f"Batch Completed. Success: {success_total}, Failed: {fail_total}")
            self.quality_issues = list(pending_issues.values())
            if not self.should_stop:
                self._save_quality_report()
            
            # Cleanup
            await self.translator.close()

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(process_all())
        finally:
            try:
                pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
                for t in pending:
                    t.cancel()
                if pending:
                    loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
                loop.run_until_complete(loop.shutdown_asyncgens())
            finally:
                loop.close()
                asyncio.set_event_loop(None)

        return results_map

    def _save_translations(self, parsed_files: Dict, results_map: Dict) -> dict[str, str]:
        """Apply translations and save files using parallel processing."""
        from concurrent.futures import ThreadPoolExecutor, as_completed, wait as _cf_wait, ALL_COMPLETED, FIRST_COMPLETED
        
        # Build updates map using Fallback Strategy:
        # 1. New translations from current run (results_map)
        # 2. Imported translations (self.importer)
        file_updates = {}
        
        # A. Fill from results_map (High Priority - current session changes)
        for (file_path, path), text in results_map.items():
            if file_path not in file_updates:
                file_updates[file_path] = {}
            file_updates[file_path][path] = text
            
        # B. Fill missing entries from Importer (including Global Distinct rules)
        imported_files = {} if self.settings.get("retry_review_only") else parsed_files
        for file_path, (parser, entries) in imported_files.items():
            for path, original_text, tag in entries:
                # Only fill if not already translated in this run
                if file_path not in file_updates or path not in file_updates[file_path]:
                    translation = self.importer.get_translation(file_path, path, original_text)
                    if translation:
                        if file_path not in file_updates:
                            file_updates[file_path] = {}
                        file_updates[file_path][path] = translation
        
        # Pre-filter: Only files with actual translation changes
        file_updates = {
            fp: changes
            for fp, changes in file_updates.items()
            if changes and fp in parsed_files
        }

        total = len(file_updates)
        if total == 0:
            self.log_message.emit("info", "No files require translation updates.")
            self.progress_updated.emit(1, 1, "Saving completed (0 files).")
            return {}

        def apply_wordwrap(changes, tag_lookup):
            """Apply word-wrap settings to dialogue text in-place."""
            visu_wrap = self.settings.get("visustella_wordwrap", False)
            auto_wrap = self.settings.get("auto_wordwrap", False)
            if not visu_wrap and not auto_wrap:
                return  # nothing to do — skip the entire loop

            wrap_limit_std = self.settings.get("wordwrap_limit_standard", DEFAULT_WRAP_STANDARD)
            wrap_limit_portrait = self.settings.get("wordwrap_limit_portrait", DEFAULT_WRAP_PORTRAIT)

            # Resolution-aware auto-scaling: if the setting is still at the
            # pipeline default (user never touched the slider) and we have
            # a resolution profile, use the estimate from the game's window size.
            if self._project_profile and self._project_profile.window_width > 0:
                if wrap_limit_std in UNTOUCHED_WRAP_STANDARD:
                    wrap_limit_std = self._project_profile.estimated_char_limit()
                if wrap_limit_portrait in UNTOUCHED_WRAP_PORTRAIT:
                    wrap_limit_portrait = self._project_profile.estimated_portrait_char_limit()

            for p, text in list(changes.items()):
                tag = tag_lookup.get(p, "")
                if not (tag.startswith("message_dialogue") or tag.startswith("scroll_text")):
                    continue
                if visu_wrap:
                    if (
                        tag.startswith("message_dialogue")
                        and not _is_continuation_dialogue_path(p, tag_lookup)
                        and not text.startswith("<WordWrap>")
                    ):
                        changes[p] = "<WordWrap>" + text
                elif auto_wrap and "\n" not in text:
                    width = wrap_limit_portrait if "hasPicture" in tag else wrap_limit_std
                    from .layout import reflow_text as _reflow_text
                    reflowed = _reflow_text(text, width)
                    if reflowed != text:
                        changes[p] = reflowed

        save_start = time.monotonic()
        PER_FILE_LIMIT_SEC = getattr(self, "SAVE_PER_FILE_LIMIT_SEC", 60)
        TOTAL_LIMIT_SEC = getattr(self, "SAVE_TOTAL_LIMIT_SEC", 300)

        # Determine worker count based on project profile
        if self._project_profile:
            max_workers = max(1, min(self._project_profile.suggested_worker_count, 8))
        else:
            max_workers = max(1, min(os.cpu_count() or 4, 8))

        self.log_message.emit("info", f"Saving {total} files using {max_workers} parallel workers...")

        patch_web_root = self._resolve_patch_web_root(candidate_files=file_updates.keys())
        patch_mgr = PatchManager(patch_web_root) if patch_web_root else None
        review_only = self.settings.get("retry_review_only", False)
        previous_manifest = load_manifest(patch_web_root) if patch_web_root else None
        existing_manifest = previous_manifest if review_only else None
        current_lang = str(self.settings.get("target_lang", "tr") or "tr")
        # A different target language starts a fresh patch generation instead of mixing
        # overlay files, UI strings and plugin parameters of two languages.
        lang_changed = bool(
            previous_manifest is not None and not review_only and previous_manifest.target_lang != current_lang
        )
        patch_lock = threading.Lock()
        patch_overlay_entries: dict[str, OverlayFileEntry] = {}
        patch_ui_strings: dict[str, str] = {}
        patch_translated_plugins: list[dict[str, Any]] | None = None
        patch_original_plugins: list[dict[str, Any]] | None = None

        # Monotonic start time per file, recorded when a worker actually begins it,
        # so the collector loop can skip files that hang mid-write.
        file_starts: dict[str, float] = {}

        def _check_save_deadline(started: float) -> None:
            now = time.monotonic()
            if self.should_stop:
                raise TimeoutError("Stopped by user")
            if now - started >= PER_FILE_LIMIT_SEC or now - save_start >= TOTAL_LIMIT_SEC:
                raise TimeoutError("Save deadline exceeded")

        def _save_single_file(fp: str) -> tuple[str | None, str | None, float]:
            nonlocal patch_translated_plugins, patch_original_plugins
            if self.should_stop:
                return None, "Stopped by user", 0.0
            basename = os.path.basename(fp)
            file_start = time.time()
            started = time.monotonic()
            file_starts[fp] = started

            def check_deadline() -> None:
                _check_save_deadline(started)

            try:
                changes = file_updates.get(fp)
                if not changes or fp not in parsed_files:
                    return None, None, 0.0
                parser, entries = parsed_files[fp]
                file_ext = os.path.splitext(fp)[1].lower()
                tag_lookup = {p: t for p, _t, t in entries}
                apply_wordwrap(changes, tag_lookup)

                if patch_mgr is not None and file_ext == '.js' and basename.lower() != 'plugins.js':
                    ui_batch = {
                        orig_text: changes[path_key]
                        for path_key, orig_text, _tag in entries
                        if path_key in changes
                        and isinstance(orig_text, str)
                        and isinstance(changes[path_key], str)
                        and orig_text
                        and changes[path_key]
                        and orig_text != changes[path_key]
                    }
                    if ui_batch:
                        with patch_lock:
                            _check_save_deadline(started)
                            patch_ui_strings.update(ui_batch)
                    self._parsed_data_cache.pop(fp, None)
                    return basename, None, time.time() - file_start

                cached_data = self._parsed_data_cache.get(fp)
                overlay_path = (
                    patch_mgr.get_overlay_path(fp)
                    if patch_mgr is not None and file_ext != ".js" and review_only
                    else None
                )
                if patch_mgr is not None and overlay_path:
                    rel_url = patch_mgr.to_rel_url(fp)
                    previous_overlay = existing_manifest.overlay.get(rel_url) if existing_manifest and rel_url else None
                    if previous_overlay and previous_overlay.source_sha256 and compute_file_sha256(fp) != previous_overlay.source_sha256:
                        return None, "Original game file changed since the patch was created", time.time() - file_start
                    with patch_mgr.stage_overlay(fp, overlay_path) as staged_path:
                        new_data = parser.apply_translation(staged_path, changes)
                elif patch_mgr is not None and review_only and basename.lower() == "plugins.js":
                    with patch_mgr.stage_plugin_config() as staged_path:
                        new_data = parser.apply_translation(staged_path, changes)
                elif file_ext in ('.rvdata2', '.rxdata', '.rvdata') and cached_data is not None:
                    new_data = parser.apply_translation(fp, changes, original_data=cached_data)
                else:
                    new_data = parser.apply_translation(fp, changes)

                if new_data is None:
                    reason = getattr(parser, "last_apply_error", None)
                    if reason and "write disabled" in reason.lower():
                        return basename, None, time.time() - file_start
                    return None, reason or f"No data returned for {basename}", time.time() - file_start

                serialized_bytes = None
                # Pre-write Invariant Validation & Shadow Dry-Run
                if file_ext == '.json':
                    orig_json = cached_data if cached_data is not None else getattr(parser, "_last_loaded_data", None)
                    if orig_json is None and os.path.isfile(fp):
                        try:
                            with open(fp, "rb") as orig_fh:
                                orig_json = orjson.loads(orig_fh.read())
                        except Exception:
                            raw_text, _enc = read_text_file(fp)
                            if raw_text:
                                orig_json = json.loads(raw_text)
                    if orig_json is not None:
                        val_res = Validator.validate_json_roundtrip(orig_json, new_data)
                        if not val_res.is_valid:
                            return None, f"Pre-write validation failed for {basename}: {', '.join(val_res.errors)}", time.time() - file_start
                        serialized_bytes = val_res.metadata.get("serialized_bytes")
                elif file_ext == '.js':
                    if isinstance(new_data, str):
                        js_to_validate = new_data
                    else:
                        prefix_str = getattr(parser, '_js_prefix', "var $plugins = \n")
                        suffix_str = getattr(parser, '_js_suffix', ";\n")
                        js_to_validate = f"{prefix_str}{orjson.dumps(new_data).decode('utf-8')}{suffix_str}"
                    val_res = Validator.validate_js_syntax(js_to_validate)
                    if not val_res.is_valid:
                        return None, f"Pre-write JS validation failed for {basename}: {', '.join(val_res.errors)}", time.time() - file_start
                elif file_ext in ('.rvdata2', '.rxdata', '.rvdata'):
                    val_res = Validator.validate_ruby_roundtrip(new_data)
                    if not val_res.is_valid:
                        return None, f"Pre-write Ruby validation failed for {basename}: {', '.join(val_res.errors)}", time.time() - file_start
                elif file_ext in ('.mps', '.dat'):
                    if not isinstance(new_data, (bytes, bytearray)):
                        return None, f"Expected binary payload for {basename}", time.time() - file_start
                    val_res = Validator.validate_wolf_roundtrip(bytes(new_data), file_ext, fp)
                    if not val_res.is_valid:
                        return None, f"Pre-write WOLF validation failed for {basename}: {', '.join(val_res.errors)}", time.time() - file_start

                rel_url = patch_mgr.to_rel_url(fp) if patch_mgr is not None else None
                if patch_mgr is not None and (rel_url is not None or basename.lower() == 'plugins.js'):
                    _check_save_deadline(started)
                    if file_ext == '.js' and basename.lower() == 'plugins.js':
                        orig_plugins_list: list[dict[str, Any]] | None = None
                        try:
                            raw_plugins_text, _enc = read_text_file(fp)
                            arr_start = raw_plugins_text.find("[")
                            arr_end = raw_plugins_text.rfind("]")
                            if arr_start >= 0 and arr_end > arr_start:
                                parsed_orig = json.loads(raw_plugins_text[arr_start : arr_end + 1])
                                if isinstance(parsed_orig, list):
                                    orig_plugins_list = parsed_orig
                        except Exception:
                            orig_plugins_list = None
                        if isinstance(new_data, list):
                            with patch_lock:
                                _check_save_deadline(started)
                                patch_original_plugins = orig_plugins_list
                                patch_translated_plugins = new_data
                    elif file_ext == '.json':
                        payload_bytes = serialized_bytes if serialized_bytes is not None else orjson.dumps(new_data)
                        entry = patch_mgr.write_overlay_file(fp, payload_bytes, before_replace=check_deadline)
                        with patch_lock:
                            patch_overlay_entries[rel_url] = entry
                    elif file_ext in ('.txt', '.csv', TS_SCENARIO_EXTENSION):
                        payload_bytes = new_data.encode('utf-8') if isinstance(new_data, str) else bytes(new_data)
                        entry = patch_mgr.write_overlay_file(fp, payload_bytes, before_replace=check_deadline)
                        with patch_lock:
                            patch_overlay_entries[rel_url] = entry
                    else:
                        return None, f"Unsupported extension in patch mode: {file_ext}", time.time() - file_start

                    self._parsed_data_cache.pop(fp, None)
                    if hasattr(parser, "_last_loaded_data"):
                        parser._last_loaded_data = None
                    return basename, None, time.time() - file_start

                _check_save_deadline(started)
                # Create backup before writing
                if self.backup_manager:
                    backup_path = self.backup_manager.create_backup(fp)
                    if not backup_path:
                        return None, f"Backup failed for {basename}", time.time() - file_start

                _check_save_deadline(started)
                # Write directly using safe_write (temp file + atomic replace)
                with safe_write(fp, 'wb', before_replace=check_deadline) as f:
                    if file_ext == '.json':
                        f.write(serialized_bytes if serialized_bytes is not None else orjson.dumps(new_data))
                    elif file_ext == '.js':
                        if isinstance(new_data, str):
                            f.write(new_data.encode('utf-8'))
                        else:
                            prefix = getattr(parser, '_js_prefix', "var $plugins = \n").encode('utf-8')
                            suffix = getattr(parser, '_js_suffix', ";\n").encode('utf-8')
                            f.write(prefix)
                            f.write(orjson.dumps(new_data))
                            f.write(suffix)
                    elif file_ext in ('.txt', '.csv', TS_SCENARIO_EXTENSION):
                        f.write(new_data.encode('utf-8') if isinstance(new_data, str) else new_data)
                    elif file_ext in ('.rvdata2', '.rxdata', '.rvdata'):
                        if isinstance(new_data, bytes):
                            f.write(new_data)
                        else:
                            import rubymarshal.writer
                            rubymarshal.writer.write(f, new_data)
                    elif file_ext in ('.mps', '.dat'):
                        if isinstance(new_data, (bytes, bytearray)):
                            f.write(new_data)
                        else:
                            return None, f"Expected binary payload for {basename}", time.time() - file_start
                    else:
                        return None, f"Unsupported extension: {file_ext}", time.time() - file_start
                    _check_save_deadline(started)

                # Release per-file cached data to bound peak memory on large Ruby projects
                self._parsed_data_cache.pop(fp, None)
                if hasattr(parser, "_last_loaded_data"):
                    parser._last_loaded_data = None

                return basename, None, time.time() - file_start
            except Exception as exc:
                return None, str(exc), time.time() - file_start

        # Sort files so .js (e.g. plugins.js) is submitted first
        sorted_files = sorted(
            file_updates.keys(),
            key=lambda p: (0 if p.lower().endswith(".js") else 1),
        )

        saved_filenames: list = []
        last_save_progress_time = 0.0

        # NOTE: no `with` block on purpose. Its __exit__ calls shutdown(wait=True),
        # which would block on a hung worker and defeat every timeout below
        # (including Stop). The collector polls with a short timeout instead.
        executor = ThreadPoolExecutor(max_workers=max_workers)
        futures = {executor.submit(_save_single_file, fp): fp for fp in sorted_files}
        pending = set(futures)
        done_count = 0
        failed_files: dict[str, str] = {}
        skipped_files: list[str] = []

        def _emit_save_progress(force: bool = False) -> None:
            nonlocal last_save_progress_time
            now_ms = time.time() * 1000
            if force or (now_ms - last_save_progress_time >= self._progress_throttle_ms) or (done_count == total):
                last_save_progress_time = now_ms
                self.progress_updated.emit(done_count, total, f"Saving... {done_count}/{total}")

        try:
            while pending:
                if self.should_stop:
                    failed_files.update((futures[future], "Stopped by user") for future in pending)
                    break

                if time.monotonic() - save_start > TOTAL_LIMIT_SEC:
                    self.log_message.emit(
                        "warning",
                        f"Save phase exceeded {TOTAL_LIMIT_SEC}s limit — stopping "
                        f"({len(saved_filenames)}/{total} files saved)",
                    )
                    failed_files.update((futures[f], "Save deadline exceeded") for f in pending)
                    skipped_files.extend(os.path.basename(futures[f]) for f in pending)
                    break

                done, pending = _cf_wait(pending, timeout=1.0, return_when=FIRST_COMPLETED)

                # Skip files whose worker has been running longer than the per-file limit.
                now_mono = time.monotonic()
                for fut in list(pending):
                    fp = futures[fut]
                    started = file_starts.get(fp)
                    if started is not None and (now_mono - started) > PER_FILE_LIMIT_SEC:
                        pending.discard(fut)
                        fut.cancel()
                        basename = os.path.basename(fp)
                        skipped_files.append(basename)
                        failed_files[fp] = "Save deadline exceeded"
                        done_count += 1
                        self.logger.error(f"Save of {basename} exceeded {PER_FILE_LIMIT_SEC}s — skipped")
                        self.log_message.emit(
                            "warning",
                            f"Skipped {basename}: save took longer than {PER_FILE_LIMIT_SEC}s. "
                            "The original file was left untouched unless the write already finished.",
                        )
                        _emit_save_progress()

                for future in done:
                    done_count += 1
                    fp = futures[future]
                    basename = os.path.basename(fp)
                    try:
                        saved_name, err_msg, file_elapsed = future.result()
                        if err_msg:
                            failed_files[fp] = err_msg
                            self.logger.error(f"Error saving {basename}: {err_msg}")
                            self.log_message.emit("warning", f"Failed to save {basename}: {err_msg}")
                        elif saved_name:
                            saved_filenames.append(saved_name)
                        if file_elapsed > PER_FILE_LIMIT_SEC:
                            self.log_message.emit("warning", f"Slow save: {basename} took {file_elapsed:.0f}s")
                    except Exception as exc:
                        failed_files[fp] = str(exc)
                        self.logger.error(f"Save worker error on {basename}: {exc}")
                        self.log_message.emit("warning", f"Failed to save {basename}: {exc}")
                    _emit_save_progress()
        finally:
            # Never wait for stuck workers; cancel anything not yet started.
            executor.shutdown(wait=False, cancel_futures=True)

        if skipped_files:
            self.log_message.emit(
                "warning",
                f"{len(skipped_files)} file(s) were not saved: {', '.join(skipped_files[:10])}"
                + (" ..." if len(skipped_files) > 10 else ""),
            )

        success_count = len(saved_filenames)

        saved_updates = [path for path in file_updates if path not in failed_files]
        has_hendrix_update = any(os.path.basename(path).lower() == HENDRIX_CSV_FILENAME for path in saved_updates)

        if patch_mgr is not None and (
            patch_overlay_entries
            or patch_ui_strings
            or patch_translated_plugins is not None
            or has_hendrix_update
            or self._pending_patch_font_path
        ):
            try:
                if has_hendrix_update:
                    hendrix_orig, hendrix_updated = self._build_hendrix_plugin_param_override(
                        saved_updates,
                        existing_translated=patch_translated_plugins,
                    )
                    if hendrix_updated is not None:
                        patch_translated_plugins = hendrix_updated
                        if patch_original_plugins is None:
                            patch_original_plugins = hendrix_orig

                params_rel = None
                if patch_translated_plugins is not None:
                    params_rel = patch_mgr.write_plugin_params(
                        patch_translated_plugins, patch_original_plugins, replace=lang_changed
                    )
                ui_rel = (
                    patch_mgr.write_ui_strings(patch_ui_strings, replace=lang_changed) if patch_ui_strings else None
                )
                font_rel = patch_mgr.install_font(self._pending_patch_font_path) if self._pending_patch_font_path else None

                patch_mgr.register_runtime_plugin(self.backup_manager)
                engine_code = (
                    self._project_profile.engine_profile.engine.value
                    if self._project_profile is not None
                    else ("mv" if os.path.basename(patch_mgr.web_root).lower() == "www" else "mz")
                )
                patch_mgr.finalize_manifest(
                    patch_overlay_entries,
                    engine=engine_code,
                    target_lang=str(self.settings.get("target_lang", "tr") or "tr"),
                    plugin_params_file=params_rel,
                    ui_strings_file=ui_rel,
                    font_file=font_rel,
                    font_family=self._pending_patch_font_family,
                    merge_existing=True,
                    replace_content=lang_changed,
                )
                if lang_changed:
                    stale = patch_mgr.prune_unreferenced()
                    self.log_message.emit(
                        "info",
                        f"Target language changed ({previous_manifest.target_lang} -> {current_lang}); "
                        f"removed {len(stale)} stale patch file(s).",
                    )
                ui_count_note = f", {len(patch_ui_strings)} UI string(s)" if patch_ui_strings else ""
                self.log_message.emit(
                    "info",
                    f"Non-destructive MV/MZ runtime patch updated ({len(patch_overlay_entries)} overlay file(s){ui_count_note}) — original game files untouched.",
                )
            except (OSError, ValueError) as error:
                reason = f"Runtime patch could not be published: {error}"
                unpublished = [path for path in saved_updates if patch_mgr.to_rel_url(path)]
                failed_files.update((path, reason) for path in unpublished)
                success_count -= len(unpublished)
                self.logger.error(reason)
                self.log_message.emit("warning", reason)

        if patch_mgr is None and has_hendrix_update:
            self._ensure_hendrix_target_language(saved_updates)

        self.log_message.emit("success", f"Successfully saved {success_count} files.")

        if self.backup_manager:
            manifest_path = self.backup_manager.create_session_manifest()
            if manifest_path:
                backup_count = len(self.backup_manager.backup_log)
                manifest_dir = os.path.dirname(manifest_path)
                self.log_message.emit("info", f"Backups created for {backup_count} files in: {manifest_dir}")
                self.log_message.emit("info", f"Session backup manifest created: {os.path.basename(manifest_path)}")

        # Isolate conflicting .wolf archives if WOLF RPG files were updated
        try:
            from src.core.parsers.wolf_isolation import isolate_conflicting_wolf_archives
            project_path = self.settings.get("project_path") or (os.path.dirname(self._project_profile.project_path) if self._project_profile else None)
            if project_path and any(path.lower().endswith((".mps", ".dat")) for path in saved_updates):
                isolated = isolate_conflicting_wolf_archives(project_path)
                if isolated:
                    self.log_message.emit(
                        "info",
                        tr(
                            "backend.wolf_isolated",
                            "{count} archive(s) were moved to 'Data/_wolf_original/' so the WOLF RPG engine "
                            "can read the translated files: {names}",
                            count=len(isolated), names=", ".join(isolated),
                        )
                    )
        except Exception as iso_err:
            self.logger.warning("Failed to isolate WOLF archives: %s", iso_err)
        return failed_files


    def _apply_hendrix_target_language_to_plugins(
        self,
        plugins: list[dict[str, Any]],
        target_lang: str,
    ) -> bool:
        """Mutate *plugins* in-memory to register and activate *target_lang* for Hendrix."""
        changed = False
        for plugin in plugins:
            if not isinstance(plugin, dict) or plugin.get("name") != self.HENDRIX_PLUGIN_NAME:
                continue
            params = plugin.get("parameters")
            if not isinstance(params, dict):
                continue

            raw_languages = params.get("Languages", "[]")
            language_entries = self._parse_hendrix_language_entries(raw_languages)
            known_symbols = {entry.get("Symbol", "").strip().lower() for entry in language_entries}
            if target_lang not in known_symbols:
                font_size = "28"
                if language_entries:
                    font_size = str(language_entries[0].get("FontSize", "28") or "28")
                language_entries.append({
                    "Name": self._display_name_for_language(target_lang),
                    "Symbol": target_lang,
                    "Font": "",
                    "FontSize": font_size,
                })
                params["Languages"] = json.dumps(
                    [json.dumps(entry, ensure_ascii=False) for entry in language_entries],
                    ensure_ascii=False,
                )
                changed = True

            if params.get("Default Language") != target_lang:
                params["Default Language"] = target_lang
                changed = True
            break
        return changed

    def _build_hendrix_plugin_param_override(
        self,
        updated_files: Any,
        existing_translated: list[dict[str, Any]] | None = None,
    ) -> tuple[list[dict[str, Any]] | None, list[dict[str, Any]] | None]:
        """Build Hendrix plugin parameter overrides for runtime Patch Mode without mutating `plugins.js`."""
        target_lang = str(self.settings.get("target_lang", "tr") or "tr").strip().lower()
        if not target_lang:
            return None, existing_translated

        csv_files = [
            path for path in updated_files
            if os.path.basename(path).lower() == HENDRIX_CSV_FILENAME
        ]
        if not csv_files:
            return None, existing_translated

        plugin_js_path = self._find_hendrix_plugin_js(csv_files[0])
        if not plugin_js_path or not os.path.exists(plugin_js_path):
            return None, existing_translated

        try:
            with open(plugin_js_path, "r", encoding="utf-8-sig") as handle:
                payload = handle.read()
            start = payload.find("[")
            end = payload.rfind("]")
            if start < 0 or end < 0:
                return None, existing_translated
            orig_plugins = json.loads(payload[start : end + 1])
            if not isinstance(orig_plugins, list):
                return None, existing_translated
        except Exception as error:
            self.logger.warning(f"Failed to read Hendrix plugin config for patch mode: {error}")
            return None, existing_translated

        working = (
            json.loads(json.dumps(existing_translated))
            if existing_translated is not None
            else json.loads(json.dumps(orig_plugins))
        )
        if self._apply_hendrix_target_language_to_plugins(working, target_lang):
            self.log_message.emit(
                "info",
                f"Prepared Hendrix Localization runtime parameter override for '{target_lang}'",
            )
            return orig_plugins, working
        return orig_plugins, existing_translated

    def _ensure_hendrix_target_language(self, updated_files: Any) -> None:
        """Ensure Hendrix Localization knows about the active target language."""
        target_lang = str(self.settings.get("target_lang", "tr") or "tr").strip().lower()
        if not target_lang:
            return

        csv_files = [
            path for path in updated_files
            if os.path.basename(path).lower() == HENDRIX_CSV_FILENAME
        ]
        if not csv_files:
            return

        plugin_js_path = self._find_hendrix_plugin_js(csv_files[0])
        if not plugin_js_path or not os.path.exists(plugin_js_path):
            return

        try:
            with open(plugin_js_path, "r", encoding="utf-8-sig") as handle:
                payload = handle.read()
            start = payload.find("[")
            end = payload.rfind("]")
            if start < 0 or end < 0:
                return

            plugins = json.loads(payload[start : end + 1])
            changed = self._apply_hendrix_target_language_to_plugins(plugins, target_lang)

            if not changed:
                return

            if self.backup_manager:
                self.backup_manager.create_backup(plugin_js_path)

            rewritten = payload[:start] + json.dumps(plugins, ensure_ascii=False, separators=(",", ":")) + payload[end + 1 :]
            with safe_write(plugin_js_path, 'w', encoding='utf-8') as handle:
                handle.write(rewritten)
            self.log_message.emit("info", f"Updated Hendrix Localization language config for '{target_lang}'")
        except Exception as error:
            self.logger.warning(f"Failed to update Hendrix Localization config: {error}")
            self.log_message.emit("warning", f"Failed to update Hendrix Localization config: {error}")

    def _find_hendrix_plugin_js(self, csv_path: str) -> Optional[str]:
        """Find the `plugins.js` paired with a Hendrix CSV file."""
        csv_dir = os.path.dirname(csv_path)
        candidates = [csv_dir, os.path.dirname(csv_dir)]
        for root in candidates:
            plugin_js = self._find_file_in_subdir_case_insensitive(root, "js", "plugins.js")
            if plugin_js:
                return plugin_js
        return None

    def _parse_hendrix_language_entries(self, raw_languages: Any) -> List[Dict[str, Any]]:
        """Parse Hendrix `Languages` plugin parameter payload."""
        if not isinstance(raw_languages, str) or not raw_languages.strip():
            return []
        try:
            payload = json.loads(raw_languages)
        except (json.JSONDecodeError, TypeError, ValueError):
            return []

        parsed_entries: List[Dict[str, Any]] = []
        for entry in payload:
            if not isinstance(entry, str):
                continue
            try:
                value = json.loads(entry)
            except (json.JSONDecodeError, TypeError, ValueError):
                continue
            if isinstance(value, dict):
                parsed_entries.append(value)
        return parsed_entries

    def _display_name_for_language(self, language_symbol: str) -> str:
        """Return a friendly display name for newly added Hendrix languages."""
        names = {
            "tr": "Turkish",
            "en": "English",
            "jp": "Japanese",
            "cn": "Chinese",
            "th": "Thai",
        }
        return names.get(language_symbol.lower(), language_symbol.upper())

    def _export_entries(self, entries: List[Tuple], export_path: str, distinct: bool = False, listed: List[Tuple] | None = None):
        """Export extracted entries to file with support for distinct string mode."""
        try:
            # Ensure target directory exists
            export_dir = os.path.dirname(export_path)
            if export_dir and not os.path.exists(export_dir):
                os.makedirs(export_dir, exist_ok=True)
                
            exporter = TranslationExporter()
            
            for file_path, path, text, tag in entries:
                # Pass tag as context if available
                exporter.add_entry(file_path, path, text, context=str(tag or ""))
            for file_path, path, text, tag in (listed or []):
                exporter.add_entry(file_path, path, text, context=f"listed | {tag or ''}")
            
            success = False
            if export_path.endswith('.json'):
                success = exporter.export_json(export_path, distinct=distinct)
            else:
                success = exporter.export_csv(export_path, distinct=distinct)
            
            if success:
                mode_str = " (Distinct Mode)" if distinct else ""
                self.log_message.emit("info", f"Successfully exported {len(entries)} entries{mode_str} to: {export_path}")
            else:
                self.log_message.emit("error", f"Export failed! Please check if the file '{export_path}' is open in another program.")
        except Exception as e:
            error_msg = f"Critical Export Error: {str(e)}"
            self.logger.error(error_msg)
            self.log_message.emit("error", error_msg)
