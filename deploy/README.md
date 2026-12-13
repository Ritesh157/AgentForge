# AgentForge — Cloud Deployment (P10-5)

AWS, India region (`ap-south-1`, Mumbai). Staging → production promotion.

```
deploy/
├── overlays/                  # per-environment kustomize overlays
│   ├── staging/               #   kubectl apply -k deploy/overlays/staging
│   └── production/            #   kubectl apply -k deploy/overlays/production
└── k8s/bootstrap/             # one-time AWS account bootstrap (bash)
    ├── env.sh                 #   shared settings (region, sizing) — edit here
    ├── 00-ecr.sh              #   ECR repositories
    ├── 10-cluster.sh          #   EKS clusters (staging + production)
    ├── 20-database.sh         #   RDS PostgreSQL (private, encrypted)
    ├── 25-secrets.sh          #   Secrets Manager bundle + IRSA role
    ├── 30-ingress.sh          #   AWS Load Balancer Controller
    └── 40-deploy.sh           #   deploy staging / promote to production
```

The base manifests in `k8s/` (P10-2) are unchanged except that the
ConfigMap values are overridden per environment by
`deploy/overlays/<env>/patch-configmap.yaml` (strategic-merge patch).

## Environments

| | staging | production |
|---|---|---|
| Namespace | `agentforge-staging` | `agentforge` |
| Cluster | `agentforge-staging` (2× m5.large) | `agentforge-production` (3× m5.xlarge) |
| Replicas | 1 per service | 2 per service (base default) |
| DB | RDS db.t3.medium, single-AZ | RDS db.r6g.large, multi-AZ, deletion protection |
| Log level | DEBUG | INFO |
| DPDP retention | 30 days | 365 days |
| Secrets bundle | `agentforge/app/staging` | `agentforge/app/production` |

Both run in `ap-south-1` with private endpoints only — no database or
secret traffic leaves the region or the VPC (DPDP Act 2025).

## One-time bootstrap

Run from the repo root, in order. `aws`, `eksctl`, `kubectl`, `helm`
must be installed and logged in.

```bash
export OPENAI_API_KEY=sk-...          # read from env, never a file
./deploy/k8s/bootstrap/00-ecr.sh      # ECR repos (api, ui, worker)
./deploy/k8s/bootstrap/10-cluster.sh both
./deploy/k8s/bootstrap/20-database.sh staging
./deploy/k8s/bootstrap/20-database.sh production
./deploy/k8s/bootstrap/25-secrets.sh staging
./deploy/k8s/bootstrap/25-secrets.sh production
./deploy/k8s/bootstrap/30-ingress.sh  # ALB controller in both clusters
```

`25-secrets.sh` creates the Secrets Manager bundle
(`DATABASE_URL`, `SECRET_KEY`, `OPENAI_API_KEY`) and the IRSA role the
pods assume — no static cloud credential ever reaches a container.
It prints the `AWS_SECRETS_ARN` to paste into the matching overlay's
`patch-configmap.yaml` (replacing `ACCOUNT_ID` and `PLACEHOLDER`).

## Deploy and promote

```bash
# Deploy the current build to staging
ECR_REGISTRY=<account>.dkr.ecr.ap-south-1.amazonaws.com \
IMAGE_TAG=<git-sha> ./deploy/k8s/bootstrap/40-deploy.sh staging

# Promote the SAME image staging is running into production
ECR_REGISTRY=<account>.dkr.ecr.ap-south-1.amazonaws.com \
./deploy/k8s/bootstrap/40-deploy.sh promote
```

`promote` reads the image reference from the running staging Deployment
and writes it into the production overlay with `kustomize edit set
image` — production only ever runs an artefact that staging already ran.
It runs the Alembic migration job first, then rolls the deployments.

## CI/CD (`.github/workflows/deploy.yml`)

- **push to `main`** → build + push images to ECR → deploy to staging
  (migrate → roll out → smoke test `/health`).
- **promote** → automatic after a successful staging deploy, or manual
  via `workflow_dispatch` with `promote_to_production: true`. The
  `production` GitHub environment should have required reviewers on.

Required repository configuration:

| Name | Kind | Purpose |
|---|---|---|
| `ACTIONS_ROLE_ARN` | secret | IAM role assumed via OIDC (no static keys) |
| `STAGING_KUBE_CONFIG` | secret | base64 kubeconfig of the staging cluster |
| `PRODUCTION_KUBE_CONFIG` | secret | base64 kubeconfig of the production cluster |
| `AWS_REGION` | variable | `ap-south-1` |

## Secrets

Never in git, never in a ConfigMap, never per-agent (CLAUDE.md hard
rules). One bundle per environment in AWS Secrets Manager, fetched at
startup by `app/secrets.py` (`SECRET_PROVIDER=aws`, P10-4). The overlays
only carry the bundle's ARN.