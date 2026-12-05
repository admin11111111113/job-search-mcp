"""Offline unit tests. All HTTP is served from tests/fixtures (recorded from the real APIs)."""

from __future__ import annotations

import json

import httpx
import pytest

from conftest import load_fixture
from job_search_mcp import USER_AGENT
from job_search_mcp import sources as src
from job_search_mcp.cache import TTLCache
from job_search_mcp.models import Job
from job_search_mcp.salary import median, parse_salary_text, to_usd_monthly
from job_search_mcp.scoring import extract_skills, profile_years, required_years, score_fit
from job_search_mcp.service import JobService, country_matches
from job_search_mcp.store import Store
from job_search_mcp.textutil import html_to_text

PUBLIC_KEYS = {"id", "source", "title", "company", "location", "salary_min", "salary_max", "currency", "url",
               "posted_at", "tags"}


# --------------------------------------------------------------------------- normalization

@pytest.mark.parametrize("name,fn,expected", [
    ("himalayas", src.normalize_himalayas, 20),
    ("remotive", src.normalize_remotive, 16),
    ("jobicy", src.normalize_jobicy, 30),
    ("remoteok", src.normalize_remoteok, 39),  # 40 elements minus the legal notice
])
def test_normalizers_produce_complete_jobs(name, fn, expected):
    jobs = fn(load_fixture(name))
    assert len(jobs) == expected
    ids = [j.id for j in jobs]
    assert len(set(ids)) == len(ids), "ids must be unique within a source"
    for j in jobs:
        assert j.id.startswith(f"{name}:") and j.source == name
        assert j.title and j.company and j.location
        assert j.url.startswith("https://")
        assert j.posted_at and j.posted_at[:2] == "20"
        assert PUBLIC_KEYS <= set(j.public())
        if j.salary_min is not None:
            assert j.currency and j.salary_period in {"hourly", "daily", "weekly", "monthly", "yearly"}
            assert j.salary_max is None or j.salary_max >= j.salary_min
        json.dumps(j.public())  # serializable


def test_himalayas_specific_fields():
    jobs = {j.id: j for j in src.normalize_himalayas(load_fixture("himalayas"))}
    j = jobs["himalayas:kreative-media/ai-automation-expert-n8n-make-zapier-ai-agents"]
    assert (j.salary_min, j.salary_max, j.currency, j.salary_period) == (84000, 132000, "USD", "yearly")
    assert j.location == "Worldwide"
    assert j.posted_at == "2026-11-08T04:26:48+00:00"
    assert "?" not in j.id  # utm query string stripped from the id
    no_salary = jobs["himalayas:healthhue/senior-ai-automation-platform-architect"]
    assert no_salary.salary_min is None and no_salary.currency is None and no_salary.salary_period is None


def test_remotive_parses_free_text_salary():
    jobs = {j.id: j for j in src.normalize_remotive(load_fixture("remotive"))}
    assert (jobs["remotive:2091165"].salary_min, jobs["remotive:2091165"].salary_period) == (3500, "monthly")
    assert (jobs["remotive:2091179"].salary_min, jobs["remotive:2091179"].salary_max) == (57000, 67000)
    assert jobs["remotive:1185979"].salary_period == "hourly"
    assert jobs["remotive:1680495"].salary_min == 35300  # European decimal comma "$35,3k"
    assert jobs["remotive:2091212"].salary_min is None


def test_jobicy_and_remoteok_fields():
    jb = {j.id: j for j in src.normalize_jobicy(load_fixture("jobicy"))}
    assert (jb["jobicy:159011"].currency, jb["jobicy:159011"].location) == ("EUR", "Germany")
    ro = {j.id: j for j in src.normalize_remoteok(load_fixture("remoteok"))}
    j = ro["remoteok:1138555"]
    assert j.location == "US Only" and j.salary_period == "yearly" and j.currency == "USD"
    assert j.public()["credit"].startswith("Job via Remote OK")
    assert "remoteok.com" in j.url.lower()


def test_html_to_text():
    html = "<h3>About</h3><p>We&nbsp;build <b>AI</b> agents.</p><ul><li>Python</li><li>n8n</li></ul><script>x()</script>"
    text = html_to_text(html)
    assert text.startswith("About\n")
    assert "We build AI agents." in text
    assert "- Python" in text and "- n8n" in text
    assert "x()" not in text and "<" not in text
    assert html_to_text(None) == "" and html_to_text("plain &amp; simple") == "plain & simple"


# --------------------------------------------------------------------------- dedupe / filters

def _job(**kw) -> Job:
    base = dict(id="x:1", source="remotive", title="Python Developer", company="Acme", location="Worldwide",
                url="https://example.com/1", posted_at="2026-12-01T00:00:00+00:00")
    base.update(kw)
    return Job(**base)


