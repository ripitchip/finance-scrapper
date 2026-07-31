from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class QueueMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: Literal[1] = 1


class ScrapeRequested(QueueMessage):
    kind: Literal["scrape.requested"] = "scrape.requested"
    job_id: str = Field(min_length=32, max_length=32)


class FundPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    isin: str
    label: str = ""
    source: str = ""


class ScrapeCompleted(QueueMessage):
    kind: Literal["scrape.completed"] = "scrape.completed"
    job_id: str = Field(min_length=32, max_length=32)
    funds: list[FundPayload]
    rows: list[dict[str, str]]
