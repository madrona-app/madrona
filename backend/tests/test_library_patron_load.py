"""Loading patrons from a file, and writing them to one
(services/library_patron_load.py, routers/library_patrons.py).

Invariants under test:
  * a preview changes nothing and says what loading would do: patrons
    registered, changed (and which columns), unchanged, skipped;
  * patrons are matched by card number, whatever its case: new ones are
    registered as at the desk (a category's registration period ending
    them), existing ones changed only by the cells filled in, or left alone;
    a new email address signs the patron out of the catalog; loading the
    same file again changes nothing;
  * Madrona's column names and Koha's are read, Koha's address lines put
    together; other columns are ignored and named; commas, semicolons or
    tabs;
  * any wrong row stops the whole load, and each problem is given by the
    line its row starts on; a file that can't be read is refused;
  * writing gives the patrons the list's filters find, in the columns the
    loader reads, so a file written loads back unchanged; formula cells are
    escaped, and unescaped when read;
  * both take the permission to change patrons.
"""
from __future__ import annotations

import csv
import io
from datetime import date

import pytest

from tests.conftest import AuthenticatedClient, enable_app


@pytest.fixture
def lib(auth_setup, client, db_session):
    """A library with two patron categories: Student (ST, registrations of
    12 months) and Staff (STAFF, no end). Ada Okafor (P-1, staff) and Ben
    Lund (P-2) are patrons."""
    from types import SimpleNamespace as NS

    from app.models import LibraryPatron, LibraryPatronCategory

    staff, org, _ = auth_setup
    oid = org.organization_id
    enable_app(db_session, oid, "library")
    student = LibraryPatronCategory(organization_id=oid, name="Student", code="ST", registration_months=12)
    staff_cat = LibraryPatronCategory(organization_id=oid, name="Staff", code="STAFF")
    db_session.add_all([student, staff_cat])
    db_session.flush()
    ada = LibraryPatron(organization_id=oid, card_number="P-1", family_name="Okafor", given_names="Ada",
                        email="ada@example.com", phone="+1 555 0100", category_id=staff_cat.patron_category_id,
                        registered_on=date(2026, 1, 5))
    ben = LibraryPatron(organization_id=oid, card_number="P-2", family_name="Lund", given_names="Ben",
                        registered_on=date(2026, 2, 1))
    db_session.add_all([ada, ben])
    db_session.commit()
    return NS(staff=staff, client=client, db=db_session, org=org, oid=oid, base=f"/api/organizations/{oid}/library",
              student=student, staff_cat=staff_cat, ada=ada, ben=ben)


def _post(client, lib, data: bytes, **form):
    body = {"file": (io.BytesIO(data), "patrons.csv"), "dry_run": "true"}
    body.update({k: str(v).lower() if isinstance(v, bool) else v for k, v in form.items()})
    return client.post(f"{lib.base}/patrons/load", data=body, content_type="multipart/form-data")


def _load(lib, text: str, status=200, **form) -> dict:
    r = _post(lib.staff, lib, text.encode("utf-8"), **form)
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _patron(lib, card):
    from sqlalchemy import func

    from app.models import LibraryPatron

    lib.db.expire_all()
    return lib.db.query(LibraryPatron).filter(
        LibraryPatron.organization_id == lib.oid, func.lower(LibraryPatron.card_number) == card.lower(),
    ).one_or_none()


def _today(lib) -> date:
    from app.services import library_time

    return library_time.today(lib.db, lib.oid)


def _export(client, lib, **params) -> str:
    url = f"{lib.base}/patrons/export"
    if params:
        url += "?" + "&".join(f"{k}={v}" for k, v in params.items())
    r = client.get(url)
    assert r.status_code == 200, r.get_json()
    return r.content.decode("utf-8")


FILE = (
    "Card number,Family name,Given names,Email,Category,Expires on\r\n"
    "P-3,Cruz,Cy,cy@example.com,ST,\r\n"
    "p-1,,,ada@new.example.org,,\r\n"
    "P-4,Diallo,Dee,,staff,2030-06-30\r\n"
)


