from urllib.parse import quote_plus

from app.connectors.base import ScoreResult


class MorningstarConnector:
    source = "morningstar"

    async def fetch_scores(self, isin: str) -> ScoreResult:
        search_url = f"https://www.morningstar.com/search?query={quote_plus(isin)}"
        return ScoreResult(
            source=self.source,
            fields={
                "morningstar_rating": "",
                "morningstar_analyst": "",
                "morningstar_sustainability": "",
            },
            source_url=search_url,
            error="Morningstar connector requires an official data access method or approved adapter",
        )
