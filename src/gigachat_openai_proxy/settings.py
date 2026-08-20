from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from pydantic import AliasChoices, Field, field_validator
from pydantic.fields import FieldInfo
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict


DEFAULT_OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
DEFAULT_API_BASE = "https://gigachat.devices.sberbank.ru/api/v1"
DEFAULT_FILES_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/files"

_JSON_KEYS = {
    "credentials": "authorization_key",
    "oauth_url": "oauth_url",
    "scope": "scope",
    "host": "addr",
    "port": "port",
    "log_level": "log_level",
    "ca_cert_dir": "ca_cert_dir",
}


class JsonConfigSettingsSource(PydanticBaseSettingsSource):
    """Lowest-priority source: Go-compatible config.json."""

    def __init__(self, settings_cls: type[BaseSettings], path: Path) -> None:
        super().__init__(settings_cls)
        self._data = _map_json_config(_read_json_config(path))

    def get_field_value(self, field: FieldInfo, field_name: str) -> tuple[Any, str, bool]:
        if field_name in self._data:
            return self._data[field_name], field_name, False
        return None, field_name, False

    def __call__(self) -> dict[str, Any]:
        return dict(self._data)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
        env_ignore_empty=True,
        case_sensitive=False,
    )

    credentials: str = Field(
        default="",
        validation_alias=AliasChoices(
            "GIGACHAT_CREDENTIALS",
            "GIGACHAT_API_KEY",
            "GIGACHAT_AUTHORIZATION_KEY",
            "credentials",
            "authorization_key",
        ),
    )
    scope: str = Field(
        default="GIGACHAT_API_PERS",
        validation_alias=AliasChoices("GIGACHAT_SCOPE", "scope"),
    )
    oauth_url: str = Field(
        default=DEFAULT_OAUTH_URL,
        validation_alias=AliasChoices("GIGACHAT_OAUTH_URL", "oauth_url"),
    )
    api_base: str = Field(
        default=DEFAULT_API_BASE,
        validation_alias=AliasChoices("GIGACHAT_API_BASE", "api_base"),
    )
    files_url: str = Field(
        default=DEFAULT_FILES_URL,
        validation_alias=AliasChoices("GIGACHAT_FILES_URL", "files_url"),
    )
    host: str = Field(
        default="127.0.0.1",
        validation_alias=AliasChoices(
            "GIGACHAT_PROXY_HOST",
            "GIGACHAT_HOST",
            "HOST",
            "ADDR",
            "host",
        ),
    )
    port: int = Field(
        default=8080,
        validation_alias=AliasChoices(
            "GIGACHAT_PROXY_PORT",
            "GIGACHAT_PORT",
            "PORT",
            "port",
        ),
    )
    log_level: str = Field(
        default="INFO",
        validation_alias=AliasChoices("LOG_LEVEL", "log_level"),
    )
    verify_ssl: bool = Field(
        default=True,
        validation_alias=AliasChoices("GIGACHAT_VERIFY_SSL", "verify_ssl"),
    )
    ca_cert_dir: str = Field(
        default="",
        validation_alias=AliasChoices("GIGACHAT_CA_CERT_DIR", "CA_CERT_DIR", "ca_cert_dir"),
    )
    require_auth: bool = Field(
        default=True,
        validation_alias=AliasChoices("GIGACHAT_REQUIRE_AUTH", "require_auth"),
    )
    token_refresh_skew_seconds: int = Field(
        default=300,
        validation_alias=AliasChoices("GIGACHAT_TOKEN_SKEW", "token_refresh_skew_seconds"),
    )

    @field_validator("port", mode="before")
    @classmethod
    def _parse_port(cls, value: Any) -> Any:
        if isinstance(value, str) and value.strip():
            return int(value)
        return value

    @property
    def basic_credentials(self) -> str:
        return self.credentials.strip()

    @property
    def openai_base_url(self) -> str:
        display_host = "127.0.0.1" if self.host in {"0.0.0.0", "::"} else self.host
        return f"http://{display_host}:{self.port}/v1"

    def validate_credentials(self) -> None:
        if not self.basic_credentials:
            raise RuntimeError(
                "GigaChat credentials are missing. Set GIGACHAT_CREDENTIALS or "
                "GIGACHAT_API_KEY (Base64 of client_id:client_secret from the GigaChat console)."
            )

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        json_path = _config_path()
        return (
            init_settings,
            env_settings,
            dotenv_settings,
            JsonConfigSettingsSource(settings_cls, json_path),
            file_secret_settings,
        )


def _config_path(explicit: str | None = None) -> Path:
    raw = (
        explicit
        or os.environ.get("GIGACHAT_CONFIG_PATH")
        or os.environ.get("CONFIG_PATH")
        or "config.json"
    )
    return Path(raw)


def _read_json_config(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON config at {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise RuntimeError(f"Config {path} must be a JSON object")
    return data


def _map_json_config(raw: dict[str, Any]) -> dict[str, Any]:
    mapped: dict[str, Any] = {}
    for field_name, json_key in _JSON_KEYS.items():
        if raw.get(json_key) not in (None, ""):
            mapped[field_name] = raw[json_key]
    if "port" in mapped:
        mapped["port"] = int(mapped["port"])
    return mapped


def load_settings(config_path: str | None = None, **settings_kwargs: Any) -> Settings:
    if config_path:
        os.environ["GIGACHAT_CONFIG_PATH"] = str(Path(config_path).expanduser().resolve())
    settings = Settings(**settings_kwargs)
    settings.validate_credentials()
    return settings
