"""The addresses Madrona gives out for published records.

Linked data and IIIF manifests name a record by an address that others store
and cite. Those used to start with a domain no install controls, end in an
object number, and lead to routes and pages that did not exist. These tests
follow every address in every public document, on an install with no image
server, which is what a standard Docker install is.
"""

import json
import re
import uuid
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

import pytest

from app.config import get_settings
from app.services.uri_persistence import find_object_by_address, lod_base_uri, record_uri, slugify
from tests.conftest import enable_app

MASTER = "MASTER-DO-NOT-SERVE"
SITE = "https://collections.example.org"


@pytest.fixture(autouse=True)
def site(monkeypatch):
    """An install at its own address, storing files somewhere else."""
    monkeypatch.setattr(get_settings(), "app_base_url", SITE)
    monkeypatch.setattr(get_settings(), "lod_base_uri", "")
    with patch("app.services.uploads.get_org_media_url",
               side_effect=lambda key, **kw: f"https://storage.example.net/{key}?signed"):
        yield


@pytest.fixture()
def org(db_session):
    from app.models import Organization

    o = Organization(name="City Museum", slug=f"city-{uuid.uuid4().hex[:8]}", status="active", is_demo=False)
    db_session.add(o)
    db_session.flush()
    enable_app(db_session, o.organization_id, "discover")
    return o


def _object(db, org, number, **kw):
    from app.models import CollectionObject, ObjectTitle

    o = CollectionObject(organization_id=org.organization_id, object_number=number, object_name="Vase",
                         is_discoverable=kw.pop("is_discoverable", True), **kw)
    db.add(o)
    db.flush()
    db.add(ObjectTitle(organization_id=org.organization_id, object_id=o.object_id,
                       title=f"Vase {number}", is_preferred=True))
    db.flush()
    return o


# An uploaded TIFF and what media processing makes of it.
RENDITIONS = {"access_master": (4000, 3000), "large": (2000, 1500), "medium": (1200, 900),
              "small": (600, 450), "thumbnail": (200, 150), "square_thumb": (200, 200)}


def _image(db, org, obj, *, renditions=RENDITIONS, order=0):
    from app.models import CollectionObjectMedia, Media, MediaDerivative

    m = Media(organization_id=org.organization_id, filename="scan.tif",
              s3_key=f"orgs/{org.organization_id}/media/{MASTER}-{uuid.uuid4().hex[:6]}.tif",
              media_type="image", mime_type="image/tiff", file_size=90_000_000,
              width=12000, height=9000, is_published=True)
    db.add(m)
    db.flush()
    for kind, (w, h) in renditions.items():
        for fmt in ("webp", "jpeg"):
            db.add(MediaDerivative(
                media_id=m.media_id, organization_id=org.organization_id, derivative_type=kind, format=fmt,
                s3_key=f"orgs/{org.organization_id}/media/derivatives/{m.media_id}/{kind}.{fmt}",
                width=w, height=h, file_size=1000))
    db.add(CollectionObjectMedia(object_id=obj.object_id, media_id=m.media_id,
                                 is_primary=order == 0, sort_order=order))
    db.flush()
    return m


def _text(resp):
    return resp.data.decode() if hasattr(resp, "data") else resp.text


def _json(resp):
    return json.loads(_text(resp))


def _get(client, address, accept="application/ld+json"):
    parts = urlsplit(address)
    path = parts.path + (f"?{parts.query}" if parts.query else "")
    return client.get(path, headers={"Accept": accept})


def _addresses(node):
    """Every address on this install in a document."""
    if isinstance(node, dict):
        for value in node.values():
            yield from _addresses(value)
    elif isinstance(node, list):
        for value in node:
            yield from _addresses(value)
    elif isinstance(node, str) and re.match(r"https?://", node):
        if node.startswith(SITE + "/"):
            yield node.split("#")[0]
        else:
            # Nothing may point at an address that belongs to nobody here.
            assert "madrona.io" not in node and "example.com" not in node, node


