import httpx
import pytest

from app.connectors.openfigi import OPENFIGI_URL, OpenFigiConnector


@pytest.mark.anyio
async def test_openfigi_maps_isins_and_reports_missing_matches():
    async def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == OPENFIGI_URL
        assert request.headers["content-type"] == "application/json"
        return httpx.Response(
            200,
            json=[
                {
                    "data": [
                        {
                            "figi": "BBG000B9XRY4",
                            "ticker": "AAPL",
                            "exchCode": "US",
                            "securityType2": "Common Stock",
                        }
                    ]
                },
                {"warning": "No identifier found."},
            ],
        )

    connector = OpenFigiConnector(transport=httpx.MockTransport(handler))
    results = await connector.fetch_scores_batch(["US0378331005", "FR0000988040"])

    assert results["US0378331005"].fields == {
        "figi": "BBG000B9XRY4",
        "ticker": "AAPL",
        "exchange": "US",
        "instrument_type": "Common Stock",
    }
    assert results["FR0000988040"].error == "No identifier found."
