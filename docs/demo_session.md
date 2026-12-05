# Demo session (recorded)

Recorded 2026-12-05 08:03 UTC by `scripts/demo_session.py`: the official MCP Python client spawns `python -m job_search_mcp` over stdio and calls every tool against the live job boards. Long lists and descriptions are truncated here; nothing else is edited.

**Server:** `job-search` v0.1.0 - handshake 4610 ms

**Tools (6):** `search_jobs`, `get_job`, `salary_stats`, `score_fit`, `track_application`, `list_applications`

**Prompts:** `cover_letter` - **Resources:** `jobs://saved`

### 1. Search four boards at once

```text
search_jobs({"query": "ai automation", "limit": 5})
```

Response (3557 ms, truncated for readability):

```json
{
  "query": "ai automation",
  "total_found": 24,
  "returned": 5,
  "duplicates_removed": 0,
  "sources": {
    "himalayas": {
      "ok": true,
      "count": 20,
      "ms": 331,
      "cached": false
    },
    "remotive": {
      "ok": true,
      "count": 2,
      "ms": 358,
      "cached": false
    },
    "jobicy": {
      "ok": true,
      "count": 1,
      "ms": 639,
      "cached": false
    },
    "remoteok": {
      "ok": true,
      "count": 1,
      "ms": 1785,
      "cached": false
    }
  },
  "attribution": [
    "Himalayas - https://himalayas.app",
    "Remotive - https://remotive.com",
    "Jobicy - https://jobicy.com",
    "... 1 more"
  ],
  "jobs": [
    {
      "id": "himalayas:kreative-media/ai-automation-expert-n8n-make-zapier-ai-agents",
      "source": "himalayas",
      "title": "AI Automation Expert (n8n / Make / Zapier / AI Agents)",
      "company": "Kreative Media",
      "location": "Worldwide",
      "salary_min": 84000.0,
      "salary_max": 132000.0,
      "currency": "USD",
      "url": "https://himalayas.app/companies/kreative-media/jobs/ai-automation-expert-n8n-make-zapier-ai-agents?utm_source=api",
      "posted_at": "2026-11-08T04:26:48+00:00",
      "tags": [
        "N8n-Automation-Expert",
        "N8N-Automation-Specialist",
        "AI-Automation-Specialist",
        "AI-Automation-Developer",
        "... 5 more"
      ],
      "salary_period": "yearly"
    },
    {
      "id": "himalayas:healthhue/senior-ai-automation-platform-architect",
      "source": "himalayas",
      "title": "Senior AI Automation & Platform Architect",
      "company": "Health Hue Digital",
      "location": "Worldwide",
      "salary_min": null,
      "salary_max": null,
      "currency": null,
      "url": "https://himalayas.app/companies/healthhue/jobs/senior-ai-automation-platform-architect?utm_source=api",
      "posted_at": "2026-11-08T04:22:09+00:00",
      "tags": [
        "AI-Automation-Architect",
        "AI-Platform-Architect",
        "AI-Platform-Engineer",
        "AI-Architect",
        "... 1 more"
      ],
      "salary_period": null
    },
    {
      "id": "remoteok:1138497",
      "source": "remoteok",
      "title": "AI Marketer",
      "company": "Sermo",
      "location": "Worldwide",
      "salary_min": 130000.0,
      "salary_max": 160000.0,
      "currency": "USD",
      "url": "https://remoteOK.com/remote-jobs/remote-ai-marketer-sermo-1138497",
      "posted_at": "2026-12-03T06:18:51+00:00",
      "tags": [
        "marketing",
        "ai",
        "ads",
        "automation engineering",
        "... 1 more"
      ],
      "salary_period": "yearly",
      "credit": "Job via Remote OK (https://remoteok.com)"
    },
    {
      "id": "himalayas:elvoro/ai-creative-engineer-social-media",
      "source": "himalayas",
      "title": "AI Creative Engineer (Social Media)",
      "company": "Elvoro",
      "location": "Worldwide",
      "salary_min": null,
      "salary_max": null,
      "currency": null,
      "url": "https://himalayas.app/companies/elvoro/jobs/ai-creative-engineer-social-media?utm_source=api",
      "posted_at": "2026-11-19T16:39:00+00:00",
      "tags": [
        "AI-Creative-Engineer",
        "Creative-Technologist",
        "AI-Engineer",
        "Python-Engineer",
        "... 2 more"
      ],
      "salary_period": null
    },
    {
      "id": "himalayas:inv/ai-qa-trainer-llm-evaluation",
      "source": "himalayas",
      "title": "AI QA Trainer – LLM Evaluation",
      "company": "Invisible Technologies",
      "location": "Worldwide",
      "salary_min": 6.0,
      "salary_max": 65.0,
      "currency": "USD",
      "url": "https://himalayas.app/companies/inv/jobs/ai-qa-trainer-llm-evaluation?utm_source=api",
      "posted_at": "2026-11-28T00:29:16+00:00",
      "tags": [
        "AI-QA",
        "LLM-Evaluation",
        "Machine-Learning-Testing",
        "Quality-Assurance-Engineering",
        "... 5 more"
      ],
      "salary_period": "hourly"
    }
  ]
}
```

