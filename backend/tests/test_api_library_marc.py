"""MARC import and export through the API: preview, import, matching to the
library's own headings and locations, duplicates, barcodes, field-level
restrictions, permissions, the app gate, and the round trip."""
from __future__ import annotations

import io
from uuid import uuid4

import pytest
from pymarc import Field, Leader, Record, Subfield

from tests.conftest import AuthenticatedClient, enable_app
from tests.test_api_library import TestPermissions


@pytest.fixture(autouse=True)
def _library_enabled(auth_setup, db_session):
    _, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()


def _lib(org):
    return f"/api/organizations/{org.organization_id}/library"


def _f(tag, ind, *subs):
    return Field(tag=tag, indicators=list(ind), subfields=[Subfield(c, v) for c, v in subs])


def _marc(title, *, isbn=None, author=None, lc=None, subject=None, location=None, barcodes=(), extra=()):
    r = Record()
    r.leader = Leader("00000cam a2200000 i 4500")
    r.add_field(Field(tag="008", data="020808s2003    enk           000 f eng d"))
    if isbn:
        r.add_field(_f("020", "  ", ("a", isbn)))
    if author:
        subs = [("a", author + ","), ("e", "author.")]
        if lc:
            subs.append(("0", f"http://id.loc.gov/authorities/names/{lc}"))
        r.add_field(_f("100", "1 ", *subs))
    r.add_field(_f("245", "10", ("a", title + " /"), ("c", "by someone.")))
    if subject:
        r.add_field(_f("650", " 0", ("a", subject)))
    if location or barcodes:
        r.add_field(_f("852", "  ", *([("b", location)] if location else []), ("h", "CALL 1")))
        for b in barcodes:
            r.add_field(_f("876", "  ", ("p", b)))
    for f in extra:
        r.add_field(f)
    return r


def _file(*records, fmt="marc"):
    if fmt == "marc":
        return b"".join(r.as_marc() for r in records)
    from app.services.marc_crosswalk import write_marcxml

    return write_marcxml(list(records))


def _upload(client, org, data, **form):
    body = {"file": (io.BytesIO(data), "records.mrc"), "dry_run": "true"}
    body.update({k: str(v).lower() if isinstance(v, bool) else v for k, v in form.items()})
    return client.post(f"{_lib(org)}/import", data=body, content_type="multipart/form-data")


class TestPreview:
    def test_reports_without_writing(self, auth_setup, db_session):
        from app.models import BibRecord, ShelvingLocation

        client, org, _ = auth_setup
        db_session.add(ShelvingLocation(organization_id=org.organization_id, name="Main", code="MAIN"))
        db_session.commit()
        existing = client.post(f"{_lib(org)}/records", json={"title": "Already here", "isbn": "9780000000002"})
        assert existing.status_code == 201

        data = _file(
            _marc("First", isbn="9780000000001", location="MAIN", barcodes=["B1"]),
            _marc("Duplicate of existing", isbn="9780000000002"),
            _marc("Duplicate within file", isbn="9780000000001"),
            _marc("Somewhere else", location="NOPE"),
        )
        r = _upload(client, org, data)
        assert r.status_code == 200, r.get_json()
        body = r.get_json()
        assert (body["dry_run"], body["total"], body["new"], body["duplicates"]) == (True, 4, 2, 2)
        assert body["by_type"] == {"book": 4}
        assert body["unknown_locations"] == ["NOPE"]
        dups = {rec["title"]: rec["duplicate"] for rec in body["records"]}
        assert dups["First"] is None
        assert "already in the library" in dups["Duplicate of existing"]
        assert dups["Duplicate within file"] == "Same ISBN as record 1 in this file"
        db_session.expire_all()
        assert db_session.query(BibRecord).filter_by(organization_id=org.organization_id).count() == 1

    def test_bad_files(self, auth_setup):
        client, org, _ = auth_setup
        r = _upload(client, org, b"")
        assert r.status_code == 422 and "empty" in r.get_json()["error"]["message"]
        r = _upload(client, org, b"<collection><record>")
        assert r.status_code == 422 and "MARCXML" in r.get_json()["error"]["message"]


