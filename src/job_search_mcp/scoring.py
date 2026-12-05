"""Deterministic, offline job-fit scoring (no LLM): skill overlap + title overlap + seniority + location.

Score breakdown (max 100 before penalties):
    skills    60  weighted share of the job's skills found in the profile (title/tag skills weigh 2x)
    title     20  share of meaningful title words that appear in the profile
    seniority 10  job level vs. years of experience stated in the profile
    location  10  no restriction, or the restriction is mentioned in the profile
Red flags subtract points (see RED_FLAGS) and are listed with the evidence text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import Job
from .textutil import html_to_text

# canonical skill -> regex alternatives (lower-case text, word-bounded)
SKILLS: dict[str, list[str]] = {
    # languages
    "python": ["python"], "javascript": ["javascript", "js"], "typescript": ["typescript", "ts"],
    "java": ["java"], "go": ["golang", "go lang"], "rust": ["rust"], "c#": ["c#", "\\.net", "dotnet"],
    "c++": ["c\\+\\+"], "php": ["php"], "ruby": ["ruby", "rails"], "kotlin": ["kotlin"], "swift": ["swift"],
    "sql": ["sql", "postgres(?:ql)?", "mysql", "sqlite"], "bash": ["bash", "shell scripting"],
    # web / backend
    "react": ["react(?:\\.js|js)?"], "vue": ["vue(?:\\.js)?"], "node.js": ["node(?:\\.js|js)?"],
    "django": ["django"], "fastapi": ["fastapi"], "flask": ["flask"], "next.js": ["next\\.?js"],
    "html/css": ["html", "css", "tailwind"], "rest api": ["rest(?:ful)? apis?", "apis?"], "graphql": ["graphql"],
    "webhooks": ["webhooks?"],
    # data / ai
    "machine learning": ["machine learning", "ml"], "llm": ["llms?", "large language models?", "gpt", "claude", "openai", "gemini"],
    "prompt engineering": ["prompt engineering", "prompting", "prompts?"], "rag": ["rag", "retrieval[- ]augmented"],
    "langchain": ["langchain", "llamaindex"], "ai agents": ["ai agents?", "agentic", "agents?"],
    "mcp": ["mcp", "model context protocol"], "pytorch": ["pytorch"], "tensorflow": ["tensorflow"],
    "nlp": ["nlp", "natural language processing"], "computer vision": ["computer vision", "opencv"],
    "data analysis": ["data analysis", "analytics", "pandas"], "etl": ["etl", "data pipelines?"],
    # automation / no-code
    "automation": ["automation", "automations", "automate[ds]?"], "n8n": ["n8n"], "zapier": ["zapier"],
    "make.com": ["make\\.com", "integromat"], "airtable": ["airtable"], "rpa": ["rpa", "uipath"],
    "web scraping": ["web scraping", "scraping", "playwright", "selenium", "puppeteer"],
    "chatbots": ["chatbots?", "telegram bots?", "conversational ai"],
    "crm": ["crm", "hubspot", "salesforce", "gohighlevel"],
    # infra
    "docker": ["docker", "containers?"], "kubernetes": ["kubernetes", "k8s"], "aws": ["aws", "amazon web services", "lambda"],
    "gcp": ["gcp", "google cloud"], "azure": ["azure"], "ci/cd": ["ci/cd", "github actions", "gitlab ci"],
    "linux": ["linux"], "git": ["git", "github"], "cloudflare": ["cloudflare", "workers"], "terraform": ["terraform"],
    # media / marketing
    "video editing": ["video editing", "premiere", "davinci", "capcut", "ffmpeg"], "seo": ["seo"],
    "content creation": ["content creation", "copywriting"], "social media": ["social media", "tiktok", "instagram", "youtube"],
    # product / process
    "agile": ["agile", "scrum"], "project management": ["project management", "jira"], "testing": ["pytest", "unit tests?", "qa", "testing"],
    "english": ["english"],
}
_SKILL_RX = {k: re.compile(r"(?<![a-z0-9])(?:" + "|".join(v) + r")(?![a-z0-9])") for k, v in SKILLS.items()}

# (label, regex on job text, penalty, profile regex that neutralises it or None)
RED_FLAGS: list[tuple[str, re.Pattern, int, re.Pattern | None]] = [
    ("US only", re.compile(r"\b(?:us|usa|u\.s\.)[- ]only\b|must (?:be|reside|live) (?:based )?in the (?:us|united states)|"
                           r"(?:us|united states) (?:citizens?|residents?) only|authori[sz]ed to work in the (?:us|united states)", re.I),
     15, re.compile(r"\b(?:us citizen|green card|based in the us|united states|usa)\b", re.I)),
    ("security clearance", re.compile(r"security clearance|secret clearance|ts/sci", re.I), 15,
     re.compile(r"clearance", re.I)),
    ("degree required", re.compile(r"(?:bachelor'?s?|master'?s?|university|college) degree (?:is )?(?:required|in )|degree required|"
                                   r"\b(?:bs|ba|bsc|ms|msc)\b in computer science", re.I),
     5, re.compile(r"\b(?:bachelor|master|degree|bsc|msc|phd|university)\b", re.I)),
    ("commission only", re.compile(r"commission[- ]only|unpaid|equity[- ]only", re.I), 10, None),
    ("on-site / hybrid", re.compile(r"\b(?:hybrid|on-?site|in-office|relocat(?:e|ion) (?:is )?required)\b", re.I), 5,
     re.compile(r"\brelocat", re.I)),
]

_YEARS_JOB = re.compile(r"(\d{1,2})\s*\+?\s*(?:-\s*\d{1,2}\s*)?(?:years?|yrs?)(?:'|’)?\s*(?:of\s+)?(?:\w+\s+){0,3}?experience", re.I)
_YEARS_PROFILE = re.compile(r"(\d{1,2})\s*\+?\s*(?:years?|yrs?)", re.I)
_LEVELS = [("intern", 0), ("junior", 1), ("entry", 0), ("mid", 3), ("senior", 5), ("lead", 7), ("staff", 8),
           ("principal", 10), ("head of", 10), ("director", 10), ("vp", 12)]
_TITLE_STOP = {"and", "or", "of", "the", "a", "an", "for", "to", "in", "with", "remote", "senior", "junior", "lead",
               "staff", "principal", "mid", "level", "sr", "jr", "i", "ii", "iii", "full", "time", "part", "contract",
               "freelance", "-", "&"}


def extract_skills(text: str) -> set[str]:
    t = (text or "").lower()
    return {k for k, rx in _SKILL_RX.items() if rx.search(t)}


def profile_years(profile: str) -> int | None:
    years = [int(m.group(1)) for m in _YEARS_PROFILE.finditer(profile or "") if int(m.group(1)) < 50]
    return max(years) if years else None


def required_years(text: str) -> int | None:
    ys = [int(m.group(1)) for m in _YEARS_JOB.finditer(text or "") if 0 < int(m.group(1)) < 25]
    return max(ys) if ys else None


def job_level_years(title: str) -> int | None:
    t = (title or "").lower()
    found = [y for word, y in _LEVELS if re.search(rf"\b{word}\b", t)]
    return max(found) if found else None


@dataclass
class FitResult:
    score: int
    verdict: str
    matched_skills: list[str]
    missing_skills: list[str]
    red_flags: list[dict]
    breakdown: dict
    explanation: list[str]

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def score_fit(job: Job, profile_text: str) -> FitResult:
    profile = profile_text or ""
    plow = profile.lower()
    desc = html_to_text(job.description_html)
    head = f"{job.title} {' '.join(job.tags)}"
    full = f"{head}\n{desc}"

    core = extract_skills(head)
    job_skills = core | extract_skills(desc)
    prof_skills = extract_skills(profile)
    expl: list[str] = []

    # skills (60)
    if job_skills:
        weights = {s: (2 if s in core else 1) for s in job_skills}
        got = sum(w for s, w in weights.items() if s in prof_skills)
        skills_pts = 60 * got / sum(weights.values())
    else:
        skills_pts = 30.0
        expl.append("No known skills detected in the posting; skills component set to neutral 30/60.")
    matched = sorted(job_skills & prof_skills, key=lambda s: (s not in core, s))
    missing = sorted(job_skills - prof_skills, key=lambda s: (s not in core, s))

    # title (20)
    words = [w for w in re.findall(r"[a-z0-9+#.]+", job.title.lower()) if w not in _TITLE_STOP and len(w) > 1]
    if words:
        hit = [w for w in words if re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", plow)]
        title_pts = 20 * len(hit) / len(words)
    else:
        title_pts = 10.0

    # seniority (10)
    have = profile_years(profile)
    need = max(filter(None, [required_years(full), job_level_years(job.title)]), default=None)
    red: list[dict] = []
    if need is None:
        sen_pts = 10.0
    elif have is None:
        sen_pts = 5.0
        expl.append(f"Posting implies ~{need} years; profile states no years of experience.")
    elif have >= need:
        sen_pts = 10.0
    else:
        sen_pts = max(0.0, 10 - 3 * (need - have))
        red.append({"flag": f"{need}+ years expected", "evidence": f"profile says {have} years", "penalty": 10})

    # location (10)
    loc = job.location.lower()
    if loc in ("", "worldwide", "anywhere") or "worldwide" in loc or "anywhere" in loc:
        loc_pts = 10.0
    elif any(c.lower() in plow for c in job.countries if len(c) > 2):
        loc_pts = 10.0
    else:
        loc_pts = 3.0
        expl.append(f"Location restricted to: {job.location}.")

    # red flags from text
    us_only_location = re.fullmatch(r"(?:us|usa|u\.s\.|united states)(?:[- ]only)?", loc.strip()) is not None
    for label, rx, penalty, neutral in RED_FLAGS:
        if neutral and neutral.search(profile):
            continue
        m = rx.search(full)
        if m:
            evidence = full[max(0, m.start() - 40): m.end() + 40]
        elif label == "US only" and us_only_location:
            evidence = f"location: {job.location}"
        else:
            continue
        red.append({"flag": label, "evidence": " ".join(evidence.split()), "penalty": penalty})

    raw = skills_pts + title_pts + sen_pts + loc_pts
    penalty = sum(f["penalty"] for f in red)
    score = int(round(max(0.0, min(100.0, raw - penalty))))
    verdict = "strong fit" if score >= 70 else "possible fit" if score >= 45 else "weak fit"

    expl.insert(0, f"Skills {skills_pts:.0f}/60: matched {len(matched)} of {len(job_skills)} detected job skills"
                   + (f" ({', '.join(matched[:8])})" if matched else "") + ".")
    expl.insert(1, f"Title {title_pts:.0f}/20, seniority {sen_pts:.0f}/10, location {loc_pts:.0f}/10.")
    if red:
        expl.append(f"Red flags -{penalty}: " + "; ".join(f["flag"] for f in red) + ".")
    return FitResult(
        score=score, verdict=verdict, matched_skills=matched, missing_skills=missing, red_flags=red,
        breakdown={"skills": round(skills_pts, 1), "title": round(title_pts, 1), "seniority": round(sen_pts, 1),
                   "location": round(loc_pts, 1), "penalties": -penalty},
        explanation=expl,
    )
