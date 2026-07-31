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
    fund_web = StubConnector(
        "fund_web",
        {
            "FR0000988040": ScoreResult(
                source="fund_web",
                fields={"morningstar_rating": "4", "risk_score": "3/7"},
                source_url="https://www.boursorama.com/example",
            )
        },
    )

    rows = enrich_isins(["FR0000988040"], [fund_web])

    assert rows == [
        {
            "isin": "FR0000988040",
            "label": "",
            "source": "",
            "boursorama_code": "",
            "morningstar_rating": "4",
            "risk_level": "",
            "risk_score": "3/7",
            "quantalys_code": "",
            "quantalys_metrics": "",
            "quantalys_history": "",
            "updated_at": date.today().isoformat(),
            "source_urls": "https://www.boursorama.com/example",
            "status": "ok",
            "error": "",
        }
    ]
