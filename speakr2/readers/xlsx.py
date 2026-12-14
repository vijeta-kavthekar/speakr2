"""Excel (.xlsx) reader: one sheet per tab, first non-empty row is the header."""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any

from speakr2.readers import ReaderError, Sheet, build_sheet


def read(path: Path) -> dict[str, Sheet]:
    from openpyxl import load_workbook
    from openpyxl.utils.exceptions import InvalidFileException

    try:
        workbook = load_workbook(path, read_only=True, data_only=True)
    except (InvalidFileException, zipfile.BadZipFile, KeyError, OSError) as exc:
        raise ReaderError(f"{path}: not a readable Excel file ({exc})") from None
    try:
        sheets: dict[str, Sheet] = {}
        for ws in workbook.worksheets:
            header: list[Any] | None = None
            body: list[tuple[int, list[Any]]] = []
            for number, values in enumerate(ws.iter_rows(values_only=True), start=1):
                cells = list(values)
                if header is None:
                    if any(v is not None and str(v).strip() for v in cells):
                        header = cells
                    continue
                body.append((number, cells))
            sheets[ws.title] = build_sheet(ws.title, header or [], body)
        return sheets
    finally:
        workbook.close()
