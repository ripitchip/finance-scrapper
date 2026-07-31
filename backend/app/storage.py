from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import json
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
    or_,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    inspect,
    insert,
    select,
    text,
    update,
    delete,
)
from sqlalchemy.engine import Engine, RowMapping

from app.extractors import FundRecord


@dataclass(frozen=True)
class ImportJob:
    id: str
    filename: str
    enrichment_mode: str
    status: str
    upload_path: str
    export_path: str
    error: str
    total_funds: int
    processed_funds: int
    progress: int
    current_fund: str
    logs: str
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


@dataclass(frozen=True)
class MonthlyScore:
    isin: str
    month: date
    morningstar_rating: int | None
    risk_level: int | None


@dataclass(frozen=True)
class MonthlyValue:
    isin: str
    month: date
    value: Decimal
    source: str


metadata = MetaData()
import_jobs = Table(
    "import_jobs",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("filename", Text, nullable=False),
    Column("enrichment_mode", String(32), nullable=False, default="full"),
    Column("status", String(32), nullable=False),
    Column("upload_path", Text, nullable=False),
    Column("export_path", Text, nullable=False),
    Column("error", Text, nullable=False, default=""),
    Column("total_funds", Integer, nullable=False, default=0),
    Column("processed_funds", Integer, nullable=False, default=0),
    Column("progress", Integer, nullable=False, default=0),
    Column("current_fund", Text, nullable=False, default=""),
    Column("logs", Text, nullable=False, default=""),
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
    Column("risk_level", Integer, nullable=True),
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
fund_scrape_cache = Table(
    "fund_scrape_cache",
    metadata,
    Column("fund_id", String(32), ForeignKey("funds.id"), primary_key=True),
    Column("enrichment_mode", String(32), nullable=False),
    Column("row_json", Text, nullable=False),
    Column("collected_at", DateTime(timezone=True), nullable=False, index=True),
)


def _serialize_datetime(value: datetime | str) -> str:
    return value.isoformat() if isinstance(value, datetime) else value


def _job_from_row(row: RowMapping) -> ImportJob:
    return ImportJob(
        id=str(row["id"]),
        filename=str(row["filename"]),
        enrichment_mode=str(row["enrichment_mode"]),
        status=str(row["status"]),
        upload_path=str(row["upload_path"]),
        export_path=str(row["export_path"]),
        error=str(row["error"]),
        total_funds=int(row["total_funds"]),
        processed_funds=int(row["processed_funds"]),
        progress=int(row["progress"]),
        current_fund=str(row["current_fund"]),
        logs=str(row["logs"]),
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
        self._migrate_import_jobs()
        self._migrate_fund_monthly_scores()

    def _migrate_import_jobs(self) -> None:
        columns = {column["name"] for column in inspect(self.engine).get_columns("import_jobs")}
        missing = {
            "enrichment_mode": "VARCHAR(32) NOT NULL DEFAULT 'full'",
            "total_funds": "INTEGER NOT NULL DEFAULT 0",
            "processed_funds": "INTEGER NOT NULL DEFAULT 0",
            "progress": "INTEGER NOT NULL DEFAULT 0",
            "current_fund": "TEXT NOT NULL DEFAULT ''",
            "logs": "TEXT NOT NULL DEFAULT ''",
        }
        with self.engine.begin() as connection:
            for name, sql_type in missing.items():
                if name not in columns:
                    connection.execute(text(f"ALTER TABLE import_jobs ADD COLUMN {name} {sql_type}"))

    def _migrate_fund_monthly_scores(self) -> None:
        """Add the new scraper snapshot columns to databases created by older releases."""
        columns = {
            column["name"]
            for column in inspect(self.engine).get_columns("fund_monthly_scores")
        }
        missing = {"morningstar_rating": "INTEGER", "risk_level": "INTEGER"}.items()
        with self.engine.begin() as connection:
            for name, sql_type in missing:
                if name not in columns:
                    connection.execute(
                        text(f"ALTER TABLE fund_monthly_scores ADD COLUMN {name} {sql_type}")
                    )
            if (
                "morningstar_rating" not in columns
                and "boursorama_rating" in columns
            ):
                connection.execute(
                    text(
                        "UPDATE fund_monthly_scores "
                        "SET morningstar_rating = boursorama_rating "
                        "WHERE morningstar_rating IS NULL"
                    )
                )

    def create_job(
        self,
        filename: str,
        content: bytes,
        enrichment_mode: str = "full",
    ) -> ImportJob:
        if enrichment_mode not in {"full", "boursorama"}:
            raise ValueError("Mode d’enrichissement invalide")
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
                    enrichment_mode=enrichment_mode,
                    status="pending",
                    upload_path=str(upload_path),
                    export_path=str(export_path),
                    error="",
                    total_funds=0,
                    processed_funds=0,
                    progress=0,
                    current_fund="",
                    logs="",
                    created_at=now,
                    updated_at=now,
                )
            )
        return self.get_job(job_id)

    def update_job(
        self,
        job_id: str,
        *,
        status: str,
        error: str = "",
        total_funds: int | None = None,
        processed_funds: int | None = None,
        progress: int | None = None,
        current_fund: str | None = None,
    ) -> None:
        values: dict = {
            "status": status,
            "error": error,
            "updated_at": datetime.now(timezone.utc),
        }
        optional_values = {
            "total_funds": total_funds,
            "processed_funds": processed_funds,
            "progress": progress,
            "current_fund": current_fund,
        }
        values.update({key: value for key, value in optional_values.items() if value is not None})
        with self.engine.begin() as connection:
            connection.execute(
                update(import_jobs)
                .where(import_jobs.c.id == job_id)
                .values(**values)
            )

    def append_job_log(self, job_id: str, message: str) -> bool:
        timestamp = datetime.now(timezone.utc).strftime("%H:%M:%S")
        with self.engine.begin() as connection:
            current = connection.execute(
                select(import_jobs.c.logs).where(import_jobs.c.id == job_id)
            ).scalar_one_or_none()
            if current is None:
                return False
            logs = "\n".join(filter(None, [str(current), f"[{timestamp}] {message}"]))
            connection.execute(
                update(import_jobs)
                .where(import_jobs.c.id == job_id)
                .values(logs=logs, updated_at=datetime.now(timezone.utc))
            )
        return True

    def delete_job(self, job_id: str) -> ImportJob:
        job = self.get_job(job_id)
        if job.status in {"pending", "running"}:
            raise ValueError("Un enrichissement en cours ne peut pas être supprimé")
        for raw_path in (job.upload_path, job.export_path):
            path = Path(raw_path)
            if path.exists() and path.is_file():
                path.unlink()
        with self.engine.begin() as connection:
            connection.execute(delete(import_jobs).where(import_jobs.c.id == job_id))
        return job

    def pause_job(self, job_id: str) -> ImportJob:
        job = self.get_job(job_id)
        if job.status not in {"pending", "running"}:
            raise ValueError("Seul un enrichissement en cours peut être mis en pause")
        self.update_job(job_id, status="paused", current_fund="")
        self.append_job_log(job_id, "Mise en pause demandée")
        return self.get_job(job_id)

    def resume_job(self, job_id: str) -> ImportJob:
        job = self.get_job(job_id)
        if job.status != "paused":
            raise ValueError("Seul un enrichissement en pause peut être repris")
        if not Path(job.upload_path).is_file():
            raise FileNotFoundError("Le fichier importé n’est plus disponible")
        self.update_job(
            job_id,
            status="pending",
            error="",
            processed_funds=0,
            progress=0,
            current_fund="",
        )
        self.append_job_log(job_id, "Reprise demandée — traitement relancé depuis le début")
        return self.get_job(job_id)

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

    def list_recoverable_jobs(self, *, lease_seconds: int = 900) -> list[ImportJob]:
        """Return pending jobs and running jobs whose worker lease has expired."""
        stale_before = datetime.now(timezone.utc) - timedelta(seconds=lease_seconds)
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(import_jobs)
                .where(
                    or_(
                        import_jobs.c.status == "pending",
                        (
                            (import_jobs.c.status == "running")
                            & (import_jobs.c.updated_at < stale_before)
                        ),
                    )
                )
                .order_by(import_jobs.c.created_at)
            ).mappings().all()
        return [_job_from_row(row) for row in rows]

    def claim_next_job(self, *, lease_seconds: int = 900) -> ImportJob | None:
        """Atomically claim one pending job, or recover an abandoned worker job."""
        now = datetime.now(timezone.utc)
        stale_before = now - timedelta(seconds=lease_seconds)
        with self.engine.begin() as connection:
            job_id = connection.execute(
                select(import_jobs.c.id)
                .where(
                    or_(
                        import_jobs.c.status == "pending",
                        (
                            (import_jobs.c.status == "running")
                            & (import_jobs.c.updated_at < stale_before)
                        ),
                    )
                )
                .order_by(import_jobs.c.created_at)
                .limit(1)
                .with_for_update(skip_locked=True)
            ).scalar_one_or_none()
            if job_id is None:
                return None
            claimed = connection.execute(
                update(import_jobs)
                .where(
                    import_jobs.c.id == job_id,
                    or_(
                        import_jobs.c.status == "pending",
                        (
                            (import_jobs.c.status == "running")
                            & (import_jobs.c.updated_at < stale_before)
                        ),
                    ),
                )
                .values(status="running", updated_at=now)
            )
            if claimed.rowcount != 1:
                return None
        return self.get_job(str(job_id))

    def claim_job(self, job_id: str, *, lease_seconds: int = 900) -> ImportJob | None:
        """Claim a queued job once, allowing redelivery after an abandoned lease."""
        now = datetime.now(timezone.utc)
        stale_before = now - timedelta(seconds=lease_seconds)
        with self.engine.begin() as connection:
            claimed = connection.execute(
                update(import_jobs)
                .where(
                    import_jobs.c.id == job_id,
                    or_(
                        import_jobs.c.status == "pending",
                        (
                            (import_jobs.c.status == "running")
                            & (import_jobs.c.updated_at < stale_before)
                        ),
                    ),
                )
                .values(status="running", updated_at=now)
            )
        if claimed.rowcount != 1:
            return None
        return self.get_job(job_id)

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

    def get_reusable_scrape_rows(
        self,
        records: list[FundRecord],
        *,
        enrichment_mode: str,
        max_age_days: int = 10,
    ) -> dict[str, dict[str, str]]:
        """Return recent, classified rows that satisfy the requested enrichment mode."""
        if not records:
            return {}
        cutoff = datetime.now(timezone.utc) - timedelta(days=max_age_days)
        isins = [record.isin for record in records]
        with self.engine.connect() as connection:
            rows = connection.execute(
                select(
                    funds.c.isin,
                    fund_scrape_cache.c.enrichment_mode,
                    fund_scrape_cache.c.row_json,
                    fund_scrape_cache.c.collected_at,
                )
                .select_from(
                    funds.join(
                        fund_scrape_cache,
                        funds.c.id == fund_scrape_cache.c.fund_id,
                    )
                )
                .where(funds.c.isin.in_(isins))
            ).mappings().all()

        reusable: dict[str, dict[str, str]] = {}
        unavailable_ratings = {"", "NA", "N/A", "NC"}
        for cached in rows:
            collected_at = cached["collected_at"]
            if collected_at.tzinfo is None:
                collected_at = collected_at.replace(tzinfo=timezone.utc)
            if collected_at < cutoff:
                continue
            if enrichment_mode == "full" and cached["enrichment_mode"] != "full":
                continue
            try:
                row = json.loads(cached["row_json"])
            except (TypeError, json.JSONDecodeError):
                continue
            rating = str(row.get("morningstar_rating", "")).strip().upper()
            if rating in unavailable_ratings:
                continue
            reusable[str(cached["isin"])] = {
                str(key): str(value) for key, value in row.items()
            }
        return reusable

    def save_scrape_row(
        self,
        record: FundRecord,
        row: dict[str, str],
        *,
        enrichment_mode: str,
    ) -> None:
        """Persist one scraper result immediately, independently from its import job."""
        collected_at = datetime.now(timezone.utc)
        with self.engine.begin() as connection:
            fund_id = connection.execute(
                select(funds.c.id).where(funds.c.isin == record.isin)
            ).scalar_one_or_none()
            if fund_id is None:
                fund_id = uuid.uuid4().hex
                connection.execute(
                    insert(funds).values(
                        id=fund_id,
                        isin=record.isin,
                        name=record.label,
                        last_updated_at=collected_at,
                        update_status=row.get("status", "succeeded"),
                        update_error=row.get("error", ""),
                    )
                )
            else:
                values = {
                    "last_updated_at": collected_at,
                    "update_status": row.get("status", "succeeded"),
                    "update_error": row.get("error", ""),
                }
                if record.label:
                    values["name"] = record.label
                connection.execute(
                    update(funds).where(funds.c.id == fund_id).values(**values)
                )

            cached_fund_id = connection.execute(
                select(fund_scrape_cache.c.fund_id).where(
                    fund_scrape_cache.c.fund_id == fund_id
                )
            ).scalar_one_or_none()
            values = {
                "enrichment_mode": enrichment_mode,
                "row_json": json.dumps(row, ensure_ascii=False),
                "collected_at": collected_at,
            }
            if cached_fund_id is None:
                connection.execute(
                    insert(fund_scrape_cache).values(fund_id=fund_id, **values)
                )
            else:
                connection.execute(
                    update(fund_scrape_cache)
                    .where(fund_scrape_cache.c.fund_id == fund_id)
                    .values(**values)
                )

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
        risk_level: int | None,
        source_updated_at: datetime | None = None,
    ) -> None:
        values = {
            "morningstar_rating": morningstar_rating,
            "risk_level": risk_level,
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

    def persist_fund_data(
        self,
        records: list[FundRecord],
        scores: list[MonthlyScore],
        values: list[MonthlyValue],
    ) -> None:
        """Persist one collected result atomically and idempotently."""
        collected_at = datetime.now(timezone.utc)
        with self.engine.begin() as connection:
            fund_ids: dict[str, str] = {}
            for record in records:
                fund_id = connection.execute(
                    select(funds.c.id).where(funds.c.isin == record.isin)
                ).scalar_one_or_none()
                if fund_id is None:
                    fund_id = uuid.uuid4().hex
                    connection.execute(
                        insert(funds).values(
                            id=fund_id,
                            isin=record.isin,
                            name=record.label,
                            last_updated_at=collected_at,
                            update_status="succeeded",
                            update_error="",
                        )
                    )
                else:
                    fund_values = {
                        "last_updated_at": collected_at,
                        "update_status": "succeeded",
                        "update_error": "",
                    }
                    if record.label:
                        fund_values["name"] = record.label
                    connection.execute(
                        update(funds)
                        .where(funds.c.id == fund_id)
                        .values(**fund_values)
                    )
                fund_ids[record.isin] = str(fund_id)

            for score in scores:
                fund_id = fund_ids.get(score.isin)
                if fund_id is None:
                    continue
                existing_id = connection.execute(
                    select(fund_monthly_scores.c.id).where(
                        fund_monthly_scores.c.fund_id == fund_id,
                        fund_monthly_scores.c.month == score.month,
                    )
                ).scalar_one_or_none()
                score_values = {
                    "morningstar_rating": score.morningstar_rating,
                    "risk_level": score.risk_level,
                    "collected_at": collected_at,
                }
                if existing_id is None:
                    connection.execute(
                        insert(fund_monthly_scores).values(
                            id=uuid.uuid4().hex,
                            fund_id=fund_id,
                            month=score.month,
                            **score_values,
                        )
                    )
                else:
                    connection.execute(
                        update(fund_monthly_scores)
                        .where(fund_monthly_scores.c.id == existing_id)
                        .values(**score_values)
                    )

            for monthly_value in values:
                fund_id = fund_ids.get(monthly_value.isin)
                if fund_id is None:
                    continue
                existing_id = connection.execute(
                    select(fund_monthly_values.c.id).where(
                        fund_monthly_values.c.fund_id == fund_id,
                        fund_monthly_values.c.month == monthly_value.month,
                        fund_monthly_values.c.source == monthly_value.source,
                    )
                ).scalar_one_or_none()
                value_fields = {
                    "value": monthly_value.value,
                    "collected_at": collected_at,
                }
                if existing_id is None:
                    connection.execute(
                        insert(fund_monthly_values).values(
                            id=uuid.uuid4().hex,
                            fund_id=fund_id,
                            month=monthly_value.month,
                            source=monthly_value.source,
                            **value_fields,
                        )
                    )
                else:
                    connection.execute(
                        update(fund_monthly_values)
                        .where(fund_monthly_values.c.id == existing_id)
                        .values(**value_fields)
                    )
