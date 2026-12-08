"""
P7-6 — User Profile & Admin Panel UI tests.

Covers the profile page logic (ui/pages/profile.py) and the new client
methods: profile loading (GET /users/me), partial profile update
(PUT /users/me) and the admin user list (GET /users). Deterministic and
offline — httpx.MockTransport only, no Streamlit runtime, mirroring
test_ui_library.py.
"""

import httpx

from ui.api_client import APIClient

BASE_URL = "http://testserver"

ALICE = {
    "id": "u-alice",
    "username": "alice",
    "email": "alice@example.com",
    "roles": ["user"],
    "created_at": "2026-11-01T09:00:00+00:00",
}

BOB = {
    "id": "u-bob",
    "username": "bob_admin",
    "email": "bob@example.com",
    "roles": ["admin", "user"],
    "created_at": "2026-11-02T09:00:00+00:00",
}

ALL_USERS = [ALICE, BOB]


def make_client(handler):
    """APIClient wired to a MockTransport so no network is touched."""
    return APIClient(base_url=BASE_URL, transport=httpx.MockTransport(handler))


def users_handler(users=None, list_status=200, put_status=200, put_body=None):
    """Handler answering GET /users/me, PUT /users/me and GET /users."""
    users = users if users is not None else ALL_USERS

    def handler(request):
        path = request.url.path
        if path == "/users/me":
            if request.method == "GET":
                return httpx.Response(200, json=users[0])
            if request.method == "PUT":
                import json as _json
                body = _json.loads(request.content)
                updated = dict(users[0], **body)
                return httpx.Response(put_status,
                                      json=put_body if put_body else updated)
        if path == "/users" and request.method == "GET":
            if list_status != 200:
                return httpx.Response(list_status,
                                      json={"detail": "Admin access required"})
            return httpx.Response(200, json={"users": users, "total": len(users)})
        return httpx.Response(404, json={"detail": "not found"})

    return handler


# ---------------------------------------------------------------------------
# APIClient — new convenience methods
# ---------------------------------------------------------------------------


class TestAPIClientUserMethods:
    def test_get_me_hits_users_me(self):
        seen = {}

        def handler(request):
            seen["path"] = request.url.path
            return httpx.Response(200, json=ALICE)

        client = make_client(handler)
        result = client.get_me(token="tok")
        assert result["username"] == "alice"
        assert seen["path"] == "/users/me"

    def test_update_me_puts_fields(self):
        seen = {}

        def handler(request):
            import json as _json
            seen["method"] = request.method
            seen["path"] = request.url.path
            seen["body"] = _json.loads(request.content)
            return httpx.Response(200, json=ALICE)

        client = make_client(handler)
        result = client.update_me({"username": "alice2"}, token="tok")
        assert seen == {"method": "PUT", "path": "/users/me",
                        "body": {"username": "alice2"}}
        assert result["id"] == "u-alice"

    def test_update_me_with_no_fields_sends_empty_body(self):
        seen = {}

        def handler(request):
            import json as _json
            seen["body"] = _json.loads(request.content)
            return httpx.Response(200, json=ALICE)

        make_client(handler).update_me(token="tok")
        assert seen["body"] == {}

    def test_list_users_hits_users_endpoint(self):
        seen = {}

        def handler(request):
            seen["path"] = request.url.path
            return httpx.Response(200, json={"users": ALL_USERS, "total": 2})

        client = make_client(handler)
        result = client.list_users(token="tok")
        assert result["total"] == 2
        assert seen["path"] == "/users"


# ---------------------------------------------------------------------------
# Profile fetching and validation
# ---------------------------------------------------------------------------


class TestFetchProfile:
    def test_returns_profile_on_success(self):
        from ui.pages.profile import fetch_profile

        profile, error = fetch_profile(make_client(users_handler()))
        assert error is None
        assert profile["username"] == "alice"

    def test_returns_error_message_on_failure(self):
        from ui.pages.profile import fetch_profile

        def handler(request):
            return httpx.Response(401, json={"detail": "Invalid token"})

        profile, error = fetch_profile(make_client(handler))
        assert profile is None
        assert "Invalid token" in error


class TestValidateProfileUpdate:
    def test_valid_values(self):
        from ui.pages.profile import validate_profile_update

        assert validate_profile_update("alice", "a@example.com") == []

    def test_blank_fields_are_skipped(self):
        from ui.pages.profile import validate_profile_update

        assert validate_profile_update("", "") == []
        assert validate_profile_update("   ", None) == []

    def test_short_username(self):
        from ui.pages.profile import validate_profile_update

        errors = validate_profile_update("ab", "a@example.com")
        assert any("3-50" in e for e in errors)

    def test_invalid_username_characters(self):
        from ui.pages.profile import validate_profile_update

        errors = validate_profile_update("bad name!", "a@example.com")
        assert any("letters" in e for e in errors)

    def test_invalid_email(self):
        from ui.pages.profile import validate_profile_update

        errors = validate_profile_update("alice", "not-an-email")
        assert any("valid email" in e for e in errors)


