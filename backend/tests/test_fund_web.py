from app.connectors.fund_web import (
    FundWebConnector,
    _code_from_url,
    _error_summary,
    _metric_rows,
    _quantalys_urls_from_search_html,
    _quantalys_url_from_products,
)


def test_code_from_url_ignores_trailing_slash():
    assert _code_from_url("https://www.quantalys.com/Fonds/2015061/") == "2015061"


def test_browser_errors_are_reduced_to_one_log_line():
    error = TimeoutError("Locator.click: timeout\nCall log:\n- retrying")

    assert _error_summary(error) == "TimeoutError: Locator.click: timeout"
    assert _error_summary(ValueError("")) == "ValueError"


def test_metric_rows_flatten_sections_for_export():
    scores = {
        "Performances": {
            "1 an": {"fonds": "8,2 %", "categorie": "6,1 %"},
            "Volatilité": "12,4 %",
        }
    }

    assert _metric_rows(scores) == [
        {
            "section": "Performances",
            "label": "1 an",
            "fonds": "8,2 %",
            "categorie": "6,1 %",
        },
        {
            "section": "Performances",
            "label": "Volatilité",
            "fonds": "12,4 %",
            "categorie": "",
        },
    ]


def test_quantalys_template_accepts_an_isin():
    connector = FundWebConnector(
        quantalys_url_template="https://example.test/funds/{isin}"
    )

    assert connector.quantalys_url_template.format(isin="FR0013436664").endswith(
        "/FR0013436664"
    )


def test_quantalys_search_results_are_decoded_and_deduplicated():
    content = """
    https%3A%2F%2Fwww.quantalys.com%2FFonds%2F75027&amp;rut=one
    https://www.quantalys.com/Fonds/75027
    https%3A%2F%2Fwww.quantalys.com%2FFonds%2FSynthese%2F97814
    """

    assert _quantalys_urls_from_search_html(content) == [
        "https://www.quantalys.com/Fonds/75027",
        "https://www.quantalys.com/Fonds/97814",
    ]


def test_quantalys_product_search_resolves_only_the_exact_isin():
    products = [
        {"sCodeISIN": "FR0013436664", "sNom": "Zenith World", "ID_Produit": 824081},
        {"sCodeISIN": "FR0000000000", "sNom": "Other", "ID_Produit": 123},
    ]

    assert (
        _quantalys_url_from_products(products, "FR0013436664")
        == "https://www.quantalys.com/Fonds/824081"
    )
    assert _quantalys_url_from_products(products, "LU0000000000") == ""
