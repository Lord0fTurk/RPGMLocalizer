"""
AI and LLM Translation Adapters
================================
Provides integration for OpenAI-compatible LLM endpoints, DeepSeek,
and local servers (Ollama / LM Studio).
"""
from __future__ import annotations

import asyncio
import aiohttp
import json
import logging
import random
import re
from abc import abstractmethod
from typing import Any, Dict, List, Optional, Sequence, Tuple

from src.core.ai_prompts import build_translation_prompt
from src.core.constants import (
    DEFAULT_MAX_RETRIES,
    DEFAULT_REQUEST_DELAY_MS,
    DEFAULT_TIMEOUT_SECONDS,
    TRANSLATOR_MAX_SAFE_CHARS,
    TRANSLATOR_MAX_SLICE_CHARS,
    USER_AGENTS,
)
from src.core.llm_repair import parse_llm_array
from src.core.syntax_guard_rpgm import (
    protect_rpgm_syntax,
    restore_rpgm_syntax,
)
from src.core.text_segmenter import clean_text as segmenter_clean, reassemble as segmenter_reassemble
from .base import BaseTranslator, TranslationEngine, TranslationRequest, TranslationResult

try:
    from version import VERSION as _APP_VERSION
except ImportError:
    _APP_VERSION = "1.0.0"

logger = logging.getLogger("LLMServices")


def _request_text(req: Any) -> str:
    return req.get("text", "") if isinstance(req, dict) else getattr(req, "text", "")


def chunk_requests(requests: Sequence[Any], max_items: int, max_bytes: int) -> List[List[Any]]:
    """Split *requests* into chunks bounded by item count and UTF-8 payload size."""
    chunks: List[List[Any]] = []
    current: List[Any] = []
    size = 0
    for req in requests:
        weight = len(_request_text(req).encode("utf-8")) * 2 + 64  # headroom for tags/escaping
        if current and (len(current) >= max_items or size + weight > max_bytes):
            chunks.append(current)
            current, size = [], 0
        current.append(req)
        size += weight
    if current:
        chunks.append(current)
    return chunks




