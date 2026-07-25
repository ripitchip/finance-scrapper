from __future__ import annotations

import asyncio
from collections.abc import Iterable
from datetime import date

from app.connectors.base import ScoreConnector, ScoreResult
from app.extractors import FundRecord

EXPORT_COLUMNS = [
    "isin",
    "label",
    "source",
    "figi",
    "ticker",
    "exchange",
    "instrument_type",
    "yahoo_symbol",
    "yahoo_score",
    "morningstar_rating",
    "morningstar_analyst",
    "morningstar_sustainability",
    "updated_at",
    "source_urls",
    "status",
    "error",
]


async def _enrich_one(fund: FundRecord, connectors: Iterable[ScoreConnector]) -> dict[str, str]:
    row = {column: "" for column in EXPORT_COLUMNS}
    row.update(
        isin=fund.isin,
        label=fund.label,
        source=fund.source,
        updated_at=date.today().isoformat(),
    )
    source_urls: list[str] = []
    errors: list[str] = []

    for connector in connectors:
        result = await connector.fetch_scores(fund.isin)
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
    return await enrich_funds_async((FundRecord(isin=isin) for isin in isins), connectors)


async def enrich_funds_async(
    funds: Iterable[FundRecord],
    connectors: Iterable[ScoreConnector],
) -> list[dict[str, str]]:
    connector_list = list(connectors)
    fund_list = list(funds)
    batch_results: dict[str, dict[str, ScoreResult]] = {}
    for connector in connector_list:
        fetch_batch = getattr(connector, "fetch_scores_batch", None)
        if fetch_batch is not None:
            batch_results[connector.source] = await fetch_batch(fund.isin for fund in fund_list)

    rows: list[dict[str, str]] = []
    for fund in fund_list:
        individual_connectors = [
            connector for connector in connector_list if connector.source not in batch_results
        ]
        row = await _enrich_one(fund, individual_connectors)
        for source, results in batch_results.items():
            result = results[fund.isin]
            row.update({key: str(value) for key, value in result.fields.items()})
            if result.source_url:
                row["source_urls"] = "; ".join(filter(None, [row["source_urls"], result.source_url]))
            if result.error:
                row["error"] = "; ".join(filter(None, [row["error"], f"{source}: {result.error}"]))
        row["status"] = (
            "partial"
            if row["error"] and row["source_urls"]
            else "failed"
            if row["error"]
            else "ok"
        )
        rows.append(row)
    return rows


def enrich_isins(isins: Iterable[str], connectors: Iterable[ScoreConnector]) -> list[dict[str, str]]:
    return asyncio.run(enrich_isins_async(isins, connectors))
