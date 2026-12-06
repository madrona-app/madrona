"""The words of a library's notices: its own, or Madrona's.

A notice (services/library_notices.py ``compose``), emailed or printed as a
letter, says in turn: a greeting with the patron's name; an opening
paragraph; the copies it is about, each with its day; what the patron can
do in their library account; a closing paragraph; the library's footer
(its settings); and the library's name.

The library may put the subject, the opening and the closing of each kind
of notice in its own words (``KEYS``): a copy ready to collect, a loan due
soon, each of the three overdue notices apart (a first reminder can be
gentler than the last), and a loan counted as lost. Whatever it leaves is
Madrona's (``STANDARD``). The greeting, the list, the days, the account
link and the amounts charged stay as Madrona writes them: they are the
facts of the notice, and must say the same in every library's words.

Placeholders, each in braces: ``{library}``, the library's name, anywhere;
``{name}``, the patron's name (empty when it isn't known), in the opening
and closing only: a subject shows on a phone's locked screen, so it never
names the patron. A word in braces that isn't one of these is refused when
the words are saved, so a typo never reaches a patron as "{nmae}".

A subject is one line, at most 200 characters. An opening or closing left
empty says nothing there. Words saved the same as Madrona's are kept as
Madrona's, so they follow any change to them.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy.orm import Session

from app.models import LibraryNotice, LibraryNoticeText

# Each kind of notice, and stage of an overdue one, the library may word.
KEYS: tuple[tuple[str, int], ...] = (
    ("hold_ready", 0), ("due_soon", 0), ("overdue", 1), ("overdue", 2), ("overdue", 3), ("lost", 0),
)
LABELS = {
    ("hold_ready", 0): "Ready to collect",
    ("due_soon", 0): "Due soon",
    ("overdue", 1): "Overdue: first notice",
    ("overdue", 2): "Overdue: second notice",
    ("overdue", 3): "Overdue: third notice",
    ("lost", 0): "Counted as lost",
}
MAX_SUBJECT = 200
MAX_PARAGRAPH = 2000
PLACEHOLDERS = {"library": "The library's name", "name": "The patron's name (not in the subject)"}
_IN_SUBJECT = {"library"}
_BRACED = re.compile(r"\{([^{}\s]*)\}")


@dataclass(frozen=True)
class Texts:
    subject: str
    opening: str
    closing: str


_OVERDUE = Texts(
    subject="Overdue at {library}",
    opening="These were due back at the library and are overdue. Please return them as soon as you can:",
    closing="",
)
STANDARD: dict[tuple[str, int], Texts] = {
    ("hold_ready", 0): Texts(
        subject="Ready for you at {library}",
        opening="These are ready for you to collect at the library:",
        closing="",
    ),
    ("due_soon", 0): Texts(
        subject="Due back soon at {library}",
        opening="These are due back at the library soon:",
        closing="",
    ),
    ("overdue", 1): _OVERDUE,
    ("overdue", 2): _OVERDUE,
    ("overdue", 3): _OVERDUE,
    ("lost", 0): Texts(
        subject="Counted as lost at {library}",
        opening="These are now counted as lost. If you still have them, please bring them back to the library:",
        closing="",
    ),
}


class WordsRefused(ValueError):
    """Said to staff: why these words can't be saved."""


def key_of(kind: str, stage: int) -> tuple[str, int]:
    """The key for a notice of ``kind`` at ``stage``; ValueError if none."""
    key = (kind, stage if kind == "overdue" else 0)
    if key not in STANDARD:
        raise ValueError(f"No such notice: {kind} {stage}")
    return key


def key_for(notices: list[LibraryNotice]) -> tuple[str, int]:
    """The words one email or letter about ``notices`` (all one kind) is in:
    for overdue notices, those of the latest stage among them."""
    kind = notices[0].kind
    stage = max((n.stage or 0) for n in notices) if kind == "overdue" else 0
    return key_of(kind, max(stage, 1) if kind == "overdue" else 0)


