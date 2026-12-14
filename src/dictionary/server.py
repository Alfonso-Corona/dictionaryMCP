"""MCP server exposing the Free Dictionary API."""

from typing import Annotated, Any
from urllib.parse import quote

import httpx2
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

API_BASE = "https://api.dictionaryapi.dev/api/v2/entries/en"
REQUEST_TIMEOUT = 10.0

mcp = MCPServer(
    "dictionary",
    version="0.1.0",
    instructions=(
        "Use search_word to look up English words in the Free Dictionary API. "
        "Each result has the word, a deduplicated list of phonetic spellings, "
        "and meanings grouped by part of speech. Every meaning lists its "
        "definitions (each with an example) plus its own synonyms and "
        "antonyms; definitions also carry their own synonyms and antonyms."
    ),
)


def _entry_url(word: str) -> str:
    return f"{API_BASE}/{quote(word, safe='')}"


def _string_list(value: Any) -> list[str]:
    """Keep non-empty strings from a list-like API field."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str) and item]


def _phonetic_texts(entry: dict[str, Any]) -> list[str]:
    """Collect unique phonetic spellings, ignoring audio and metadata."""
    texts: list[str] = []
    phonetics = entry.get("phonetics")
    if isinstance(phonetics, list):
        for item in phonetics:
            if not isinstance(item, dict):
                continue
            text = item.get("text")
            if isinstance(text, str) and text.strip() and text not in texts:
                texts.append(text)
    if not texts:
        fallback = entry.get("phonetic")
        if isinstance(fallback, str) and fallback.strip():
            texts.append(fallback)
    return texts


def _simplify_definition(definition: dict[str, Any]) -> dict[str, Any]:
    example = definition.get("example")
    return {
        "definition": definition.get("definition", ""),
        "example": example if isinstance(example, str) else None,
        "synonyms": _string_list(definition.get("synonyms")),
        "antonyms": _string_list(definition.get("antonyms")),
    }


def _simplify_meaning(meaning: dict[str, Any]) -> dict[str, Any]:
    definitions = meaning.get("definitions")
    simplified: list[dict[str, Any]] = []
    if isinstance(definitions, list):
        simplified = [
            _simplify_definition(item)
            for item in definitions
            if isinstance(item, dict)
        ]
    return {
        "partOfSpeech": meaning.get("partOfSpeech", ""),
        "definitions": simplified,
        "synonyms": _string_list(meaning.get("synonyms")),
        "antonyms": _string_list(meaning.get("antonyms")),
    }


def _simplify_entry(entry: dict[str, Any]) -> dict[str, Any]:
    """Reduce an API entry to the fields the tool exposes."""
    meanings = entry.get("meanings")
    simplified: list[dict[str, Any]] = []
    if isinstance(meanings, list):
        simplified = [
            _simplify_meaning(item) for item in meanings if isinstance(item, dict)
        ]
    return {
        "word": entry.get("word", ""),
        "phonetics": _phonetic_texts(entry),
        "meanings": simplified,
    }


async def _request_entries(
    client: httpx2.AsyncClient, word: str
) -> list[dict[str, Any]]:
    """Request one word, simplify the payload, and map failures to tool errors."""
    try:
        response = await client.get(_entry_url(word))
    except httpx2.TimeoutException as exc:
        raise ToolError(f"Dictionary API timed out while looking up {word!r}.") from exc
    except httpx2.RequestError as exc:
        raise ToolError(f"Could not reach the Dictionary API: {exc}") from exc

    if response.status_code == 404:
        raise ToolError(
            f"No definitions found for {word!r}. "
            "Check the spelling or try a different word."
        )
    if response.status_code != 200:
        raise ToolError(
            f"Dictionary API returned HTTP {response.status_code} for {word!r}."
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise ToolError(
            "Dictionary API returned a response that was not valid JSON."
        ) from exc

    if not isinstance(payload, list) or not all(isinstance(entry, dict) for entry in payload):
        raise ToolError("Dictionary API returned an unexpected response shape.")

    return [_simplify_entry(entry) for entry in payload]


async def fetch_entries(word: str) -> list[dict[str, Any]]:
    """Fetch and simplify every dictionary entry for an English word."""
    async with httpx2.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        return await _request_entries(client, word)


@mcp.tool(
    title="Search word",
    annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True),
)
async def search_word(
    word: Annotated[
        str,
        Field(description="English word to look up, for example 'hello'."),
    ],
) -> list[dict[str, Any]]:
    """Look up an English word in the Free Dictionary API.

    Returns one simplified entry per API entry: the word, its unique
    phonetic spellings, and meanings grouped by part of speech. Each
    meaning lists all of its definitions (with examples) plus its own
    synonyms and antonyms; every definition also carries its synonyms and
    antonyms. Missing optional values are empty lists, and a missing
    example is null.
    """
    cleaned = word.strip()
    if not cleaned:
        raise ToolError("word must not be empty.")

    return await fetch_entries(cleaned)
