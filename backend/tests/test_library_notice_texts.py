# ruff: noqa: F811
"""The words of a library's notices (services/library_notice_texts.py,
routers/library_notice_texts.py, and where they are used:
services/library_notices.py, services/library_notice_letters.py).

Invariants under test:
  * every kind of notice, and each overdue stage, has Madrona's words until
    the library words it; the list says which are the library's own;
  * the library's subject, opening and closing go in the email and the
    printed letter; the greeting, the copies, their days and the account
    link stay;
  * placeholders: {library} anywhere, {name} in the opening and closing
    only; any other word in braces, a subject of more than one line or
    none, are refused, so nothing broken reaches a patron;
  * words the same as Madrona's are kept as Madrona's; null puts them back;
  * an email about overdue loans is in the words of its latest stage;
  * a preview saves and sends nothing;
  * seeing takes library.view, wording org.manage_settings or
    library.manage; each library's words are its own.
"""
from __future__ import annotations

import json
from datetime import timedelta

import pypdfium2 as pdfium

from tests.conftest import AuthenticatedClient
from tests.test_api_library import TestPermissions as _Permissions

# The notices tests' library: Ada and Cy have email addresses, Ben has none
# (the lib fixture, which every test here takes, hence F811 throughout).
from tests.test_library_notices import (  # noqa: F401
    _at,
    _emails,
    _lend,
    _loan,
    _notices,
    _send,
    _today,
    email_on,
    lib,
)

_TEXTS = "/notice-texts"


def _call(lib, method, path, body=None, status=200, client=None):
    client = client or lib.client
    url = f"{lib.base}{path}"
    r = (client.get(url) if method == "get"
         else getattr(client, method)(url, data=json.dumps(body or {}), content_type="application/json"))
    assert r.status_code == status, (r.status_code, r.get_json())
    return r.get_json()


def _said(r) -> str:
    body = r.get_json()
    detail = body.get("detail") or body.get("error", {}).get("message", "")
    return detail if isinstance(detail, str) else json.dumps(detail)


def _word(lib, kind, stage, **words):
    return _call(lib, "put", f"{_TEXTS}/{kind}/{stage}", words)


def _overdue(lib, patron, copy, days_late=1):
    today = _today(lib)
    loan = _lend(lib, copy, patron)
    due_day = today - timedelta(days=days_late)
    _loan(lib, loan, due=_at(due_day, 23, 59), lent=_at(due_day - timedelta(days=21), 11))
    return today


def _member(lib, keys):
    token, _ = _Permissions()._member(lib.db, lib.org, keys)
    return AuthenticatedClient(lib.client._client, token)


class TestTheList:
    def test_madronas_words_until_the_library_words_them(self, lib):
        got = _call(lib, "get", _TEXTS)
        assert [(i["kind"], i["stage"], i["label"]) for i in got["items"]] == [
            ("hold_ready", 0, "Ready to collect"), ("due_soon", 0, "Due soon"),
            ("overdue", 1, "Overdue: first notice"), ("overdue", 2, "Overdue: second notice"),
            ("overdue", 3, "Overdue: third notice"), ("lost", 0, "Counted as lost"),
        ]
        assert not any(i["own"] for i in got["items"])
        first = got["items"][0]
        assert first["subject"] == first["standard"]["subject"] == "Ready for you at {library}"
        assert set(got["placeholders"]) == {"library", "name"}


