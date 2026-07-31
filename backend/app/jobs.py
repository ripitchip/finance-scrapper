from __future__ import annotations

import asyncio
from pathlib import Path

from app.connectors.base import ScoreConnector
from app.exporter import write_enriched_workbook
from app.extractors import extract_funds_from_file
from app.processing import enrich_funds_async
from app.storage import Storage


class ImportPaused(Exception):
    pass


class ImportCancelled(Exception):
    pass


async def process_import(
    storage: Storage,
    connectors: list[ScoreConnector],
    job_id: str,
) -> None:
    processed_isins: set[str] = set()

    def ensure_job_is_active():
        try:
            job = storage.get_job(job_id)
        except KeyError as exc:
            raise ImportCancelled from exc
        if job.status == "paused":
            raise ImportPaused
        return job

    try:
        job = ensure_job_is_active()
        content = Path(job.upload_path).read_bytes()
        storage.update_job(job_id, status="running", progress=1)
        storage.append_job_log(job_id, "Lecture du fichier")
        job = ensure_job_is_active()
        mode_label = (
            "Boursorama + Quantalys"
            if job.enrichment_mode == "full"
            else "Boursorama seul"
        )
        storage.append_job_log(job_id, f"Mode d’enrichissement : {mode_label}")
        fund_records = extract_funds_from_file(job.filename, content)
        total = len(fund_records)
        storage.update_job(job_id, status="running", total_funds=total, progress=5)
        storage.append_job_log(job_id, f"{total} fonds détecté(s)")
        if not fund_records:
            storage.update_job(job_id, status="failed", error="Aucun ISIN trouvé")
            storage.append_job_log(job_id, "Échec : aucun ISIN trouvé")
            return

        for fund_record in fund_records:
            ensure_job_is_active()
            try:
                storage.get_fund_by_isin(fund_record.isin)
                is_new = False
            except KeyError:
                is_new = True
            storage.upsert_funds([fund_record])
            action = "ajouté à la base" if is_new else "mis à jour dans la base"
            storage.append_job_log(
                job_id,
                f"{fund_record.isin} — {fund_record.label or 'Sans libellé'} : {action}",
            )
            await asyncio.sleep(0)

        async def on_score_result(isin: str, result) -> None:
            ensure_job_is_active()
            processed_isins.add(isin)
            processed = len(processed_isins)
            progress = 5 + round((processed / total) * 90)
            status_label = (
                f"terminé avec erreur : {result.error}"
                if result.error
                else "score terminé"
            )
            storage.update_job(
                job_id,
                status="running",
                processed_funds=processed,
                progress=min(progress, 95),
                current_fund=isin,
            )
            storage.append_job_log(
                job_id,
                f"{isin} : {status_label} ({processed}/{total})",
            )

        async def on_scraper_event(isin: str, message: str) -> None:
            ensure_job_is_active()
            storage.update_job(job_id, status="running", current_fund=isin)
            storage.append_job_log(job_id, f"{isin} : {message}")
            await asyncio.sleep(0)

        rows = await enrich_funds_async(
            fund_records,
            connectors,
            on_result=on_score_result,
            on_event=on_scraper_event,
            include_quantalys=job.enrichment_mode == "full",
        )
        ensure_job_is_active()
        storage.append_job_log(job_id, "Création du fichier Excel")
        job = ensure_job_is_active()
        write_enriched_workbook(rows, Path(job.export_path))
        ensure_job_is_active()
        storage.update_job(
            job_id,
            status="succeeded",
            processed_funds=total,
            progress=100,
            current_fund="",
        )
        storage.append_job_log(job_id, "Enrichissement terminé")
    except ImportCancelled:
        return
    except ImportPaused:
        try:
            storage.get_job(job_id)
        except KeyError:
            return
        storage.update_job(job_id, status="paused", current_fund="")
        storage.append_job_log(job_id, "Traitement mis en pause")
    except Exception as exc:
        try:
            storage.get_job(job_id)
        except KeyError:
            return
        storage.update_job(job_id, status="failed", error=str(exc), current_fund="")
        storage.append_job_log(job_id, f"Échec : {type(exc).__name__}: {exc}")
