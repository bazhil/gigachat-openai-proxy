from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

logger = logging.getLogger(__name__)

MODEL_ALIASES = {
    "GigaChat-2-Lite": "GigaChat-2",
}

ImageUploader = Callable[[str], Awaitable[str]]


class ToolNameRegistry:
    """Maps OpenCode/MCP tool names to GigaChat-safe aliases (tool_1, tool_2, ...)."""

    def __init__(self) -> None:
        self._original_to_alias: dict[str, str] = {}
        self._alias_to_original: dict[str, str] = {}
        self._counter = 0

    def alias(self, original: str | None) -> str:
        if not original:
            return ""
        cached = self._original_to_alias.get(original)
        if cached:
            return cached
        self._counter += 1
        alias = f"tool_{self._counter}"
        self._original_to_alias[original] = alias
        self._alias_to_original[alias] = original
        return alias

    def original(self, alias: str | None) -> str:
        if not alias:
            return ""
        return self._alias_to_original.get(alias, alias)


def sanitize_function_parameters(params: Any) -> Any:
    if not isinstance(params, dict):
        return params
    out: dict[str, Any] = {}
    for key, value in params.items():
        if key in {"additionalProperties", "$schema", "$id", "nullable"}:
            continue
        if key == "properties" and isinstance(value, dict):
            out[key] = {
                prop: sanitize_function_parameters(item) if isinstance(item, dict) else item
                for prop, item in value.items()
            }
        elif isinstance(value, list):
            out[key] = [
                sanitize_function_parameters(item) if isinstance(item, dict) else item
                for item in value
            ]
        elif isinstance(value, dict):
            out[key] = sanitize_function_parameters(value)
        else:
            out[key] = value
    return out


def parse_arguments_to_object(args: Any) -> dict[str, Any]:
    if args is None:
        return {}
    if isinstance(args, dict):
        return args
    if isinstance(args, str):
        try:
            parsed = json.loads(args)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def stringify_arguments(args: Any) -> str:
    if isinstance(args, str):
        return args
    try:
        return json.dumps(args, ensure_ascii=False, separators=(",", ":"))
    except TypeError:
        return "{}"


def _extract_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, dict) and item.get("type") == "text":
                text = item.get("text")
                if isinstance(text, str) and text:
                    parts.append(text)
        return "\n".join(parts)
    return str(content)


def _ensure_function_result_json(content: Any) -> str:
    if content is None:
        return "{}"
    if isinstance(content, str):
        try:
            json.loads(content)
            return content
        except json.JSONDecodeError:
            return json.dumps(content, ensure_ascii=False)
    return json.dumps(content, ensure_ascii=False)


def _reasoning_instruction(body: dict[str, Any]) -> str:
    level = ""
    effort = body.get("reasoning_effort")
    if isinstance(effort, str) and effort:
        level = effort.lower()
    elif isinstance(body.get("reasoning"), dict):
        nested = body["reasoning"].get("effort")
        if isinstance(nested, str) and nested:
            level = nested.lower()
    elif isinstance(body.get("thinking"), dict):
        budget = body["thinking"].get("budget_tokens") or 0
        try:
            level = "high" if int(budget) > 1024 else "medium"
        except (TypeError, ValueError):
            level = "medium"

    if level == "high":
        return (
            "[Системное руководство: Проанализируй задачу очень подробно, составь детальный "
            "пошаговый план решения и проведи глубокие рассуждения (Chain-of-Thought) перед тем, "
            "как выдать финальный ответ.]"
        )
    if level in {"medium", "low"}:
        return "[Системное руководство: Подумай пошагово перед тем, как выдать итоговый ответ.]"
    return ""


def _map_model(name: Any) -> str:
    model = str(name or "GigaChat-2-Max")
    return MODEL_ALIASES.get(model, model)


