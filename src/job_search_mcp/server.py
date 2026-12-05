"""MCP server definition: tools, resource and prompt."""

from __future__ import annotations

import json
import logging
from typing import Any

try:  # mcp >= 2: FastMCP was renamed to MCPServer
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server  # type: ignore[no-redef]

from . import __version__
from .scoring import score_fit as _score_fit
from .service import JobService
from .store import STATUSES

INSTRUCTIONS = (
    "Remote job search across Himalayas, Remotive, Jobicy and Remote OK. Typical flow: search_jobs -> "
    "get_job for details -> score_fit against the user's profile -> track_application. Job ids look like "
    "'remotive:1749306'. When showing jobs, credit the source board and link to the job URL."
)

# stdout is the MCP channel; keep stderr quiet too (httpx logs every request at INFO).
logging.getLogger("httpx").setLevel(logging.WARNING)

_service: JobService | None = None


def service() -> JobService:
    global _service
    if _service is None:
        _service = JobService()
    return _service


def build_server() -> Any:
    kwargs: dict[str, Any] = {"instructions": INSTRUCTIONS}
    try:
        mcp = _Server("job-search", version=__version__, **kwargs)
    except TypeError:  # mcp 1.x FastMCP has no version kwarg
        mcp = _Server("job-search", **kwargs)

    @mcp.tool()
    async def search_jobs(query: str, remote_only: bool = True, country: str | None = None, limit: int = 20) -> dict:
        """Search remote jobs on Himalayas, Remotive, Jobicy and Remote OK at once.

        Results are normalized, de-duplicated across boards and ranked by relevance then recency.
        Args:
            query: keywords, e.g. "python automation" or "ai engineer".
            remote_only: drop postings that say hybrid / on-site.
            country: keep only jobs open to this country (worldwide jobs always included), e.g. "Germany".
            limit: max jobs returned (1-100).
        The `sources` field reports per-board status, so a failing board never hides the others.
        """
        return await service().search(query, remote_only=remote_only, country=country, limit=limit)

    @mcp.tool()
    async def get_job(id: str, max_chars: int = 8000) -> dict:
        """Full job details with the description converted from HTML to plain text.

        Args:
            id: job id from search_jobs, e.g. "himalayas:acme/senior-python-dev".
            max_chars: truncate the description to this many characters.
        """
        return await service().job_details(id, max_chars=max_chars)

    @mcp.tool()
    async def salary_stats(query: str, country: str | None = None) -> dict:
        """Min / median / max salary in USD per month for jobs matching the query.

        Yearly, weekly, daily and hourly figures are converted to monthly (hourly = full-time 173.3 h/month);
        non-USD currencies use an approximate static FX table. Assumptions are returned with the numbers.
        """
        return await service().salary_stats(query, country=country)

    @mcp.tool()
    async def score_fit(job_id: str, profile_text: str) -> dict:
        """Deterministic 0-100 fit score of a job against a candidate profile (works offline, no LLM).

        Returns matched and missing skills, red flags (US-only, years of experience, degree, clearance,
        on-site) with evidence, and a point breakdown: skills 60, title 20, seniority 10, location 10.
        Args:
            job_id: id from search_jobs.
            profile_text: resume or a few lines about the candidate (skills, years, location).
        """
        svc = service()
        job = await svc.get_job(job_id)
        if job is None:
            raise LookupError(f"Unknown job id {job_id!r}. Run search_jobs first.")
        res = _score_fit(job, profile_text).to_dict()
        res.update({"job_id": job.id, "title": job.title, "company": job.company, "url": job.url})
        return res

    @mcp.tool()
    async def track_application(job_id: str, status: str, note: str = "") -> dict:
        """Create or update an application in the local SQLite tracker.

        Args:
            job_id: id from search_jobs (any string is accepted, e.g. for jobs found elsewhere).
            status: one of saved, applied, interview, offer, rejected, withdrawn, ghosted.
            note: free text; an empty note keeps the previous one. Every change is kept in `history`.
        """
        svc = service()
        job = await svc.get_job(job_id) if ":" in job_id else None
        return svc.store.track(job_id, status, note, job=job)

    @mcp.tool()
    def list_applications(status: str | None = None) -> dict:
        """List tracked applications (newest first), optionally filtered by status."""
        if status and status.lower() not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}")
        apps = service().store.list_applications(status=status)
        counts: dict[str, int] = {}
        for a in apps:
            counts[a["status"]] = counts.get(a["status"], 0) + 1
        return {"count": len(apps), "by_status": counts, "applications": apps}

    @mcp.resource("jobs://saved", name="saved_jobs", description="Tracked job applications as JSON",
                  mime_type="application/json")
    def saved_jobs() -> str:
        return json.dumps(service().store.list_applications(), ensure_ascii=False, indent=2)

    @mcp.prompt()
    def cover_letter(job_id: str, profile: str) -> str:
        """Draft a tailored cover letter for a job using the candidate profile."""
        svc = service()
        job = svc._mem.get(job_id) or svc.store.get_job(job_id)
        if job is None:
            details = f"(Job {job_id} is not cached yet: call the get_job tool first to load its description.)"
            fit_txt = ""
        else:
            from .textutil import html_to_text
            desc = html_to_text(job.description_html)[:3500]
            details = f"Title: {job.title}\nCompany: {job.company}\nLocation: {job.location}\nURL: {job.url}\n\n{desc}"
            fit = _score_fit(job, profile)
            fit_txt = (f"\nDeterministic fit check: score {fit.score}/100 ({fit.verdict}). "
                       f"Matched skills: {', '.join(fit.matched_skills) or 'none'}. "
                       f"Gaps: {', '.join(fit.missing_skills[:6]) or 'none'}. "
                       f"Red flags: {', '.join(f['flag'] for f in fit.red_flags) or 'none'}.\n")
        return (
            "Write a concise cover letter (max 250 words, plain text, no placeholders) for the job below.\n"
            "Rules: lead with the most relevant concrete achievement; mirror 3-4 key requirements from the posting "
            "using the candidate's real experience only (never invent employers, numbers or degrees); address gaps "
            "honestly in one sentence if they matter; end with a short call to action.\n\n"
            f"=== JOB ===\n{details}\n{fit_txt}\n=== CANDIDATE PROFILE ===\n{profile}\n"
        )

    return mcp


mcp = build_server()
