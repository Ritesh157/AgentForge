"""
AgentForge — Agent Library UI (P7-4)

Browse, search, import and export agent templates.

Pure helpers (dicts/lists in, dicts/lists out — no Streamlit) plus thin
Streamlit render functions, mirroring ui/pages/builder.py.

Hard rules:
- REST only: templates are read through GET /api/library/, GET
  /api/library/{id}/ and GET /api/library/{id}/export; imports go
  through POST /api/library/import. The UI never touches the DB directly.
- Imported templates are community templates — the API ignores
  is_official from the payload, and this page never sets it either.
"""

import json

# Categories offered in the filter dropdown (empty = all categories).
CATEGORY_CHOICES = ("", "finance", "healthcare", "general")

# Fields the API requires on an import payload (app/schemas/library.py).
IMPORT_REQUIRED_FIELDS = ("id", "name")


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def fetch_templates(client, category=None, is_official=None):
    """Load the template list via GET /api/library/ (optional filters).

    Returns (templates, None) on success or (None, error message) on failure.
    """
    try:
        payload = client.list_templates(category=category, is_official=is_official)
    except Exception as exc:  # APIError and friends
        return None, str(exc)
    templates = payload.get("templates", []) if isinstance(payload, dict) else []
    return templates, None


def search_templates(templates, query=None):
    """Case-insensitive filter on name, description and id.

    An empty/None *query* returns all templates unchanged.
    """
    templates = list(templates or [])
    query = (query or "").strip().lower()
    if not query:
        return templates
    matches = []
    for tpl in templates:
        haystack = " ".join(
            str(tpl.get(field) or "") for field in ("name", "description", "id")
        ).lower()
        if query in haystack:
            matches.append(tpl)
    return matches


def template_categories(templates):
    """Sorted unique non-empty categories present in *templates*."""
    categories = {
        tpl.get("category") for tpl in (templates or []) if tpl.get("category")
    }
    return sorted(categories)


def validate_import_payload(text):
    """Parse and validate a JSON import payload.

    Returns (payload_dict, None) on success or (None, error message).
    The payload must be a JSON object with non-empty 'id' and 'name'.
    """
    text = (text or "").strip()
    if not text:
        return None, "Paste the exported template JSON first."
    try:
        payload = json.loads(text)
    except ValueError as exc:
        return None, f"Invalid JSON: {exc}"
    if not isinstance(payload, dict):
        return None, "Import payload must be a JSON object."
    for field in IMPORT_REQUIRED_FIELDS:
        value = payload.get(field)
        if not isinstance(value, str) or not value.strip():
            return None, f"Template '{field}' must be a non-empty string."
    return payload, None


def import_template(client, payload):
    """POST /api/library/import; returns (response, None) or (None, error)."""
    try:
        return client.import_template(payload), None
    except Exception as exc:  # APIError (400 invalid, 409 conflict, ...)
        return None, str(exc)


def export_template(client, template_id):
    """GET /api/library/{id}/export; returns (payload, None) or (None, error)."""
    try:
        return client.export_template(template_id), None
    except Exception as exc:
        return None, str(exc)


def template_details_lines(template):
    """Flat markdown lines summarising one template (pure — easy to test)."""
    tpl = template or {}
    config = tpl.get("config") or {}
    tools = ", ".join(config.get("tools") or []) or "—"
    llm = config.get("llm_params") or {}
    model = llm.get("model", "—")
    return [
        f"- **Name:** {tpl.get('name', '')}",
        f"- **ID:** `{tpl.get('id', '')}`",
        f"- **Category:** {tpl.get('category') or 'general'}",
        f"- **Official:** {'yes' if tpl.get('is_official') else 'no (community)'}",
        f"- **Description:** {tpl.get('description') or '—'}",
        f"- **Model:** {model}",
        f"- **Tools:** {tools}",
    ]


# ---------------------------------------------------------------------------
# Streamlit rendering
# ---------------------------------------------------------------------------


def render_library_page(state, client):
    """Render the Agent Library page. Returns True when an import succeeded."""
    import streamlit as st

    st.header("Agent Library")
    st.caption("Browse, search and import agent templates. "
               "Imported templates appear as community templates.")

    tab_browse, tab_import = st.tabs(["Browse", "Import"])
    with tab_browse:
        imported = _render_browse(state, client)
        if imported:
            st.rerun()
    with tab_import:
        if _render_import(state, client):
            st.rerun()
    return False


def _render_browse(state, client):
    """Browse tab: filters, search box, results and per-template detail.

    Returns True when the results changed and a rerun is needed.
    """
    import streamlit as st

    filter_col, search_col = st.columns([1, 2])
    with filter_col:
        category = st.selectbox("Category", CATEGORY_CHOICES, index=0)
    with search_col:
        query = st.text_input("Search", placeholder="name, description or id…",
                              key="library_search")

    templates, error = fetch_templates(
        client, category=category or None, is_official=None
    )
    if error:
        st.error(f"Could not load templates: {error}")
        return False
    if not templates:
        st.info("No templates match. Try a different category or import one.")
        return False

    matches = search_templates(templates, query)
    st.caption(f"{len(matches)} of {len(templates)} templates")
    if not matches:
        st.info("No templates match your search.")
        return False

    options = {f"{tpl['name']} — {tpl.get('category') or 'general'}": tpl
               for tpl in matches}
    labels = list(options)
    selected_id = state.get("library_selected_template")
    index = next((i for i, lbl in enumerate(labels)
                  if options[lbl].get("id") == selected_id), 0)
    label = st.selectbox("Templates", labels, index=index)
    template = options[label]

    if template.get("id") != selected_id:
        state["library_selected_template"] = template.get("id")
        return True

    st.markdown("\n".join(template_details_lines(template)))

    if st.button("⬇ Export JSON", key=f"library_export_{template['id']}"):
        payload, error = export_template(client, template["id"])
        if payload is None:
            st.error(f"Export failed: {error}")
        else:
            st.download_button(
                "Download export",
                data=json.dumps(payload, indent=2),
                file_name=f"{template['id']}.json",
                mime="application/json",
            )
    st.caption("Pick this template in the Builder to create an agent from it.")
    return False


def _render_import(state, client):
    """Import tab: JSON paste box, validation, POST /api/library/import."""
    import streamlit as st

    text = st.text_area("Template JSON", height=240,
                        placeholder='{"id": "...", "name": "...", ...}')

    if st.button("Import template", key="library_import"):
        payload, error = validate_import_payload(text)
        if payload is None:
            st.error(error)
        else:
            response, error = import_template(client, payload)
            if response is None:
                st.error(f"Import failed: {error}")
            else:
                tpl = (response or {}).get("template") or {}
                st.success((response or {}).get("message")
                           or f"Template '{tpl.get('name')}' imported.")
                state["library_selected_template"] = tpl.get("id")
                st.rerun()
    return False