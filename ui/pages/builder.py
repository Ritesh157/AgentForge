"""
AgentForge — Agent Builder Wizard (P7-3)

Multi-step wizard: select template -> configure -> preview -> deploy.

Pure helpers (state dict + API client in, no Streamlit) plus thin
Streamlit render functions, mirroring ui/pages/auth.py.

Hard rules:
- REST only: templates, agent creation and deployment go through
  ui/api_client — the UI never touches the DB or CrewAI directly.
- Draft then deploy: POST /api/agents/ creates the agent as 'draft';
  POST /api/agents/{id}/deploy flips it to 'deployed'.
- No secrets in the config form — the LLM key stays server-side.
"""

from ..session import init_session_state

STEPS = ("Select template", "Configure", "Preview", "Deploy")
DRAFT_STATUS = "draft"
DEPLOYED_STATUS = "deployed"

# LLM params offered in the Configure step (kept deliberately small).
LLM_PARAM_FIELDS = ("model", "temperature", "max_tokens")


# ---------------------------------------------------------------------------
# Pure helpers
# ---------------------------------------------------------------------------


def next_step(current):
    """Return the step after *current*, or None on the last step."""
    if current not in STEPS:
        return STEPS[0]
    index = STEPS.index(current)
    return STEPS[index + 1] if index + 1 < len(STEPS) else None


def previous_step(current):
    """Return the step before *current*, or None on the first step."""
    if current not in STEPS:
        return STEPS[0]
    index = STEPS.index(current)
    return STEPS[index - 1] if index > 0 else None


def set_step(state, step):
    """Store the wizard step in *state*; unknown steps reset to the first."""
    state["builder_step"] = step if step in STEPS else STEPS[0]
    return state["builder_step"]


def fetch_templates(client):
    """Load the template list via GET /api/library/.

    Returns (templates, None) on success or (None, error message) on failure.
    """
    try:
        payload = client.list_templates()
    except Exception as exc:  # APIError and friends
        return None, str(exc)
    templates = payload.get("templates", []) if isinstance(payload, dict) else []
    return templates, None


def template_options(templates):
    """Map option labels ('Name — category') to template ids, in order."""
    options = {}
    for tpl in templates or []:
        category = tpl.get("category") or "general"
        options[f"{tpl['name']} — {category}"] = tpl["id"]
    return options


def get_template_by_id(templates, template_id):
    """Find one template in *templates* by id; None when missing."""
    for tpl in templates or []:
        if tpl.get("id") == template_id:
            return tpl
    return None


def base_config_from_template(template):
    """Extract the config a new agent starts from (template defaults)."""
    config = (template or {}).get("config") or {}
    return {
        "llm_params": dict(config.get("llm_params") or {}),
        "tools": list(config.get("tools") or []),
        "crewai_config": dict(config.get("crewai_config") or {}),
    }


def parse_temperature(text):
    """Parse the temperature field; returns (value, error-or-None)."""
    text = (text or "").strip()
    if not text:
        return 0.7, None
    try:
        value = float(text)
    except ValueError:
        return None, "Temperature must be a number."
    if not 0.0 <= value <= 2.0:
        return None, "Temperature must be between 0 and 2."
    return value, None


def parse_max_tokens(text):
    """Parse the max_tokens field; returns (value, error-or-None)."""
    text = (text or "").strip()
    if not text:
        return None, None
    try:
        value = int(text)
    except ValueError:
        return None, "Max tokens must be a whole number."
    if value <= 0:
        return None, "Max tokens must be positive."
    return value, None


def validate_builder(name, description, llm_params, tools):
    """Client-side checks before POST /api/agents/.

    Returns a list of human-readable errors; empty list means valid.
    """
    errors = []
    name = (name or "").strip()
    if not name:
        errors.append("Agent name is required.")
    elif len(name) > 200:
        errors.append("Agent name must be 200 characters or fewer.")

    if len(description or "") > 2000:
        errors.append("Description must be 2000 characters or fewer.")

    temperature = llm_params.get("temperature")
    if temperature is not None and not 0.0 <= float(temperature) <= 2.0:
        errors.append("Temperature must be between 0 and 2.")

    max_tokens = llm_params.get("max_tokens")
    if max_tokens is not None and int(max_tokens) <= 0:
        errors.append("Max tokens must be positive.")

    for tool in tools or []:
        if not (tool or "").strip():
            errors.append("Tool names must not be empty.")
    return errors