def test_dedupe_across_sources_keeps_priority_and_merges():
    a = _job(id="remoteok:9", source="remoteok", company="Acme Inc.", title="Python  Developer",
             url="https://remoteok.com/9", salary_min=100000, salary_max=120000, currency="USD", salary_period="yearly")
    b = _job(id="himalayas:acme/python-dev", source="himalayas", url="https://himalayas.app/x", description_html="<p>long</p>" * 5)
    c = _job(id="jobicy:5", source="jobicy", title="Data Engineer", url="https://jobicy.com/5")
    out = JobService.dedupe([a, b, c])
    assert [j.id for j in out] == ["himalayas:acme/python-dev", "jobicy:5"]
    kept = out[0]
    assert kept.also_on == ["https://remoteok.com/9"]
    assert kept.salary_min == 100000  # salary borrowed from the duplicate


def test_filter_and_rank():
    jobs = [
        _job(id="a", title="Office Manager", tags=["admin"], posted_at="2026-12-04T00:00:00+00:00"),
        _job(id="b", title="Python Automation Engineer", posted_at="2026-11-01T00:00:00+00:00"),
        _job(id="c", title="Hybrid Python Developer", posted_at="2026-12-03T00:00:00+00:00"),
        _job(id="d", title="Backend Engineer", tags=["python"], posted_at="2026-12-05T00:00:00+00:00"),
    ]
    ranked = JobService.filter_and_rank(jobs, "python automation", remote_only=True, country=None)
    assert [j.id for j in ranked] == ["b", "d"]  # a irrelevant, c hybrid; title hits outrank tag hits
    assert "c" in [j.id for j in JobService.filter_and_rank(jobs, "python", remote_only=False, country=None)]


def test_country_matching():
    assert country_matches(_job(location="Worldwide"), "Vietnam")
    assert country_matches(_job(location="US Only", countries=["US Only"]), "USA")
    assert not country_matches(_job(location="US Only", countries=["US Only"]), "Germany")
    assert country_matches(_job(location="Europe, EMEA", countries=["Europe", "EMEA"]), "Germany")
    assert country_matches(_job(location="APAC", countries=["APAC"]), "Vietnam")


def test_query_matching_is_word_bounded():
    toks = src.query_tokens("AI automation")
    assert toks == ["ai", "automation"]
    assert src.matches_query(_job(title="AI Automation Specialist"), toks)
    assert not src.matches_query(_job(title="Maintenance Technician", tags=["automation"]), toks)  # "ai" in "maintenance"


# --------------------------------------------------------------------------- salary

@pytest.mark.parametrize("text,expected", [
    ("$20k -$35k", (20000, 35000, "USD", "yearly")),
    ("$3.5k–$5k/month", (3500, 5000, "USD", "monthly")),
    ("$14/hour", (14, 14, "USD", "hourly")),
    ("$50-$75 /hour", (50, 75, "USD", "hourly")),
    ("$35,3k- $52k", (35300, 52000, "USD", "yearly")),
    ("€60,000 - 70,000 per year", (60000, 70000, "EUR", "yearly")),
    ("$50-75k", (50000, 75000, "USD", "yearly")),
    ("£4,000 a month", (4000, 4000, "GBP", "monthly")),
    ("OTE $25k - $35k", (25000, 35000, "USD", "yearly")),
])
def test_parse_salary_text(text, expected):
    r = parse_salary_text(text)
    assert (r["min"], r["max"], r["currency"], r["period"]) == expected


@pytest.mark.parametrize("text", ["", None, "Competitive", "DOE"])
def test_parse_salary_text_none(text):
    assert parse_salary_text(text) is None


def test_to_usd_monthly_conversions():
    assert to_usd_monthly(120000, "USD", "yearly") == 10000
    assert to_usd_monthly(50, "USD", "hourly") == pytest.approx(8666.67, abs=0.01)
    assert to_usd_monthly(5000, "USD", "monthly") == 5000
    assert to_usd_monthly(1000, "USD", "weekly") == pytest.approx(4333.33, abs=0.01)
    assert to_usd_monthly(100000, "EUR", "annual") == pytest.approx(9000, abs=0.01)
    assert to_usd_monthly(60000, None, None) == 5000  # USD default, period inferred yearly
    assert to_usd_monthly(40, "USD", None) == pytest.approx(6933.33, abs=0.01)  # inferred hourly
    assert to_usd_monthly(5000, "XYZ", "monthly") is None  # unknown currency
    assert to_usd_monthly(5, "USD", "monthly") is None  # outside sane band
    assert to_usd_monthly(None, "USD", "yearly") is None


def test_fx_override_env(monkeypatch):
    monkeypatch.setenv("JOB_SEARCH_FX", '{"VND": 0.00004}')
    assert to_usd_monthly(50_000_000, "VND", "monthly") == 2000


