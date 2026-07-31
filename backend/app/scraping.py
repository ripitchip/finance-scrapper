from __future__ import annotations

from pathlib import Path

from app.connectors.base import ScoreConnector
from app.extractors import extract_funds_from_file
from app.messages import FundPayload, ScrapeCompleted
from app.processing import enrich_funds_async, row_from_score_result
from app.storage import Storage


class CollectionPaused(Exception):
    """Stop collection without turning an intentional pause into a failure."""


class CollectionCancelled(Exception):
    """Stop collection when the job no longer exists or is no longer active."""


async def collect_import(
    storage: Storage,
    connectors: list[ScoreConnector],
    job_id: str,
) -> ScrapeCompleted:
    def ensure_job_is_active() -> None:
        try:
            status = storage.get_job(job_id).status
        except KeyError as exc:
            raise CollectionCancelled("Le traitement n’existe plus") from exc
        if status == "paused":
            raise CollectionPaused("Mise en pause demandée")
        if status not in {"pending", "running"}:
            raise CollectionCancelled(f"Le traitement n’est plus actif ({status})")

    ensure_job_is_active()
    job = storage.get_job(job_id)
    content = Path(job.upload_path).read_bytes()
    storage.append_job_log(job_id, "Lecture du fichier par le worker de collecte")
    fund_records = extract_funds_from_file(job.filename, content)
    total = len(fund_records)
    if not fund_records:
        raise ValueError("Aucun ISIN trouvé")
    cached_rows = storage.get_reusable_scrape_rows(
        fund_records,
        enrichment_mode=job.enrichment_mode,
        max_age_days=10,
    )
    records_by_isin = {record.isin: record for record in fund_records}
    records_to_collect = [
        record for record in fund_records if record.isin not in cached_rows
    ]
    cached_count = len(cached_rows)
    storage.update_job(
        job_id,
        status="running",
        total_funds=total,
        processed_funds=cached_count,
        progress=min(5 + round((cached_count / total) * 85), 90),
    )
    if cached_count:
        storage.append_job_log(
            job_id,
            f"{cached_count}/{total} fonds réutilisés depuis le cache (moins de 10 jours)",
        )

    processed_isins: set[str] = set(cached_rows)

    async def on_score_result(isin: str, result) -> None:
        ensure_job_is_active()
        row = row_from_score_result(records_by_isin[isin], result)
        storage.save_scrape_row(
            records_by_isin[isin],
            row,
            enrichment_mode=job.enrichment_mode,
        )
        cached_rows[isin] = row
        processed_isins.add(isin)
        processed = len(processed_isins)
        storage.update_job(
            job_id,
            status="running",
            processed_funds=processed,
            progress=min(5 + round((processed / total) * 85), 90),
            current_fund=isin,
        )
        status = f"erreur : {result.error}" if result.error else "collecté"
        storage.append_job_log(job_id, f"{isin} : {status} ({processed}/{total})")

    async def on_scraper_event(isin: str, message: str) -> None:
        ensure_job_is_active()
        storage.update_job(job_id, status="running", current_fund=isin)
        storage.append_job_log(job_id, f"{isin} : {message}")

    rows = []
    if records_to_collect:
        rows = await enrich_funds_async(
            records_to_collect,
            connectors,
            on_result=on_score_result,
            on_event=on_scraper_event,
            include_quantalys=job.enrichment_mode == "full",
        )
    ensure_job_is_active()
    collected_rows = {row["isin"]: row for row in rows}
    collected_rows.update(cached_rows)
    rows = [collected_rows[record.isin] for record in fund_records]
    storage.update_job(job_id, status="running", progress=92, current_fund="")
    storage.append_job_log(job_id, "Collecte terminée — persistance demandée")
    return ScrapeCompleted(
        job_id=job_id,
        funds=[FundPayload(**record.__dict__) for record in fund_records],
        rows=rows,
    )
