"""Call numbers in shelf order.

Text order puts QA76.9 after QA76.73 and 641.5 after 641.47, which is not
how the shelf runs. ``shelf_key`` turns a call number into a key that
sorts as Library of Congress and Dewey call numbers are shelved, and local
schemes (FIC SMITH, B WASHINGTON, REF 973.2 A) sensibly:

- letters compare as letters (QA before QB);
- the first number is a whole number (QA76 before QA761; 641 before 1000),
  as is a number after a space (a year, a volume: 2019 before 2020);
- a number after a point or after letters is a decimal: the class number's
  fraction (QA76.73 before QA76.9; 641.47 before 641.5) and a cutter's
  number (P98 is P .98, so P8 comes after P75);
- at the same place, a whole number comes before letters, and letters
  before a decimal, so QA76 .P98 (a cutter under QA76) comes before
  QA76.73, and 641 SMI before 641.5.

Case and punctuation other than the point are ignored. A call-number range
(``in_range``) includes everything filed under its last call number: to
QA76 takes in QA76.73.P98.
"""

from __future__ import annotations

import re

_TOKENS = re.compile(r"\d+|[A-Z]+|\.|\s+")

WHOLE, LETTERS, DECIMAL = 0, 1, 2

Key = tuple[tuple[int, int | str], ...]


def shelf_key(call_number: str | None) -> Key:
    """The key ``call_number`` sorts by on the shelf; empty for none."""
    if not call_number:
        return ()
    out: list[tuple[int, int | str]] = []
    after = "start"
    seen_number = False
    for match in _TOKENS.finditer(call_number.upper()):
        token = match.group()
        if token == ".":
            after = "point"
        elif token.isspace():
            after = "space"
        elif token.isdigit():
            if seen_number and after in ("point", "letters"):
                out.append((DECIMAL, token))
            else:
                out.append((WHOLE, int(token)))
            seen_number = True
            after = "number"
        else:
            out.append((LETTERS, token))
            after = "letters"
    return tuple(out)


def in_range(key: Key, low: Key | None, high: Key | None) -> bool:
    """Whether ``key`` is from ``low`` to ``high`` (either may be open), with
    everything filed under ``high`` included."""
    if low and key < low:
        return False
    if high and key > high and key[:len(high)] != high:
        return False
    return True
