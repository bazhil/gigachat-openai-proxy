from __future__ import annotations

import json

import pytest

from gigachat_openai_proxy.convert import (
    StreamTranslator,
    ToolNameRegistry,
    gigachat_to_openai,
    openai_to_gigachat,
    sanitize_function_parameters,
)


@pytest.fixture
def registry() -> ToolNameRegistry:
    return ToolNameRegistry()


async def test_basic_chat_request(registry: ToolNameRegistry) -> None:
    giga = await openai_to_gigachat(
        {
            "model": "GigaChat-2-Max",
            "messages": [{"role": "user", "content": "Hello world"}],
            "temperature": 0.8,
            "stream": True,
            "max_tokens": 512,
        },
        registry,
    )
    assert giga["model"] == "GigaChat-2-Max"
    assert giga["messages"] == [{"role": "user", "content": "Hello world"}]
    assert giga["temperature"] == 0.8
    assert giga["stream"] is True
    assert giga["max_tokens"] == 512


async def test_model_alias_and_default(registry: ToolNameRegistry) -> None:
    aliased = await openai_to_gigachat(
        {"model": "GigaChat-2-Lite", "messages": [{"role": "user", "content": "hi"}]},
        registry,
    )
    assert aliased["model"] == "GigaChat-2"

    defaulted = await openai_to_gigachat({"messages": [{"role": "user", "content": "hi"}]}, registry)
    assert defaulted["model"] == "GigaChat-2-Max"


async def test_reasoning_effort_becomes_system_prompt(registry: ToolNameRegistry) -> None:
    giga = await openai_to_gigachat(
        {
            "messages": [{"role": "user", "content": "Thinking test"}],
            "reasoning_effort": "HIGH",
        },
        registry,
    )
    assert "reasoning_effort" not in giga
    assert giga["messages"][0]["role"] == "system"
    assert "Chain-of-Thought" in giga["messages"][0]["content"]


async def test_thinking_budget_maps_to_instruction(registry: ToolNameRegistry) -> None:
    medium = await openai_to_gigachat(
        {
            "messages": [{"role": "user", "content": "Thinking test"}],
            "thinking": {"budget_tokens": 512},
        },
        registry,
    )
    assert "Подумай пошагово" in medium["messages"][0]["content"]

    high = await openai_to_gigachat(
        {
            "messages": [{"role": "user", "content": "Thinking test"}],
            "thinking": {"budget_tokens": 2048},
        },
        registry,
    )
    assert "Chain-of-Thought" in high["messages"][0]["content"]


async def test_tool_history_and_developer_role(registry: ToolNameRegistry) -> None:
    giga = await openai_to_gigachat(
        {
            "messages": [
                {"role": "developer", "content": "System directives"},
                {"role": "user", "content": "Call a tool please"},
                {
                    "role": "assistant",
                    "content": "",
                    "tool_calls": [
                        {
                            "id": "call_123",
                            "type": "function",
                            "function": {
                                "name": "get_weather",
                                "arguments": '{"location":"Moscow"}',
                            },
                        }
                    ],
                },
                {
                    "role": "tool",
                    "tool_call_id": "call_123",
                    "content": '{"temp": 20}',
                },
            ]
        },
        registry,
    )
    assert giga["messages"][0] == {"role": "system", "content": "System directives"}
    assistant = giga["messages"][2]
    assert assistant["content"] is None
    assert assistant["function_call"]["name"] == registry.alias("get_weather")
    assert assistant["function_call"]["arguments"] == {"location": "Moscow"}
    function = giga["messages"][3]
    assert function["role"] == "function"
    assert function["name"] == registry.alias("get_weather")
    assert function["content"] == '{"temp": 20}'


async def test_functions_state_id_roundtrip_via_tool_call_id(registry: ToolNameRegistry) -> None:
    converted = gigachat_to_openai(
        {
            "id": "resp-1",
            "created": 1,
            "model": "GigaChat-2-Max",
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "function_call",
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "functions_state_id": "abc-123",
                        "function_call": {
                            "name": registry.alias("bash"),
                            "arguments": {"command": "ls"},
                        },
                    },
                }
            ],
        },
        registry,
    )
    tool_call = converted["choices"][0]["message"]["tool_calls"][0]
    assert converted["choices"][0]["finish_reason"] == "tool_calls"
    assert tool_call["function"]["name"] == "bash"
    assert tool_call["function"]["arguments"] == '{"command":"ls"}'
    assert tool_call["id"] == "giga_abc-123"

    echoed = await openai_to_gigachat(
        {
            "messages": [
                {"role": "user", "content": "list files"},
                converted["choices"][0]["message"],
                {
                    "role": "tool",
                    "tool_call_id": tool_call["id"],
                    "content": "README.md\n",
                },
            ]
        },
        registry,
    )
    assert echoed["messages"][1]["functions_state_id"] == "abc-123"
    assert echoed["messages"][2]["content"] == json.dumps("README.md\n", ensure_ascii=False)


