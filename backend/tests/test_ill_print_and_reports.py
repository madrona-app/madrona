"""What interlibrary loan prints (routers/ill_print.py, services/ill_print.py)
and reports (routers/ill_reports.py, services/ill_reports.py).

Invariants under test:
  * straps, labels and lists of what to find say what they should, of the
    requests of one's own libraries and no others;
  * nothing printed for the library lending something says who it is for,
    nor for whoever runs interlibrary loan, unless they work for the library
    borrowing it;
  * each report counts what it says it does, in the period and of the
    libraries asked for, and is the same as a file;
  * a library's staff get reports of their own libraries only; and no report
    says who a request was for.
"""
from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import date, timedelta
from urllib.parse import urlencode

import pypdfium2 as pdfium
import pytest

from app.models import IllRequest, Organization
from app.services import ill_print, ill_reports, library_time
from app.services.ill_print import Place, Slip
from tests.conftest import without_ids_and_times
from tests.test_ill_libraries import TODAY, call, ill, person, said, staff_of  # noqa: F401 - ill is a fixture
from tests.test_ill_requests import act, four, hourly, lid, mail, place, tell_time  # noqa: F401 - fixtures


def words(pdf: bytes) -> list[str]:
    """What each page of a PDF says."""
    return [page.get_textpage().get_text_bounded() for page in pdfium.PdfDocument(pdf)]


MAPLE = Place("Maple Library", "MAPLE", "1 Main St", "Mapleton, NY 00001", "R2", "Back door")
OAK = Place("Oak Library", "OAK", "2 Oak St", "Oakham, NY 00002")


def slip(number=1, **more) -> Slip:
    return Slip(**{"number": number, "title": "The Overstory", "author": "Powers, Richard", "format": "Book",
                   "borrower": MAPLE, "lender": OAK, "call_number": "FIC POW", "due_on": date(2027, 1, 6), **more})


class TestWhatIsPrinted:
    def test_straps_are_three_to_a_sheet(self):
        pages = words(ill_print.straps([slip(n) for n in range(1, 5)], "letter"))
        assert [("ILL1" in p, "ILL3" in p, "ILL4" in p) for p in pages] == [(True, True, False), (False, False, True)]
        for said_ in ("The Overstory", "Powers, Richard", "Book · FIC POW", "Due back Jan 6, 2027", "FOR", "Maple Library",
                      "Courier stop R2", "1 Main St", "Mapleton, NY 00001", "RETURN TO", "Oak Library", "2 Oak St"):
            assert said_ in pages[0]
        assert "For Ada" in words(ill_print.straps([slip(reader="Ada")], "a4"))[0]

    def test_long_things_are_cut_to_fit(self):
        long = slip(title="A very long title, " * 40, author="x" * 300,
                    borrower=Place("The Library of " + "Somewhere " * 30, "X", "s" * 200, "t" * 200, "c" * 60, "n" * 500))
        assert "…" in words(ill_print.straps([long], "letter"))[0]
        for sheet in ill_print.SHEETS.values():
            words(ill_print.labels([long], sheet, 1))
        assert "…" in words(ill_print.pick_list([long], "a4", TODAY))[0]

    def test_a_label_for_each_parcel(self):
        sheet = ill_print.SHEETS["avery-5163"]
        birch = Place("Birch Library", "BIRCH")
        out = [slip(1), slip(2), slip(3, borrower=birch), slip(4, borrower=birch, back=True)]
        [page] = words(ill_print.labels(out, sheet, 1))
        assert page.count("Maple Library") == 1 and "From Oak Library · ILL1, ILL2" in page
        # What is going back goes to the one it came from.
        assert "From Birch Library · ILL4" in page
        assert len(words(ill_print.labels(out, sheet, 9))) == 2
        with pytest.raises(ill_print.LabelsRefused):
            ill_print.labels(out, sheet, 11)

    def test_sheets_fit_their_paper(self):
        for sheet in ill_print.SHEETS.values():
            sheet.check()

    def test_what_to_find_is_in_the_order_it_is_shelved(self):
        elm = Place("Elm Library", "ELM")
        slips = [slip(1, call_number="QA76.9"), slip(2, call_number="QA76.73"), slip(3, location="Annex"),
                 slip(4, lender=elm, call_number=None, note="Any edition", respond_by=date(2026, 12, 14))]
        elms, oaks = words(ill_print.pick_list(slips, "letter", TODAY))
        assert "To find at Elm Library" in elms and "To find at Oak Library" in oaks
        assert "No call number" in elms and "Any edition" in elms and "Answer by Dec 14, 2026" in elms
        assert oaks.index("ILL2") < oaks.index("ILL1") < oaks.index("ILL3")
        many = words(ill_print.pick_list([slip(n) for n in range(1, 30)], "letter", TODAY))
        assert len(many) == 3 and "page 2 of 3" in many[1]


