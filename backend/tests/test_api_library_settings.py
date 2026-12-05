"""The library's settings through the API: the MARC organization code, what
counts as one, who may read and change it, the app gate, and what changing
it does to every record's datestamp (harvesters must collect them again)."""
from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import ANY
from uuid import uuid4

import pytest
from sqlalchemy import text

from tests.conftest import AuthenticatedClient, enable_app
from tests.test_api_library import TestPermissions as _Permissions

OLD = datetime(2001, 1, 1, tzinfo=timezone.utc)


# The library's sign-in service, off and unset (services/library_patron_oidc.py);
# its redirect address, checked in tests/test_library_patron_oidc.py.
_OIDC_OFF = {
    "catalog_oidc_enabled": False, "catalog_oidc_label": None, "catalog_oidc_issuer": None,
    "catalog_oidc_client_id": None, "catalog_oidc_client_secret_set": False, "catalog_oidc_redirect_uri": ANY,
}


@pytest.fixture(autouse=True)
def _library_enabled(auth_setup, db_session):
    _, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()


def _url(org):
    return f"/api/organizations/{org.organization_id}/library/settings"


class TestTheCode:
    def test_none_until_one_is_set(self, auth_setup):
        client, org, _ = auth_setup
        r = client.get(_url(org))
        assert r.status_code == 200 and r.get_json() == {
            "marc_org_code": None, "catalog_accounts_enabled": False, "catalog_pins_enabled": False, "catalog_renewals_enabled": False, "catalog_holds_enabled": False, "catalog_requests_enabled": False, "catalog_requests_note": None, "hold_pickup_days": 7,
            "notices_hold_ready": False, "notices_due_soon_days": None, "notices_overdue_days": [], "notices_lost": False, "notices_footer": None,
            "currency": "USD", "fines_limit": None, "anonymize_after_days": 0, "patron_reads_kept_days": 365, **_OIDC_OFF,
        }

    def test_set_trimmed_then_cleared(self, auth_setup):
        client, org, _ = auth_setup
        r = client.put(_url(org), json={"marc_org_code": "  XxMadT "})
        assert r.status_code == 200, r.get_json()
        assert r.get_json()["marc_org_code"] == "XxMadT"
        assert client.get(_url(org)).get_json()["marc_org_code"] == "XxMadT"
        for empty in ("", "   ", None):
            client.put(_url(org), json={"marc_org_code": "XxMadT"})
            assert client.put(_url(org), json={"marc_org_code": empty}).get_json()["marc_org_code"] is None
            assert client.get(_url(org)).get_json()["marc_org_code"] is None

    @pytest.mark.parametrize("code", ["DLC", "NjP", "Xx-MadT", "DE-101", "Xx-A1:b/2", "A" * 16])
    def test_marc_codes_and_isils(self, auth_setup, code):
        client, org, _ = auth_setup
        r = client.put(_url(org), json={"marc_org_code": code})
        assert r.status_code == 200, r.get_json()
        assert r.get_json()["marc_org_code"] == code  # case kept: "NjP" is written so

    @pytest.mark.parametrize("code", ["Xx Mad", "-XxMad", "A" * 17, "Xx_Mad", "Xx.Mad", "Xxé", 5, ["DLC"]])
    def test_what_cannot_be_a_code(self, auth_setup, code):
        client, org, _ = auth_setup
        r = client.put(_url(org), json={"marc_org_code": code})
        assert r.status_code == 422, r.get_json()
        if isinstance(code, str):
            assert "such as DLC" in str(r.get_json())
        assert client.get(_url(org)).get_json()["marc_org_code"] is None

    def test_only_the_settings_sent_and_nothing_else(self, auth_setup):
        client, org, _ = auth_setup
        client.put(_url(org), json={"marc_org_code": "DLC"})
        r = client.put(_url(org), json={})
        assert r.status_code == 200 and r.get_json()["marc_org_code"] == "DLC"
        assert client.put(_url(org), json={"catalog_requests_enabled": True}).get_json()["marc_org_code"] == "DLC"
        assert client.put(_url(org), json={"marc_org_code": "DLC", "theme": "dark"}).status_code == 422

    def test_the_database_holds_the_same_rule(self, auth_setup, db_session):
        _, org, _ = auth_setup
        nested = db_session.begin_nested()
        with pytest.raises(Exception, match="check_library_settings_marc_org_code"):
            db_session.execute(text(
                "INSERT INTO library.library_settings (organization_id, marc_org_code) VALUES (:o, 'has space')"
            ), {"o": str(org.organization_id)})
        nested.rollback()


