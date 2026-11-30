"""A library copy's status and flags (services/library_items.py).

The status says where a copy is: staff set available, in processing,
missing and lost; circulation sets the rest and staff can't. Flags
(withdrawn, damaged, not for loan, restricted) hold whatever the status, each
with a date and a reason. A withdrawn copy is never available, whatever its
status says, anywhere availability is counted.
"""
import json
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import BIB_ITEM_CIRCULATION_STATUSES, BIB_ITEM_FLAGS, BIB_ITEM_STAFF_STATUSES, BibItem
from app.services import library_items
from app.services.library_items import ItemChangeRefused, apply_changes, public_status
from tests.conftest import enable_app

TODAY = date(2026, 11, 30)


def _item(**kw) -> BibItem:
    return BibItem(status=kw.pop("status", "available"), **kw)


class TestStatus:
    @pytest.mark.parametrize("status", BIB_ITEM_STAFF_STATUSES)
    def test_staff_set_their_own(self, status):
        item = _item(status="in_processing" if status == "available" else "available")
        apply_changes(item, {"status": status}, today=TODAY)
        assert item.status == status

    @pytest.mark.parametrize("status", BIB_ITEM_CIRCULATION_STATUSES)
    def test_circulation_ones_are_refused_and_say_why(self, status):
        item = _item()
        with pytest.raises(ItemChangeRefused, match="set by circulation"):
            apply_changes(item, {"status": status}, today=TODAY)
        assert item.status == "available"

    def test_sending_its_own_circulation_status_back_is_no_change(self):
        item = _item(status="checked_out")
        apply_changes(item, {"status": "checked_out", "barcode": "B9"}, today=TODAY)
        assert (item.status, item.barcode) == ("checked_out", "B9")

    @pytest.mark.parametrize("status", [None, "on_loan", "withdrawn", ""])
    def test_no_status_or_an_old_one_is_refused(self, status):
        with pytest.raises(ItemChangeRefused):
            apply_changes(_item(), {"status": status}, today=TODAY)

    def test_a_copy_left_in_a_circulation_status_can_be_put_right(self):
        """No loan or request holds a copy yet (circulation is not built), so
        one migrated as on loan can be marked back on the shelf."""
        item = _item(status="checked_out")
        apply_changes(item, {"status": "available"}, today=TODAY)
        assert item.status == "available"

    def test_every_status_has_labels(self):
        for status in BIB_ITEM_STAFF_STATUSES + BIB_ITEM_CIRCULATION_STATUSES:
            assert library_items.STATUS_LABELS[status] and library_items.PUBLIC_STATUS_LABELS[status]

    def test_its_date_moves_only_when_it_changes(self):
        item = _item()
        first = item.status_changed_at
        assert first is not None
        item.status_changed_at = then = datetime(2020, 1, 1, tzinfo=timezone.utc)
        item.status = "available"
        assert item.status_changed_at == then
        item.status = "missing"
        assert item.status_changed_at > then


class TestFlags:
    @pytest.mark.parametrize("flag", BIB_ITEM_FLAGS)
    def test_set_today_unless_dated(self, flag):
        item = _item()
        apply_changes(item, {flag: True, f"{flag}_reason": "Why"}, today=TODAY)
        assert (getattr(item, flag), getattr(item, f"{flag}_on"), getattr(item, f"{flag}_reason")) == (True, TODAY, "Why")

        dated = _item()
        apply_changes(dated, {flag: True, f"{flag}_on": date(1998, 3, 1)}, today=TODAY)
        assert getattr(dated, f"{flag}_on") == date(1998, 3, 1)

        unknown = _item()  # migrated without a date
        apply_changes(unknown, {flag: True, f"{flag}_on": None}, today=TODAY)
        assert getattr(unknown, flag) is True and getattr(unknown, f"{flag}_on") is None

    @pytest.mark.parametrize("flag", BIB_ITEM_FLAGS)
    def test_cleared_with_its_date_and_reason(self, flag):
        item = _item(**{flag: True, f"{flag}_on": date(2001, 1, 1), f"{flag}_reason": "Why"})
        apply_changes(item, {flag: False}, today=TODAY)
        assert (getattr(item, flag), getattr(item, f"{flag}_on"), getattr(item, f"{flag}_reason")) == (False, None, None)

    def test_setting_it_again_keeps_its_date(self):
        item = _item(withdrawn=True, withdrawn_on=date(2001, 1, 1))
        apply_changes(item, {"withdrawn": True, "withdrawn_reason": "Duplicate"}, today=TODAY)
        assert (item.withdrawn_on, item.withdrawn_reason) == (date(2001, 1, 1), "Duplicate")

    def test_a_reason_alone_needs_the_flag(self):
        item = _item()
        for change in ({"damaged_reason": "Water"}, {"damaged_on": TODAY}, {"damaged": False, "damaged_reason": "x"}):
            with pytest.raises(ItemChangeRefused, match="needs the copy marked damaged"):
                apply_changes(item, change, today=TODAY)
        assert item.damaged is None and item.damaged_reason is None
        flagged = _item(damaged=True)
        apply_changes(flagged, {"damaged_reason": "Water"}, today=TODAY)  # the flag is already set
        assert flagged.damaged_reason == "Water"

    def test_not_in_the_future(self):
        with pytest.raises(ItemChangeRefused, match="future"):
            apply_changes(_item(), {"withdrawn": True, "withdrawn_on": TODAY + timedelta(days=2)}, today=TODAY)
        apply_changes(_item(), {"withdrawn": True, "withdrawn_on": TODAY + timedelta(days=1)}, today=TODAY)

    def test_true_or_false(self):
        with pytest.raises(ItemChangeRefused, match="true or false"):
            apply_changes(_item(), {"restricted": None}, today=TODAY)

    def test_a_refused_change_changes_nothing(self):
        item = _item()
        with pytest.raises(ItemChangeRefused):
            apply_changes(item, {"barcode": "B1", "withdrawn": True, "status": "paged"}, today=TODAY)
        with pytest.raises(ItemChangeRefused):
            apply_changes(item, {"barcode": "B1", "status": "missing", "damaged_reason": "x"}, today=TODAY)
        assert (item.barcode, item.status, item.withdrawn) == (None, "available", None)