class TestPrinting:
    def pdf(self, four, who, kind, *requests, status=200, **more):
        client = who if not isinstance(who, str) else four.at[who]
        r = client.post(f"{four.base}/print", content_type="application/json", data=json.dumps(
            {"kind": kind, "requests": [x["request_id"] for x in requests], **more}))
        assert r.status_code == status, r.get_json()
        if status != 200:
            return said(r.get_json())
        assert r.headers["content-type"] == "application/pdf"
        return "\n".join(words(r.content))

    def test_each_library_prints_its_own(self, four):
        first, second = place(four, "Oak"), place(four, "Elm", who="Oak")
        page = self.pdf(four, "Oak", "list", first)
        assert "To find at Oak Library" in page and "FIC Oak" in page and "Answer by" in page
        # It is due when it would be, sent today.
        assert f"Due back {ill_print._day(TODAY + timedelta(days=28))}" in self.pdf(four, "Oak", "straps", first, second)
        assert "isn't for your library to find" in self.pdf(four, "Oak", "list", second, status=422)
        self.pdf(four, "Elm", "straps", first, status=404)
        self.pdf(four, "Birch", "straps", second, status=404)
        assert "ILL1" in self.pdf(four, four.admin, "labels", first, second, sheet="avery-5164")
        assert "Choose a sheet" in self.pdf(four, "Oak", "labels", first, status=422)
        assert "Start at a label" in self.pdf(four, "Oak", "labels", first, status=422, sheet="avery-5164", start_at=7)

    def test_the_reader_is_named_only_by_their_own_library(self, four):
        made = place(four, "Oak")
        assert "Ada Reader" not in self.pdf(four, "Oak", "straps", made, reader=True)
        assert "Ada Reader" not in self.pdf(four, "Maple", "straps", made)
        assert "For Ada Reader" in self.pdf(four, "Maple", "straps", made, reader=True)
        for kind in ("list", "straps"):
            page = self.pdf(four, "Oak", kind, made, reader=True)
            assert "29999" not in without_ids_and_times(page) and "likes trees" not in page

    def test_nor_by_whoever_runs_it_unless_they_work_there(self, four):
        made, theirs = place(four, "Oak"), place(four, "Elm", who="Oak", title="Barkskins")
        runs_it, _ = person(four, ["ill.view", "ill.request", "ill.manage"])
        for who in (four.admin, runs_it):
            page = self.pdf(four, who, "straps", made, theirs, reader=True)
            assert "ILL1" in page and "ILL2" in page and "Ada Reader" not in page
        # Their own library's are named; the other's aren't.
        both = staff_of(four, four.lib["Maple"], keys=("ill.view", "ill.request", "ill.manage"))
        page = self.pdf(four, both, "straps", made, theirs, reader=True)
        assert page.count("For Ada Reader") == 1
        assert "For Ada Reader" in self.pdf(four, both, "straps", made, reader=True)
        assert "Ada Reader" not in self.pdf(four, both, "straps", theirs, reader=True)

    def test_one_nobody_is_asked_for(self, four):
        made = act(four, "Oak", place(four, "Oak"), "cannot")
        assert "No library is being asked for request 1" in self.pdf(four, "Maple", "straps", made, status=422)

    def test_the_sheets(self, four):
        assert {"key": "avery-5163", "name": ill_print.SHEETS["avery-5163"].name, "per_sheet": 10} in call(
            four.at["Oak"], "get", f"{four.base}/print/sheets")["items"]


DAYS = {"start": TODAY.isoformat(), "end": (TODAY + timedelta(days=10)).isoformat()}