### 2. Read one posting (HTML converted to text)

```text
get_job({"id": "himalayas:kreative-media/ai-automation-expert-n8n-make-zapier-ai-agents", "max_chars": 600})
```

Response (7 ms, truncated for readability):

```json
{
  "id": "himalayas:kreative-media/ai-automation-expert-n8n-make-zapier-ai-agents",
  "source": "himalayas",
  "title": "AI Automation Expert (n8n / Make / Zapier / AI Agents)",
  "company": "Kreative Media",
  "location": "Worldwide",
  "salary_min": 84000.0,
  "salary_max": 132000.0,
  "currency": "USD",
  "url": "https://himalayas.app/companies/kreative-media/jobs/ai-automation-expert-n8n-make-zapier-ai-agents?utm_source=api",
  "posted_at": "2026-11-08T04:26:48+00:00",
  "tags": [
    "N8n-Automation-Expert",
    "N8N-Automation-Specialist",
    "AI-Automation-Specialist",
    "... 6 more"
  ],
  "salary_period": "yearly",
  "salary_text": null,
  "countries": [],
  "description": "Kreative Media is hiring an AI Automation Expert to build the workflows behind our AI creative pipeline and client operations. You will design n8n, Make and Zapier automations and AI agents that turn a brief into product ...[truncated]",
  "description_chars": 2655,
  "source_credit": "Himalayas - https://himalayas.app"
}
```

### 3. Score fit against a profile (deterministic, offline)

```text
score_fit({"job_id": "himalayas:kreative-media/ai-automation-expert-n8n-make-zapier-ai-agents", "profile_text": "Python automation developer, 6 years. n8n, Make.com, Zapier, OpenAI and Claude APIs, LLM agents, RAG, Telegram bots, Docker, Cloudflare Workers, FFmpeg video pipelines. Based in Vietnam, fluent English."})
```

Response (34 ms, truncated for readability):

```json
{
  "score": 77,
  "verdict": "strong fit",
  "matched_skills": [
    "ai agents",
    "automation",
    "n8n",
    "zapier",
    "docker",
    "english",
    "llm",
    "python",
    "... 2 more"
  ],
  "missing_skills": [
    "javascript",
    "prompt engineering",
    "seo",
    "testing",
    "webhooks"
  ],
  "red_flags": [],
  "breakdown": {
    "skills": 44.2,
    "title": 12.5,
    "seniority": 10.0,
    "location": 10.0,
    "penalties": 0
  },
  "explanation": [
    "Skills 44/60: matched 10 of 15 detected job skills (ai agents, automation, n8n, zapier, docker, english, llm, python).",
    "Title 12/20, seniority 10/10, location 10/10."
  ],
  "job_id": "himalayas:kreative-media/ai-automation-expert-n8n-make-zapier-ai-agents",
  "title": "AI Automation Expert (n8n / Make / Zapier / AI Agents)",
  "company": "Kreative Media",
  "url": "https://himalayas.app/companies/kreative-media/jobs/ai-automation-expert-n8n-make-zapier-ai-agents?utm_source=api"
}
```

### 4. Salary statistics

```text
salary_stats({"query": "python"})
```

Response (1612 ms, truncated for readability):

```json
{
  "query": "python",
  "unit": "USD per month",
  "jobs_considered": 28,
  "jobs_with_salary": 5,
  "skipped_unconvertible": 0,
  "min": 1387.0,
  "median": 6327.0,
  "max": 26000.0,
  "median_by_source": {
    "himalayas": 6327.0
  },
  "assumptions": [
    "Each job contributes the midpoint of its range to the median; min/max use range ends.",
    "yearly/12, weekly*52/12, daily*21.67, hourly*173.33 (40h x 52w / 12, full-time equivalent).",
    "Missing period is inferred from magnitude (<500 hourly, <25k monthly, else yearly).",
    "Non-USD converted with a static approximate FX table (24 currencies); unknown currencies skipped.",
    "Values outside 200..100,000 USD/month are treated as data errors and skipped.",
    "Only postings that publish a salary are counted, which skews toward US/EU companies."
  ],
  "sources": {
    "himalayas": {
      "ok": true,
      "count": 20,
      "ms": 262,
      "cached": false
    },
    "remotive": {
      "ok": true,
      "count": 0,
      "ms": 244,
      "cached": false
    },
    "jobicy": {
      "ok": true,
      "count": 7,
      "ms": 561,
      "cached": false
    },
    "remoteok": {
      "ok": true,
      "count": 1,
      "ms": 1,
      "cached": true
    }
  }
}
```

