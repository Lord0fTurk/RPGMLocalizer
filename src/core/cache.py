"""
Translation cache for avoiding redundant translations.
Caches previously translated text to speed up subsequent runs.
Supports RenLocalizer-grade project-level and language-level isolation.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime
from typing import Dict, Optional, Tuple

from src.utils.app_paths import get_cache_dir, get_data_dir
from src.utils.file_ops import safe_write

logger = logging.getLogger(__name__)


def _resolve_default_cache_dir(
    project_id: Optional[str] = None,
    target_lang: Optional[str] = None,
) -> str:
    """Resolve the default cache directory in a deterministic location."""
    return os.fspath(get_cache_dir(project_id=project_id, target_lang=target_lang))


class TranslationCache:
    """
    Persistent cache for storing completed translations.
    Uses file hash + text hash as key to detect unchanged content.
    Supports project-level and language-level isolation.
    """

    CACHE_VERSION = "1.0"

    def __init__(
        self,
        cache_dir: Optional[str] = None,
        project_id: Optional[str] = None,
        target_lang: Optional[str] = None,
    ) -> None:
        """
        Initialize translation cache.

        Args:
            cache_dir: Explicit directory to store cache files.
            project_id: Optional project identifier for project-isolated cache.
            target_lang: Optional target language code for language-isolated cache.
        """
        resolved_cache_dir = cache_dir or _resolve_default_cache_dir(
            project_id=project_id, target_lang=target_lang
        )
        self.cache_dir = os.path.abspath(resolved_cache_dir)
        self.project_id = project_id
        self.target_lang = target_lang
        self.cache: Dict[str, Dict] = {}  # text_hash -> entry metadata
        self.hits = 0
        self.misses = 0
        self._modified = False
        self._pending_writes = 0
        self._journal_lines = 0  # entries appended since the main file was last rewritten
        self._full_dirty = False  # a removal/clear needs the main file rewritten

        self._ensure_cache_dir()
        self._load_cache()

    def _ensure_cache_dir(self) -> None:
        """Create cache directory if it doesn't exist."""
        os.makedirs(self.cache_dir, exist_ok=True)

    COMPACT_AFTER = 2000  # journal entries that trigger rewriting the main file

    def _get_cache_file(self) -> str:
        """Get path to the cache file."""
        return os.path.join(self.cache_dir, "translation_cache.json")

    def _get_journal_file(self) -> str:
        """Append-only log of entries added since the main file was last written."""
        return os.path.join(self.cache_dir, "translation_cache.journal")

    def _replay_journal(self) -> None:
        """Apply journalled entries (a crash can leave a truncated last line, which is skipped)."""
        path = self._get_journal_file()
        if not os.path.isfile(path):
            return
        replayed = 0
        try:
            with open(path, "r", encoding="utf-8") as handle:
                for line in handle:
                    try:
                        record = json.loads(line)
                        self.cache[record["k"]] = record["e"]
                        replayed += 1
                    except (ValueError, KeyError, TypeError):
                        continue
        except OSError as exc:
            logger.warning(f"Failed to read cache journal: {exc}")
            return
        if replayed:
            self._journal_lines = replayed
            logger.info(f"Replayed {replayed} journalled cache entries")

    def _append_journal(self, key: str, entry: Dict) -> None:
        # Open per append: no handle outlives the call, so cache folders can always be
        # deleted or moved (Windows refuses to remove files that are still open).
        try:
            with open(self._get_journal_file(), "a", encoding="utf-8") as handle:
                handle.write(json.dumps({"k": key, "e": entry}, ensure_ascii=False) + "\n")
            self._journal_lines += 1
        except OSError as exc:
            logger.warning(f"Cache journal write failed, falling back to full save: {exc}")
            self._full_dirty = True

    def _close_journal(self) -> None:
        """Kept for API compatibility; the journal is never held open."""

    def _load_legacy_cache(self) -> Optional[Dict[str, Dict]]:
        """Attempt to load and migrate entries from legacy flat cache files."""
        candidates = [
            os.path.join(os.fspath(get_cache_dir()), "translation_cache.json"),
            os.path.join(os.fspath(get_data_dir()), ".rpgm_cache", "translation_cache.json"),
        ]
        for candidate in candidates:
            if os.path.isfile(candidate) and os.path.abspath(candidate) != os.path.abspath(self._get_cache_file()):
                try:
                    with open(candidate, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    if data.get("version") == self.CACHE_VERSION:
                        raw_entries = data.get("entries", {})
                        reindexed: Dict[str, Dict] = {}
                        for k, v in raw_entries.items():
                            if not isinstance(v, dict):
                                continue
                            t_lang = v.get("target_lang")
                            if self.target_lang and t_lang and t_lang != self.target_lang:
                                continue
                            orig = v.get("original")
                            s_lang = v.get("source_lang", "auto")
                            if orig and s_lang and t_lang:
                                h = self._hash_text(orig, s_lang, t_lang)
                                reindexed[h] = v
                            else:
                                reindexed[k] = v
                        if reindexed:
                            return reindexed
                except Exception:
                    pass
        return None

    def _load_cache(self) -> None:
        """Load cache from disk, falling back to legacy cache if empty."""
        cache_file = self._get_cache_file()

        if not os.path.exists(cache_file):
            legacy_entries = self._load_legacy_cache()
            if legacy_entries:
                self.cache = legacy_entries
                self._modified = True
                self._full_dirty = True
                logger.info(
                    f"Imported {len(self.cache)} entries from legacy cache for project [{self.project_id}]"
                )
            else:
                self.cache = {}
            self._replay_journal()
            return

        try:
            with open(cache_file, "r", encoding="utf-8") as f:
                data = json.load(f)

            if data.get("version") != self.CACHE_VERSION:
                logger.warning("Cache version mismatch, starting fresh")
                self.cache = {}
                self._replay_journal()
                return

            self.cache = data.get("entries", {})
            logger.info(f"Loaded {len(self.cache)} entries from cache")
            self._replay_journal()

        except Exception as e:
            logger.warning(f"Failed to load cache: {e}")
            self.cache = {}

    def save(self, *, compact: bool = False) -> None:
        """Make pending entries durable.

        New entries are already in the append-only journal, so a routine save only flushes it.
        The main file is rewritten (``compact``) when removals happened, the journal grew past
        ``COMPACT_AFTER`` entries, or the caller asks for it, e.g. when a run ends.
        """
        if not self._modified and not (compact and self._journal_lines):
            return
        if not (compact or self._full_dirty or self._journal_lines >= self.COMPACT_AFTER):
            self._modified = False
            self._pending_writes = 0
            return
        self._compact()

    def compact(self) -> None:
        """Rewrite the main cache file and drop the journal."""
        if self._modified or self._journal_lines or self._full_dirty:
            self._compact()

    def _compact(self) -> None:
        cache_file = self._get_cache_file()
        try:
            data = {
                "version": self.CACHE_VERSION,
                "last_updated": datetime.now().isoformat(),
                "entries": self.cache,
            }
            with safe_write(cache_file, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)

            try:
                os.remove(self._get_journal_file())
            except FileNotFoundError:
                pass
            self._journal_lines = 0
            self._full_dirty = False
            self._modified = False
            self._pending_writes = 0
            logger.info(f"Saved {len(self.cache)} entries to cache")

        except Exception as e:
            logger.error(f"Failed to save cache: {e}")

    def _hash_text(self, text: str, source_lang: str, target_lang: str) -> str:
        """Create a unique hash for a text + language pair."""
        key_str = f"{source_lang}:{target_lang}:{text}"
        return hashlib.sha256(key_str.encode("utf-8")).hexdigest()[:32]

    def get(
        self,
        text: str,
        source_lang: str = "auto",
        target_lang: Optional[str] = None,
        engine: Optional[str] = None,
    ) -> Optional[str]:
        """
        Get cached translation if available.

        When *engine* is given, entries recorded by a different engine are ignored so that
        switching engines does not silently reuse another engine's output. Entries without
        an engine tag (manual editor edits, legacy caches) match every engine.

        Accepts either:
            get(text, source_lang, target_lang)
            get(text, target_lang)  (defaults source_lang="auto")

        Returns:
            Cached translation or None if not found
        """
        if target_lang is None:
            target_lang = source_lang
            source_lang = "auto"

        text_hash = self._hash_text(text, source_lang, target_lang)

        entry = self.cache.get(text_hash)
        if entry and engine and entry.get("engine") and entry["engine"] != engine:
            entry = None
        if entry:
            self.hits += 1
            return entry.get("translation")

        self.misses += 1
        return None

    def set(
        self, text: str, translation: str, source_lang: str, target_lang: str, engine: Optional[str] = None
    ) -> None:
        """Store a translation in the cache, optionally tagged with the engine that produced it."""
        if not text or not text.strip() or not translation or not translation.strip():
            return

        text_hash = self._hash_text(text, source_lang, target_lang)

        self.cache[text_hash] = {
            "original": text[:200],  # Store truncated original for debugging
            "translation": translation,
            "source_lang": source_lang,
            "target_lang": target_lang,
            "timestamp": datetime.now().isoformat(),
        }
        if engine:
            self.cache[text_hash]["engine"] = engine
        self._modified = True
        self._pending_writes += 1
        self._append_journal(text_hash, self.cache[text_hash])
        if self._journal_lines >= self.COMPACT_AFTER:
            self.save()

    def get_or_translate(
        self,
        text: str,
        source_lang: str,
        target_lang: str,
        translate_func,
    ) -> Tuple[Optional[str], bool]:
        """
        Get from cache or return None to signal translation needed.

        Returns:
            Tuple of (translation, was_cached)
        """
        cached = self.get(text, source_lang, target_lang)
        if cached:
            return cached, True

        return None, False

    def clear(self) -> None:
        """Clear all cached entries."""
        self.cache = {}
        self._modified = True
        self._full_dirty = True
        self.hits = 0
        self.misses = 0

    def clear_for_language(self, target_lang: str) -> None:
        """Clear cached entries for a specific target language."""
        to_remove = [
            key for key, entry in self.cache.items()
            if entry.get("target_lang") == target_lang
        ]

        for key in to_remove:
            del self.cache[key]

        self._modified = True
        self._full_dirty = True
        logger.info(f"Cleared {len(to_remove)} entries for language {target_lang}")

    def get_stats(self) -> dict:
        """Get cache statistics."""
        total = self.hits + self.misses
        hit_rate = self.hits / total if total > 0 else 0.0

        return {
            "total_entries": len(self.cache),
            "hits": self.hits,
            "misses": self.misses,
            "hit_rate": f"{hit_rate:.1%}",
            "cache_dir": self.cache_dir,
            "project_id": self.project_id,
        }

    def cleanup_old_entries(self, max_age_days: int = 30) -> None:
        """Remove entries older than specified days."""
        now = datetime.now()
        to_remove = []

        for key, entry in self.cache.items():
            try:
                timestamp = datetime.fromisoformat(entry.get("timestamp", ""))
                age = (now - timestamp).days
                if age > max_age_days:
                    to_remove.append(key)
            except (ValueError, TypeError):
                pass

        for key in to_remove:
            del self.cache[key]

        if to_remove:
            self._modified = True
            self._full_dirty = True
            logger.info(f"Cleaned up {len(to_remove)} old cache entries")

    def __enter__(self) -> TranslationCache:
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.save(compact=True)


# Global cache instance
_cache: Optional[TranslationCache] = None


def get_cache(
    cache_dir: Optional[str] = None,
    project_id: Optional[str] = None,
    target_lang: Optional[str] = None,
) -> TranslationCache:
    """Get or create the active translation cache instance."""
    global _cache
    if cache_dir:
        requested_dir = os.path.normcase(os.path.abspath(cache_dir))
    else:
        requested_dir = os.path.normcase(
            os.path.abspath(_resolve_default_cache_dir(project_id=project_id, target_lang=target_lang))
        )

    if _cache is None:
        _cache = TranslationCache(cache_dir=cache_dir, project_id=project_id, target_lang=target_lang)
    else:
        current_dir = os.path.normcase(os.path.abspath(_cache.cache_dir))
        if requested_dir != current_dir:
            _cache.save(compact=True)
            _cache = TranslationCache(cache_dir=cache_dir, project_id=project_id, target_lang=target_lang)

    return _cache


def reset_cache() -> None:
    """Reset the global cache singleton. Call between different project runs."""
    global _cache
    if _cache is not None:
        _cache.save(compact=True)
        _cache._close_journal()
    _cache = None
