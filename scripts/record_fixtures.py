"""Re-record tests/fixtures/*.json from the live APIs (one polite request per board).

    python -X utf8 scripts/record_fixtures.py

Fixtures are trimmed to keep the repo small; Remote OK keeps its legal-notice element on purpose.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from job_search_mcp import USER_AGENT  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
REQUESTS = {
    "himalayas": ("https://himalayas.app/jobs/api/search?q=ai+automation&worldwide=true", "jobs", 20),
    "remotive": ("https://remotive.com/api/remote-jobs?search=ai+automation&limit=25", "jobs", 25),
    "jobicy": ("https://jobicy.com/api/v2/remote-jobs?count=30&tag=automation", "jobs", 30),
    "remoteok": ("https://remoteok.com/api", None, 40),
}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=30, follow_redirects=True) as c:
        for name, (url, key, keep) in REQUESTS.items():
            data = c.get(url).json()
            if key:
                data[key] = data[key][:keep]
            else:
                data = data[:keep]
            (OUT / f"{name}.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            n = len(data[key]) if key else len(data) - 1
            print(f"{name}: {n} jobs -> {OUT / (name + '.json')}")


if __name__ == "__main__":
    main()
