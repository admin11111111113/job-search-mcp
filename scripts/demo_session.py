"""Record a real MCP session (stdio, official client SDK) into docs/demo_session.md.

    python -X utf8 scripts/demo_session.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "demo_session.md"
PROFILE = ("Python automation developer, 6 years. n8n, Make.com, Zapier, OpenAI and Claude APIs, LLM agents, RAG, "
           "Telegram bots, Docker, Cloudflare Workers, FFmpeg video pipelines. Based in Vietnam, fluent English.")


def _structured(result):
    data = getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
    if data is None and result.content:
        try:
            data = json.loads(result.content[0].text)
        except (ValueError, AttributeError):
            data = result.content[0].text
    return data


def _trim(obj, max_list=3, max_str=220):
    if isinstance(obj, dict):
        return {k: _trim(v, max_list, max_str) for k, v in obj.items()}
    if isinstance(obj, list):
        out = [_trim(x, max_list, max_str) for x in obj[:max_list]]
        if len(obj) > max_list:
            out.append(f"... {len(obj) - max_list} more")
        return out
    if isinstance(obj, str) and len(obj) > max_str:
        return obj[:max_str] + " ...[truncated]"
    return obj


async def main() -> None:
    lines: list[str] = []
    db = Path(tempfile.mkdtemp()) / "demo.db"
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), JOB_SEARCH_DB=str(db), PYTHONUTF8="1")
    params = StdioServerParameters(command=sys.executable, args=["-X", "utf8", "-m", "job_search_mcp"], env=env,
                                   cwd=str(ROOT))

    def section(title: str, call: str, body, ms: int) -> None:
        lines.extend([f"### {title}", "", "```text", call, "```", "",
                      f"Response ({ms} ms, truncated for readability):", "", "```json",
                      json.dumps(body, ensure_ascii=False, indent=2), "```", ""])

    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as s:
            t0 = time.perf_counter()
            init = await s.initialize()
            info = getattr(init, "server_info", None) or getattr(init, "serverInfo", None)
            tools = (await s.list_tools()).tools
            prompts = (await s.list_prompts()).prompts
            resources = (await s.list_resources()).resources
            lines += [
                "# Demo session (recorded)",
                "",
                f"Recorded {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC by `scripts/demo_session.py`: the official MCP "
                "Python client spawns `python -m job_search_mcp` over stdio and calls every tool against the live job boards. "
                "Long lists and descriptions are truncated here; nothing else is edited.",
                "",
                f"**Server:** `{info.name}` v{info.version} - handshake {int((time.perf_counter() - t0) * 1000)} ms",
                "",
                f"**Tools ({len(tools)}):** " + ", ".join(f"`{t.name}`" for t in tools),
                "",
                f"**Prompts:** " + ", ".join(f"`{p.name}`" for p in prompts)
                + f" - **Resources:** " + ", ".join(f"`{r.uri}`" for r in resources),
                "",
            ]

            async def call(title, name, args, trim=None):
                t = time.perf_counter()
                res = await s.call_tool(name, args)
                ms = int((time.perf_counter() - t) * 1000)
                data = _structured(res)
                section(title, f"{name}({json.dumps(args, ensure_ascii=False)})", trim(data) if trim else _trim(data), ms)
                return data

            found = await call("1. Search four boards at once", "search_jobs", {"query": "ai automation", "limit": 5},
                               trim=lambda d: {**_trim({k: v for k, v in d.items() if k != "jobs"}),
                                               "jobs": [_trim(j, 4) for j in d["jobs"]]})
            top = found["jobs"][0]["id"]
            await call("2. Read one posting (HTML converted to text)", "get_job", {"id": top, "max_chars": 600})
            await call("3. Score fit against a profile (deterministic, offline)", "score_fit",
                       {"job_id": top, "profile_text": PROFILE}, trim=lambda d: _trim(d, 8))
            await call("4. Salary statistics", "salary_stats", {"query": "python"},
                       trim=lambda d: _trim(d, 6))
            await call("5. Track the application", "track_application",
                       {"job_id": top, "status": "applied", "note": "Sent CV + Loom demo"})
            await call("6. List tracked applications", "list_applications", {})

            t = time.perf_counter()
            res = await s.read_resource("jobs://saved")
            section("7. Read resource jobs://saved", "read_resource('jobs://saved')",
                    _trim(json.loads(res.contents[0].text)), int((time.perf_counter() - t) * 1000))

            t = time.perf_counter()
            p = await s.get_prompt("cover_letter", {"job_id": top, "profile": PROFILE})
            text = p.messages[0].content.text
            lines += ["### 8. Prompt cover_letter", "", "```text",
                      f"get_prompt('cover_letter', job_id={top!r}, profile=...)", "```", "",
                      f"Rendered prompt ({int((time.perf_counter() - t) * 1000)} ms, first 900 chars):", "", "```text",
                      text[:900] + (" ...[truncated]" if len(text) > 900 else ""), "```", ""]

    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {OUT} ({len(lines)} lines)")


if __name__ == "__main__":
    asyncio.run(main())
