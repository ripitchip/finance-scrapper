from datetime import date

from sqlalchemy import func, select

from app.extractors import FundRecord
from app.storage import Storage, fund_monthly_scores, funds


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
        morningstar_medal="Silver",
    )
    storage.save_monthly_score(
        fund_id=fund.id,
        month=date(2026, 7, 1),
        morningstar_rating=5,
        morningstar_medal="Gold",
    )

    with storage.engine.connect() as connection:
        rows = connection.execute(select(fund_monthly_scores)).mappings().all()

    assert len(rows) == 1
    assert rows[0]["morningstar_rating"] == 5
    assert rows[0]["morningstar_medal"] == "Gold"