def test_median():
    assert median([]) is None
    assert median([3, 1, 2]) == 2
    assert median([4, 1, 3, 2]) == 2.5


# --------------------------------------------------------------------------- scoring

AUTOMATION_JOB = _job(
    id="t:1", title="Senior AI Automation Engineer", tags=["python", "n8n", "llm"],
    location="US Only", countries=["US Only"],
    description_html=("<p>Build AI agents with Python, n8n and Zapier. Integrate REST APIs and webhooks. "
                      "Experience with Docker and AWS. 7+ years of experience. Bachelor's degree required.</p>"),
)
PROFILE = ("Automation engineer, 4 years of experience. Python, n8n, Make.com, OpenAI and Claude APIs, "
           "LLM agents, Docker, Telegram bots. Based in Vietnam.")


def test_score_fit_is_deterministic_and_explained():
    r1 = score_fit(AUTOMATION_JOB, PROFILE)
    r2 = score_fit(AUTOMATION_JOB, PROFILE)
    assert r1.to_dict() == r2.to_dict()
    assert 0 <= r1.score <= 100
    assert {"python", "n8n", "llm", "docker", "ai agents", "automation"} <= set(r1.matched_skills)
    assert {"zapier", "aws", "webhooks"} <= set(r1.missing_skills)
    flags = {f["flag"] for f in r1.red_flags}
    assert {"US only", "degree required", "7+ years expected"} <= flags
    assert all(f["evidence"] for f in r1.red_flags)
    assert r1.breakdown["penalties"] == -(15 + 5 + 10)
    assert any("Skills" in line for line in r1.explanation)


def test_score_fit_profile_neutralises_flags_and_ranks_better_candidate_higher():
    strong = PROFILE.replace("4 years", "8 years").replace("Based in Vietnam.", "US citizen. BSc degree.") + \
        " Zapier, AWS, webhooks, REST APIs."
    weak = "Graphic designer. Photoshop, Illustrator. 2 years."
    s, w = score_fit(AUTOMATION_JOB, strong), score_fit(AUTOMATION_JOB, weak)
    assert s.red_flags == []
    assert s.score >= 85 and s.verdict == "strong fit"
    assert w.score < 30 and w.verdict == "weak fit"
    assert s.score > score_fit(AUTOMATION_JOB, PROFILE).score > w.score


def test_score_fit_on_recorded_jobs():
    jobs = {j.id: j for j in src.normalize_himalayas(load_fixture("himalayas"))}
    j = jobs["himalayas:kreative-media/ai-automation-expert-n8n-make-zapier-ai-agents"]
    r = score_fit(j, "6 years Python, n8n, Make.com, Zapier, AI agents, LLM APIs, Docker. Fluent English.")
    assert r.score >= 60 and {"n8n", "zapier", "ai agents", "python"} <= set(r.matched_skills)


def test_skill_and_years_extraction():
    assert {"python", "llm", "rag", "c++"} <= extract_skills("Python, LLMs, RAG pipelines and C++")
    assert "go" not in extract_skills("you will go above and beyond")
    assert profile_years("5 years Python, 2 yrs React") == 5
    assert required_years("Requires 3-5 years of professional experience") == 3
    assert required_years("5+ years’ experience in Python") == 5
    assert required_years("no requirement") is None


# --------------------------------------------------------------------------- tracker

def test_tracker_roundtrip(tmp_path):
    store = Store(tmp_path / "apps.db")
    job = _job(id="remotive:42", title="Automation Dev", company="Acme")
    store.save_jobs([job])
    assert store.get_job("remotive:42").title == "Automation Dev"

    a = store.track("remotive:42", "saved", "looks good", job=job)
    assert a["status"] == "saved" and a["title"] == "Automation Dev" and len(a["history"]) == 1
    a = store.track("remotive:42", "Applied", "")  # case-insensitive, empty note keeps the old one
    assert a["status"] == "applied" and a["note"] == "looks good" and len(a["history"]) == 2
    store.track("manual:1", "interview", "found on LinkedIn")

    assert len(store.list_applications()) == 2
    assert [x["job_id"] for x in store.list_applications(status="interview")] == ["manual:1"]
    with pytest.raises(ValueError):
        store.track("remotive:42", "hired?!")

    # persisted across instances
    assert Store(tmp_path / "apps.db").get_application("remotive:42")["status"] == "applied"


def test_db_path_from_env(tmp_path, monkeypatch):
    monkeypatch.setenv("JOB_SEARCH_DB", str(tmp_path / "sub" / "x.db"))
    Store().track("a:1", "saved")
    assert (tmp_path / "sub" / "x.db").exists()


# --------------------------------------------------------------------------- cache

