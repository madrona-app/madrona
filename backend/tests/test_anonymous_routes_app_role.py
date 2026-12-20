"""Anonymous routes under the production database roles.

Every other test of these routes runs on the superuser connection, which
bypasses row-level security, so it could not tell whether they work in
production. Here ``rls_client`` hands ``get_db`` requests the app role
(``madrona_app``, NOBYPASSRLS) and ``get_admin_db`` requests the owner role,
as production does.

Three anonymous surfaces ran on ``get_db``. An anonymous visitor has no
organization, so no RLS context is set, and under the app role the
organizations table returns no rows. Each therefore answered 404 for every
real request, while the superuser suite passed:

  * the server-rendered portal pages (/c/{slug}/...): the 404 shell with
    ``noindex`` and no preview tags, for every organization;
  * Media share links (/public/collections/{token});
  * the Guide visitor routes (/api/guide/{slug}/visitor/...).

The pages and share links now run on the owner session, like the rest of the
public surface; the visitor routes find the organization on the owner session
and then scope the request session to it.
"""

import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from tests.conftest import enable_app

INDEX_HTML = "<html><head><title>x</title></head><body></body></html>"


@pytest.fixture()
def ssr_html(monkeypatch, tmp_path):
    from app.fastapi_app.routers import discover_ssr

    index = tmp_path / "index.html"
    index.write_text(INDEX_HTML)
    monkeypatch.setenv("FRONTEND_DIST_PATH", str(index))
    monkeypatch.setattr(discover_ssr, "_index_html_cache", INDEX_HTML)


@contextmanager
def _as_owner(rls_db_session):
    from tests.conftest import _RLS_TEST_ROLE

    connection = rls_db_session.connection()
    connection.execute(text("RESET ROLE"))
    try:
        yield rls_db_session
    finally:
        connection.execute(text(f"SET ROLE {_RLS_TEST_ROLE}"))


@pytest.fixture
def owner_session(monkeypatch, rls_db_session):
    """admin_db_session() opens its own connection, which cannot see this
    test's uncommitted rows; stand it in on the test connection as the owner."""
    monkeypatch.setattr("app.tasks.rls_helpers.admin_db_session", lambda: _as_owner(rls_db_session))


@pytest.fixture
def museum(rls_db_session):
    from app.models import (
        CollectionObject, DiscoverConfig, Media, MediaCollection, MediaCollectionItem, ObjectTitle,
        Organization, Page, User,
    )

    with _as_owner(rls_db_session) as db:
        org = Organization(name="Role Museum", slug=f"role-{uuid.uuid4().hex[:8]}", status="active", is_demo=False)
        db.add(org)
        db.flush()
        oid = org.organization_id
        enable_app(db, oid, "discover")
        enable_app(db, oid, "content")
        enable_app(db, oid, "media")
        enable_app(db, oid, "guide", config={"widget_enabled": True})
        db.add(DiscoverConfig(organization_id=oid))

        obj = CollectionObject(organization_id=oid, object_number="R-1", object_type="painting",
                               is_discoverable=True)
        db.add(obj)
        db.flush()
        db.add(ObjectTitle(organization_id=oid, object_id=obj.object_id, title="Role painting", is_preferred=True))
        db.add(Page(organization_id=oid, slug="about", title="About the museum", page_type="page",
                    status="published", published_at=datetime.now(timezone.utc)))

        owner = User(email=f"owner-{uuid.uuid4().hex[:6]}@example.com")
        db.add(owner)
        db.flush()
        media = Media(organization_id=oid, s3_key=f"orgs/{oid}/media/images/{uuid.uuid4().hex}.jpg",
                      filename="shared.jpg", file_size=10, mime_type="image/jpeg", media_type="image",
                      processing_status="completed")
        db.add(media)
        db.flush()
        share = MediaCollection(organization_id=oid, name="Shared", visibility="public",
                                consent_clearance_required=True, consent_cleared_at=datetime.now(timezone.utc),
                                created_by=owner.user_id, public_share_token=uuid.uuid4().hex,
                                public_share_enabled=True, public_share_download_level="none")
        db.add(share)
        db.flush()
        db.add(MediaCollectionItem(collection_id=share.collection_id, media_id=media.media_id, sort_order=0))
        db.commit()
        return SimpleNamespace(org=org, slug=org.slug, obj=obj, share=share, media=media)


def _text(resp):
    return resp.data.decode() if hasattr(resp, "data") else resp.text


def test_app_role_really_is_restricted(rls_db_session, museum):
    """Sanity: with no org context the app role sees none of the seeded rows,
    which is what these routes used to run into."""
    assert rls_db_session.execute(text("SELECT current_user")).scalar() == "madrona_app"
    assert rls_db_session.execute(
        text("SELECT count(*) FROM public.organizations WHERE organization_id = :o"),
        {"o": str(museum.org.organization_id)},
    ).scalar() == 0


