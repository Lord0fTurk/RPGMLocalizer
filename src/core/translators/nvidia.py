"""NvidiaTranslator: NVIDIA Riva-Translate through the free NVIDIA API Catalog.

Ported from RenLocalizer and adapted to RPG Maker codes.

    POST https://integrate.api.nvidia.com/v1/chat/completions
    system message = language pair ("en-tr"), user message = the text
    -> choices[0].message.content = the translation, nothing else

Measured findings that shaped this module:

* The ``⟦RLPH…⟧`` placeholder tokens survive untouched, so this engine uses the same token
  shield as Google/Libre (``syntax_guard_rpgm``).
* Riva is a pure translation model: a free-form instruction as the system message breaks it.
  Only the ``xx-yy`` language pair works.
* A text with real line breaks is merged into one line, so it is split per line and rejoined.
* The free tier allows ~40 requests/minute, so several lines share one request as numbered tags
  (``<s0>…</s0>``). The number that works varies, so ``AdaptiveBatchSizer`` finds it while
  translating. A missing line or a lost token is asked again on its own.
"""
from __future__ import annotations

import asyncio
import json
import re
import time
from collections import Counter, deque
from typing import Callable, Dict, List, Optional, Tuple

import aiohttp

from src.core.constants import NVIDIA_API_BASE_URL, NVIDIA_DEFAULT_MODEL
from src.core.syntax_guard_rpgm import protect_rpgm_syntax, restore_rpgm_syntax
from .base import BaseTranslator, TranslationEngine, TranslationRequest, TranslationResult

# Several lines share one request as ``<s0>text</s0> <s1>text</s1> ...``. A plain
# separator (" ||| ") lost lines whenever the model read one fragment as the
# continuation of the previous one ("Changing person" + "to '" -> one line); with
# numbered tags a missing line is identified, so only that line is asked again.
# Measured on a real game's strings: tags recovered 120/120 lines, the separator
# kept the right count in only 4 of 8 groups.
_TAG_RE = re.compile(r"<s(\d+)>(.*?)</s\1>", re.S)
_TAG_LIKE_RE = re.compile(r"</?s\d+>")
_TOKEN_RE = re.compile(r"⟦[^⟧]*⟧")

# Riva-Translate-4B-Instruct-v2 language codes (model card, 37 languages).
_RIVA_CODES = (
    "en", "cs", "da", "de", "el", "es-ES", "es-US", "fi", "fr", "hu", "it", "lt",
    "lv", "nl", "no", "pl", "pt-PT", "pt-BR", "ro", "ru", "sk", "sv", "zh-CN",
    "zh-TW", "ja", "hi", "ko", "et", "sl", "bg", "uk", "hr", "ar", "vi", "tr",
    "id", "th",
)
_RIVA_BY_LOWER = {c.lower(): c for c in _RIVA_CODES}
_RIVA_ALIASES = {
    "es": "es-ES", "pt": "pt-BR", "zh": "zh-CN", "zh-hans": "zh-CN",
    "zh-hant": "zh-TW", "zh-hk": "zh-TW", "nb": "no", "nn": "no",
}


def riva_language_code(lang: str, *, default: Optional[str] = None) -> Optional[str]:
    """Map an app/ISO language code to the Riva code, or ``default`` if unsupported."""
    raw = (lang or "").strip().replace("_", "-").lower()
    if not raw or raw == "auto":
        return default
    if raw in _RIVA_BY_LOWER:
        return _RIVA_BY_LOWER[raw]
    if raw in _RIVA_ALIASES:
        return _RIVA_ALIASES[raw]
    primary = raw.split("-")[0]
    return _RIVA_BY_LOWER.get(primary) or _RIVA_ALIASES.get(primary) or default


def riva_pair(src: str, tgt: str) -> str:
    """The system message the model needs: ``xx-yy`` with primary subtags only.

    A region-tagged code (``es-ES``) makes ``en-es-ES``; the model then answers
    in random languages and still returns HTTP 200 (GitHub #28).
    """
    return f"{src.split('-')[0].lower()}-{tgt.split('-')[0].lower()}"