def test_ttl_cache_expiry_and_eviction():
    now = [0.0]
    c = TTLCache(ttl=10, maxsize=2, clock=lambda: now[0])
    c.set("a", 1)
    assert c.get("a") == 1
    now[0] = 11
    assert c.get("a") is None
    c.set("a", 1); now[0] = 12; c.set("b", 2); now[0] = 13; c.set("c", 3)
    assert c.get("a") is None and c.get("b") == 2 and c.get("c") == 3
    assert c.get("b", ttl=0.5) is None  # per-call TTL override


# --------------------------------------------------------------------------- service over a mock transport

def _fixture_transport(fail: set[str] = frozenset(), calls: list | None = None) -> httpx.MockTransport:
    hosts = {"himalayas.app": "himalayas", "remotive.com": "remotive", "jobicy.com": "jobicy", "remoteok.com": "remoteok"}

    def handler(request: httpx.Request) -> httpx.Response:
        name = hosts[request.url.host]
        if calls is not None:
            calls.append((name, str(request.url), request.headers.get("user-agent")))
        if name in fail:
            return httpx.Response(503, text="maintenance")
        return httpx.Response(200, json=load_fixture(name))

    return httpx.MockTransport(handler)


async def test_search_end_to_end_offline(tmp_path):
    calls: list = []
    svc = JobService(Store(tmp_path / "db.sqlite"), transport=_fixture_transport(calls=calls))
    res = await svc.search("ai automation", limit=10)
    assert set(res["sources"]) == {"himalayas", "remotive", "jobicy", "remoteok"}
    assert all(s["ok"] for s in res["sources"].values())
    assert res["returned"] == len(res["jobs"]) <= 10 and res["total_found"] >= res["returned"]
    assert res["jobs"][0]["title"].lower().count("automation") >= 1
    assert all(ua == USER_AGENT for _, _, ua in calls)
    assert len({j["id"] for j in res["jobs"]}) == len(res["jobs"])

    # second identical search is served from cache: no new HTTP calls
    n = len(calls)
    res2 = await svc.search("ai automation", limit=10)
    assert len(calls) == n and all(s["cached"] for s in res2["sources"].values())

    # get_job works from memory and, after a restart, from SQLite
    jid = res["jobs"][0]["id"]
    d = await svc.job_details(jid, max_chars=200)
    assert d["description"] and len(d["description"]) <= 200 + len("\n...[truncated]")
    fresh = JobService(Store(tmp_path / "db.sqlite"), transport=_fixture_transport())
    assert (await fresh.get_job(jid)).id == jid
    with pytest.raises(LookupError):
        await svc.job_details("himalayas:does-not-exist")


async def test_one_failing_source_does_not_break_search(tmp_path):
    svc = JobService(Store(tmp_path / "db.sqlite"), transport=_fixture_transport(fail={"himalayas", "remoteok"}))
    res = await svc.search("engineer", limit=50)
    assert res["sources"]["himalayas"]["ok"] is False and "503" in res["sources"]["himalayas"]["error"]
    assert res["sources"]["remoteok"]["ok"] is False
    assert res["sources"]["jobicy"]["ok"] is True
    assert res["jobs"] and {j["source"] for j in res["jobs"]} <= {"remotive", "jobicy"}


async def test_timeout_is_isolated(tmp_path):
    import asyncio

    async def slow(request):
        if request.url.host == "jobicy.com":
            await asyncio.sleep(5)
        return httpx.Response(200, json=load_fixture({"himalayas.app": "himalayas", "remotive.com": "remotive",
                                                      "jobicy.com": "jobicy", "remoteok.com": "remoteok"}[request.url.host]))

    svc = JobService(Store(tmp_path / "db.sqlite"), transport=httpx.MockTransport(slow), timeout=0.2)
    svc.source_deadline = 0.3
    res = await svc.search("automation")
    assert res["sources"]["jobicy"]["ok"] is False and "timeout" in res["sources"]["jobicy"]["error"]
    assert res["sources"]["himalayas"]["ok"] is True


async def test_salary_stats_offline(tmp_path):
    svc = JobService(Store(tmp_path / "db.sqlite"), transport=_fixture_transport())
    st = await svc.salary_stats("ai")
    assert st["unit"] == "USD per month"
    assert st["jobs_with_salary"] >= 3
    assert 200 <= st["min"] <= st["median"] <= st["max"] <= 100_000
    assert len(st["assumptions"]) >= 4


async def test_disable_sources_env(tmp_path, monkeypatch):
    monkeypatch.setenv("JOB_SEARCH_DISABLE_SOURCES", "remoteok,remotive")
    svc = JobService(Store(tmp_path / "db.sqlite"), transport=_fixture_transport())
    res = await svc.search("automation")
    assert set(res["sources"]) == {"himalayas", "jobicy"}
