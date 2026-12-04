"""Notices printed as letters (services/library_notice_letters.py,
routers/library_notices.py /letters).

Invariants under test:
  * letters wait for notices that couldn't be emailed (no address), one
    per patron and kind; one no longer true (the copy came back, the hold
    went) waits no more; emailed notices never wait;
  * printing makes a PDF, a letter a page or more, saying what the email
    would: the letterhead, the date, the patron's name and address where a
    window envelope shows it (or that there is no postal address), the
    subject, each item and what more there is to say; then marks the
    notices printed, by whom, so they wait no more but can be printed
    again; on Letter or A4;
  * nothing to print, another library's letters, are refused;
  * reading takes library.circulation.view, printing .manage.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pypdfium2 as pdfium
import pytest

from app.services.library_notice_letters import MM, WINDOWS
from tests.conftest import AuthenticatedClient, enable_app
from tests.test_api_library import TestPermissions as _Permissions


@pytest.fixture
def lib(auth_setup, db_session):
    """Hillside Library with a letterhead. Ada (no email; an address) has
    two overdue loans, The River at Night and Birds; Ben (no email, no
    address) a copy ready to collect; Cy (an email) an overdue loan, sent.
    Dee's overdue loan came back after her notice."""
    from app.models import (
        BibHolding, BibItem, BibRecord, LibraryHold, LibraryLoan, LibraryNotice, LibraryPatron, Organization,
        OrganizationBranding,
    )

    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    db_session.query(Organization).filter(Organization.organization_id == oid).update({"name": "Hillside Library"})
    db_session.add(OrganizationBranding(organization_id=oid, letterhead_name="Hillside Public Library",
                                        letterhead_address_line1="12 Main Street",
                                        letterhead_city_state_zip="Montpelier, VT 05602"))
    people = NS(
        ada=LibraryPatron(organization_id=oid, family_name="Okafor", given_names="Ada", card_number="P-1",
                          address="45 River Road\nBarre, VT 05641"),
        ben=LibraryPatron(organization_id=oid, family_name="Lund", given_names="Ben", card_number="P-2"),
        cy=LibraryPatron(organization_id=oid, family_name="Cruz", given_names="Cy", card_number="P-3",
                         email="cy@example.com"),
        dee=LibraryPatron(organization_id=oid, family_name="Diaz", given_names="Dee", card_number="P-4"),
    )
    db_session.add_all(vars(people).values())
    db_session.flush()

    def copy(title, barcode, status="checked_out"):
        record = BibRecord(organization_id=oid, title=title)
        db_session.add(record)
        db_session.flush()
        holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id)
        db_session.add(holding)
        db_session.flush()
        item = BibItem(organization_id=oid, holding_id=holding.holding_id, barcode=barcode, status=status)
        db_session.add(item)
        db_session.flush()
        return record, item

    now = datetime.now(timezone.utc)
    due = date.today() - timedelta(days=5)

    def loan(patron, title, barcode, returned=False):
        _, item = copy(title, barcode)
        made = LibraryLoan(organization_id=oid, patron_id=patron.patron_id, item_id=item.item_id,
                           loaned_at=now - timedelta(days=26), due_at=now - timedelta(days=5),
                           returned_at=now - timedelta(days=1) if returned else None)
        db_session.add(made)
        db_session.flush()
        return made

    def notice(patron, kind, batch, *, loan_=None, hold=None, title, status="no_address"):
        db_session.add(LibraryNotice(
            organization_id=oid, patron_id=patron.patron_id, kind=kind, stage=1 if kind == "overdue" else 0,
            loan_id=loan_.loan_id if loan_ else None, hold_id=hold.hold_id if hold else None, about_on=due,
            title=title, batch_id=batch, status=status, sent_at=now if status == "sent" else None,
        ))

    batches = NS(ada=uuid.uuid4(), ben=uuid.uuid4(), cy=uuid.uuid4(), dee=uuid.uuid4())
    notice(people.ada, "overdue", batches.ada, loan_=loan(people.ada, "The River at Night", "R-1"),
           title="The River at Night")
    notice(people.ada, "overdue", batches.ada, loan_=loan(people.ada, "Birds of the Hudson Valley", "B-1"),
           title="Birds of the Hudson Valley")
    atlas, atlas_copy = copy("Atlas of the Catskills", "A-1", status="awaiting_pickup")
    hold = LibraryHold(organization_id=oid, patron_id=people.ben.patron_id, bib_record_id=atlas.bib_record_id,
                       item_id=atlas_copy.item_id, status="ready", ready_at=now, pickup_by=date.today() + timedelta(days=7))
    db_session.add(hold)
    db_session.flush()
    notice(people.ben, "hold_ready", batches.ben, hold=hold, title="Atlas of the Catskills")
    notice(people.cy, "overdue", batches.cy, loan_=loan(people.cy, "Sent one", "S-1"), title="Sent one",
           status="sent")
    notice(people.dee, "overdue", batches.dee, loan_=loan(people.dee, "Back already", "K-1", returned=True),
           title="Back already")
    db_session.commit()
    return NS(client=staff, org=org, db=db_session, people=people, batches=batches,
              url=f"/api/organizations/{oid}/library/notices/letters")


def _said(r) -> str:
    body = r.get_json()
    return body.get("detail") or body.get("error", {}).get("message", "")


