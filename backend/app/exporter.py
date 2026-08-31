from pathlib import Path
import json

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from app.processing import EXPORT_COLUMNS

EXPORT_HEADERS = {
    "isin": "ISIN",
    "label": "Libellé",
    "source": "Source",
    "boursorama_code": "Code Boursorama",
    "morningstar_rating": "Note Morningstar",
    "risk_level": "Niveau de risque",
    "risk_score": "Score de risque",
    "quantalys_code": "Code Quantalys",
    "quantalys_metrics": "Indicateurs Quantalys",
    "quantalys_history": "Historique Quantalys (5 ans)",
    "updated_at": "Date MAJ",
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

    metrics_sheets = [workbook.create_sheet("Indicateurs Quantalys")]
    metrics_sheets[0].append(["ISIN", "Section", "Indicateur", "Fonds", "Catégorie"])
    
    history_sheets = [workbook.create_sheet("Historique Quantalys")]
    history_sheets[0].append(["ISIN", "Date", "Fonds", "Catégorie", "Référence"])

    for row in rows:
        export_row = dict(row)
        metrics = _json_list(row.get("quantalys_metrics", ""))
        history = _json_list(row.get("quantalys_history", ""))
        export_row["quantalys_metrics"] = f"{len(metrics)} ligne(s) — voir onglet" if metrics else ""
        export_row["quantalys_history"] = f"{len(history)} point(s) — voir onglet" if history else ""
        sheet.append([export_row.get(column, "") for column in EXPORT_COLUMNS])
        
        for metric in metrics:
            current_metrics_sheet = metrics_sheets[-1]
            if current_metrics_sheet.max_row >= 1048576:
                sheet_index = len(metrics_sheets) + 1
                current_metrics_sheet = workbook.create_sheet(f"Indicateurs Quantalys {sheet_index}")
                current_metrics_sheet.append(["ISIN", "Section", "Indicateur", "Fonds", "Catégorie"])
                metrics_sheets.append(current_metrics_sheet)
            current_metrics_sheet.append(
                [
                    row.get("isin", ""),
                    metric.get("section", ""),
                    metric.get("label", ""),
                    metric.get("fonds", ""),
                    metric.get("categorie", ""),
                ]
            )
            
        for point in history:
            current_history_sheet = history_sheets[-1]
            if current_history_sheet.max_row >= 1048576:
                sheet_index = len(history_sheets) + 1
                current_history_sheet = workbook.create_sheet(f"Historique Quantalys {sheet_index}")
                current_history_sheet.append(["ISIN", "Date", "Fonds", "Catégorie", "Référence"])
                history_sheets.append(current_history_sheet)
            current_history_sheet.append(
                [
                    row.get("isin", ""),
                    point.get("date", ""),
                    point.get("fonds", ""),
                    point.get("categorie", ""),
                    point.get("reference", ""),
                ]
            )

    header_fill = PatternFill("solid", fgColor="1F4E78")
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = header_fill

    for current_sheet in workbook.worksheets:
        for cell in current_sheet[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = header_fill
        for column_cells in current_sheet.iter_cols(max_row=500):
            max_length = max(len(str(cell.value or "")) for cell in column_cells)
            current_sheet.column_dimensions[get_column_letter(column_cells[0].column)].width = min(
                max_length + 2, 60
            )

    workbook.save(output_path)
    return output_path


def _json_list(value: str) -> list[dict]:
    if not value:
        return []
    try:
        parsed = json.loads(value)
    except (json.JSONDecodeError, TypeError):
        return []
    return [item for item in parsed if isinstance(item, dict)] if isinstance(parsed, list) else []