def _compact(payload: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in payload.items():
        if value is None and key != "content":
            continue
        out[key] = value
    return out


def extract_functions_state_id(message: dict[str, Any]) -> str | None:
    state_id = message.get("functions_state_id")
    if isinstance(state_id, str) and state_id:
        return state_id
    for call in message.get("tool_calls") or []:
        if not isinstance(call, dict):
            continue
        call_id = str(call.get("id") or "")
        if call_id.startswith("giga_"):
            return call_id[5:]
    return None


def make_tool_call_id(functions_state_id: str | None, existing: str | None = None) -> str:
    if existing:
        return existing
    if functions_state_id:
        return f"giga_{functions_state_id}"
    return f"call_{uuid.uuid4()}"


async def openai_to_gigachat(
    body: dict[str, Any],
    registry: ToolNameRegistry,
    upload_image: ImageUploader | None = None,
) -> dict[str, Any]:
    giga_body: dict[str, Any] = {
        "model": _map_model(body.get("model")),
        "stream": bool(body.get("stream")),
        "messages": [],
    }
    if body.get("temperature") is not None:
        giga_body["temperature"] = body["temperature"]
    if body.get("top_p") is not None:
        giga_body["top_p"] = body["top_p"]

    max_tokens = body.get("max_tokens", body.get("max_completion_tokens"))
    if max_tokens is not None:
        giga_body["max_tokens"] = max_tokens
    if body.get("stop") is not None:
        giga_body["stop"] = body["stop"]
    if body.get("repetition_penalty") is not None:
        giga_body["repetition_penalty"] = body["repetition_penalty"]

    system_chunks: list[str] = []
    other_messages: list[dict[str, Any]] = []
    for message in body.get("messages") or []:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        if role in {"system", "developer"}:
            text = _extract_text(message.get("content"))
            if text:
                system_chunks.append(text)
        else:
            other_messages.append(message)

    cot = _reasoning_instruction(body)
    system_content = "\n".join(system_chunks)
    if cot:
        system_content = f"{system_content}\n{cot}" if system_content else cot

    giga_messages: list[dict[str, Any]] = []
    if system_content:
        giga_messages.append({"role": "system", "content": system_content})

    tool_call_id_to_name: dict[str, str] = {}
    for message in other_messages:
        for call in message.get("tool_calls") or []:
            if not isinstance(call, dict):
                continue
            call_id = call.get("id")
            name = (call.get("function") or {}).get("name")
            if call_id and name:
                tool_call_id_to_name[str(call_id)] = str(name)

    for message in other_messages:
        giga_messages.append(
            await _convert_message(message, registry, tool_call_id_to_name, upload_image)
        )

    giga_body["messages"] = giga_messages

    tools = body.get("tools") if isinstance(body.get("tools"), list) else None
    functions = body.get("functions") if isinstance(body.get("functions"), list) else None
    has_tools = bool(tools or functions)

    if tools:
        giga_body["functions"] = [
            {
                "name": registry.alias((item.get("function") or {}).get("name")),
                "description": (item.get("function") or {}).get("description") or "",
                "parameters": sanitize_function_parameters(
                    (item.get("function") or {}).get("parameters")
                )
                or {"type": "object", "properties": {}},
            }
            for item in tools
            if isinstance(item, dict)
        ]
        giga_body["function_call"] = _map_tool_choice(body.get("tool_choice"), registry)
    elif functions:
        giga_body["functions"] = [
            {
                "name": registry.alias(item.get("name")),
                "description": item.get("description") or "",
                "parameters": sanitize_function_parameters(item.get("parameters"))
                or {"type": "object", "properties": {}},
            }
            for item in functions
            if isinstance(item, dict)
        ]
        if body.get("function_call"):
            choice = body["function_call"]
            if isinstance(choice, str):
                giga_body["function_call"] = choice
            elif isinstance(choice, dict) and choice.get("name"):
                giga_body["function_call"] = {"name": registry.alias(choice["name"])}

    # GigaChat rejects response_format together with functions.
    if body.get("response_format") and not has_tools:
        giga_body["response_format"] = _map_response_format(body["response_format"])

    return giga_body


async def _convert_message(
    message: dict[str, Any],
    registry: ToolNameRegistry,
    tool_call_id_to_name: dict[str, str],
    upload_image: ImageUploader | None,
) -> dict[str, Any]:
    role = message.get("role") or "user"
    tool_calls = message.get("tool_calls") if isinstance(message.get("tool_calls"), list) else []
    has_function_call = bool(tool_calls) or bool(message.get("function_call"))
    giga_msg: dict[str, Any] = {"role": "function" if role == "tool" else role}

    if role in {"tool", "function"}:
        giga_msg["content"] = _ensure_function_result_json(message.get("content"))
        resolved = message.get("name") or tool_call_id_to_name.get(str(message.get("tool_call_id") or ""))
        if resolved:
            giga_msg["name"] = registry.alias(str(resolved))
    else:
        content = message.get("content")
        if content is None or (content == "" and has_function_call):
            giga_msg["content"] = None if has_function_call else ""
        elif isinstance(content, str):
            giga_msg["content"] = content
        elif isinstance(content, list):
            text, attachments = await _flatten_content_parts(content, upload_image)
            giga_msg["content"] = text if text else (None if has_function_call else "")
            if attachments:
                giga_msg["attachments"] = attachments
        else:
            giga_msg["content"] = None if has_function_call else ""

        if message.get("name") and role not in {"tool", "function"}:
            giga_msg["name"] = registry.alias(str(message["name"]))

    if tool_calls:
        first = tool_calls[0] if isinstance(tool_calls[0], dict) else {}
        function = first.get("function") or {}
        giga_msg["function_call"] = {
            "name": registry.alias(function.get("name")),
            "arguments": parse_arguments_to_object(function.get("arguments")),
        }
        if len(tool_calls) > 1:
            logger.warning("GigaChat v1 accepts one function_call; extra tool_calls were dropped")
    elif isinstance(message.get("function_call"), dict):
        function = message["function_call"]
        giga_msg["function_call"] = {
            "name": registry.alias(function.get("name")),
            "arguments": parse_arguments_to_object(function.get("arguments")),
        }

    state_id = extract_functions_state_id(message)
    if state_id:
        giga_msg["functions_state_id"] = state_id

    return _compact(giga_msg)


async def _flatten_content_parts(
    parts: list[Any],
    upload_image: ImageUploader | None,
) -> tuple[str, list[str]]:
    texts: list[str] = []
    attachments: list[str] = []
    for part in parts:
        if not isinstance(part, dict):
            continue
        part_type = part.get("type")
        if part_type == "text" and isinstance(part.get("text"), str):
            texts.append(part["text"])
            continue
        if part_type == "image_url":
            url = ((part.get("image_url") or {}) if isinstance(part.get("image_url"), dict) else {}).get("url") or ""
            if isinstance(url, str) and url.startswith("data:image/") and upload_image is not None:
                try:
                    attachments.append(await upload_image(url))
                except Exception as exc:  # noqa: BLE001 — keep the chat going if one image fails
                    logger.error("Image upload failed: %s", exc)
                    texts.append("[Image Upload Failed]")
            elif url:
                texts.append(f"[Image URL: {url}]")
    return "\n".join(texts), attachments


def _map_tool_choice(tool_choice: Any, registry: ToolNameRegistry) -> Any:
    if isinstance(tool_choice, str):
        if tool_choice == "required":
            return "auto"
        return tool_choice
    if isinstance(tool_choice, dict):
        name = (tool_choice.get("function") or {}).get("name")
        if name:
            return {"name": registry.alias(str(name))}
    return "auto"


def _map_response_format(response_format: Any) -> dict[str, Any] | None:
    if not isinstance(response_format, dict):
        return None
    kind = response_format.get("type")
    if kind == "json_object":
        return {"type": "json"}
    if kind == "json_schema":
        schema = (response_format.get("json_schema") or {}).get("schema")
        if schema:
            mapped: dict[str, Any] = {
                "type": "json_schema",
                "schema": sanitize_function_parameters(schema),
            }
            strict = (response_format.get("json_schema") or {}).get("strict")
            if strict is not None:
                mapped["strict"] = bool(strict)
            return mapped
        return {"type": "json"}
    return None


def map_finish_reason(reason: Any) -> str | None:
    if not reason:
        return None
    if reason == "function_call":
        return "tool_calls"
    return str(reason)


def gigachat_to_openai(
    payload: dict[str, Any],
    registry: ToolNameRegistry,
) -> dict[str, Any]:
    choices = []
    for index, choice in enumerate(payload.get("choices") or []):
        message = choice.get("message") or {}
        finish_reason = map_finish_reason(choice.get("finish_reason")) or "stop"
        openai_message: dict[str, Any] = {
            "role": message.get("role") or "assistant",
            "content": message.get("content") if message.get("content") is not None else "",
        }
        if message.get("reasoning_content"):
            openai_message["reasoning_content"] = message["reasoning_content"]

        function_call = message.get("function_call")
        if function_call:
            state_id = message.get("functions_state_id")
            openai_message["content"] = None
            openai_message["tool_calls"] = [
                {
                    "id": make_tool_call_id(state_id),
                    "type": "function",
                    "function": {
                        "name": registry.original(function_call.get("name")),
                        "arguments": stringify_arguments(function_call.get("arguments")),
                    },
                }
            ]
            if state_id:
                openai_message["functions_state_id"] = state_id
            finish_reason = "tool_calls"
        elif message.get("tool_calls"):
            openai_message["tool_calls"] = message["tool_calls"]
            finish_reason = "tool_calls"

        choices.append(
            {
                "index": choice.get("index", index),
                "message": openai_message,
                "finish_reason": finish_reason,
            }
        )

    usage = payload.get("usage") or {}
    return {
        "id": payload.get("id") or f"chatcmpl-{uuid.uuid4()}",
        "object": "chat.completion",
        "created": payload.get("created") or 0,
        "model": payload.get("model") or "GigaChat",
        "choices": choices,
        "usage": {
            "prompt_tokens": usage.get("prompt_tokens", 0),
            "completion_tokens": usage.get("completion_tokens", 0),
            "total_tokens": usage.get("total_tokens", 0),
        },
    }


class StreamTranslator:
    def __init__(self, registry: ToolNameRegistry) -> None:
        self.registry = registry
        self._call_ids: dict[str, str] = {}
        self._sent_args: dict[str, str] = {}

    def translate_chunk(self, payload: dict[str, Any]) -> dict[str, Any]:
        choices = []
        for index, choice in enumerate(payload.get("choices") or []):
            delta = choice.get("delta") or {}
            openai_delta: dict[str, Any] = {}
            if delta.get("role"):
                openai_delta["role"] = delta["role"]
            if delta.get("content"):
                openai_delta["content"] = delta["content"]
            if delta.get("reasoning_content"):
                openai_delta["reasoning_content"] = delta["reasoning_content"]

            finish_reason = map_finish_reason(choice.get("finish_reason"))
            function_call = delta.get("function_call")
            if function_call:
                original_name = self.registry.original(function_call.get("name"))
                call_key = f"{choice.get('index', index)}:{original_name}"
                state_id = delta.get("functions_state_id")
                call_id = self._call_ids.get(call_key)
                if not call_id:
                    call_id = make_tool_call_id(state_id)
                    self._call_ids[call_key] = call_id
                tool_call: dict[str, Any] = {
                    "index": 0,
                    "id": call_id,
                    "type": "function",
                    "function": {"name": original_name},
                }
                args_delta = self._arguments_delta(call_key, function_call.get("arguments"))
                if args_delta is not None:
                    tool_call["function"]["arguments"] = args_delta
                openai_delta["tool_calls"] = [tool_call]
                if state_id:
                    openai_delta["functions_state_id"] = state_id
            elif delta.get("tool_calls"):
                openai_delta["tool_calls"] = delta["tool_calls"]
            elif delta.get("functions_state_id"):
                openai_delta["functions_state_id"] = delta["functions_state_id"]

            choices.append(
                {
                    "index": choice.get("index", index),
                    "delta": openai_delta,
                    "finish_reason": finish_reason,
                }
            )

        result: dict[str, Any] = {
            "id": payload.get("id") or f"chatcmpl-{uuid.uuid4()}",
            "object": "chat.completion.chunk",
            "created": payload.get("created") or 0,
            "model": payload.get("model") or "GigaChat",
            "choices": choices,
        }
        if payload.get("usage"):
            result["usage"] = payload["usage"]
        return result

    def _arguments_delta(self, call_key: str, args: Any) -> str | None:
        full = stringify_arguments(args)
        if full in {"{}", "null"}:
            full = ""
        previous = self._sent_args.get(call_key)
        if previous is None:
            self._sent_args[call_key] = full
            return full
        if full == previous:
            return None
        if full.startswith(previous):
            delta = full[len(previous) :]
            self._sent_args[call_key] = full
            return delta
        return None


def models_to_openai(payload: dict[str, Any]) -> dict[str, Any]:
    data = []
    for item in payload.get("data") or []:
        data.append(
            {
                "id": item.get("id"),
                "object": "model",
                "created": 0,
                "owned_by": item.get("owned_by") or "salute",
            }
        )
    return {"object": "list", "data": data}


def embeddings_to_openai(payload: dict[str, Any]) -> dict[str, Any]:
    data = []
    total_tokens = 0
    for item in payload.get("data") or []:
        data.append(
            {
                "object": "embedding",
                "embedding": item.get("embedding") or [],
                "index": item.get("index", 0),
            }
        )
        usage = item.get("usage") or {}
        total_tokens += int(usage.get("prompt_tokens") or 0)
    return {
        "object": "list",
        "data": data,
        "model": payload.get("model") or "Embeddings",
        "usage": {"prompt_tokens": total_tokens, "total_tokens": total_tokens},
    }


def openai_error(message: str, error_type: str = "api_error", code: Any = None) -> dict[str, Any]:
    error: dict[str, Any] = {"message": message, "type": error_type}
    if code is not None:
        error["code"] = code
    return {"error": error}
