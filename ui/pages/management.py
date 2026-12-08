"""
AgentForge — Agent Management UI (P7-5)

List agents, deploy, run them, monitor run status and view run logs.

Pure helpers (dicts/lists in, dicts/lists out — no Streamlit) plus thin
Streamlit render functions, mirroring ui/pages/library.py.

Hard rules:
- REST only: agents come from GET /api/agents/, runs from POST
  /api/agents/{id}/run (async — the UI polls GET /runs/{run_id}/) and
  GET /api/agents/{id}/runs/. The UI never touches the DB or CrewAI.
- The run input may contain PHI — it is stored masked by the API and is
  shown here exactly as the API returns it (already masked).
"""

# Status emoji used in lists and tables.
STATUS_ICONS = {"running": "🔄", "completed": "✅", "failed": "❌"}

# How many times the UI polls a running run before giving up.
MAX_POLL_ATTEMPTS = 30


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def fetch_agents(client):
    """Load the agent list via GET /api/agents/.

    Returns (agents, None) on success or (None, error message) on failure.
    """
    try:
        payload = client.list_agents()
    except Exception as exc:  # APIError and friends
        return None, str(exc)
    agents = payload.get("agents", []) if isinstance(payload, dict) else []
    return agents, None


def search_agents(agents, query=None):
    """Case-insensitive filter on name, description, domain and id.

    An empty/None *query* returns all agents unchanged.
    """
    agents = list(agents or [])
    query = (query or "").strip().lower()
    if not query:
        return agents
    matches = []
    for agent in agents:
        haystack = " ".join(
            str(agent.get(field) or "")
            for field in ("name", "description", "domain", "id")
        ).lower()
        if query in haystack:
            matches.append(agent)
    return matches


def agent_details_lines(agent):
    """Flat markdown lines summarising one agent (pure — easy to test)."""
    agent = agent or {}
    config = agent.get("config") or {}
    tools = ", ".join(config.get("tools") or []) or "—"
    llm = config.get("llm_params") or {}
    model = llm.get("model", "—")
    return [
        f"- **Name:** {agent.get('name', '')}",
        f"- **ID:** `{agent.get('id', '')}`",
        f"- **Domain:** {agent.get('domain') or '—'}",
        f"- **Status:** {agent.get('status', '')}",
        f"- **Description:** {agent.get('description') or '—'}",
        f"- **Model:** {model}",
        f"- **Tools:** {tools}",
    ]


def fetch_runs(client, agent_id):
    """GET /api/agents/{id}/runs/; returns (runs, None) or (None, error)."""
    try:
        payload = client.list_runs(agent_id)
    except Exception as exc:  # APIError
        return None, str(exc)
    runs = payload.get("runs", []) if isinstance(payload, dict) else []
    return runs, None


def fetch_run(client, agent_id, run_id):
    """GET /api/agents/{id}/runs/{run_id}/; returns (run, None) or (None, error)."""
    try:
        return client.get_run(agent_id, run_id), None
    except Exception as exc:
        return None, str(exc)


def run_agent(client, agent_id, input_text):
    """POST /api/agents/{id}/run; returns (run status, None) or (None, error).

    The API accepts the run asynchronously (202); the returned status has
    status='running' — poll fetch_run() for completion.
    """
    text = (input_text or "").strip()
    if not text:
        return None, "Enter an input for the agent first."
    try:
        return client.run_agent(agent_id, text), None
    except Exception as exc:  # APIError (404/403/503)
        return None, str(exc)


def poll_run(client, agent_id, run_id, attempts=MAX_POLL_ATTEMPTS):
    """Poll GET /runs/{run_id}/ until the run leaves 'running'.

    Returns (final_run, None) when a terminal status is reached or the
    attempt budget is exhausted (last known run), or (None, error) if a
    fetch fails. No sleeps — deterministic for tests.
    """
    last = None
    for _ in range(max(1, attempts)):
        run, error = fetch_run(client, agent_id, run_id)
        if run is None:
            return None, error
        last = run
        if run.get("status") in ("completed", "failed"):
            return run, None
    return last, None