class TestEveryAddressOpens:
    def test_from_one_object(self, client, db_session, org):
        """Start at an object and follow everything, until nothing is new."""
        obj = _object(db_session, org, "1941.4.1")
        for n in range(2):
            _image(db_session, org, obj, order=n)
        _object(db_session, org, "1950.2")
        db_session.commit()

        queue = [
            record_uri("collection_object", obj.object_id),
            f"{SITE}/org/{org.slug}/activity",
            f"{SITE}/org/{org.slug}/collection",
            f"{SITE}/org/{org.slug}/collection/picks?object_ids={obj.object_id}",
            f"{SITE}/iiif/3/{obj.object_id}/manifest.json",
        ]
        seen = set()
        while queue:
            address = queue.pop()
            if address in seen:
                continue
            seen.add(address)
            path = urlsplit(address).path
            if path.startswith("/c/"):
                # A page of the public site: what it loads has to answer.
                page = re.sub("^/c/", "/api/discover/", path) + ("" if "/objects/" in path else "/info")
                assert client.get(page).status_code == 200, address
                continue
            if "/iiif/3/canvas/" in path:
                continue  # an identifier inside the /iiif/3/ manifest, never an address of its own
            resp = _get(client, address)
            if resp.status_code == 303:
                queue.append(resp.headers["Location"])
                continue
            if path.endswith(".jpg"):
                assert resp.status_code == 302, address
                assert resp.headers["Location"].startswith("https://storage.example.net/"), address
                assert MASTER not in resp.headers["Location"]
                continue
            assert resp.status_code == 200, (address, _text(resp)[:200])
            assert MASTER not in _text(resp), address
            queue.extend(_addresses(_json(resp)))

        kinds = {re.sub(r"[0-9a-f-]{36}", "ID", urlsplit(a).path).replace(org.slug, "SLUG") for a in seen}
        assert kinds >= {
            "/object/ID", "/object/ID/manifest", "/object/ID.jsonld", "/object/ID/canvas/ID", "/media/ID",
            "/org/SLUG", "/org/SLUG/collection",
            "/iiif/3/media/ID", "/iiif/3/media/ID/info.json", "/iiif/3/media/ID/full/max/0/default.jpg",
            "/c/SLUG", "/c/SLUG/objects/ID",
        }

    def test_a_document_is_at_the_address_it_names(self, client, db_session, org):
        obj = _object(db_session, org, "1941.4.1")
        m = _image(db_session, org, obj)
        db_session.commit()
        base = f"{SITE}/org/{org.slug}"
        for address in (
            f"{SITE}/object/{obj.object_id}/manifest",
            f"{SITE}/object/{obj.object_id}/canvas/{m.media_id}",
            f"{SITE}/media/{m.media_id}",
            f"{base}/collection",
            f"{base}/collection/picks?object_ids={obj.object_id}&label=Picks",
            f"{base}/activity",
            base,
            f"{SITE}/iiif/3/{obj.object_id}/manifest.json",
            f"{SITE}/iiif/3/collection/picks/manifest.json?object_ids={obj.object_id}",
        ):
            doc = _json(_get(client, address))
            assert (doc.get("id") or doc.get("@id")) == address

    def test_json_ld_exports_name_the_same_address(self, client, db_session, org):
        obj = _object(db_session, org, "1941.4.1")
        m = _image(db_session, org, obj)
        db_session.commit()
        address = f"{SITE}/object/{obj.object_id}"
        for url in (f"{address}.jsonld",
                    f"/api/public/v1/organizations/{org.organization_id}/objects/{obj.object_id}/jsonld"):
            doc = _json(_get(client, url))
            assert doc["@id"] == address
            assert doc["image"]["@id"] == f"{SITE}/media/{m.media_id}"

    def test_head_answers_like_get(self, client, db_session, org):
        """Link checkers use HEAD. It knew only the registry, which is empty."""
        obj = _object(db_session, org, "1941.4.1")
        hidden = _object(db_session, org, "1941.4.2", is_discoverable=False)
        m = _image(db_session, org, obj)
        db_session.commit()
        assert client.head(f"/org/{org.slug}").status_code == 200
        for base in ("", f"/org/{org.slug}"):
            for path in (f"/object/{obj.object_id}", f"/object/{obj.object_id}/manifest",
                         f"/object/{obj.object_id}.jsonld", f"/media/{m.media_id}"):
                assert client.head(base + path).status_code == 200, base + path
            assert client.head(f"{base}/object/{hidden.object_id}").status_code == 404
            assert client.head(f"{base}/media/{uuid.uuid4()}").status_code == 404


