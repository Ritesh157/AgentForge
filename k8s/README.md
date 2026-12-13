# AgentForge — Kubernetes Manifests (P10-2)

Deployments, Services, Ingress and ConfigMaps for the AgentForge
platform (API, worker, UI). PostgreSQL is **not** deployed here — use
the managed database (RDS / Azure Database, India region, wired in
P10-4/P10-5) and point `DATABASE_URL` at it.

## Files

| File | What |
|---|---|
| `00-namespace.yaml` | `agentforge` namespace |
| `10-configmap.yaml` | Non-secret config (`APP_ENV`, log level, retention, worker tuning) |
| `20-secret.example.yaml` | **Template** for the Secret (`DATABASE_URL`, `SECRET_KEY`, `OPENAI_API_KEY`) — copy to `20-secret.yaml`, which is git-ignored |
| `30-api.yaml` | API Deployment (2 replicas, `/health` liveness, `/ready` readiness) + ClusterIP Service :8000 |
| `40-worker.yaml` | Worker Deployment (background agent runs, no HTTP/Service) |
| `50-ui.yaml` | UI Deployment (2 replicas, `/_stcore/health` probes) + ClusterIP Service :8501 |
| `60-ingress.yaml` | Ingress — `/` → UI, `/api` → API; TLS at the controller |
| `90-migrate-job.yaml` | Alembic migration Job template (apply before each release) |
| `kustomization.yaml` | Kustomize root — `kubectl apply -k k8s/` |

## Deploy

```bash
# 1. Create the secret (git-ignored copy of the example)
cp k8s/20-secret.example.yaml k8s/20-secret.yaml
#    edit real values, then enable it in kustomization.yaml
#    (secretGenerator) or apply it directly:
kubectl apply -f k8s/20-secret.yaml

# 2. Apply everything
kubectl apply -k k8s/

# 3. Run migrations before first API rollout
kubectl apply -f k8s/90-migrate-job.yaml

# 4. Check
kubectl -n agentforge get pods,svc,ingress
```

## Notes

- **Images**: `agentforge/api|worker|ui:latest` are placeholders; the
  CI/CD pipeline (P10-3) sets the real registry path and tag.
- **Stateless API**: agent runs are async with status in the DB — any
  replica can serve any request; scale with `kubectl -n agentforge
  scale deploy/agentforge-api --replicas=N`.
- **Secrets**: the Secret in `20-secret.yaml` is a stopgap. P10-4
  replaces it with AWS Secrets Manager / Azure Key Vault via the
  secrets-store CSI driver.
- **Validation**: `kubectl apply --dry-run=client -k k8s/` (add
  `--validate=false` without a cluster connection) and
  `kubectl kustomize k8s/`.