def deploy_agent(client, agent):
    """POST /deploy for a draft agent; returns (response, None) or (None, error)."""
    try:
        return client.deploy_agent(agent.get("id")), None
    except Exception as exc:  # APIError (400 when not draft)
        return None, str(exc)


def archive_agent(client, agent_id):
    """PUT status='archived' (soft delete); returns (agent, None) or (None, error)."""
    try:
        return client.update_agent(agent_id, {"status": "archived"}), None
    except Exception as exc:
        return None, str(exc)


def delete_agent(client, agent_id):
    """DELETE /api/agents/{id}/; returns (response, None) or (None, error)."""
    try:
        return client.delete_agent(agent_id), None
    except Exception as exc:
        return None, str(exc)


def run_status_lines(run):
    """Flat markdown lines summarising one run (pure — easy to test)."""
    run = run or {}
    icon = STATUS_ICONS.get(run.get("status"), "")
    return [
        f"- **Status:** {icon} {run.get('status', '')}",
        f"- **Run ID:** `{run.get('id', '')}`",
        f"- **Started:** {run.get('created_at', '')}",
        f"- **Input:** {run.get('input') or '—'}",
        f"- **Output:** {run.get('output') or '—'}",
    ] + ([f"- **Error:** {run.get('error')}"] if run.get("error") else [])


def runs_table_rows(runs):
    """Rows for a runs table: (status, run_id prefix, started, input preview)."""
    rows = []
    for run in runs or []:
        run_id = str(run.get("id") or "")
        input_preview = str(run.get("input") or "")
        if len(input_preview) > 40:
            input_preview = input_preview[:40] + "…"
        rows.append((
            f"{STATUS_ICONS.get(run.get('status'), '')} {run.get('status', '')}",
            run_id[:8],
            run.get("created_at", ""),
            input_preview,
        ))
    return rows


# ---------------------------------------------------------------------------
# Streamlit rendering
# ---------------------------------------------------------------------------


def render_management_page(state, client):
    """Render the Agent Management page: list → details/run/logs tabs."""
    import streamlit as st

    st.header("Agents")
    st.caption("Manage your agents: deploy, run, monitor status and view logs.")

    agents, error = fetch_agents(client)
    if error:
        st.error(f"Could not load agents: {error}")
        return

    if not agents:
        st.info("No agents yet. Build one in the Builder, or import a "
                "template from the Library first.")
        return

    query = st.text_input("Search", placeholder="name, description, domain or id…",
                          key="agents_search")
    matches = search_agents(agents, query)
    st.caption(f"{len(matches)} of {len(agents)} agents")
    if not matches:
        st.info("No agents match your search.")
        return

    options = {f"{a['name']} — {a.get('status', '')}": a for a in matches}
    labels = list(options)
    selected_id = state.get("agents_selected")
    index = next((i for i, lbl in enumerate(labels)
                  if options[lbl].get("id") == selected_id), 0)
    label = st.selectbox("Agents", labels, index=index)
    agent = options[label]

    if agent.get("id") != selected_id:
        state["agents_selected"] = agent.get("id")
        state["agents_active_run"] = None
        st.rerun()

    tab_overview, tab_run, tab_logs = st.tabs(["Overview", "Run", "Logs"])
    with tab_overview:
        _render_overview(state, client, agent)
    with tab_run:
        _render_run(state, client, agent)
    with tab_logs:
        _render_logs(client, agent)