class SegmentBatchTranslator(BaseTranslator):
    """Base class for translators consuming structured text batches with segment protection."""

    def __init__(
        self,
        concurrency: int = 8,
        batch_size: int = 15,
        max_slice_chars: Optional[int] = None,
        request_delay_ms: int = DEFAULT_REQUEST_DELAY_MS,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
    ) -> None:
        super().__init__(timeout_seconds=timeout_seconds)
        self.concurrency = concurrency
        self.batch_size = batch_size
        self._max_chars = TRANSLATOR_MAX_SAFE_CHARS
        self.max_slice_chars = max_slice_chars or TRANSLATOR_MAX_SLICE_CHARS
        self.request_delay_ms = max(0, request_delay_ms)
        self.max_retries = max(1, max_retries)
        self.last_error: str = ""  # most recent server/transport failure, shown in review reports

    @abstractmethod
    async def _translate_clean_texts(
        self,
        clean_texts: List[str],
        source_lang: str,
        target_lang: str,
    ) -> List[Optional[str]]:
        """Translate a batch of clean text segments."""
        pass

    def _populate_code_only(
        self,
        cleaned_info: List[Tuple[str, str, Any]],
        unique_map: Dict[str, List[int]],
        requests: List[Dict[str, Any]],
        results: List[Optional[TranslationResult]],
    ) -> List[int]:
        needs_trans = []
        for i, (orig, clean, _) in enumerate(cleaned_info):
            if not clean.strip():
                for req_idx in unique_map[orig]:
                    req = requests[req_idx]
                    results[req_idx] = TranslationResult(
                        original_text=orig,
                        translated_text=orig,
                        source_lang=req.get("source_lang", "auto"),
                        target_lang=req.get("target_lang", "en"),
                        success=True,
                        metadata=req.get("metadata", {}),
                    )
            else:
                needs_trans.append(i)
        return needs_trans

    async def _translate_with_retry_and_fallback(
        self, clean_batch: List[str], src: str, tgt: str
    ) -> Optional[List[Optional[str]]]:
        translated_clean: Optional[List[Optional[str]]] = None
        for attempt in range(2):
            translated_clean = await self._translate_clean_texts(clean_batch, src, tgt)
            if not translated_clean or len(translated_clean) != len(clean_batch):
                if len(clean_batch) > 1:
                    indiv_res: List[Optional[str]] = []
                    for single_txt in clean_batch:
                        sub = await self._translate_clean_texts([single_txt], src, tgt)
                        indiv_res.append(sub[0] if sub and sub[0] else None)
                    return indiv_res
                break

            if all(c_out is None for c_out in translated_clean):
                break  # transport/auth failure: the request already retried internally
            is_identity = all(
                not (c_out and c_in.strip().lower() != c_out.strip().lower())
                for c_in, c_out in zip(clean_batch, translated_clean)
            )
            if not is_identity or attempt == 1:
                break
        return translated_clean

    def _populate_translated_results(
        self,
        needs_indices: List[int],
        cleaned_info: List[Tuple[str, str, Any]],
        translated_clean: Optional[List[Optional[str]]],
        unique_map: Dict[str, List[int]],
        requests: List[Dict[str, Any]],
        src: str,
        tgt: str,
        results: List[Optional[TranslationResult]],
    ) -> None:
        for idx_in_trans, orig_idx in enumerate(needs_indices):
            orig, _, segs = cleaned_info[orig_idx]
            t_str = translated_clean[idx_in_trans] if translated_clean and idx_in_trans < len(translated_clean) else None
            success = t_str is not None
            final_text = segmenter_reassemble(t_str, segs) if success else orig

            for req_idx in unique_map[orig]:
                req = requests[req_idx]
                results[req_idx] = TranslationResult(
                    original_text=orig,
                    translated_text=final_text,
                    source_lang=src,
                    target_lang=tgt,
                    success=success,
                    error=None if success else (
                        self.last_error
                        or "Translation server returned no valid text; check server logs and model selection"
                    ),
                    metadata=req.get("metadata", {}),
                )

    def _split_chunks(self, needs_indices: List[int], cleaned_info: List[Tuple[str, str, Any]]) -> List[List[int]]:
        """Group indices into chunks bounded by ``batch_size`` items and ``_max_chars`` characters."""
        chunks: List[List[int]] = []
        current: List[int] = []
        chars = 0
        limit = max(1, self.batch_size)
        for idx in needs_indices:
            size = len(cleaned_info[idx][1])
            if current and (len(current) >= limit or chars + size > self._max_chars):
                chunks.append(current)
                current, chars = [], 0
            current.append(idx)
            chars += size
        if current:
            chunks.append(current)
        return chunks

    async def _translate_in_chunks(
        self,
        needs_indices: List[int],
        cleaned_info: List[Tuple[str, str, Any]],
        unique_map: Dict[str, List[int]],
        requests: List[Dict[str, Any]],
        src: str,
        tgt: str,
        results: List[Optional[TranslationResult]],
        progress_callback: Optional[Any],
    ) -> None:
        """Send bounded chunks concurrently so ``batch_size``/``concurrency`` settings take effect."""
        semaphore = asyncio.Semaphore(max(1, self.concurrency))

        async def run(chunk: List[int]) -> None:
            async with semaphore:
                clean_batch = [cleaned_info[i][1] for i in chunk]
                translated = await self._translate_with_retry_and_fallback(clean_batch, src, tgt)
            self._populate_translated_results(chunk, cleaned_info, translated, unique_map, requests, src, tgt, results)
            BaseTranslator.notify_progress(
                progress_callback, sum(len(unique_map[cleaned_info[i][0]]) for i in chunk)
            )

        await asyncio.gather(*(run(chunk) for chunk in self._split_chunks(needs_indices, cleaned_info)))

    async def translate_batch(
        self,
        requests: List[Dict[str, Any] | TranslationRequest],
        progress_callback: Optional[Any] = None,
    ) -> List[TranslationResult]:
        """Translate requests via LLM with segment protection and deduplication."""
        if not requests:
            return []

        requests = [
            {
                "text": req.text,
                "source_lang": req.source_lang,
                "target_lang": req.target_lang,
                "metadata": req.metadata,
            } if isinstance(req, TranslationRequest) else req
            for req in requests
        ]

        results: List[Optional[TranslationResult]] = [None] * len(requests)
        self._dynamic_context = next(
            (
                ctx for ctx in (
                    (req.get("metadata") or {}).get("dynamic_context") if isinstance(req, dict) else None
                    for req in requests
                ) if isinstance(ctx, dict) and ctx
            ),
            None,
        )
        unique_map: Dict[str, List[int]] = {}
        for i, req in enumerate(requests):
            unique_map.setdefault(req.get("text", ""), []).append(i)

        cleaned_info = [(txt, *segmenter_clean(txt)) for txt in unique_map.keys()]
        needs_indices = self._populate_code_only(cleaned_info, unique_map, requests, results)

        live_progress = isinstance(self, HyMT2Translator)
        if live_progress:
            for orig, clean, _ in cleaned_info:
                if not clean.strip():
                    BaseTranslator.notify_progress(progress_callback, len(unique_map[orig]))

        if needs_indices:
            clean_batch = [cleaned_info[idx][1] for idx in needs_indices]
            if live_progress:
                self._group_progress_callback = lambda index: BaseTranslator.notify_progress(
                    progress_callback, len(unique_map[cleaned_info[needs_indices[index]][0]])
                )
            req0 = requests[unique_map[cleaned_info[needs_indices[0]][0]][0]]
            meta0 = req0.get("metadata", {})
            src = req0.get("source_lang") or meta0.get("source_lang") or "auto"
            tgt = req0.get("target_lang") or meta0.get("target_lang") or "en"

            try:
                if live_progress:
                    # Hy-MT2 chunks and parallelises internally and reports live progress.
                    translated_clean = await self._translate_with_retry_and_fallback(clean_batch, src, tgt)
                    self._populate_translated_results(
                        needs_indices, cleaned_info, translated_clean, unique_map, requests, src, tgt, results
                    )
                else:
                    await self._translate_in_chunks(
                        needs_indices, cleaned_info, unique_map, requests, src, tgt, results, progress_callback
                    )
            finally:
                if live_progress:
                    self._group_progress_callback = None

        if not live_progress:
            code_only = sum(
                len(unique_map[orig]) for orig, clean, _ in cleaned_info if not clean.strip()
            )
            if code_only:
                BaseTranslator.notify_progress(progress_callback, code_only)

        return [r for r in results if r is not None]