### 5. Track the application

```text
track_application({"job_id": "himalayas:kreative-media/ai-automation-expert-n8n-make-zapier-ai-agents", "status": "applied", "note": "Sent CV + Loom demo"})
```

Response (17 ms, truncated for readability):

```json
{
  "job_id": "himalayas:kreative-media/ai-automation-expert-n8n-make-zapier-ai-agents",
  "status": "applied",
  "note": "Sent CV + Loom demo",
  "title": "AI Automation Expert (n8n / Make / Zapier / AI Agents)",
  "company": "Kreative Media",
  "url": "https://himalayas.app/companies/kreative-media/jobs/ai-automation-expert-n8n-make-zapier-ai-agents?utm_source=api",
  "source": "himalayas",
  "created_at": "2026-12-05T08:03:57+00:00",
  "updated_at": "2026-12-05T08:03:57+00:00",
  "history": [
    {
      "status": "applied",
      "note": "Sent CV + Loom demo",
      "at": "2026-12-05T08:03:57+00:00"
    }
  ]
}
```

### 6. List tracked applications

```text
list_applications({})
```

Response (6 ms, truncated for readability):

```json
{
  "count": 1,
  "by_status": {
    "applied": 1
  },
  "applications": [
    {
      "job_id": "himalayas:kreative-media/ai-automation-expert-n8n-make-zapier-ai-agents",
      "status": "applied",
      "note": "Sent CV + Loom demo",
      "title": "AI Automation Expert (n8n / Make / Zapier / AI Agents)",
      "company": "Kreative Media",
      "url": "https://himalayas.app/companies/kreative-media/jobs/ai-automation-expert-n8n-make-zapier-ai-agents?utm_source=api",
      "source": "himalayas",
      "created_at": "2026-12-05T08:03:57+00:00",
      "updated_at": "2026-12-05T08:03:57+00:00",
      "history": [
        {
          "status": "applied",
          "note": "Sent CV + Loom demo",
          "at": "2026-12-05T08:03:57+00:00"
        }
      ]
    }
  ]
}
```

### 7. Read resource jobs://saved

```text
read_resource('jobs://saved')
```

Response (10 ms, truncated for readability):

```json
[
  {
    "job_id": "himalayas:kreative-media/ai-automation-expert-n8n-make-zapier-ai-agents",
    "status": "applied",
    "note": "Sent CV + Loom demo",
    "title": "AI Automation Expert (n8n / Make / Zapier / AI Agents)",
    "company": "Kreative Media",
    "url": "https://himalayas.app/companies/kreative-media/jobs/ai-automation-expert-n8n-make-zapier-ai-agents?utm_source=api",
    "source": "himalayas",
    "created_at": "2026-12-05T08:03:57+00:00",
    "updated_at": "2026-12-05T08:03:57+00:00",
    "history": [
      {
        "status": "applied",
        "note": "Sent CV + Loom demo",
        "at": "2026-12-05T08:03:57+00:00"
      }
    ]
  }
]
```

### 8. Prompt cover_letter

```text
get_prompt('cover_letter', job_id='himalayas:kreative-media/ai-automation-expert-n8n-make-zapier-ai-agents', profile=...)
```

Rendered prompt (40 ms, first 900 chars):

```text
Write a concise cover letter (max 250 words, plain text, no placeholders) for the job below.
Rules: lead with the most relevant concrete achievement; mirror 3-4 key requirements from the posting using the candidate's real experience only (never invent employers, numbers or degrees); address gaps honestly in one sentence if they matter; end with a short call to action.

=== JOB ===
Title: AI Automation Expert (n8n / Make / Zapier / AI Agents)
Company: Kreative Media
Location: Worldwide
URL: https://himalayas.app/companies/kreative-media/jobs/ai-automation-expert-n8n-make-zapier-ai-agents?utm_source=api

Kreative Media is hiring an AI Automation Expert to build the workflows behind our AI creative pipeline and client operations. You will design n8n, Make and Zapier automations and AI agents that turn a brief into production-ready creative faster.

Location: Remote (open to candidates in In ...[truncated]
```