def _render_overview(state, client, agent):
    """Overview tab: details plus deploy / archive / delete actions."""
    import streamlit as st

    st.markdown("\n".join(agent_details_lines(agent)))

    status = agent.get("status")
    action_col, _ = st.columns([1, 3])
    with action_col:
        if status == "draft":
            if st.button("🚀 Deploy", key=f"agents_deploy_{agent['id']}"):
                response, error = deploy_agent(client, agent)
                if response is None:
                    st.error(f"Deploy failed: {error}")
                else:
                    st.success((response or {}).get("message")
                               or "Agent deployed.")
                    st.rerun()
        if status == "deployed":
            if st.button("📦 Archive", key=f"agents_archive_{agent['id']}"):
                _, error = archive_agent(client, agent["id"])
                if error:
                    st.error(f"Archive failed: {error}")
                else:
                    st.rerun()
        if st.button("🗑 Delete", key=f"agents_delete_{agent['id']}"):
            st.session_state[f"agents_confirm_delete_{agent['id']}"] = True

    if st.session_state.get(f"agents_confirm_delete_{agent['id']}"):
        st.warning(f"Delete **{agent.get('name')}** and all of its run logs? "
                   "This cannot be undone.")
        yes_col, no_col = st.columns([1, 1])
        with yes_col:
            if st.button("Yes, delete", key=f"agents_delete_yes_{agent['id']}",
                         type="primary"):
                _, error = delete_agent(client, agent["id"])
                st.session_state.pop(f"agents_confirm_delete_{agent['id']}", None)
                if error:
                    st.error(f"Delete failed: {error}")
                else:
                    if state.get("agents_selected") == agent.get("id"):
                        state["agents_selected"] = None
                    st.rerun()
        with no_col:
            if st.button("Cancel", key=f"agents_delete_no_{agent['id']}"):
                st.session_state.pop(f"agents_confirm_delete_{agent['id']}", None)
                st.rerun()

    if status == "draft":
        st.caption("Deploy this agent to run it from the Run tab.")


def _render_run(state, client, agent):
    """Run tab: input box, start button, status polling for the active run."""
    import streamlit as st

    if agent.get("status") != "deployed":
        st.info(f"This agent is **{agent.get('status', '')}** — deploy it "
                "from the Overview tab before running.")
        return

    input_text = st.text_area("Input", placeholder="Task for the agent…",
                              key="agents_run_input")
    if st.button("▶ Run agent", key=f"agents_run_{agent['id']}"):
        run, error = run_agent(client, agent["id"], input_text)
        if run is None:
            st.error(f"Run failed to start: {error}")
        else:
            state["agents_active_run"] = run.get("id")
            st.rerun()

    active_id = state.get("agents_active_run")
    if not active_id:
        return

    st.divider()
    st.subheader("Active run")
    run, error = poll_run(client, agent["id"], active_id)
    if run is None:
        st.error(f"Could not load run status: {error}")
        state["agents_active_run"] = None
        return

    status = run.get("status")
    if status == "running":
        st.info("Run in progress — refresh to check again.")
    else:
        icon = STATUS_ICONS.get(status, "")
        (st.success if status == "completed" else st.error)(
            f"Run {status} {icon}".strip()
        )
    st.markdown("\n".join(run_status_lines(run)))
    if status in ("completed", "failed"):
        if st.button("Clear active run", key=f"agents_clear_run_{active_id}"):
            state["agents_active_run"] = None
            st.rerun()


def _render_logs(client, agent):
    """Logs tab: run history table plus the selected run's full detail."""
    import streamlit as st

    runs, error = fetch_runs(client, agent["id"])
    if error:
        st.error(f"Could not load runs: {error}")
        return
    if not runs:
        st.info("No runs yet for this agent.")
        return

    rows = runs_table_rows(runs)
    st.dataframe(
        rows,
        hide_index=True,
        use_container_width=True,
        column_config={
            "status": "Status",
            "run_id": "Run ID",
            "created_at": "Started",
            "input": "Input (masked)",
        },
    )

    options = {run["id"]: run for run in runs if run.get("id")}
    labels = [f"{STATUS_ICONS.get(runs[i].get('status'), '')} "
              f"{str(runs[i].get('id', ''))[:8]} — {runs[i].get('created_at', '')}"
              for i in range(len(runs)) if runs[i].get("id")]
    ids = [run_id for run_id in options]
    selected_key = state.get("agents_selected_run")
    index = ids.index(selected_key) if selected_key in ids else 0
    chosen = st.selectbox("Run detail", labels, index=index)
    state["agents_selected_run"] = ids[index]

    st.markdown("\n".join(run_status_lines(options[ids[index]])))