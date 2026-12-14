# Implementation steps

Brief, ordered record of how this server was built. Intended for an AI agent
picking up or reproducing the work.

## 1. Read the source material

- Fetched the Free Dictionary API docs (<https://dictionaryapi.dev/>):
  - Single endpoint: `GET https://api.dictionaryapi.dev/api/v2/entries/en/<word>`
  - Success body: a JSON array of entries with `word`, `phonetic`,
    `phonetics[]`, `origin`, `meanings[]` (`partOfSpeech`, `definitions[]`
    with `definition`, `example`, `synonyms`, `antonyms`).
  - Unknown word: HTTP 404 with
    `{"title": "No Definitions Found", "message": ..., "resolution": ...}`.
- Fetched the MCP Python SDK v2 docs (tools, structured output, error
  handling, transports, testing).
- Inspected the local repo and installed SDK (`mcp==2.3.0`) before writing
  code.

## 2. Scaffold and dependencies

- Existing layout: `src/dictionary/`, `pyproject.toml` with a
  `dictionary = "dictionary:main"` script, Python 3.14 via `uv`.
- Added `mcp[cli]` (the v2 SDK) and `httpx2` (the HTTP client the SDK itself
  uses; imported directly, so declared directly) with `uv add`.
- Added `pytest` as a dev dependency.

## 3. Implement the API client

`src/dictionary/server.py`:

- `_entry_url(word)` builds
  `https://api.dictionaryapi.dev/api/v2/entries/en/<word>` and URL-encodes the
  word (`quote(word, safe="")`).
- `_request_entries(client, word)` is the testable core, taking an
  `httpx2.AsyncClient`:
  - HTTP 404 -> `ToolError("No definitions found for ...")` (model can retry
    with another spelling).
  - Any other non-200 -> `ToolError` naming the status code.
  - `httpx2.TimeoutException` / `httpx2.RequestError` -> `ToolError` describing
    the network failure.
  - Invalid JSON or a non-list-of-objects payload -> `ToolError`.
- `_simplify_entry` reduces each API entry to what the tool exposes:
  - `word` kept; `origin` and phonetic metadata (`audio`, `sourceUrl`,
    `license`) dropped.
  - `phonetics` is a deduped list of non-empty `phonetics[].text`, falling back
    to the top-level `phonetic` string when no text exists.
  - Each meaning keeps `partOfSpeech`, every definition, and its own
    `synonyms`/`antonyms`.
  - Each definition keeps `definition`, `example`, `synonyms`, and `antonyms`.
  - Optional values are always present: empty lists when absent, `null` for a
    missing example.
  - Non-dict meanings/definitions and non-string lists are skipped or
    normalized, so malformed upstream data cannot crash the tool.
- `fetch_entries(word)` opens a short-lived `httpx2.AsyncClient` (10 s timeout)
  and calls `_request_entries`. Keeping it separate lets tests patch it without
  touching the network.

## 4. Expose the MCP tool

- `mcp = MCPServer("dictionary", version="0.1.0", instructions=...)`.
- One tool, `search_word`, is an `async def` (it does I/O) with a single
  `word: str` parameter and a `Field` description; the docstring becomes the
  tool description.
- Return type is `list[dict[str, Any]]`, so the SDK publishes an output schema
  wrapped as `{"result": [...]}` and fills both `content` (one text block per
  entry) and `structured_content`. The entries are already simplified by
  `_request_entries`.
- `ToolAnnotations(read_only_hint=True, open_world_hint=True)` because the tool
  reads from an external service.
- Blank input is rejected with `ToolError` before any request is made.
- `src/dictionary/__init__.py` re-exports `mcp`/`search_word` and runs
  `mcp.run()` (stdio) from `main()`, which backs the `dictionary` script entry
  point.

## 5. Test with the in-memory client

`tests/test_server.py`, using `Client(mcp)` (no subprocess or port) and
`httpx2.MockTransport` (no network):

- Tool returns `structured_content == {"result": [entry]}` with already
  simplified entries and strips whitespace from `word`.
- `_request_entries` simplifies a raw payload (deduped phonetics, all
  definitions with examples, default empty lists/null example).
- Phonetic texts are deduped and blank ones ignored; top-level `phonetic` is
  the fallback.
- Missing optional fields become `[]`/`null`, and malformed items are skipped.
- Upstream 404 and other HTTP errors surface as `ToolError`; via the client
  they become `is_error=True` results with the message in `content`.
- Empty input is a tool error.
- Words are URL-encoded in the request path.

`uv run pytest` -> 12 passed.

## 6. Documentation

- Filled in `README.md` (run command, host config, tool reference, example,
  test command).
- Kept this file up to date as each step landed.

## Pitfalls to remember

- The API returns a **list** of entries, not a single object; the 404 body is
  an object with `title`/`message`/`resolution`.
- Synonyms and antonyms exist both per meaning and per definition, so the
  simplified output keeps both rather than merging them.
- The API omits `example`, `synonyms`, and `antonyms` freely; the simplified
  shape still emits `[]`/`null` so consumers see a fixed schema.
- `phonetics[].text` can repeat and some entries only have the top-level
  `phonetic`, hence dedupe plus fallback.
- The SDK requires the tool's input schema to be a JSON object, so a
  list-returning tool is wrapped under `result` in `structured_content`.
- `ToolError` is the right failure mode here: a model can fix a misspelled
  word or retry a transient upstream failure. `MCPError` would hide the
  message from the model.
- `mcp dev` needs `npx` (the Inspector is a Node app); the plain server needs
  only Python.