async def test_sanitize_schema_and_skip_response_format_with_tools(
    registry: ToolNameRegistry,
) -> None:
    giga = await openai_to_gigachat(
        {
            "messages": [{"role": "user", "content": "Use a nullable schema"}],
            "response_format": {"type": "json_object"},
            "tools": [
                {
                    "type": "function",
                    "function": {
                        "name": "dart-mcp-server/read_package_uris",
                        "parameters": {
                            "type": "object",
                            "additionalProperties": False,
                            "$schema": "https://json-schema.org/draft/07/schema#",
                            "properties": {"maybeText": {"type": "string", "nullable": True}},
                        },
                    },
                }
            ],
            "tool_choice": "auto",
        },
        registry,
    )
    assert "response_format" not in giga
    assert giga["functions"][0]["name"] == "tool_1"
    params = giga["functions"][0]["parameters"]
    assert "additionalProperties" not in params
    assert "$schema" not in params
    assert "nullable" not in params["properties"]["maybeText"]


async def test_merge_system_messages_to_index_zero(registry: ToolNameRegistry) -> None:
    giga = await openai_to_gigachat(
        {
            "messages": [
                {"role": "user", "content": "Hello"},
                {"role": "developer", "content": "Instruction 1"},
                {"role": "user", "content": "How are you?"},
                {"role": "system", "content": "Instruction 2"},
            ]
        },
        registry,
    )
    assert giga["messages"][0] == {"role": "system", "content": "Instruction 1\nInstruction 2"}
    assert [msg["role"] for msg in giga["messages"]] == ["system", "user", "user"]


async def test_multipart_content_uploads_images(registry: ToolNameRegistry) -> None:
    async def fake_upload(data_url: str) -> str:
        assert data_url.startswith("data:image/png;base64,")
        return "test-file-id"

    giga = await openai_to_gigachat(
        {
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Analyze this image:"},
                        {
                            "type": "image_url",
                            "image_url": {
                                "url": "data:image/png;base64,aaaa",
                            },
                        },
                    ],
                }
            ]
        },
        registry,
        upload_image=fake_upload,
    )
    assert giga["messages"][0]["content"] == "Analyze this image:"
    assert giga["messages"][0]["attachments"] == ["test-file-id"]


async def test_object_tool_choice(registry: ToolNameRegistry) -> None:
    giga = await openai_to_gigachat(
        {
            "messages": [{"role": "user", "content": "Test"}],
            "stop": ["\n", "###"],
            "tools": [{"type": "function", "function": {"name": "test_fn", "parameters": {}}}],
            "tool_choice": {"type": "function", "function": {"name": "test_fn"}},
        },
        registry,
    )
    assert giga["stop"] == ["\n", "###"]
    assert giga["function_call"] == {"name": registry.alias("test_fn")}


async def test_stream_keeps_stable_tool_call_id(registry: ToolNameRegistry) -> None:
    alias = registry.alias("stream_tool")
    translator = StreamTranslator(registry)
    first = translator.translate_chunk(
        {
            "id": "chunk-1",
            "model": "GigaChat-2-Max",
            "choices": [
                {
                    "index": 0,
                    "delta": {
                        "role": "assistant",
                        "function_call": {"name": alias, "arguments": '{"value":"one'},
                        "functions_state_id": "state-1",
                    },
                    "finish_reason": None,
                }
            ],
        }
    )
    second = translator.translate_chunk(
        {
            "id": "chunk-2",
            "model": "GigaChat-2-Max",
            "choices": [
                {
                    "index": 0,
                    "delta": {
                        "function_call": {
                            "name": alias,
                            "arguments": '{"value":"one extra"}',
                        },
                    },
                    "finish_reason": "function_call",
                }
            ],
        }
    )
    first_call = first["choices"][0]["delta"]["tool_calls"][0]
    second_call = second["choices"][0]["delta"]["tool_calls"][0]
    assert first_call["id"] == second_call["id"] == "giga_state-1"
    assert first_call["function"]["name"] == "stream_tool"
    assert first_call["function"]["arguments"] == '{"value":"one'
    assert second_call["function"]["arguments"] == ' extra"}'
    assert second["choices"][0]["finish_reason"] == "tool_calls"


async def test_stream_replaces_empty_object_arguments(registry: ToolNameRegistry) -> None:
    alias = registry.alias("weather")
    translator = StreamTranslator(registry)
    first = translator.translate_chunk(
        {
            "choices": [
                {
                    "index": 0,
                    "delta": {"function_call": {"name": alias, "arguments": {}}},
                    "finish_reason": None,
                }
            ]
        }
    )
    second = translator.translate_chunk(
        {
            "choices": [
                {
                    "index": 0,
                    "delta": {
                        "function_call": {"name": alias, "arguments": {"location": "Moscow"}}
                    },
                    "finish_reason": "function_call",
                }
            ]
        }
    )
    assert first["choices"][0]["delta"]["tool_calls"][0]["function"]["arguments"] == ""
    assert (
        second["choices"][0]["delta"]["tool_calls"][0]["function"]["arguments"]
        == '{"location":"Moscow"}'
    )


def test_sanitize_nested_schema() -> None:
    cleaned = sanitize_function_parameters(
        {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "child": {
                    "type": "object",
                    "nullable": True,
                    "properties": {"n": {"type": "number"}},
                }
            },
        }
    )
    assert "additionalProperties" not in cleaned
    assert "nullable" not in cleaned["properties"]["child"]