class OpenAICompatibleTranslator(SegmentBatchTranslator):
    """Translator for OpenAI-compatible chat completion endpoints."""

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        concurrency: int = 8,
        batch_size: int = 15,
        max_slice_chars: Optional[int] = None,
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        request_delay_ms: int = DEFAULT_REQUEST_DELAY_MS,
    ) -> None:
        super().__init__(
            concurrency=concurrency,
            batch_size=batch_size,
            max_slice_chars=max_slice_chars,
            request_delay_ms=request_delay_ms,
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
        )
        self.api_key = api_key
        self.model = model
        self.base_url = base_url
        self.endpoint = base_url.rstrip("/") + "/chat/completions"
        self._provider_body_rejected = False

    def _provider_extra_body(self) -> Optional[Dict[str, Any]]:
        """Provider-specific request fields; subclasses override. Dropped for good after a 400."""
        return None

    @staticmethod
    def _parse_translations(content: Optional[str]) -> Optional[List[str]]:
        """Parse raw model output into a list of translation strings."""
        if not content or not isinstance(content, str) or not content.strip():
            return None

        text = content.strip()
        if text.startswith("```"):
            lines = text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            text = "\n".join(lines).strip()

        try:
            parsed = json.loads(text)
        except Exception:
            outcome = parse_llm_array(text)
            if not outcome or not outcome.items:
                return None
            parsed = outcome.items

        if isinstance(parsed, dict):
            if "translations" in parsed and isinstance(parsed["translations"], list):
                parsed = parsed["translations"]
            else:
                return None
        elif not isinstance(parsed, list):
            return None

        return [str(item) for item in parsed]

    MAX_CONTEXT_TERMS = 40

    def _build_system_prompt(self, target_lang: str, clean_texts: Optional[List[str]] = None) -> str:
        # Codes are already split off structurally (text_segmenter), so only text reaches the model.
        return build_translation_prompt(
            "the original language",
            target_lang,
            "array",
            xml_placeholders=None,
            glossary_terms=self._relevant_context_terms(clean_texts or []),
        )

    def _relevant_context_terms(self, texts: List[str]) -> List[Tuple[str, str]]:
        """Pick Phase-1 name translations that occur in *texts* (longest first, capped)."""
        context = getattr(self, "_dynamic_context", None)
        if not context or not texts:
            return []
        haystack = "\n".join(texts)
        hits = [(src, dst) for src, dst in context.items() if src and src in haystack]
        hits.sort(key=lambda pair: len(pair[0]), reverse=True)
        return hits[: self.MAX_CONTEXT_TERMS]

    async def _translate_clean_texts(
        self,
        clean_texts: List[str],
        source_lang: str,
        target_lang: str,
    ) -> List[Optional[str]]:
        if not clean_texts:
            return []

        system_prompt = self._build_system_prompt(target_lang, clean_texts)
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(clean_texts, ensure_ascii=False)},
            ],
            "temperature": 0.2,
        }
        provider_body = self._provider_extra_body()
        if provider_body and not self._provider_body_rejected:
            payload.update(provider_body)

        for attempt in range(1, self.max_retries + 1):
            try:
                session = await self._get_session()
                async with session.post(
                    self.endpoint,
                    json=payload,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=self.timeout_seconds),
                ) as resp:
                    if resp.status == 200:
                        data = await resp.json(content_type=None)
                        choices = data.get("choices", [])
                        if choices:
                            content = choices[0].get("message", {}).get("content", "")
                            parsed = self._parse_translations(content)
                            if parsed is not None:
                                return parsed
                        self.last_error = "Model reply could not be parsed as a JSON array of translations"
                    elif resp.status == 400 and provider_body and not self._provider_body_rejected:
                        # The provider's own fields (e.g. OpenRouter "reasoning") are refused by this
                        # model: remember it and repeat the request without them.
                        self._provider_body_rejected = True
                        for key in provider_body:
                            payload.pop(key, None)
                        logger.warning("Server rejected the provider request fields (400); retrying without them.")
                        continue
                    elif resp.status in (400, 401, 403, 404):
                        # Retrying cannot fix a bad key, model name or URL; report it immediately.
                        detail = (await resp.text())[:160].strip()
                        hint = {
                            401: "invalid or missing API key",
                            403: "access denied",
                            404: "endpoint or model not found",
                        }.get(resp.status, "request rejected")
                        self.last_error = f"HTTP {resp.status} ({hint}): {detail}"
                        logger.error("LLM request failed: %s", self.last_error)
                        break
                    else:
                        self.last_error = f"HTTP {resp.status} from translation server"
                        if resp.status in (429, 500, 502, 503):
                            await asyncio.sleep((2 ** (attempt - 1)) * 0.5 + random.uniform(0.1, 0.3))
            except Exception as exc:
                self.last_error = f"Request failed: {type(exc).__name__}: {exc}"
                await asyncio.sleep(0.3)

        return [None] * len(clean_texts)


class DeepSeekTranslator(OpenAICompatibleTranslator):
    """DeepSeek Chat / Coder translation adapter."""

    def __init__(
        self,
        api_key: str,
        model: str = "deepseek-chat",
        base_url: str = "https://api.deepseek.com",
        **kwargs: Any,
    ) -> None:
        super().__init__(api_key=api_key, model=model, base_url=base_url, **kwargs)


OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_DEFAULT_MODEL = "deepseek/deepseek-chat"


class OpenRouterTranslator(OpenAICompatibleTranslator):
    """OpenRouter preset: OpenAI-compatible client with OpenRouter's endpoint fixed.

    The user supplies an API key and, optionally, a model id (``vendor/model``).
    """

    def __init__(
        self,
        api_key: str,
        model: str = "",
        base_url: str = OPENROUTER_BASE_URL,
        **kwargs: Any,
    ) -> None:
        model = (model or "").strip()
        if "/" not in model:
            if model:
                logger.info("Model '%s' is not an OpenRouter id (vendor/model); using %s.", model, OPENROUTER_DEFAULT_MODEL)
            model = OPENROUTER_DEFAULT_MODEL
        super().__init__(api_key=api_key, model=model, base_url=base_url or OPENROUTER_BASE_URL, **kwargs)

    def _provider_extra_body(self) -> Optional[Dict[str, Any]]:
        """Reasoning is on by default for many models; translation does not need it.

        It costs time and money and its tokens count against max_tokens. A model that cannot
        turn it off answers 400 and the request is repeated without this field.
        """
        return {"reasoning": {"effort": "none"}}


class LocalLLMTranslator(OpenAICompatibleTranslator):
    """Local LLM adapter for Ollama and LM Studio servers."""

    def __init__(
        self,
        model: str = "llama3",
        base_url: str = "http://localhost:11434/v1",
        api_key: str = "",
        **kwargs: Any,
    ) -> None:
        super().__init__(api_key=api_key, model=model, base_url=base_url, **kwargs)


HY_MT2_LANGUAGES: Dict[str, str] = {
    "zh": "Chinese", "zh-Hant": "Traditional Chinese", "zh-TW": "Traditional Chinese",
    "en": "English", "fr": "French", "pt": "Portuguese", "es": "Spanish",
    "ja": "Japanese", "tr": "Turkish", "ru": "Russian", "ar": "Arabic",
    "ko": "Korean", "th": "Thai", "it": "Italian", "de": "German",
    "vi": "Vietnamese", "ms": "Malay", "id": "Indonesian", "fil": "Filipino",
    "tl": "Filipino", "hi": "Hindi", "pl": "Polish", "cs": "Czech",
    "nl": "Dutch", "km": "Khmer", "my": "Burmese", "fa": "Persian",
    "gu": "Gujarati", "ur": "Urdu", "te": "Telugu", "mr": "Marathi",
    "he": "Hebrew", "bn": "Bengali", "ta": "Tamil", "uk": "Ukrainian",
    "bo": "Tibetan", "kk": "Kazakh", "mn": "Mongolian", "ug": "Uyghur",
    "yue": "Cantonese",
}


