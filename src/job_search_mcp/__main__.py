"""Entry point: `python -m job_search_mcp` (stdio) or `python -m job_search_mcp --http --port 8000`."""

from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="job-search-mcp", description="Job search MCP server")
    p.add_argument("--http", action="store_true", help="serve streamable HTTP instead of stdio")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    args = p.parse_args(argv)

    from .server import mcp

    if not args.http:
        mcp.run()  # stdio
        return
    print(f"job-search-mcp: streamable HTTP on http://{args.host}:{args.port}/mcp", file=sys.stderr)
    try:  # mcp >= 2 takes host/port as run() kwargs
        mcp.run("streamable-http", host=args.host, port=args.port)
    except TypeError:  # mcp 1.x keeps them in settings
        mcp.settings.host = args.host
        mcp.settings.port = args.port
        mcp.run(transport="streamable-http")


if __name__ == "__main__":
    main()