class TestPortalPages:
    def test_landing_object_and_cms_pages_render(self, rls_client, ssr_html, museum):
        for path, expected in (
            (f"/c/{museum.slug}", "Role Museum"),
            (f"/c/{museum.slug}/objects/R-1", "Role painting"),
            (f"/c/{museum.slug}/pages/about", "About the museum"),
        ):
            resp = rls_client.get(path)
            assert resp.status_code == 200, (path, _text(resp)[:200])
            assert expected in _text(resp), path
            assert "noindex" not in _text(resp), path

    def test_unknown_portal_is_still_404(self, rls_client, ssr_html, museum):
        resp = rls_client.get("/c/no-such-portal")
        assert resp.status_code == 404
        assert "noindex" in _text(resp)


class TestMediaShareLinks:
    def test_share_link_renders(self, rls_client, museum):
        resp = rls_client.get(f"/public/collections/{museum.share.public_share_token}")
        assert resp.status_code == 200, _text(resp)[:200]
        body = resp.get_json()
        assert [i["media_id"] for i in body["items"]] == [str(museum.media.media_id)]

    def test_unknown_token_is_404(self, rls_client, museum):
        assert rls_client.get(f"/public/collections/{uuid.uuid4().hex}").status_code == 404


class TestVisitorRoutes:
    def test_identify_and_interaction_record(self, rls_client, owner_session, museum):
        import json

        identify = rls_client.post(
            f"/api/guide/{museum.slug}/visitor/identify",
            data=json.dumps({"session_id": "role-sess", "display_name": "Ada"}),
            content_type="application/json",
        )
        assert identify.status_code == 200, _text(identify)[:200]
        assert identify.get_json()["display_name"] == "Ada"
        interaction = rls_client.post(
            f"/api/guide/{museum.slug}/visitor/interaction",
            data=json.dumps({"session_id": "role-sess", "interaction_type": "qr_scan"}),
            content_type="application/json",
        )
        assert interaction.status_code == 201, _text(interaction)[:200]
        profile = rls_client.get(f"/api/guide/{museum.slug}/visitor/profile?session_id=role-sess")
        assert profile.status_code == 200, _text(profile)[:200]

    def test_unknown_slug_is_404(self, rls_client, owner_session, museum):
        resp = rls_client.get("/api/guide/no-such-museum/visitor/profile?session_id=role-sess")
        assert resp.status_code == 404

    def test_summary_ask_and_both_ways_to_erase(self, rls_client, rls_db_session, owner_session, museum):
        """The visit summary and erasing, as the app role sees them."""
        import json

        from app.models.visitor import Visitor
        from app.services.visitor_data import key_of

        def post(path, body):
            return rls_client.post(
                f"/api/guide/{museum.slug}/{path}", data=json.dumps(body), content_type="application/json",
            )

        looked = post("visitor/interaction", {
            "session_id": "role-a", "interaction_type": "object_view",
            "entity_type": "collection_object", "entity_id": str(museum.obj.object_id),
        })
        assert looked.status_code == 201, _text(looked)[:200]
        ask = post("visitor/visit-summary", {"session_id": "role-a", "email": "a@example.com", "keep_posted": True})
        assert ask.status_code == 200, _text(ask)[:200]

        # From the guide.
        erased = rls_client.delete(
            f"/api/guide/{museum.slug}/visitor-data",
            data=json.dumps({"session_id": "role-a"}), content_type="application/json",
        )
        assert erased.status_code == 200, _text(erased)[:200]
        assert erased.get_json()["deleted_visitors"] == 1

        # From the link in a summary email.
        assert post("visitor/visit-summary", {"session_id": "role-b", "email": "b@example.com"}).status_code == 200
        with _as_owner(rls_db_session) as db:
            visitor = db.query(Visitor).filter_by(session_token="role-b").one()
            link = {"visitor_id": str(visitor.visitor_id), "key": key_of(visitor.visitor_id)}
        stopped = post("visitor/stop-emails", link)
        assert stopped.status_code == 200, _text(stopped)[:200]
        gone = post("visitor/erase", link)
        assert gone.status_code == 200, _text(gone)[:200]
        with _as_owner(rls_db_session) as db:
            assert db.query(Visitor).filter_by(organization_id=museum.org.organization_id).count() == 0

    def test_interests_are_read_by_the_visitor(self, rls_client, rls_db_session, owner_session, museum):
        """Interests join the catalogue, which the app role sees only with the
        organization set."""
        import json

        with _as_owner(rls_db_session) as db:
            museum.obj.creators = [{"name": "Ada"}]
            db.commit()

        def post(path, body):
            return rls_client.post(
                f"/api/guide/{museum.slug}/{path}", data=json.dumps(body), content_type="application/json",
            )

        looked = post("visitor/interaction", {
            "session_id": "role-c", "interaction_type": "qr_scan",
            "entity_type": "collection_object", "entity_id": str(museum.obj.object_id),
        })
        assert looked.status_code == 201, _text(looked)[:200]
        own = post("visitor/own-data", {"session_id": "role-c"})
        assert own.status_code == 200, _text(own)[:200]
        assert [i["label"] for i in own.get_json()["interests"]] == ["Ada"]
