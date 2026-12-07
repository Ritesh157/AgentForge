"""
AgentForge — Streamlit UI Entry Point (P7-1 scaffold)

Run with:
    streamlit run ui/app.py

Hard rules:
- Talks to the FastAPI backend over REST only (ui/api_client.py) —
  never touches the DB or CrewAI directly.
- Session state (token, user, page) lives in st.session_state via ui/session.py.
- Navigation and role filtering live in ui/navigation.py.
  P7-2..P7-6 add the real pages; this scaffold renders placeholders.
"""

import streamlit as st

from ui.navigation import render_navigation
from ui.session import get_client, init_session_state, is_authenticated

st.set_page_config(page_title="AgentForge", page_icon="🤖", layout="wide")

# --- session state -----------------------------------------------------------
state = init_session_state(st.session_state)

st.title("🤖 AgentForge")
st.markdown("Enterprise AI Agent Builder")

# --- navigation ---------------------------------------------------------------
page = render_navigation(state, select_radio=st.sidebar.radio)

# --- client (REST only; token attached automatically) --------------------------
client = get_client(state)


def render_placeholder(title, description):
    st.header(title)
    st.info(description + " (coming in a later Phase 7 task)")


if not is_authenticated(state):
    st.warning("Not signed in — login / register flow arrives with P7-2.")

if page == "Home":
    st.header("Home")
    st.markdown(
        "Welcome to **AgentForge**. Use the sidebar to navigate.\n\n"
        "- **Agents** — manage and run your agents (P7-5)\n"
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
    render_placeholder("Agents", "Agent Management UI")
elif page == "Builder":
    render_placeholder("Agent Builder", "Multi-step wizard")
elif page == "Library":
    render_placeholder("Agent Library", "Template browser")
elif page == "Profile":
    render_placeholder("Profile", "View and edit profile")
elif page == "Admin":
    render_placeholder("Admin", "User management panel (admin only)")