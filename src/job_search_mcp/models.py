"""Normalized job model shared by every source."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any

PUBLIC_FIELDS = (
    "id", "source", "title", "company", "location", "salary_min", "salary_max",
    "currency", "url", "posted_at", "tags",
)


@dataclass
class Job:
    id: str                      # "<source>:<native id>", stable across runs
    source: str                  # himalayas | remotive | jobicy | remoteok
    title: str
    company: str
    location: str                # human readable, "Worldwide" when unrestricted
    salary_min: float | None = None
    salary_max: float | None = None
    currency: str | None = None
    url: str = ""
    posted_at: str | None = None  # ISO-8601 (UTC when the source gives a zone)
    tags: list[str] = field(default_factory=list)
    # --- extra, not part of the compact search payload ---
    salary_period: str | None = None   # hourly | daily | weekly | monthly | yearly
    salary_text: str | None = None     # raw salary string when the source only has text
    countries: list[str] = field(default_factory=list)
    description_html: str = ""
    also_on: list[str] = field(default_factory=list)  # URLs of duplicates on other boards

    def public(self) -> dict[str, Any]:
        d = {k: getattr(self, k) for k in PUBLIC_FIELDS}
        d["salary_period"] = self.salary_period
        if self.also_on:
            d["also_on"] = self.also_on
        if self.source == "remoteok":
            d["credit"] = "Job via Remote OK (https://remoteok.com)"
        return d

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Job":
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in known})

    def dedupe_key(self) -> str:
        return f"{_norm(self.company)}|{_norm(self.title)}"


_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def _norm(s: str) -> str:
    s = (s or "").lower()
    s = re.sub(r"\b(inc|llc|ltd|gmbh|corp|co|remote)\b\.?", " ", s)
    return _NON_ALNUM.sub("", s)