class TestAccess:
    def test_library_staff_read_it_but_settings_managers_change_it(self, auth_setup, client, db_session):
        admin, org, _ = auth_setup
        admin.put(_url(org), json={"marc_org_code": "XxMadT"})
        token, _ = _Permissions()._member(db_session, org, ["library.view", "library.edit"])
        staff = AuthenticatedClient(client, token)
        assert staff.get(_url(org)).get_json()["marc_org_code"] == "XxMadT"
        assert staff.put(_url(org), json={"marc_org_code": "Other"}).status_code == 403

        token, _ = _Permissions()._member(db_session, org, ["org.manage_settings"])
        manager = AuthenticatedClient(client, token)
        assert manager.get(_url(org)).status_code == 200
        assert manager.put(_url(org), json={"marc_org_code": "Other"}).get_json()["marc_org_code"] == "Other"

    def test_neither_without_permission(self, auth_setup, client, db_session):
        _, org, _ = auth_setup
        token, _ = _Permissions()._member(db_session, org, ["collections.view"])
        other = AuthenticatedClient(client, token)
        assert other.get(_url(org)).status_code == 403
        assert other.put(_url(org), json={"marc_org_code": "DLC"}).status_code == 403

    def test_app_gate(self, auth_setup, db_session):
        client, org, _ = auth_setup
        enable_app(db_session, org.organization_id, "library", enabled=False)
        db_session.commit()
        assert client.get(_url(org)).status_code == 403
        assert client.put(_url(org), json={"marc_org_code": "DLC"}).status_code == 403


class TestDatestamps:
    """The code is in every record the library sends out, so setting or
    changing it moves every record's datestamp: an incremental harvest
    collects them all again. Saving the same code again moves nothing."""

    def _records(self, client, org, db_session, n=2):
        ids = [client.post(f"/api/organizations/{org.organization_id}/library/records",
                           json={"title": f"Record {i}"}).get_json()["bib_record_id"] for i in range(n)]
        return ids

    def _backdate(self, db_session):
        db_session.execute(text("UPDATE library.bib_records SET updated_at = :t"), {"t": OLD})
        db_session.commit()

    def _stamps(self, db_session, org):
        db_session.expire_all()
        return {r for (r,) in db_session.execute(text(
            "SELECT updated_at FROM library.bib_records WHERE organization_id = :o"
        ), {"o": str(org.organization_id)})}

    def test_set_changed_and_cleared_move_them_saved_again_does_not(self, auth_setup, db_session):
        client, org, _ = auth_setup
        self._records(client, org, db_session)
        for code in ("XxMadT", "XxMadT", "Other", None, None):
            self._backdate(db_session)
            unchanged = client.get(_url(org)).get_json()["marc_org_code"] == code
            assert client.put(_url(org), json={"marc_org_code": code}).status_code == 200
            stamps = self._stamps(db_session, org)
            assert (stamps == {OLD}) is unchanged, (code, stamps)

    def test_a_first_save_with_no_code_moves_nothing(self, auth_setup, db_session):
        client, org, _ = auth_setup
        self._records(client, org, db_session)
        self._backdate(db_session)
        client.put(_url(org), json={"marc_org_code": ""})
        assert self._stamps(db_session, org) == {OLD}

    def test_only_this_librarys_records(self, auth_setup, db_session):
        from app.models import BibRecord, Organization

        client, org, _ = auth_setup
        self._records(client, org, db_session, n=1)
        other = Organization(name="Other library", slug=f"other-{uuid4().hex[:8]}", is_demo=False, status="active")
        db_session.add(other)
        db_session.flush()
        db_session.add(BibRecord(organization_id=other.organization_id, title="Not ours", record_type="book"))
        db_session.commit()
        self._backdate(db_session)
        client.put(_url(org), json={"marc_org_code": "XxMadT"})
        assert self._stamps(db_session, org) != {OLD}
        assert self._stamps(db_session, other) == {OLD}