class TestAvailable:
    @pytest.mark.parametrize(("status", "withdrawn", "available"), [
        ("available", False, True),
        ("available", True, False),
        ("missing", False, False),
        ("checked_out", False, False),
    ])
    def test_on_the_shelf_and_in_the_collection(self, status, withdrawn, available):
        assert _item(status=status, withdrawn=withdrawn).is_available is available

    def test_other_flags_leave_it_available(self):
        assert _item(damaged=True, not_for_loan=True, restricted=True).is_available


class TestPublic:
    def test_labels_and_restrictions(self):
        shown = public_status(_item(status="paged", not_for_loan=True, restricted=True, damaged=True))
        assert shown == {
            "status": "paged", "status_label": "Being fetched",
            "restrictions": ["Library use only", "Restricted access"],
        }
        assert public_status(_item(damaged=True))["restrictions"] == []


# ============================================================================
# Through the API and the database
# ============================================================================

def _base(org):
    return f"/api/organizations/{org.organization_id}/library/records"


def _send(client, method, url, body):
    return getattr(client, method)(url, data=json.dumps(body), content_type="application/json")


@pytest.fixture
def items(auth_setup, db_session):
    client, org, _ = auth_setup
    enable_app(db_session, org.organization_id, "library")
    db_session.commit()
    rid = _send(client, "post", _base(org), {"title": "Statuses"}).get_json()["bib_record_id"]
    hid = _send(client, "post", f"{_base(org)}/{rid}/holdings", {}).get_json()["holding_id"]
    return SimpleNamespace(client=client, org=org, rid=rid, url=f"{_base(org)}/{rid}/holdings/{hid}/items")


