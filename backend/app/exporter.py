from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from app.processing import EXPORT_COLUMNS

EXPORT_HEADERS = {
    "isin": "ISIN",
    "label": "Libellé",
    "source": "Source",
    "figi": "FIGI",
    "ticker": "Ticker",
    "exchange": "Place",
    "instrument_type": "Type instrument",
    "morningstar_rating": "Note Morningstar",
    "morningstar_analyst": "Silver/gold",
    "updated_at": "Date MAJ",
    "yahoo_symbol": "Symbole Yahoo",
    "yahoo_score": "Score Yahoo",
    "morningstar_sustainability": "Durabilité Morningstar",
    "source_urls": "URLs sources",
    "status": "Statut",
    "error": "Erreur",
}


def write_enriched_workbook(rows: list[dict[str, str]], output_path: Path) -> Path:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Scores"
    sheet.append([EXPORT_HEADERS[column] for column in EXPORT_COLUMNS])

    for row in rows:
        sheet.append([row.get(column, "") for column in EXPORT_COLUMNS])

    header_fill = PatternFill("solid", fgColor="1F4E78")
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill

    for column_cells in sheet.columns:
        max_length = max(len(str(cell.value or "")) for cell in column_cells)
        sheet.column_dimensions[get_column_letter(column_cells[0].column)].width = min(max_length + 2, 60)

    workbook.save(output_path)
    return output_path