class HyMT2Translator(LocalLLMTranslator):
    """Hy-MT2 via a local OpenAI-compatible llama.cpp, Ollama, or LM Studio server."""

    def __init__(
        self,
        model: str = "",
        base_url: str = "http://127.0.0.1:1234/v1",
        api_key: str = "",
        style: str = "",
        **kwargs: Any,
    ) -> None:
        kwargs.setdefault("timeout_seconds", 180)
        super().__init__(model=model, base_url=base_url, api_key=api_key, **kwargs)
        self._engine = TranslationEngine.HY_MT2
        self._resolved_model: Optional[str] = model or None
        self._group_progress_callback: Optional[Any] = None
        self.style = style.strip()

    async def _translate_with_retry_and_fallback(
        self, clean_batch: List[str], src: str, tgt: str
    ) -> Optional[List[Optional[str]]]:
        # Each worker retries its own request. A whole-batch retry would count
        # completed entries twice and resend successful translations.
        return await self._translate_clean_texts(clean_batch, src, tgt)

    async def verify_connection(self) -> None:
        """Fail before a game run when the server or selected model is unavailable."""
        try:
            session = await self._get_session()
            async with session.get(
                self.base_url.rstrip("/") + "/models",
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"Local model server returned HTTP {resp.status} for /models")
                data = await resp.json(content_type=None)
                models = [
                    item["id"] for item in data.get("data", [])
                    if isinstance(item, dict) and isinstance(item.get("id"), str)
                ]
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, AttributeError, TypeError) as exc:
            raise RuntimeError(f"Cannot connect to local model server at {self.base_url}: {exc}") from exc
        if self._resolved_model:
            if self._resolved_model not in models:
                raise RuntimeError(f"Selected model '{self._resolved_model}' is unavailable at {self.base_url}")
        elif len(models) == 1:
            self._resolved_model = models[0]
        else:
            raise RuntimeError(f"Select a model from the local server ({len(models)} available)")

    async def _get_model_id(self) -> Optional[str]:
        if self._resolved_model:
            return self._resolved_model
        try:
            session = await self._get_session()
            async with session.get(
                self.base_url.rstrip("/") + "/models",
                timeout=aiohttp.ClientTimeout(total=10),
            ) as resp:
                if resp.status != 200:
                    logger.error("Could not list local models: HTTP %s", resp.status)
                    return None
                data = await resp.json(content_type=None)
                ids = [item.get("id") for item in data.get("data", []) if isinstance(item, dict)]
                ids = [item for item in ids if isinstance(item, str)]
                if len(ids) == 1:
                    self._resolved_model = ids[0]
                    logger.info("Using local model: %s", ids[0])
                    return ids[0]
                logger.error("Found %s local models; select one from the server model list", len(ids))
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            logger.error("Cannot connect to local model list: %s", exc)
        return None

    async def _translate_clean_texts(
        self,
        clean_texts: List[str],
        source_lang: str,
        target_lang: str,
    ) -> List[Optional[str]]:
        if not clean_texts:
            return []
        model_id = await self._get_model_id()
        if not model_id:
            return [None] * len(clean_texts)
        target_name = HY_MT2_LANGUAGES.get(target_lang)
        if target_name is None:
            logger.error("Hy-MT2 does not support target language %s", target_lang)
            return [None] * len(clean_texts)

        # Official Hy-MT2 prompts use the full language name and no system role.
        # Translate segments independently so one malformed answer cannot shift a batch.
        is_moe = "30b-a3b" in model_id.lower()
        sampling = {
            "temperature": 0.7,
            "top_p": 1.0 if is_moe else 0.6,
            "top_k": -1 if is_moe else 20,
            "repeat_penalty": 1.0 if is_moe else 1.05,
            "max_tokens": 4096,
        }
        semaphore = asyncio.Semaphore(max(1, min(self.concurrency, 8)))

        async def translate_one(text: str) -> Optional[str]:
            if not re.search(r"\w", text, re.UNICODE):
                return text
            async with semaphore:
                instruction = (
                    f"Translate the following text into {target_name}. "
                    "Note that you should only output the translated result without any additional explanation:"
                )
                if self.style:
                    instruction = (
                        f"Please translate the following text into {target_name}. "
                        f"The translation style must strictly conform to [{self.style}]. "
                        "Only output the translated result without any additional explanation:"
                    )
                payload: Dict[str, Any] = {
                    "model": model_id,
                    "messages": [{"role": "user", "content": instruction + "\n" + text}],
                    **sampling,
                }
                headers = {"Content-Type": "application/json"}
                if self.api_key:
                    headers["Authorization"] = f"Bearer {self.api_key}"
                for attempt in range(max(1, self.max_retries)):
                    try:
                        session = await self._get_session()
                        async with session.post(
                            self.endpoint, json=payload, headers=headers,
                            timeout=aiohttp.ClientTimeout(total=self.timeout_seconds),
                        ) as resp:
                            if resp.status == 400 and "top_k" in payload:
                                # Some OpenAI-compatible servers reject llama.cpp sampling extensions.
                                payload.pop("top_k")
                                payload.pop("repeat_penalty")
                                continue
                            if resp.status == 200:
                                data = await resp.json(content_type=None)
                                choices = data.get("choices", [])
                                translated = (choices[0].get("message", {}).get("content") or "").strip() if choices else ""
                                if translated:
                                    return translated
                                logger.warning("Hy-MT2 returned an empty result")
                                return None
                            logger.warning("Hy-MT2 server returned HTTP %s", resp.status)
                            if resp.status not in (429, 500, 502, 503, 504):
                                return None
                    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
                        logger.warning("Hy-MT2 server request failed: %s", exc)
                    if attempt + 1 < self.max_retries:
                        await asyncio.sleep(min(2 ** attempt, 8))
                return None

        translated_groups: List[Optional[str]] = []
        for start in range(0, len(clean_texts), max(1, min(self.batch_size, 100))):
            chunk = clean_texts[start:start + self.batch_size]
            # The model may rewrite the pipeline separator. Never expose it to inference.
            parts_by_group = [text.split("|||TXTSEG|||") for text in chunk]
            results_by_group: List[List[Optional[str]]] = [
                [None] * len(parts) for parts in parts_by_group
            ]
            remaining_parts = [len(parts) for parts in parts_by_group]
            queue: asyncio.Queue[Tuple[int, int, str]] = asyncio.Queue()
            for group_index, parts in enumerate(parts_by_group):
                for part_index, part in enumerate(parts):
                    queue.put_nowait((group_index, part_index, part))

            async def worker() -> None:
                while not queue.empty():
                    try:
                        group_index, part_index, part = queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                    try:
                        results_by_group[group_index][part_index] = await translate_one(part)
                    finally:
                        remaining_parts[group_index] -= 1
                        if remaining_parts[group_index] == 0 and self._group_progress_callback:
                            self._group_progress_callback(start + group_index)
                        queue.task_done()

            await asyncio.gather(*(
                worker() for _ in range(min(max(1, self.concurrency), 8, queue.qsize()))
            ))
            for parts in results_by_group:
                translated_groups.append(
                    None if any(part is None for part in parts)
                    else "|||TXTSEG|||".join(part for part in parts if part is not None)
                )
        return translated_groups


