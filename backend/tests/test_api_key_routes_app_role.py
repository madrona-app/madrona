"""What a program reaches with an API key, under the production database roles.

The public API (/public/v1) and MCP (/mcp) both looked the key up on the app
role, whose row-level security shows no key until an organization is known, so
every key was refused outside the superuser test connection. MCP had more in
its way: it answered only at /mcp/mcp, failed there for want of a startup step,
refused every host but localhost, and its tools read the database with no
organization set.

Also here: the address the page of a shared media collection calls, which had
no route.
"""

import json
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import text

from tests.conftest import _RLS_TEST_ROLE
from tests.test_anonymous_routes_app_role import _as_owner, museum, owner_session  # noqa: F401 - fixtures

ALL = ["media.view", "collections.view"]
CLIENT = {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "1"}}


@pytest.fixture
def make_key(rls_db_session, museum):  # noqa: F811
    from app.models import APIKey
    from app.services.auth_utils import hash_api_key

    def make(scopes=ALL, **kw):
        raw = f"mk_{uuid.uuid4().hex}"
        with _as_owner(rls_db_session) as db:
            db.add(APIKey(organization_id=museum.org.organization_id, name="Key", key_hash=hash_api_key(raw),
                          key_prefix=raw[:8], scopes=scopes, status=kw.pop("status", "active"), **kw))
            db.commit()
        return raw

    return make


@pytest.fixture
def app_role(monkeypatch, rls_client, rls_db_session, test_session_factory):  # noqa: F811
    """The tools open their own session. Stand it on the test connection, as
    the app role: with the owner's, a tool that forgot its organization would
    still find everything."""
    connection = rls_db_session.connection()

    @contextmanager
    def session():
        connection.execute(text(f"SET ROLE {_RLS_TEST_ROLE}"))
        connection.execute(text("SELECT set_config('app.current_org_id', '', false)"))
        db = test_session_factory(bind=connection)
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr("app.database.get_session", session)


def _mcp(client, key, method, params=None, path="/mcp", **headers):
    sent = {"Accept": "application/json, text/event-stream", "Host": "collections.example.org", **headers}
    if key:
        sent["X-API-Key"] = key
    return client.post(path, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}, headers=sent)


def _tool(client, key, name, **arguments):
    answer = _mcp(client, key, "tools/call", {"name": name, "arguments": arguments})
    assert answer.status_code == 200, answer.text
    result = answer.json["result"]
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


class TestTheKey:
    def test_opens_the_public_api(self, rls_client, museum, make_key):  # noqa: F811
        answer = rls_client.get(f"/public/v1/{museum.org.organization_id}/objects", headers={"X-API-Key": make_key()})
        assert answer.status_code == 200, answer.text
        assert "R-1" in answer.text

    def test_opens_only_its_own_organization(self, rls_client, make_key):
        answer = rls_client.get(f"/public/v1/{uuid.uuid4()}/objects", headers={"X-API-Key": make_key()})
        assert answer.status_code == 403

    @pytest.mark.parametrize("changes,status", [
        ({"status": "revoked"}, 401),
        ({"expires_at": datetime.now(timezone.utc) - timedelta(minutes=1)}, 401),
        ({"scopes": ["content.view"]}, 403),
    ])
    def test_is_refused_by_both(self, rls_client, museum, make_key, changes, status):  # noqa: F811
        key = make_key(**changes)
        api = rls_client.get(f"/public/v1/{museum.org.organization_id}/objects", headers={"X-API-Key": key})
        assert (api.status_code, _mcp(rls_client, key, "ping").status_code) == (status, status)

    def test_unknown_or_missing(self, rls_client):
        assert _mcp(rls_client, "mk_nothing", "ping").status_code == 401
        assert _mcp(rls_client, None, "ping").status_code == 401

    def test_closes_with_its_organization(self, rls_client, rls_db_session, museum, make_key):  # noqa: F811
        key = make_key()
        with _as_owner(rls_db_session) as db:
            museum.org.status = "suspended"
            db.commit()
        assert _mcp(rls_client, key, "ping").status_code == 403

    def test_records_its_use(self, rls_client, rls_db_session, make_key):
        from app.models import APIKey

        _mcp(rls_client, make_key(), "ping")
        with _as_owner(rls_db_session) as db:
            assert db.query(APIKey).filter(APIKey.last_used_at.isnot(None)).count() == 1


