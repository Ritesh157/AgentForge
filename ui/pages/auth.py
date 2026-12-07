"""
AgentForge — Login / Register Page Logic (P7-2)

Pure helpers (state dict + API client in, no Streamlit) plus thin
Streamlit render functions. Mirrors the backend rules from
app/schemas/auth.py so users see validation errors before a round trip.

Hard rules:
- REST only: this module talks to the FastAPI backend via ui/api_client.
- Never stores the password; only the JWT and profile go into session state.
"""

import re

from ..session import init_session_state, login, logout

EMAIL_RE = re.compile(r"^[\w.+-]+@[\w-]+\.[\w.-]+$")
USERNAME_RE = re.compile(r"^[a-zA-Z0-9_-]+$")


# ---------------------------------------------------------------------------
# Client-side validation (mirrors the backend schemas)
# ---------------------------------------------------------------------------


def validate_login(username, password):
    """Return a list of human-readable errors; empty list means valid."""
    errors = []
    if not (username or "").strip():
        errors.append("Username is required.")
    if not (password or "").strip():
        errors.append("Password is required.")
    return errors


def validate_register(username, email, password):
    """Return a list of human-readable errors; empty list means valid."""
    errors = []
    username = (username or "").strip()
    email = (email or "").strip()
    password = password or ""

    if not username:
        errors.append("Username is required.")
    elif not 3 <= len(username) <= 50:
        errors.append("Username must be 3-50 characters.")
    elif not USERNAME_RE.match(username):
        errors.append(
            "Username may only contain letters, numbers, underscores and hyphens."
        )

    if not email:
        errors.append("Email is required.")
    elif not EMAIL_RE.match(email):
        errors.append("Enter a valid email address.")

    if not password:
        errors.append("Password is required.")
    elif len(password) < 8:
        errors.append("Password must be at least 8 characters.")

    return errors


# ---------------------------------------------------------------------------
# Auth flows (pure — take state and an API client)
# ---------------------------------------------------------------------------


def login_user(state, client, username, password):
    """Authenticate via POST /auth/login, then load the profile.

    Returns (True, profile) on success or (False, error message) on failure.
    Session state is only touched after both calls succeed.
    """
    errors = validate_login(username, password)
    if errors:
        return False, " ".join(errors)

    try:
        tokens = client.login(username, password)
        profile = client.get_me(token=tokens["access_token"])
    except Exception as exc:  # APIError and friends
        return False, str(exc)

    init_session_state(state)
    login(state, tokens["access_token"], profile)
    return True, profile


def register_user(state, client, username, email, password):
    """Create an account via POST /auth/register, then auto-login.

    Returns (True, profile) on success. On validation failure returns
    (False, list-of-error-strings); on API failure (False, error message).
    """
    errors = validate_register(username, email, password)
    if errors:
        return False, errors

    try:
        client.register(username, email, password)
    except Exception as exc:  # APIError (e.g. 409 duplicate)
        return False, str(exc)

    return login_user(state, client, username, password)


def logout_user(state):
    """Clear the session and return to Home."""
    logout(state)


# ---------------------------------------------------------------------------
# Streamlit rendering
# ---------------------------------------------------------------------------


def render_login_page(state, client):
    """Render the login form; returns True if this run just logged in."""
    import streamlit as st

    st.header("Login")
    with st.form("login_form"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        submit = st.form_submit_button("Sign in")

    if submit:
        ok, result = login_user(state, client, username, password)
        if ok:
            st.success(f"Welcome back, {result['username']}!")
            return True
        st.error(result)
    return False


def render_register_page(state, client):
    """Render the register form; returns True on successful auto-login."""
    import streamlit as st

    st.header("Register")
    with st.form("register_form"):
        username = st.text_input("Username")
        email = st.text_input("Email")
        password = st.text_input("Password", type="password")
        confirm = st.text_input("Confirm password", type="password")
        submit = st.form_submit_button("Create account")

    if submit:
        if password != confirm:
            st.error("Passwords do not match.")
            return False
        ok, result = register_user(state, client, username, email, password)
        if ok:
            st.success(f"Account created — welcome, {result['username']}!")
            return True
        if isinstance(result, list):  # client-side validation errors
            for error in result:
                st.error(error)
        else:
            st.error(result)
    return False