class PseudoTranslator(BaseTranslator):
    """
    Pseudo-Localization Engine for testing UI bounds and font compatibility.

    Transforms text locally without calling any external API:
    - 'expand': Adds [!!! ... !!!] markers to test UI bounds and length.
    - 'accent': Replaces vowels with accented versions to test font compatibility.
    - 'both': Combines expansion and accenting (default).
    """

    ACCENT_MAP = str.maketrans("aeiouAEIOUyY", "àéîõüÀÉÎÕÜýÝ")
    EXTENDED_ACCENT_MAP = str.maketrans(
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ",
        "àḃċḋéḟġḣíjḳĺṁńöṗqŕśṫûṿẁẍÿźÀḂĊḊÉḞĠḢÍJḲĹṀŃÖṖQŔŚṪÛṾẀẌŸŹ",
    )

    def __init__(
        self,
        *args: Any,
        mode: str = "both",
        timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
        **kwargs: Any,
    ) -> None:
        super().__init__(timeout_seconds=timeout_seconds)
        self.mode = mode  # 'expand', 'accent', or 'both'

    def _apply_accents(self, text: str) -> str:
        return text.translate(self.ACCENT_MAP)

    def _apply_expansion(self, text: str) -> str:
        return f"[!!! {text} !!!]"

    def _pseudo_transform(self, text: str) -> str:
        if not text or not text.strip():
            return text
        result = text
        if self.mode in ("accent", "both"):
            result = self._apply_accents(result)
        if self.mode in ("expand", "both"):
            result = self._apply_expansion(result)
        return result

    async def translate_single(self, request: TranslationRequest | Dict[str, Any]) -> TranslationResult:
        if isinstance(request, dict):
            orig_text = request.get("text", "")
            meta = request.get("metadata", {})
            src_lang = request.get("source_lang") or meta.get("source_lang", "auto")
            tgt_lang = request.get("target_lang") or meta.get("target_lang", "en")
        else:
            orig_text = request.text
            meta = request.metadata if isinstance(request.metadata, dict) else {}
            src_lang = request.source_lang
            tgt_lang = request.target_lang

        if not orig_text:
            return TranslationResult(
                original_text=orig_text,
                translated_text=orig_text,
                source_lang=src_lang,
                target_lang=tgt_lang,
                engine=TranslationEngine.PSEUDO,
                success=True,
                metadata=meta,
            )

        protected_text, placeholders = protect_rpgm_syntax(orig_text)
        parts = re.split(r'(\u27e6RLPH[A-F0-9]{6}_\d+\u27e7|__PH_\d+__|<ph\b[^>]*>.*?</ph>)', protected_text)
        new_parts: List[str] = []
        for part in parts:
            if not part:
                continue
            if part.startswith('\u27e6RLPH') or part.startswith('__PH_') or part.startswith('<ph'):
                new_parts.append(part)
            else:
                new_parts.append(self._pseudo_transform(part))

        pseudo_text = "".join(new_parts)
        final_text = restore_rpgm_syntax(pseudo_text, placeholders, orig_text)

        return TranslationResult(
            original_text=orig_text,
            translated_text=final_text,
            source_lang=src_lang,
            target_lang=tgt_lang,
            engine=TranslationEngine.PSEUDO,
            success=True,
            metadata={**meta, "pseudo_mode": self.mode},
        )

    async def translate_batch(
        self,
        requests: Sequence[TranslationRequest | Dict[str, Any]],
        progress_callback: Optional[Any] = None,
    ) -> List[TranslationResult]:
        results: List[TranslationResult] = []
        for r in requests:
            res = await self.translate_single(r)
            results.append(res)
            self.notify_progress(progress_callback, 1)
        return results

    def get_supported_languages(self) -> Dict[str, str]:
        return {
            "pseudo": "Pseudo-Localization (Test)",
            "expand": "Expansion Test [!!! !!!]",
            "accent": "Accent Test (àccénts)",
        }


