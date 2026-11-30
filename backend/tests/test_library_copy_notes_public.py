"""What the public sees of the notes about a library's copies, on every public
surface: the catalog record, its search document, and OAI-PMH. A note is
public when it is not private and what it is about is public: never a note
about a hidden holding or a withdrawn copy. Copy photographs follow their
copy, and must be published."""
from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest

from app.services import library_oai
from tests.test_discover_library import _api, _seed


@pytest.fixture
def copies(db_session):
    from app.models import BibCopyNote, BibHolding, BibItem, BibItemMedia, Media

    s = _seed(db_session)
    oid = s.org.organization_id
    shown = db_session.query(BibHolding).filter(BibHolding.bib_record_id == s.rec.bib_record_id,
                                                BibHolding.suppressed == False).one()  # noqa: E712
    secret = db_session.query(BibHolding).filter(BibHolding.bib_record_id == s.rec.bib_record_id,
                                                 BibHolding.suppressed == True).one()  # noqa: E712
    items = {i.enumeration or i.barcode: i for i in db_session.query(BibItem).filter(
        BibItem.holding_id.in_([shown.holding_id, secret.holding_id]))}

    def note(text, **kw):
        n = BibCopyNote(organization_id=oid, bib_record_id=s.rec.bib_record_id, note_type=kw.pop("note_type", "provenance"),
                        text=text, **kw)
        db_session.add(n)
        return n

    note("PUBLIC-WHOLE", display_order=1, materials_specified="Both volumes")
    note("PUBLIC-ON-V1", note_type="binding", item_id=items["v.1"].item_id, display_order=2)
    note("PUBLIC-ON-HOLDING", note_type="copy_identification", holding_id=shown.holding_id, display_order=3)
    note("PRIVATE-WHOLE", note_type="acquisition", is_private=True, display_order=4)
    note("ON-HIDDEN-HOLDING", holding_id=secret.holding_id, display_order=5)
    note("ON-COPY-IN-HIDDEN-HOLDING", item_id=items["BARCODE-4"].item_id, display_order=6)
    note("ON-WITHDRAWN-COPY", item_id=items["v.3"].item_id, display_order=7)

    def photo(published):
        m = Media(organization_id=oid, s3_key=f"orgs/{oid}/media/images/{uuid.uuid4().hex}.jpg",
                  thumbnail_s3_key=f"orgs/{oid}/media/images/{uuid.uuid4().hex}-thumb.jpg", filename="p.jpg",
                  file_size=10, mime_type="image/jpeg", media_type="image", processing_status="completed",
                  is_published=published, alt_text="Bookplate" if published else "DRAFT-PHOTO")
        db_session.add(m)
        db_session.flush()
        return m

    bookplate, draft, withdrawn_photo = photo(True), photo(False), photo(True)
    db_session.add_all([
        BibItemMedia(item_id=items["v.1"].item_id, media_id=bookplate.media_id, usage_type="bookplate"),
        BibItemMedia(item_id=items["v.1"].item_id, media_id=draft.media_id, usage_type="inscription", sort_order=1),
        BibItemMedia(item_id=items["v.3"].item_id, media_id=withdrawn_photo.media_id, usage_type="binding"),
    ])
    db_session.commit()
    return SimpleNamespace(**vars(s), shown=shown, secret=secret, items=items, withdrawn_photo=withdrawn_photo)


_NEVER = ("PRIVATE-WHOLE", "ON-HIDDEN-HOLDING", "ON-COPY-IN-HIDDEN-HOLDING", "ON-WITHDRAWN-COPY")


