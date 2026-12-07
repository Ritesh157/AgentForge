"""
AgentForge — Streamlit Navigation

Page registry and sidebar navigation. P7-2..P7-6 fill in the real pages;
the scaffold defines the registry, role filtering and page selection so
later tasks only add render functions.

Role-aware filtering (P7-2): pages flagged admin_only require the 'admin'
role and are hidden for plain users.
"""

from ui.session import has_role

# (label, render function or None, admin_only)
PAGES = [
    ("Home", None, False),
    ("Agents", None, False),      # P7-5 — Agent Management
    ("Builder", None, False),     # P7-3 — Agent Builder wizard
    ("Library", None, False),     # P7-4 — Agent Library
    ("Profile", None, False),     # P7-6 — User Profile
    ("Admin", None, True),        # P7-6 — admin user-management panel
]

DEFAULT_PAGE = "Home"


def visible_pages(state):
    """Pages the current user may see (admin_only filtered by role)."""
    return [(label, render) for label, render, admin_only in PAGES
            if not admin_only or has_role(state, "admin")]


def render_navigation(state, select_radio=None):
    """Render the sidebar and store the chosen page label in *state*.

    select_radio: injection point for Streamlit's st.radio (defaults to it);
    tests pass a fake.
    """
    if select_radio is None:
        import streamlit as st

        def select_radio(label, options, index=0):
            return st.radio(label, options, index=index)

    options = [label for label, _ in visible_pages(state)]
    current = state.get("page", DEFAULT_PAGE)
    index = options.index(current) if current in options else 0
    chosen = select_radio("Navigation", options, index=index)

    # A page can vanish while selected (role change) — fall back to Home.
    if chosen not in options:
        chosen = DEFAULT_PAGE if DEFAULT_PAGE in options else options[0]
    state["page"] = chosen
    return chosen