# ruff: noqa: F811
"""Patron data going to other organizations: recipients, consents and the
log (services/library_sharing.py, routers/library_sharing.py, and where
data leaves: app/sip2/handlers.py, the patrons file, reports).

Invariants under test:
  * the library lists the organizations patron data may go to, each with
    what for; one anything names can't be deleted, only taken out of use;
  * a patron's consent to each is recorded with how and by whom, withdrawn
    the same way, and kept as history; at most one is current;
  * a SIP2 account another organization runs is told nothing of a patron
    who hasn't consented to it (or whose consent was withdrawn, or once
    the organization is out of use), not even that the card is valid, and
    can't act for them or count their PIN; for a patron who has, each
    message is logged; the library's own machines aren't logged;
  * a patrons file made for an organization holds only the patrons who
    consent to it, logged for each; one for the library's own use, and a
    report naming patrons, are logged once;
  * the log can be read whole or by patron, organization, channel or day;
    a patron's entries stay, without their name, when they are deleted;
  * viewing takes library.patrons.view; consents library.patrons.edit; the
    list of organizations library.circulation.manage.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, timedelta, timezone

import pytest

from tests.conftest import AuthenticatedClient
from tests.test_api_library import TestPermissions as _Permissions
# The self-check tests' library, its machine and patrons: the lib fixture,
# which every test here takes (hence F811 throughout).
from tests.test_library_self_check import DATE, _checkout, _desk, _info, _send, _signed_in, lib  # noqa: F401


def _said(r) -> str:
    body = r.get_json()
    return body.get("detail") or body.get("error", {}).get("message", "")


def _post(client, url, body):
    return client.post(url, data=json.dumps(body), content_type="application/json")


def _recipient(lib, name="State ILL", purpose="To check our patrons when they borrow from other libraries"):
    return _desk(lib, "post", "/recipients", {"name": name, "purpose": purpose}, status=201)


def _agree(lib, patron, recipient, how="desk", status=201, note=None):
    return _desk(lib, "post", f"/patrons/{patron.patron_id}/consents",
                 {"recipient_id": recipient["recipient_id"], "how": how, "note": note}, status=status)


def _log(lib, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    return _desk(lib, "get", f"/disclosures?{query}")


def _member(lib, keys):
    token, _ = _Permissions()._member(lib.db, _org(lib), keys)
    return AuthenticatedClient(lib.client, token)


def _org(lib):
    from app.models import Organization

    return lib.db.get(Organization, lib.oid)


class TestRecipients:
    def test_listed_with_what_names_them(self, lib):
        ill = _recipient(lib)
        assert (ill["name"], ill["is_active"], ill["consenting"], ill["accounts"], ill["in_use"]) == (
            "State ILL", True, 0, [], False)
        _agree(lib, lib.ada, ill)
        _desk(lib, "patch", f"/self-check/{lib.account.self_check_account_id}", {"recipient_id": ill["recipient_id"]})
        listed = _desk(lib, "get", "/recipients")["items"]
        assert [(r["name"], r["consenting"], r["accounts"], r["in_use"]) for r in listed] == [
            ("State ILL", 1, ["Front door"], True)]

    def test_names_unique_and_purpose_needed(self, lib):
        _recipient(lib)
        r = _post(lib.staff, f"{lib.base}/recipients", {"name": "state ill", "purpose": "Again"})
        assert r.status_code == 409
        r = _post(lib.staff, f"{lib.base}/recipients", {"name": "Consortium", "purpose": "  "})
        assert r.status_code == 422 and "what it gets patron data for" in json.dumps(r.get_json())

    def test_deleted_only_while_nothing_names_it(self, lib):
        unused = _recipient(lib, "Unused")
        assert _desk(lib, "delete", f"/recipients/{unused['recipient_id']}")["message"] == "Removed"
        ill = _recipient(lib)
        _agree(lib, lib.ada, ill)
        r = lib.staff.delete(f"{lib.base}/recipients/{ill['recipient_id']}")
        assert r.status_code == 409 and "take it out of use instead" in _said(r)
        out = _desk(lib, "patch", f"/recipients/{ill['recipient_id']}", {"is_active": False})
        assert out["is_active"] is False

    def test_viewers_read_managers_change(self, lib):
        _recipient(lib)
        viewer = _member(lib, ["library.patrons.view"])
        assert viewer.get(f"{lib.base}/recipients").status_code == 200
        assert _post(viewer, f"{lib.base}/recipients", {"name": "X", "purpose": "Y"}).status_code == 403


class TestConsents:
    def test_given_withdrawn_and_given_again(self, lib):
        ill = _recipient(lib)
        url = f"/patrons/{lib.ada.patron_id}"
        given = _agree(lib, lib.ada, ill, how="form", note="Signed at registration")
        [row] = given["recipients"]
        consent = row["consent"]
        assert (consent["given_how"], consent["given_how_label"], consent["note"]) == (
            "form", "On a signed form", "Signed at registration")
        assert consent["given_by"] and consent["withdrawn_at"] is None
        again = _post(lib.staff, f"{lib.base}{url}/consents", {"recipient_id": ill["recipient_id"], "how": "desk"})
        assert again.status_code == 422 and _said(again) == "The patron has agreed to State ILL already."

        out = _desk(lib, "post", f"{url}/consents/{consent['consent_id']}/withdraw", {"how": "email"})
        assert out["recipients"][0]["consent"] is None
        [old] = out["history"]
        assert (old["withdrawn_how_label"], bool(old["withdrawn_at"]), bool(old["withdrawn_by"])) == (
            "By email", True, True)
        twice = _post(lib.staff, f"{lib.base}{url}/consents/{consent['consent_id']}/withdraw", {"how": "desk"})
        assert twice.status_code == 422

        out = _agree(lib, lib.ada, ill, how="telephone")
        assert out["recipients"][0]["consent"]["given_how"] == "telephone" and len(out["history"]) == 2

    def test_not_to_an_organization_out_of_use(self, lib):
        ill = _recipient(lib)
        _desk(lib, "patch", f"/recipients/{ill['recipient_id']}", {"is_active": False})
        r = _post(lib.staff, f"{lib.base}/patrons/{lib.ada.patron_id}/consents",
                  {"recipient_id": ill["recipient_id"], "how": "desk"})
        assert r.status_code == 422 and "Nothing goes to State ILL now" in _said(r)
        # Not offered either.
        assert _desk(lib, "get", f"/patrons/{lib.ada.patron_id}/sharing")["recipients"] == []

    def test_viewers_read_editors_record(self, lib):
        ill = _recipient(lib)
        viewer = _member(lib, ["library.patrons.view"])
        assert viewer.get(f"{lib.base}/patrons/{lib.ada.patron_id}/sharing").status_code == 200
        r = _post(viewer, f"{lib.base}/patrons/{lib.ada.patron_id}/consents",
                  {"recipient_id": ill["recipient_id"], "how": "desk"})
        assert r.status_code == 403


class TestSip2:
    def _run_by(self, lib, recipient):
        out = _desk(lib, "patch", f"/self-check/{lib.account.self_check_account_id}",
                    {"recipient_id": recipient["recipient_id"], "shares_contact": True})
        assert (out["recipient_id"], out["recipient_name"]) == (recipient["recipient_id"], recipient["name"])

    def test_without_consent_the_card_is_unknown_to_it(self, lib):
        ill = _recipient(lib)
        self._run_by(lib, ill)
        _signed_in(lib)
        info = _info(lib, "P-1", "0000")
        assert (info.get("BL"), info.get("CQ"), info.get("AE")) == ("N", "N", "")
        assert info.get("AF") == "This card isn't known here. Please ask at the desk."
        assert info.get("BE") is None
        # Its PIN isn't checked, so a wrong one doesn't count.
        lib.db.expire_all()
        assert lib.db.get(type(lib.ada), lib.ada.patron_id).pin_failures == 0
        out = _checkout(lib, "P-1", "G-1", "2468")
        assert out.fixed[0] == "0" and _log(lib)["total"] == 0
        # Blocking the card does nothing either.
        _send(lib, f"01Y{DATE}AOx|ALCard kept|AAP-1|")
        lib.db.expire_all()
        assert lib.db.get(type(lib.ada), lib.ada.patron_id).blocks == []

    def test_with_consent_told_and_logged(self, lib):
        ill = _recipient(lib)
        self._run_by(lib, ill)
        _agree(lib, lib.ada, ill)
        _signed_in(lib)
        info = _info(lib, "P-1", "2468")
        assert (info.get("AE"), info.get("BL"), info.get("BE")) == ("Ada Okafor", "Y", "ada@example.com")
        assert _checkout(lib, "P-1", "G-1", "2468").fixed[0] == "1"
        log = _log(lib)
        assert log["total"] == 2
        by_what = {e["what"]: e for e in log["items"]}
        first = by_what["Patron information, with address, email and telephone"]
        assert (first["channel"], first["recipient"], first["account"], first["patron"], first["card_number"],
                first["patrons"]) == ("sip2", "State ILL", "Front door", "Okafor, Ada", "P-1", 1)
        assert set(by_what) == {first["what"], "Check out"}
        # Another patron, unconsented, is still unknown to it.
        assert _info(lib, "P-3").get("BL") == "N"
        assert _log(lib)["total"] == 2

    def test_logged_by_the_day_once_for_each_kind(self, lib):
        """By the day, not the moment: a loan made at that moment would be
        found by it, and the patron with it, after the loan stops naming
        them (services/library_privacy.py)."""
        from zoneinfo import ZoneInfo

        from app.models import LibraryDisclosure
        from app.services import library_time
        from tests.test_library_self_check import _loan

        ill = _recipient(lib)
        self._run_by(lib, ill)
        _agree(lib, lib.ada, ill)
        _signed_in(lib)
        _info(lib, "P-1", "2468")
        _info(lib, "P-1", "2468")
        assert _checkout(lib, "P-1", "G-1", "2468").fixed[0] == "1"
        assert _checkout(lib, "P-1", "G-2", "2468").fixed[0] == "1"
        log = _log(lib)
        assert log["total"] == 2
        zone = ZoneInfo(library_time.zone_name(lib.db, lib.oid))
        today = library_time.today(lib.db, lib.oid)
        for entry in log["items"]:
            at = datetime.fromisoformat(entry["at"]).astimezone(zone)
            assert (at.date(), at.time().isoformat(), entry["on"]) == (today, "00:00:00", today.isoformat())
        rows = lib.db.query(LibraryDisclosure.at).all()
        lent = _loan(lib, lib.copies.g1).loaned_at
        assert all(at != lent for (at,) in rows)
        # Downloads keep their moment.
        lib.staff.get(f"{lib.base}/patrons/export")
        download = _log(lib, channel="export")["items"][0]
        assert download["on"] is None

    def test_withdrawn_or_out_of_use_it_is_unknown_again(self, lib):
        ill = _recipient(lib)
        self._run_by(lib, ill)
        consent = _agree(lib, lib.ada, ill)["recipients"][0]["consent"]
        _signed_in(lib)
        assert _info(lib, "P-1", "2468").get("BL") == "Y"
        _desk(lib, "post", f"/patrons/{lib.ada.patron_id}/consents/{consent['consent_id']}/withdraw", {"how": "desk"})
        assert _info(lib, "P-1", "2468").get("BL") == "N"
        _agree(lib, lib.ada, ill)
        assert _info(lib, "P-1", "2468").get("BL") == "Y"
        _desk(lib, "patch", f"/recipients/{ill['recipient_id']}", {"is_active": False})
        assert _info(lib, "P-1", "2468").get("BL") == "N"
        # Told twice, both today: logged once a day for each kind.
        assert _log(lib)["total"] == 1

    def test_the_librarys_own_machines_arent_logged(self, lib):
        _signed_in(lib)
        assert _info(lib, "P-1", "2468").get("BL") == "Y"
        assert _log(lib)["total"] == 0

    @pytest.mark.parametrize("body, said", [
        ({"recipient_id": "not-an-id"}, "isn't an organization this library gives patron data to"),
        ({"recipient_id": "00000000-0000-0000-0000-000000000000"}, "isn't an organization"),
    ])
    def test_an_account_names_one_of_the_librarys(self, lib, body, said):
        r = lib.staff.patch(f"{lib.base}/self-check/{lib.account.self_check_account_id}", data=json.dumps(body),
                            content_type="application/json")
        assert r.status_code == 422 and said in _said(r)

    def test_not_one_out_of_use_and_back_to_its_own(self, lib):
        ill = _recipient(lib)
        _desk(lib, "patch", f"/recipients/{ill['recipient_id']}", {"is_active": False})
        r = lib.staff.patch(f"{lib.base}/self-check/{lib.account.self_check_account_id}",
                            data=json.dumps({"recipient_id": ill["recipient_id"]}), content_type="application/json")
        assert r.status_code == 422 and "put it back in use first" in _said(r)
        _desk(lib, "patch", f"/recipients/{ill['recipient_id']}", {"is_active": True})
        self._run_by(lib, ill)
        out = _desk(lib, "patch", f"/self-check/{lib.account.self_check_account_id}", {"recipient_id": None})
        assert out["recipient_id"] is None and out["recipient_name"] is None


class TestDownloads:
    def _patrons_file(self, lib, **params):
        query = "&".join(f"{k}={v}" for k, v in params.items())
        r = lib.staff.get(f"{lib.base}/patrons/export?{query}")
        assert r.status_code == 200, r.get_json()
        return [row["Card number"] for row in csv.DictReader(io.StringIO(r.content.decode("utf-8-sig")))]

    def test_for_the_librarys_own_use_logged_once(self, lib):
        assert self._patrons_file(lib) == ["P-3", "P-2", "P-1"]
        [entry] = _log(lib)["items"]
        assert (entry["channel"], entry["recipient"], entry["patrons"], entry["what"], entry["patron"]) == (
            "export", None, 3, "Patrons file (CSV)", None)
        assert entry["by"]
        assert _log(lib, own_use="true")["total"] == 1

    def test_for_an_organization_only_who_consent_each_logged(self, lib):
        ill = _recipient(lib)
        _agree(lib, lib.ada, ill)
        _agree(lib, lib.cy, ill)
        assert self._patrons_file(lib, for_recipient=ill["recipient_id"]) == ["P-3", "P-1"]
        log = _log(lib, recipient_id=ill["recipient_id"])
        assert sorted(e["card_number"] for e in log["items"]) == ["P-1", "P-3"]
        assert {e["what"] for e in log["items"]} == {"Patrons file (CSV)"}
        sharing = _desk(lib, "get", f"/patrons/{lib.ada.patron_id}/sharing")
        assert sharing["disclosures_total"] == 1 and sharing["disclosures"][0]["recipient"] == "State ILL"
        assert _desk(lib, "get", f"/patrons/{lib.ben.patron_id}/sharing")["disclosures_total"] == 0

    def test_not_for_one_out_of_use_or_unknown(self, lib):
        ill = _recipient(lib)
        _desk(lib, "patch", f"/recipients/{ill['recipient_id']}", {"is_active": False})
        for value in (ill["recipient_id"], "00000000-0000-0000-0000-000000000000"):
            r = lib.staff.get(f"{lib.base}/patrons/export?for_recipient={value}")
            assert r.status_code == 422
        assert _log(lib)["total"] == 0

    def test_a_report_naming_patrons(self, lib):
        from app.models import LibraryLoan

        _signed_in(lib)
        _checkout(lib, "P-1", "G-1", "2468")
        lib.db.query(LibraryLoan).update({"due_at": datetime.now(timezone.utc) - timedelta(days=3),
                                          "loaned_at": datetime.now(timezone.utc) - timedelta(days=24)})
        lib.db.commit()
        assert lib.staff.get(f"{lib.base}/reports/overdue").status_code == 200
        assert _log(lib)["total"] == 0  # read on the screen
        assert lib.staff.get(f"{lib.base}/reports/overdue?format=csv").status_code == 200
        [entry] = _log(lib)["items"]
        assert (entry["what"], entry["patrons"], entry["recipient"]) == ("Report: Overdue loans (CSV)", 1, None)
        # A report naming no patrons isn't logged.
        assert lib.staff.get(f"{lib.base}/reports/collection-by-type?format=csv").status_code == 200
        assert _log(lib)["total"] == 1


class TestTheLog:
    def test_filtered_and_kept_when_the_patron_goes(self, lib):
        ill = _recipient(lib)
        _desk(lib, "patch", f"/self-check/{lib.account.self_check_account_id}", {"recipient_id": ill["recipient_id"]})
        _agree(lib, lib.ada, ill)
        _agree(lib, lib.ben, ill)
        _signed_in(lib)
        _info(lib, "P-1", "2468")
        _info(lib, "P-2", "1357")
        lib.staff.get(f"{lib.base}/patrons/export")
        assert _log(lib)["total"] == 3
        assert _log(lib, patron_id=lib.ada.patron_id)["total"] == 1
        assert _log(lib, channel="sip2")["total"] == 2 and _log(lib, channel="export")["total"] == 1
        today = date.today()
        assert _log(lib, start=today - timedelta(days=1), end=today + timedelta(days=1))["total"] == 3
        assert _log(lib, start=today + timedelta(days=2))["total"] == 0
        page = _log(lib, limit=2, offset=2)
        assert page["total"] == 3 and len(page["items"]) == 1

        _desk(lib, "delete", f"/patrons/{lib.ben.patron_id}")
        log = _log(lib, channel="sip2")
        assert log["total"] == 2 and sorted(e["patron"] or "" for e in log["items"]) == ["", "Okafor, Ada"]
        # The account gone, its entries keep whom they went to.
        _desk(lib, "delete", f"/self-check/{lib.account.self_check_account_id}")
        assert {(e["recipient"], e["account"]) for e in _log(lib, channel="sip2")["items"]} == {("State ILL", None)}

    def test_viewers_read_it(self, lib):
        viewer = _member(lib, ["library.patrons.view"])
        assert viewer.get(f"{lib.base}/disclosures").status_code == 200
        outsider = _member(lib, ["library.view"])
        assert outsider.get(f"{lib.base}/disclosures").status_code == 403
