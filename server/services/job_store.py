from __future__ import annotations

import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path

from server.schemas import JobRecord


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class JobStore:
    """Thread-safe SQLite store for paper clipping background jobs."""

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS jobs (
                    job_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    stage TEXT NOT NULL DEFAULT '',
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    database_id TEXT NOT NULL,
                    database_name TEXT NOT NULL DEFAULT '',
                    notion_page_id TEXT,
                    notion_url TEXT,
                    duplicate_detected INTEGER NOT NULL DEFAULT 0,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.commit()

    def create_job(
        self,
        title: str,
        url: str,
        database_id: str,
        database_name: str = "",
    ) -> JobRecord:
        job_id = uuid.uuid4().hex[:12]
        now = _utc_now()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    job_id, status, stage, title, url, database_id, database_name,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (job_id, "queued", "已排入背景處理", title, url, database_id, database_name, now, now),
            )
            conn.commit()
        return self.get_job(job_id)  # type: ignore[return-value]

    def update_job(
        self,
        job_id: str,
        *,
        status: str | None = None,
        stage: str | None = None,
        title: str | None = None,
        database_name: str | None = None,
        notion_page_id: str | None = None,
        notion_url: str | None = None,
        duplicate_detected: bool | None = None,
        error: str | None = None,
    ) -> JobRecord | None:
        fields: list[str] = ["updated_at = ?"]
        values: list[object] = [_utc_now()]

        if status is not None:
            fields.append("status = ?")
            values.append(status)
        if stage is not None:
            fields.append("stage = ?")
            values.append(stage)
        if title is not None:
            fields.append("title = ?")
            values.append(title)
        if database_name is not None:
            fields.append("database_name = ?")
            values.append(database_name)
        if notion_page_id is not None:
            fields.append("notion_page_id = ?")
            values.append(notion_page_id)
        if notion_url is not None:
            fields.append("notion_url = ?")
            values.append(notion_url)
        if duplicate_detected is not None:
            fields.append("duplicate_detected = ?")
            values.append(1 if duplicate_detected else 0)
        if error is not None:
            fields.append("error = ?")
            values.append(error)

        values.append(job_id)
        with self._lock, self._connect() as conn:
            conn.execute(f"UPDATE jobs SET {', '.join(fields)} WHERE job_id = ?", values)
            conn.commit()
        return self.get_job(job_id)

    def get_job(self, job_id: str) -> JobRecord | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
        return self._row_to_record(row) if row else None

    def list_jobs(self, limit: int = 20) -> list[JobRecord]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [self._row_to_record(r) for r in rows]

    @staticmethod
    def _row_to_record(row: sqlite3.Row) -> JobRecord:
        return JobRecord(
            job_id=row["job_id"],
            status=row["status"],
            stage=row["stage"],
            title=row["title"],
            url=row["url"],
            database_id=row["database_id"],
            database_name=row["database_name"],
            notion_page_id=row["notion_page_id"],
            notion_url=row["notion_url"],
            duplicate_detected=bool(row["duplicate_detected"]),
            error=row["error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
