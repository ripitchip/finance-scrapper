from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import os
from pathlib import Path
import uuid

from app.exporter import write_enriched_workbook
from app.extractors import FundRecord
from app.messages import ScrapeCompleted
from app.storage import MonthlyScore, MonthlyValue, Storage


def _optional_int(value: str) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _history_date(value: object) -> date | None:
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 10_000_000_000 else value
        return datetime.fromtimestamp(seconds, tz=timezone.utc).date().replace(day=1)
    if isinstance(value, str):
        normalized = value.strip().replace("Z", "+00:00")
        try:
            return datetime.fromisoformat(normalized).date().replace(day=1)
        except ValueError:
            try:
                return date.fromisoformat(normalized).replace(day=1)
            except ValueError:
                return None
    return None


def _monthly_history(isin: str, raw_history: str) -> list[MonthlyValue]:
    try:
        history = json.loads(raw_history)
    except (json.JSONDecodeError, TypeError):
        return []
    if not isinstance(history, list):
        return []
    monthly_values: dict[tuple[date, str], MonthlyValue] = {}
    sources = {
        "fonds": "quantalys:fund",
        "categorie": "quantalys:category",
        "reference": "quantalys:reference",
    }
    for point in history:
        if not isinstance(point, dict):
            continue
        month = _history_date(point.get("date"))
        if month is None:
            continue
        for field, source in sources.items():
            try:
                value = Decimal(str(point.get(field)))
            except (InvalidOperation, TypeError):
                continue
            monthly_values[(month, source)] = MonthlyValue(
                isin=isin,
                month=month,
                value=value,
                source=source,
            )
    return list(monthly_values.values())


def persist_import(storage: Storage, message: ScrapeCompleted) -> None:
    job = storage.get_job(message.job_id)
    if job.status == "succeeded":
        return
    records = [FundRecord(**fund.model_dump()) for fund in message.funds]
    current_month = date.today().replace(day=1)
    scores: list[MonthlyScore] = []
    values: list[MonthlyValue] = []
    for row in message.rows:
        isin = row.get("isin", "")
        if not isin:
            continue
        scores.append(MonthlyScore(
            isin=isin,
            month=current_month,
            morningstar_rating=_optional_int(row.get("morningstar_rating", "")),
            risk_level=_optional_int(row.get("risk_level", "")),
        ))
        values.extend(_monthly_history(isin, row.get("quantalys_history", "")))
    storage.persist_fund_data(records, scores, values)

    export_path = Path(job.export_path)
    temporary_path = export_path.with_name(f".{export_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        write_enriched_workbook(message.rows, temporary_path)
        os.replace(temporary_path, export_path)
    finally:
        temporary_path.unlink(missing_ok=True)
    storage.update_job(
        message.job_id,
        status="succeeded",
        processed_funds=len(records),
        progress=100,
        current_fund="",
    )
    storage.append_job_log(message.job_id, "Données persistées et export généré")
