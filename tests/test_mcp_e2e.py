"""End-to-end: spawn the real server over stdio and talk to it with the official MCP client SDK.

* ``test_protocol_offline`` needs no network: handshake, tools/resources/prompts listing, tracker round trip.
* ``test_live_flow`` (marker ``live``) calls the real job boards. Skip with ``-m "not live"`` or
  ``JOB_SEARCH_OFFLINE=1``.
"""

from __future__ import annotations

import json
import os
import socket
import sys
from contextlib import asynccontextmanager
from pathlib import Path

import pytest
from mcp import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

ROOT = Path(__file__).resolve().parents[1]
EXPECTED_TOOLS = {"search_jobs", "get_job", "salary_stats", "score_fit", "track_application", "list_applications"}
PROFILE = ("Python automation developer, 6 years. n8n, Make.com, Zapier, OpenAI and Claude APIs, LLM agents, "
           "RAG, Telegram bots, Docker, Cloudflare Workers, FFmpeg. Based in Vietnam, fluent English.")


def _attr(obj, *names):
    for n in names:  # mcp 2.x uses snake_case, 1.x camelCase
        if hasattr(obj, n):
            return getattr(obj, n)
    return None


def payload(result) -> dict:
    """Structured tool output, falling back to the JSON text block."""
    assert not _attr(result, "is_error", "isError"), result.content[0].text if result.content else result
    data = _attr(result, "structured_content", "structuredContent")
    if isinstance(data, dict) and set(data) == {"result"}:
        data = data["result"]
    if data is None:
        data = json.loads(result.content[0].text)
    return data


@asynccontextmanager
async def mcp_session(db_path: Path):
    env = dict(os.environ)
    env.update({
        "PYTHONPATH": str(ROOT / "src") + os.pathsep + env.get("PYTHONPATH", ""),
        "JOB_SEARCH_DB": str(db_path),
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUTF8": "1",
    })
    params = StdioServerParameters(command=sys.executable, args=["-X", "utf8", "-m", "job_search_mcp"],
                                   env=env, cwd=str(ROOT))
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            yield session


def _online() -> bool:
    if os.environ.get("JOB_SEARCH_OFFLINE") == "1":
        return False
    try:
        socket.create_connection(("himalayas.app", 443), timeout=5).close()
        return True
    except OSError:
        return False


async def test_protocol_offline(tmp_path):
    async with mcp_session(tmp_path / "apps.db") as s:
        tools = {t.name: t for t in (await s.list_tools()).tools}
        assert EXPECTED_TOOLS <= set(tools)
        schema = _attr(tools["search_jobs"], "input_schema", "inputSchema")
        assert schema["required"] == ["query"]
        assert {"query", "remote_only", "country", "limit"} <= set(schema["properties"])

        prompts = {p.name: p for p in (await s.list_prompts()).prompts}
        assert "cover_letter" in prompts
        assert {a.name for a in prompts["cover_letter"].arguments} == {"job_id", "profile"}

        resources = (await s.list_resources()).resources
        assert any(str(r.uri) == "jobs://saved" for r in resources)

        # tracker works without network for ids from other places
        r = payload(await s.call_tool("track_application", {"job_id": "manual:linkedin-123", "status": "applied",
                                                            "note": "referral from Anna"}))
        assert r["status"] == "applied" and r["history"][0]["note"] == "referral from Anna"
        bad = await s.call_tool("track_application", {"job_id": "manual:1", "status": "hired?!"})
        assert _attr(bad, "is_error", "isError")
        lst = payload(await s.call_tool("list_applications", {}))
        assert lst["count"] == 1 and lst["by_status"] == {"applied": 1}

        res = await s.read_resource("jobs://saved")
        saved = json.loads(res.contents[0].text)
        assert saved[0]["job_id"] == "manual:linkedin-123"

        unknown = await s.call_tool("get_job", {"id": "remotive:does-not-exist"})
        assert _attr(unknown, "is_error", "isError")


@pytest.mark.live
async def test_live_flow(tmp_path):
    if not _online():
        pytest.skip("offline (JOB_SEARCH_OFFLINE=1 or no route to the job boards)")
    async with mcp_session(tmp_path / "apps.db") as s:
        found = payload(await s.call_tool("search_jobs", {"query": "ai automation", "limit": 10}))
        ok_sources = [n for n, v in found["sources"].items() if v["ok"]]
        assert len(ok_sources) >= 2, found["sources"]
        assert 1 <= found["returned"] <= 10
        jobs = found["jobs"]
        for j in jobs:
            assert j["id"].split(":")[0] in {"himalayas", "remotive", "jobicy", "remoteok"}
            assert j["title"] and j["url"].startswith("http")
        assert len({j["id"] for j in jobs}) == len(jobs)
        assert any("ai" in j["title"].lower() or "automation" in j["title"].lower() for j in jobs)

        top = jobs[0]
        detail = payload(await s.call_tool("get_job", {"id": top["id"], "max_chars": 1500}))
        assert detail["id"] == top["id"] and len(detail["description"]) > 50 and "<p>" not in detail["description"]

        fit = payload(await s.call_tool("score_fit", {"job_id": top["id"], "profile_text": PROFILE}))
        assert 0 <= fit["score"] <= 100 and fit["verdict"] in {"strong fit", "possible fit", "weak fit"}
        assert fit["matched_skills"] and fit["explanation"]

        stats = payload(await s.call_tool("salary_stats", {"query": "python"}))
        assert stats["unit"] == "USD per month"
        if stats["jobs_with_salary"]:
            assert stats["min"] <= stats["median"] <= stats["max"]

        t = payload(await s.call_tool("track_application", {"job_id": top["id"], "status": "saved", "note": "e2e"}))
        assert t["title"] == top["title"] and t["url"] == top["url"]
        lst = payload(await s.call_tool("list_applications", {"status": "saved"}))
        assert lst["count"] == 1 and lst["applications"][0]["job_id"] == top["id"]

        prompt = await s.get_prompt("cover_letter", {"job_id": top["id"], "profile": PROFILE})
        text = prompt.messages[0].content.text
        assert top["title"] in text and "CANDIDATE PROFILE" in text


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def test_streamable_http_transport(tmp_path):
    """`--http` serves the same server over streamable HTTP (offline: listing + tracker only)."""
    import asyncio
    import subprocess

    try:
        from mcp.client.streamable_http import streamable_http_client as http_client  # mcp >= 2
    except ImportError:  # mcp 1.x
        from mcp.client.streamable_http import streamablehttp_client as http_client

    port = _free_port()
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"), JOB_SEARCH_DB=str(tmp_path / "http.db"), PYTHONUTF8="1")
    proc = subprocess.Popen([sys.executable, "-X", "utf8", "-m", "job_search_mcp", "--http", "--port", str(port)],
                            env=env, cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                if proc.poll() is not None:
                    pytest.fail(proc.stderr.read().decode(errors="replace"))
                await asyncio.sleep(0.1)
        async with http_client(f"http://127.0.0.1:{port}/mcp") as streams:
            read, write = streams[0], streams[1]
            async with ClientSession(read, write) as s:
                await s.initialize()
                assert EXPECTED_TOOLS <= {t.name for t in (await s.list_tools()).tools}
                r = payload(await s.call_tool("track_application", {"job_id": "manual:http", "status": "saved"}))
                assert r["job_id"] == "manual:http"
    finally:
        proc.terminate()
        proc.wait(timeout=10)