class TestCatalogRecord:
    def test_only_public_notes_about_what_is_shown(self, client, copies):
        body = client.get(f"{_api(copies.slug)}/records/{copies.rec.bib_record_id}").get_json()
        assert body["copy_notes"] == [
            {"note_type": "provenance", "label": "Provenance", "text": "PUBLIC-WHOLE", "applies_to": "Both volumes"},
            {"note_type": "binding", "label": "Binding", "text": "PUBLIC-ON-V1", "applies_to": "v.1"},
            {"note_type": "copy_identification", "label": "Copy identification", "text": "PUBLIC-ON-HOLDING",
             "applies_to": "Reading Room"},
        ]
        text = json.dumps(body)
        for secret in _NEVER + ("BARCODE", "is_private", "marc_subfields"):
            assert secret not in text, secret

    def test_copy_photographs_are_published_ones_on_shown_copies(self, client, copies):
        body = client.get(f"{_api(copies.slug)}/records/{copies.rec.bib_record_id}").get_json()
        (holding,) = body["holdings"]
        by_copy = {i["enumeration"]: i["images"] for i in holding["items"]}
        assert [(img["alt_text"], img["usage_type"]) for img in by_copy["v.1"]] == [("Bookplate", "bookplate")]
        assert by_copy["v.2"] == []
        assert "v.3" not in by_copy  # withdrawn
        text = json.dumps(body)
        assert "DRAFT-PHOTO" not in text and str(copies.withdrawn_photo.media_id) not in text


class TestSearchDocument:
    def test_public_notes_are_searchable_by_everyone_private_ones_by_staff(self, db_session, copies):
        from app.search.library.query_builder import LibrarySearchParams, build
        from app.search.library.transformer import build_documents

        (doc,) = build_documents(db_session, [copies.rec.bib_record_id])
        assert doc["copy_notes"].split("\n") == ["PUBLIC-WHOLE", "PUBLIC-ON-V1", "PUBLIC-ON-HOLDING"]
        for secret in _NEVER:
            assert secret in doc["staff_text"], secret
        public = json.dumps(build(LibrarySearchParams(q="provenance"), str(copies.org.organization_id), "public"))
        staff = json.dumps(build(LibrarySearchParams(q="provenance"), str(copies.org.organization_id), "staff"))
        assert '"copy_notes"' in public and "staff_text" not in public
        assert '"copy_notes"' in staff and "staff_text" in staff


class TestHarvesting:
    def test_marc_carries_only_the_public_notes(self, client, copies):
        identifier = f"oai:localhost:{copies.slug}/library/{copies.rec.bib_record_id}"
        r = client.get(f"{_api(copies.slug)}/oai?verb=GetRecord&metadataPrefix=marc21&identifier={identifier}")
        marc = ET.fromstring(r.content).find(f".//{{{library_oai.MARC}}}record")
        fields = {}
        for f in marc.findall(f"{{{library_oai.MARC}}}datafield"):
            subs = [(s.get("code"), s.text) for s in f.findall(f"{{{library_oai.MARC}}}subfield")]
            fields.setdefault(f.get("tag"), []).append((f.get("ind1"), subs))
        assert fields["561"] == [("1", [("3", "Both volumes"), ("a", "PUBLIC-WHOLE")])]
        assert fields["563"] == [(" ", [("a", "PUBLIC-ON-V1")])]
        assert fields["562"] == [(" ", [("a", "PUBLIC-ON-HOLDING")])]
        assert "541" not in fields
        text = ET.tostring(marc, encoding="unicode")
        for secret in _NEVER:
            assert secret not in text, secret

    def test_the_nonpublic_part_of_an_action_note_never_leaves(self, client, copies, db_session):
        from app.models import BibCopyNote

        # Not something an import makes (it splits $x off), but the rule holds
        # whatever wrote the note.
        db_session.add(BibCopyNote(
            organization_id=copies.org.organization_id, bib_record_id=copies.rec.bib_record_id, note_type="action",
            text="rebacked", is_private=False, marc_subfields=[["a", "rebacked"], ["x", "ACTION-NONPUBLIC"]],
        ))
        db_session.commit()
        identifier = f"oai:localhost:{copies.slug}/library/{copies.rec.bib_record_id}"
        r = client.get(f"{_api(copies.slug)}/oai?verb=GetRecord&metadataPrefix=marc21&identifier={identifier}")
        assert b"rebacked" in r.content and b"ACTION-NONPUBLIC" not in r.content
