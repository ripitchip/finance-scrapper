from __future__ import annotations

from io import BytesIO, StringIO
import csv
import re
from pathlib import Path

from openpyxl import load_workbook

ISIN_PATTERN = re.compile(r"\b[A-Z]{2}[A-Z0-9]{9}[0-9]\b")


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
    text = content.decode("utf-8-sig", errors="replace")
    reader = csv.reader(StringIO(text))
    found: list[str] = []
    for row in reader:
        found.extend(extract_isins_from_text(" ".join(row)))
    return _dedupe(found)


def extract_isins_from_xlsx(content: bytes) -> list[str]:
    workbook = load_workbook(BytesIO(content), data_only=True, read_only=True)
    found: list[str] = []
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows(values_only=True):
            found.extend(extract_isins_from_text(" ".join("" if cell is None else str(cell) for cell in row)))
    return _dedupe(found)


def extract_isins_from_pdf(content: bytes) -> list[str]:
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(content))
    text = "\n".join(page.extract_text() or "" for page in reader.pages)
    return extract_isins_from_text(text)


def extract_isins_from_file(filename: str, content: bytes) -> list[str]:
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        return extract_isins_from_csv(content)
    if suffix in {".xlsx", ".xlsm"}:
        return extract_isins_from_xlsx(content)
    if suffix == ".pdf":
        return extract_isins_from_pdf(content)
    raise ValueError(f"Unsupported file type: {suffix or filename}")
