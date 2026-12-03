"""Spine and barcode labels (services/library_labels.py,
routers/library_labels.py).

Invariants under test:
  * a call number breaks into spine lines as spines are lettered: LC class
    letters, class number, each cutter, the year; Dewey number and cutter;
    a local prefix on its own line; then the location's code above if
    asked, and the volume, year and copy below;
  * every sheet in the list fits its page, and a label's place on the
    sheet is where the sheet's measurements put it; a sheet measured by
    hand that overlaps or runs off the page is refused;
  * the copies: by barcode in the order given (unknown ones named), or
    those added in a period by the library's days at a location and those
    inside it, not withdrawn, in shelf order;
  * the preview says what each label will say and how many sheets they
    take, starting part way down a sheet; the PDF puts the labels there,
    as many as asked a copy;
  * barcodes a symbology can't draw, and copies without a barcode, are
    refused for barcode labels before anything is drawn;
  * library staff only.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

import pypdfium2 as pdfium
import pytest

from app.services.library_labels import LAYOUTS, MM, PAGES, Layout, LabelsRefused, sheets, spine_lines
from tests.conftest import AuthenticatedClient, enable_app
from tests.test_api_library import TestPermissions as _Permissions


# ---------------------------------------------------------------------------
# What a spine says
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("call_number, lines", [
    ("QA76.73.P98 L88 2019", ["QA", "76.73", ".P98", "L88", "2019"]),
    ("QA76.73 .P98 L88 2019", ["QA", "76.73", ".P98", "L88", "2019"]),
    ("QA76.73.P98L88", ["QA", "76.73", ".P98", "L88"]),
    ("HE396 .E6 W5", ["HE", "396", ".E6", "W5"]),
    ("CD PZ7 .M37", ["CD", "PZ", "7", ".M37"]),
    ("641.5973 SMI", ["641.5973", "SMI"]),
    ("641.5973 S645", ["641.5973", "S645"]),
    ("REF 973.2 A", ["REF", "973.2", "A"]),
    ("FIC SMITH", ["FIC", "SMITH"]),
    ("B WASHINGTON G", ["B", "WASHINGTON", "G"]),
    ("v.2", ["v.2"]),
    (None, []),
    ("  ", []),
])
def test_spine_lines(call_number, lines):
    assert spine_lines(call_number) == lines


# ---------------------------------------------------------------------------
# Sheets
# ---------------------------------------------------------------------------

class TestSheets:
    @pytest.mark.parametrize("key", list(LAYOUTS))
    def test_every_sheet_fits_its_page(self, key):
        layout = LAYOUTS[key]
        layout.check()
        page_w, page_h = PAGES[layout.page]
        # The last label's far corner is on the page, and labels don't touch.
        assert layout.left + (layout.columns - 1) * layout.pitch_x + layout.width <= page_w + 0.5
        assert layout.top + (layout.rows - 1) * layout.pitch_y + layout.height <= page_h + 0.5
        assert layout.pitch_x >= layout.width and layout.pitch_y >= layout.height

    def test_where_a_label_goes(self):
        layout = LAYOUTS["avery-5160"]
        assert layout.per_sheet == 30
        # The first label: 0.1875 in from the left, 0.5 in from the top, 1 in tall.
        assert layout.origin(0) == pytest.approx((0.1875 * 72, (11 - 0.5 - 1) * 72))
        # The fifth: second row, second column.
        assert layout.origin(4) == pytest.approx(((0.1875 + 2.75) * 72, (11 - 1.5 - 1) * 72))
        # The 31st starts the next sheet's top left.
        assert layout.origin(30) == layout.origin(0)
        assert (sheets(0, layout, 1), sheets(30, layout, 1), sheets(31, layout, 1), sheets(2, layout, 30)) == (0, 1, 2, 2)

    @pytest.mark.parametrize("change, said", [
        ({"columns": 0}, "1 to 20 columns"),
        ({"width": 3}, "at least 5 mm"),
        ({"pitch_x": 50}, "can't overlap"),
        ({"columns": 4}, "off the side"),
        ({"rows": 11}, "off the bottom"),
        ({"page": "legal"}, "Letter or A4"),
    ])
    def test_a_measured_sheet_that_cant_be(self, change, said):
        base = {**vars(LAYOUTS["avery-5160"]), "key": "custom", "name": "x"}
        with pytest.raises(LabelsRefused, match=said):
            Layout(**{**base, **change}).check()


# ---------------------------------------------------------------------------
# A library
# ---------------------------------------------------------------------------

@pytest.fixture
def lib(auth_setup, db_session):
    """Hillside Library. Stacks (code ST) with Oversize (OV) inside it; the
    Reading Room (RR). Copies: S1 QA76.73 .P98 v.2 copy 1 in the Stacks, S2
    QA76.9 .D3 in Oversize, S3 PS3611 .A54 in the Stacks, R1 G1253 .C3 in
    the Reading Room, W1 withdrawn in the Stacks, N0 with no barcode; S1,
    S2, R1, W1 and N0 added ten days ago, S3 today."""
    from app.models import BibHolding, BibItem, BibRecord, Organization, ShelvingLocation

    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    db_session.query(Organization).filter(Organization.organization_id == oid).update({"name": "Hillside Library"})
    stacks = ShelvingLocation(organization_id=oid, name="Stacks", code="ST")
    room = ShelvingLocation(organization_id=oid, name="Reading Room", code="RR")
    db_session.add_all([stacks, room])
    db_session.flush()
    oversize = ShelvingLocation(organization_id=oid, name="Oversize", code="OV", parent_id=stacks.location_id)
    db_session.add(oversize)
    db_session.flush()

    def copy(barcode, title, call_number, location, **extra):
        record = BibRecord(organization_id=oid, title=title)
        db_session.add(record)
        db_session.flush()
        holding = BibHolding(organization_id=oid, bib_record_id=record.bib_record_id,
                             location_id=location.location_id, call_number=call_number)
        db_session.add(holding)
        db_session.flush()
        item = BibItem(organization_id=oid, holding_id=holding.holding_id, barcode=barcode, **extra)
        db_session.add(item)
        db_session.flush()
        return item

    copies = NS(
        s1=copy("S1", "Programming Python", "QA76.73 .P98", stacks, enumeration="v.2", copy_number="1"),
        s2=copy("S2", "Data structures", "QA76.9 .D3", oversize),
        s3=copy("S3", "The River at Night", "PS3611 .A54", stacks),
        r1=copy("R1", "Atlas of the Catskills", "G1253 .C3", room),
        w1=copy("W1", "Withdrawn one", "QA1 .W1", stacks, withdrawn=True),
        n0=copy(None, "No barcode yet", "QA2 .N1", stacks),
    )
    ten_days_ago = datetime.now(timezone.utc) - timedelta(days=10)
    for key in ("s1", "s2", "r1", "w1", "n0"):
        db_session.query(BibItem).filter_by(item_id=getattr(copies, key).item_id).update({"created_at": ten_days_ago})
    db_session.commit()
    from app.services import library_time

    return NS(client=staff, org=org, db=db_session, stacks=stacks, room=room, copies=copies,
              today=library_time.today(db_session, oid), url=f"/api/organizations/{oid}/library/labels")


def _post(lib, status=200, **body):
    r = lib.client.post(lib.url, json={"kind": "spine", "format": "json", **body})
    assert r.status_code == status, r.get_json() if r.headers.get("content-type", "").startswith("application/json") else r.status_code
    return r


def _said(r) -> str:
    body = r.get_json()
    return body.get("detail") or body.get("error", {}).get("message", "")


def _added(lib, days_back_from=11, days_back_to=9, **extra):
    return {"start": (lib.today - timedelta(days=days_back_from)).isoformat(),
            "end": (lib.today - timedelta(days=days_back_to)).isoformat(), **extra}


# ---------------------------------------------------------------------------
# Which copies, and what their labels say
# ---------------------------------------------------------------------------

class TestPreview:
    def test_the_sheets_in_the_list(self, lib):
        items = lib.client.get(f"{lib.url}/layouts").get_json()["items"]
        assert [i["key"] for i in items] == list(LAYOUTS)
        assert items[0]["per_sheet"] == 30 and items[0]["page"] == "letter"

    def test_by_barcode_in_the_order_given(self, lib):
        got = _post(lib, barcodes=["R1", " S1 ", "S2"], per_copy=2, start_at=29).get_json()
        assert [lab["barcode"] for lab in got["labels"]] == ["R1", "S1", "S2"]
        assert got["labels"][1]["spine"] == ["QA", "76.73", ".P98", "v.2", "c.1"]
        assert got["labels"][1]["title"] == "Programming Python"
        # Six labels from the 29th place on a sheet of 30: two sheets.
        assert (got["count"], got["sheets"], got["layout"]["key"]) == (6, 2, "avery-5160")

    def test_location_codes_and_no_copy_details(self, lib):
        got = _post(lib, barcodes=["S1", "S2"], include_location_code=True, include_copy=False).get_json()
        assert [lab["spine"] for lab in got["labels"]] == [["ST", "QA", "76.73", ".P98"], ["OV", "QA", "76.9", ".D3"]]

    def test_added_in_a_period_at_a_location_in_shelf_order(self, lib):
        got = _post(lib, added=_added(lib, location_id=str(lib.stacks.location_id))).get_json()
        # Not S3 (added today), R1 (elsewhere) or W1 (withdrawn); S2 is inside the Stacks.
        assert [lab["barcode"] for lab in got["labels"]] == [None, "S1", "S2"]
        everywhere = _post(lib, added=_added(lib, 11, 0)).get_json()
        assert [lab["barcode"] for lab in everywhere["labels"]] == ["R1", "S3", None, "S1", "S2"]

    @pytest.mark.parametrize("body, said", [
        ({"barcodes": ["S1", "NOPE", "ALSO-NOPE"]}, "No copy has these barcodes: NOPE, ALSO-NOPE."),
        ({"barcodes": ["NOPE"]}, "No copy has this barcode: NOPE."),
        ({"barcodes": ["  "]}, "at least one barcode"),
        ({}, "by barcode, or those added in a period"),
        ({"barcodes": ["S1"], "added": {"start": "2026-01-01", "end": "2026-01-02"}}, "by barcode, or those added"),
        ({"added": {"start": "2026-02-01", "end": "2026-01-01"}}, "on or before the last day"),
        ({"added": {"start": "2024-01-01", "end": "2026-01-01"}}, "at most a year"),
        ({"added": {"start": "2001-01-01", "end": "2001-01-02"}}, "No copies were added then"),
        ({"added": {"start": "2026-01-01", "end": "2026-01-02", "location_id": "nope"}}, "isn't this library's"),
        ({"barcodes": ["S1"], "layout": "nope"}, "Choose a label sheet"),
        ({"barcodes": ["S1"], "layout": "custom"}, "Give the sheet's measurements"),
        ({"barcodes": ["S1"], "start_at": 31}, "from 1 to 30"),
        ({"barcodes": ["S1"], "kind": "barcode", "symbology": "codabar"}, "Codabar takes digits"),
        ({"barcodes": ["S1"], "kind": "barcode", "symbology": "code39", "per_copy": 1}, None),
    ])
    def test_refused(self, lib, body, said):
        r = lib.client.post(lib.url, json={"kind": "spine", "format": "json", **body})
        if said is None:
            assert r.status_code == 200
            return
        assert r.status_code == 422 and said in _said(r), r.get_json()

    def test_barcode_labels_need_barcodes_the_symbology_can_draw(self, lib):
        from app.models import BibItem

        r = lib.client.post(lib.url, json={"kind": "barcode", "format": "json",
                                           "added": _added(lib, location_id=str(lib.stacks.location_id))})
        assert r.status_code == 422 and "1 copy has no barcode to print (the first: No barcode yet)" in _said(r)
        lib.db.query(BibItem).filter_by(item_id=lib.copies.s1.item_id).update({"barcode": "s-1"})
        lib.db.commit()
        r = lib.client.post(lib.url, json={"kind": "barcode", "symbology": "code39", "barcodes": ["s-1"]})
        assert r.status_code == 422 and "Code 39 takes capital letters" in _said(r)
        # Spine labels don't need one.
        assert _post(lib, barcodes=["s-1"]).get_json()["count"] == 1


# ---------------------------------------------------------------------------
# The PDF
# ---------------------------------------------------------------------------

def _pages(content: bytes) -> list[pdfium.PdfPage]:
    return list(pdfium.PdfDocument(content))


def _in_label(page, layout: Layout, position: int) -> str:
    """The text inside the label at ``position`` on ``page``."""
    x, y = layout.origin(position)
    return page.get_textpage().get_text_bounded(left=x, bottom=y, right=x + layout.width * MM,
                                                 top=y + layout.height * MM)


class TestPdf:
    def test_spine_labels_where_they_go(self, lib):
        r = lib.client.post(lib.url, json={"kind": "spine", "barcodes": ["S1", "S2", "R1"], "start_at": 30})
        assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
        assert r.headers["content-disposition"] == f'attachment; filename="spine-labels-{lib.today.isoformat()}.pdf"'
        pages = _pages(r.content)
        layout = LAYOUTS["avery-5160"]
        assert len(pages) == 2
        assert _in_label(pages[0], layout, 29).split() == ["QA", "76.73", ".P98", "v.2", "c.1"]
        assert _in_label(pages[0], layout, 0).strip() == ""
        assert _in_label(pages[1], layout, 0).split() == ["QA", "76.9", ".D3"]
        assert _in_label(pages[1], layout, 1).split() == ["G", "1253", ".C3"]

    def test_barcode_labels_as_many_as_asked(self, lib):
        r = lib.client.post(lib.url, json={"kind": "barcode", "barcodes": ["S2", "R1"], "per_copy": 2,
                                           "layout": "avery-l7160", "symbology": "code128", "outline": True})
        assert r.status_code == 200
        [page] = _pages(r.content)
        layout = LAYOUTS["avery-l7160"]
        assert page.get_size() == pytest.approx((210 * MM, 297 * MM))
        texts = [_in_label(page, layout, i) for i in range(5)]
        for text, barcode in zip(texts, ["S2", "S2", "R1", "R1"]):
            assert "Hillside Library" in text and barcode in text
        assert "QA76.9 .D3 Data structures" in texts[0] and texts[4].strip() == ""

    def test_codabar_and_a_measured_sheet(self, lib):
        from app.models import BibItem

        lib.db.query(BibItem).filter_by(item_id=lib.copies.s1.item_id).update({"barcode": "31234000123456"})
        lib.db.commit()
        custom = {"page": "letter", "columns": 2, "rows": 5, "width": 90, "height": 40, "top": 20, "left": 15,
                  "pitch_x": 95, "pitch_y": 45}
        r = lib.client.post(lib.url, json={"kind": "barcode", "barcodes": ["31234000123456"], "layout": "custom",
                                           "custom": custom, "symbology": "codabar", "start_at": 4})
        assert r.status_code == 200
        layout = Layout(key="custom", name="x", **custom)
        [page] = _pages(r.content)
        assert "31234000123456" in _in_label(page, layout, 3) and _in_label(page, layout, 0).strip() == ""
        bad = {**custom, "rows": 7}
        r = lib.client.post(lib.url, json={"kind": "spine", "barcodes": ["S2"], "layout": "custom", "custom": bad})
        assert r.status_code == 422 and "off the bottom" in _said(r)


class TestAccess:
    def test_library_staff_only(self, lib, client, db_session):
        for keys, status in ((["library.view"], 200), (["collections.view"], 403)):
            token, _ = _Permissions()._member(db_session, lib.org, keys)
            assert AuthenticatedClient(client, token).post(
                lib.url, json={"kind": "spine", "format": "json", "barcodes": ["S1"]}).status_code == status
        enable_app(db_session, lib.org.organization_id, "library", enabled=False)
        db_session.commit()
        assert lib.client.get(f"{lib.url}/layouts").status_code == 403