class TestImport:
    def test_records_headings_holdings_and_items(self, auth_setup, db_session):
        from app.models import BibItem, BibRecord, LibraryName, LibrarySubject, ShelvingLocation

        client, org, _ = auth_setup
        oid = org.organization_id
        main = ShelvingLocation(organization_id=oid, name="Main Library", code="MAIN")
        keller = LibraryName(organization_id=oid, heading="Keller, Helen", lcnaf_id="n79005614")
        topic = LibrarySubject(organization_id=oid, heading="Blind", vocabulary="lcsh")
        db_session.add_all([main, keller, topic])
        db_session.commit()

        data = _file(
            # Matches the existing name by LC id (heading differs) and the subject by heading.
            _marc("The story of my life", author="Keller, Helen, 1880-1968", lc="n79005614", subject="Blind",
                  location="MAIN", barcodes=["B1", "B2"]),
            # A new name and subject; the same new name again in the next record.
            _marc("Second book", author="Newname, Nora", subject="Braille", location="main"),
            _marc("Third book", author="Newname, Nora", location="NOPE", barcodes=["B1"]),
            fmt="xml",
        )
        r = _upload(client, org, data, dry_run=False)
        assert r.status_code == 200, r.get_json()
        body = r.get_json()
        assert (body["created"], body["skipped_duplicates"]) == (3, 0)
        assert (body["names_added"], body["names_matched"]) == (1, 2)
        assert (body["subjects_added"], body["subjects_matched"]) == (1, 1)
        assert (body["holdings"], body["items"], body["items_skipped"]) == (3, 2, 1)
        assert any("barcode B1 is already in use" in w for w in body["warnings"])

        db_session.expire_all()
        recs = {r.title: r for r in db_session.query(BibRecord).filter_by(organization_id=oid).all()}
        story = recs["The story of my life"]
        assert [link.name_id for link in story.name_links] == [keller.name_id]
        assert [link.subject_id for link in story.subject_links] == [topic.subject_id]
        assert story.holdings[0].location_id == main.location_id
        assert story.marc_json["fields"]
        assert recs["Second book"].holdings[0].location_id == main.location_id  # code matched case-insensitively
        third = recs["Third book"].holdings[0]
        assert third.location_id is None and third.shelving_notes == "Location from import: NOPE"
        assert recs["Second book"].name_links[0].name_id == recs["Third book"].name_links[0].name_id
        assert db_session.query(BibItem).filter_by(organization_id=oid, barcode="B1").count() == 1
        assert db_session.query(LibraryName).filter_by(organization_id=oid).count() == 2

    def test_duplicates_skipped_or_created(self, auth_setup, db_session):
        from app.models import BibRecord

        client, org, _ = auth_setup
        data = _file(_marc("Once", isbn="9781111111111"))
        assert _upload(client, org, data, dry_run=False).get_json()["created"] == 1
        again = _upload(client, org, data, dry_run=False).get_json()
        assert (again["created"], again["skipped_duplicates"]) == (0, 1)
        forced = _upload(client, org, data, dry_run=False, duplicates="create").get_json()
        assert forced["created"] == 1
        db_session.expire_all()
        assert db_session.query(BibRecord).filter_by(organization_id=org.organization_id, isbn="9781111111111").count() == 2

    def test_headings_of_another_organization_are_never_matched(self, auth_setup, db_session):
        from app.models import LibraryName, Organization

        client, org, _ = auth_setup
        other = Organization(name="Other", slug=f"o-{uuid4().hex[:8]}", status="active")
        db_session.add(other)
        db_session.flush()
        theirs = LibraryName(organization_id=other.organization_id, heading="Shared, Name", lcnaf_id="n00000001")
        db_session.add(theirs)
        db_session.commit()
        r = _upload(client, org, _file(_marc("Mine", author="Shared, Name", lc="n00000001")), dry_run=False)
        assert r.get_json()["names_added"] == 1
        db_session.expire_all()
        mine = db_session.query(LibraryName).filter_by(organization_id=org.organization_id).one()
        assert mine.name_id != theirs.name_id

    def test_a_record_without_a_title_is_left_out(self, auth_setup):
        client, org, _ = auth_setup
        no_title = Record()
        no_title.leader = Leader("00000cam a2200000 i 4500")
        no_title.add_field(_f("020", "  ", ("a", "9782222222222")))
        body = _upload(client, org, _file(no_title, _marc("Has a title")), dry_run=False).get_json()
        assert body["created"] == 1
        assert body["errors"] == ["Record 1 has no title (245 $a) and was left out."]


