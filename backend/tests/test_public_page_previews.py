"""
A public page's own title, description and image, in the HTML it arrives as.

Nothing had ever served them: nginx answered /c/* itself with the app's page,
and the backend, which adds the tags, had no copy of that page to add them to.
Every link to a museum's site looked the same in a preview: "Madrona".

Invariants under test:
  * the app's page is asked for every time, so that a new build's is never
    answered with the last one's, which names files that are gone;
  * without it the answer is a 503, which nginx answers with the plain page;
  * every public page the app has is one the backend knows;
  * a page's tags are its own, and what isn't public gives nothing away;
  * an object whose number holds a slash has an address that opens.
"""

from __future__ import annotations

import html as html_lib
import pathlib
import re
import threading
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from tests.test_anonymous_routes_app_role import _as_owner, museum  # noqa: F401

_ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
SHELL = (
    "<!doctype html><html><head><title>Madrona</title></head>"
    '<body><div id="root"></div><script src="/assets/main-{build}.js"></script></body></html>'
)


class _WebServer:
    """Stands in for the frontend's nginx: the app's page, from some build."""

    def __init__(self):
        outer = self
        self.build, self.status, self.body, self.asked = "one", 200, None, 0

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.asked += 1
                body = (outer.body or SHELL.format(build=outer.build)).encode()
                self.send_response(outer.status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/index.html"
        threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()

    def stop(self):
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def web(monkeypatch):
    from app.config import get_settings

    server = _WebServer()
    monkeypatch.setattr(get_settings(), "app_shell_url", server.url)
    monkeypatch.setattr(get_settings(), "app_base_url", "https://collections.example.org")
    yield server
    server.stop()


def _tags(resp) -> dict[str, str]:
    """What a program that doesn't run the page reads in it."""
    text = resp.text
    head = text[: text.index("</head>")]
    found = {"title": re.search(r"<title>([^<]*)</title>", head).group(1)}
    for name, content in re.findall(r'<meta data-page-head (?:name|property)="([^"]+)" content="([^"]*)" />', head):
        assert name not in found, f"{name} twice"
        found[name] = content
    for rel, href in re.findall(r'<link data-page-head rel="([^"]+)" [^>]*?href="([^"]*)" />', head):
        found[rel] = href
    return {k: html_lib.unescape(v) for k, v in found.items()}


class TestTheAppsPage:
    def test_it_is_the_web_servers_own_every_time(self, rls_client, web, museum):  # noqa: F811
        assert "main-one.js" in rls_client.get(f"/c/{museum.slug}").text
        web.build = "two"
        resp = rls_client.get(f"/c/{museum.slug}")
        assert "main-two.js" in resp.text and "main-one.js" not in resp.text
        assert web.asked == 2
        assert resp.headers["cache-control"] == "no-cache, must-revalidate"

    @pytest.mark.parametrize("path", ["", "/objects/R-1", "/pages/about", "/guide", "/no-such-page"])
    def test_without_it_nginx_is_left_to_answer(self, rls_client, web, museum, path):  # noqa: F811
        web.status = 502
        assert rls_client.get(f"/c/{museum.slug}{path}").status_code == 503
        web.status, web.body = 200, '{"not": "the app"}'
        assert rls_client.get(f"/c/{museum.slug}{path}").status_code == 503

    def test_a_server_that_is_gone_is_the_same(self, rls_client, web, museum, monkeypatch):  # noqa: F811
        from app.config import get_settings

        monkeypatch.setattr(get_settings(), "app_shell_url", "http://127.0.0.1:9/index.html")
        assert rls_client.get(f"/c/{museum.slug}").status_code == 503


class TestEachPage:
    @pytest.fixture
    def season(self, rls_db_session, museum):  # noqa: F811
        from app.models import Event, Exhibition, Page, Venue

        oid, now = museum.org.organization_id, datetime.now(timezone.utc)
        with _as_owner(rls_db_session) as db:
            venue = Venue(organization_id=oid, name="Main Hall", slug="main", is_public=True,
                          description="The hall by the river.")
            post = Page(organization_id=oid, slug="news", title="News", excerpt="What is new.", page_type="post",
                        status="published", published_at=now)
            shown = Exhibition(organization_id=oid, title="Boats", public_url_slug="boats", is_public=True,
                               short_description="Small boats.")
            hidden = Exhibition(organization_id=oid, title="Secret show", public_url_slug="secret", is_public=False,
                                short_description="Not announced.")
            event = Event(organization_id=oid, title="Boat talk", slug="talk", audience="public", status="scheduled",
                          event_type="lecture", event_reference_number="E-1", short_description="An evening talk.",
                          start_at=now + timedelta(days=3))
            draft = Event(organization_id=oid, title="Secret talk", slug="draft", audience="public", status="draft",
                          event_type="lecture", event_reference_number="E-2", short_description="Not announced.",
                          start_at=now + timedelta(days=9))
            db.add_all([venue, post, shown, hidden, event, draft])
            db.commit()
        return museum

    @pytest.mark.parametrize("path,title,description", [
        ("", "Role Museum", "Browse the collection of Role Museum"),
        ("/objects/R-1", "Role painting | Role Museum", "View this object from Role Museum"),
        ("/pages/about", "About the museum | Role Museum", None),
        ("/blog", "Blog | Role Museum", "Latest news and articles from Role Museum."),
        ("/blog/news", "News | Role Museum", "What is new."),
        ("/visit", "Plan Your Visit | Role Museum", None),
        ("/visit/main", "Main Hall | Role Museum", "The hall by the river."),
        ("/exhibitions", "Exhibitions | Role Museum", None),
        ("/exhibitions/boats", "Boats | Role Museum", "Small boats."),
        ("/events", "Events | Role Museum", None),
        ("/events/talk", "Boat talk | Role Museum", "An evening talk."),
    ])
    def test_has_its_own_tags(self, rls_client, web, season, path, title, description):
        resp = rls_client.get(f"/c/{season.slug}{path}")
        assert resp.status_code == 200
        tags = _tags(resp)
        assert tags["title"] == tags["og:title"] == title
        assert tags["canonical"] == tags["og:url"] == f"https://collections.example.org/c/{season.slug}{path}"
        assert tags["og:site_name"] == "Role Museum"
        assert "robots" not in tags
        if description:
            assert tags["description"] == tags["og:description"] == description
        assert ("alternate" in tags) == path.startswith("/blog")

    def test_what_is_not_public_gives_nothing_away(self, rls_client, rls_db_session, web, season):
        with _as_owner(rls_db_session) as db:
            season.obj.is_discoverable = False
            db.commit()
        for path in ("/exhibitions/secret", "/objects/R-1", f"/objects/{season.obj.object_id}", "/events/none",
                     "/events/draft"):
            resp = rls_client.get(f"/c/{season.slug}{path}")
            assert resp.status_code == 404, path
            assert _tags(resp) == {"title": "Madrona", "robots": "noindex"}
            assert "Secret" not in resp.text and "announced" not in resp.text and "Role" not in resp.text
        # Nor does what the page itself asks for.
        for path in ("exhibitions/secret", "events/draft", "objects/R-1"):
            assert rls_client.get(f"/api/discover/{season.slug}/{path}").status_code == 404, path

    def test_a_title_is_text_whatever_is_in_it(self, rls_client, rls_db_session, web, season):
        from app.models import Event

        title = r'A \1 "quoted" </title><script>alert(1)</script> \g<0> & more'
        with _as_owner(rls_db_session) as db:
            db.query(Event).filter(Event.slug == "talk").update({"title": title})
            db.commit()
        resp = rls_client.get(f"/c/{season.slug}/events/talk")
        assert resp.status_code == 200
        assert "<script>alert" not in resp.text
        assert _tags(resp)["og:title"] == f"{title} | Role Museum"

    def test_the_museums_own_home_page_names_the_site(self, rls_client, rls_db_session, web, museum):  # noqa: F811
        from app.models import DiscoverConfig, Page

        oid = museum.org.organization_id
        with _as_owner(rls_db_session) as db:
            page = db.query(Page).filter(Page.organization_id == oid, Page.slug == "about").one()
            page.meta_title, page.excerpt = "Welcome to Role", "Come in."
            db.query(DiscoverConfig).filter(DiscoverConfig.organization_id == oid).update(
                {"homepage_page_id": page.page_id, "page_title": "Our collection"})
            db.commit()
        tags = _tags(rls_client.get(f"/c/{museum.slug}"))
        assert (tags["title"], tags["description"]) == ("Welcome to Role", "Come in.")
        with _as_owner(rls_db_session) as db:
            page.status = "draft"
            db.commit()
        assert _tags(rls_client.get(f"/c/{museum.slug}"))["title"] == "Our collection"


class TestAddresses:
    def test_every_public_page_of_the_app_is_known(self):
        """Any other is answered 404, which drops it from search engines."""
        from starlette.routing import Match

        from app.fastapi_app.routers.discover_ssr import router

        config = (_ROOT / "frontend/src/app/routeConfig.tsx").read_text()
        pages = set(re.findall(r'path="(/c/:orgSlug[^"*]*)"', config))
        assert len(pages) > 20
        unknown = set()
        for page in pages:
            scope = {"type": "http", "method": "GET", "path": re.sub(r":\w+", "x", page), "root_path": ""}
            route = next(r for r in router.routes if r.matches(scope)[0] is Match.FULL)
            if route.endpoint.__name__ == "discover_catch_all":
                unknown.add(page)
        assert not unknown

    @pytest.mark.parametrize("path,to", [
        ("/", ""),
        ("/objects/R-1/", "/objects/R-1"),
        ("/objects/R%201%3F/?from=qr", "/objects/R%201%3F?from=qr"),
    ])
    def test_a_slash_at_the_end_goes_to_the_page(self, rls_client, web, museum, path, to):  # noqa: F811
        resp = rls_client.get(f"/c/{museum.slug}{path}", follow_redirects=False)
        assert resp.status_code == 301
        assert resp.headers["location"] == f"/c/{museum.slug}{to}"

    @pytest.mark.parametrize("path", ["/c/", "/c//", "/c//other.example.net/", "/c/x/%2F%2Fother.example.net/"])
    def test_it_never_leaves_the_site(self, rls_client, web, path):
        resp = rls_client.get(path, follow_redirects=False)
        assert resp.status_code == 404 or resp.headers["location"].startswith("/c/")

    def test_member_pages_open_where_they_are_offered(self, rls_client, rls_db_session, web, museum):  # noqa: F811
        from app.models import DiscoverConfig

        paths = ["sign-in", "welcome", "collections", f"collections/{uuid.uuid4()}"]
        for page in paths:
            assert rls_client.get(f"/c/{museum.slug}/member/{page}").status_code == 404
        with _as_owner(rls_db_session) as db:
            db.query(DiscoverConfig).filter(
                DiscoverConfig.organization_id == museum.org.organization_id,
            ).update({"member_collections_enabled": True})
            db.commit()
        for page in paths:
            resp = rls_client.get(f"/c/{museum.slug}/member/{page}")
            assert resp.status_code == 200 and _tags(resp)["robots"] == "noindex"
        assert rls_client.get(f"/c/{museum.slug}/member/other").status_code == 404

    @pytest.mark.parametrize("number,name", [
        ("1985/12", None), ("1985.12 a?b#c", "1985.12%20a%3Fb%23c"), ("É-9", "%C3%89-9"),
    ])
    def test_an_objects_address_opens(self, rls_client, rls_db_session, web, museum, number, name):  # noqa: F811
        with _as_owner(rls_db_session) as db:
            museum.obj.object_number = number
            db.commit()
            object_id = str(museum.obj.object_id)
        path = f"/c/{museum.slug}/objects/{name or object_id}"
        resp = rls_client.get(path)
        assert resp.status_code == 200
        assert _tags(resp)["canonical"] == f"https://collections.example.org{path}"
        data = rls_client.get(f"/api/discover/{museum.slug}/objects/{name or object_id}")
        assert data.status_code == 200
        assert f'"canonical_url":"{path}"' in data.text
        assert f"{path}</loc>" in rls_client.get(f"/api/content/{museum.slug}/sitemap.xml").text

    @pytest.mark.parametrize("written", ["1985/12", "1985%2F12"])
    def test_a_label_already_printed_still_leads_there(self, rls_client, rls_db_session, web, museum, written):  # noqa: F811
        with _as_owner(rls_db_session) as db:
            museum.obj.object_number = "1985/12"
            db.commit()
            object_id = str(museum.obj.object_id)
        old = f"/c/{museum.slug}/objects/{written}"
        resp = rls_client.get(old, follow_redirects=False)
        assert (resp.status_code, resp.headers["location"]) == (302, f"/c/{museum.slug}/objects/{object_id}")
        with _as_owner(rls_db_session) as db:
            museum.obj.is_discoverable = False
            db.commit()
        resp = rls_client.get(old, follow_redirects=False)
        assert resp.status_code == 404 and object_id not in resp.text

    @pytest.mark.parametrize("number", ["R-1", "1985/12", "1985 a?#b", "50%"])
    def test_a_label_scans_back_to_its_object(self, rls_db_session, museum, number):  # noqa: F811
        """Staff scan the same code visitors do. "1985" is another object."""
        from types import SimpleNamespace

        from app.fastapi_app.routers.barcodes import _build_public_url, resolve_barcode
        from app.models import CollectionObject

        oid = museum.org.organization_id
        with _as_owner(rls_db_session) as db:
            museum.obj.object_number = number
            db.add(CollectionObject(organization_id=oid, object_number="1985", object_type="painting"))
            db.commit()
            object_id = museum.obj.object_id
            request = SimpleNamespace(base_url="https://collections.example.org/")
            url = _build_public_url(request, db, oid, "collection_object", object_id)
            printed_before = f"https://collections.example.org/c/{museum.slug}/objects/{number}"
            for code in [url] + [printed_before] * (number == "1985/12"):
                assert resolve_barcode(db, oid, code)[1] == str(object_id), code
            gone = f"https://collections.example.org/c/{museum.slug}/objects/none"
            assert _build_public_url(request, db, oid, "location", object_id) is None
            assert not (resolve_barcode(db, oid, gone) or (None,))[0]


class TestImages:
    @pytest.mark.parametrize("path", ["", "/pages/about", "/events/talk", "/exhibitions/boats", "/visit/main"])
    def test_only_a_published_one_is_shown(self, rls_client, rls_db_session, web, museum, path):  # noqa: F811
        from app.models import DiscoverConfig, Event, Exhibition, MediaDerivative, Page, Venue

        oid, media_id = museum.org.organization_id, museum.media.media_id
        with _as_owner(rls_db_session) as db:
            db.query(DiscoverConfig).filter(DiscoverConfig.organization_id == oid).update({"hero_media_id": media_id})
            db.query(Page).filter(Page.organization_id == oid).update({"featured_image_media_id": media_id})
            db.add_all([
                MediaDerivative(organization_id=oid, media_id=media_id, derivative_type="large", format="jpeg",
                                s3_key=f"orgs/{oid}/large.jpeg", width=1200, height=800, file_size=10),
                Event(organization_id=oid, title="Talk", slug="talk", audience="public", status="scheduled",
                      event_type="lecture", event_reference_number="E-1", start_at=datetime.now(timezone.utc),
                      hero_media_id=media_id),
                Exhibition(organization_id=oid, title="Boats", public_url_slug="boats", is_public=True,
                           hero_media_id=media_id),
                Venue(organization_id=oid, name="Main", slug="main", is_public=True, hero_media_id=media_id),
            ])
            museum.media.is_published = False
            db.commit()
        tags = _tags(rls_client.get(f"/c/{museum.slug}{path}"))
        assert "og:image" not in tags and tags["twitter:card"] == "summary"
        with _as_owner(rls_db_session) as db:
            museum.media.is_published = True
            db.commit()
        tags = _tags(rls_client.get(f"/c/{museum.slug}{path}"))
        assert "large.jpeg" in tags["og:image"] and tags["twitter:card"] == "summary_large_image"
