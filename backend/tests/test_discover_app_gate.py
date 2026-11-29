"""The public portal is on only while the organization has the Discover app.

Discover is the public surface that record apps (Collections today, Library
later) publish into. Turning the app off used to hide only its settings
screens while /api/discover/{slug}/..., /c/{slug}/... and the member API kept
serving. Every portal route now resolves its organization through
discovery_service.get_portal_org, and an organization without the app
answers exactly as an unknown portal does.
"""
import uuid

import pytest

from app.models import CollectionObject, DiscoverConfig, ObjectTitle, Organization
from tests.conftest import enable_app

INDEX_HTML = "<html><head><title>x</title></head><body></body></html>"


@pytest.fixture()
def ssr_html(monkeypatch, tmp_path):
    from app.fastapi_app.routers import discover_ssr

    index = tmp_path / "index.html"
    index.write_text(INDEX_HTML)
    monkeypatch.setenv("FRONTEND_DIST_PATH", str(index))
    monkeypatch.setattr(discover_ssr, "_index_html_cache", INDEX_HTML)


def _portal(db_session, *, discover: bool | None):
    """An org with a discoverable object and member collections on.
    ``discover``: True/False sets the app on/off; None leaves no app row."""
    org = Organization(
        name="Gate Museum", slug=f"gate-{uuid.uuid4().hex[:8]}", is_demo=False, status="active",
    )
    db_session.add(org)
    db_session.flush()
    if discover is not None:
        enable_app(db_session, org.organization_id, "discover", enabled=discover)
    db_session.add(DiscoverConfig(organization_id=org.organization_id, member_collections_enabled=True))
    obj = CollectionObject(
        organization_id=org.organization_id, object_number="GATE-1", is_discoverable=True,
        object_type="painting",
    )
    db_session.add(obj)
    db_session.flush()
    db_session.add(ObjectTitle(
        organization_id=org.organization_id, object_id=obj.object_id, title="Gate object", is_preferred=True,
    ))
    db_session.commit()
    return org, obj


def _text(resp):
    return resp.data.decode() if hasattr(resp, "data") else resp.text


def _off_cases():
    return [pytest.param(False, id="app-disabled"), pytest.param(None, id="no-app-row")]


class TestPublicApi:
    def test_app_on_serves_the_portal(self, client, db_session):
        org, _ = _portal(db_session, discover=True)
        assert client.get(f"/api/discover/{org.slug}/info").status_code == 200

    @pytest.mark.parametrize("discover", _off_cases())
    def test_app_off_answers_like_an_unknown_portal(self, client, db_session, discover):
        org, obj = _portal(db_session, discover=discover)
        unknown = client.get("/api/discover/no-such-portal/info")
        for path in (f"/api/discover/{org.slug}/info", f"/api/discover/{org.slug}/objects/{obj.object_number}"):
            resp = client.get(path)
            assert resp.status_code == 404, path
            assert resp.get_json() == unknown.get_json(), path

    @pytest.mark.parametrize("app_key", ["discover", "content"])
    def test_switching_off_clears_the_public_cache(self, auth_setup, client, db_session, mock_redis, app_key):
        """Public responses are cached and the cache is read before the
        organization lookup, so the switch has to clear it. ``mock_redis``
        makes the cache live: without it (CI has no Redis) every read misses,
        and the 404 below would come from the gate alone."""
        import json

        admin, org, _ = auth_setup
        enable_app(db_session, org.organization_id, "collections")  # an org can't switch off its last app
        enable_app(db_session, org.organization_id, "discover")
        enable_app(db_session, org.organization_id, "content")
        db_session.add(DiscoverConfig(organization_id=org.organization_id))
        db_session.commit()
        slug = db_session.get(Organization, org.organization_id).slug
        info = f"/api/discover/{slug}/info"
        assert client.get(info).status_code == 200
        assert mock_redis.client.exists(f"madrona:pub:{slug}:info")  # cached

        resp = admin.put(
            f"/api/organizations/{org.organization_id}/applications/{app_key}",
            data=json.dumps({"enabled": False}), content_type="application/json",
        )
        assert resp.status_code == 200, resp.get_json()
        assert not mock_redis.client.exists(f"madrona:pub:{slug}:info")
        if app_key == "discover":
            assert client.get(info).status_code == 404

    def test_switching_another_app_leaves_the_cache(self, auth_setup, client, db_session, mock_redis):
        import json

        admin, org, _ = auth_setup
        enable_app(db_session, org.organization_id, "collections")
        enable_app(db_session, org.organization_id, "discover")
        enable_app(db_session, org.organization_id, "media")
        db_session.commit()
        slug = db_session.get(Organization, org.organization_id).slug
        assert client.get(f"/api/discover/{slug}/info").status_code == 200
        resp = admin.put(
            f"/api/organizations/{org.organization_id}/applications/media",
            data=json.dumps({"enabled": False}), content_type="application/json",
        )
        assert resp.status_code == 200, resp.get_json()
        assert mock_redis.client.exists(f"madrona:pub:{slug}:info")


class TestServerRenderedPages:
    def test_app_on_renders(self, client, db_session, ssr_html):
        org, obj = _portal(db_session, discover=True)
        assert client.get(f"/c/{org.slug}").status_code == 200
        assert client.get(f"/c/{org.slug}/objects/{obj.object_number}").status_code == 200

    @pytest.mark.parametrize("discover", _off_cases())
    def test_app_off_is_not_found_and_noindex(self, client, db_session, ssr_html, discover):
        org, obj = _portal(db_session, discover=discover)
        for path in (f"/c/{org.slug}", f"/c/{org.slug}/objects/{obj.object_number}"):
            resp = client.get(path)
            assert resp.status_code == 404, path
            assert "noindex" in _text(resp), path


class TestContentPagesOnThePortal:
    """CMS pages and blog posts are Content's: on the portal they also need
    the Content app."""

    @pytest.fixture
    def site(self, db_session):
        from app.models import Page

        org, _ = _portal(db_session, discover=True)
        for slug, page_type in (("about", "page"), ("news", "post")):
            db_session.add(Page(organization_id=org.organization_id, slug=slug, title=slug.title(),
                                page_type=page_type, status="published"))
        db_session.commit()
        return org

    def test_served_with_content_on(self, client, db_session, ssr_html, site):
        enable_app(db_session, site.organization_id, "content")
        db_session.commit()
        assert client.get(f"/c/{site.slug}/pages/about").status_code == 200
        assert client.get(f"/c/{site.slug}/blog/news").status_code == 200

    @pytest.mark.parametrize("content", [False, None], ids=["app-disabled", "no-app-row"])
    def test_not_found_with_content_off(self, client, db_session, ssr_html, site, content):
        if content is not None:
            enable_app(db_session, site.organization_id, "content", enabled=content)
            db_session.commit()
        for path in (f"/c/{site.slug}/pages/about", f"/c/{site.slug}/blog/news"):
            resp = client.get(path)
            assert resp.status_code == 404, path
            assert "noindex" in _text(resp), path
        # The rest of the portal stays up.
        assert client.get(f"/c/{site.slug}").status_code == 200


class TestMemberApi:
    @pytest.mark.parametrize("discover", _off_cases())
    def test_member_sign_in_is_closed_with_the_app_off(self, client, db_session, discover):
        org, _ = _portal(db_session, discover=discover)
        resp = client.post(
            f"/api/discover/{org.slug}/member/sign-in/request", json={"email": "reader@example.com"},
        )
        assert resp.status_code == 404