class AdaptiveBatchSizer:
    """Finds how many lines one request can carry, while translating.

    A bad request (wrong number of parts, or more than ``tolerated_bad_ratio`` of
    its lines lost a token) does not shrink the size by itself: one odd line can
    spoil any group it lands in, and the translator already recovers that group by
    splitting it. Only a second bad request among the last ``window`` ones shrinks
    the size (to 70 %). ``grow_after`` clean full-size requests in a row grow it by
    ``grow_step``.

    Requests smaller than the current size (a short tail, a retry half) carry no
    information about whether the size could grow, so they never grow it.
    """

    def __init__(
        self,
        start: int = 15,
        minimum: int = 4,
        maximum: int = 30,
        grow_after: int = 3,
        grow_step: int = 3,
        tolerated_bad_ratio: float = 0.10,
        window: int = 6,
    ) -> None:
        self.minimum = max(1, int(minimum))
        self.maximum = max(self.minimum, int(maximum))
        self.size = max(self.minimum, min(self.maximum, int(start)))
        self.grow_after = max(1, int(grow_after))
        self.grow_step = max(1, int(grow_step))
        self.tolerated_bad_ratio = tolerated_bad_ratio
        self._recent: deque = deque(maxlen=max(2, int(window)))
        self._clean_streak = 0

    def record(self, lines: int, count_ok: bool, bad_lines: int = 0) -> int:
        """Feed one finished multi-line request; returns the new size."""
        if lines < 2:
            return self.size
        problem = (not count_ok) or (bad_lines / lines > self.tolerated_bad_ratio)
        self._recent.append(problem)
        if problem:
            self._clean_streak = 0
            if sum(self._recent) >= 2:
                self.size = max(self.minimum, int(self.size * 0.7))
                self._recent.clear()
        elif bad_lines:
            self._clean_streak = 0
        elif lines >= self.size:
            self._clean_streak += 1
            if self._clean_streak >= self.grow_after:
                self.size = min(self.maximum, self.size + self.grow_step)
                self._clean_streak = 0
        return self.size


class RateLimiter:
    """Spaces requests evenly (``60 / rpm`` seconds apart) instead of allowing bursts.

    The free tier rejected a burst of ~30 requests with 429 even though the
    per-minute total was within the limit, and a sliding window then stalled for
    most of a minute. Even spacing never bursts. ``slow_down()`` widens the
    spacing after a 429; ``back_off()`` pauses every waiting caller at once.
    """

    def __init__(
        self,
        rpm: int = 35,
        floor: int = 10,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], "asyncio.Future"] = asyncio.sleep,
    ) -> None:
        self.rpm = max(1, int(rpm))
        self.floor = max(1, int(floor))
        self._clock = clock
        self._sleep = sleep
        self._next_slot = 0.0

    async def acquire(self) -> None:
        # No await between reading and writing _next_slot, so concurrent callers
        # each get their own slot.
        now = self._clock()
        start = max(now, self._next_slot)
        self._next_slot = start + 60.0 / self.rpm
        wait = start - now
        if wait > 0:
            await self._sleep(wait)

    def slow_down(self) -> None:
        self.rpm = max(self.floor, int(self.rpm * 0.8))

    def back_off(self, seconds: float) -> None:
        self._next_slot = max(self._next_slot, self._clock() + max(0.0, seconds))




def _tokens_intact(source: str, output: str) -> bool:
    return Counter(_TOKEN_RE.findall(source)) == Counter(_TOKEN_RE.findall(output))


