from __future__ import annotations

import asyncio
from collections.abc import Iterable

from app.connectors.base import ScoreConnector

EXPORT_COLUMNS = [
    "isin",
    "yahoo_symbol",
    "yahoo_score",
    "morningstar_rating",
    "morningstar_analyst",
    "morningstar_sustainability",
    "source_urls",
    "status",
    "error",
]


async def _enrich_one(isin: str, connectors: Iterable[ScoreConnector]) -> dict[str, str]:
    row = {column: "" for column in EXPORT_COLUMNS}
    row["isin"] = isin
    source_urls: list[str] = []
    errors: list[str] = []

    for connector in connectors:
        result = await connector.fetch_scores(isin)
        row.update({key: str(value) for key, value in result.fields.items()})
        if result.source_url:
            source_urls.append(result.source_url)
        if result.error:
            errors.append(f"{result.source}: {result.error}")

    row["source_urls"] = "; ".join(source_urls)
    row["error"] = "; ".join(errors)
    row["status"] = "partial" if errors and source_urls else "failed" if errors else "ok"
    return row


async def enrich_isins_async(isins: Iterable[str], connectors: Iterable[ScoreConnector]) -> list[dict[str, str]]:
    connector_list = list(connectors)
    return [await _enrich_one(isin, connector_list) for isin in isins]


def enrich_isins(isins: Iterable[str], connectors: Iterable[ScoreConnector]) -> list[dict[str, str]]:
    return asyncio.run(enrich_isins_async(isins, connectors))
