from __future__ import annotations

import json
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from gigachat_openai_proxy import __version__
from gigachat_openai_proxy.auth import GigaChatAuthError, TokenManager
from gigachat_openai_proxy.client import GigaChatAPIError, GigaChatClient
from gigachat_openai_proxy.convert import (
    StreamTranslator,
    ToolNameRegistry,
    embeddings_to_openai,
    gigachat_to_openai,
    models_to_openai,
    openai_error,
    openai_to_gigachat,
)
from gigachat_openai_proxy.settings import Settings, load_settings
from gigachat_openai_proxy.tls import build_ssl_context

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or load_settings()
    registry = ToolNameRegistry()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        ssl_context = build_ssl_context(settings)
        timeout = httpx.Timeout(connect=30.0, read=None, write=60.0, pool=60.0)
        http = httpx.AsyncClient(verify=ssl_context, timeout=timeout, follow_redirects=True)
        tokens = TokenManager(settings, http)
        client = GigaChatClient(settings, http, tokens)
        app.state.settings = settings
        app.state.registry = registry
        app.state.client = client
        logger.info(
            "gigachat-openai-proxy %s  scope=%s  OpenCode baseURL=%s",
            __version__,
            settings.scope,
            settings.openai_base_url,
        )
        try:
            yield
        finally:
            await http.aclose()

    app = FastAPI(title="GigaChat OpenAI Proxy", version=__version__, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def log_requests(request: Request, call_next):
        started = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - started) * 1000
        logger.info(
            "%s %s -> %s (%.0f ms)",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response

    @app.middleware("http")
    async def require_bearer(request: Request, call_next):
        if request.method == "OPTIONS" or request.url.path in {"/health", "/"}:
            return await call_next(request)
        if not settings.require_auth:
            return await call_next(request)
        header = request.headers.get("authorization", "")
        if not header.lower().startswith("bearer "):
            return JSONResponse(
                openai_error("Authorization header must start with Bearer", "invalid_request_error", 401),
                status_code=401,
            )
        return await call_next(request)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "version": __version__}

    @app.get("/")
    async def root() -> dict[str, str]:
        return {
            "name": "gigachat-openai-proxy",
            "version": __version__,
            "openai_base": "/v1",
        }

    @app.get("/v1/models")
    async def list_models(request: Request) -> JSONResponse:
        client: GigaChatClient = request.app.state.client
        payload = await client.request_json("GET", "/models")
        return JSONResponse(models_to_openai(payload))

    @app.get("/v1/models/{model_id}")
    async def retrieve_model(model_id: str, request: Request) -> JSONResponse:
        client: GigaChatClient = request.app.state.client
        payload = await client.request_json("GET", f"/models/{model_id}")
        return JSONResponse(
            {
                "id": payload.get("id", model_id),
                "object": "model",
                "created": 0,
                "owned_by": payload.get("owned_by") or "salute",
            }
        )

    @app.post("/v1/embeddings")
    async def embeddings(request: Request) -> JSONResponse:
        client: GigaChatClient = request.app.state.client
        body = await _read_json(request)
        payload = await client.request_json(
            "POST",
            "/embeddings",
            {"model": body.get("model"), "input": body.get("input")},
        )
        return JSONResponse(embeddings_to_openai(payload))

    @app.post("/v1/chat/completions")
    async def chat_completions(request: Request):
        client: GigaChatClient = request.app.state.client
        body = await _read_json(request)
        giga_body = await openai_to_gigachat(
            body,
            request.app.state.registry,
            upload_image=client.upload_data_url,
        )
        logger.debug("Translated GigaChat body: %s", json.dumps(giga_body, ensure_ascii=False))

        if giga_body.get("stream"):
            return StreamingResponse(
                _safe_stream(client, request.app.state.registry, giga_body),
                media_type="text/event-stream",
                headers={
                    "Cache-Control": "no-cache",
                    "Connection": "keep-alive",
                    "X-Accel-Buffering": "no",
                },
            )

        payload = await client.request_json("POST", "/chat/completions", giga_body)
        return JSONResponse(gigachat_to_openai(payload, request.app.state.registry))

    @app.exception_handler(GigaChatAuthError)
    async def auth_error(_, exc: GigaChatAuthError) -> JSONResponse:
        status = exc.status_code if 400 <= exc.status_code < 600 else 502
        return JSONResponse(openai_error(str(exc), "authentication_error", status), status_code=status)

    @app.exception_handler(GigaChatAPIError)
    async def api_error(_, exc: GigaChatAPIError) -> JSONResponse:
        status = exc.status_code if 400 <= exc.status_code < 600 else 502
        return JSONResponse(openai_error(str(exc), "api_error", status), status_code=status)

    return app


async def _read_json(request: Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise GigaChatAPIError("Invalid JSON request body", status_code=400) from exc
    if not isinstance(body, dict):
        raise GigaChatAPIError("Request body must be a JSON object", status_code=400)
    return body


async def _safe_stream(
    client: GigaChatClient,
    registry: ToolNameRegistry,
    giga_body: dict[str, Any],
) -> AsyncIterator[str]:
    try:
        async for chunk in _stream_chat(client, registry, giga_body):
            yield chunk
    except (GigaChatAPIError, GigaChatAuthError) as exc:
        logger.error("Streaming request failed: %s", exc)
        yield f"data: {json.dumps(openai_error(str(exc)), ensure_ascii=False)}\n\n"
        yield "data: [DONE]\n\n"


async def _stream_chat(
    client: GigaChatClient,
    registry: ToolNameRegistry,
    giga_body: dict[str, Any],
) -> AsyncIterator[str]:
    translator = StreamTranslator(registry)
    async with client.stream_chat(giga_body) as response:
        if response.status_code >= 400:
            text = (await response.aread()).decode("utf-8", errors="replace")
            message = text[:500] or f"GigaChat HTTP {response.status_code}"
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict) and parsed.get("message"):
                    message = str(parsed["message"])
            except json.JSONDecodeError:
                pass
            raise GigaChatAPIError(message, status_code=response.status_code, body=text)

        async for line in response.aiter_lines():
            if not line:
                continue
            if not line.startswith("data:"):
                continue
            data = line[5:].strip()
            if data == "[DONE]":
                yield "data: [DONE]\n\n"
                return
            try:
                payload = json.loads(data)
            except json.JSONDecodeError:
                logger.debug("Skipping malformed SSE chunk: %s", data[:200])
                continue
            if not isinstance(payload, dict):
                continue
            chunk = translator.translate_chunk(payload)
            yield f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
    yield "data: [DONE]\n\n"
