from app.connectors.base import ScoreResult
from app.processing import enrich_isins
from datetime import date


class StubConnector:
    def __init__(self, source, results):
        self.source = source
        self.results = results

    async def fetch_scores(self, isin):
        return self.results[isin]


def test_enrich_isins_combines_connector_results_and_marks_success():
    yahoo = StubConnector(
        "yahoo",
        {
            "FR0000988040": ScoreResult(
                source="yahoo",
                fields={"yahoo_score": "A"},
                source_url="https://finance.yahoo.com/quote/example",
            )
        },
    )
    morningstar = StubConnector(
        "morningstar",
        {
            "FR0000988040": ScoreResult(
                source="morningstar",
                fields={"morningstar_rating": "4"},
                source_url="https://www.morningstar.com/example",
            )
        },
    )

    rows = enrich_isins(["FR0000988040"], [yahoo, morningstar])

    assert rows == [
        {
            "isin": "FR0000988040",
            "label": "",
            "source": "",
            "figi": "",
            "ticker": "",
            "exchange": "",
            "instrument_type": "",
            "yahoo_symbol": "",
            "yahoo_score": "A",
            "morningstar_rating": "4",
            "morningstar_analyst": "",
            "morningstar_sustainability": "",
            "updated_at": date.today().isoformat(),
            "source_urls": "https://finance.yahoo.com/quote/example; https://www.morningstar.com/example",
            "status": "ok",
            "error": "",
        }
    ]
