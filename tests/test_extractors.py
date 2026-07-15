from io import BytesIO

from openpyxl import Workbook

from app.extractors import extract_isins_from_csv, extract_isins_from_xlsx


def test_extract_isins_from_csv_keeps_valid_unique_codes_in_order():
    data = b"name,isin\nFund A,FR0000988040\nFund B,not-an-isin\nFund C,US0378331005\nAgain,FR0000988040\n"

    result = extract_isins_from_csv(data)

    assert result == ["FR0000988040", "US0378331005"]


def test_extract_isins_from_xlsx_scans_all_cells_and_deduplicates():
    workbook = Workbook()
    sheet = workbook.active
    sheet["A1"] = "portfolio"
    sheet["A2"] = "FR0000988040"
    sheet["B3"] = "Apple US0378331005"
    sheet["C4"] = "FR0000988040"
    output = BytesIO()
    workbook.save(output)

    result = extract_isins_from_xlsx(output.getvalue())

    assert result == ["FR0000988040", "US0378331005"]
