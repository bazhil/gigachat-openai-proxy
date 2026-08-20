from pathlib import Path

from gigachat_openai_proxy.settings import Settings, load_settings


def test_proxy_host_port_and_api_key_from_env(monkeypatch) -> None:
    monkeypatch.setenv("GIGACHAT_API_KEY", "env-key")
    monkeypatch.setenv("GIGACHAT_PROXY_HOST", "0.0.0.0")
    monkeypatch.setenv("GIGACHAT_PROXY_PORT", "9090")
    monkeypatch.delenv("HOST", raising=False)
    monkeypatch.delenv("ADDR", raising=False)
    monkeypatch.delenv("PORT", raising=False)
    monkeypatch.delenv("GIGACHAT_CREDENTIALS", raising=False)
    monkeypatch.delenv("GIGACHAT_HOST", raising=False)
    monkeypatch.delenv("GIGACHAT_PORT", raising=False)

    settings = Settings(_env_file=None)
    assert settings.basic_credentials == "env-key"
    assert settings.host == "0.0.0.0"
    assert settings.port == 9090
    assert settings.openai_base_url == "http://127.0.0.1:9090/v1"


def test_legacy_host_port_env_names(monkeypatch) -> None:
    monkeypatch.setenv("GIGACHAT_CREDENTIALS", "legacy-key")
    monkeypatch.setenv("HOST", "127.0.0.1")
    monkeypatch.setenv("PORT", "8081")
    monkeypatch.delenv("GIGACHAT_PROXY_HOST", raising=False)
    monkeypatch.delenv("GIGACHAT_PROXY_PORT", raising=False)
    monkeypatch.delenv("GIGACHAT_API_KEY", raising=False)

    settings = Settings(_env_file=None)
    assert settings.host == "127.0.0.1"
    assert settings.port == 8081


def test_env_overrides_config_json(tmp_path: Path, monkeypatch) -> None:
    config = tmp_path / "config.json"
    config.write_text(
        '{"authorization_key": "from-file", "addr": "10.0.0.1", "port": "1111"}',
        encoding="utf-8",
    )
    monkeypatch.setenv("GIGACHAT_CONFIG_PATH", str(config))
    monkeypatch.setenv("GIGACHAT_CREDENTIALS", "from-env")
    monkeypatch.setenv("GIGACHAT_PROXY_PORT", "2222")
    monkeypatch.delenv("GIGACHAT_PROXY_HOST", raising=False)
    monkeypatch.delenv("HOST", raising=False)
    monkeypatch.delenv("ADDR", raising=False)
    monkeypatch.delenv("PORT", raising=False)

    settings = load_settings(_env_file=None)
    assert settings.basic_credentials == "from-env"
    assert settings.port == 2222
    assert settings.host == "10.0.0.1"


def test_config_json_used_when_env_missing(tmp_path: Path, monkeypatch) -> None:
    config = tmp_path / "config.json"
    config.write_text(
        '{"authorization_key": "file-key", "addr": "192.168.1.8", "port": "3333"}',
        encoding="utf-8",
    )
    for name in (
        "GIGACHAT_CREDENTIALS",
        "GIGACHAT_API_KEY",
        "GIGACHAT_AUTHORIZATION_KEY",
        "GIGACHAT_PROXY_HOST",
        "GIGACHAT_HOST",
        "HOST",
        "ADDR",
        "GIGACHAT_PROXY_PORT",
        "GIGACHAT_PORT",
        "PORT",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("GIGACHAT_CONFIG_PATH", str(config))

    settings = load_settings(_env_file=None)
    assert settings.basic_credentials == "file-key"
    assert settings.host == "192.168.1.8"
    assert settings.port == 3333
