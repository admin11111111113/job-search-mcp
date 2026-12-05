"""Job board adapters: one fetcher + one pure normalizer per source.

Normalizers take the raw decoded JSON and return ``list[Job]``; they never touch the network,
which is what makes them unit-testable against the recorded fixtures in ``tests/fixtures``.

Source etiquette:
* Remotive asks for max ~4 requests/day and attribution -> long cache TTL, URL links back.
* Remote OK requires a visible credit + link back -> every job carries ``credit`` and its remoteok.com URL.
* Jobicy asks for credit and to keep the original job URL -> we keep it.
* Remote OK's /api returns the whole recent feed; we fetch it once per TTL and filter client-side.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable
from urllib.parse import quote_plus

import httpx

from .models import Job
from .salary import normalize_period, parse_salary_text

HIMALAYAS_URL = "https://himalayas.app/jobs/api/search"
REMOTIVE_URL = "https://remotive.com/api/remote-jobs"
JOBICY_URL = "https://jobicy.com/api/v2/remote-jobs"
REMOTEOK_URL = "https://remoteok.com/api"

SOURCE_CREDITS = {
    "himalayas": "Himalayas - https://himalayas.app",
    "remotive": "Remotive - https://remotive.com",
    "jobicy": "Jobicy - https://jobicy.com",
    "remoteok": "Remote OK - https://remoteok.com",
}

# ------------------------------------------------------------------ helpers


def _iso_from_epoch(v: Any) -> str | None:
    try:
        return datetime.fromtimestamp(int(v), tz=timezone.utc).isoformat()
    except (TypeError, ValueError, OSError):
        return None


def _iso(v: Any) -> str | None:
    if not v:
        return None
    s = str(v).strip()
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return s
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f > 0 else None


def _location_from_countries(countries: list[str]) -> str:
    if not countries:
        return "Worldwide"
    if len(countries) <= 4:
        return ", ".join(countries)
    return f"{len(countries)} countries ({', '.join(countries[:3])}, ...)"


def _list(v: Any) -> list[str]:
    if not v:
        return []
    if isinstance(v, str):
        return [v]
    return [str(x) for x in v if x]


# ------------------------------------------------------------------ normalizers (pure)


def normalize_himalayas(data: dict) -> list[Job]:
    out = []
    for j in data.get("jobs") or []:
        link = j.get("applicationLink") or j.get("guid") or ""
        clean = link.split("?")[0].rstrip("/")
        slug = clean.split("/jobs/")[-1] if "/jobs/" in clean else clean
        native = f"{j.get('companySlug') or ''}/{slug}".strip("/")
        countries = _list(j.get("locationRestrictions"))
        out.append(Job(
            id=f"himalayas:{native}",
            source="himalayas",
            title=(j.get("title") or "").strip(),
            company=(j.get("companyName") or "").strip(),
            location=_location_from_countries(countries),
            countries=countries,
            salary_min=_num(j.get("minSalary")),
            salary_max=_num(j.get("maxSalary")),
            currency=j.get("currency") if _num(j.get("minSalary")) or _num(j.get("maxSalary")) else None,
            salary_period=normalize_period(j.get("salaryPeriod")) if _num(j.get("minSalary")) or _num(j.get("maxSalary")) else None,
            url=link,
            posted_at=_iso_from_epoch(j.get("pubDate")),
            tags=_list(j.get("categories"))[:8] + _list(j.get("seniority")),
            description_html=j.get("description") or j.get("excerpt") or "",
        ))
    return out


def normalize_remotive(data: dict) -> list[Job]:
    out = []
    for j in data.get("jobs") or []:
        sal = parse_salary_text(j.get("salary"))
        loc = (j.get("candidate_required_location") or "").strip() or "Worldwide"
        out.append(Job(
            id=f"remotive:{j.get('id')}",
            source="remotive",
            title=(j.get("title") or "").strip(),
            company=(j.get("company_name") or "").strip(),
            location=loc,
            countries=[c.strip() for c in loc.split(",") if c.strip()],
            salary_min=sal["min"] if sal else None,
            salary_max=sal["max"] if sal else None,
            currency=sal["currency"] if sal else None,
            salary_period=sal["period"] if sal else None,
            salary_text=(j.get("salary") or None),
            url=j.get("url") or "",
            posted_at=_iso(j.get("publication_date")),
            tags=_list(j.get("tags"))[:10] + ([j["category"]] if j.get("category") else []),
            description_html=j.get("description") or "",
        ))
    return out


def normalize_jobicy(data: dict) -> list[Job]:
    out = []
    for j in data.get("jobs") or []:
        geo = (j.get("jobGeo") or "").strip()
        has_sal = _num(j.get("salaryMin")) or _num(j.get("salaryMax"))
        out.append(Job(
            id=f"jobicy:{j.get('id')}",
            source="jobicy",
            title=(j.get("jobTitle") or "").strip(),
            company=(j.get("companyName") or "").strip(),
            location=geo if geo and geo.lower() != "anywhere" else "Worldwide",
            countries=[c.strip() for c in geo.split(",") if c.strip() and c.strip().lower() != "anywhere"],
            salary_min=_num(j.get("salaryMin")),
            salary_max=_num(j.get("salaryMax")),
            currency=j.get("salaryCurrency") if has_sal else None,
            salary_period=normalize_period(j.get("salaryPeriod")) if has_sal else None,
            url=j.get("url") or "",
            posted_at=_iso(j.get("pubDate")),
            tags=_list(j.get("jobIndustry")) + _list(j.get("jobType")) + ([j["jobLevel"]] if j.get("jobLevel") and j.get("jobLevel") != "Any" else []),
            description_html=j.get("jobDescription") or j.get("jobExcerpt") or "",
        ))
    return out


def normalize_remoteok(data: list) -> list[Job]:
    out = []
    for j in data or []:
        if not isinstance(j, dict) or "id" not in j or not j.get("position"):
            continue  # first element is the legal notice
        loc = (j.get("location") or "").strip() or "Worldwide"
        smin, smax = _num(j.get("salary_min")), _num(j.get("salary_max"))
        out.append(Job(
            id=f"remoteok:{j.get('id')}",
            source="remoteok",
            title=(j.get("position") or "").strip(),
            company=(j.get("company") or "").strip(),
            location=loc,
            countries=[c.strip() for c in re.split(r"[,/]| or ", loc) if c.strip()],
            salary_min=smin,
            salary_max=smax,
            currency="USD" if (smin or smax) else None,
            salary_period="yearly" if (smin or smax) else None,  # Remote OK publishes annual USD
            url=j.get("url") or f"https://remoteok.com/remote-jobs/{j.get('slug', '')}",
            posted_at=_iso(j.get("date")) or _iso_from_epoch(j.get("epoch")),
            tags=_list(j.get("tags")),
            description_html=j.get("description") or "",
        ))
    return out


# ------------------------------------------------------------------ relevance (client-side filtering)

_TOKEN = re.compile(r"[a-z0-9+#.]+")
_STOP = {"and", "or", "the", "a", "an", "of", "for", "in", "to", "with", "remote", "job", "jobs"}


def query_tokens(query: str) -> list[str]:
    return [t.strip(".") for t in _TOKEN.findall((query or "").lower()) if t.strip(".") and t not in _STOP]


def _has(token: str, text: str) -> bool:
    return re.search(rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])", text) is not None


def relevance(job: Job, tokens: list[str]) -> float:
    """0 when no query token appears anywhere; title hits weigh most."""
    if not tokens:
        return 1.0
    title = job.title.lower()
    tags = " ".join(job.tags).lower()
    desc = job.description_html.lower()[:20000]
    score = 0.0
    for t in tokens:
        if _has(t, title):
            score += 3
        elif _has(t, tags):
            score += 2
        elif _has(t, desc):
            score += 0.5
    return score


def matches_query(job: Job, tokens: list[str]) -> bool:
    """Every token must appear in title/tags, or the whole phrase in the description."""
    if not tokens:
        return True
    head = f"{job.title} {' '.join(job.tags)} {job.company}".lower()
    if all(_has(t, head) for t in tokens):
        return True
    phrase = " ".join(tokens)
    return len(tokens) > 1 and phrase in job.description_html.lower()


# ------------------------------------------------------------------ fetchers

Fetcher = Callable[[httpx.AsyncClient, str, "str | None"], Awaitable[list[Job]]]


async def _get_json(client: httpx.AsyncClient, url: str) -> Any:
    r = await client.get(url)
    r.raise_for_status()
    return r.json()


async def fetch_himalayas(client: httpx.AsyncClient, query: str, country: str | None) -> list[Job]:
    url = f"{HIMALAYAS_URL}?q={quote_plus(query)}"
    url += f"&country={quote_plus(country)}" if country else "&worldwide=true"
    return normalize_himalayas(await _get_json(client, url))


async def fetch_remotive(client: httpx.AsyncClient, query: str, country: str | None) -> list[Job]:
    # As of Dec 2026 the free Remotive feed ignores `search` and returns a small, 24h-delayed sample,
    # so we keep the parameter (in case it comes back) and also filter client-side.
    url = f"{REMOTIVE_URL}?search={quote_plus(query)}&limit=100"
    jobs = normalize_remotive(await _get_json(client, url))
    return [j for j in jobs if matches_query(j, query_tokens(query))]


async def fetch_jobicy(client: httpx.AsyncClient, query: str, country: str | None) -> list[Job]:
    # Jobicy's `tag` is a loose filter; we always re-filter client-side with matches_query().
    tokens = query_tokens(query)
    tag = max(tokens, key=len) if tokens else ""
    url = f"{JOBICY_URL}?count=100&tag={quote_plus(tag)}"
    jobs = normalize_jobicy(await _get_json(client, url))
    return [j for j in jobs if matches_query(j, tokens)]


async def fetch_remoteok_feed(client: httpx.AsyncClient) -> list[Job]:
    return normalize_remoteok(await _get_json(client, REMOTEOK_URL))
