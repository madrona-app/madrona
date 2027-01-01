"""The OAI-PMH repository of a public Library catalog: the six verbs, both
formats, what the MARC leaves out, tombstones for deleted and hidden records,
selective harvesting, paging with resumption tokens, and protocol errors.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from xml.etree import ElementTree as ET

import pytest

from app.services import library_oai
from tests.test_anonymous_routes_app_role import ssr_html  # noqa: F401 - fixture
from tests.test_discover_library import _seed

NS = {"o": library_oai.OAI, "dc": library_oai.DC, "oai_dc": library_oai.OAI_DC, "m": library_oai.MARC}


@pytest.fixture
def catalog(db_session):
    from app.models import BibCopyNote, BibRecord

    seeded = _seed(db_session)
    rec = db_session.get(BibRecord, seeded.rec.bib_record_id)
    rec.marc_json = {"leader": "00000cam a2200000 i 4500", "fields": [
        {"245": {"ind1": "1", "ind2": "0", "subfields": [{"a": "A public book"}]}},
        # Kept in marc_json from an old import; copy notes are what is written.
        {"561": {"ind1": "1", "ind2": " ", "subfields": [{"a": "A note only in marc_json."}]}},
        {"955": {"ind1": " ", "ind2": " ", "subfields": [{"a": "local processing note"}]}},
    ]}
    for text, private in (("Bought from a private seller.", True), ("Bookplate of a known collector.", False)):
        db_session.add(BibCopyNote(organization_id=seeded.org.organization_id, bib_record_id=rec.bib_record_id,
                                   note_type="provenance", text=text, is_private=private))
    db_session.commit()
    return seeded


def oai(client, slug, **args):
    r = client.get(f"/api/discover/{slug}/library/oai?{urlencode(args)}")
    assert r.status_code == 200, r.text[:300]
    assert r.headers["Content-Type"].startswith("text/xml")
    return ET.fromstring(r.content)


def error(root):
    el = root.find("o:error", NS)
    return el.get("code") if el is not None else None


def ids(root):
    return [h.findtext("o:identifier", namespaces=NS) for h in root.iter(f"{{{library_oai.OAI}}}header")]


def oai_id(seeded, record):
    return f"oai:localhost:{seeded.slug}/library/{record.bib_record_id}"


class TestVerbs:
    def test_identify(self, client, catalog):
        el = oai(client, catalog.slug, verb="Identify").find("o:Identify", NS)
        assert el.findtext("o:repositoryName", namespaces=NS) == "Catalog Museum library catalog"
        assert el.findtext("o:baseURL", namespaces=NS).endswith(f"/api/discover/{catalog.slug}/library/oai")
        assert el.findtext("o:deletedRecord", namespaces=NS) == "persistent"
        assert el.findtext("o:granularity", namespaces=NS) == "YYYY-MM-DDThh:mm:ssZ"
        assert "@" in el.findtext("o:adminEmail", namespaces=NS)

    def test_formats_and_sets(self, client, catalog):
        prefixes = [e.text for e in oai(client, catalog.slug, verb="ListMetadataFormats").iter(f"{{{library_oai.OAI}}}metadataPrefix")]
        assert prefixes == ["oai_dc", "marc21"]
        sets = [e.text for e in oai(client, catalog.slug, verb="ListSets").iter(f"{{{library_oai.OAI}}}setSpec")]
        assert "type:book" in sets and "type:braille" in sets

    def test_list_records_dc_only_public(self, client, catalog):
        root = oai(client, catalog.slug, verb="ListRecords", metadataPrefix="oai_dc")
        assert ids(root) == [oai_id(catalog, catalog.rec)]  # the hidden record was never public
        dc = root.find(".//oai_dc:dc", NS)
        assert dc.findtext("dc:title", namespaces=NS) == "A public book"
        assert dc.findtext("dc:creator", namespaces=NS) == "Writer, Ann"
        assert dc.findtext("dc:subject", namespaces=NS) == "Examples"
        assert any(e.text.endswith(f"/c/{catalog.slug}/library/{catalog.rec.bib_record_id}") for e in dc.findall("dc:identifier", NS))
        assert root.find(".//o:setSpec", NS).text == "type:book"

    def test_marc_leaves_out_what_the_public_catalog_does(self, client, catalog):
        root = oai(client, catalog.slug, verb="GetRecord", metadataPrefix="marc21", identifier=oai_id(catalog, catalog.rec))
        marc = root.find(".//m:record", NS)
        tags = [f.get("tag") for f in marc.findall("m:datafield", NS)]
        assert "955" not in tags
        text = ET.tostring(marc, encoding="unicode")
        assert "Bookplate of a known collector." in text  # 561 shown publicly
        for secret in ("Bought from a private seller.", "A note only in marc_json.", "BARCODE", "SECRET-CALL",
                       "STAFF-ONLY-NOTE", "Closed Store"):
            assert secret not in text, secret
        assert "Reading Room" in text  # the public holding's location


    def test_marc_names_the_library_when_it_has_a_code(self, client, catalog, db_session):
        from app.models import LibrarySettings

        db_session.add(LibrarySettings(organization_id=catalog.org.organization_id, marc_org_code="XxMadT"))
        db_session.commit()
        root = oai(client, catalog.slug, verb="GetRecord", metadataPrefix="marc21", identifier=oai_id(catalog, catalog.rec))
        marc = root.find(".//m:record", NS)
        control = {f.get("tag"): f.text for f in marc.findall("m:controlfield", NS)}
        assert control["001"] == str(catalog.rec.bib_record_id) and control["003"] == "XxMadT"

        def subfields(tag, code):
            return [s.text for f in marc.findall(f"m:datafield[@tag='{tag}']", NS)
                    for s in f.findall(f"m:subfield[@code='{code}']", NS)]
        assert subfields("852", "a") and set(subfields("852", "a")) == {"XxMadT"}
        assert subfields("561", "5") == ["XxMadT"]  # the public note only


class TestDeletions:
    def _headers(self, client, slug):
        root = oai(client, slug, verb="ListIdentifiers", metadataPrefix="oai_dc")
        return {h.findtext("o:identifier", namespaces=NS): h.get("status") for h in root.iter(f"{{{library_oai.OAI}}}header")}

    def test_hiding_then_showing_then_deleting(self, client, catalog, db_session):
        from app.models import BibRecord

        rec = db_session.get(BibRecord, catalog.rec.bib_record_id)
        key = oai_id(catalog, catalog.rec)
        rec.suppressed = True
        db_session.commit()
        assert self._headers(client, catalog.slug) == {key: "deleted"}
        rec.suppressed = False
        db_session.commit()
        assert self._headers(client, catalog.slug) == {key: None}
        db_session.delete(rec)
        db_session.commit()
        assert self._headers(client, catalog.slug) == {key: "deleted"}
        got = oai(client, catalog.slug, verb="GetRecord", metadataPrefix="oai_dc", identifier=key)
        assert got.find(".//o:header", NS).get("status") == "deleted" and got.find(".//o:metadata", NS) is None

    def test_a_record_created_hidden_leaves_no_tombstone(self, client, catalog, db_session):
        from app.models import BibRecord, BibRecordTombstone

        db_session.delete(db_session.get(BibRecord, catalog.hidden.bib_record_id))
        db_session.commit()
        assert db_session.get(BibRecordTombstone, catalog.hidden.bib_record_id) is None


class TestHarvesting:
    def test_from_until_and_set(self, client, catalog):
        today = datetime.now(timezone.utc)
        later = (today + timedelta(days=2)).strftime("%Y-%m-%d")
        earlier = (today - timedelta(days=2)).strftime("%Y-%m-%d")
        assert error(oai(client, catalog.slug, verb="ListIdentifiers", metadataPrefix="oai_dc", **{"from": later})) == "noRecordsMatch"
        assert len(ids(oai(client, catalog.slug, verb="ListIdentifiers", metadataPrefix="oai_dc", **{"from": earlier}))) == 1
        assert error(oai(client, catalog.slug, verb="ListIdentifiers", metadataPrefix="oai_dc", until=earlier)) == "noRecordsMatch"
        assert error(oai(client, catalog.slug, verb="ListIdentifiers", metadataPrefix="oai_dc", set="type:braille")) == "noRecordsMatch"
        assert len(ids(oai(client, catalog.slug, verb="ListIdentifiers", metadataPrefix="oai_dc", set="type:book"))) == 1

    def test_pages_with_resumption_tokens(self, client, catalog, db_session, monkeypatch):
        from app.models import BibRecord

        for i in range(4):
            db_session.add(BibRecord(organization_id=catalog.org.organization_id, title=f"Extra {i}"))
        db_session.commit()
        monkeypatch.setattr(library_oai, "PAGE_SIZE", 2)
        seen, args = [], {"verb": "ListIdentifiers", "metadataPrefix": "oai_dc"}
        while True:
            root = oai(client, catalog.slug, **args)
            seen += ids(root)
            token = root.find(".//o:resumptionToken", NS)
            if not token.text:
                break
            args = {"verb": "ListIdentifiers", "resumptionToken": token.text}
        assert len(seen) == 5 and len(set(seen)) == 5

    def test_a_form_body_is_accepted_here_and_nowhere_else(self, client, catalog):
        r = client.post(f"/api/discover/{catalog.slug}/library/oai", data="verb=Identify",
                        headers={"Content-Type": "application/x-www-form-urlencoded"})
        assert r.status_code == 200 and ET.fromstring(r.content).find("o:Identify", NS) is not None
        other = client.post(f"/api/discover/{catalog.slug}/library/search", data="verb=Identify",
                            headers={"Content-Type": "application/x-www-form-urlencoded"})
        assert other.status_code == 415

    def test_post(self, client, catalog):
        r = client.post(f"/api/discover/{catalog.slug}/library/oai", data={"verb": "Identify"})
        assert r.status_code == 200
        assert ET.fromstring(r.content).find("o:Identify", NS) is not None


class TestErrors:
    @pytest.mark.parametrize("args, code", [
        ({}, "badVerb"),
        ({"verb": "Destroy"}, "badVerb"),
        ({"verb": "ListRecords"}, "badArgument"),
        ({"verb": "Identify", "extra": "x"}, "badArgument"),
        ({"verb": "ListRecords", "metadataPrefix": "mods"}, "cannotDisseminateFormat"),
        ({"verb": "ListRecords", "metadataPrefix": "oai_dc", "set": "nope"}, "badArgument"),
        ({"verb": "ListRecords", "metadataPrefix": "oai_dc", "from": "yesterday"}, "badArgument"),
        ({"verb": "ListRecords", "resumptionToken": "garbage!!"}, "badResumptionToken"),
        ({"verb": "GetRecord", "metadataPrefix": "oai_dc", "identifier": "oai:elsewhere:x"}, "idDoesNotExist"),
    ])
    def test_codes(self, client, catalog, args, code):
        root = oai(client, catalog.slug, **args)
        assert error(root) == code
        if code in ("badVerb", "badArgument"):
            assert not root.find("o:request", NS).attrib  # no echo of bad arguments

    def test_repeated_argument(self, client, catalog):
        r = client.get(f"/api/discover/{catalog.slug}/library/oai?verb=Identify&verb=Identify")
        assert error(ET.fromstring(r.content)) == "badArgument"

    def test_catalog_off_is_404(self, client, catalog, db_session):
        from app.models import DiscoverConfig

        db_session.query(DiscoverConfig).filter(DiscoverConfig.organization_id == catalog.org.organization_id) \
            .update({"library_catalog_enabled": False})
        db_session.commit()
        assert client.get(f"/api/discover/{catalog.slug}/library/oai?verb=Identify").status_code == 404


class TestSitemapAndStructuredData:
    def test_sitemap_lists_the_catalog_and_its_public_records(self, client, catalog, db_session):
        from app.models import DiscoverConfig

        text = client.get(f"/api/content/{catalog.slug}/sitemap.xml").text
        assert f"/c/{catalog.slug}/library</loc>" in text
        assert f"/c/{catalog.slug}/library/{catalog.rec.bib_record_id}</loc>" in text
        assert str(catalog.hidden.bib_record_id) not in text
        db_session.query(DiscoverConfig).filter(DiscoverConfig.organization_id == catalog.org.organization_id) \
            .update({"library_catalog_enabled": False})
        db_session.commit()
        assert "/library" not in client.get(f"/api/content/{catalog.slug}/sitemap.xml").text

    def test_record_page_has_schema_org_data(self, client, catalog, db_session, ssr_html):  # noqa: F811
        import json
        import re

        from app.models import BibRecord

        rec = db_session.get(BibRecord, catalog.rec.bib_record_id)
        rec.isbn = "9780000000002"
        rec.title = 'Title </script><script>alert(1)</script>'
        db_session.commit()
        page = client.get(f"/c/{catalog.slug}/library/{rec.bib_record_id}").text
        # The title cannot close the JSON-LD script: its "</" is escaped, so the
        # block's own end tag is the only one in the page.
        assert page.count("</script") == 1
        (payload,) = re.findall(r'<script[^>]* type="application/ld\+json"[^>]*>(.*?)</script>', page, re.S)
        data = json.loads(payload)
        assert data["@type"] == "Book" and data["name"] == 'Title </script><script>alert(1)</script>'
        assert data["author"] == [{"@type": "Person", "name": "Writer, Ann"}]
        assert data["about"] == ["Examples"] and data["isbn"] == "9780000000002"
        assert data["url"].endswith(f"/c/{catalog.slug}/library/{rec.bib_record_id}")