def build_agent_payload(name, description, domain, llm_params, tools):
    """Compose the POST /api/agents/ body from the wizard fields."""
    llm_params = {k: v for k, v in (llm_params or {}).items() if v is not None}
    return {
        "name": (name or "").strip(),
        "description": (description or "").strip() or None,
        "domain": (domain or "").strip() or None,
        "config": {
            "llm_params": llm_params,
            "tools": [t.strip() for t in (tools or []) if t and t.strip()],
            "crewai_config": {},
        },
    }


def create_agent(client, name, description, domain, llm_params, tools,
                 template=None):
    """Validate then POST /api/agents/.

    Returns (agent_dict, None) on success or (None, error) on failure,
    where *error* is a string (API) or a list of validation messages.
    """
    config = {
        "llm_params": {k: v for k, v in (llm_params or {}).items() if v is not None},
        "tools": [t.strip() for t in (tools or []) if t and t.strip()],
        "crewai_config": dict((template or {}).get("config", {}).get("crewai_config") or {}),
    }
    errors = validate_builder(name, description, config["llm_params"], config["tools"])
    if errors:
        return None, errors

    try:
        agent = client.create_agent(
            name=(name or "").strip(),
            description=(description or "").strip() or None,
            domain=(domain or "").strip() or None,
            config=config,
        )
    except Exception as exc:  # APIError (400 invalid config, 503 LLM, ...)
        return None, str(exc)
    return agent, None


def deploy_agent(client, agent):
    """POST /api/agents/{id}/deploy; returns (response, None) or (None, error)."""
    agent_id = (agent or {}).get("id")
    if not agent_id:
        return None, "No agent to deploy."
    try:
        return client.deploy_agent(agent_id), None
    except Exception as exc:
        return None, str(exc)


def preview_summary(name, description, domain, template, llm_params, tools):
    """Flat dict of what the Preview step shows (pure — easy to test)."""
    return {
        "name": (name or "").strip(),
        "description": (description or "").strip(),
        "domain": (domain or "").strip(),
        "template": (template or {}).get("name", ""),
        "category": (template or {}).get("category", ""),
        "model": llm_params.get("model", ""),
        "temperature": llm_params.get("temperature", ""),
        "max_tokens": llm_params.get("max_tokens", ""),
        "tools": list(tools or []),
        "status_after_create": DRAFT_STATUS,
        "status_after_deploy": DEPLOYED_STATUS,
    }


# ---------------------------------------------------------------------------
# Streamlit rendering
# ---------------------------------------------------------------------------


def render_builder_page(state, client):
    """Render the Agent Builder wizard. Returns True after a successful deploy."""
    import streamlit as st

    init_session_state(state)
    st.header("Agent Builder")

    step = state.get("builder_step", STEPS[0])
    st.markdown(" → ".join(
        f"**{s}**" if s == step else s for s in STEPS
    ))

    if step == STEPS[0]:
        advanced = _render_step_select(state, client)
        if advanced:
            st.rerun()
    elif step == STEPS[1]:
        _render_step_configure(state, client)
    elif step == STEPS[2]:
        _render_step_preview(state, client)
    elif step == STEPS[3]:
        deployed = _render_step_deploy(state, client)
        return deployed
    return False


def _render_step_select(state, client):
    """Step 1 — choose a template from the library.

    Returns True if the user advanced to the Configure step.
    """
    templates, error = fetch_templates(client)
    if error:
        st.error(f"Could not load templates: {error}")
        return False
    if not templates:
        st.info("No templates available. Import one from the Library page first.")
        return False

    options = template_options(templates)
    labels = list(options)
    default_id = state.get("builder_template_id")
    index = labels.index(next(
        lbl for lbl, tid in options.items() if tid == default_id
    )) if default_id in options.values() else 0
    label = st.selectbox("Template", labels, index=index)

    tpl = get_template_by_id(templates, options.get(label))
    st.caption((tpl or {}).get("description") or "")

    if st.button("Next →", disabled=tpl is None):
        state["builder_template_id"] = (tpl or {}).get("id")
        state["builder_template"] = tpl
        set_step(state, STEPS[1])
        return True
    return False


