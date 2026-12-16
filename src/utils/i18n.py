"""Translate user-facing backend messages through the active UI language."""
from __future__ import annotations

from typing import Any


def tr(key: str, default: str, **values: Any) -> str:
    """Return the localized string for *key* (``section.key``) formatted with *values*.

    Falls back to *default* (English) when the key or the locale manager is unavailable, and
    never raises on a malformed translation: a broken template must not hide the message.
    """
    from src.backend.locale_manager import LocaleManager

    template = LocaleManager.get_text(key, default=default) or default
    try:
        return template.format(**values)
    except (KeyError, IndexError, ValueError):
        try:
            return default.format(**values)
        except (KeyError, IndexError, ValueError):
            return default
