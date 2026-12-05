"""SQLite persistence: seen jobs (so get_job/score_fit survive restarts) and the application tracker."""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from .models import Job

STATUSES = ("saved", "applied", "interview", "offer", "rejected", "withdrawn", "ghosted")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    data TEXT NOT NULL,
    fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS applications (
    job_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    title TEXT, company TEXT, url TEXT, source TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS application_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id TEXT NOT NULL,
    status TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    at TEXT NOT NULL
);
"""


def default_db_path() -> Path:
    return Path(os.environ.get("JOB_SEARCH_DB", "./data/applications.db"))


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Store:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else default_db_path()
        if str(self.path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)
        self._mem = sqlite3.connect(":memory:") if str(self.path) == ":memory:" else None
        with self._conn() as c:
            c.executescript(_SCHEMA)

    @contextmanager
    def _conn(self) -> Iterator[sqlite3.Connection]:
        if self._mem is not None:
            yield self._mem
            self._mem.commit()
            return
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            yield c
            c.commit()
        finally:
            c.close()

    # ---------------------------------------------------------- jobs

    def save_jobs(self, jobs: list[Job]) -> None:
        now = _now()
        with self._conn() as c:
            c.executemany(
                "INSERT INTO jobs(id, data, fetched_at) VALUES(?,?,?) "
                "ON CONFLICT(id) DO UPDATE SET data=excluded.data, fetched_at=excluded.fetched_at",
                [(j.id, json.dumps(j.to_dict(), ensure_ascii=False), now) for j in jobs],
            )

    def get_job(self, job_id: str) -> Job | None:
        with self._conn() as c:
            row = c.execute("SELECT data FROM jobs WHERE id=?", (job_id,)).fetchone()
        return Job.from_dict(json.loads(row[0])) if row else None

    # ---------------------------------------------------------- applications

    def track(self, job_id: str, status: str, note: str = "", job: Job | None = None) -> dict:
        status = (status or "").strip().lower()
        if status not in STATUSES:
            raise ValueError(f"status must be one of {', '.join(STATUSES)}; got {status!r}")
        now = _now()
        with self._conn() as c:
            exists = c.execute("SELECT 1 FROM applications WHERE job_id=?", (job_id,)).fetchone()
            if exists:
                c.execute(
                    "UPDATE applications SET status=?, note=CASE WHEN ?='' THEN note ELSE ? END, updated_at=?, "
                    "title=COALESCE(title, ?), company=COALESCE(company, ?), url=COALESCE(url, ?), source=COALESCE(source, ?) "
                    "WHERE job_id=?",
                    (status, note, note, now,
                     job.title if job else None, job.company if job else None,
                     job.url if job else None, job.source if job else None, job_id),
                )
            else:
                c.execute(
                    "INSERT INTO applications(job_id,status,note,title,company,url,source,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,?,?,?,?)",
                    (job_id, status, note, job.title if job else None, job.company if job else None,
                     job.url if job else None, job.source if job else None, now, now),
                )
            c.execute("INSERT INTO application_events(job_id,status,note,at) VALUES(?,?,?,?)",
                      (job_id, status, note, now))
        return self.get_application(job_id)  # type: ignore[return-value]

    def get_application(self, job_id: str) -> dict | None:
        apps = self.list_applications(job_id=job_id)
        return apps[0] if apps else None

    def list_applications(self, status: str | None = None, job_id: str | None = None) -> list[dict]:
        sql = "SELECT job_id,status,note,title,company,url,source,created_at,updated_at FROM applications"
        args: list = []
        where = []
        if status:
            where.append("status=?")
            args.append(status.lower())
        if job_id:
            where.append("job_id=?")
            args.append(job_id)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY updated_at DESC, job_id"
        cols = ["job_id", "status", "note", "title", "company", "url", "source", "created_at", "updated_at"]
        with self._conn() as c:
            rows = [dict(zip(cols, r)) for r in c.execute(sql, args).fetchall()]
            for r in rows:
                r["history"] = [
                    {"status": s, "note": n, "at": a}
                    for s, n, a in c.execute(
                        "SELECT status,note,at FROM application_events WHERE job_id=? ORDER BY id", (r["job_id"],)
                    ).fetchall()
                ]
        return rows
