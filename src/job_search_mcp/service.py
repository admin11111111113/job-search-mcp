"""Search orchestration: concurrent fetch, per-source error isolation, cache, dedupe, filters, stats."""

from __future__ import annotations

import asyncio
import os
import re
import time
from typing import Any

import httpx

from . import USER_AGENT
from . import sources as src
from .cache import TTLCache
from .models import Job
from .salary import FX_TO_USD, HOURS_PER_MONTH, median, to_usd_monthly
from .store import Store
from .textutil import html_to_text

ALL_SOURCES = ("himalayas", "remotive", "jobicy", "remoteok")
SOURCE_PRIORITY = {s: i for i, s in enumerate(ALL_SOURCES)}
_NOT_REMOTE = re.compile(r"\b(?:hybrid|on-?site|in[- ]office)\b", re.I)
_WORLDWIDE = re.compile(r"worldwide|anywhere|global", re.I)
_COUNTRY_ALIASES = {
    "us": ["usa", "united states", "us", "u.s.", "america", "north america", "americas"],
    "usa": ["usa", "united states", "us", "u.s.", "america", "north america", "americas"],
    "united states": ["usa", "united states", "us", "u.s.", "america", "north america", "americas"],
    "uk": ["uk", "united kingdom", "great britain", "england", "europe", "emea"],
    "united kingdom": ["uk", "united kingdom", "great britain", "england", "europe", "emea"],
}
_EUROPE = {"germany", "france", "spain", "italy", "netherlands", "poland", "portugal", "ireland", "sweden", "austria",
           "belgium", "czechia", "denmark", "finland", "greece", "romania", "norway", "switzerland", "ukraine"}
_APAC = {"vietnam", "thailand", "philippines", "indonesia", "malaysia", "singapore", "india", "japan", "australia"}


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def country_matches(job: Job, country: str) -> bool:
    c = country.strip().lower()
    loc = job.location.lower()
    if job.location == "Worldwide" or _WORLDWIDE.search(loc):
        return True
    names = set(_COUNTRY_ALIASES.get(c, [c]))
    if c in _EUROPE:
        names |= {"europe", "eu", "emea", "european timezones"}
    if c in _APAC:
        names |= {"apac", "asia"}
    hay = [x.lower() for x in job.countries] + [loc]
    return any(re.search(rf"(?<![a-z]){re.escape(n)}(?![a-z])", h) for n in names for h in hay)


