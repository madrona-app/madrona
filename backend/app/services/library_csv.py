"""CSV cells the Library app writes and reads.

A spreadsheet opening a CSV file takes a cell starting =, +, -, @, a tab or
a carriage return for a formula, so text from a record or a patron could run
as one on a librarian's machine. Such a cell is written with a ' before it,
which spreadsheets show as text, and that ' is taken off when the file is
read back (services/library_patron_load.py).
"""

from __future__ import annotations

FORMULA_STARTS = ("=", "+", "-", "@", "\t", "\r")
# Spreadsheets read a CSV file as UTF-8 only when it starts with this.
BOM = "\ufeff"


def escape(value: str) -> str:
    """``value`` as a cell no spreadsheet takes for a formula."""
    if value and value[0] in FORMULA_STARTS:
        return "'" + value
    return value


def unescape(cell: str) -> str:
    """A cell as typed: trimmed, and without the ' written before a formula."""
    cell = cell.strip()
    if len(cell) > 1 and cell[0] == "'" and cell[1] in FORMULA_STARTS:
        return cell[1:]
    return cell