class TestWhoseAddress:
    def test_the_installs_own(self):
        record_id = uuid.uuid4()
        assert record_uri("collection_object", record_id) == f"{SITE}/object/{record_id}"
        assert record_uri("media", record_id) == f"{SITE}/media/{record_id}"

    def test_renaming_the_organization_changes_no_record(self, client, db_session, org):
        obj = _object(db_session, org, "1941.4.1")
        m = _image(db_session, org, obj)
        db_session.commit()
        manifest = f"/object/{obj.object_id}/manifest"
        before = _json(client.get(manifest))
        org.slug = f"renamed-{uuid.uuid4().hex[:8]}"
        db_session.commit()
        after = _json(client.get(manifest))
        assert after["id"] == before["id"]
        assert [c["id"] for c in after["items"]] == [c["id"] for c in before["items"]]
        assert client.get(f"/media/{m.media_id}").status_code == 200
        # What it says about the organization follows the name.
        assert after["homepage"][0]["id"] == f"{SITE}/c/{org.slug}/objects/{obj.object_id}"

    def test_a_museum_that_moved_keeps_the_old_one(self, client, db_session, org, monkeypatch):
        monkeypatch.setattr(get_settings(), "lod_base_uri", "https://old.example.org/")
        obj = _object(db_session, org, "1941.4.1")
        _image(db_session, org, obj)
        db_session.commit()
        manifest = _json(client.get(f"/object/{obj.object_id}/manifest"))
        assert manifest["id"] == f"https://old.example.org/object/{obj.object_id}/manifest"
        body = manifest["items"][0]["items"][0]["items"][0]["body"]
        assert body["id"].startswith("https://old.example.org/iiif/3/media/")
        # The page about it is where the site is now.
        assert manifest["homepage"][0]["id"] == f"{SITE}/c/{org.slug}/objects/{obj.object_id}"

    def test_no_code_falls_back_to_somebody_elses_domain(self):
        app = Path(__file__).resolve().parents[1] / "app"
        found = [
            f"{f.relative_to(app)}:{n}"
            for f in app.rglob("*") if f.suffix in (".py", ".md", ".html", ".txt")
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1)
            if "madrona.io" in line
        ]
        assert found == []


class TestLookup:
    def test_a_corrected_number_does_not_change_the_address(self, client, db_session, org):
        obj = _object(db_session, org, "1941.4.1")
        db_session.commit()
        before = _json(client.get(f"/org/{org.slug}/object/1941.4.1/manifest"))["id"]
        obj.object_number = "1942.4.1"
        db_session.commit()
        resp = _get(client, before)
        assert resp.status_code == 200
        assert _json(resp)["id"] == before

    @pytest.mark.parametrize("number, name", [
        ("1941.4.1", "1941.4.1"),
        ("1941.4.1", "1941-4-1"),
        ("INV 12/b", "inv12-b"),
        ("Café.7", "cafe-7"),
        ("\u2160.3", "i-3"),  # a Roman numeral written as one character
        ("..A..1..", "a-1"),
    ])
    def test_object_numbers_still_open_it(self, db_session, org, number, name):
        obj = _object(db_session, org, number)
        assert find_object_by_address(db_session, org.organization_id, name) is obj
        if name != number:
            assert slugify(number) == name  # the form old addresses had

    def test_two_objects_with_one_form_open_neither(self, db_session, org):
        a, b = _object(db_session, org, "1941.4"), _object(db_session, org, "1941/4")
        find = lambda name: find_object_by_address(db_session, org.organization_id, name)  # noqa: E731
        assert find("1941-4") is None
        assert find("1941.4") is a
        assert find("1941/4") is b
        assert find(str(b.object_id)) is b

    @pytest.mark.parametrize("name", ["nothing-here", "", "-", "\x00", "%", "'; drop table", "object", "1941_4"])
    def test_nothing_by_that_name(self, db_session, org, name):
        _object(db_session, org, "1941.4")
        assert find_object_by_address(db_session, org.organization_id, name) is None

    def test_a_number_that_looks_like_an_id(self, db_session, org):
        number = str(uuid.uuid4())
        obj = _object(db_session, org, number)
        assert find_object_by_address(db_session, org.organization_id, number) is obj


