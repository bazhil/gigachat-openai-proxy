from __future__ import annotations

import asyncio
import logging
import time
import uuid
from typing import Any

import httpx

from gigachat_openai_proxy.settings import Settings

logger = logging.getLogger(__name__)


class GigaChatAuthError(RuntimeError):
    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class TokenManager:
    def __init__(self, settings: Settings, http: httpx.AsyncClient) -> None:
        self._settings = settings
        self._http = http
        self._lock = asyncio.Lock()
        self._token = ""
        self._expires_at_ms = 0

    async def get_access_token(self) -> str:
        if self._is_fresh():
            return self._token
        async with self._lock:
            if self._is_fresh():
                return self._token
            return await self._refresh()

    def _is_fresh(self) -> bool:
        if not self._token:
            return False
        skew_ms = self._settings.token_refresh_skew_seconds * 1000
        return self._expires_at_ms > (time.time() * 1000) + skew_ms

    async def _refresh(self) -> str:
        rq_uid = str(uuid.uuid4())
        logger.info("Refreshing GigaChat access token (RqUID=%s)", rq_uid)
        try:
            response = await self._http.post(
                self._settings.oauth_url,
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Accept": "application/json",
                    "RqUID": rq_uid,
                    "Authorization": f"Basic {self._settings.basic_credentials}",
                },
                data={"scope": self._settings.scope},
            )
        except httpx.HTTPError as exc:
            raise GigaChatAuthError(f"OAuth request failed: {exc}") from exc

        if response.status_code != 200:
            body = response.text[:500]
            raise GigaChatAuthError(
                f"OAuth failed with HTTP {response.status_code}: {body}",
                status_code=response.status_code,
            )

        payload: dict[str, Any] = response.json()
        token = payload.get("access_token")
        expires_at = payload.get("expires_at")
        if not token or not expires_at:
            raise GigaChatAuthError("OAuth response is missing access_token/expires_at")

        self._token = str(token)
        self._expires_at_ms = int(expires_at)
        remaining = max(0, (self._expires_at_ms / 1000) - time.time())
        logger.info("Access token refreshed, expires in %.0f s", remaining)
        return self._token
