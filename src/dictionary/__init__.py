"""Free Dictionary API MCP server."""

from dictionary.server import mcp, search_word

__all__ = ["main", "mcp", "search_word"]


def main() -> None:
    """Run the MCP server over stdio."""
    mcp.run()