class DeepLTranslator(BaseTranslator):
    """DeepL translation service adapter with XML placeholder protection and formality support."""

    base_url_paid = "https://api.deepl.com/v2/translate"
    base_url_free = "https://api-free.deepl.com/v2/translate"

    MAX_RETRIES = 3
    RETRY_DELAYS = [1.0, 2.0, 4.0]

    FORMALITY_OPTIONS = {
        "default": None,
        "formal": "more",
        "informal": "less",
    }

    FORMALITY_LANGUAGES = {
        "de", "fr", "it", "es", "nl", "pl", "pt", "ru", "ja", "tr",
    }

    def __init__(
        self,
        api_key: str = "",
        proxy_manager: Any = None,
        config_manager: Any = None,
        formality: str = "default",
        timeout_seconds: int = 45,
        **kwargs: Any,
    ) -> None:
        super().__init__(timeout_seconds=timeout_seconds)
        self.api_key = api_key.strip()
        self.proxy_manager = proxy_manager
        self.config_manager = config_manager
        self.formality = formality
        self._engine = TranslationEngine.DEEPL

    def _map_lang(self, lang: str, is_target: bool = True) -> str:
        if not lang:
            return "EN-US" if is_target else "EN"
        l = lang.lower().strip()
        if is_target:
            if l == "en":
                return "EN-US"
            if l == "pt":
                return "PT-PT"
            if l in ("zh", "zh-cn", "zh-tw"):
                return "ZH"
            return l.upper()
        if l == "en":
            return "EN"
        if l == "ja":
            return "JA"
        if l == "ko":
            return "KO"
        if l in ("zh", "zh-cn", "zh-tw"):
            return "ZH"
        return l.upper()

    @staticmethod
    def _clean_deepl_rpgm_codes(text: str) -> str:
        """Fix whitespace that DeepL may insert inside RPG Maker escape sequences."""
        if not text:
            return text
        text = re.sub(
            r'\\\s*([cCiIpPfFwWvVnNoOaAhHxXyY]|fs|fn|oc|ow|hc|ac|px|py|wc|tt|bg)\s*\[\s*([^\[\]]+?)\s*\]',
            r'\\\1[\2]',
            text,
        )
        text = re.sub(r'\\\s*([Nn][Cc]?)\s*<\s*([^>]+?)\s*>', r'\\\1<\2>', text)
        text = re.sub(r'\\\s*([{}<>.!gG$|\^;])', r'\\\1', text)
        text = re.sub(r'<\s*(/?)\s*([a-zA-Z][a-zA-Z0-9_\s:-]*?)\s*>', r'<\1\2>', text)
        return text

    async def translate_single(self, request: TranslationRequest | Dict[str, Any]) -> TranslationResult:
        res = await self.translate_batch([request])
        return res[0] if res else TranslationResult(
            original_text="", translated_text="", source_lang="auto", target_lang="en",
            engine=TranslationEngine.DEEPL, success=False, error="Empty batch response",
        )

    MAX_TEXTS_PER_REQUEST = 50
    MAX_REQUEST_BYTES = 100 * 1024  # DeepL rejects bodies above 128 KiB

    async def translate_batch(
        self,
        requests: Sequence[TranslationRequest | Dict[str, Any]],
        progress_callback: Optional[Any] = None,
    ) -> List[TranslationResult]:
        """Send requests in chunks that respect DeepL's 50-text / 128 KiB limits."""
        if not requests:
            return []
        chunks = chunk_requests(requests, self.MAX_TEXTS_PER_REQUEST, self.MAX_REQUEST_BYTES)
        semaphore = asyncio.Semaphore(4)

        async def run(chunk: List[Any]) -> List[TranslationResult]:
            async with semaphore:
                return await self._translate_chunk(chunk, progress_callback)

        parts = await asyncio.gather(*(run(chunk) for chunk in chunks))
        return [res for part in parts for res in part]

    @staticmethod
    def _escape_xml(text: str) -> str:
        return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    @staticmethod
    def _unescape_xml(text: str) -> str:
        return text.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'").replace("&amp;", "&")

    async def _translate_chunk(
        self,
        requests: Sequence[TranslationRequest | Dict[str, Any]],
        progress_callback: Optional[Any] = None,
    ) -> List[TranslationResult]:
        if not requests:
            return []

        if not self.api_key:
            fail_results: List[TranslationResult] = []
            for r in requests:
                orig = r.get("text", "") if isinstance(r, dict) else r.text
                meta = r.get("metadata", {}) if isinstance(r, dict) else (r.metadata or {})
                sl = r.get("source_lang", "auto") if isinstance(r, dict) else r.source_lang
                tl = r.get("target_lang", "en") if isinstance(r, dict) else r.target_lang
                fail_results.append(
                    TranslationResult(
                        original_text=orig,
                        translated_text="",
                        source_lang=sl,
                        target_lang=tl,
                        engine=TranslationEngine.DEEPL,
                        success=False,
                        error="DeepL API key required",
                        metadata=meta,
                    )
                )
            self.notify_progress(progress_callback, len(fail_results))
            return fail_results

        source_texts: List[str] = []
        meta_list: List[Dict[str, Any]] = []
        sl_list: List[str] = []
        tl_list: List[str] = []

        for r in requests:
            if isinstance(r, dict):
                st = r.get("text", "")
                m = r.get("metadata", {})
                sl = r.get("source_lang") or m.get("source_lang", "auto")
                tl = r.get("target_lang") or m.get("target_lang", "en")
            else:
                st = r.text
                m = r.metadata if isinstance(r.metadata, dict) else {}
                sl = r.source_lang
                tl = r.target_lang
            source_texts.append(st)
            meta_list.append(m)
            sl_list.append(sl)
            tl_list.append(tl)

        target_lang = self._map_lang(tl_list[0], is_target=True)
        source_lang = self._map_lang(sl_list[0], is_target=False) if sl_list[0] and sl_list[0] != "auto" else None

        xml_protected_texts: List[str] = []
        all_placeholders: List[Dict[str, str]] = []

        for st in source_texts:
            p_text, p_holders = protect_rpgm_syntax(st)
            temp_text = self._escape_xml(p_text)
            for idx, ph in enumerate(p_holders.keys()):
                xml_tag = f'<x i="{idx}"/>'
                temp_text = temp_text.replace(ph, xml_tag)
            xml_protected_texts.append(temp_text)
            all_placeholders.append(p_holders)

        headers = {
            "Authorization": f"DeepL-Auth-Key {self.api_key}",
            "User-Agent": f"RPGMLocalizer/{_APP_VERSION}",
        }

        data: Dict[str, Any] = {
            "target_lang": target_lang,
            "text": xml_protected_texts,
            "tag_handling": "xml",
            "ignore_tags": "x",
        }
        if source_lang:
            data["source_lang"] = source_lang

        formality_val = self.FORMALITY_OPTIONS.get(self.formality)
        if formality_val and target_lang.lower()[:2] in self.FORMALITY_LANGUAGES:
            data["formality"] = formality_val

        base_url = (
            self.base_url_free
            if ":fx" in self.api_key or self.api_key.startswith("free:")
            else self.base_url_paid
        )

        last_error = ""
        is_quota = False

        for attempt in range(self.MAX_RETRIES):
            try:
                session = await self._get_session()
                async with session.post(
                    base_url,
                    data=data,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=self.timeout_seconds),
                ) as resp:
                    if resp.status != 200:
                        try:
                            err_data = await resp.json()
                            msg = err_data.get("message", f"HTTP {resp.status}")
                        except Exception:
                            msg = await resp.text()
                        is_quota = resp.status == 456
                        last_error = f"HTTP {resp.status}: {msg[:100]}"
                        if is_quota:
                            self.logger.error("DeepL API quota exceeded (HTTP 456)")
                            break
                        if attempt < self.MAX_RETRIES - 1:
                            await asyncio.sleep(self.RETRY_DELAYS[attempt])
                            continue
                        break

                    payload = await resp.json(content_type=None)
                    translations = payload.get("translations", [])
                    results: List[TranslationResult] = []

                    for i, orig_text in enumerate(source_texts):
                        if i < len(translations):
                            trans_val = translations[i].get("text", "")
                            for j, ph in enumerate(all_placeholders[i].keys()):
                                trans_val = trans_val.replace(f'<x i="{j}"/>', ph)
                                trans_val = re.sub(rf'<x\s+i\s*=\s*"{j}"\s*/>', ph, trans_val, flags=re.IGNORECASE)
                            trans_val = self._unescape_xml(trans_val)

                            final_text = restore_rpgm_syntax(trans_val, all_placeholders[i], orig_text)
                            final_text = self._clean_deepl_rpgm_codes(final_text)

                            results.append(
                                TranslationResult(
                                    original_text=orig_text,
                                    translated_text=final_text,
                                    source_lang=sl_list[i],
                                    target_lang=tl_list[i],
                                    engine=TranslationEngine.DEEPL,
                                    success=True,
                                    metadata=meta_list[i],
                                )
                            )
                        else:
                            results.append(
                                TranslationResult(
                                    original_text=orig_text,
                                    translated_text=orig_text,
                                    source_lang=sl_list[i],
                                    target_lang=tl_list[i],
                                    engine=TranslationEngine.DEEPL,
                                    success=False,
                                    error="Missing item in DeepL response",
                                    metadata=meta_list[i],
                                )
                            )

                    self.notify_progress(progress_callback, len(results))
                    return results

            except Exception as e:
                last_error = str(e)
                if attempt < self.MAX_RETRIES - 1:
                    await asyncio.sleep(self.RETRY_DELAYS[attempt])
                    continue

        fail_res = [
            TranslationResult(
                original_text=source_texts[i],
                translated_text="",
                source_lang=sl_list[i],
                target_lang=tl_list[i],
                engine=TranslationEngine.DEEPL,
                success=False,
                error=last_error or "DeepL request failed",
                quota_exceeded=is_quota,
                metadata=meta_list[i],
            )
            for i in range(len(source_texts))
        ]
        self.notify_progress(progress_callback, len(fail_res))
        return fail_res

    def get_supported_languages(self) -> Dict[str, str]:
        return {
            "bg": "Bulgarian", "cs": "Czech", "da": "Danish", "de": "German",
            "el": "Greek", "en": "English", "es": "Spanish", "et": "Estonian",
            "fi": "Finnish", "fr": "French", "hu": "Hungarian", "id": "Indonesian",
            "it": "Italian", "ja": "Japanese", "ko": "Korean", "lt": "Lithuanian",
            "lv": "Latvian", "nb": "Norwegian", "nl": "Dutch", "pl": "Polish",
            "pt": "Portuguese", "ro": "Romanian", "ru": "Russian", "sk": "Slovak",
            "sl": "Slovenian", "sv": "Swedish", "tr": "Turkish", "uk": "Ukrainian",
            "zh": "Chinese",
        }