class TestInTheEmail:
    def test_the_librarys_words_around_the_facts(self, lib):
        saved = _word(lib, "overdue", 1, subject="A reminder from {library}",
                      opening="Hello again {name}, these are a little late:",
                      closing="Thank you,\nThe circulation desk")
        assert saved["own"] and saved["opening"] == "Hello again {name}, these are a little late:"
        today = _overdue(lib, lib.ada, lib.copies.g1)
        assert _send(lib, _at(today, 10)).sent == 1
        email = _emails(lib)[-1]
        assert email["subject"] == "A reminder from Test Organization"
        text = email["text"]
        for words in ("Dear Ada Okafor,", "Hello again Ada Okafor, these are a little late:", "Field guide",
                      "(was due ", "Thank you,\nThe circulation desk", "Open Tuesday to Saturday"):
            assert words in text, words
        assert text.index("Field guide") < text.index("Thank you,") < text.index("Open Tuesday")
        assert "These were due back" not in text
        assert "Hello again Ada Okafor" in email["html"] and "The circulation desk" in email["html"]

    def test_quoted_not_run(self, lib):
        _word(lib, "overdue", 1, opening="<script>alert(1)</script> & {name}")
        today = _overdue(lib, lib.ada, lib.copies.g1)
        _send(lib, _at(today, 10))
        html = _emails(lib)[-1]["html"]
        assert "<script>" not in html and "&lt;script&gt;alert(1)&lt;/script&gt; &amp; Ada Okafor" in html

    def test_no_opening_when_the_library_wants_none(self, lib):
        _word(lib, "overdue", 1, opening="")
        today = _overdue(lib, lib.ada, lib.copies.g1)
        _send(lib, _at(today, 10))
        text = _emails(lib)[-1]["text"]
        assert text.startswith("Dear Ada Okafor,\n\n- Field guide")

    def test_the_latest_stage_words_an_overdue_email(self, lib):
        _word(lib, "overdue", 1, subject="First reminder from {library}")
        _word(lib, "overdue", 2, subject="Second reminder from {library}")
        today = _overdue(lib, lib.ada, lib.copies.g1, days_late=20)
        assert _send(lib, _at(today, 10)).sent == 1
        assert [n.stage for n in _notices(lib, kind="overdue")] == [2]
        assert _emails(lib)[-1]["subject"] == "Second reminder from Test Organization"

    def test_other_kinds_keep_madronas(self, lib):
        _word(lib, "due_soon", 0, subject="Coming due at {library}")
        today = _overdue(lib, lib.ada, lib.copies.g1)
        _send(lib, _at(today, 10))
        assert _emails(lib)[-1]["subject"] == "Overdue at Test Organization"


class TestInTheLetter:
    def test_a_letter_says_what_the_email_would(self, lib):
        _word(lib, "overdue", 1, subject="A reminder from {library}", closing="With thanks, the desk")
        today = _overdue(lib, lib.ben, lib.copies.g1)  # Ben has no email: a letter
        _send(lib, _at(today, 10))
        assert [n.status for n in _notices(lib, kind="overdue")] == ["no_address"]
        r = lib.client.post(f"{lib.base}/notices/letters", data=json.dumps({}), content_type="application/json")
        assert r.status_code == 200
        [page] = [p.get_textpage().get_text_range() for p in pdfium.PdfDocument(r.content)]
        assert "A reminder from Test Organization" in page and "With thanks, the desk" in page
        assert "Field guide" in page


