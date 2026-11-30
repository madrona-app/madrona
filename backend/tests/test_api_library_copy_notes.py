"""Notes about the library's own copy (MARC 541, 561, 562, 563, 583): the API,
privacy defaults, narrowing a note to a holding or an item, permissions, and
the record's datestamp and search index following every change."""
import json
from uuid import uuid4

import pytest

from tests.conftest import AuthenticatedClient, enable_app
from tests.test_api_library import TestPermissions as _Permissions


def _base(org):
    return f"/api/organizations/{org.organization_id}/library/records"


@pytest.fixture(autouse=True)
def _library_enabled(auth_setup, db_session):
    _, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _patch(client, url, body):
    return client.patch(url, data=json.dumps(body), content_type="application/json")


@pytest.fixture
def record(auth_setup, db_session):
    """A record with two holdings; the first has copies 1 and 2."""
    client, org, _ = auth_setup
    from app.models import ShelvingLocation

    loc = ShelvingLocation(organization_id=org.organization_id, name="Rare Book Room", code=f"R{uuid4().hex[:5]}")
    db_session.add(loc)
    db_session.commit()
    rid = _post(client, _base(org), {"title": "Paradise Lost"}).get_json()["bib_record_id"]
    h1 = _post(client, f"{_base(org)}/{rid}/holdings",
               {"location_id": str(loc.location_id), "call_number": "PR3560 1667"}).get_json()["holding_id"]
    h2 = _post(client, f"{_base(org)}/{rid}/holdings", {"call_number": "PR3560 1668"}).get_json()["holding_id"]
    c1 = _post(client, f"{_base(org)}/{rid}/holdings/{h1}/items", {"barcode": "RB-0001", "copy_number": "1"}).get_json()
    c2 = _post(client, f"{_base(org)}/{rid}/holdings/{h1}/items", {"barcode": "RB-0002", "copy_number": "2"}).get_json()
    return {"rid": rid, "h1": h1, "h2": h2, "c1": c1["item_id"], "c2": c2["item_id"], "url": f"{_base(org)}/{rid}"}


def _notes(client, record):
    return client.get(record["url"]).get_json()["copy_notes"]