def _render_step_configure(state, client):
    """Step 2 — name, description, domain and LLM parameters."""
    template = state.get("builder_template") or {}
    base = base_config_from_template(template)

    name = st.text_input("Agent name *", value="")
    description = st.text_area("Description", value=template.get("description") or "")
    domain = st.text_input("Domain (e.g. finance, healthcare)",
                           value=template.get("category") or "")

    st.subheader("LLM parameters")
    llm_params = base["llm_params"]
    model = st.text_input("Model", value=str(llm_params.get("model") or "gpt-4o"))
    temperature_text = st.text_input(
        "Temperature (0–2)", value=str(llm_params.get("temperature", 0.7))
    )
    max_tokens_text = st.text_input("Max tokens", value=str(llm_params.get("max_tokens") or ""))

    tools_text = st.text_input(
        "Tools (comma-separated skill names)",
        value=", ".join(base["tools"]),
    )

    temperature, temp_error = parse_temperature(temperature_text)
    max_tokens, tokens_error = parse_max_tokens(max_tokens_text)
    for err in (temp_error, tokens_error):
        if err:
            st.error(err)

    if st.button("Next →", disabled=bool(temp_error or tokens_error)):
        if not (name or "").strip():
            st.error("Agent name is required.")
        else:
            state["builder_agent"] = {
                "name": name.strip(),
                "description": description.strip(),
                "domain": domain.strip(),
                "llm_params": {
                    "model": model.strip(),
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                },
                "tools": [t.strip() for t in tools_text.split(",") if t.strip()],
            }
            set_step(state, STEPS[2])
            st.rerun()

    prev = previous_step(state.get("builder_step", STEPS[1]))
    if prev and st.button("← Back"):
        set_step(state, prev)
        st.rerun()


def _render_step_preview(state, client):
    """Step 3 — confirm the configuration before creating the agent."""
    agent_fields = state.get("builder_agent") or {}
    template = state.get("builder_template") or {}
    llm_params = agent_fields.get("llm_params") or {}
    tools = agent_fields.get("tools") or []

    summary = preview_summary(
        agent_fields.get("name"), agent_fields.get("description"),
        agent_fields.get("domain"), template, llm_params, tools,
    )

    st.subheader("Configuration preview")
    st.markdown(
        f"- **Name:** {summary['name']}\n"
        f"- **Description:** {summary['description'] or '—'}\n"
        f"- **Domain:** {summary['domain'] or '—'}\n"
        f"- **Template:** {summary['template'] or '—'} ({summary['category']})\n"
        f"- **Model:** {summary['model']}\n"
        f"- **Temperature:** {summary['temperature']}\n"
        f"- **Max tokens:** {summary['max_tokens'] or '—'}\n"
        f"- **Tools:** {', '.join(summary['tools']) or '—'}\n"
        f"- **Status after create:** {DRAFT_STATUS} → **{DEPLOYED_STATUS}** after deploy"
    )

    errors = validate_builder(summary["name"], summary["description"],
                              llm_params, tools)
    for err in errors:
        st.error(err)

    if st.button("Create agent", disabled=bool(errors)):
        agent, error = create_agent(
            client,
            name=summary["name"],
            description=summary["description"],
            domain=summary["domain"],
            llm_params=llm_params,
            tools=tools,
            template=template,
        )
        if agent is None:
            if isinstance(error, list):
                for message in error:
                    st.error(message)
            else:
                st.error(error)
        else:
            state["builder_created_agent"] = agent
            set_step(state, STEPS[3])
            st.rerun()

    prev = previous_step(state.get("builder_step", STEPS[2]))
    if prev and st.button("← Back"):
        set_step(state, prev)
        st.rerun()


def _render_step_deploy(state, client):
    """Step 4 — deploy the freshly created draft agent."""
    agent = state.get("builder_created_agent") or {}
    st.subheader("Agent created")
    st.success(f"**{agent.get('name')}** created with status "
               f"`{agent.get('status', DRAFT_STATUS)}`.")

    if state.get("builder_deployed"):
        st.info("Agent is deployed. Manage and run it from the Agents page.")
        if st.button("Build another agent"):
            for key in ("builder_step", "builder_template", "builder_template_id",
                        "builder_agent", "builder_created_agent", "builder_deployed"):
                state.pop(key, None)
            st.rerun()
        return True

    if st.button("🚀 Deploy agent"):
        response, error = deploy_agent(client, agent)
        if response is None:
            st.error(f"Deploy failed: {error}")
        else:
            state["builder_deployed"] = True
            st.success(response.get("message") or "Agent deployed.")
            st.rerun()

    prev = previous_step(state.get("builder_step", STEPS[3]))
    if prev and st.button("← Back"):
        set_step(state, prev)
        st.rerun()
    return False