class JobService:
    def __init__(self, store: Store | None = None, *, ttl: float | None = None,
                 timeout: float | None = None, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.store = store or Store()
        self.cache = TTLCache(ttl=ttl if ttl is not None else _env_float("JOB_SEARCH_CACHE_TTL", 1800))
        self.timeout = timeout if timeout is not None else _env_float("JOB_SEARCH_TIMEOUT", 15)
        self.source_deadline = self.timeout + 5  # hard cap per board (HTTP timeout + parsing)
        self._transport = transport  # injectable for tests
        self._mem: dict[str, Job] = {}
        disabled = {s.strip() for s in os.environ.get("JOB_SEARCH_DISABLE_SOURCES", "").split(",") if s.strip()}
        self.sources = [s for s in ALL_SOURCES if s not in disabled]

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            timeout=httpx.Timeout(self.timeout, connect=min(5.0, self.timeout)),
            follow_redirects=True,
            transport=self._transport,
        )

    # ------------------------------------------------------------ fetching

    async def _fetch_source(self, client: httpx.AsyncClient, name: str, query: str,
                            country: str | None) -> tuple[list[Job], bool]:
        """Returns (jobs, served_from_cache)."""
        tokens = src.query_tokens(query)
        if name == "remoteok":
            feed = self.cache.get(("remoteok", "feed"))
            hit = feed is not None
            if feed is None:
                feed = await src.fetch_remoteok_feed(client)
                self.cache.set(("remoteok", "feed"), feed)
            return [j for j in feed if src.matches_query(j, tokens)], hit
        key = (name, query.lower().strip(), (country or "").lower())
        # Remotive asks for <= 4 calls/day: cache it for at least 6 hours.
        ttl = max(self.cache.ttl, 6 * 3600) if name == "remotive" else None
        cached = self.cache.get(key, ttl=ttl)
        if cached is not None:
            return cached, True
        fetcher = {"himalayas": src.fetch_himalayas, "remotive": src.fetch_remotive, "jobicy": src.fetch_jobicy}[name]
        jobs = await fetcher(client, query, country)
        self.cache.set(key, jobs)
        return jobs, False

    async def _gather(self, query: str, country: str | None) -> tuple[list[Job], dict[str, Any]]:
        report: dict[str, Any] = {}

        async def run(name: str, client: httpx.AsyncClient) -> list[Job]:
            t0 = time.perf_counter()
            try:
                jobs, hit = await asyncio.wait_for(self._fetch_source(client, name, query, country), self.source_deadline)
                report[name] = {"ok": True, "count": len(jobs), "ms": int((time.perf_counter() - t0) * 1000),
                                "cached": hit}
                return jobs
            except Exception as e:  # isolate: one broken board never breaks the search
                msg = f"{type(e).__name__}: {e}".strip()
                if isinstance(e, asyncio.TimeoutError):
                    msg = f"timeout after {self.source_deadline:g}s"
                report[name] = {"ok": False, "count": 0, "error": msg[:200],
                                "ms": int((time.perf_counter() - t0) * 1000)}
                return []

        async with self._client() as client:
            results = await asyncio.gather(*(run(n, client) for n in self.sources))
        return [j for batch in results for j in batch], {n: report[n] for n in self.sources}

    # ------------------------------------------------------------ public API

    def remember(self, jobs: list[Job]) -> None:
        for j in jobs:
            self._mem[j.id] = j
        if jobs:
            self.store.save_jobs(jobs)

    @staticmethod
    def dedupe(jobs: list[Job]) -> list[Job]:
        jobs = sorted(jobs, key=lambda j: SOURCE_PRIORITY.get(j.source, 99))
        seen: dict[str, Job] = {}
        for j in jobs:
            k = j.dedupe_key()
            if k in seen:
                keep = seen[k]
                if j.url and j.url not in keep.also_on and j.url != keep.url:
                    keep.also_on.append(j.url)
                if keep.salary_min is None and keep.salary_max is None and (j.salary_min or j.salary_max):
                    keep.salary_min, keep.salary_max = j.salary_min, j.salary_max
                    keep.currency, keep.salary_period = j.currency, j.salary_period
                if len(j.description_html) > len(keep.description_html):
                    keep.description_html = j.description_html
                continue
            seen[k] = j
        return list(seen.values())

    @staticmethod
    def filter_and_rank(jobs: list[Job], query: str, remote_only: bool, country: str | None) -> list[Job]:
        tokens = src.query_tokens(query)
        out = []
        for j in jobs:
            if remote_only and (_NOT_REMOTE.search(j.title) or _NOT_REMOTE.search(j.location)):
                continue
            if country and not country_matches(j, country):
                continue
            rel = src.relevance(j, tokens)
            if tokens and rel == 0:
                continue
            out.append((rel, j.posted_at or "", j))
        out.sort(key=lambda t: (t[0], t[1]), reverse=True)
        return [j for _, _, j in out]

    async def search(self, query: str, remote_only: bool = True, country: str | None = None,
                     limit: int = 20) -> dict[str, Any]:
        query = (query or "").strip()
        if not query:
            raise ValueError("query must not be empty")
        limit = max(1, min(int(limit or 20), 100))
        raw, report = await self._gather(query, country)
        unique = self.dedupe(raw)
        ranked = self.filter_and_rank(unique, query, remote_only, country)
        self.remember(ranked)
        used = [s for s in self.sources if report.get(s, {}).get("count")]
        return {
            "query": query,
            "total_found": len(ranked),
            "returned": min(limit, len(ranked)),
            "duplicates_removed": len(raw) - len(unique),
            "sources": report,
            "jobs": [j.public() for j in ranked[:limit]],
            "attribution": [src.SOURCE_CREDITS[s] for s in used],
        }

    async def get_job(self, job_id: str) -> Job | None:
        job = self._mem.get(job_id) or self.store.get_job(job_id)
        if job is None and job_id.startswith("remoteok:"):
            # Remote OK serves its whole feed, so an id seen earlier can be re-resolved directly.
            async with self._client() as client:
                feed = await src.fetch_remoteok_feed(client)
            self.cache.set(("remoteok", "feed"), feed)
            job = next((j for j in feed if j.id == job_id), None)
            if job:
                self.remember([job])
        return job

    async def job_details(self, job_id: str, max_chars: int = 8000) -> dict[str, Any]:
        job = await self.get_job(job_id)
        if job is None:
            raise LookupError(f"Unknown job id {job_id!r}. Run search_jobs first; ids look like 'remotive:1749306'.")
        text = html_to_text(job.description_html)
        d = job.public()
        d.update({
            "salary_text": job.salary_text,
            "countries": job.countries,
            "description": text[:max_chars] + ("\n...[truncated]" if len(text) > max_chars else ""),
            "description_chars": len(text),
            "source_credit": src.SOURCE_CREDITS.get(job.source),
        })
        return d

    async def salary_stats(self, query: str, country: str | None = None, remote_only: bool = True) -> dict[str, Any]:
        res = await self.search(query, remote_only=remote_only, country=country, limit=100)
        ids = [j["id"] for j in res["jobs"]]
        lows, highs, mids, by_source, skipped = [], [], [], {}, 0
        for jid in ids:
            j = self._mem[jid]
            if j.salary_min is None and j.salary_max is None:
                continue
            lo = to_usd_monthly(j.salary_min or j.salary_max, j.currency, j.salary_period)
            hi = to_usd_monthly(j.salary_max or j.salary_min, j.currency, j.salary_period)
            if lo is None or hi is None:
                skipped += 1
                continue
            lows.append(lo)
            highs.append(hi)
            mids.append((lo + hi) / 2)
            by_source.setdefault(j.source, []).append((lo + hi) / 2)
        n = len(mids)
        return {
            "query": query,
            "unit": "USD per month",
            "jobs_considered": len(ids),
            "jobs_with_salary": n,
            "skipped_unconvertible": skipped,
            "min": round(min(lows), 0) if n else None,
            "median": round(median(mids), 0) if n else None,
            "max": round(max(highs), 0) if n else None,
            "median_by_source": {s: round(median(v), 0) for s, v in by_source.items()},
            "assumptions": [
                "Each job contributes the midpoint of its range to the median; min/max use range ends.",
                "yearly/12, weekly*52/12, daily*21.67, hourly*%.2f (40h x 52w / 12, full-time equivalent)." % HOURS_PER_MONTH,
                "Missing period is inferred from magnitude (<500 hourly, <25k monthly, else yearly).",
                "Non-USD converted with a static approximate FX table (%d currencies); unknown currencies skipped." % len(FX_TO_USD),
                "Values outside 200..100,000 USD/month are treated as data errors and skipped.",
                "Only postings that publish a salary are counted, which skews toward US/EU companies.",
            ],
            "sources": res["sources"],
        }