class TestNotes:
    def test_privacy_follows_the_kind_of_note_unless_set(self, auth_setup, record):
        client, _, _ = auth_setup
        url = record["url"] + "/copy-notes"
        made = {kind: _post(client, url, {"note_type": kind, "text": f"A {kind} note."}).get_json()
                for kind in ("acquisition", "provenance", "copy_identification", "binding", "action")}
        # A source of acquisition names donors and prices; actions are internal work.
        assert {k: v["is_private"] for k, v in made.items()} == {
            "acquisition": True, "provenance": False, "copy_identification": False, "binding": False, "action": True,
        }
        public_gift = _post(client, url, {"note_type": "acquisition", "text": "Gift of the author.", "is_private": False})
        assert public_gift.status_code == 201 and public_gift.get_json()["is_private"] is False
        assert [n["text"] for n in _notes(client, record)] == [
            "A acquisition note.", "A provenance note.", "A copy_identification note.", "A binding note.",
            "A action note.", "Gift of the author.",
        ]

    def test_narrowed_to_a_holding_or_an_item(self, auth_setup, record):
        client, _, _ = auth_setup
        url = record["url"] + "/copy-notes"
        whole = _post(client, url, {"note_type": "provenance", "text": "From the library of a poet.",
                                    "materials_specified": "Both copies"}).get_json()
        holding = _post(client, url, {"note_type": "binding", "text": "Contemporary calf.",
                                      "holding_id": record["h1"]}).get_json()
        item = _post(client, url, {"note_type": "provenance", "text": "Bookplate of Lord X.",
                                   "item_id": record["c2"]}).get_json()
        assert (whole["holding_id"], whole["item_id"], whole["applies_to"]) == (None, None, "Both copies")
        assert holding["holding_id"] == record["h1"] and holding["applies_to"] == "Rare Book Room, PR3560 1667"
        # Never the barcode: it says which copy in the words a reader would use.
        assert item["item_id"] == record["c2"] and item["applies_to"] == "copy 2"

    def test_a_note_is_about_one_holding_or_one_item(self, auth_setup, record):
        client, _, _ = auth_setup
        r = _post(client, record["url"] + "/copy-notes", {
            "note_type": "binding", "text": "x", "holding_id": record["h1"], "item_id": record["c1"],
        })
        assert r.status_code == 422

    def test_the_holding_or_item_must_be_the_records_own(self, auth_setup, record):
        client, org, _ = auth_setup
        other = _post(client, _base(org), {"title": "Another book"}).get_json()["bib_record_id"]
        oh = _post(client, f"{_base(org)}/{other}/holdings", {}).get_json()["holding_id"]
        oi = _post(client, f"{_base(org)}/{other}/holdings/{oh}/items", {"barcode": "OTHER-1"}).get_json()["item_id"]
        url = record["url"] + "/copy-notes"
        assert _post(client, url, {"note_type": "binding", "text": "x", "holding_id": oh}).status_code == 400
        assert _post(client, url, {"note_type": "binding", "text": "x", "item_id": oi}).status_code == 400
        assert _post(client, url, {"note_type": "binding", "text": "x", "item_id": str(uuid4())}).status_code == 400
        assert _post(client, url, {"note_type": "binding", "text": "x", "item_id": "nope"}).status_code in (400, 422)

    def test_validation(self, auth_setup, record):
        client, _, _ = auth_setup
        url = record["url"] + "/copy-notes"
        assert _post(client, url, {"note_type": "provenance", "text": "   "}).status_code == 422
        assert _post(client, url, {"note_type": "provenance"}).status_code == 422
        assert _post(client, url, {"note_type": "history", "text": "x"}).status_code == 422
        assert _post(client, url, {"note_type": "provenance", "text": "x" * 9001}).status_code == 422
        assert _post(client, url, {"note_type": "provenance", "text": "x", "extra": 1}).status_code == 422

    def test_edit_and_remove(self, auth_setup, record):
        client, _, _ = auth_setup
        note = _post(client, record["url"] + "/copy-notes", {
            "note_type": "provenance", "text": "Inscribed.", "item_id": record["c1"],
        }).get_json()
        url = f"{record['url']}/copy-notes/{note['copy_note_id']}"
        changed = _patch(client, url, {"text": "Inscribed by the author to his printer.", "is_private": True})
        assert changed.status_code == 200
        body = changed.get_json()
        assert (body["text"], body["is_private"], body["item_id"]) == (
            "Inscribed by the author to his printer.", True, record["c1"])
        # Sending one scope replaces the other; sending neither as empty widens it to the record.
        moved = _patch(client, url, {"holding_id": record["h2"]}).get_json()
        assert (moved["holding_id"], moved["item_id"]) == (record["h2"], None)
        widened = _patch(client, url, {"holding_id": None, "item_id": None}).get_json()
        assert (widened["holding_id"], widened["item_id"]) == (None, None)
        assert _patch(client, url, {"text": ""}).status_code == 422
        assert _patch(client, url, {"is_private": None}).status_code == 422
        assert client.delete(url).status_code == 200
        assert _notes(client, record) == []
        assert client.delete(url).status_code == 404

    def test_removing_a_copy_removes_its_notes(self, auth_setup, record):
        client, _, _ = auth_setup
        _post(client, record["url"] + "/copy-notes", {"note_type": "binding", "text": "Rebacked.", "item_id": record["c1"]})
        _post(client, record["url"] + "/copy-notes", {"note_type": "binding", "text": "Original boards."})
        assert client.delete(f"{record['url']}/holdings/{record['h1']}/items/{record['c1']}").status_code == 200
        assert [n["text"] for n in _notes(client, record)] == ["Original boards."]

    def test_another_organizations_record_is_not_found(self, auth_setup, record, db_session):
        client, org, _ = auth_setup
        from app.models import BibCopyNote, BibRecord, Organization

        other = Organization(name="Elsewhere", slug=f"elsewhere-{uuid4().hex[:6]}", status="active")
        db_session.add(other)
        db_session.flush()
        rec = BibRecord(organization_id=other.organization_id, title="Not yours")
        db_session.add(rec)
        db_session.flush()
        note = BibCopyNote(organization_id=other.organization_id, bib_record_id=rec.bib_record_id,
                           note_type="provenance", text="secret")
        db_session.add(note)
        db_session.commit()
        foreign = f"{_base(org)}/{rec.bib_record_id}/copy-notes"
        assert _post(client, foreign, {"note_type": "binding", "text": "x"}).status_code == 404
        # Even with this organization's record in the path, another's note is not found.
        assert _patch(client, f"{record['url']}/copy-notes/{note.copy_note_id}", {"text": "y"}).status_code == 404
        assert client.delete(f"{record['url']}/copy-notes/{note.copy_note_id}").status_code == 404

    def test_view_only_can_read_but_not_write(self, auth_setup, client, db_session, record):
        admin, org, _ = auth_setup
        note = _post(admin, record["url"] + "/copy-notes", {"note_type": "binding", "text": "Vellum."}).get_json()
        token, _ = _Permissions()._member(db_session, org, ["library.view"])
        viewer = AuthenticatedClient(client, token)
        assert [n["text"] for n in viewer.get(record["url"]).get_json()["copy_notes"]] == ["Vellum."]
        assert _post(viewer, record["url"] + "/copy-notes", {"note_type": "binding", "text": "x"}).status_code == 403
        url = f"{record['url']}/copy-notes/{note['copy_note_id']}"
        assert _patch(viewer, url, {"text": "x"}).status_code == 403
        assert viewer.delete(url).status_code == 403

    def test_provenance_roles_for_names(self, auth_setup, record, db_session):
        client, org, _ = auth_setup
        from app.models import LibraryName

        owner = LibraryName(organization_id=org.organization_id, heading="Walpole, Horace, 1717-1797")
        db_session.add(owner)
        db_session.commit()
        for role in ("former_owner", "binder", "donor", "bookseller", "inscriber", "annotator", "autographer",
                     "dedicatee"):
            r = _post(client, record["url"] + "/names", {"name_id": str(owner.name_id), "role": role})
            assert r.status_code == 201, (role, r.get_json())
        roles = {n["role"] for n in client.get(record["url"]).get_json()["names"]}
        assert "former_owner" in roles and "binder" in roles


