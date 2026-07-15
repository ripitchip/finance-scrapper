from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class ScoreResult:
    source: str
    fields: dict[str, str] = field(default_factory=dict)
    source_url: str = ""
    error: str = ""


class ScoreConnector(Protocol):
    source: str

    async def fetch_scores(self, isin: str) -> ScoreResult:
        """Fetch source-specific fields for one ISIN."""
