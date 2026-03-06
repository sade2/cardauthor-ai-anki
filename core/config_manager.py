"""
ConfigManager — Typed access to the addon's configuration.

Wraps mw.addonManager.getConfig() / writeConfig() with typed getters,
defaults, and convenience methods. All other modules read config through
this class — never call getConfig() directly.

Note: Anki's addonManager.getConfig() accepts any module __name__ and
strips to the top-level package name internally via addonFromModule(),
so passing __name__ from any submodule works correctly.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# Default configuration values
# ---------------------------------------------------------------------------

DEFAULTS: Dict[str, Any] = {
    # Provider: "hosted" = our cloud API, "local" = OpenAI-compatible local model
    "provider": "hosted",

    # Hosted API
    "api_base_url": "http://localhost:8000",
    "api_key": "",                   # Bearer token; stored locally, never synced
    "api_timeout_seconds": 30,

    # Local model (Ollama / LM Studio / any OpenAI-compatible endpoint)
    "local_base_url": "http://localhost:11434/v1",
    "local_model": "llama3",
    "local_timeout_seconds": 120,    # Local models need more time

    # Development
    "smoke_mode": False,

    # Generation defaults (pre-populate the generator dialog)
    "default_max_cards": 10,
    "default_difficulty": "standard",
    "default_card_types": ["basic", "cloze"],

    # UI state
    "last_used_deck": "",
    "last_used_tab": 0,              # 0=Paste Text, 1=Upload File, 2=URL

    # Saved presets (list of dicts with "name" + generation settings)
    "presets": [],
}


# ---------------------------------------------------------------------------
# ConfigManager
# ---------------------------------------------------------------------------

class ConfigManager:
    """
    Typed wrapper around Anki's addon config system.

    Instantiate at the point of use — it reads from Anki's runtime each
    time, so there is no stale-state issue with long-lived instances.
    """

    # ------------------------------------------------------------------
    # Raw access
    # ------------------------------------------------------------------

    def _raw(self) -> Dict[str, Any]:
        from aqt import mw
        cfg = mw.addonManager.getConfig(__name__)
        return cfg if isinstance(cfg, dict) else {}

    def get(self, key: str, fallback: Any = None) -> Any:
        """Return config value, falling back to DEFAULTS then fallback."""
        raw = self._raw()
        if key in raw:
            return raw[key]
        if key in DEFAULTS:
            return DEFAULTS[key]
        return fallback

    def set(self, key: str, value: Any) -> None:
        from aqt import mw
        cfg = self._raw()
        cfg[key] = value
        mw.addonManager.writeConfig(__name__, cfg)

    def update(self, changes: Dict[str, Any]) -> None:
        from aqt import mw
        cfg = self._raw()
        cfg.update(changes)
        mw.addonManager.writeConfig(__name__, cfg)

    # ------------------------------------------------------------------
    # Provider helpers
    # ------------------------------------------------------------------

    def provider(self) -> str:
        return str(self.get("provider", "hosted"))

    def is_local(self) -> bool:
        return self.provider() == "local"

    def is_smoke(self) -> bool:
        return bool(self.get("smoke_mode", False))

    def get_active_base_url(self) -> str:
        if self.is_local():
            return str(self.get("local_base_url", DEFAULTS["local_base_url"]))
        return str(self.get("api_base_url", DEFAULTS["api_base_url"]))

    def get_timeout(self) -> int:
        if self.is_local():
            return int(self.get("local_timeout_seconds", DEFAULTS["local_timeout_seconds"]))
        return int(self.get("api_timeout_seconds", DEFAULTS["api_timeout_seconds"]))

    def get_headers(self) -> Dict[str, str]:
        """
        HTTP headers for the active provider.
        Injects Authorization: Bearer only for hosted provider when a key is set.
        """
        headers: Dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        if not self.is_local():
            key = str(self.get("api_key", ""))
            if key:
                headers["Authorization"] = f"Bearer {key}"
        return headers

    # ------------------------------------------------------------------
    # Presets
    # ------------------------------------------------------------------

    def get_presets(self) -> List[Dict[str, Any]]:
        presets = self.get("presets", [])
        return list(presets) if isinstance(presets, list) else []

    def get_preset(self, name: str) -> Optional[Dict[str, Any]]:
        for p in self.get_presets():
            if p.get("name") == name:
                return dict(p)
        return None

    def save_preset(self, name: str, settings: Dict[str, Any]) -> None:
        presets = self.get_presets()
        entry = {"name": name, **settings}
        for i, p in enumerate(presets):
            if p.get("name") == name:
                presets[i] = entry
                self.set("presets", presets)
                return
        presets.append(entry)
        self.set("presets", presets)

    def delete_preset(self, name: str) -> None:
        self.set("presets", [p for p in self.get_presets() if p.get("name") != name])
