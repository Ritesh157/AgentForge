"""
Tests for the cloud deployment layer (P10-5).

Everything here is offline: the deployment artefacts are checked as data
(YAML files and the deploy workflow), and the AWS-specific behaviour that
lives in application code (the India-region default) is checked against
app.config.Settings. No cluster, no cloud account and no network.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]
DEPLOY_DIR = REPO_ROOT / "deploy"
OVERLAYS_DIR = DEPLOY_DIR / "overlays"
BOOTSTRAP_DIR = DEPLOY_DIR / "k8s" / "bootstrap"
WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"

INDIA_REGION = "ap-south-1"


def _load(path: Path):
    with path.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


# ---------------------------------------------------------------------
# Settings — the cloud/region the platform runs in
# ---------------------------------------------------------------------


class TestCloudSettings:
    def test_defaults_to_aws_india_region(self, monkeypatch):
        from app.config import Settings

        monkeypatch.delenv("CLOUD_PROVIDER", raising=False)
        monkeypatch.delenv("CLOUD_REGION", raising=False)
        settings = Settings()
        assert settings.CLOUD_PROVIDER == "aws"
        assert settings.CLOUD_REGION == INDIA_REGION

    def test_overrides_from_environment(self, monkeypatch):
        from app.config import Settings

        monkeypatch.setenv("CLOUD_PROVIDER", "aws")
        monkeypatch.setenv("CLOUD_REGION", INDIA_REGION)
        settings = Settings()
        assert (settings.CLOUD_PROVIDER, settings.CLOUD_REGION) == ("aws", INDIA_REGION)

    def test_secrets_provider_still_defaults_to_none(self, monkeypatch):
        """Cloud deployment must not switch secret fetching on by default —
        that would make every test/dev run call a cloud API."""
        from app.config import Settings

        monkeypatch.delenv("SECRET_PROVIDER", raising=False)
        assert Settings().SECRET_PROVIDER == "none"


# ---------------------------------------------------------------------
# Kustomize overlays
# ---------------------------------------------------------------------


class TestOverlays:
    @pytest.mark.parametrize("env", ["staging", "production"])
    def test_overlay_references_the_base_and_its_patches(self, env):
        kustomization = _load(OVERLAYS_DIR / env / "kustomization.yaml")
        base = OVERLAYS_DIR / env / kustomization["resources"][0]
        assert base.is_dir(), "overlay base path does not resolve to k8s/"
        assert (base / "kustomization.yaml").is_file()

        patch_paths = [p["path"] for p in kustomization.get("patches", [])]
        assert "patch-domain.yaml" in patch_paths
        assert "patch-configmap.yaml" in patch_paths
        for name in ("patch-domain.yaml", "patch-configmap.yaml"):
            assert (OVERLAYS_DIR / env / name).is_file()

    def _configmap_patch(self, env):
        return _load(OVERLAYS_DIR / env / "patch-configmap.yaml")["data"]

    @pytest.mark.parametrize("env", ["staging", "production"])
    def test_overlay_runs_in_the_india_region(self, env):
        values = self._configmap_patch(env)
        assert values["CLOUD_PROVIDER"] == "aws"
        assert values["CLOUD_REGION"] == INDIA_REGION
        assert values["AWS_REGION"] == INDIA_REGION
        # Secrets come from the manager (P10-4), never from a ConfigMap.
        assert values["SECRET_PROVIDER"] == "aws"

    def test_base_configmap_keeps_production_app_env(self):
        """APP_ENV=production (no auto create_all) lives in the base
        ConfigMap both overlays inherit."""
        base = _load(REPO_ROOT / "k8s" / "10-configmap.yaml")
        assert base["data"]["APP_ENV"] == "production"

    def test_production_uses_the_longer_dpdp_retention(self):
        staging = self._configmap_patch("staging")
        production = self._configmap_patch("production")
        # Staging holds non-production data: short TTL, production keeps
        # the DPDP retention window.
        assert int(staging["DATA_RETENTION_DAYS"]) < int(production["DATA_RETENTION_DAYS"])

    @pytest.mark.parametrize("env", ["staging", "production"])
    def test_no_secret_values_are_committed_in_overlays(self, env):
        """The overlays must not carry SECRET_KEY / OPENAI_API_KEY / DB
        credentials — only the ARN of the bundle that holds them."""
        text = (OVERLAYS_DIR / env / "kustomization.yaml").read_text(encoding="utf-8")
        text += (OVERLAYS_DIR / env / "patch-configmap.yaml").read_text(encoding="utf-8")
        for forbidden in ("SECRET_KEY=", "OPENAI_API_KEY=", "password", "sk-"):
            assert forbidden not in text, f"{env} overlay leaks {forbidden!r}"

    @pytest.mark.parametrize("env", ["staging", "production"])
    def test_domain_patch_targets_the_ingress_host(self, env):
        patch = _load(OVERLAYS_DIR / env / "patch-domain.yaml")
        host_op = next(op for op in patch if op["path"] == "/spec/rules")
        assert host_op["op"] == "replace"
        host = host_op["value"][0]["host"]
        assert host.endswith("agentforge.example.com")
        if env == "staging":
            assert host.startswith("staging.")

    @pytest.mark.parametrize("env", ["staging", "production"])
    def test_configmap_patch_targets_the_base_namespace(self, env):
        """kustomize matches patches against the BASE resources (namespace
        agentforge) and rewrites them to the overlay namespace afterwards —
        targeting the overlay namespace silently does nothing."""
        kustomization = _load(OVERLAYS_DIR / env / "kustomization.yaml")
        cm_patch = next(
            p for p in kustomization["patches"] if p["path"] == "patch-configmap.yaml"
        )
        assert cm_patch["target"]["namespace"] == "agentforge"
        patch = _load(OVERLAYS_DIR / env / "patch-configmap.yaml")
        assert patch["metadata"]["namespace"] == "agentforge"

    @pytest.mark.parametrize("env", ["staging", "production"])
    def test_every_image_is_pinned_to_an_environment_tag(self, env):
        kustomization = _load(OVERLAYS_DIR / env / "kustomization.yaml")
        images = {entry["name"]: entry["newTag"] for entry in kustomization["images"]}
        assert images == {
            "agentforge/api": env,
            "agentforge/ui": env,
            "agentforge/worker": env,
        }


# ---------------------------------------------------------------------
# Bootstrap scripts
# ---------------------------------------------------------------------


class TestBootstrapScripts:
    def test_all_bootstrap_scripts_exist_and_have_a_shebang(self):
        expected = {
            "env.sh",
            "00-ecr.sh",
            "10-cluster.sh",
            "20-database.sh",
            "25-secrets.sh",
            "30-ingress.sh",
            "40-deploy.sh",
        }
        present = {path.name for path in BOOTSTRAP_DIR.glob("*.sh")}
        assert expected <= present
        for name in expected - {"env.sh"}:  # env.sh is sourced, not executed
            path = BOOTSTRAP_DIR / name
            assert path.read_text(encoding="utf-8").startswith("#!"), name

    def test_shared_env_pins_the_india_region(self):
        text = (BOOTSTRAP_DIR / "env.sh").read_text(encoding="utf-8")
        assert "AWS_REGION=" in text
        assert INDIA_REGION in text

    @pytest.mark.parametrize(
        "script",
        ["00-ecr.sh", "10-cluster.sh", "20-database.sh", "25-secrets.sh", "30-ingress.sh", "40-deploy.sh"],
    )
    def test_scripts_source_the_shared_settings(self, script):
        text = (BOOTSTRAP_DIR / script).read_text(encoding="utf-8")
        assert 'source="${SCRIPT_DIR}/env.sh"' in text or "./env.sh" in text

    def test_database_script_never_prints_credentials(self):
        text = (BOOTSTRAP_DIR / "20-database.sh").read_text(encoding="utf-8")
        # The password is only piped into a JSON bundle, never echoed.
        assert "echo" not in text.split("password=")[1].split("\n")[0]

    def test_secrets_script_generates_the_jwt_key_locally(self):
        text = (BOOTSTRAP_DIR / "25-secrets.sh").read_text(encoding="utf-8")
        assert "secrets.token_hex(32)" in text
        # It reads the OpenAI key from the environment, and refuses to run
        # without it — no hard-coded key anywhere.
        assert 'OPENAI_API_KEY must be exported' in text


# ---------------------------------------------------------------------
# Deployment workflow
# ---------------------------------------------------------------------


class TestDeployWorkflow:
    @pytest.fixture()
    def workflow(self):
        path = WORKFLOWS_DIR / "deploy.yml"
        assert path.is_file(), "deploy workflow missing"
        with path.open(encoding="utf-8") as handle:
            return yaml.safe_load(handle)

    def test_runs_in_the_india_region(self, workflow):
        assert workflow["env"]["AWS_REGION"] == INDIA_REGION

    def test_builds_all_three_images(self, workflow):
        steps = workflow["jobs"]["build"]["steps"]
        files = [
            step.get("with", {}).get("file")
            for step in steps
            if "file" in step.get("with", {})
        ]
        assert files.count("Dockerfile.api") == 2  # runtime + worker base
        assert "Dockerfile.ui" in files
        assert "Dockerfile.worker" in files

    def test_pushes_to_ecr_not_docker_hub(self, workflow):
        text = (WORKFLOWS_DIR / "deploy.yml").read_text(encoding="utf-8")
        assert "amazon-ecr-login" in text
        assert "docker/login-action" not in text

    def test_staging_deploys_before_production_promotes(self, workflow):
        jobs = workflow["jobs"]
        assert "build" in jobs["deploy-staging"]["needs"]
        # Production waits for the build and for a successful staging deploy.
        assert "deploy-staging" in jobs["promote-production"]["needs"]

    def test_production_promotion_is_gated(self, workflow):
        job = workflow["jobs"]["promote-production"]
        condition = " ".join(job["if"].split())
        # Only a successful build may promote ...
        assert "needs.build.result == 'success'" in condition
        # ... and only on an explicit dispatch or after staging succeeded.
        assert "inputs.promote_to_production" in condition

    def test_uses_oidc_not_static_aws_keys(self, workflow):
        text = (WORKFLOWS_DIR / "deploy.yml").read_text(encoding="utf-8")
        assert "configure-aws-credentials" in text
        assert "aws-secret-access-key" not in text
        assert workflow["permissions"]["id-token"] == "write"

    def test_migration_runs_before_the_rollout(self, workflow):
        for job_name in ("deploy-staging", "promote-production"):
            steps = workflow["jobs"][job_name]["steps"]
            names = [step.get("name", "") for step in steps]
            migrate = next(i for i, n in enumerate(names) if "Migrate" in n)
            rollout = next(i for i, n in enumerate(names) if "Roll out" in n)
            assert migrate < rollout, f"{job_name}: migration must precede the rollout"

    def test_no_secrets_are_hard_coded(self, workflow):
        text = (WORKFLOWS_DIR / "deploy.yml").read_text(encoding="utf-8")
        for forbidden in ("sk-", "AKIA", "-----BEGIN"):
            assert forbidden not in text