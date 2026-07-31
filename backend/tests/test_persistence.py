from datetime import date
from pathlib import Path

from sqlalchemy import select

from app.messages import FundPayload, ScrapeCompleted
from app.persistence import _optional_int, persist_import
from app.storage import Storage, fund_monthly_scores, fund_monthly_values


def test_not_classified_rating_is_stored_as_null():
    assert _optional_int("NC") is None


def test_persistence_worker_saves_result_and_is_idempotent(tmp_path):
    storage = Storage(tmp_path)
    job = storage.create_job("portfolio.csv", b"isin\nFR0013436664\n")
    storage.update_job(job.id, status="running", progress=92)
    message = ScrapeCompleted(
        job_id=job.id,
        funds=[FundPayload(isin="FR0013436664", label="ZENITH WORLD ISR")],
        rows=[
            {
                "isin": "FR0013436664",
                "label": "ZENITH WORLD ISR",
                "morningstar_rating": "4",
                "risk_level": "3",
                "quantalys_history": (
                    '[{"date":"2026-06-10","fonds":101.25,"categorie":99.5},'
                    '{"date":"2026-06-28","fonds":102.5,"categorie":100.0}]'
                ),
            }
        ],
    )

    persist_import(storage, message)
    persist_import(storage, message)

    persisted = storage.get_job(job.id)
    assert persisted.status == "succeeded"
    assert persisted.progress == 100
    assert Path(persisted.export_path).is_file()
    with storage.engine.connect() as connection:
        scores = connection.execute(select(fund_monthly_scores)).mappings().all()
    assert len(scores) == 1
    assert scores[0]["month"] == date.today().replace(day=1)
    assert scores[0]["morningstar_rating"] == 4
    with storage.engine.connect() as connection:
        values = connection.execute(select(fund_monthly_values)).mappings().all()
    assert len(values) == 2
    values_by_source = {row["source"]: row["value"] for row in values}
    assert float(values_by_source["quantalys:fund"]) == 102.5
    assert float(values_by_source["quantalys:category"]) == 100.0