class TestBrowser:
    HTML = "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"

    def test_object_goes_to_its_public_page(self, client, db_session, org):
        obj = _object(db_session, org, "1941.4.1")
        db_session.commit()
        by_name = f"/org/{org.slug}/object"
        for path in (f"/object/{obj.object_id}", f"{by_name}/{obj.object_id}",
                     f"{by_name}/1941.4.1", f"{by_name}/1941-4-1"):
            resp = client.get(path, headers={"Accept": self.HTML})
            assert resp.status_code == 303, path
            assert resp.headers["Location"] == f"{SITE}/c/{org.slug}/objects/{obj.object_id}"
            # A cache must not hand a program's answer to a browser.
            assert "Accept" in resp.headers["Vary"].split(", ")

    def test_an_object_that_is_not_public_goes_nowhere(self, client, db_session, org):
        """The redirect used to answer before anything was checked."""
        obj = _object(db_session, org, "1941.4.1", is_discoverable=False)
        db_session.commit()
        by_name = f"/org/{org.slug}/object"
        for path in (f"/object/{obj.object_id}", f"/object/{uuid.uuid4()}", "/object/1941.4.1",
                     f"{by_name}/{obj.object_id}", f"{by_name}/1941.4.1", f"{by_name}/never-existed"):
            resp = client.get(path, headers={"Accept": self.HTML})
            assert resp.status_code == 404, path

    def test_organization_and_collection_go_to_the_site(self, client, db_session, org):
        db_session.commit()
        for path in ("", "/collection"):
            resp = client.get(f"/org/{org.slug}{path}", headers={"Accept": self.HTML})
            assert resp.status_code == 303
            assert resp.headers["Location"] == f"{SITE}/c/{org.slug}"


