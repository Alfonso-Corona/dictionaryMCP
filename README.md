# dictionary

An MCP server for the [Free Dictionary API](https://dictionaryapi.dev/). It
exposes a single tool, `search_word`, that looks up an English word and returns
a simplified result: the word, its unique phonetic spellings, and meanings
grouped by part of speech, with all definitions (each with its example) plus
synonyms and antonyms.

## Requirements

- Python 3.14+
- [uv](https://docs.astral.sh/uv/)

## Run

```bash
uv run dictionary
```

The server speaks MCP over stdio. Point a host at the command above, for
example in an MCP client config:

```json
{
  "mcpServers": {
    "dictionary": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/dictionary", "dictionary"]
    }
  }
}
```

To poke at it in the MCP Inspector:

```bash
uv run mcp dev src/dictionary/server.py
```

## Tool

### `search_word`

| Argument | Type   | Description                                |
| -------- | ------ | ------------------------------------------ |
| `word`   | string | English word to look up, e.g. `"hello"`.   |

Returns one simplified entry per API entry:

```json
{
  "word": "hello",
  "phonetics": ["həˈləʊ", "həˈloʊ"],
  "meanings": [
    {
      "partOfSpeech": "exclamation",
      "definitions": [
        {
          "definition": "used as a greeting.",
          "example": "hello there, Katie!",
          "synonyms": [],
          "antonyms": []
        }
      ],
      "synonyms": ["hi", "hey"],
      "antonyms": []
    }
  ]
}
```

`phonetics` holds unique text spellings (audio and metadata are dropped).
Each meaning keeps its `partOfSpeech`, every definition, and its own
`synonyms`/`antonyms`; each definition keeps its `definition`, `example`,
`synonyms`, and `antonyms`. Optional values are always present: empty lists
when there are none, and `null` for a missing example. `origin` and other
metadata are omitted.

An unknown word is reported as a tool error (`is_error: true`) so the model can
retry with another spelling; network and upstream failures are reported the
same way.

## Example

```python
import asyncio

from mcp import Client

from dictionary.server import mcp


async def main() -> None:
    async with Client(mcp) as client:
        result = await client.call_tool("search_word", {"word": "hello"})
        print(result.structured_content["result"][0]["phonetics"])
        print(result.structured_content["result"][0]["meanings"][0])


asyncio.run(main())
```

## Test

```bash
uv run pytest
```
