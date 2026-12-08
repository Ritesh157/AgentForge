"""
AgentForge — User Profile & Admin Panel UI (P7-6)

View/edit the signed-in user's profile (GET/PUT /users/me) and, for admins,
a user-management panel listing all registered users (GET /users).

Pure helpers (dicts/lists in, dicts/lists out — no Streamlit) plus thin
Streamlit render functions, mirroring ui/pages/library.py and
ui/pages/management.py.

Hard rules:
- REST only: profiles are read through GET /users/me and updated through
  PUT /users/me; the admin list comes from GET /users. The UI never
  touches the DB directly.
- The API only supports updating username and email — the page never
  edits roles or passwords (no such endpoint exists).
"""

import re

# Mirrors ui/pages/auth.py so validation messages stay consistent.
EMAIL_RE = re.compile(r"^[\w.+-]+@[\w-]+\.[\w.-]+$")
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_-]+$")


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def fetch_profile(client):
    """Load the signed-in user's profile via GET /users/me.

    Returns (profile, None) on success or (None, error message) on failure.
    """
    try:
        return client.get_me(), None
    except Exception as exc:  # APIError and friends
        return None, str(exc)


def validate_profile_update(username, email):
    """Client-side validation mirroring the backend schema (partial update).

    Blank fields mean "leave unchanged" and are skipped. Returns a list of
    human-readable errors; an empty list means valid.
    """
    errors = []
    username = (username or "").strip()
    email = (email or "").strip()

    if username:
        if not 3 <= len(username) <= 50:
            errors.append("Username must be 3-50 characters.")
        elif not USERNAME_RE.match(username):
            errors.append(
                "Username may only contain letters, numbers, underscores "
                "and hyphens."
            )

    if email and not EMAIL_RE.match(email):
        errors.append("Enter a valid email address.")

    return errors


def build_update_fields(current, username, email):
    """PUT body: only the fields that actually changed.

    Returns (fields, None) or (None, error) when nothing was changed.
    *current* is the profile dict from GET /users/me.
    """
    new_username = (username or "").strip()
    new_email = (email or "").strip()
    fields = {}
    if new_username and new_username != (current or {}).get("username"):
        fields["username"] = new_username
    if new_email and new_email != (current or {}).get("email"):
        fields["email"] = new_email
    if not fields:
        return None, "Nothing to update — the values are unchanged."
    return fields, None


def update_profile(client, current, username, email):
    """Validate then PUT /users/me.

    Returns (updated_profile, None) on success or (None, error) on
    validation or API failure (e.g. 409 username/email already taken).
    """
    errors = validate_profile_update(username, email)
    if errors:
        return None, " ".join(errors)
    fields, error = build_update_fields(current, username, email)
    if fields is None:
        return None, error
    try:
        return client.update_me(fields), None
    except Exception as exc:  # APIError (409 conflict, 401, ...)
        return None, str(exc)


def fetch_users(client):
    """GET /users — all users (admin only).

    Returns (users, None) on success or (None, error message) on failure.
    A 403 from the API is surfaced as a friendly message.
    """
    try:
        payload = client.list_users()
    except Exception as exc:
        message = str(exc)
        if getattr(exc, "status_code", None) == 403:
            return None, "Admin access required."
        return None, message
    users = payload.get("users", []) if isinstance(payload, dict) else []
    return users, None


def search_users(users, query=None):
    """Case-insensitive filter on username, email, id and roles.

    An empty/None *query* returns all users unchanged.
    """
    users = list(users or [])
    query = (query or "").strip().lower()
    if not query:
        return users
    matches = []
    for user in users:
        roles = " ".join(user.get("roles") or [])
        haystack = " ".join(
            str(user.get(field) or "") for field in ("username", "email", "id")
        ) + " " + roles
        if query in haystack.lower():
            matches.append(user)
    return matches


def profile_details_lines(profile):
    """Flat markdown lines summarising one profile (pure — easy to test)."""
    profile = profile or {}
    roles = ", ".join(profile.get("roles") or []) or "—"
    return [
        f"- **Username:** {profile.get('username', '')}",
        f"- **Email:** {profile.get('email', '')}",
        f"- **Roles:** {roles}",
        f"- **ID:** `{profile.get('id', '')}`",
        f"- **Member since:** {profile.get('created_at') or '—'}",
    ]


def users_table_rows(users):
    """Rows for the admin users table: (username, email, roles)."""
    return [
        (user.get("username", ""),
         user.get("email", ""),
         ", ".join(user.get("roles") or []) or "—")
        for user in users or []
    ]


# ---------------------------------------------------------------------------
# Streamlit rendering
# ---------------------------------------------------------------------------


def render_profile_page(state, client):
    """Render the profile page: current details plus an edit form.

    Returns True when an update succeeded (the caller may rerun).
    """
    import streamlit as st

    st.header("Profile")
    st.caption("Your account details. Only username and email can be edited.")

    profile, error = fetch_profile(client)
    if error:
        st.error(f"Could not load your profile: {error}")
        return False
    if profile is None:
        profile = state.get("user") or {}

    st.markdown("\n".join(profile_details_lines(profile)))

    return _render_edit_form(state, client, profile)


def _render_edit_form(state, client, profile):
    """Edit form: PUT /users/me, then refresh session state.

    Returns True when the update succeeded.
    """
    import streamlit as st

    with st.form("profile_edit_form"):
        username = st.text_input("Username", value=profile.get("username", ""))
        email = st.text_input("Email", value=profile.get("email", ""))
        submit = st.form_submit_button("Save changes")

    if not submit:
        return False

    updated, error = update_profile(client, profile, username, email)
    if updated is None:
        st.error(f"Update failed: {error}")
        return False

    state["user"] = updated
    st.success("Profile updated.")
    return True


def render_admin_page(state, client):
    """Render the admin user-management panel (GET /users).

    Read-only for now: the backend exposes no user edit/delete endpoints.
    """
    import streamlit as st

    st.header("User Management")
    st.caption("All registered users. Roles are managed at registration "
               "and cannot be changed here.")

    users, error = fetch_users(client)
    if error:
        st.error(f"Could not load users: {error}")
        return
    if not users:
        st.info("No registered users found.")
        return

    query = st.text_input("Search", placeholder="username, email, id or role…",
                          key="admin_users_search")
    matches = search_users(users, query)
    st.caption(f"{len(matches)} of {len(users)} users")
    if not matches:
        st.info("No users match your search.")
        return

    st.dataframe(
        users_table_rows(matches),
        use_container_width=True,
        hide_index=True,
        column_config={
            "username": "Username",
            "email": "Email",
            "roles": "Roles",
        },
    )