class TestImagesWithoutAnImageServer:
    def test_the_largest_stored_file_within_the_cap(self, client, db_session, org):
        obj = _object(db_session, org, "1")
        m = _image(db_session, org, obj)
        db_session.commit()
        resp = client.get(f"/iiif/3/media/{m.media_id}/full/max/0/default.jpg")
        assert resp.status_code == 302
        # 4000 px is over the 3000 px public cap.
        assert resp.headers["Location"].endswith("/large.jpeg?signed")
        assert "max-age=300" in resp.headers["Cache-Control"]

    def test_info_lists_the_sizes_that_work(self, client, db_session, org):
        obj = _object(db_session, org, "1")
        m = _image(db_session, org, obj)
        db_session.commit()
        info = _json(client.get(f"/iiif/3/media/{m.media_id}/info.json"))
        assert info["id"] == f"{SITE}/iiif/3/media/{m.media_id}"
        assert info["profile"] == "level0"
        assert "tiles" not in info
        assert (info["width"], info["height"]) == (2000, 1500)
        assert info["sizes"] == [{"width": w, "height": h}
                                 for w, h in ((200, 150), (600, 450), (1200, 900), (2000, 1500))]
        for s in info["sizes"]:
            for size in (f"{s['width']},{s['height']}", f"{s['width']},"):
                resp = client.get(f"/iiif/3/media/{m.media_id}/full/{size}/0/default.jpg")
                assert resp.status_code == 302, size
                assert "square_thumb" not in resp.headers["Location"]

    @pytest.mark.parametrize("request_", [
        "0,0,100,100/max/0/default.jpg", "full/300,/0/default.jpg", "full/max/90/default.jpg",
        "full/max/0/gray.jpg", "full/max/0/default.png", "full/4000,3000/0/default.jpg",
    ])
    def test_what_it_cannot_do_is_refused(self, client, db_session, org, request_):
        obj = _object(db_session, org, "1")
        m = _image(db_session, org, obj)
        db_session.commit()
        assert client.get(f"/iiif/3/media/{m.media_id}/{request_}").status_code == 400

    def test_no_rendition_shows_nothing_and_never_the_master(self, client, db_session, org):
        obj = _object(db_session, org, "1")
        m = _image(db_session, org, obj, renditions={})
        db_session.commit()
        assert client.get(f"/iiif/3/media/{m.media_id}/info.json").status_code == 404
        assert client.get(f"/iiif/3/media/{m.media_id}/full/max/0/default.jpg").status_code == 404
        resp = client.get(f"/org/{org.slug}/object/{obj.object_id}/manifest")
        canvas = _json(resp)["items"][0]
        assert canvas["items"][0]["items"] == []
        assert "thumbnail" not in canvas
        assert MASTER not in _text(resp)

    def test_the_canvas_is_the_size_of_the_image_on_it(self, client, db_session, org):
        obj = _object(db_session, org, "1")
        _image(db_session, org, obj)
        db_session.commit()
        canvas = _json(client.get(f"/org/{org.slug}/object/{obj.object_id}/manifest"))["items"][0]
        body = canvas["items"][0]["items"][0]["body"]
        assert (canvas["width"], canvas["height"]) == (body["width"], body["height"]) == (2000, 1500)


def test_a_canvas_keeps_its_picture_when_images_are_reordered(client, db_session, org):
    from app.models import CollectionObjectMedia

    obj = _object(db_session, org, "1")
    first, second = (_image(db_session, org, obj, order=n) for n in range(2))
    db_session.commit()

    def canvases():
        manifest = _json(client.get(f"/org/{org.slug}/object/{obj.object_id}/manifest"))
        return {c["id"]: c["items"][0]["items"][0]["body"]["id"] for c in manifest["items"]}

    before = canvases()
    for media, primary in ((first, False), (second, True)):
        db_session.query(CollectionObjectMedia).filter_by(
            object_id=obj.object_id, media_id=media.media_id).update({"is_primary": primary})
    db_session.commit()
    assert list(canvases()) == list(reversed(before))
    assert canvases() == before


class TestStaffExports:
    """Exports with a profile named an object by the organization's id and the
    object's number, at whatever host the request came in on."""

    def test_profile_exports_name_the_same_address(self, auth_setup):
        from app.database import current_session
        from app.models import Organization

        auth_client, member_of, _ = auth_setup
        db = current_session()
        org = db.get(Organization, member_of.organization_id)
        obj = _object(db, org, f"P.{uuid.uuid4().hex[:6]}")
        db.commit()
        address = f"{SITE}/object/{obj.object_id}"
        base = f"/api/organizations/{org.organization_id}/collections"

        one = auth_client.get(f"{base}/objects/{obj.object_id}/export?profile=aggregator")
        assert one.status_code == 200, _text(one)[:200]
        assert _json(one)["@id"] == address

        batch = auth_client.post(f"{base}/objects/export/batch", json={"objectIds": [str(obj.object_id)]})
        assert [o["@id"] for o in _json(batch)["objects"]] == [address]

        every = auth_client.get(f"{base}/export?limit=500")
        assert address in [o["@id"] for o in _json(every)["@graph"]]

    def test_profile_image_references_open(self, client, db_session, org):
        from app.services.export_profiles import MediaInclusion, apply_export_profile, get_all_profiles

        obj = _object(db_session, org, "1")
        m = _image(db_session, org, obj)
        db_session.commit()
        profiles = [p for p in get_all_profiles().values() if p.media_inclusion == MediaInclusion.IIIF_REFS]
        assert profiles
        for profile in profiles:
            out = apply_export_profile(
                {"object_number": "1", "media_links": [{"media_id": str(m.media_id)}]}, profile, lod_base_uri())
            ref = out["iiif_images"][0]
            assert ref["profile"] == "level0"
            assert _get(client, ref["@id"] + "/info.json").status_code == 200