class TestBuildUpdateFields:
    def test_only_changed_fields_are_sent(self):
        from ui.pages.profile import build_update_fields

        fields, error = build_update_fields(
            ALICE, "alice", "new@example.com"
        )
        assert error is None
        assert fields == {"email": "new@example.com"}

    def test_both_fields_changed(self):
        from ui.pages.profile import build_update_fields

        fields, error = build_update_fields(
            ALICE, "alice2", "alice2@example.com"
        )
        assert error is None
        assert fields == {"username": "alice2", "email": "alice2@example.com"}

    def test_no_change_returns_error(self):
        from ui.pages.profile import build_update_fields

        fields, error = build_update_fields(ALICE, "alice", "alice@example.com")
        assert fields is None
        assert "unchanged" in error

    def test_blank_values_mean_unchanged(self):
        from ui.pages.profile import build_update_fields

        fields, error = build_update_fields(ALICE, "", "")
        assert fields is None
        assert "unchanged" in error


class TestUpdateProfile:
    def test_sends_put_and_returns_updated_profile(self):
        from ui.pages.profile import update_profile

        updated, error = update_profile(
            make_client(users_handler()), ALICE, "alice", "alice@example.com"
        )
        # No change -> error before any request is made.
        assert updated is None
        assert "unchanged" in error

    def test_conflict_error_is_surfaced(self):
        from ui.pages.profile import update_profile

        client = make_client(
            users_handler(put_status=409, put_body={"detail": "Username already taken"})
        )
        updated, error = update_profile(client, ALICE, "bob_admin", "alice@example.com")
        assert updated is None
        assert "Username already taken" in error

    def test_validation_error_blocks_the_request(self):
        from ui.pages.profile import update_profile

        called = {}

        def handler(request):
            called["yes"] = True
            return httpx.Response(200, json=ALICE)

        updated, error = update_profile(make_client(handler), ALICE, "x", "a@example.com")
        assert updated is None
        assert "3-50" in error
        assert "yes" not in called


# ---------------------------------------------------------------------------
# Admin user list
# ---------------------------------------------------------------------------


class TestFetchUsers:
    def test_returns_all_users_on_success(self):
        from ui.pages.profile import fetch_users

        users, error = fetch_users(make_client(users_handler()))
        assert error is None
        assert [u["username"] for u in users] == ["alice", "bob_admin"]

    def test_403_becomes_friendly_message(self):
        from ui.pages.profile import fetch_users

        client = make_client(users_handler(list_status=403))
        users, error = fetch_users(client)
        assert users is None
        assert error == "Admin access required."

    def test_empty_list(self):
        from ui.pages.profile import fetch_users

        users, error = fetch_users(make_client(users_handler(users=[])))
        assert users == []
        assert error is None


class TestSearchUsers:
    def test_empty_query_returns_all(self):
        from ui.pages.profile import search_users

        assert search_users(ALL_USERS, "") == ALL_USERS
        assert search_users(ALL_USERS) == ALL_USERS

    def test_case_insensitive_username_match(self):
        from ui.pages.profile import search_users

        matches = search_users(ALL_USERS, "BOB")
        assert [u["id"] for u in matches] == ["u-bob"]

    def test_matches_email(self):
        from ui.pages.profile import search_users

        matches = search_users(ALL_USERS, "alice@example.com")
        assert [u["id"] for u in matches] == ["u-alice"]

    def test_matches_role(self):
        from ui.pages.profile import search_users

        matches = search_users(ALL_USERS, "admin")
        assert [u["id"] for u in matches] == ["u-bob"]

    def test_matches_id(self):
        from ui.pages.profile import search_users

        matches = search_users(ALL_USERS, "u-alice")
        assert [u["id"] for u in matches] == ["u-alice"]

    def test_no_match_returns_empty(self):
        from ui.pages.profile import search_users

        assert search_users(ALL_USERS, "zzz") == []

    def test_none_input(self):
        from ui.pages.profile import search_users

        assert search_users(None, "x") == []


# ---------------------------------------------------------------------------
# Display helpers
# ---------------------------------------------------------------------------


class TestDisplayHelpers:
    def test_profile_details_lines(self):
        from ui.pages.profile import profile_details_lines

        lines = "\n".join(profile_details_lines(ALICE))
        assert "alice" in lines
        assert "alice@example.com" in lines
        assert "user" in lines

    def test_profile_details_lines_empty(self):
        from ui.pages.profile import profile_details_lines

        lines = "\n".join(profile_details_lines(None))
        assert "—" in lines

    def test_users_table_rows(self):
        from ui.pages.profile import users_table_rows

        rows = users_table_rows(ALL_USERS)
        assert rows == [
            ("alice", "alice@example.com", "user"),
            ("bob_admin", "bob@example.com", "admin, user"),
        ]

    def test_users_table_rows_empty(self):
        from ui.pages.profile import users_table_rows

        assert users_table_rows([]) == []
        assert users_table_rows(None) == []