class TestExport:
    def _import(self, client, org, *records):
        r = _upload(client, org, _file(*records), dry_run=False)
        assert r.status_code == 200, r.get_json()

    def _read(self, resp):
        from app.services.marc_crosswalk import read_records

        body = resp.data if hasattr(resp, "data") else resp.content
        assert resp.status_code == 200, body[:300]
        return [rec for _, rec in read_records(body)[0]]

    def test_round_trip_keeps_fields_madrona_does_not_model(self, auth_setup):
        client, org, _ = auth_setup
        local = _f("999", "  ", ("a", "kept as it came"))
        self._import(client, org, _marc("Round trip", isbn="9783333333333", author="Writer, Ann", extra=[local]))
        resp = client.get(f"{_lib(org)}/export")
        assert resp.headers["Content-Type"].startswith("application/marcxml+xml")
        assert resp.headers["Content-Disposition"].startswith('attachment; filename="library-records-')
        (rec,) = self._read(resp)
        assert str(rec["999"]) == str(local)
        assert rec["020"]["a"] == "9783333333333"
        assert rec["100"]["a"].startswith("Writer, Ann")

    def test_edits_win_and_holdings_come_from_madrona(self, auth_setup):
        client, org, _ = auth_setup
        self._import(client, org, _marc("Original title"))
        rid = client.get(f"{_lib(org)}/records").get_json()["items"][0]["bib_record_id"]
        client.patch(f"{_lib(org)}/records/{rid}", json={"title": "Corrected title"})
        hid = client.post(f"{_lib(org)}/records/{rid}/holdings", json={"call_number": "NEW 1"}).get_json()["holding_id"]
        client.post(f"{_lib(org)}/records/{rid}/holdings/{hid}/items", json={"barcode": "EXP-1"})
        (rec,) = self._read(client.get(f"{_lib(org)}/export?format=marc"))
        assert rec["245"]["a"].startswith("Corrected title")
        assert [f["h"] for f in rec.get_fields("852")] == ["NEW 1"]
        assert [f["p"] for f in rec.get_fields("876")] == ["EXP-1"]

    def test_notes_about_the_copy_come_in_and_go_out_with_their_privacy(self, auth_setup):
        client, org, _ = auth_setup
        provenance = _f("561", "1 ", ("3", "Copy 2:"), ("a", "Bookplate of a made-up collector."))
        source = _f("541", "  ", ("a", "Example Books."), ("h", "$400"))
        preview = _upload(client, org, _file(_marc("With provenance", extra=[provenance, source]))).get_json()
        assert preview["records"][0]["copy_notes"] == 2
        done = _upload(client, org, _file(_marc("With provenance", extra=[provenance, source])), dry_run=False)
        assert done.get_json()["copy_notes"] == 2
        rid = client.get(f"{_lib(org)}/records").get_json()["items"][0]["bib_record_id"]
        notes = client.get(f"{_lib(org)}/records/{rid}").get_json()["copy_notes"]
        assert [(n["note_type"], n["is_private"], n["applies_to"], n["text"]) for n in notes] == [
            ("provenance", False, "Copy 2", "Bookplate of a made-up collector."),
            ("acquisition", True, None, "Example Books. $400"),
        ]
        # Edited in Madrona, and a new note added; the export follows.
        client.patch(f"{_lib(org)}/records/{rid}/copy-notes/{notes[1]['copy_note_id']}", json={"is_private": False})
        client.post(f"{_lib(org)}/records/{rid}/copy-notes", json={"note_type": "binding", "text": "Original boards."})
        (rec,) = self._read(client.get(f"{_lib(org)}/export"))
        assert [str(f) for f in rec.get_fields("541", "561", "563")] == [
            "=541  1\\$aExample Books.$h$400",
            "=561  1\\$3Copy 2$aBookplate of a made-up collector.",
            "=563  \\\\$aOriginal boards.",
        ]

    def test_filters_and_ids(self, auth_setup):
        client, org, _ = auth_setup
        self._import(client, org, _marc("Alpha"), _marc("Beta"), _marc("Gamma"))
        assert len(self._read(client.get(f"{_lib(org)}/export?q=Beta"))) == 1
        ids = [r["bib_record_id"] for r in client.get(f"{_lib(org)}/records").get_json()["items"][:2]]
        assert len(self._read(client.get(f"{_lib(org)}/export?ids={','.join(ids)}"))) == 2
        assert client.get(f"{_lib(org)}/export?format=pdf").status_code == 422

    def test_export_cap(self, auth_setup, monkeypatch):
        from app.fastapi_app.routers import library_marc

        client, org, _ = auth_setup
        self._import(client, org, _marc("One"), _marc("Two"))
        monkeypatch.setattr(library_marc, "MAX_EXPORT", 1)
        r = client.get(f"{_lib(org)}/export")
        assert r.status_code == 422 and "Narrow the search" in str(r.get_json())

    def test_hidden_fields_stay_out_of_the_file(self, auth_setup, monkeypatch):
        client, org, _ = auth_setup
        self._import(client, org, _marc("Secretive", extra=[_f("500", "  ", ("a", "Donor asked for privacy"))]))
        monkeypatch.setattr(
            "app.services.field_access_service.get_restricted_fields",
            lambda *a, **k: {"notes"},
        )
        (rec,) = self._read(client.get(f"{_lib(org)}/export"))
        assert not rec.get_fields("500")
        assert "Donor asked" not in str(rec)


