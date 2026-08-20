from __future__ import annotations

import base64
import json
import logging
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx

from gigachat_openai_proxy.auth import GigaChatAuthError, TokenManager
from gigachat_openai_proxy.settings import Settings

logger = logging.getLogger(__name__)

_DATA_URL = re.compile(r"^data:([A-Za-z0-9+\-./]+);base64,(.+)$", re.DOTALL)


class GigaChatAPIError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502, body: str = "") -> None:
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class GigaChatClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient, tokens: TokenManager) -> None:
        self.settings = settings
        self.http = http
        self.tokens = tokens

    async def request_json(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        response = await self._send(method, path, payload=payload)
        return self._parse_json(response)

    @asynccontextmanager
    async def stream_chat(self, payload: dict[str, Any]) -> AsyncIterator[httpx.Response]:
        response = await self._send(
            "POST",
            "/chat/completions",
            payload=payload,
            stream=True,
        )
        try:
            yield response
        finally:
            await response.aclose()

    async def upload_data_url(self, data_url: str) -> str:
        match = _DATA_URL.match(data_url)
        if not match:
            raise GigaChatAPIError("Invalid base64 image data URL", status_code=400)
        mime, b64 = match.group(1), match.group(2)
        try:
            raw = base64.b64decode(b64)
        except Exception as exc:  # noqa: BLE001
            raise GigaChatAPIError("Failed to decode image data URL", status_code=400) from exc

        ext = "png"
        if "jpeg" in mime:
            ext = "jpg"
        elif "webp" in mime:
            ext = "webp"
        filename = f"upload_{uuid.uuid4().hex}.{ext}"

        token = await self.tokens.get_access_token()
        logger.info("Uploading vision attachment %s (%s bytes)", filename, len(raw))
        response = await self.http.post(
            self.settings.files_url,
            headers={
                "Authorization": f"Bearer {token}",
                "RqUID": str(uuid.uuid4()),
                "Accept": "application/json",
            },
            files={"file": (filename, raw, mime)},
            data={"purpose": "general"},
        )
        data = self._parse_json(response)
        file_id = data.get("id")
        if not file_id:
            raise GigaChatAPIError("GigaChat /files response is missing id")
        return str(file_id)

    async def _send(
        self,
        method: str,
        path: str,
        payload: dict[str, Any] | None = None,
        stream: bool = False,
    ) -> httpx.Response:
        token = await self.tokens.get_access_token()
        url = f"{self.settings.api_base.rstrip('/')}{path}"
        headers = {
            "Authorization": f"Bearer {token}",
            "RqUID": str(uuid.uuid4()),
            "Accept": "text/event-stream" if stream else "application/json",
        }
        content = None
        if payload is not None:
            content = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
            logger.debug("GigaChat request %s %s: %s", method, path, content.decode("utf-8"))

        request = self.http.build_request(method, url, headers=headers, content=content)
        try:
            response = await self.http.send(request, stream=stream)
        except httpx.HTTPError as exc:
            raise GigaChatAPIError(f"GigaChat request failed: {exc}") from exc
        return response

    def _parse_json(self, response: httpx.Response) -> dict[str, Any]:
        try:
            text = response.text
        except Exception:  # noqa: BLE001
            text = ""
        if response.status_code >= 400:
            message = _error_message(text) or f"GigaChat HTTP {response.status_code}"
            logger.error("GigaChat error %s: %s", response.status_code, text[:1000])
            raise GigaChatAPIError(message, status_code=response.status_code, body=text)
        if not text:
            return {}
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise GigaChatAPIError(
                f"GigaChat returned non-JSON (HTTP {response.status_code})",
                status_code=response.status_code,
                body=text,
            ) from exc
        if not isinstance(data, dict):
            raise GigaChatAPIError("GigaChat JSON response is not an object", body=text)
        return data


def _error_message(body: str) -> str:
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return body.strip()[:500]
    if isinstance(data, dict):
        if isinstance(data.get("message"), str):
            return data["message"]
        error = data.get("error")
        if isinstance(error, dict) and isinstance(error.get("message"), str):
            return error["message"]
        if isinstance(error, str):
            return error
    return body.strip()[:500]