class TestLoading:
    def test_a_preview_changes_nothing_then_loading_does_what_it_said(self, lib):
        from app.services import library_patrons

        session_before = lib.ada.session_version
        preview = _load(lib, FILE)
        assert {k: preview[k] for k in ("dry_run", "rows", "create", "update", "unchanged", "skip")} == {
            "dry_run": True, "rows": 3, "create": 2, "update": 1, "unchanged": 0, "skip": 0,
        }
        assert preview["problems"] == [] and preview["problems_total"] == 0 and preview["ignored_columns"] == []
        assert preview["changes"] == [
            {"line": 2, "card_number": "P-3", "action": "create", "name": "Cruz, Cy", "fields": []},
            {"line": 3, "card_number": "p-1", "action": "update", "name": "Okafor, Ada",
             "fields": ["Card number", "Email"]},
            {"line": 4, "card_number": "P-4", "action": "create", "name": "Diallo, Dee", "fields": []},
        ]
        assert _patron(lib, "P-3") is None and _patron(lib, "P-1").email == "ada@example.com"

        loaded = _load(lib, FILE, dry_run=False)
        assert (loaded["dry_run"], loaded["create"], loaded["update"]) == (False, 2, 1)
        cy = _patron(lib, "P-3")
        assert (cy.family_name, cy.given_names, cy.email, cy.category_id) == (
            "Cruz", "Cy", "cy@example.com", lib.student.patron_category_id,
        )
        # Registered as at the desk: today, for the category's 12 months.
        assert cy.registered_on == _today(lib)
        assert cy.expires_on == library_patrons.add_months(_today(lib), 12)
        assert cy.created_by_id is not None
        dee = _patron(lib, "P-4")
        assert (dee.category_id, dee.expires_on) == (lib.staff_cat.patron_category_id, date(2030, 6, 30))
        # Empty cells leave Ada as she was; her new address signs her out of the catalog.
        ada = _patron(lib, "P-1")
        assert (ada.card_number, ada.family_name, ada.given_names, ada.email, ada.phone) == (
            "p-1", "Okafor", "Ada", "ada@new.example.org", "+1 555 0100",
        )
        assert ada.session_version == session_before + 1
        assert ada.category_id == lib.staff_cat.patron_category_id

        again = _load(lib, FILE)
        assert (again["create"], again["update"], again["unchanged"]) == (0, 0, 3)

    def test_those_already_patrons_may_be_left_alone(self, lib):
        text = "Card number,Family name,Email\nP-1,Smith,not-an-address\nP-9,New,\n"
        out = _load(lib, text, existing="skip", dry_run=False)
        # Skipped, so its cells aren't checked.
        assert (out["create"], out["update"], out["skip"], out["problems"]) == (1, 0, 1, [])
        assert _patron(lib, "P-1").family_name == "Okafor" and _patron(lib, "P-9").family_name == "New"

    def test_koha_columns_and_its_address_lines(self, lib):
        text = (
            "cardnumber;surname;firstname;categorycode;dateenrolled;dateexpiry;email;streetnumber;address;"
            "streettype;address2;city;state;zipcode;country;phone;mobile;branchcode;password;borrowernotes\n"
            "K-1;Ek;Eve;ST;2025-09-01;2026-08-31;eve@example.com;1;Main;St;Apt 2;Albany;NY;12207;USA;;"
            "+1 555 0101;MAIN;secret;Transferred\n"
            "K-2;Fox;;;;;;;;;;Troy;;;;518 555 0102;518 555 0199;MAIN;;\n"
        )
        preview = _load(lib, text)
        assert preview["ignored_columns"] == ["branchcode", "password"]
        assert (preview["create"], preview["problems"]) == (2, [])
        _load(lib, text, dry_run=False)
        eve = _patron(lib, "K-1")
        assert (eve.registered_on, eve.expires_on, eve.notes, eve.category_id) == (
            date(2025, 9, 1), date(2026, 8, 31), "Transferred", lib.student.patron_category_id,
        )
        assert eve.address == "1 Main St\nApt 2\nAlbany, NY 12207\nUSA"
        # The mobile number where there is no phone; the phone where there is.
        assert eve.phone == "+1 555 0101"
        fox = _patron(lib, "K-2")
        assert (fox.address, fox.phone) == ("Troy", "518 555 0102")

    def test_tab_separated(self, lib):
        out = _load(lib, "Card number\tFamily name\tGiven names\nT-1\tGreen\tGus\n", dry_run=False)
        assert out["create"] == 1 and _patron(lib, "T-1").given_names == "Gus"


