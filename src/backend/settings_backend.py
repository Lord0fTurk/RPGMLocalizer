import json
import logging
from typing import Any, Dict, List
from PyQt6.QtCore import QObject, QUrl, pyqtProperty, pyqtSignal, pyqtSlot
from PyQt6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from src.utils.settings_store import SettingsStore

THEME_MODES: tuple[str, ...] = ("obsidian", "daylight")
ACCENT_PRESETS: tuple[str, ...] = ("cyan_teal", "emerald", "indigo", "amber")
DEFAULT_THEME_MODE = "obsidian"
DEFAULT_ACCENT_PRESET = "cyan_teal"


class SettingsBackend(QObject):
    """QObject backend bridge for managing application settings in QML."""

    settingsChanged = pyqtSignal()
    hyMt2ModelsChanged = pyqtSignal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.logger = logging.getLogger(self.__class__.__name__)
        self.store = SettingsStore()
        self._data: Dict[str, Any] = {
            "target_lang": "tr",
            "source_lang": "auto",
            "engine": "google",
            "translate_notes": False,
            "translate_comments": False,
            "translate_plugins_js": False,
            "plugin_js_ui_extraction": True,
            "mv_mz_patch_mode": True,
            "visustella_wordwrap": False,
            "auto_wordwrap": True,
            "wordwrap_limit_standard": 50,
            "wordwrap_limit_portrait": 38,
            "font_use_noto": True,
            "font_path": "",
            "backup_enabled": True,
            "use_cache": True,
            "glossary_path": "",
            "use_glossary": False,
            "export_path": "",
            "export_only": False,
            "export_distinct": False,
            "import_path": "",
            "regex_blacklist": "",
            "batch_size": 15,
            "concurrent_requests": 8,
            "progress_throttle_ms": 250,
            "use_multi_endpoint": True,
            "enable_lingva_fallback": True,
            "request_delay_ms": 0,
            "request_timeout": 45,
            "max_retries": 3,
            "openai_api_key": "",
            "openai_model": "gpt-4o-mini",
            "openai_base_url": "https://api.openai.com/v1",
            "deepseek_api_key": "",
            "deepseek_model": "deepseek-chat",
            "deepseek_base_url": "https://api.deepseek.com/v1",
            "openrouter_api_key": "",
            "openrouter_model": "",
            "nvidia_api_key": "",
            "nvidia_model": "",
            "gemini_api_key": "",
            "gemini_model": "gemini-2.5-flash",
            "gemini_safety_settings": "BLOCK_NONE",
            "local_llm_url": "http://localhost:11434/v1",
            "local_llm_model": "llama3",
            "hy_mt2_url": "http://127.0.0.1:1234/v1",
            "hy_mt2_model": "",
            "hy_mt2_workers": 2,
            "hy_mt2_style": "",
            "deepl_api_key": "",
            "libretranslate_url": "http://localhost:5000",
            "libretranslate_api_key": "",
            "project_path": "",
            "ui_language": "",
            "theme_mode": DEFAULT_THEME_MODE,
            "accent_preset": DEFAULT_ACCENT_PRESET,
        }
        self._hy_mt2_models: list[str] = []
        self._hy_mt2_model_status = ""
        self._hy_mt2_network = QNetworkAccessManager(self)
        self.load()

    @pyqtSlot()
    def load(self) -> None:
        """Load settings from storage."""
        loaded = self.store.load()
        if loaded:
            for k, v in loaded.items():
                if k == "regex_blacklist" and isinstance(v, list):
                    self._data[k] = "\n".join(v)
                else:
                    self._data[k] = v
        self.settingsChanged.emit()

    @pyqtSlot()
    def save(self) -> None:
        """Save current settings to storage."""
        save_dict = self._data.copy()
        raw_regex = self._data.get("regex_blacklist", "")
        if isinstance(raw_regex, str):
            save_dict["regex_blacklist"] = [line.strip() for line in raw_regex.split("\n") if line.strip()]
        self.store.save(save_dict)

    def get_dict(self) -> Dict[str, Any]:
        """Return raw dictionary for translation pipeline consumption."""
        d = self._data.copy()
        raw_regex = self._data.get("regex_blacklist", "")
        if isinstance(raw_regex, str):
            d["regex_blacklist"] = [line.strip() for line in raw_regex.split("\n") if line.strip()]
        return d

    # --- Property Getters & Setters ---

    def _get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def _set(self, key: str, val: Any) -> None:
        if self._data.get(key) != val:
            self._data[key] = val
            self.save()
            self.settingsChanged.emit()

    @pyqtProperty(str, notify=settingsChanged)
    def targetLang(self) -> str:
        return str(self._get("target_lang", "tr"))

    @targetLang.setter
    def targetLang(self, val: str) -> None:
        self._set("target_lang", val)

    @pyqtProperty(str, notify=settingsChanged)
    def sourceLang(self) -> str:
        return str(self._get("source_lang", "auto"))

    @sourceLang.setter
    def sourceLang(self, val: str) -> None:
        self._set("source_lang", val)

    @pyqtProperty(str, notify=settingsChanged)
    def engine(self) -> str:
        return str(self._get("engine", "google"))

    @engine.setter
    def engine(self, val: str) -> None:
        self._set("engine", val)

    @pyqtProperty(str, notify=settingsChanged)
    def uiLanguage(self) -> str:
        return str(self._get("ui_language", "en"))

    @uiLanguage.setter
    def uiLanguage(self, val: str) -> None:
        self._set("ui_language", val)

    @pyqtProperty(str, notify=settingsChanged)
    def themeMode(self) -> str:
        """Active theme id: 'obsidian' (dark) or 'daylight' (light). Unknown values fall back to dark."""
        mode = str(self._get("theme_mode", DEFAULT_THEME_MODE))
        return mode if mode in THEME_MODES else DEFAULT_THEME_MODE

    @themeMode.setter
    def themeMode(self, val: str) -> None:
        if val in THEME_MODES:
            self._set("theme_mode", val)

    @pyqtProperty(str, notify=settingsChanged)
    def accentPreset(self) -> str:
        """Active accent preset id; unknown values fall back to the default."""
        preset = str(self._get("accent_preset", DEFAULT_ACCENT_PRESET))
        return preset if preset in ACCENT_PRESETS else DEFAULT_ACCENT_PRESET

    @accentPreset.setter
    def accentPreset(self, val: str) -> None:
        if val in ACCENT_PRESETS:
            self._set("accent_preset", val)

    @pyqtProperty(bool, notify=settingsChanged)
    def translateNotes(self) -> bool:
        return bool(self._get("translate_notes", False))

    @translateNotes.setter
    def translateNotes(self, val: bool) -> None:
        self._set("translate_notes", val)

    @pyqtProperty(bool, notify=settingsChanged)
    def translateComments(self) -> bool:
        return bool(self._get("translate_comments", False))

    @translateComments.setter
    def translateComments(self, val: bool) -> None:
        self._set("translate_comments", val)

    @pyqtProperty(bool, notify=settingsChanged)
    def translatePluginsJs(self) -> bool:
        return bool(self._get("translate_plugins_js", False))

    @translatePluginsJs.setter
    def translatePluginsJs(self, val: bool) -> None:
        self._set("translate_plugins_js", val)

    @pyqtProperty(bool, notify=settingsChanged)
    def pluginJsUiExtraction(self) -> bool:
        return bool(self._get("plugin_js_ui_extraction", True))

    @pluginJsUiExtraction.setter
    def pluginJsUiExtraction(self, val: bool) -> None:
        self._set("plugin_js_ui_extraction", val)

    @pyqtProperty(bool, notify=settingsChanged)
    def mvMzPatchMode(self) -> bool:
        return bool(self._get("mv_mz_patch_mode", True))

    @mvMzPatchMode.setter
    def mvMzPatchMode(self, val: bool) -> None:
        self._set("mv_mz_patch_mode", val)

    @pyqtProperty(bool, notify=settingsChanged)
    def visuStellaWordwrap(self) -> bool:
        return bool(self._get("visustella_wordwrap", False))

    @visuStellaWordwrap.setter
    def visuStellaWordwrap(self, val: bool) -> None:
        self._set("visustella_wordwrap", val)

    @pyqtProperty(bool, notify=settingsChanged)
    def autoWordwrap(self) -> bool:
        return bool(self._get("auto_wordwrap", True))

    @autoWordwrap.setter
    def autoWordwrap(self, val: bool) -> None:
        self._set("auto_wordwrap", val)

    @pyqtProperty(int, notify=settingsChanged)
    def wordwrapLimitStandard(self) -> int:
        return int(self._get("wordwrap_limit_standard", 50))

    @wordwrapLimitStandard.setter
    def wordwrapLimitStandard(self, val: int) -> None:
        self._set("wordwrap_limit_standard", val)

    @pyqtProperty(int, notify=settingsChanged)
    def wordwrapLimitPortrait(self) -> int:
        return int(self._get("wordwrap_limit_portrait", 38))

    @wordwrapLimitPortrait.setter
    def wordwrapLimitPortrait(self, val: int) -> None:
        self._set("wordwrap_limit_portrait", val)

    @pyqtProperty(bool, notify=settingsChanged)
    def fontUseNoto(self) -> bool:
        return bool(self._get("font_use_noto", True))

    @fontUseNoto.setter
    def fontUseNoto(self, val: bool) -> None:
        self._set("font_use_noto", val)

    @pyqtProperty(str, notify=settingsChanged)
    def fontPath(self) -> str:
        return str(self._get("font_path", ""))

    @fontPath.setter
    def fontPath(self, val: str) -> None:
        self._set("font_path", val)

    @pyqtProperty(bool, notify=settingsChanged)
    def backupEnabled(self) -> bool:
        return bool(self._get("backup_enabled", True))

    @backupEnabled.setter
    def backupEnabled(self, val: bool) -> None:
        self._set("backup_enabled", val)

    @pyqtProperty(bool, notify=settingsChanged)
    def useCache(self) -> bool:
        return bool(self._get("use_cache", True))

    @useCache.setter
    def useCache(self, val: bool) -> None:
        self._set("use_cache", val)

    @pyqtProperty(str, notify=settingsChanged)
    def glossaryPath(self) -> str:
        return str(self._get("glossary_path", ""))

    @glossaryPath.setter
    def glossaryPath(self, val: str) -> None:
        self._set("glossary_path", val)

    @pyqtProperty(bool, notify=settingsChanged)
    def useGlossary(self) -> bool:
        return bool(self._get("use_glossary", False))

    @useGlossary.setter
    def useGlossary(self, val: bool) -> None:
        self._set("use_glossary", val)

    @pyqtProperty(str, notify=settingsChanged)
    def exportPath(self) -> str:
        return str(self._get("export_path", ""))

    @exportPath.setter
    def exportPath(self, val: str) -> None:
        self._set("export_path", val)

    @pyqtProperty(bool, notify=settingsChanged)
    def exportOnly(self) -> bool:
        return bool(self._get("export_only", True))

    @exportOnly.setter
    def exportOnly(self, val: bool) -> None:
        self._set("export_only", val)

    @pyqtProperty(bool, notify=settingsChanged)
    def exportDistinct(self) -> bool:
        return bool(self._get("export_distinct", False))

    @exportDistinct.setter
    def exportDistinct(self, val: bool) -> None:
        self._set("export_distinct", val)

    @pyqtProperty(str, notify=settingsChanged)
    def importPath(self) -> str:
        return str(self._get("import_path", ""))

    @importPath.setter
    def importPath(self, val: str) -> None:
        self._set("import_path", val)

    @pyqtProperty(str, notify=settingsChanged)
    def regexBlacklist(self) -> str:
        return str(self._get("regex_blacklist", ""))

    @regexBlacklist.setter
    def regexBlacklist(self, val: str) -> None:
        self._set("regex_blacklist", val)

    @pyqtProperty(int, notify=settingsChanged)
    def batchSize(self) -> int:
        return int(self._get("batch_size", 15))

    @batchSize.setter
    def batchSize(self, val: int) -> None:
        self._set("batch_size", max(1, min(100, int(val))))

    @pyqtProperty(int, notify=settingsChanged)
    def concurrentRequests(self) -> int:
        return int(self._get("concurrent_requests", 8))

    @concurrentRequests.setter
    def concurrentRequests(self, val: int) -> None:
        self._set("concurrent_requests", val)

    @pyqtProperty(int, notify=settingsChanged)
    def progressThrottleMs(self) -> int:
        return int(self._get("progress_throttle_ms", 250))

    @progressThrottleMs.setter
    def progressThrottleMs(self, val: int) -> None:
        self._set("progress_throttle_ms", val)

    @pyqtProperty(bool, notify=settingsChanged)
    def useMultiEndpoint(self) -> bool:
        return bool(self._get("use_multi_endpoint", True))

    @useMultiEndpoint.setter
    def useMultiEndpoint(self, val: bool) -> None:
        self._set("use_multi_endpoint", val)

    @pyqtProperty(bool, notify=settingsChanged)
    def enableLingvaFallback(self) -> bool:
        return bool(self._get("enable_lingva_fallback", True))

    @enableLingvaFallback.setter
    def enableLingvaFallback(self, val: bool) -> None:
        self._set("enable_lingva_fallback", val)

    @pyqtProperty(int, notify=settingsChanged)
    def requestDelayMs(self) -> int:
        return int(self._get("request_delay_ms", 0))

    @requestDelayMs.setter
    def requestDelayMs(self, val: int) -> None:
        self._set("request_delay_ms", val)

    @pyqtProperty(int, notify=settingsChanged)
    def requestTimeout(self) -> int:
        return int(self._get("request_timeout", 45))

    @requestTimeout.setter
    def requestTimeout(self, val: int) -> None:
        self._set("request_timeout", val)

    @pyqtProperty(int, notify=settingsChanged)
    def maxRetries(self) -> int:
        return int(self._get("max_retries", 3))

    @maxRetries.setter
    def maxRetries(self, val: int) -> None:
        self._set("max_retries", val)

    # --- AI & Engine Specific Settings Properties ---

    @pyqtProperty(str, notify=settingsChanged)
    def openaiApiKey(self) -> str:
        return str(self._get("openai_api_key", ""))

    @openaiApiKey.setter
    def openaiApiKey(self, val: str) -> None:
        self._set("openai_api_key", val)

    @pyqtProperty(str, notify=settingsChanged)
    def openaiModel(self) -> str:
        return str(self._get("openai_model", "gpt-4o-mini"))

    @openaiModel.setter
    def openaiModel(self, val: str) -> None:
        self._set("openai_model", val)

    @pyqtProperty(str, notify=settingsChanged)
    def openaiBaseUrl(self) -> str:
        return str(self._get("openai_base_url", "https://api.openai.com/v1"))

    @openaiBaseUrl.setter
    def openaiBaseUrl(self, val: str) -> None:
        self._set("openai_base_url", val)

    @pyqtProperty(str, notify=settingsChanged)
    def geminiApiKey(self) -> str:
        return str(self._get("gemini_api_key", ""))

    @geminiApiKey.setter
    def geminiApiKey(self, val: str) -> None:
        self._set("gemini_api_key", val)

    @pyqtProperty(str, notify=settingsChanged)
    def geminiModel(self) -> str:
        return str(self._get("gemini_model", "gemini-2.5-flash"))

    @geminiModel.setter
    def geminiModel(self, val: str) -> None:
        self._set("gemini_model", val)

    @pyqtProperty(str, notify=settingsChanged)
    def geminiSafetySettings(self) -> str:
        return str(self._get("gemini_safety_settings", "BLOCK_NONE"))

    @geminiSafetySettings.setter
    def geminiSafetySettings(self, val: str) -> None:
        self._set("gemini_safety_settings", val)

    @pyqtProperty(str, notify=settingsChanged)
    def localLlmUrl(self) -> str:
        return str(self._get("local_llm_url", "http://localhost:11434/v1"))

    @localLlmUrl.setter
    def localLlmUrl(self, val: str) -> None:
        self._set("local_llm_url", val)

    @pyqtProperty(str, notify=settingsChanged)
    def localLlmModel(self) -> str:
        return str(self._get("local_llm_model", "llama3"))

    @localLlmModel.setter
    def localLlmModel(self, val: str) -> None:
        self._set("local_llm_model", val)

    @pyqtProperty(str, notify=settingsChanged)
    def hyMt2Url(self) -> str:
        return str(self._get("hy_mt2_url", "http://127.0.0.1:1234/v1"))

    @hyMt2Url.setter
    def hyMt2Url(self, val: str) -> None:
        self._set("hy_mt2_url", val)
        self.refreshHyMt2Models()

    @pyqtProperty(str, notify=settingsChanged)
    def hyMt2Model(self) -> str:
        return str(self._get("hy_mt2_model", ""))

    @hyMt2Model.setter
    def hyMt2Model(self, val: str) -> None:
        self._set("hy_mt2_model", val)

    @pyqtProperty(int, notify=settingsChanged)
    def hyMt2Workers(self) -> int:
        return max(1, min(8, int(self._get("hy_mt2_workers", 2))))

    @hyMt2Workers.setter
    def hyMt2Workers(self, val: int) -> None:
        self._set("hy_mt2_workers", max(1, min(8, int(val))))

    @pyqtProperty(str, notify=settingsChanged)
    def hyMt2Style(self) -> str:
        return str(self._get("hy_mt2_style", ""))

    @hyMt2Style.setter
    def hyMt2Style(self, val: str) -> None:
        self._set("hy_mt2_style", val.strip())

    @pyqtProperty(list, notify=hyMt2ModelsChanged)
    def hyMt2Models(self) -> list[str]:
        return self._hy_mt2_models

    @pyqtProperty(str, notify=hyMt2ModelsChanged)
    def hyMt2ModelStatus(self) -> str:
        return self._hy_mt2_model_status

    @pyqtSlot()
    def refreshHyMt2Models(self) -> None:
        """Read model IDs from the configured local OpenAI-compatible server."""
        url = QUrl(self.hyMt2Url.rstrip("/") + "/models")
        if url.scheme() not in ("http", "https") or not url.host():
            self._hy_mt2_models = []
            self._hy_mt2_model_status = "Invalid server URL"
            self.hyMt2ModelsChanged.emit()
            return
        self._hy_mt2_model_status = "Loading models..."
        self.hyMt2ModelsChanged.emit()
        request = QNetworkRequest(url)
        reply = self._hy_mt2_network.get(request)
        reply.finished.connect(lambda: self._on_hy_mt2_models_reply(reply))

    def _on_hy_mt2_models_reply(self, reply: QNetworkReply) -> None:
        if reply.request().url() != QUrl(self.hyMt2Url.rstrip("/") + "/models"):
            reply.deleteLater()
            return
        if reply.error() != QNetworkReply.NetworkError.NoError:
            self._hy_mt2_models = []
            self._hy_mt2_model_status = reply.errorString()
        else:
            try:
                data = json.loads(bytes(reply.readAll()))
                self._hy_mt2_models = [
                    item["id"] for item in data.get("data", [])
                    if isinstance(item, dict) and isinstance(item.get("id"), str)
                ]
                self._hy_mt2_model_status = f"{len(self._hy_mt2_models)} models available"
                if self.hyMt2Model and self.hyMt2Model not in self._hy_mt2_models:
                    self.hyMt2Model = ""
                if len(self._hy_mt2_models) == 1 and not self.hyMt2Model:
                    self.hyMt2Model = self._hy_mt2_models[0]
            except (ValueError, TypeError, AttributeError, KeyError):
                self._hy_mt2_models = []
                self._hy_mt2_model_status = "Invalid model list response"
        reply.deleteLater()
        self.hyMt2ModelsChanged.emit()

    @pyqtProperty(str, notify=settingsChanged)
    def deeplApiKey(self) -> str:
        return str(self._get("deepl_api_key", ""))

    @deeplApiKey.setter
    def deeplApiKey(self, val: str) -> None:
        self._set("deepl_api_key", val)

    @pyqtProperty(str, notify=settingsChanged)
    def libretranslateUrl(self) -> str:
        return str(self._get("libretranslate_url", "http://localhost:5000"))

    @libretranslateUrl.setter
    def libretranslateUrl(self, val: str) -> None:
        self._set("libretranslate_url", val)

    @pyqtProperty(str, notify=settingsChanged)
    def libretranslateApiKey(self) -> str:
        return str(self._get("libretranslate_api_key", ""))

    @libretranslateApiKey.setter
    def libretranslateApiKey(self, val: str) -> None:
        self._set("libretranslate_api_key", val)

    @pyqtProperty(str, notify=settingsChanged)
    def openrouterApiKey(self) -> str:
        return str(self._get("openrouter_api_key", ""))

    @openrouterApiKey.setter
    def openrouterApiKey(self, val: str) -> None:
        self._set("openrouter_api_key", val)

    @pyqtProperty(str, notify=settingsChanged)
    def openrouterModel(self) -> str:
        return str(self._get("openrouter_model", ""))

    @openrouterModel.setter
    def openrouterModel(self, val: str) -> None:
        self._set("openrouter_model", val)

    @pyqtProperty(str, notify=settingsChanged)
    def nvidiaApiKey(self) -> str:
        return str(self._get("nvidia_api_key", ""))

    @nvidiaApiKey.setter
    def nvidiaApiKey(self, val: str) -> None:
        self._set("nvidia_api_key", val)

    @pyqtProperty(str, notify=settingsChanged)
    def nvidiaModel(self) -> str:
        return str(self._get("nvidia_model", ""))

    @nvidiaModel.setter
    def nvidiaModel(self, val: str) -> None:
        self._set("nvidia_model", val)

    @pyqtProperty(str, notify=settingsChanged)
    def deepseekApiKey(self) -> str:
        return str(self._get("deepseek_api_key", ""))

    @deepseekApiKey.setter
    def deepseekApiKey(self, val: str) -> None:
        self._set("deepseek_api_key", val)

    @pyqtProperty(str, notify=settingsChanged)
    def deepseekModel(self) -> str:
        return str(self._get("deepseek_model", "deepseek-chat"))

    @deepseekModel.setter
    def deepseekModel(self, val: str) -> None:
        self._set("deepseek_model", val)

    @pyqtProperty(str, notify=settingsChanged)
    def deepseekBaseUrl(self) -> str:
        return str(self._get("deepseek_base_url", "https://api.deepseek.com/v1"))

    @deepseekBaseUrl.setter
    def deepseekBaseUrl(self, val: str) -> None:
        self._set("deepseek_base_url", val)

    @pyqtProperty(str, notify=settingsChanged)
    def projectPath(self) -> str:
        return str(self._get("project_path", ""))

    @projectPath.setter
    def projectPath(self, val: str) -> None:
        self._set("project_path", val)

