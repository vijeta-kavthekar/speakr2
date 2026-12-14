"""CSV reader: UTF-8 (with or without a byte-order mark), comma, semicolon or tab separated."""

from __future__ import annotations

import csv
import io
from pathlib import Path

from speakr2.readers import ReaderError, Sheet, build_sheet


def read(path: Path) -> dict[str, Sheet]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ReaderError(
            f"{path}: not UTF-8 text (byte {exc.start}); save the CSV as UTF-8"
        ) from None
    try:
        dialect: type[csv.Dialect] | csv.Dialect = csv.Sniffer().sniff(
            text[:8192], delimiters=",;\t"
        )
    except csv.Error:
        dialect = csv.excel
    # Row numbers count records, so a cell holding a line break still counts as one row.
    rows = list(csv.reader(io.StringIO(text, newline=""), dialect))
    header_at = next((i for i, r in enumerate(rows) if any(c.strip() for c in r)), None)
    if header_at is None:
        return {path.stem: Sheet(name=path.stem, columns=[])}
    body = [(i + 1, list(r)) for i, r in enumerate(rows) if i > header_at]
    return {path.stem: build_sheet(path.stem, list(rows[header_at]), body)}