class LibreTranslateTranslator(BaseTranslator):
    """Local or public LibreTranslate API translator with rate-limit and placeholder shielding."""

    MAX_RETRIES = 3
    RETRY_DELAYS = [2.0, 4.0, 8.0]

    def __init__(
        self,
        base_url: str = "http://localhost:5000",
        api_key: str = "",
        proxy_manager: Any = None,
        config_manager: Any = None,
        timeout_seconds: int = 45,
        **kwargs: Any,
    ) -> None:
        super().__init__(timeout_seconds=timeout_seconds)
        clean_url = base_url.strip().rstrip("/")
        if clean_url and not (clean_url.startswith("http://") or clean_url.startswith("https://")):
            clean_url = f"http://{clean_url}"
        self.base_url = clean_url
        self.api_key = api_key.strip()
        self.proxy_manager = proxy_manager
        self.config_manager = config_manager
        self.is_local = "localhost" in self.base_url or "127.0.0.1" in self.base_url
        self._engine = TranslationEngine.LIBRETRANSLATE

    @staticmethod
    def _get_lang_code(raw: str) -> str:
        raw = raw.lower().strip()
        if raw == "auto":
            return "auto"
        if "-" in raw or len(raw) <= 3:
            return raw
        return raw[:2]

    async def translate_single(self, request: TranslationRequest | Dict[str, Any]) -> TranslationResult:
        res = await self.translate_batch([request])
        return res[0] if res else TranslationResult(
            original_text="", translated_text="", source_lang="auto", target_lang="en",
            engine=TranslationEngine.LIBRETRANSLATE, success=False, error="Batch failed",
        )

    MAX_TEXTS_PER_REQUEST = 50
    MAX_REQUEST_BYTES = 100 * 1024

    async def translate_batch(
        self,
        requests: Sequence[TranslationRequest | Dict[str, Any]],
        progress_callback: Optional[Any] = None,
    ) -> List[TranslationResult]:
        """Send requests in bounded chunks so public instances do not reject oversized bodies."""
        if not requests:
            return []
        chunks = chunk_requests(requests, self.MAX_TEXTS_PER_REQUEST, self.MAX_REQUEST_BYTES)
        semaphore = asyncio.Semaphore(2)

        async def run(chunk: List[Any]) -> List[TranslationResult]:
            async with semaphore:
                return await self._translate_chunk(chunk, progress_callback)

        parts = await asyncio.gather(*(run(chunk) for chunk in chunks))
        return [res for part in parts for res in part]

    async def _translate_chunk(
        self,
        requests: Sequence[TranslationRequest | Dict[str, Any]],
        progress_callback: Optional[Any] = None,
    ) -> List[TranslationResult]:
        if not requests:
            return []

        source_texts: List[str] = []
        meta_list: List[Dict[str, Any]] = []
        sl_list: List[str] = []
        tl_list: List[str] = []

        for r in requests:
            if isinstance(r, dict):
                st = r.get("text", "")
                m = r.get("metadata", {})
                sl = r.get("source_lang") or m.get("source_lang", "auto")
                tl = r.get("target_lang") or m.get("target_lang", "en")
            else:
                st = r.text
                m = r.metadata if isinstance(r.metadata, dict) else {}
                sl = r.source_lang
                tl = r.target_lang
            source_texts.append(st)
            meta_list.append(m)
            sl_list.append(sl)
            tl_list.append(tl)

        src_lang = self._get_lang_code(sl_list[0])
        tgt_lang = self._get_lang_code(tl_list[0])

        texts_to_translate: List[str] = []
        all_placeholders: List[Dict[str, str]] = []

        for st in source_texts:
            p_text, p_holders = protect_rpgm_syntax(st)
            html_text = (
                p_text.replace("&", "&amp;")
                .replace("<", "&lt;")
                .replace(">", "&gt;")
            )
            for ph in sorted(p_holders.keys(), key=len, reverse=True):
                html_text = html_text.replace(ph, f'<span translate="no">{ph}</span>')
            texts_to_translate.append(html_text)
            all_placeholders.append(p_holders)

        payload: Dict[str, Any] = {
            "q": texts_to_translate,
            "source": src_lang,
            "target": tgt_lang,
            "format": "html",
        }
        if self.api_key:
            payload["api_key"] = self.api_key

        url = f"{self.base_url}/translate"
        last_error = ""
        is_quota = False

        headers = {
            "Content-Type": "application/json",
            "User-Agent": random.choice(USER_AGENTS) if not self.is_local else f"RPGMLocalizer/{_APP_VERSION}",
        }

        for attempt in range(self.MAX_RETRIES):
            try:
                session = await self._get_session()
                async with session.post(
                    url,
                    json=payload,
                    headers=headers,
                    timeout=aiohttp.ClientTimeout(total=self.timeout_seconds),
                ) as resp:
                    if resp.status != 200:
                        try:
                            err_data = await resp.json()
                            msg = err_data.get("error", f"HTTP {resp.status}")
                        except Exception:
                            msg = await resp.text()

                        if resp.status == 429:
                            last_error = "Rate Limit Exceeded (429)"
                            is_quota = True
                            if attempt < self.MAX_RETRIES - 1:
                                await asyncio.sleep(self.RETRY_DELAYS[attempt])
                                continue
                            break
                        elif resp.status in (401, 403):
                            last_error = f"API Error ({resp.status}): {msg[:100]}"
                            break
                        else:
                            last_error = f"HTTP {resp.status}: {msg[:100]}"
                            if attempt < self.MAX_RETRIES - 1:
                                await asyncio.sleep(self.RETRY_DELAYS[attempt])
                                continue
                            break

                    resp_data = await resp.json(content_type=None)
                    translated_list = resp_data.get("translatedText", [])
                    if isinstance(translated_list, str):
                        translated_list = [translated_list]

                    results: List[TranslationResult] = []
                    for i, orig_text in enumerate(source_texts):
                        if i < len(translated_list):
                            raw_tr = translated_list[i]
                            raw_tr = re.sub(r'<span[^>]*translate=["\']no["\'][^>]*>(.*?)</span>', r'\1', raw_tr, flags=re.IGNORECASE | re.DOTALL)
                            raw_tr = (
                                raw_tr.replace("&amp;", "&")
                                .replace("&lt;", "<")
                                .replace("&gt;", ">")
                                .replace("&quot;", '"')
                                .replace("&#39;", "'")
                            )
                            final_text = restore_rpgm_syntax(raw_tr.strip(), all_placeholders[i], orig_text)
                            results.append(
                                TranslationResult(
                                    original_text=orig_text,
                                    translated_text=final_text,
                                    source_lang=sl_list[i],
                                    target_lang=tl_list[i],
                                    engine=TranslationEngine.LIBRETRANSLATE,
                                    success=True,
                                    metadata=meta_list[i],
                                )
                            )
                        else:
                            results.append(
                                TranslationResult(
                                    original_text=orig_text,
                                    translated_text=orig_text,
                                    source_lang=sl_list[i],
                                    target_lang=tl_list[i],
                                    engine=TranslationEngine.LIBRETRANSLATE,
                                    success=False,
                                    error="Missing item in LibreTranslate response",
                                    metadata=meta_list[i],
                                )
                            )

                    self.notify_progress(progress_callback, len(results))
                    return results

            except Exception as e:
                last_error = str(e)
                if attempt < self.MAX_RETRIES - 1:
                    await asyncio.sleep(self.RETRY_DELAYS[attempt])
                    continue

        fail_res = [
            TranslationResult(
                original_text=source_texts[i],
                translated_text="",
                source_lang=sl_list[i],
                target_lang=tl_list[i],
                engine=TranslationEngine.LIBRETRANSLATE,
                success=False,
                error=last_error or "LibreTranslate request failed",
                quota_exceeded=is_quota,
                metadata=meta_list[i],
            )
            for i in range(len(source_texts))
        ]
        self.notify_progress(progress_callback, len(fail_res))
        return fail_res

    def get_supported_languages(self) -> Dict[str, str]:
        return {
            "en": "English", "ar": "Arabic", "az": "Azerbaijani", "bg": "Bulgarian",
            "bn": "Bengali", "ca": "Catalan", "cs": "Czech", "da": "Danish",
            "de": "German", "el": "Greek", "eo": "Esperanto", "es": "Spanish",
            "et": "Estonian", "fa": "Persian", "fi": "Finnish", "fr": "French",
            "ga": "Irish", "he": "Hebrew", "hi": "Hindi", "hu": "Hungarian",
            "id": "Indonesian", "it": "Italian", "ja": "Japanese", "ko": "Korean",
            "lt": "Lithuanian", "lv": "Latvian", "ms": "Malay", "nb": "Norwegian Bokmål",
            "nl": "Dutch", "pl": "Polish", "pt": "Portuguese", "ro": "Romanian",
            "ru": "Russian", "sk": "Slovak", "sl": "Slovenian", "sq": "Albanian",
            "sr": "Serbian", "sv": "Swedish", "th": "Thai", "tl": "Filipino",
            "tr": "Turkish", "uk": "Ukrainian", "ur": "Urdu", "vi": "Vietnamese",
            "zh": "Chinese",
        }

