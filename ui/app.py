"""
AgentForge — Streamlit UI Entry Point (P7-1..P7-5)

Run with:
    streamlit run ui/app.py

Hard rules:
- Talks to the FastAPI backend over REST only (ui/api_client.py) —
  never touches the DB or CrewAI directly.
- Session state (token, user, page) lives in st.session_state via ui/session.py.
- Navigation and role filtering live in ui/navigation.py; login / register
  live in ui/pages/auth.py (P7-2); the Agent Builder wizard lives in
  ui/pages/builder.py (P7-3); the Agent Library lives in
  ui/pages/library.py (P7-4); Agent Management lives in
  ui/pages/management.py (P7-5). P7-6 adds the remaining pages.
"""

import sys
from pathlib import Path

import streamlit as st

# `streamlit run ui/app.py` puts ui/ on sys.path, not the project root —
# add it so the `ui` package imports work both locally and in Docker.
_ROOT = str(Path(__file__).resolve().parent.parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from ui.navigation import render_navigation
from ui.pages.auth import render_login_page, render_register_page
from ui.pages.builder import render_builder_page
from ui.pages.library import render_library_page
from ui.pages.management import render_management_page
from ui.session import get_client, init_session_state, is_authenticated, logout

st.set_page_config(page_title="AgentForge", page_icon="🤖", layout="wide")

# --- session state -----------------------------------------------------------
state = init_session_state(st.session_state)

st.title("🤖 AgentForge")
st.markdown("Enterprise AI Agent Builder")

# --- client (REST only; token attached automatically) --------------------------
client = get_client(state)


def render_placeholder(title, description):
    st.header(title)
    st.info(description + " (coming in a later Phase 7 task)")


def render_sidebar_auth():
    """Signed-in banner with username, roles and a logout button."""
    with st.sidebar:
        st.divider()
        user = state.get("user") or {}
        st.markdown(f"**{user.get('username', 'Unknown')}**")
        roles = ", ".join(user.get("roles") or []) or "no roles"
        st.caption(f"Roles: {roles}")
        if st.button("Log out", use_container_width=True):
            logout(state)
            st.rerun()


# --- P7-2: login / register gate ----------------------------------------------
if not is_authenticated(state):
    tab_login, tab_register = st.tabs(["Login", "Register"])
    with tab_login:
        if render_login_page(state, client):
            st.rerun()
    with tab_register:
        if render_register_page(state, client):
            st.rerun()
    st.stop()

# Authenticated: sidebar shows identity + logout, then normal navigation.
render_sidebar_auth()
page = render_navigation(state, select_radio=st.sidebar.radio)

if page == "Home":
    st.header("Home")
    user = state.get("user") or {}
    st.markdown(
        f"Welcome, **{user.get('username', 'user')}**. Use the sidebar to navigate.\n\n"
        "- **Agents** — manage, run and monitor your agents\n"
        "- **Builder** — create agents from templates (P7-3)\n"
        "- **Library** — browse agent templates (P7-4)\n"
        "- **Profile** — your account (P7-6)"
    )
    if st.button("Check API health"):
        try:
            result = client.get("/health")
            st.success(f"API reachable: {result}")
        except Exception as exc:  # APIError or transport error
            st.error(f"API unreachable: {exc}")
elif page == "Agents":
    render_management_page(state, client)
elif page == "Builder":
    if render_builder_page(state, client):
        state["page"] = "Agents"
        st.rerun()
elif page == "Library":
    render_library_page(state, client)
elif page == "Profile":
    render_placeholder("Profile", "View and edit profile")
elif page == "Admin":
    render_placeholder("Admin", "User management panel (admin only)")