def check(subject: str | None, opening: str | None, closing: str | None) -> None:
    """Refuse words that can't be sent (WordsRefused)."""
    if subject is not None:
        if not subject.strip():
            raise WordsRefused("Give the subject, or use the standard one.")
        if "\n" in subject or "\r" in subject:
            raise WordsRefused("The subject is one line.")
        if len(subject) > MAX_SUBJECT:
            raise WordsRefused(f"The subject is at most {MAX_SUBJECT} characters.")
    for where, value, allowed in (
        ("subject", subject, _IN_SUBJECT), ("opening", opening, set(PLACEHOLDERS)),
        ("closing", closing, set(PLACEHOLDERS)),
    ):
        if value is None:
            continue
        if len(value) > MAX_PARAGRAPH:
            raise WordsRefused(f"The {where} is at most {MAX_PARAGRAPH} characters.")
        unknown = sorted({m.group(1) for m in _BRACED.finditer(value)} - allowed)
        if unknown:
            known = " and ".join(f"{{{p}}}" for p in sorted(allowed))
            if "name" in unknown and where == "subject":
                raise WordsRefused("The subject can't name the patron: it shows on a phone's locked screen.")
            raise WordsRefused(
                f"The {where} has {', '.join('{' + u + '}' for u in unknown)}, which isn't filled in. "
                f"It can use {known}."
            )


def fill(words: str, *, library: str, name: str) -> str:
    """``words`` with its placeholders filled in."""
    values = {"library": library, "name": name}
    return _BRACED.sub(lambda m: values.get(m.group(1), m.group(0)), words)


def _row(db: Session, org_id: UUID, key: tuple[str, int]) -> LibraryNoticeText | None:
    return db.query(LibraryNoticeText).filter(
        LibraryNoticeText.organization_id == org_id, LibraryNoticeText.kind == key[0],
        LibraryNoticeText.stage == key[1],
    ).first()


def _merged(row: LibraryNoticeText | None, key: tuple[str, int]) -> Texts:
    standard = STANDARD[key]
    if row is None:
        return standard
    return Texts(
        subject=row.subject if row.subject is not None else standard.subject,
        opening=row.opening if row.opening is not None else standard.opening,
        closing=row.closing if row.closing is not None else standard.closing,
    )


def words(db: Session, org_id: UUID, key: tuple[str, int]) -> Texts:
    """The words the library's notices of ``key`` are in."""
    return _merged(_row(db, org_id, key), key)


def everything(db: Session, org_id: UUID) -> list[dict]:
    """Each kind of notice: its words, Madrona's, and whether they differ."""
    rows = {(r.kind, r.stage): r for r in db.query(LibraryNoticeText).filter(LibraryNoticeText.organization_id == org_id)}
    out = []
    for key in KEYS:
        texts, standard = _merged(rows.get(key), key), STANDARD[key]
        out.append({
            "kind": key[0], "stage": key[1], "label": LABELS[key],
            "subject": texts.subject, "opening": texts.opening, "closing": texts.closing,
            "standard": {"subject": standard.subject, "opening": standard.opening, "closing": standard.closing},
            "own": texts != standard,
        })
    return out


def save(db: Session, org_id: UUID, key: tuple[str, int], *, subject: str | None, opening: str | None,
         closing: str | None, user_id: UUID | None, now: datetime) -> Texts:
    """Put ``key``'s notices in these words; None, or the same as Madrona's:
    Madrona's. Not committed."""
    check(subject, opening, closing)
    standard = STANDARD[key]
    subject = None if subject is None or subject == standard.subject else subject
    opening = None if opening is None or opening == standard.opening else opening
    closing = None if closing is None or closing == standard.closing else closing
    row = _row(db, org_id, key)
    if subject is None and opening is None and closing is None:
        if row is not None:
            db.delete(row)
        return standard
    if row is None:
        row = LibraryNoticeText(organization_id=org_id, kind=key[0], stage=key[1])
        db.add(row)
    row.subject, row.opening, row.closing = subject, opening, closing
    row.updated_at, row.updated_by = now, user_id
    return _merged(row, key)
