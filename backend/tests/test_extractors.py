from io import BytesIO
from pathlib import Path

from openpyxl import Workbook

from app.extractors import extract_funds_from_csv, extract_funds_from_xlsx, extract_isins_from_csv, extract_isins_from_xlsx


def test_extract_isins_from_csv_keeps_valid_unique_codes_in_order():
    data = b"name,isin\nFund A,FR0000988040\nFund B,not-an-isin\nFund C,US0378331005\nAgain,FR0000988040\n"

    result = extract_isins_from_csv(data)

    assert result == ["FR0000988040", "US0378331005"]


def test_extract_isins_from_xlsx_scans_all_cells_and_deduplicates():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["ISIN", "Libellé", "Source"])
    sheet["A2"] = "FR0000988040"
    sheet["A3"] = "US0378331005"
    sheet["B3"] = "Apple"
    sheet["C4"] = "FR0000988040"
    output = BytesIO()
    workbook.save(output)

    result = extract_isins_from_xlsx(output.getvalue())

    assert result == ["FR0000988040", "US0378331005"]


def test_extract_funds_preserves_business_columns():
    records = extract_funds_from_csv(
        "ISIN,Libellé,Source\nFR0013436664,ZENITH WORLD ISR,BQ\n".encode()
    )

    assert records[0].isin == "FR0013436664"
    assert records[0].label == "ZENITH WORLD ISR"
    assert records[0].source == "BQ"


def test_reference_csv_and_xlsx_normalize_to_same_records():
    fixtures = Path(__file__).parents[2] / "tests-data"
    csv_records = extract_funds_from_csv((fixtures / "Liste-MR-Thomas.csv").read_bytes())
    xlsx_records = extract_funds_from_xlsx((fixtures / "Liste-MR-Thomas.xlsx").read_bytes())

    assert len(csv_records) == 1068
    assert csv_records == xlsx_records