class TestMergedAndDeleted:
    """The registry's answers, at the record's own address."""

    def _register(self, db, org, obj, name, **kw):
        from app.models import URIRegistry
        from app.services.uri_persistence import build_uri

        db.add(URIRegistry(
            organization_id=org.organization_id, entity_type="collection_object", entity_id=obj.object_id,
            public_id=name, full_uri=build_uri(org.slug, "collection_object", name),
            **{"status": "active", **kw}))
        db.flush()

    def test_merged(self, client, db_session, org):
        kept, merged = _object(db_session, org, "1"), _object(db_session, org, "2", is_deleted=True)
        target = record_uri("collection_object", kept.object_id)
        self._register(db_session, org, merged, "old", status="redirect", redirect_to=target, redirect_type="303")
        db_session.commit()
        for suffix in ("", "/manifest", ".jsonld"):
            resp = client.get(f"/object/{merged.object_id}{suffix}", headers={"Accept": "application/ld+json"})
            assert resp.status_code == 301
            assert resp.headers["Location"] == target + suffix

    def test_deleted(self, client, db_session, org):
        obj = _object(db_session, org, "1", is_deleted=True)
        self._register(db_session, org, obj, "old", status="tombstone", tombstone_reason="Duplicate record")
        db_session.commit()
        resp = client.get(f"/object/{obj.object_id}")
        assert resp.status_code == 410
        assert _json(resp)["reason"] == "Duplicate record"

    def test_one_name_retired_does_not_retire_the_object(self, client, db_session, org):
        obj = _object(db_session, org, "1")
        self._register(db_session, org, obj, "old", status="tombstone", tombstone_reason="Renamed")
        self._register(db_session, org, obj, "new")
        db_session.commit()
        assert client.get(f"/object/{obj.object_id}").status_code == 200

    def test_says_nothing_with_discover_off(self, client, db_session, org):
        obj = _object(db_session, org, "1", is_deleted=True)
        self._register(db_session, org, obj, "old", status="tombstone", tombstone_reason="Duplicate record")
        enable_app(db_session, org.organization_id, "discover", enabled=False)
        db_session.commit()
        resp = client.get(f"/object/{obj.object_id}")
        assert resp.status_code == 404
        assert "Duplicate" not in _text(resp)


def test_a_manifest_is_not_cached_for_long(client, db_session, org):
    """A CDN is cleared by the organization's slug, which these addresses do
    not carry, so this bounds how long a record made private stays in one."""
    obj = _object(db_session, org, "1")
    db_session.commit()
    resp = client.get(f"/object/{obj.object_id}/manifest")
    assert resp.headers["Cache-Control"] == "public, max-age=300"


def test_the_web_server_passes_them_on():
    """Without the rule the app's own page answers an address. It has to be
    the first regex location: nginx takes the first that matches, and the ones
    for static files and object storage match some of these too."""
    conf = (Path(__file__).resolve().parents[2] / "frontend" / "nginx.conf").read_text()
    first, body = re.search(r"^    location ~\*? (\S+) \{\n(.*?)^    \}", conf, re.M | re.S).groups()
    assert "proxy_pass http://$backend_upstream$request_uri;" in body
    rule = re.compile(first.strip('"'))
    record = uuid.uuid4()
    for path in (f"/object/{record}", f"/object/{record}/manifest", f"/object/{record}.jsonld",
                 f"/media/{str(record).upper()}", "/org/city", "/org/city/object/1941.4.1",
                 f"/iiif/3/media/{record}/full/max/0/default.jpg"):
        assert rule.match(path), path
    for path in ("/organizations/1", "/objects", "/object/", "/assets/media/a.js",
                 # A bucket named "media".
                 f"/media/orgs/{record}/media/derivatives/{record}/large.jpeg"):
        assert not rule.match(path), path
