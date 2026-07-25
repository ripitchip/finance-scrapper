from __future__ import annotations

import asyncio
from collections.abc import Iterable

import httpx

from app.connectors.base import ScoreResult

OPENFIGI_URL = "https://api.openfigi.com/v3/mapping"


class OpenFigiConnector:
    source = "openfigi"

    def __init__(
        self,
        api_key: str = "",
        timeout_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds
        self.transport = transport
        self.batch_size = 100 if api_key else 5
        self.request_interval_seconds = 0.24 if api_key else 2.4

    async def fetch_scores(self, isin: str) -> ScoreResult:
        return (await self.fetch_scores_batch([isin]))[isin]

    async def fetch_scores_batch(self, isins: Iterable[str]) -> dict[str, ScoreResult]:
        isin_list = list(dict.fromkeys(isins))
        results: dict[str, ScoreResult] = {}
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["X-OPENFIGI-APIKEY"] = self.api_key

        async with httpx.AsyncClient(
            timeout=self.timeout_seconds,
            transport=self.transport,
            headers=headers,
        ) as client:
            for offset in range(0, len(isin_list), self.batch_size):
                batch = isin_list[offset : offset + self.batch_size]
                payload = [{"idType": "ID_ISIN", "idValue": isin} for isin in batch]
                response = await self._post_with_retry(client, payload)
                if response is None:
                    for isin in batch:
                        results[isin] = ScoreResult(
                            source=self.source,
                            source_url=OPENFIGI_URL,
                            error="OpenFIGI rate limit exceeded",
                        )
                else:
                    self._map_batch_results(batch, response.json(), results)
                if offset + self.batch_size < len(isin_list):
                    await asyncio.sleep(self.request_interval_seconds)
        return results

    async def _post_with_retry(
        self,
        client: httpx.AsyncClient,
        payload: list[dict[str, str]],
    ) -> httpx.Response | None:
        for attempt in range(2):
            response = await client.post(OPENFIGI_URL, json=payload)
            if response.status_code != 429:
                response.raise_for_status()
                return response
            if attempt == 0:
                reset_seconds = float(response.headers.get("ratelimit-reset", "1"))
                await asyncio.sleep(max(reset_seconds, 1.0))
        return None

    def _map_batch_results(
        self,
        batch: list[str],
        payload: list[dict],
        results: dict[str, ScoreResult],
    ) -> None:
        for isin, item in zip(batch, payload, strict=False):
            matches = item.get("data") or []
            if not matches:
                results[isin] = ScoreResult(
                    source=self.source,
                    source_url=OPENFIGI_URL,
                    error=str(item.get("warning") or item.get("error") or "No OpenFIGI match"),
                )
                continue
            match = matches[0]
            results[isin] = ScoreResult(
                source=self.source,
                fields={
                    "figi": str(match.get("figi") or ""),
                    "ticker": str(match.get("ticker") or ""),
                    "exchange": str(match.get("exchCode") or ""),
                    "instrument_type": str(match.get("securityType2") or match.get("securityType") or ""),
                },
                source_url=f"https://www.openfigi.com/id/{match['figi']}" if match.get("figi") else OPENFIGI_URL,
            )
