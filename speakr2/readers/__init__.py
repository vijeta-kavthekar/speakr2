"""Read spreadsheets (Excel, CSV, JSON) into plain sheets of rows.

A *sheet* is one grid of cells with a header row: an Excel tab, a CSV file or a
JSON list of objects. Turning sheets into rows per language is the job of
``speakr2.tables``.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = ["SUFFIXES", "Cell", "ReaderError", "Sheet", "clean_cell", "read_sheets"]

Cell = str | int | float | bool | dt.date | dt.datetime | dt.time | None
SUFFIXES = (".xlsx", ".xlsm", ".csv", ".json")


class ReaderError(Exception):
    """A spreadsheet could not be read."""


@dataclass
class Sheet:
    """One grid of cells: its name, its column names in order, and its rows."""

    name: str
    columns: list[str]
    rows: list[dict[str, Cell]] = field(default_factory=list)
    #: Spreadsheet row number of each row, for messages (header is row 1).
    row_numbers: list[int] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    #: What a row is called in messages: "row" in spreadsheets, "item" in JSON.
    unit: str = "row"

    def location(self, index: int) -> str:
        return f"{self.name} {self.unit} {self.row_numbers[index]}"


def clean_cell(value: Any) -> Cell:
    """Strip text, turn blank text into ``None``, keep numbers and dates."""
    if value is None:
        return None
    if isinstance(value, str):
        text = value.strip().replace("\r\n", "\n")
        return text or None
    if isinstance(value, (bool, int, float, dt.date, dt.datetime, dt.time)):
        if isinstance(value, float) and value != value:  # NaN
            return None
        return value
    raise ReaderError(f"unsupported cell value {value!r}")


def build_sheet(name: str, header: list[Any], body: list[tuple[int, list[Any]]]) -> Sheet:
    """Make a sheet from a header row and numbered body rows, checking the header."""
    columns: list[str] = []
    keep: list[int] = []
    notes: list[str] = []
    seen: dict[str, int] = {}
    for index, raw in enumerate(header):
        label = "" if raw is None else str(raw).strip()
        if not label:
            if any(
                index < len(cells) and clean_cell(cells[index]) is not None for _, cells in body
            ):
                notes.append(f"column {index + 1} has values but no header; it is ignored")
            continue
        key = label.casefold()
        if key in seen:
            raise ReaderError(
                f"{name}: column {label!r} appears twice (columns {seen[key] + 1} and {index + 1})"
            )
        seen[key] = index
        columns.append(label)
        keep.append(index)
    sheet = Sheet(name=name, columns=columns, notes=notes)
    for number, cells in body:
        row = {
            col: clean_cell(cells[i]) if i < len(cells) else None
            for col, i in zip(columns, keep, strict=True)
        }
        if all(v is None for v in row.values()):
            continue
        sheet.rows.append(row)
        sheet.row_numbers.append(number)
    return sheet


def read_sheets(path: str | Path) -> dict[str, Sheet]:
    """Every sheet in a file: each tab of an Excel file, or the one sheet of a CSV or JSON file."""
    path = Path(path)
    suffix = path.suffix.lower()
    if not path.is_file():
        raise ReaderError(f"{path}: file not found")
    if suffix in (".xlsx", ".xlsm"):
        from speakr2.readers import xlsx

        return xlsx.read(path)
    if suffix == ".csv":
        from speakr2.readers import csv

        return csv.read(path)
    if suffix == ".json":
        from speakr2.readers import json

        return json.read(path)
    raise ReaderError(
        f"{path}: unsupported file type {suffix or '(none)'}; use {', '.join(SUFFIXES)}"
    )
