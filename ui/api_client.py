"""
AgentForge — Streamlit REST Client Wrapper

Hard rule: the UI talks to the FastAPI backend over REST only.
This module never uses the ORM, the database connection or CrewAI —
HTTP (httpx) is the only way to reach data.

Usage:
    from ui.api_client import APIClient

    client = APIClient()                      # base URL from API_BASE_URL env
    data = client.get("/api/agents/", token)  # GET with bearer auth
"""

import os

import httpx

DEFAULT_BASE_URL = "http://localhost:8000"


class APIError(Exception):
    """Any non-2xx response or transport failure from the API."""

    def __init__(self, message, status_code=None, detail=None):
        super().__init__(message)
        self.status_code = status_code
        self.detail = detail


class AuthError(APIError):
    """401 — invalid or missing token."""


class NotFoundError(APIError):
    """404 — resource does not exist."""


class ValidationError(APIError):
    """400 / 422 — request failed validation (backend remaps 422 to 400)."""


class ServerError(APIError):
    """5xx — backend or dependency failure."""


class APIClient:
    """Thin REST wrapper around the AgentForge FastAPI backend."""

    def __init__(self, base_url=None, transport=None, timeout=10.0):
        self.base_url = (base_url or os.getenv("API_BASE_URL", DEFAULT_BASE_URL)).rstrip("/")
        self._token = None
        self._http = httpx.Client(base_url=self.base_url, transport=transport, timeout=timeout)

    # -- token management ----------------------------------------------------

    def set_token(self, token):
        self._token = token

    def clear_token(self):
        self._token = None

    # -- core verbs ----------------------------------------------------------

    def get(self, path, token=None):
        return self._request("GET", path, token=token)

    def post(self, path, body=None, token=None):
        return self._request("POST", path, json_body=body, token=token)

    def put(self, path, body=None, token=None):
        return self._request("PUT", path, json_body=body, token=token)

    def delete(self, path, token=None):
        return self._request("DELETE", path, token=token)

    # -- auth --------------------------------------------------------------

    def login(self, username, password):
        """POST /auth/login — returns the token payload (access_token inside)."""
        return self.post("/auth/login", {"username": username, "password": password})

    def register(self, username, email, password):
        """POST /auth/register."""
        return self.post(
            "/auth/register",
            {"username": username, "email": email, "password": password},
        )

    def get_me(self, token=None):
        """GET /users/me — current profile."""
        return self.get("/users/me", token=token)

    def update_me(self, fields=None, token=None):
        """PUT /users/me — partial profile update (username, email)."""
        return self.put("/users/me", fields or {}, token=token)

    def list_users(self, token=None):
        """GET /users — all registered users (admin only)."""
        return self.get("/users", token=token)

    # -- agents / library ---------------------------------------------------

    def list_agents(self, token=None):
        return self.get("/api/agents/", token=token)

    def list_templates(self, category=None, is_official=None, token=None):
        params = {}
        if category:
            params["category"] = category
        if is_official is not None:
            params["is_official"] = str(is_official).lower()
        path = "/api/library/"
        if params:
            path += "?" + "&".join(f"{k}={v}" for k, v in params.items())
        return self.get(path, token=token)

    def get_template(self, template_id, token=None):
        """GET /api/library/{id}/ — one template by id."""
        return self.get(f"/api/library/{template_id}/", token=token)

    def export_template(self, template_id, token=None):
        """GET /api/library/{id}/export — portable JSON payload."""
        return self.get(f"/api/library/{template_id}/export", token=token)

    def import_template(self, payload, token=None):
        """POST /api/library/import — import a template from a JSON payload."""
        return self.post("/api/library/import", payload, token=token)

    # -- agents (create / deploy) -------------------------------------------

    def create_agent(self, name, description=None, domain=None, config=None,
                     token=None):
        """POST /api/agents/ — creates the agent in 'draft' status."""
        body = {"name": name, "description": description, "domain": domain}
        if config is not None:
            body["config"] = {
                "llm_params": config.get("llm_params", {}),
                "tools": config.get("tools", []),
                "crewai_config": config.get("crewai_config", {}),
            }
        return self.post("/api/agents/", body, token=token)

    def deploy_agent(self, agent_id, token=None):
        """POST /api/agents/{id}/deploy — marks a draft agent as deployed."""
        return self.post(f"/api/agents/{agent_id}/deploy", token=token)

    # -- agents (manage / run / logs) — P7-5 ---------------------------------

    def get_agent(self, agent_id, token=None):
        """GET /api/agents/{id}/ — one agent by id."""
        return self.get(f"/api/agents/{agent_id}/", token=token)

    def update_agent(self, agent_id, fields=None, token=None):
        """PUT /api/agents/{id}/ — partial update; only supplied fields change."""
        return self.put(f"/api/agents/{agent_id}/", fields or {}, token=token)

    def delete_agent(self, agent_id, token=None):
        """DELETE /api/agents/{id}/ — deletes the agent (and its logs)."""
        return self.delete(f"/api/agents/{agent_id}/", token=token)

    def run_agent(self, agent_id, input_text, token=None):
        """POST /api/agents/{id}/run — starts an async run; returns run status
        with status='running'. Poll get_run() for completion."""
        return self.post(f"/api/agents/{agent_id}/run", {"input": input_text},
                         token=token)

    def list_runs(self, agent_id, token=None):
        """GET /api/agents/{id}/runs/ — all runs for an agent, newest first."""
        return self.get(f"/api/agents/{agent_id}/runs/", token=token)

    def get_run(self, agent_id, run_id, token=None):
        """GET /api/agents/{id}/runs/{run_id}/ — status of one run."""
        return self.get(f"/api/agents/{agent_id}/runs/{run_id}/", token=token)

    # -- internals -----------------------------------------------------------

    def _request(self, method, path, json_body=None, token=None):
        headers = {}
        effective = token if token is not None else self._token
        if effective:
            headers["Authorization"] = f"Bearer {effective}"

        try:
            response = self._http.request(
                method, path, json=json_body, headers=headers
            )
        except httpx.HTTPError as exc:
            raise APIError(f"Cannot reach API at {self.base_url}: {exc}") from exc

        if response.status_code < 400:
            if response.status_code == 204 or not response.content:
                return None
            try:
                return response.json()
            except ValueError:
                raise APIError(
                    "API returned a non-JSON response",
                    status_code=response.status_code,
                ) from None

        raise self._error_for(response)

    @staticmethod
    def _error_for(response):
        status = response.status_code
        try:
            body = response.json()
        except ValueError:
            body = None

        detail = body.get("detail") if isinstance(body, dict) else None
        if isinstance(detail, (str, int, float)):
            message = str(detail)
        elif detail is not None:
            # FastAPI validation errors: list of {loc, msg, ...}
            message = "; ".join(
                str(item.get("msg", item)) if isinstance(item, dict) else str(item)
                for item in detail
            )
        else:
            message = f"API error {status}"

        if status == 401:
            return AuthError(message, status_code=status, detail=detail)
        if status == 404:
            return NotFoundError(message, status_code=status, detail=detail)
        if status in (400, 422):
            return ValidationError(message, status_code=status, detail=detail)
        if status >= 500:
            return ServerError(message, status_code=status, detail=detail)
        return APIError(message, status_code=status, detail=detail)