class TestFollowsEveryChange:
    def test_the_records_datestamp_moves(self, auth_setup, record, db_session):
        # The test runs in one transaction, where now() stands still, so the
        # stamp is set back before each change and must move off it.
        client, _, _ = auth_setup
        from datetime import datetime, timezone

        from app.models import BibRecord

        old = datetime(2001, 1, 1, tzinfo=timezone.utc)

        def set_back():
            db_session.query(BibRecord).filter(BibRecord.bib_record_id == record["rid"]).update({"updated_at": old})
            db_session.commit()

        def moved():
            db_session.expire_all()
            return db_session.get(BibRecord, record["rid"]).updated_at != old

        set_back()
        note = _post(client, record["url"] + "/copy-notes", {"note_type": "binding", "text": "Vellum."}).get_json()
        assert moved()
        set_back()
        _patch(client, f"{record['url']}/copy-notes/{note['copy_note_id']}", {"is_private": True})
        assert moved()
        set_back()
        client.delete(f"{record['url']}/copy-notes/{note['copy_note_id']}")
        assert moved()

    def test_the_record_is_reindexed(self, auth_setup, record, monkeypatch):
        client, _, _ = auth_setup
        from app.search.library import service

        pushed = []
        monkeypatch.setattr(service, "is_available", lambda: True)
        monkeypatch.setattr(service, "push", lambda docs, deleted: pushed.append(docs))
        _post(client, record["url"] + "/copy-notes", {"note_type": "provenance", "text": "Bookplate of Lord X."})
        _post(client, record["url"] + "/copy-notes", {"note_type": "acquisition", "text": "Bought for 40 guineas."})
        (doc,) = pushed[-1]
        assert doc["bib_record_id"] == record["rid"]
        assert doc["copy_notes"] == "Bookplate of Lord X."
        assert "Bought for 40 guineas." in doc["staff_text"]

