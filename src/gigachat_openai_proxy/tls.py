from __future__ import annotations

import logging
import ssl
from importlib.resources import files
from pathlib import Path

from gigachat_openai_proxy.settings import Settings

logger = logging.getLogger(__name__)

_PACKAGE_CERT_DIR = files("gigachat_openai_proxy").joinpath("ca-cert")


def _iter_pem_files(directory: Path) -> list[Path]:
    if not directory.is_dir():
        return []
    return sorted(
        path
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in {".pem", ".crt", ".cer"}
    )


def load_ca_bundle(settings: Settings) -> str:
    chunks: list[str] = []
    seen: set[str] = set()

    candidates: list[Path] = []
    if settings.ca_cert_dir:
        candidates.append(Path(settings.ca_cert_dir).expanduser())
    candidates.append(Path.cwd() / "ca-cert")
    try:
        candidates.append(Path(str(_PACKAGE_CERT_DIR)))
    except (FileNotFoundError, OSError, TypeError):
        pass

    for directory in candidates:
        for pem_path in _iter_pem_files(directory):
            text = pem_path.read_text(encoding="utf-8")
            if text in seen:
                continue
            seen.add(text)
            chunks.append(text.rstrip() + "\n")
            logger.info("Loaded CA certificate %s", pem_path)

    return "\n".join(chunks)


def build_ssl_context(settings: Settings) -> ssl.SSLContext | bool:
    if not settings.verify_ssl:
        logger.warning("TLS verification is disabled (GIGACHAT_VERIFY_SSL=false)")
        return False

    context = ssl.create_default_context()
    bundle = load_ca_bundle(settings)
    if bundle:
        context.load_verify_locations(cadata=bundle)
    return context
