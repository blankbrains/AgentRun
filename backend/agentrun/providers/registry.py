from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Any

import yaml

from ..config import Settings, get_settings
from .base import ProviderProfile, RateLimitConfig
from .errors import ProviderConfigError
from .anthropic import AnthropicProvider
from .chain import ProviderChain
from .mock import MockProvider
from .openai_compat import OpenAICompatibleProvider

logger = logging.getLogger(__name__)

_ENV_PATTERN = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?::-(.*?))?\}")


def _expand_env(value: Any) -> Any:
    if isinstance(value, str):

        def repl(match: re.Match[str]) -> str:
            name = match.group(1)
            default = match.group(2) or ""
            return os.environ.get(name, default)

        return _ENV_PATTERN.sub(repl, value)
    if isinstance(value, list):
        return [_expand_env(v) for v in value]
    if isinstance(value, dict):
        return {k: _expand_env(v) for k, v in value.items()}
    return value


class ProviderRegistry:
    def __init__(self, settings: Settings | None = None, config_path: Path | None = None):
        self.settings = settings or get_settings()
        self.config_path = config_path or self.settings.providers_path
        self.profiles: dict[str, ProviderProfile] = {}
        self.file_defaults: dict[str, str] = {}
        self.load()

    def load(self) -> None:
        path = Path(self.config_path)
        if not path.exists():
            raise ProviderConfigError(f"providers config not found: {path}")
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        raw = _expand_env(raw)
        profiles_data: dict[str, Any] = raw.get("profiles") or {}
        self.file_defaults = {
            "provider": raw.get("default_provider") or self.settings.default_provider,
            "judge_provider": raw.get("judge_provider") or self.settings.judge_provider,
        }
        self.profiles = {}
        for name, data in profiles_data.items():
            data = dict(data or {})
            data["name"] = name
            if "rate_limit" not in data:
                data["rate_limit"] = RateLimitConfig().model_dump()
            try:
                profile = ProviderProfile.model_validate(data)
            except Exception as exc:  # pragma: no cover - defensive
                raise ProviderConfigError(f"invalid provider profile '{name}': {exc}") from exc
            self.profiles[name] = profile

    @property
    def default_name(self) -> str:
        name = self.settings.default_provider or self.file_defaults.get("provider") or "mock"
        if name not in self.profiles:
            if "mock" in self.profiles:
                return "mock"
            raise ProviderConfigError(f"default provider '{name}' is not configured")
        return name

    @property
    def judge_default_name(self) -> str:
        name = self.settings.judge_provider or self.file_defaults.get("judge_provider") or self.default_name
        if name not in self.profiles:
            return self.default_name
        return name

    def has(self, name: str) -> bool:
        return name in self.profiles

    def get_profile(self, name: str | None = None) -> ProviderProfile:
        key = name or self.default_name
        if key not in self.profiles:
            raise ProviderConfigError(f"unknown provider '{key}'")
        return self.profiles[key]

    def list_public(self) -> list[dict[str, Any]]:
        default = self.default_name
        judge_default = self.judge_default_name
        items = []
        for name, profile in self.profiles.items():
            data = profile.public_dict()
            data["is_default"] = name == default
            data["is_judge_default"] = name == judge_default
            items.append(data)
        return items

    def build(self, name: str | None = None) -> Any:
        profile = self.get_profile(name)
        primary = self._build_one(profile)
        if not profile.fallbacks:
            return primary
        providers: list[Any] = [primary]
        names: list[str] = [profile.name]
        for fallback_name in profile.fallbacks:
            if fallback_name in names:
                continue
            try:
                fb_profile = self.get_profile(fallback_name)
            except ProviderConfigError:
                logger.warning("provider '%s' declares unknown fallback '%s'", profile.name, fallback_name)
                continue
            # Fallbacks must not chain recursively (avoid cycles).
            providers.append(self._build_one(fb_profile))
            names.append(fallback_name)
        if len(providers) == 1:
            return primary
        return ProviderChain(providers, names)

    def _build_one(self, profile: ProviderProfile) -> Any:
        if profile.type == "mock":
            return MockProvider(profile)
        if profile.type in ("openai_compatible", "openai", "custom"):
            return OpenAICompatibleProvider(profile)
        if profile.type in ("anthropic", "claude"):
            return AnthropicProvider(profile)
        raise ProviderConfigError(f"unsupported provider type '{profile.type}' for '{profile.name}'")