class TestApi:
    def test_add_with_flags(self, items):
        r = _send(items.client, "post", items.url, {
            "barcode": "S1", "status": "in_processing",
            "not_for_loan": True, "not_for_loan_reason": "Reference",
            "damaged": True, "damaged_on": "2019-05-02",
        })
        assert r.status_code == 201, r.get_json()
        body = r.get_json()
        today = datetime.now(timezone.utc).date().isoformat()
        assert (body["status"], body["status_changed_at"] is not None) == ("in_processing", True)
        assert (body["not_for_loan"], body["not_for_loan_on"], body["not_for_loan_reason"]) == (True, today, "Reference")
        assert (body["damaged"], body["damaged_on"], body["damaged_reason"]) == (True, "2019-05-02", None)
        assert (body["withdrawn"], body["withdrawn_on"], body["withdrawn_reason"]) == (False, None, None)

    def test_circulation_statuses_are_refused_with_the_reason(self, items):
        r = _send(items.client, "post", items.url, {"status": "checked_out"})
        assert r.status_code == 422 and "set by circulation" in json.dumps(r.get_json())
        item = _send(items.client, "post", items.url, {}).get_json()
        r = _send(items.client, "patch", f"{items.url}/{item['item_id']}", {"status": "in_transit"})
        assert r.status_code == 422 and "set by circulation" in json.dumps(r.get_json())

    def test_withdraw_and_restore(self, items):
        item = _send(items.client, "post", items.url, {"barcode": "S2"}).get_json()
        url = f"{items.url}/{item['item_id']}"
        r = _send(items.client, "patch", url, {"withdrawn": True, "withdrawn_reason": "Duplicate copy"})
        assert r.status_code == 200, r.get_json()
        assert (r.get_json()["withdrawn"], r.get_json()["withdrawn_reason"]) == (True, "Duplicate copy")
        assert r.get_json()["status"] == "available"  # the status says where it was; the flag says it's gone
        r = _send(items.client, "patch", url, {"withdrawn": False})
        assert (r.get_json()["withdrawn"], r.get_json()["withdrawn_on"], r.get_json()["withdrawn_reason"]) == (
            False, None, None,
        )
        r = _send(items.client, "patch", url, {"withdrawn_reason": "No flag"})
        assert r.status_code == 422 and "needs the copy marked withdrawn" in json.dumps(r.get_json())
        assert _send(items.client, "patch", url, {"withdrawn_reason": "x" * 501, "withdrawn": True}).status_code == 422

    def test_status_date_moves_with_the_status_only(self, items, db_session):
        item = _send(items.client, "post", items.url, {}).get_json()
        url = f"{items.url}/{item['item_id']}"
        db_session.query(BibItem).filter(BibItem.item_id == item["item_id"]).update(
            {"status_changed_at": datetime(2020, 1, 1, tzinfo=timezone.utc)},
        )
        db_session.commit()
        r = _send(items.client, "patch", url, {"barcode": "S3", "status": "available", "restricted": True})
        assert r.get_json()["status_changed_at"].startswith("2020-01-01")
        r = _send(items.client, "patch", url, {"status": "missing"})
        assert not r.get_json()["status_changed_at"].startswith("2020")

    def test_a_migrated_circulation_status_can_be_put_right(self, items, db_session):
        item = _send(items.client, "post", items.url, {}).get_json()
        db_session.query(BibItem).filter(BibItem.item_id == item["item_id"]).update({"status": "checked_out"})
        db_session.commit()
        r = _send(items.client, "patch", f"{items.url}/{item['item_id']}", {"status": "available"})
        assert r.status_code == 200 and r.get_json()["status"] == "available"

    def test_staff_list_counts_no_withdrawn_copy_as_available(self, items, db_session, monkeypatch):
        from app.search.library import service as library_search

        def unavailable(*_a, **_k):
            raise library_search.LibrarySearchUnavailable()

        monkeypatch.setattr(library_search, "search", unavailable)
        _send(items.client, "post", items.url, {"barcode": "S4", "withdrawn": True})
        r = items.client.get(f"{_base(items.org)}?available=true")
        assert r.status_code == 200 and items.rid not in [i["bib_record_id"] for i in r.get_json()["items"]]
        _send(items.client, "post", items.url, {"barcode": "S5"})
        r = items.client.get(f"{_base(items.org)}?available=true")
        assert items.rid in [i["bib_record_id"] for i in r.get_json()["items"]]


class TestDatabase:
    @pytest.mark.parametrize("flag", BIB_ITEM_FLAGS)
    def test_a_date_or_reason_needs_the_flag(self, items, db_session, flag):
        item = _send(items.client, "post", items.url, {}).get_json()
        with pytest.raises(IntegrityError):
            db_session.query(BibItem).filter(BibItem.item_id == item["item_id"]).update({f"{flag}_reason": "x"})
            db_session.flush()
        db_session.rollback()

    def test_only_the_new_statuses(self, items, db_session):
        item = _send(items.client, "post", items.url, {}).get_json()
        with pytest.raises(IntegrityError):
            db_session.query(BibItem).filter(BibItem.item_id == item["item_id"]).update({"status": "on_loan"})
            db_session.flush()
        db_session.rollback()

    def test_search_counts_no_withdrawn_copy_as_available(self, items, db_session):
        from app.search.library.transformer import build_documents

        _send(items.client, "post", items.url, {"barcode": "S6", "withdrawn": True})
        _send(items.client, "post", items.url, {"barcode": "S7", "status": "lost"})
        (doc,) = build_documents(db_session, [items.rid])
        assert (doc["item_count"], doc["available_count"], doc["public_available_count"]) == (2, 0, 0)


def test_public_catalog_counts_no_withdrawn_copy(client, db_session):
    """The public catalog's copy count leaves withdrawn copies out, and its
    "available" filter doesn't find a record whose only shelf copy is
    withdrawn."""
    from app.models import BibHolding, BibRecord
    from tests.test_discover_library import _api, _seed

    s = _seed(db_session)
    oid = s.org.organization_id
    rec = BibRecord(organization_id=oid, title="Only a withdrawn copy")
    db_session.add(rec)
    db_session.flush()
    holding = BibHolding(organization_id=oid, bib_record_id=rec.bib_record_id)
    db_session.add(holding)
    db_session.flush()
    db_session.add(BibItem(organization_id=oid, holding_id=holding.holding_id, barcode=f"W-{uuid4().hex[:6]}",
                           status="available", withdrawn=True))
    db_session.commit()

    body = client.get(f"{_api(s.slug)}/search?q=withdrawn").get_json()
    assert [(i["title"], i["copies"], i["available"]) for i in body["items"]] == [("Only a withdrawn copy", 0, 0)]
    body = client.get(f"{_api(s.slug)}/search?available=true").get_json()
    assert [i["title"] for i in body["items"]] == ["A public book"]
    record = client.get(f"{_api(s.slug)}/records/{rec.bib_record_id}").get_json()
    assert record["holdings"] == [{
        "location": None, "call_number": None, "holdings_statement": None, "public_note": None, "items": [],
    }]
