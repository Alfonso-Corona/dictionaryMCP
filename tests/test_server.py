"""Tests for the dictionary MCP server."""

import asyncio
from typing import Any

import httpx2
import pytest
from mcp import Client
from mcp.server.mcpserver.exceptions import ToolError

from dictionary import server

SAMPLE_ENTRY = {
    "word": "hello",
    "phonetic": "həˈləʊ",
    "phonetics": [
        {"text": "həˈləʊ", "audio": "https://example.com/hello-uk.mp3"},
        {"text": "həˈloʊ", "audio": "https://example.com/hello-us.mp3"},
        {"text": "həˈləʊ", "audio": ""},
        {"audio": "https://example.com/hello-no-text.mp3"},
    ],
    "origin": "early 19th century",
    "meanings": [
        {
            "partOfSpeech": "exclamation",
            "synonyms": ["hi", "hey"],
            "definitions": [
                {
                    "definition": "used as a greeting.",
                    "example": "hello there, Katie!",
                    "synonyms": ["howdy"],
                },
                {"definition": "used to answer the phone."},
            ],
        }
    ],
}

SIMPLIFIED_ENTRY = {
    "word": "hello",
    "phonetics": ["həˈləʊ", "həˈloʊ"],
    "meanings": [
        {
            "partOfSpeech": "exclamation",
            "definitions": [
                {
                    "definition": "used as a greeting.",
                    "example": "hello there, Katie!",
                    "synonyms": ["howdy"],
                    "antonyms": [],
                },
                {
                    "definition": "used to answer the phone.",
                    "example": None,
                    "synonyms": [],
                    "antonyms": [],
                },
            ],
            "synonyms": ["hi", "hey"],
            "antonyms": [],
        }
    ],
}


def _call_tool(word: str) -> Any:
    async def run() -> Any:
        async with Client(server.mcp) as client:
            return await client.call_tool("search_word", {"word": word})

    return asyncio.run(run())


def _request_entries(handler: Any, word: str) -> list[dict[str, Any]]:
    async def run() -> list[dict[str, Any]]:
        async with httpx2.AsyncClient(transport=httpx2.MockTransport(handler)) as client:
            return await server._request_entries(client, word)

    return asyncio.run(run())


def test_tool_returns_simplified_entries(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_fetch_entries(word: str) -> list[dict[str, Any]]:
        assert word == "hello"
        return [SIMPLIFIED_ENTRY]

    monkeypatch.setattr(server, "fetch_entries", fake_fetch_entries)

    result = _call_tool("  hello  ")

    assert result.is_error is False
    assert result.structured_content == {"result": [SIMPLIFIED_ENTRY]}


def test_request_entries_simplifies_payload() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        assert str(request.url) == "https://api.dictionaryapi.dev/api/v2/entries/en/hello"
        return httpx2.Response(200, json=[SAMPLE_ENTRY])

    assert _request_entries(handler, "hello") == [SIMPLIFIED_ENTRY]


def test_phonetic_texts_are_deduped_and_stripped() -> None:
    entry = {
        "phonetics": [
            {"text": "həˈləʊ", "audio": "a.mp3"},
            {"text": "həˈləʊ", "audio": "b.mp3"},
            {"text": "  ", "audio": "c.mp3"},
            {"text": "həˈloʊ"},
            "not-a-dict",
        ]
    }

    assert server._simplify_entry(entry)["phonetics"] == ["həˈləʊ", "həˈloʊ"]


def test_falls_back_to_top_level_phonetic() -> None:
    entry = {"word": "hello", "phonetic": "həˈləʊ"}

    assert server._simplify_entry(entry)["phonetics"] == ["həˈləʊ"]


def test_missing_optionals_use_empty_values() -> None:
    entry = {
        "word": "hello",
        "meanings": [
            {
                "partOfSpeech": "noun",
                "definitions": [{"definition": "a greeting."}],
            }
        ],
    }

    simplified = server._simplify_entry(entry)

    assert simplified["phonetics"] == []
    assert simplified["meanings"][0]["synonyms"] == []
    assert simplified["meanings"][0]["antonyms"] == []
    assert simplified["meanings"][0]["definitions"] == [
        {
            "definition": "a greeting.",
            "example": None,
            "synonyms": [],
            "antonyms": [],
        }
    ]


def test_all_definitions_keep_their_examples() -> None:
    entry = {
        "meanings": [
            {
                "partOfSpeech": "noun",
                "definitions": [
                    {"definition": "first.", "example": "one"},
                    {"definition": "second.", "example": "two"},
                ],
            }
        ]
    }

    definitions = server._simplify_entry(entry)["meanings"][0]["definitions"]

    assert [item["example"] for item in definitions] == ["one", "two"]


def test_malformed_items_are_skipped() -> None:
    entry = {
        "word": "hello",
        "meanings": [
            "not-a-meaning",
            {"partOfSpeech": "noun", "definitions": [42, {"definition": "ok."}]},
        ],
    }

    simplified = server._simplify_entry(entry)

    assert len(simplified["meanings"]) == 1
    assert simplified["meanings"][0]["definitions"] == [
        {
            "definition": "ok.",
            "example": None,
            "synonyms": [],
            "antonyms": [],
        }
    ]


def test_missing_word_is_a_tool_error(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_fetch_entries(word: str) -> list[dict[str, Any]]:
        raise ToolError(f"No definitions found for {word!r}.")

    monkeypatch.setattr(server, "fetch_entries", fake_fetch_entries)

    result = _call_tool("asdkjhqwe")

    assert result.is_error is True
    assert "No definitions found for 'asdkjhqwe'." in result.content[0].text


def test_empty_word_is_a_tool_error() -> None:
    result = _call_tool("   ")

    assert result.is_error is True
    assert "word must not be empty." in result.content[0].text


def test_unknown_word_raises_tool_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            404,
            json={
                "title": "No Definitions Found",
                "message": "Sorry pal, we couldn't find definitions for the word you were looking for.",
            },
        )

    with pytest.raises(ToolError, match="No definitions found"):
        _request_entries(handler, "asdkjhqwe")


def test_upstream_error_raises_tool_error() -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(500, text="boom")

    with pytest.raises(ToolError, match="HTTP 500"):
        _request_entries(handler, "hello")


def test_word_is_url_encoded() -> None:
    assert server._entry_url("ice cream") == (
        "https://api.dictionaryapi.dev/api/v2/entries/en/ice%20cream"
    )
