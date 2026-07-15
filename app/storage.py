from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import uuid


@dataclass(frozen=True)
class ImportJob:
    id: str
    filename: str
    status: str
    upload_path: str
    export_path: str
    error: str
    created_at: str
    updated_at: str


class Storage:
    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.upload_dir = data_dir / "uploads"
        self.export_dir = data_dir / "exports"
        self.db_path = data_dir / "app.sqlite3"
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.export_dir.mkdir(parents=True, exist_ok=True)
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        return connection

    def _init_db(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS import_jobs (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    status TEXT NOT NULL,
                    upload_path TEXT NOT NULL,
                    export_path TEXT NOT NULL,
                    error TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )

    def create_job(self, filename: str, content: bytes) -> ImportJob:
        job_id = uuid.uuid4().hex
        upload_path = self.upload_dir / f"{job_id}-{Path(filename).name}"
        export_path = self.export_dir / f"{job_id}-scores.xlsx"
        upload_path.write_bytes(content)
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            connection.execute(
                """
                INSERT INTO import_jobs
                (id, filename, status, upload_path, export_path, error, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (job_id, filename, "pending", str(upload_path), str(export_path), "", now, now),
            )
        return self.get_job(job_id)

    def update_job(self, job_id: str, *, status: str, error: str = "") -> None:
        now = datetime.now(timezone.utc).isoformat()
        with self._connect() as connection:
            connection.execute(
                "UPDATE import_jobs SET status = ?, error = ?, updated_at = ? WHERE id = ?",
                (status, error, now, job_id),
            )

    def get_job(self, job_id: str) -> ImportJob:
        with self._connect() as connection:
            row = connection.execute("SELECT * FROM import_jobs WHERE id = ?", (job_id,)).fetchone()
        if row is None:
            raise KeyError(job_id)
        return ImportJob(**dict(row))

    def list_jobs(self) -> list[ImportJob]:
        with self._connect() as connection:
            rows = connection.execute("SELECT * FROM import_jobs ORDER BY created_at DESC").fetchall()
        return [ImportJob(**dict(row)) for row in rows]
