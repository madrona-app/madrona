"""The list of server addresses that the app's calls are checked against is current.

`frontend/src/test/server/serverCalls.test.ts` reads that list, so that a
button calling an address the server does not have fails a test. The check is
only as good as the list.
"""

from scripts.dump_api_routes import LIST, REPLIES, lines, reply_lines


def test_the_list_matches_the_server():
    listed = LIST.read_text().splitlines()
    current = lines()
    missing = sorted(set(current) - set(listed))
    gone = sorted(set(listed) - set(current))
    assert listed == current, (
        "frontend/src/test/server/api-routes.txt is out of date. "
        "Run: cd backend && python scripts/dump_api_routes.py\n"
        f"not listed: {missing[:10]}\nno longer answered: {gone[:10]}"
    )


def test_the_replies_match_the_server():
    listed = REPLIES.read_text().splitlines()
    current = reply_lines()
    changed = sorted(set(current) ^ set(listed))
    assert listed == current, (
        "frontend/src/test/server/api-replies.txt is out of date. "
        "Run: cd backend && python scripts/dump_api_routes.py\n"
        f"changed: {[line[:120] for line in changed[:10]]}"
    )


def test_the_list_says_which_requests_need_the_token():
    listed = LIST.read_text().splitlines()
    assert "POST /api/organizations/{org_id}/media/{media_id}/consent token" in listed
    # Signing in happens before there is a token to send.
    assert "POST /api/auth/login" in listed
    assert not [line for line in listed if line.startswith("GET ") and line.endswith(" token")]