def _text(content: bytes) -> list[str]:
    return [page.get_textpage().get_text_range() for page in pdfium.PdfDocument(content)]


class TestWaiting:
    def test_what_waits(self, lib):
        got = lib.client.get(lib.url).get_json()
        assert [(w["patron"], w["kind"], w["items"], w["has_address"]) for w in got["waiting"]] == [
            ("Ben Lund", "hold_ready", 1, False), ("Ada Okafor", "overdue", 2, True)]
        assert got["waiting"][1]["kind_label"] == "Overdue" and got["printed"] == []


class TestPrinting:
    def test_every_letter_then_marked(self, lib):
        from app.models import LibraryNotice

        r = lib.client.post(lib.url, json={})
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
        assert r.headers["content-disposition"].startswith('attachment; filename="notices-')
        pages = _text(r.content)
        assert len(pages) == 2
        ben, ada = pages
        assert "Ready for you at Hillside Library" in ben and "Atlas of the Catskills" in ben
        assert "No postal address on file" in ben
        for words in ("Hillside Public Library", "12 Main Street", "Ada Okafor", "45 River Road", "Barre, VT 05641",
                      "Overdue at Hillside Library", "Dear Ada Okafor,", "The River at Night",
                      "Birds of the Hudson Valley"):
            assert words in ada, words
        assert "Sent one" not in "".join(pages) and "Back already" not in "".join(pages)

        lib.db.expire_all()
        printed = lib.db.query(LibraryNotice).filter(LibraryNotice.printed_at.isnot(None)).all()
        assert sorted(n.title for n in printed) == ["Atlas of the Catskills", "Birds of the Hudson Valley",
                                                    "The River at Night"]
        assert all(n.printed_by_id is not None for n in printed)
        got = lib.client.get(lib.url).get_json()
        assert got["waiting"] == [] and sorted(p["patron"] for p in got["printed"]) == ["Ada Okafor", "Ben Lund"]
        assert all(p["printed_at"] for p in got["printed"])
        # Nothing left to print, unless asked for by name: printed again.
        r = lib.client.post(lib.url, json={})
        assert r.status_code == 422 and _said(r) == "There are no letters to print."
        again = lib.client.post(lib.url, json={"batch_ids": [str(lib.batches.ada)], "page": "a4"})
        assert again.status_code == 200 and len(_text(again.content)) == 1

    def test_the_address_shows_in_the_envelope_window(self, lib):
        for page, size in (("letter", (8.5 * 72, 11 * 72)), ("a4", (210 * MM, 297 * MM))):
            r = lib.client.post(lib.url, json={"batch_ids": [str(lib.batches.ada)], "page": page})
            assert r.status_code == 200
            [pdf_page] = list(pdfium.PdfDocument(r.content))
            assert pdf_page.get_size() == pytest.approx(size)
            left, top, width, height = WINDOWS[page]
            in_window = pdf_page.get_textpage().get_text_bounded(
                left=left, right=left + width, top=size[1] - top, bottom=size[1] - top - height)
            assert "Ada Okafor" in in_window and "45 River Road" in in_window and "Barre, VT 05641" in in_window
            assert "Overdue at" not in in_window

    def test_a_long_letter_runs_on(self, lib):
        from app.models import LibraryNotice

        for i in range(45):
            lib.db.add(LibraryNotice(
                organization_id=lib.org.organization_id, patron_id=lib.people.ada.patron_id, kind="due_soon",
                stage=0, about_on=date.today() + timedelta(days=2 + i), title=f"Book number {i}",
                batch_id=lib.batches.ada, status="no_address",
            ))
        lib.db.commit()
        r = lib.client.post(lib.url, json={"batch_ids": [str(lib.batches.ada)]})
        pages = _text(r.content)
        assert len(pages) >= 2 and "continued" in pages[1] and "Book number 44" in "".join(pages)

    @pytest.mark.parametrize("body, said", [
        ({"batch_ids": ["nope"]}, "Those aren't letters."),
        ({"batch_ids": [str(uuid.uuid4())]}, "aren't this library's"),
        ({"page": "legal"}, None),
    ])
    def test_refused(self, lib, body, said):
        r = lib.client.post(lib.url, json=body)
        assert r.status_code == 422
        if said:
            assert said in _said(r)

    def test_an_emailed_notice_isnt_printed(self, lib):
        r = lib.client.post(lib.url, json={"batch_ids": [str(lib.batches.cy)]})
        assert r.status_code == 422


class TestTheLogAndAccess:
    def test_the_notices_list_says_printed(self, lib):
        lib.client.post(lib.url, json={"batch_ids": [str(lib.batches.ben)]})
        listed = lib.client.get(lib.url.removesuffix("/letters"), params={"status": "no_address"}).get_json()
        printed = {n["title"]: n["printed_at"] for n in listed["items"]}
        assert printed["Atlas of the Catskills"] and printed["The River at Night"] is None

    def test_viewers_read_managers_print(self, lib, client, db_session):
        token, _ = _Permissions()._member(db_session, lib.org, ["library.view", "library.circulation.view"])
        viewer = AuthenticatedClient(client, token)
        assert viewer.get(lib.url).status_code == 200
        assert viewer.post(lib.url, json={}).status_code == 403
        token, _ = _Permissions()._member(db_session, lib.org, ["library.circulation.view", "library.circulation.manage"])
        assert AuthenticatedClient(client, token).post(lib.url, json={}).status_code == 200
