import pytest

from app.extractors import FundRecord
from app.scraping import CollectionPaused, collect_import
from app.storage import Storage


class PausingConnector:
    source = "test"

    def __init__(self, storage: Storage, job_id: str) -> None:
        self.storage = storage
        self.job_id = job_id

    async def fetch_scores_batch(
        self,
        isins,
        *,
        on_result,
        on_event,
        include_quantalys,
    ):
        isin = next(iter(isins))
        self.storage.pause_job(self.job_id)
        await on_event(isin, "navigation terminée")
        raise AssertionError("La pause aurait dû interrompre la collecte")


class UnexpectedConnector:
    source = "test"

    async def fetch_scores_batch(self, *args, **kwargs):
        raise AssertionError("Un résultat récent ne doit pas être recherché à nouveau")


@pytest.mark.asyncio
async def test_collect_import_preserves_pause_requested_during_scraping(tmp_path):
    storage = Storage(tmp_path)
    job = storage.create_job("portfolio.csv", b"isin\nFR0013436664\n")
    storage.update_job(job.id, status="running")
    connector = PausingConnector(storage, job.id)

    with pytest.raises(CollectionPaused):
        await collect_import(storage, [connector], job.id)

    paused = storage.get_job(job.id)
    assert paused.status == "paused"
    assert paused.current_fund == ""


@pytest.mark.asyncio
async def test_collect_import_reuses_recent_database_result(tmp_path):
    storage = Storage(tmp_path)
    job = storage.create_job("portfolio.csv", b"isin,label\nFR0013436664,Zenith\n")
    storage.update_job(job.id, status="running")
    record = FundRecord(isin="FR0013436664", label="Zenith")
    storage.save_scrape_row(
        record,
        {
            "isin": record.isin,
            "label": record.label,
            "morningstar_rating": "4",
            "status": "ok",
        },
        enrichment_mode="full",
    )

    result = await collect_import(storage, [UnexpectedConnector()], job.id)

    assert result.rows[0]["morningstar_rating"] == "4"
    assert storage.get_job(job.id).processed_funds == 1
