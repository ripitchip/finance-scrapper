from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import func, select

from app.extractors import FundRecord
from app.storage import Storage, fund_monthly_scores, fund_scrape_cache, funds


def test_upsert_funds_keeps_one_row_per_isin_and_updates_name(tmp_path):
    storage = Storage(tmp_path)

    storage.upsert_funds([FundRecord(isin="FR0013436664", label="Ancien nom")])
    stored = storage.upsert_funds(
        [FundRecord(isin="FR0013436664", label="ZENITH WORLD ISR")]
    )

    assert len(stored) == 1
    assert stored[0].name == "ZENITH WORLD ISR"
    with storage.engine.connect() as connection:
        assert connection.execute(select(func.count()).select_from(funds)).scalar_one() == 1


def test_save_monthly_score_updates_the_snapshot_for_same_month(tmp_path):
    storage = Storage(tmp_path)
    fund = storage.upsert_funds(
        [FundRecord(isin="FR0013436664", label="ZENITH WORLD ISR")]
    )[0]

    storage.save_monthly_score(
        fund_id=fund.id,
        month=date(2026, 7, 1),
        morningstar_rating=4,
        risk_level=3,
    )
    storage.save_monthly_score(
        fund_id=fund.id,
        month=date(2026, 7, 1),
        morningstar_rating=5,
        risk_level=4,
    )

    with storage.engine.connect() as connection:
        rows = connection.execute(select(fund_monthly_scores)).mappings().all()

    assert len(rows) == 1
    assert rows[0]["morningstar_rating"] == 5
    assert rows[0]["risk_level"] == 4


def test_recent_classified_scrape_row_is_reusable_for_ten_days(tmp_path):
    storage = Storage(tmp_path)
    record = FundRecord(isin="FR0013436664", label="ZENITH WORLD ISR")
    row = {"isin": record.isin, "morningstar_rating": "4", "status": "ok"}

    storage.save_scrape_row(record, row, enrichment_mode="full")

    assert storage.get_reusable_scrape_rows(
        [record], enrichment_mode="full", max_age_days=10
    ) == {record.isin: row}


def test_unavailable_or_old_scrape_row_is_not_reused(tmp_path):
    storage = Storage(tmp_path)
    record = FundRecord(isin="FR0013436664")
    storage.save_scrape_row(
        record,
        {"isin": record.isin, "morningstar_rating": "NA", "status": "partial"},
        enrichment_mode="full",
    )

    assert not storage.get_reusable_scrape_rows(
        [record], enrichment_mode="full", max_age_days=10
    )

    storage.save_scrape_row(
        record,
        {"isin": record.isin, "morningstar_rating": "4", "status": "ok"},
        enrichment_mode="full",
    )
    with storage.engine.begin() as connection:
        connection.execute(
            fund_scrape_cache.update().values(
                collected_at=datetime.now(timezone.utc) - timedelta(days=11)
            )
        )

    assert not storage.get_reusable_scrape_rows(
        [record], enrichment_mode="full", max_age_days=10
    )


def test_job_progress_logs_and_deletion_remove_files(tmp_path):
    storage = Storage(tmp_path)
    job = storage.create_job(
        "portfolio.csv",
        b"isin\nFR0013436664\n",
        enrichment_mode="boursorama",
    )
    Path(job.export_path).write_bytes(b"export")

    storage.update_job(
        job.id,
        status="succeeded",
        total_funds=2,
        processed_funds=2,
        progress=100,
    )
    storage.append_job_log(job.id, "FR0013436664 : score terminé")
    updated = storage.get_job(job.id)

    assert updated.progress == 100
    assert updated.enrichment_mode == "boursorama"
    assert updated.processed_funds == 2
    assert "score terminé" in updated.logs

    storage.delete_job(job.id)

    assert not Path(job.upload_path).exists()
    assert not Path(job.export_path).exists()
    with pytest.raises(KeyError):
        storage.get_job(job.id)


def test_paused_job_can_be_deleted(tmp_path):
    storage = Storage(tmp_path)
    job = storage.create_job("portfolio.csv", b"isin\nFR0013436664\n")
    storage.update_job(job.id, status="running", progress=20)

    paused = storage.pause_job(job.id)
    storage.delete_job(job.id)

    assert paused.status == "paused"
    assert "Mise en pause demandée" in paused.logs
    with pytest.raises(KeyError):
        storage.get_job(job.id)


def test_paused_job_can_be_resumed_and_missing_job_logs_are_ignored(tmp_path):
    storage = Storage(tmp_path)
    job = storage.create_job("portfolio.csv", b"isin\nFR0013436664\n")
    storage.update_job(job.id, status="running", progress=25, processed_funds=3)
    storage.pause_job(job.id)

    resumed = storage.resume_job(job.id)

    assert resumed.status == "pending"
    assert resumed.progress == 0
    assert resumed.processed_funds == 0
    assert "relancé depuis le début" in resumed.logs
    assert storage.append_job_log("missing-job", "ignored") is False


def test_pending_job_is_claimed_only_once(tmp_path):
    storage = Storage(tmp_path)
    pending = storage.create_job("portfolio.csv", b"isin\nFR0013436664\n")

    claimed = storage.claim_next_job()

    assert claimed is not None
    assert claimed.id == pending.id
    assert claimed.status == "running"
    assert storage.claim_next_job() is None


def test_queued_job_is_claimed_by_id_only_once(tmp_path):
    storage = Storage(tmp_path)
    pending = storage.create_job("portfolio.csv", b"isin\nFR0013436664\n")

    claimed = storage.claim_job(pending.id)

    assert claimed is not None
    assert claimed.status == "running"
    assert storage.claim_job(pending.id) is None
    assert storage.claim_job("missing") is None


def test_pending_jobs_are_recoverable_for_queue_republication(tmp_path):
    storage = Storage(tmp_path)
    pending = storage.create_job("portfolio.csv", b"isin\nFR0013436664\n")

    recoverable = storage.list_recoverable_jobs()

    assert [job.id for job in recoverable] == [pending.id]