class TestOrganizationCode:
    """With the library's MARC organization code set, exports name the library,
    an export brought back in is known for what it is, and notes about other
    libraries' copies stay out."""

    CODE = "XxMadT"

    def _set(self, client, org, code=CODE):
        r = client.put(f"{_lib(org)}/settings", json={"marc_org_code": code})
        assert r.status_code == 200, r.get_json()

    def _read(self, resp):
        return TestExport._read(None, resp)

    def test_exports_name_the_library(self, auth_setup):
        client, org, _ = auth_setup
        self._set(client, org)
        made = client.post(f"{_lib(org)}/records", json={"title": "Made here"}).get_json()["bib_record_id"]
        hid = client.post(f"{_lib(org)}/records/{made}/holdings", json={"call_number": "H 1"}).get_json()["holding_id"]
        client.post(f"{_lib(org)}/records/{made}/copy-notes",
                    json={"note_type": "binding", "text": "Original boards.", "holding_id": hid})
        (rec,) = self._read(client.get(f"{_lib(org)}/export?ids={made}&format=marc"))
        assert (rec["001"].data, rec["003"].data) == (made, self.CODE)
        assert str(rec["040"]) == f"=040  \\\\$a{self.CODE}$c{self.CODE}"
        assert rec["852"].get_subfields("a", "h") == [self.CODE, "H 1"]
        assert rec["563"].get_subfields("a", "5") == ["Original boards.", self.CODE]

    def test_an_imported_records_number_moves_to_035(self, auth_setup):
        client, org, _ = auth_setup
        self._set(client, org)
        source = _marc("From elsewhere", extra=[Field(tag="001", data="src-77"), Field(tag="003", data="XxSrc"),
                                                _f("040", "  ", ("a", "XxSrc"), ("c", "XxSrc"))])
        assert _upload(client, org, _file(source), dry_run=False).status_code == 200
        rid = client.get(f"{_lib(org)}/records").get_json()["items"][0]["bib_record_id"]
        (rec,) = self._read(client.get(f"{_lib(org)}/export"))
        assert (rec["001"].data, rec["003"].data) == (rid, self.CODE)
        assert [f["a"] for f in rec.get_fields("035")] == ["(XxSrc)src-77"]
        assert rec["040"].get_subfields("d") == []  # not changed here
        client.patch(f"{_lib(org)}/records/{rid}", json={"title": "Changed here"})
        (rec,) = self._read(client.get(f"{_lib(org)}/export"))
        assert rec["040"].get_subfields("a", "c", "d") == ["XxSrc", "XxSrc", self.CODE]

    def test_an_export_brought_back_is_the_same_record(self, auth_setup):
        client, org, _ = auth_setup
        self._set(client, org)
        # No ISBN, LCCN or OCLC number: only the record number can tell.
        client.post(f"{_lib(org)}/records", json={"title": "A manuscript"})
        exported = client.get(f"{_lib(org)}/export?format=marc")
        assert exported.status_code == 200
        data = exported.data if hasattr(exported, "data") else exported.content
        preview = _upload(client, org, data + data).get_json()
        assert [r["duplicate"] for r in preview["records"]] == [
            "Same record number as “A manuscript”, already in the library",
            "Same record number as “A manuscript”, already in the library",
        ]
        # The same file, read by a library with another code, is new to it.
        self._set(client, org, "XxElse")
        assert _upload(client, org, data).get_json()["duplicates"] == 0

    def test_notes_about_another_librarys_copy_are_left_out(self, auth_setup):
        client, org, _ = auth_setup
        self._set(client, org)
        record = _marc("Shared record", extra=[
            _f("561", "1 ", ("a", "Our bookplate."), ("5", "xx-madt")),
            _f("561", "1 ", ("a", "Their bookplate."), ("5", "XxOther")),
            _f("563", "  ", ("a", "Calf."),),
        ])
        preview = _upload(client, org, _file(record)).get_json()
        (summary,) = preview["records"]
        assert summary["copy_notes"] == 2
        assert summary["warnings"] == [
            "Left out a provenance note (561) about another library's copy ($5 XxOther).",
        ]
        assert preview["warnings"] == []
        done = _upload(client, org, _file(record), dry_run=False).get_json()
        assert done["copy_notes"] == 2
        assert done["warnings"] == [
            "Record 1: Left out a provenance note (561) about another library's copy ($5 XxOther).",
        ]
        rid = client.get(f"{_lib(org)}/records").get_json()["items"][0]["bib_record_id"]
        texts = [n["text"] for n in client.get(f"{_lib(org)}/records/{rid}").get_json()["copy_notes"]]
        assert texts == ["Our bookplate.", "Calf."]

    def test_without_a_code_the_notes_are_kept_and_the_import_says_so(self, auth_setup):
        client, org, _ = auth_setup
        record = _marc("Shared record", extra=[_f("561", "1 ", ("a", "Their bookplate."), ("5", "XxOther"))])
        preview = _upload(client, org, _file(record)).get_json()
        assert preview["records"][0]["copy_notes"] == 1
        (warning,) = preview["warnings"]
        assert "($5: XxOther)" in warning and "MARC organization code in Library settings" in warning
        done = _upload(client, org, _file(record), dry_run=False).get_json()
        assert done["copy_notes"] == 1 and done["warnings"] == [warning]


class TestAccess:
    def test_view_only_can_export_but_not_import(self, auth_setup, client, db_session):
        admin, org, _ = auth_setup
        token, _ = TestPermissions()._member(db_session, org, ["library.view"])
        viewer = AuthenticatedClient(client, token)
        assert viewer.get(f"{_lib(org)}/export").status_code == 200
        r = viewer.post(f"{_lib(org)}/import", data={"file": (io.BytesIO(_file(_marc("X"))), "x.mrc")},
                        content_type="multipart/form-data")
        assert r.status_code == 403

    def test_app_gate(self, auth_setup, db_session):
        client, org, _ = auth_setup
        enable_app(db_session, org.organization_id, "library", enabled=False)
        db_session.commit()
        assert client.get(f"{_lib(org)}/export").status_code == 403
        assert _upload(client, org, _file(_marc("X"))).status_code == 403

    def test_write_restricted_title_cannot_import(self, auth_setup, monkeypatch):
        client, org, _ = auth_setup
        monkeypatch.setattr(
            "app.services.field_access_service.get_write_restricted_fields",
            lambda *a, **k: {"title"},
        )
        r = _upload(client, org, _file(_marc("X")), dry_run=False)
        assert r.status_code == 422 and "title" in r.get_json()["error"]["message"]
