"""
AgentForge — Streamlit Session State Helpers

Session state lives only in the browser session (st.session_state at runtime).
The helpers accept any mapping so they are testable without Streamlit.

Hard rule: the UI never touches the database directly — this module only
stores what the REST API returns.
"""

DEFAULTS = {
    "token": None,   # JWT access token from POST /auth/login
    "user": None,    # profile dict from GET /users/me
    "page": "Home",  # currently selected navigation page
}


def init_session_state(state):
    """Set defaults for missing keys; keep existing values. Returns *state*."""
    for key, value in DEFAULTS.items():
        state.setdefault(key, value)
    return state


def login(state, token, user):
    """Store the JWT and profile after a successful login."""
    state["token"] = token
    state["user"] = user


def logout(state):
    """Clear auth state and return to Home."""
    state["token"] = None
    state["user"] = None
    state["page"] = "Home"


def is_authenticated(state):
    return bool(state.get("token"))


def has_role(state, role):
    """True if the logged-in user carries *role* (e.g. 'admin', 'user')."""
    user = state.get("user") or {}
    roles = user.get("roles") or []
    return role in roles


def get_client(state):
    """Build an APIClient for this session, pre-loaded with the stored token.

    Imported lazily so unit tests of the pure state helpers stay light.
    """
    from ui.api_client import APIClient

    client = APIClient()
    token = state.get("token")
    if token:
        client.set_token(token)
    return client