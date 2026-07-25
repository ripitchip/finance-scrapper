from __future__ import annotations

from io import BytesIO, StringIO
import csv
from dataclasses import dataclass
import re
import unicodedata
from pathlib import Path

from openpyxl import load_workbook

ISIN_PATTERN = re.compile(r"\b[A-Z]{2}[A-Z0-9]{9}[0-9]\b")
EXCEL_ESCAPE_PATTERN = re.compile(r"_x([0-9A-Fa-f]{4})_")


@dataclass(frozen=True)
class FundRecord:
    isin: str
    label: str = ""
    source: str = ""


def _normalize_header(value: object) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(character for character in text if not unicodedata.combining(character)).strip().lower()


def _clean_value(value: object) -> str:
    text = EXCEL_ESCAPE_PATTERN.sub(lambda match: chr(int(match.group(1), 16)), str(value or ""))
    text = "".join(" " if unicodedata.category(character).startswith("C") else character for character in text)
    return " ".join(text.split())


def _records_from_rows(rows: list[list[object]]) -> list[FundRecord]:
    if not rows:
        return []
    headers = [_normalize_header(value) for value in rows[0]]
    aliases = {
        "isin": {"isin", "code isin"},
        "label": {"libelle", "label", "nom", "name"},
        "source": {"source", "origine"},
    }
    indexes = {
        field: next((index for index, header in enumerate(headers) if header in names), None)
        for field, names in aliases.items()
    }
    isin_index = indexes["isin"]
    if isin_index is None:
        raise ValueError("Missing required ISIN column")

    records: list[FundRecord] = []
    seen: set[str] = set()
    for row in rows[1:]:
        raw_isin = str(row[isin_index] or "").strip().upper() if isin_index < len(row) else ""
        match = ISIN_PATTERN.fullmatch(raw_isin)
        if not match or raw_isin in seen:
            continue
        seen.add(raw_isin)

        def value_for(field: str) -> str:
            index = indexes[field]
            return _clean_value(row[index]) if index is not None and index < len(row) else ""

        records.append(FundRecord(isin=raw_isin, label=value_for("label"), source=value_for("source")))
    return records


def _dedupe(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return result


def extract_isins_from_text(text: str) -> list[str]:
    return _dedupe(ISIN_PATTERN.findall(text.upper()))


def extract_isins_from_csv(content: bytes) -> list[str]:
    return [record.isin for record in extract_funds_from_csv(content)]


def extract_funds_from_csv(content: bytes) -> list[FundRecord]:
    text = content.decode("utf-8-sig", errors="replace")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    rows = [list(row) for row in csv.reader(StringIO(text), dialect)]
    return _records_from_rows(rows)


def extract_isins_from_xlsx(content: bytes) -> list[str]:
    return [record.isin for record in extract_funds_from_xlsx(content)]


def extract_funds_from_xlsx(content: bytes) -> list[FundRecord]:
    workbook = load_workbook(BytesIO(content), data_only=True, read_only=True)
    records: list[FundRecord] = []
    seen: set[str] = set()
    for sheet in workbook.worksheets:
        sheet_rows = [list(row) for row in sheet.iter_rows(values_only=True)]
        for record in _records_from_rows(sheet_rows):
            if record.isin not in seen:
                records.append(record)
                seen.add(record.isin)
    return records


def extract_isins_from_pdf(content: bytes) -> list[str]:
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(content))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    return extract_isins_from_text(text)


def extract_isins_from_file(filename: str, content: bytes) -> list[str]:
    return [record.isin for record in extract_funds_from_file(filename, content)]


def extract_funds_from_file(filename: str, content: bytes) -> list[FundRecord]:
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        return extract_funds_from_csv(content)
    if suffix in {".xlsx", ".xlsm"}:
        return extract_funds_from_xlsx(content)
    if suffix == ".pdf":
        return [FundRecord(isin=isin) for isin in extract_isins_from_pdf(content)]
    raise ValueError(f"Unsupported file type: {suffix or filename}")