class TestProblems:
    def test_any_wrong_row_stops_the_load_and_each_is_given_by_line(self, lib):
        text = (
            "Card number,Family name,Given names,Email,Category,Registered on,Expires on\n"
            ",Nobody,,,,,\n"                                     # 2
            "N-1,One,,,,,\n"                                     # 3
            "n-1,Again,,,,,\n"                                   # 4
            "N-2,Two,,not-an-address,,,\n"                       # 5
            "N-3,Three,,,,12/01/2026,2026-02-30\n"               # 6
            "N-4,Four,,,Visitor,,\n"                             # 7
            "N-5,,Five,,,,\n"                                    # 8
            "N-6,Six,,,,2026-05-01,2026-04-30\n"                 # 9
            f"N-7,Seven,{'x' * 201},,,,\n"                       # 10
            "N-8,Eight,,,,,,extra\n"                             # 11
            "P-2,,,,,,2026-01-31\n"                              # 12: Ben registered 2026-02-01
            '"N-9","Nine,\nwith a line","",,,,\n'                # 13-14
            "N-10,,,,,,\n"                                       # 15
        )
        preview = _load(lib, text)
        assert preview["problems"] == [
            {"line": 2, "message": "No card number: every patron loaded needs one."},
            {"line": 4, "message": "Card number n-1 is on line 3 too."},
            {"line": 5, "message": "Email “not-an-address” isn't an email address such as name@example.org."},
            {"line": 6, "message": "Registered on “12/01/2026” isn't a date written YYYY-MM-DD."},
            {"line": 6, "message": "Expires on “2026-02-30” isn't a date written YYYY-MM-DD."},
            {"line": 7, "message": "No patron category is called “Visitor”."},
            {"line": 8, "message": "A new patron needs a family name."},
            {"line": 9, "message": "The registration would end before it starts."},
            {"line": 10, "message": "Given names is longer than 200 characters."},
            {"line": 11, "message": "This line has more cells than the first line has columns."},
            {"line": 12, "message": "The registration would end before it starts."},
            {"line": 15, "message": "A new patron needs a family name."},
        ]
        assert preview["problems_total"] == 12
        assert (preview["rows"], preview["create"]) == (13, 2)
        refused = _post(lib.staff, lib, text.encode(), dry_run="false")
        assert refused.status_code == 422 and "nothing was loaded" in refused.get_json()["error"]["message"]
        assert _patron(lib, "N-1") is None and _patron(lib, "N-9") is None

    @pytest.mark.parametrize("data, said", [
        (b"", "The file is empty"),
        ("Card number,Family name\nP-9,Ren\xe9e\n".encode("latin-1"), "isn't UTF-8 text"),
        (b"Name,Email\nRen,ren@example.com\n", "No column is the card number"),
        (b"Card number,cardnumber\nP-9,P-9\n", "Two columns are the card number"),
    ])
    def test_a_file_that_cant_be_read(self, lib, data, said):
        r = _post(lib.staff, lib, data)
        assert r.status_code == 422 and said in r.get_json()["error"]["message"]

    def test_a_quotation_mark_never_closed(self, lib):
        import csv

        data = b'Card number,Family name\nP-9,Ren\nP-10,"Ada\n' + b"x" * (csv.field_size_limit() + 10) + b"\n"
        r = _post(lib.staff, lib, data)
        assert r.status_code == 422
        assert r.get_json()["error"]["message"] == (
            f"From line 3, a cell runs on for more than {csv.field_size_limit():,} characters: "
            "a quotation mark there is probably never closed."
        )

    def test_too_many_rows(self, lib, monkeypatch):
        from app.services import library_patron_load

        monkeypatch.setattr(library_patron_load, "MAX_ROWS", 2)
        r = _post(lib.staff, lib, b"Card number,Family name\nA,a\nB,b\nC,c\n")
        assert r.status_code == 422 and "more than 2 patrons" in r.get_json()["error"]["message"]


