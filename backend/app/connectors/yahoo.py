from urllib.parse import quote_plus

import httpx

from app.connectors.base import ScoreResult


class YahooConnector:
    source = "yahoo"

    def __init__(self, timeout_seconds: float = 10.0) -> None:
        self.timeout_seconds = timeout_seconds

    async def fetch_scores(self, isin: str) -> ScoreResult:
        url = f"https://query2.finance.yahoo.com/v1/finance/search?q={quote_plus(isin)}"
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.get(url)
                response.raise_for_status()
                payload = response.json()
        except Exception as exc:
            return ScoreResult(source=self.source, source_url=url, error=str(exc))

        quotes = payload.get("quotes") or []
        symbol = quotes[0].get("symbol", "") if quotes else ""
        quote_url = f"https://finance.yahoo.com/quote/{quote_plus(symbol)}" if symbol else url
        return ScoreResult(
            source=self.source,
            fields={"yahoo_symbol": symbol, "yahoo_score": ""},
            source_url=quote_url,
            error="" if symbol else "No Yahoo symbol found for ISIN",
        )
