"""JSON reader: a list of objects, one object per row."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from speakr2.readers import ReaderError, Sheet, build_sheet


def read(path: Path) -> dict[str, Sheet]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except UnicodeDecodeError:
        raise ReaderError(f"{path}: not UTF-8 text") from None
    except json.JSONDecodeError as exc:
        raise ReaderError(f"{path}: not valid JSON (line {exc.lineno}: {exc.msg})") from None
    if not isinstance(data, list):
        raise ReaderError(f"{path}: must be a JSON list of objects, one per row")
    header: list[str] = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise ReaderError(f"{path}: item {index + 1} is not an object")
        for key, value in item.items():
            if isinstance(value, (dict, list)):
                raise ReaderError(
                    f"{path}: item {index + 1}, {key!r}: nested values are not supported"
                )
            if key not in header:
                header.append(key)
    # JSON has no spreadsheet rows: number items from 1, as "item N".
    body: list[tuple[int, list[Any]]] = [
        (index + 1, [item.get(key) for key in header]) for index, item in enumerate(data)
    ]
    sheet = build_sheet(path.stem, list(header), body)
    sheet.unit = "item"
    return {path.stem: sheet}