class TestMCP:
    @pytest.mark.parametrize("path", ["/mcp", "/mcp/"])
    def test_a_client_can_connect(self, rls_client, make_key, path):
        answer = _mcp(rls_client, make_key(), "initialize", CLIENT, path=path)
        assert answer.status_code == 200, answer.text
        assert answer.json["result"]["serverInfo"]["name"] == "Madrona Collections"

    def test_requests_stand_alone(self, rls_client, make_key):
        """No session: the next request may reach another process."""
        key = make_key()
        assert "mcp-session-id" not in _mcp(rls_client, key, "initialize", CLIENT).headers
        tools = {tool["name"]: tool for tool in _mcp(rls_client, key, "tools/list").json["result"]["tools"]}
        assert {"search_objects", "get_object", "get_exhibition", "list_events"} <= set(tools)
        assert "UUID or accession" in tools["get_object"]["description"]
        assert tools["get_object"]["inputSchema"]["required"] == ["object_id"]

    def test_no_stream_to_wait_on(self, rls_client):
        answer = rls_client.get("/mcp", headers={"Accept": "text/event-stream"})
        assert (answer.status_code, answer.headers["allow"]) == (405, "POST")

    def test_a_tool_reads_its_museum(self, rls_client, app_role, make_key):
        assert _tool(rls_client, make_key(), "get_object", object_id="R-1")["title"] == "Role painting"

    def test_the_museum_itself(self, rls_client, app_role, make_key):
        answer = _mcp(rls_client, make_key(), "resources/read", {"uri": "madrona://museum/info"})
        info = json.loads(answer.json["result"]["contents"][0]["text"])
        assert (info["organization_name"], info["total_discoverable_objects"]) == ("Role Museum", 1)

    def test_an_error_keeps_its_text(self, rls_client, make_key, monkeypatch):
        def fail(*_):
            raise RuntimeError("SELECT secret FROM somewhere")

        monkeypatch.setattr("app.fastapi_app.routers.mcp_server._org_session", fail)
        answer = _mcp(rls_client, make_key(), "tools/call", {"name": "get_object", "arguments": {"object_id": "R-1"}})
        assert answer.json["result"]["isError"] is True
        assert "secret" not in answer.text

    def test_an_exhibition_shows_only_public_objects(
        self, rls_client, rls_db_session, app_role, museum, make_key,  # noqa: F811
    ):
        from app.models import CollectionObject, Exhibition, ExhibitionObject

        oid = museum.org.organization_id
        with _as_owner(rls_db_session) as db:
            show = Exhibition(organization_id=oid, title="Open show", exhibition_type="temporary", status="open",
                              is_public=True, public_url_slug="open-show")
            hidden = CollectionObject(organization_id=oid, object_number="HIDDEN-1", object_type="mask",
                                      is_discoverable=False)
            db.add_all([show, hidden])
            db.flush()
            for order, obj in enumerate((hidden, museum.obj)):
                db.add(ExhibitionObject(organization_id=oid, exhibition_id=show.exhibition_id,
                                        object_id=obj.object_id, display_order=order))
            db.commit()
        found = _tool(rls_client, make_key(), "get_exhibition", slug="open-show")
        assert [obj["object_number"] for obj in found["related_objects"]] == ["R-1"]


@pytest.mark.parametrize("prefix", ["/api/public", "/public"])
def test_a_shared_collection_opens(rls_client, museum, prefix):  # noqa: F811
    """/api/public is what its page calls; it had no route, so no shared
    collection opened."""
    answer = rls_client.get(f"{prefix}/collections/{museum.share.public_share_token}")
    assert answer.status_code == 200, answer.text
    assert answer.json["collection"]["name"] == "Shared"
    download = f"{prefix}/collections/{museum.share.public_share_token}/media/{museum.media.media_id}/download"
    assert rls_client.get(download).status_code == 403  # this share allows none