class TestWriting:
    def test_written_in_the_loaders_columns_and_loaded_back_unchanged(self, lib):
        from app.models import LibraryPatron

        lib.db.add(LibraryPatron(organization_id=lib.oid, card_number="P-5", family_name="=HYPERLINK(\"x\")",
                                 address="1 Main St\nAlbany", registered_on=date(2026, 3, 1)))
        lib.db.commit()
        text = _export(lib.staff, lib)
        assert text.startswith("\ufeff")
        rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"))))
        assert rows[0] == [
            "Card number", "Family name", "Given names", "Email", "Phone", "Address", "Affiliation",
            "Research topic", "Category", "Registered on", "Expires on", "Identity checked on", "Rules accepted on",
            "Notes",
        ]
        # By name: "=HYPERLINK…" sorts before Lund and Okafor.
        assert [r[0] for r in rows[1:]] == ["P-5", "P-2", "P-1"]
        ada = rows[3]
        # A cell a spreadsheet would take for a formula is escaped.
        assert (ada[4], ada[8], ada[9]) == ("'+1 555 0100", "STAFF", "2026-01-05")
        assert rows[1][1] == "'=HYPERLINK(\"x\")" and rows[1][5] == "1 Main St\nAlbany"

        back = _load(lib, text.lstrip("\ufeff"))
        assert (back["unchanged"], back["update"], back["create"], back["problems"]) == (3, 0, 0, [])
        assert _patron(lib, "P-5").family_name == '=HYPERLINK("x")'

    def test_the_patrons_the_lists_filters_find(self, lib):
        text = _export(lib.staff, lib, q="Okafor")
        assert [r[0] for r in csv.reader(io.StringIO(text.lstrip("\ufeff")))][1:] == ["P-1"]
        text = _export(lib.staff, lib, category_id=str(lib.staff_cat.patron_category_id))
        assert [r[0] for r in csv.reader(io.StringIO(text.lstrip("\ufeff")))][1:] == ["P-1"]


class TestPermissions:
    def test_both_take_the_permission_to_change_patrons(self, lib):
        from tests.test_library_requests import _member

        viewer = AuthenticatedClient(lib.client, _member(lib.db, lib.org, ["library.view", "library.patrons.view"]))
        assert viewer.get(f"{lib.base}/patrons").status_code == 200
        assert viewer.get(f"{lib.base}/patrons/export").status_code == 403
        assert _post(viewer, lib, FILE.encode()).status_code == 403
        editor = AuthenticatedClient(lib.client, _member(lib.db, lib.org, [
            "library.view", "library.patrons.view", "library.patrons.edit",
        ]))
        assert editor.get(f"{lib.base}/patrons/export").status_code == 200
        assert _post(editor, lib, FILE.encode(), dry_run="false").status_code == 200
        assert _patron(lib, "P-3") is not None

    def test_the_library_app_must_be_on(self, lib):
        enable_app(lib.db, lib.oid, "library", enabled=False)
        lib.db.commit()
        assert _post(lib.staff, lib, FILE.encode()).status_code == 403
        assert lib.staff.get(f"{lib.base}/patrons/export").status_code == 403