class TestSaving:
    def test_the_same_as_madronas_is_madronas_and_null_puts_it_back(self, lib):
        from app.models import LibraryNoticeText

        standard = _call(lib, "get", _TEXTS)["items"][1]["standard"]
        same = _word(lib, "due_soon", 0, **standard)
        assert not same["own"]
        assert lib.db.query(LibraryNoticeText).count() == 0
        own = _word(lib, "due_soon", 0, subject="Due soon at {library}", opening=standard["opening"])
        assert own["own"] and own["subject"] == "Due soon at {library}"
        [row] = lib.db.query(LibraryNoticeText).all()
        assert (row.subject, row.opening, row.closing, row.updated_by is not None) == (
            "Due soon at {library}", None, None, True)
        back = _word(lib, "due_soon", 0, subject=None, opening=None, closing=None)
        assert not back["own"] and back["subject"] == standard["subject"]
        lib.db.expire_all()
        assert lib.db.query(LibraryNoticeText).count() == 0

    def test_words_that_would_reach_a_patron_broken_are_refused(self, lib):
        url = f"{lib.base}{_TEXTS}/overdue/1"
        cases = [
            ({"opening": "Dear {nmae},"}, "The opening has {nmae}, which isn't filled in. It can use {library} and {name}."),
            ({"subject": "Hello {name}"}, "The subject can't name the patron: it shows on a phone's locked screen."),
            ({"subject": "Two\nlines"}, "The subject is one line."),
            ({"subject": "  "}, "Give the subject, or use the standard one."),
            ({"closing": "{library} {when}"}, "The closing has {when}, which isn't filled in. It can use {library} and {name}."),
        ]
        for body, said in cases:
            r = lib.client.put(url, data=json.dumps(body), content_type="application/json")
            assert r.status_code == 422 and _said(r) == said, (body, r.get_json())
        r = lib.client.put(url, data=json.dumps({"subject": "x" * 201}), content_type="application/json")
        assert r.status_code == 422

    def test_only_the_notices_there_are(self, lib):
        for path in ("/hold_ready/1", "/overdue/0", "/overdue/4", "/fines/0"):
            r = lib.client.put(f"{lib.base}{_TEXTS}{path}", data=json.dumps({}), content_type="application/json")
            assert r.status_code in (404, 422), path


class TestPreview:
    def test_as_it_would_be_sent_nothing_saved_or_sent(self, lib):
        from app.models import LibraryNoticeText

        got = _call(lib, "post", f"{_TEXTS}/hold_ready/0/preview",
                    {"subject": "Waiting for you at {library}", "opening": "Good news, {name}:", "closing": None})
        assert got["subject"] == "Waiting for you at Test Organization"
        assert "Dear Jane Smith," in got["text"] and "Good news, Jane Smith:" in got["text"]
        assert "Field guide to the birds, copy 31234000123456 (collect by " in got["text"]
        assert "Open Tuesday to Saturday" in got["text"] and "<html" in got["html"]
        assert lib.db.query(LibraryNoticeText).count() == 0
        assert lib.mail.send_email.call_count == 0
        r = lib.client.post(f"{lib.base}{_TEXTS}/hold_ready/0/preview", data=json.dumps({"opening": "{oops}"}),
                            content_type="application/json")
        assert r.status_code == 422


class TestWhoAndWhose:
    def test_viewers_see_managers_word(self, lib):
        viewer = _member(lib, ["library.view"])
        assert viewer.get(f"{lib.base}{_TEXTS}").status_code == 200
        r = viewer.put(f"{lib.base}{_TEXTS}/overdue/1", data=json.dumps({"subject": "x"}),
                       content_type="application/json")
        assert r.status_code == 403
        r = viewer.post(f"{lib.base}{_TEXTS}/overdue/1/preview", data=json.dumps({}), content_type="application/json")
        assert r.status_code == 403
        manager = _member(lib, ["library.view", "library.manage"])
        r = manager.put(f"{lib.base}{_TEXTS}/overdue/1", data=json.dumps({"subject": "From {library}"}),
                        content_type="application/json")
        assert r.status_code == 200
        outsider = _member(lib, ["collections.view"])
        assert outsider.get(f"{lib.base}{_TEXTS}").status_code == 403

    def test_each_librarys_own(self, lib):
        from app.models import LibraryNoticeText, Organization

        other = Organization(name="Other", slug="other-org-words", status="active", is_demo=False)
        lib.db.add(other)
        lib.db.flush()
        lib.db.add(LibraryNoticeText(organization_id=other.organization_id, kind="overdue", stage=1,
                                     subject="Theirs at {library}"))
        lib.db.commit()
        got = _call(lib, "get", _TEXTS)
        assert not any(i["own"] for i in got["items"])
        today = _overdue(lib, lib.ada, lib.copies.g1)
        _send(lib, _at(today, 10))
        assert _emails(lib)[-1]["subject"] == "Overdue at Test Organization"
