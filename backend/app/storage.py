from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
import uuid

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    MetaData,
    Numeric,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    insert,
    select,
    update,
)
from sqlalchemy.engine import Engine, RowMapping

from app.extractors import FundRecord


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


@dataclass(frozen=True)
class Fund:
    id: str
    isin: str
    name: str
    last_updated_at: str | None
    next_update_at: str | None
    update_status: str
    update_error: str


metadata = MetaData()
import_jobs = Table(
    "import_jobs",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("filename", Text, nullable=False),
    Column("status", String(32), nullable=False),
    Column("upload_path", Text, nullable=False),
    Column("export_path", Text, nullable=False),
    Column("error", Text, nullable=False, default=""),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
funds = Table(
    "funds",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("isin", String(12), nullable=False, unique=True, index=True),
    Column("name", Text, nullable=False, default=""),
    Column("last_updated_at", DateTime(timezone=True), nullable=True),
    Column("next_update_at", DateTime(timezone=True), nullable=True, index=True),
    Column("update_status", String(32), nullable=False, default="pending"),
    Column("update_error", Text, nullable=False, default=""),
)
fund_monthly_values = Table(
    "fund_monthly_values",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("fund_id", String(32), ForeignKey("funds.id"), nullable=False, index=True),
    Column("month", Date, nullable=False),
    Column("value", Numeric(20, 8), nullable=False),
    Column("source", String(64), nullable=False),
    Column("collected_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("fund_id", "month", "source"),
)
fund_monthly_scores = Table(
    "fund_monthly_scores",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("fund_id", String(32), ForeignKey("funds.id"), nullable=False, index=True),
    Column("month", Date, nullable=False),
    Column("morningstar_rating", Integer, nullable=True),
    Column("morningstar_medal", String(16), nullable=True),
    Column("source_updated_at", DateTime(timezone=True), nullable=True),
    Column("collected_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("fund_id", "month"),
)
refresh_runs = Table(
    "refresh_runs",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("fund_id", String(32), ForeignKey("funds.id"), nullable=False, index=True),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True), nullable=True),
    Column("status", String(32), nullable=False),
    Column("attempts", Integer, nullable=False, default=1),
    Column("error", Text, nullable=False, default=""),
)


def _serialize_datetime(value: datetime | str) -> str:
    return value.isoformat() if isinstance(value, datetime) else value


def _job_from_row(row: RowMapping) -> ImportJob:
    return ImportJob(
        id=str(row["id"]),
        filename=str(row["filename"]),
        status=str(row["status"]),
        upload_path=str(row["upload_path"]),
        export_path=str(row["export_path"]),
        error=str(row["error"]),
        created_at=_serialize_datetime(row["created_at"]),
        updated_at=_serialize_datetime(row["updated_at"]),
    )


def _optional_datetime(value: datetime | str | None) -> str | None:
    if value is None:
        return None
    return _serialize_datetime(value)


def _fund_from_row(row: RowMapping) -> Fund:
    return Fund(
        id=str(row["id"]),
        isin=str(row["isin"]),
        name=str(row["name"]),
        last_updated_at=_optional_datetime(row["last_updated_at"]),
        next_update_at=_optional_datetime(row["next_update_at"]),
        update_status=str(row["update_status"]),
        update_error=str(row["update_error"]),
    )


class Storage:
    def __init__(self, data_dir: Path, database_url: str = "") -> None:
        self.data_dir = data_dir
        self.upload_dir = data_dir / "uploads"
        self.export_dir = data_dir / "exports"
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        self.export_dir.mkdir(parents=True, exist_ok=True)
        resolved_url = database_url or f"sqlite:///{data_dir / 'app.sqlite3'}"
        self.engine: Engine = create_engine(resolved_url, pool_pre_ping=True)
        metadata.create_all(self.engine)

    def create_job(self, filename: str, content: bytes) -> ImportJob:
        job_id = uuid.uuid4().hex
        upload_path = self.upload_dir / f"{job_id}-{Path(filename).name}"
        export_path = self.export_dir / f"{job_id}-scores.xlsx"
        upload_path.write_bytes(content)
        now = datetime.now(timezone.utc)
        with self.engine.begin() as connection:
            connection.execute(
                insert(import_jobs).values(
                    id=job_id,
                    filename=filename,
                    status="pending",
                    upload_path=str(upload_path),
                    export_path=str(export_path),
                    error="",
                    created_at=now,
                    updated_at=now,
                )
            )
        return self.get_job(job_id)

    def update_job(self, job_id: str, *, status: str, error: str = "") -> None:
        with self.engine.begin() as connection:
            connection.execute(
                update(import_jobs)
                .where(import_jobs.c.id == job_id)
                .values(status=status, error=error, updated_at=datetime.now(timezone.utc))
            )

    def get_job(self, job_id: str) -> ImportJob:
        with self.engine.connect() as connection:
            row = connection.execute(
                select(import_jobs).where(import_jobs.c.id == job_id)
            ).mappings().one_or_none()
        if row is None:
            raise KeyError(job_id)
        return _job_from_row(row)

    def list_jobs(self) -> list[ImportJob]:
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(import_jobs).order_by(import_jobs.c.created_at.desc())
            ).mappings().all()
        return [_job_from_row(row) for row in rows]

    def upsert_funds(self, records: list[FundRecord]) -> list[Fund]:
        """Create missing funds and refresh non-empty names for existing ISINs."""
        with self.engine.begin() as connection:
            for record in records:
                existing = connection.execute(
                    select(funds.c.id).where(funds.c.isin == record.isin)
                ).scalar_one_or_none()
                if existing is None:
                    connection.execute(
                        insert(funds).values(
                            id=uuid.uuid4().hex,
                            isin=record.isin,
                            name=record.label,
                            update_status="pending",
                            update_error="",
                        )
                    )
                    continue
                if record.label:
                    connection.execute(
                        update(funds)
                        .where(funds.c.id == existing)
                        .values(name=record.label)
                    )
        return [self.get_fund_by_isin(record.isin) for record in records]

    def get_fund_by_isin(self, isin: str) -> Fund:
        with self.engine.connect() as connection:
            row = connection.execute(
                select(funds).where(funds.c.isin == isin)
            ).mappings().one_or_none()
        if row is None:
            raise KeyError(isin)
        return _fund_from_row(row)

    def list_funds(self) -> list[Fund]:
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(funds).order_by(funds.c.name, funds.c.isin)
            ).mappings().all()
        return [_fund_from_row(row) for row in rows]

    def save_monthly_score(
        self,
        *,
        fund_id: str,
        month: date,
        morningstar_rating: int | None,
        morningstar_medal: str | None,
        source_updated_at: datetime | None = None,
    ) -> None:
        values = {
            "morningstar_rating": morningstar_rating,
            "morningstar_medal": morningstar_medal,
            "source_updated_at": source_updated_at,
            "collected_at": datetime.now(timezone.utc),
        }
        with self.engine.begin() as connection:
            existing = connection.execute(
                select(fund_monthly_scores.c.id).where(
                    fund_monthly_scores.c.fund_id == fund_id,
                    fund_monthly_scores.c.month == month,
                )
            ).scalar_one_or_none()
            if existing is None:
                connection.execute(
                    insert(fund_monthly_scores).values(
                        id=uuid.uuid4().hex,
                        fund_id=fund_id,
                        month=month,
                        **values,
                    )
                )
                return
            connection.execute(
                update(fund_monthly_scores)
                .where(fund_monthly_scores.c.id == existing)
                .values(**values)
            )