class TestReports:
    def report(self, four, who, key, status=200, **params):
        client = who if not isinstance(who, str) else four.at[who]
        return call(client, "get", f"{four.base}/reports/{key}?{urlencode({**DAYS, **params})}", status=status)

    def rows(self, four, who, key, *columns, **params):
        return [tuple(r[c] for c in columns) for r in self.report(four, who, key, **params)["rows"]]

    @pytest.fixture
    def worked(self, four, monkeypatch):
        """Maple borrows from Oak, its second choice, and can't get a film.
        Birch doesn't answer Oak, so Elm lends to it."""
        tell_time(monkeypatch, TODAY)
        one = place(four, "Elm", "Oak")
        act(four, "Elm", one, "cannot", reason="in_use")
        film = place(four, "Elm", title="=The Trees", author=None, format="dvd")
        act(four, "Elm", film, "cannot", reason="not_lent", note="Sorry")
        four.two = place(four, "Birch", "Elm", who="Oak", title="the overstory", patron_name="Bo Reader")
        four.db.query(IllRequest).update({"created_at": library_time.now()})
        four.db.commit()
        tell_time(monkeypatch, TODAY + timedelta(days=2))
        act(four, "Oak", one, "ship")
        tell_time(monkeypatch, TODAY + timedelta(days=4))
        act(four, "Maple", one, "receive")
        tell_time(monkeypatch, TODAY + timedelta(days=8))
        assert hourly(four)["expired"] == 1
        tell_time(monkeypatch, TODAY + timedelta(days=9))
        act(four, "Elm", four.two, "ship", due_on=(TODAY + timedelta(days=10)).isoformat())
        return four

    def test_by_library(self, worked):
        borrowing = ("library", "placed", "borrowed", "filled", "days_to_come")
        assert self.rows(worked, worked.admin, "libraries", *borrowing) == [
            ("Birch Library", 0, 0, None, None), ("Elm Library", 0, 0, None, None), ("Maple Library", 2, 1, 50, 4.0),
            ("Oak Library", 1, 0, 100, None)]
        lending = ("asked", "lent", "cannot", "expired", "lent_rate", "days_to_send", "net")
        assert self.rows(worked, worked.admin, "libraries", *lending) == [
            (1, 0, 0, 1, 0, None, 0), (3, 1, 2, 0, 33, 1.0, 1), (0, 0, 0, 0, None, None, -1), (1, 1, 0, 0, 100, 2.0, 1)]
        totals = self.report(worked, worked.admin, "libraries")["totals"]
        assert {k: totals[k] for k in (*borrowing, *lending)} == {
            "library": "Together", "placed": 3, "borrowed": 1, "filled": 67, "days_to_come": 4.0, "asked": 5, "lent": 2,
            "cannot": 2, "expired": 1, "lent_rate": 40, "days_to_send": 1.5, "net": 1}

    def test_what_is_undone_never_was(self, worked):
        act(worked, "Elm", worked.two, "undo")
        assert self.rows(worked, "Elm", "libraries", "lent", "asked") == [(0, 3)]

    def test_only_the_days_asked_for(self, worked):
        later = {"start": (TODAY + timedelta(days=1)).isoformat()}
        assert self.rows(worked, worked.admin, "libraries", "placed", "lent", **later) == [(0, 0), (0, 1), (0, 0), (0, 1)]
        day = (TODAY + timedelta(days=2)).isoformat()
        assert self.rows(worked, worked.admin, "between", "lender", "borrower", "lent", start=day, end=day) == [
            ("Oak Library", "Maple Library", 1)]

    def test_days_are_the_groups(self, worked):
        # 3 in the afternoon in Greenwich is the next day in New Zealand.
        worked.db.query(Organization).filter_by(organization_id=worked.org.organization_id).update(
            {"timezone": "Pacific/Auckland"})
        worked.db.commit()
        day = TODAY.isoformat()
        assert self.rows(worked, worked.admin, "formats", "placed", start=day, end=day) == []
        assert self.rows(worked, worked.admin, "formats", "placed") == [(2,), (1,)]

    def test_months(self, worked):
        out = self.report(worked, worked.admin, "months", start="2026-11-15", end="2026-12-31")
        assert [(r["month"], r["placed"], r["borrowed"], r["lent"], r["refused"]) for r in out["rows"]] == [
            ("2026-11", 0, 0, 0, 0), ("2026-12", 3, 1, 2, 3)]
        assert out["totals"]["lent"] == 2

    def test_the_others(self, worked, monkeypatch):
        admin = worked.admin
        assert self.rows(worked, admin, "between", "lender", "borrower", "lent") == [
            ("Elm Library", "Oak Library", 1), ("Oak Library", "Maple Library", 1)]
        assert [(a.lower(), b, c) for a, b, c in self.rows(worked, admin, "titles", "title", "placed", "lent")] == [
            ("the overstory", 2, 2), ("=the trees", 1, 0)]
        assert self.rows(worked, admin, "formats", "format", "placed", "borrowed", "lent") == [
            ("Book", 2, 1, 2), ("DVD", 1, 0, 0)]
        assert sorted(self.rows(worked, admin, "refusals", "library", "why", "times")) == [
            ("Birch Library", "Didn’t answer", 1), ("Elm Library", "Doesn’t lend it", 1), ("Elm Library", "On loan or on hold", 1)]
        unfilled = ("number", "borrower", "libraries", "status", "placed")
        assert self.rows(worked, admin, "unfilled", *unfilled) == [
            (2, "Maple Library", 1, "Nobody could lend it", TODAY.isoformat())]
        act(worked, "Maple", {"request_id": request_id(worked, 2)}, "cancel")
        assert self.rows(worked, admin, "unfilled", *unfilled)[0][3] == "Cancelled"
        assert self.rows(worked, admin, "overdue", "number") == []
        tell_time(monkeypatch, TODAY + timedelta(days=12))
        assert self.rows(worked, admin, "overdue", "number", "lender", "late") == [(3, "Elm Library", 2)]
        requests = ("number", "lender", "status", "placed", "sent", "arrived", "libraries")
        day = [(TODAY + timedelta(days=n)).isoformat() for n in range(10)]
        assert self.rows(worked, admin, "requests", *requests) == [
            (1, "Oak Library", "Borrowed", day[0], day[2], day[4], 2), (2, None, "Cancelled", day[0], None, None, 1),
            (3, "Elm Library", "On its way", day[0], day[9], None, 2)]

    def test_people_get_their_own_libraries(self, worked):
        out = self.report(worked, "Maple", "libraries")
        assert [r["library"] for r in out["rows"]] == ["Maple Library"] and out["totals"] is None
        assert self.rows(worked, "Maple", "between", "lender") == [("Oak Library",)]
        assert self.rows(worked, "Birch", "between", "lender") == []
        # Those it made, and those it lent.
        assert {who: self.rows(worked, who, "requests", "number") for who in ("Maple", "Oak", "Elm", "Birch")} == {
            "Maple": [(1,), (2,)], "Oak": [(1,), (3,)], "Elm": [(3,)], "Birch": []}
        assert self.rows(worked, "Elm", "unfilled", "number") == []
        assert self.rows(worked, worked.admin, "requests", "number", library=lid(worked, "Elm")) == [(3,)]
        self.report(worked, "Maple", "libraries", library=lid(worked, "Oak"), status=403)
        self.report(worked, "Maple", "libraries", library=str(uuid.uuid4()), status=404)
        nobody, _ = person(worked, ["ill.view"])
        for key in ill_reports.REPORTS:
            out = self.report(worked, nobody, key)
            assert not any(any(isinstance(v, int) and v for v in r.values()) for r in out["rows"]), key

    @pytest.mark.parametrize("key", ill_reports.REPORTS)
    def test_never_say_who_for(self, worked, key):
        out = without_ids_and_times(said(self.report(worked, worked.admin, key)) + self.file(worked, worked.admin, key))
        for secret in ("Ada", "ada@", "29999", "likes trees", "Bo Reader"):
            assert secret not in out

    def file(self, four, who, key, **params):
        client = who if not isinstance(who, str) else four.at[who]
        r = client.get(f"{four.base}/reports/{key}?{urlencode({**DAYS, **params, 'format': 'csv'})}")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
        return r.content.decode("utf-8-sig")

    @pytest.mark.parametrize("key", ill_reports.REPORTS)
    def test_as_files(self, worked, key):
        shown = self.report(worked, worked.admin, key)
        head, *rows = csv.reader(io.StringIO(self.file(worked, worked.admin, key)))
        assert len(head) == len(shown["columns"]) and set(head) >= {c["label"] for c in shown["columns"] if c["kind"] != "percent"}
        assert len(rows) == len(shown["rows"]) + (shown["totals"] is not None)
        # Nothing a spreadsheet would run.
        assert not any(cell.startswith("=") for row in rows for cell in row)

    def test_asked_wrongly(self, four):
        assert {r["key"] for r in call(four.at["Oak"], "get", f"{four.base}/reports")["items"]} == set(ill_reports.REPORTS)
        self.report(four, "Oak", "nonsense", status=404)
        assert "before the first" in said(self.report(four, "Oak", "months", start="2027-01-01", end="2026-01-01", status=422))
        assert "at most" in said(self.report(four, "Oak", "months", start="2000-01-01", end="2026-01-01", status=422))
        # The last month, unless it says.
        out = call(four.at["Oak"], "get", f"{four.base}/reports/libraries")
        assert (out["start"], out["end"]) == ((TODAY - timedelta(days=30)).isoformat(), TODAY.isoformat())


def request_id(four, number):
    return str(four.db.query(IllRequest.request_id).filter(IllRequest.number == number).scalar())