class NvidiaTranslator(BaseTranslator):
    """Riva-Translate via the NVIDIA API Catalog, with adaptive multi-line requests."""

    MAX_CHARS_PER_REQUEST = 3500     # long lines drift more; cap the characters too
    MAX_RETRIES = 3
    RETRY_DELAYS = [5.0, 10.0, 20.0]
    REQUEST_TIMEOUT = 75             # a normal 20-line request takes 5-10 s
    CONCURRENT_REQUESTS = 3
    REQUESTS_PER_MINUTE = 35         # free tier is ~40; keep a margin

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout_seconds: int = 60,
        **kwargs: object,
    ) -> None:
        super().__init__(timeout_seconds=timeout_seconds)
        self.api_key = (api_key or "").strip()
        self._engine = TranslationEngine.NVIDIA
        self.model = (model or "").strip() or NVIDIA_DEFAULT_MODEL
        self.base_url = (base_url or NVIDIA_API_BASE_URL).rstrip("/")
        self.sizer = AdaptiveBatchSizer(
            start=int(kwargs.get("start_batch", 15)), minimum=int(kwargs.get("min_batch", 4)),
            maximum=int(kwargs.get("max_batch", 30)),
        )
        self.limiter = RateLimiter(rpm=int(kwargs.get("rpm", self.REQUESTS_PER_MINUTE)))
        self._semaphore: Optional[asyncio.Semaphore] = None
        self._auth_error = ""  # set once the key is rejected (HTTP 401/403)
        self.sleep = asyncio.sleep  # replaced in tests

    def _get_semaphore(self) -> asyncio.Semaphore:
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(self.CONCURRENT_REQUESTS)
        return self._semaphore

    def _failed(self, req: TranslationRequest, error: str, quota: bool = False) -> TranslationResult:
        return TranslationResult(
            original_text=req.text,
            translated_text="",
            source_lang=req.source_lang,
            target_lang=req.target_lang,
            engine=TranslationEngine.NVIDIA,
            success=False,
            error=error,
            quota_exceeded=quota,
            metadata=req.metadata if isinstance(req.metadata, dict) else {},
        )

    async def probe_endpoint(self) -> Optional[str]:
        """None when usable, else a short reason."""
        if not self.api_key:
            return "no NVIDIA API key set (get a free one at build.nvidia.com)"
        # GET /models answers 200 even with a made-up key, so only a real completion tells.
        content, error, _ = await self._call("en-de", "Hi", attempts=1)
        if content is None and self._auth_error:
            return self._auth_error
        if content is None and error.startswith("HTTP 404"):
            return f"the model '{self.model}' was not found (HTTP 404)"
        return None

    async def _call(self, system: str, text: str, attempts: Optional[int] = None) -> Tuple[Optional[str], str, bool]:
        """One chat completion. Returns (content, error, quota_exhausted)."""
        if not self.api_key:
            self._auth_error = "No NVIDIA API key set"
            return None, self._auth_error, False
        if self._auth_error:
            return None, self._auth_error, False
        body = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": text}],
            "temperature": 0,
            "max_tokens": min(4096, max(256, int(len(text) * 1.2) + 64)),
        }
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        url = f"{self.base_url}/chat/completions"
        last_error = "Unknown error"
        quota = False
        tries = attempts or self.MAX_RETRIES
        for attempt in range(tries):
            await self.limiter.acquire()
            started = time.monotonic()
            try:
                session = await self._get_session()
                async with session.post(
                    url, data=payload, headers=headers, timeout=aiohttp.ClientTimeout(total=self.REQUEST_TIMEOUT),
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        try:
                            content = data["choices"][0]["message"]["content"]
                        except (KeyError, IndexError, TypeError):
                            return None, "Unexpected response shape", False
                        self.logger.debug(
                            "[NVIDIA] %d line(s), %d -> %d chars in %.1fs (batch size %d, %d req/min)",
                            max(1, len(_TAG_RE.findall(text))), len(text), len(content or ""),
                            time.monotonic() - started, self.sizer.size, self.limiter.rpm,
                        )
                        return (content or ""), "", False
                    detail = (await resp.text())[:200]
                    if resp.status == 429:
                        quota = True
                        last_error = "Rate limit exceeded (HTTP 429)"
                        self.limiter.slow_down()
                        self.logger.warning("[NVIDIA] HTTP 429; limit lowered to %d req/min.", self.limiter.rpm)
                        delay = self.RETRY_DELAYS[min(attempt, len(self.RETRY_DELAYS) - 1)]
                        try:
                            delay = max(delay, float(resp.headers.get("Retry-After", 0)))
                        except (TypeError, ValueError):
                            pass
                        if attempt < tries - 1:
                            self.limiter.back_off(delay)  # every waiting request pauses, not just this one
                            continue
                        return None, last_error, True
                    if resp.status in (401, 403):
                        # A rejected key fails every line: stop asking.
                        self._auth_error = f"HTTP {resp.status} (the NVIDIA API key was rejected)"
                        self.logger.error("[NVIDIA] %s; nothing more is sent.", self._auth_error)
                        return None, self._auth_error, False
                    if resp.status in (400, 404):
                        return None, f"HTTP {resp.status}: {detail or 'request rejected'}", False
                    last_error = f"HTTP {resp.status}: {detail}"
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_error = f"Connection/Request Error: {exc.__class__.__name__}: {exc}"
                self.logger.warning("[NVIDIA] request failed (%s); attempt %d/%d.", exc.__class__.__name__, attempt + 1, tries)
            if attempt < tries - 1:
                await self.sleep(self.RETRY_DELAYS[min(attempt, len(self.RETRY_DELAYS) - 1)])
        return None, last_error, quota

    async def _single(self, u: int, texts: List[str], system: str,
                      raw: List[Optional[str]], errors: Dict[int, Tuple[str, bool]]) -> None:
        async with self._get_semaphore():
            content, err, quota = await self._call(system, texts[u])
        if content is None or not content.strip():
            errors[u] = (err or "Empty response", quota)
            return
        raw[u] = content.strip()

    async def _run_group(self, units: List[int], texts: List[str], system: str,
                         raw: List[Optional[str]], errors: Dict[int, Tuple[str, bool]]) -> None:
        if len(units) == 1:
            await self._single(units[0], texts, system, raw, errors)
            return
        payload = " ".join(f"<s{k}>{texts[u]}</s{k}>" for k, u in enumerate(units))
        async with self._get_semaphore():
            content, err, quota = await self._call(system, payload)
        if content is None:
            for u in units:
                errors[u] = (err, quota)
            return
        found = {int(k): v.strip() for k, v in _TAG_RE.findall(content)}
        if not found:
            # The model dropped the tags altogether: split the group and try the halves.
            before = self.sizer.size
            self.sizer.record(len(units), False)
            self.logger.info("[NVIDIA] reply for %d lines had no usable tags; splitting (batch size %d -> %d).",
                             len(units), before, self.sizer.size)
            mid = len(units) // 2
            await asyncio.gather(
                self._run_group(units[:mid], texts, system, raw, errors),
                self._run_group(units[mid:], texts, system, raw, errors),
            )
            return
        bad: List[int] = []
        for k, u in enumerate(units):
            part = found.get(k, "")
            if part and _tokens_intact(texts[u], part):
                raw[u] = part
            else:
                bad.append(u)
        before = self.sizer.size
        self.sizer.record(len(units), True, len(bad))
        if self.sizer.size != before:
            self.logger.info("[NVIDIA] adaptive batch size %d -> %d.", before, self.sizer.size)
        # A line that is missing or lost a token is asked again on its own: with no
        # neighbours the model has nothing to merge or shift.
        for u in bad:
            await self._single(u, texts, system, raw, errors)

    def _build_groups(self, units: List[int], texts: List[str]) -> List[List[int]]:
        groups: List[List[int]] = []
        cur: List[int] = []
        chars = 0
        size = self.sizer.size
        for u in units:
            t = texts[u]
            if _TAG_LIKE_RE.search(t):  # would be mistaken for our own markers
                groups.append([u])
                continue
            if cur and (len(cur) >= size or chars + len(t) > self.MAX_CHARS_PER_REQUEST):
                groups.append(cur)
                cur, chars = [], 0
            cur.append(u)
            chars += len(t)
        if cur:
            groups.append(cur)
        return groups

    @staticmethod
    def _as_request(raw: "TranslationRequest | Dict[str, object]") -> TranslationRequest:
        """The pipeline sends dicts; tests and other callers may send TranslationRequest."""
        if isinstance(raw, TranslationRequest):
            return raw
        meta = raw.get("metadata") or {}
        meta = meta if isinstance(meta, dict) else {}
        return TranslationRequest(
            text=str(raw.get("text", "")),
            source_lang=str(raw.get("source_lang") or meta.get("source_lang", "auto")),
            target_lang=str(raw.get("target_lang") or meta.get("target_lang", "en")),
            metadata=meta,
        )

    async def translate_single(self, request: "TranslationRequest | Dict[str, object]") -> TranslationResult:
        req = self._as_request(request)
        results = await self.translate_batch([req])
        return results[0] if results else self._failed(req, "Batch failed")

    async def translate_batch(
        self,
        requests: "List[TranslationRequest | Dict[str, object]]",
        progress_callback: Optional[Callable[..., object]] = None,
    ) -> List[TranslationResult]:
        if not requests:
            return []
        requests = [self._as_request(r) for r in requests]

        src = riva_language_code(requests[0].source_lang, default="en") or "en"
        tgt = riva_language_code(requests[0].target_lang)
        if tgt is None:
            msg = f"Riva-Translate does not support target language '{requests[0].target_lang}'"
            return [self._failed(r, msg) for r in requests]
        system = riva_pair(src, tgt)

        protected: List[str] = []
        placeholders: List[Dict[str, str]] = []
        for req in requests:
            text, ph = protect_rpgm_syntax(req.text)
            protected.append(text)
            placeholders.append(ph)

        # Riva merges a text's line breaks into one line, so translate per line.
        unit_texts: List[str] = []
        unit_owner: List[Tuple[int, int]] = []
        segments: List[List[str]] = []
        for i, text in enumerate(protected):
            segs = text.split("\n")
            segments.append(segs)
            for j, seg in enumerate(segs):
                if seg.strip():
                    unit_owner.append((i, j))
                    unit_texts.append(seg.strip())

        raw_units: List[Optional[str]] = [None] * len(unit_texts)
        errors: Dict[int, Tuple[str, bool]] = {}
        pending = list(range(len(unit_texts)))
        while pending:
            # Re-read the size per wave so growth/shrink applies to the rest of the batch.
            groups = self._build_groups(pending[: max(self.sizer.size * 6, 1)], unit_texts)
            consumed = sum(len(g) for g in groups)
            await asyncio.gather(*(self._run_group(g, unit_texts, system, raw_units, errors) for g in groups))
            pending = pending[consumed:]
            self.notify_progress(progress_callback, consumed)

        by_request: Dict[int, Dict[int, str]] = {}
        failed_unit: Dict[int, Tuple[str, bool]] = {}
        for u, (i, j) in enumerate(unit_owner):
            if raw_units[u] is None:
                failed_unit.setdefault(i, errors.get(u, ("Translation missing", False)))
            else:
                by_request.setdefault(i, {})[j] = raw_units[u]  # type: ignore[assignment]

        results: List[TranslationResult] = []
        for i, req in enumerate(requests):
            if i in failed_unit:
                err, quota = failed_unit[i]
                results.append(self._failed(req, err, quota))
                continue
            lines = []
            for j, seg in enumerate(segments[i]):
                if j in by_request.get(i, {}):
                    lead = seg[: len(seg) - len(seg.lstrip())]
                    trail = seg[len(seg.rstrip()):]
                    lines.append(lead + by_request[i][j] + trail)
                else:
                    lines.append(seg)
            restored = restore_rpgm_syntax("\n".join(lines), placeholders[i], req.text)
            if not all(code in restored for code in placeholders[i].values()):
                results.append(self._failed(req, "Placeholder integrity check failed"))
                continue
            results.append(TranslationResult(
                original_text=req.text,
                translated_text=restored,
                source_lang=req.source_lang,
                target_lang=req.target_lang,
                engine=TranslationEngine.NVIDIA,
                success=True,
                metadata=req.metadata if isinstance(req.metadata, dict) else {},
            ))
        return results

    def get_supported_languages(self) -> Dict[str, str]:
        return {code: code for code in _RIVA_CODES}
