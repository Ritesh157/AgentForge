# AgentForge — Phase 10 Infra Design Evolution

> **Phase 10 — Cloud Deployment & Infrastructure**
>
> Traces the infrastructure evolution **per sub-task**: from the Phase 9
> topology (three Compose containers on one default bridge network, three
> published ports, one volume, one OpenAI egress — plus the parallel test
> plane beside it) to the final Phase 10 topology: the same three-tier
> chain **lifted into the cloud** — three multi-stage images in a private
> encrypted registry, a **fourth container role** (the worker) that makes
> the API's statelessness real, Kubernetes Service DNS and label-selector
> routing replacing Docker's built-in DNS, an Ingress as the single entry
> point with path-based routing, the database pulled *out* of the cluster
> into managed RDS, two identity-minted paths replacing every static
> credential (OIDC for CI, IRSA for pods), and two isolated Mumbai clusters
> connected only by a registry and a pipeline.
>
> Companion docs:
> - `internal/design_evolution/Phase10_Project_System_Design_Evolution.md` —
>   what each deployment component does (application view).
> - `internal/Infra_design_evolution/Phase9_Infra_design_evolution.md` —
>   the starting topology this phase builds on (runtime + test plane).

---

## Phase 10 — Cloud Deployment & Infrastructure

| Sub-task | Component | Infra Impact |
|---|---|---|
| P10-1 | Container images + worker | The build topology: multi-stage Dockerfiles (builder discarded), **three images** (api / ui / worker) from one base, `.dockerignore` as the secret firewall; compose gains a **fourth service** (`worker`) and a second `DATABASE_URL` consumer; `requirements-prod.txt` shrinks the runtime supply chain |
| P10-2 | Kubernetes manifests | The runtime becomes **declarative**: namespace, ClusterIP Services (internal DNS), label-selector routing, Ingress path routing (`/api` → api with prefix rewrite, `/` → ui), the migration Job in the release path, probes wired to the Phase 8 health endpoints |
| P10-3 | CI/CD pipeline | A new **release plane** between git and the clusters: GitHub-runners → OIDC → ECR → `kubectl apply` per overlay; the deploy order (migrate → rollout → wait → smoke) is fixed in YAML |
| P10-4 | Secrets provider | The config plane changes shape: the vault becomes a **runtime network dependency** (pod → Secrets Manager, identity-minted via IRSA); env vars still win; tests stay offline by the `none` default |
| P10-5 | AWS infrastructure | The real topology: one VPC in `ap-south-1`, **two EKS clusters**, **two RDS instances off-cluster**, the ALB ingress controller + cert-manager, the IAM OIDC provider, and staging/production overlays as the per-environment wiring diff |

**The headline:** Phase 10 is where the topology *stops being a developer's
machine*. The Phase 5 wiring rules survive every move — **one direction of
travel (browser → ingress → ui → api → db), one funnel per hop (UI talks
REST only; only the API talks to the database and OpenAI), secrets never
in a wire-visible place** — but the *machinery* of each rule is swapped:
Docker DNS → Kubernetes Service DNS; published ports → ClusterIP + Ingress;
`env_file: .env` → identity-minted vault fetches; manual `docker compose
up` → OIDC-authenticated pipeline; one machine → two isolated regional
clusters. And the API's long-promised statelessness becomes load-bearing:
a **worker container** now owns orphan-run recovery, so the API replicas
are interchangeable and any of them can die mid-run without losing work.

---

## Starting Point — Topology at End of Phase 9

Three containers on the Compose default bridge network; the test plane
beside them proves everything; **nothing deploys, nothing scales, and the
"worker nodes" CLAUDE.md always promised do not exist yet** — agent runs
are still in-process background tasks of the API.

```mermaid
graph TB
    Browser["Browser (user)"]

    subgraph Net ["Docker Compose default bridge network — unchanged since Phase 5"]
        subgraph UIC ["agentforge-ui — streamlit :8501"]
            Client["APIClient → http://api:8000"]
        end
        subgraph APIC ["agentforge-api — uvicorn :8000"]
            Routers["routers · JWT · RBAC"]
            BG["agent runs = in-process\nFastAPI background tasks ★\n(die with the process)"]
            Exec["AgentExecutor + PHIMasker"]
        end
        subgraph DBC ["agentforge-db — postgres :5432"]
            Tables["8 tables · pgdata volume"]
        end
    end

    OpenAI["OpenAI API (HTTPS :443)\nmasked text only — ONLY egress"]
    EnvFile[".env file\nenv_file: .env on api + ui\nDATABASE_URL · SECRET_KEY ·\nOPENAI_API_KEY — plaintext"]

    Gap1["NO images in a registry —\nbuilt locally, never shipped"]
    Gap2["NO orchestrator — 1 process\nper tier, no replicas, no restart\nbeyond 'unless-stopped'"]
    Gap3["NO ingress — ports published\nraw (5432/8000/8501), no TLS,\nno path routing"]
    Gap4["NO worker role — API is\nthe only run executor"]

    Browser --> Client --> Routers
    Routers --> Tables
    Exec --> OpenAI
    BG --> Exec
    EnvFile -.-> APIC
    Gap1 & Gap2 & Gap3 & Gap4 -.-> Net

    style UIC fill:#d4edda
    style APIC fill:#e2e3f5
    style DBC fill:#d4edda
    style EnvFile fill:#fff3cd
    style Gap1 fill:#f8d7da
    style Gap2 fill:#f8d7da
    style Gap3 fill:#f8d7da
    style Gap4 fill:#f8d7da
```

**Key facts inherited:**

- `docker-compose.yml`: three services (`postgres` 16-alpine + `pgdata`
  volume, `api` from the single dev `Dockerfile`, `ui` same image with a
  Streamlit `command:`), three published ports, Docker's built-in DNS
  (`api`, `postgres` as hostnames), one egress (api → OpenAI).
- The wiring *rules* are correct and Phase-9-certified: ui never touches
  the db; only the api holds a `DATABASE_URL`; only the api egresses to
  OpenAI through the masking funnel. Phase 10's job is to change the
  *machinery* without touching the *rules*.
- The test plane (Phase 9) stays exactly as is — Phase 10 adds zero test
  infra; the new deployment artefacts get their own audit suite
  (`test_cloud_deploy.py`) reading files, not networks.

**What Phase 10 must add:**

| Gap | Fixed by |
|---|---|
| Nothing shippable — code only runs where it was built | Multi-stage images → ECR registry (P10-1, P10-5) |
| API runs die with the process; no worker role exists | `app/worker.py` + worker image/service (P10-1) |
| One process per tier, no scaling, manual restarts | Kubernetes Deployments: replicas, rolling updates, probes (P10-2) |
| Published ports = direct exposure, no TLS, no routing | ClusterIP Services + Ingress with path rules (P10-2, P10-5) |
| Every release is a human with SSH access | OIDC-authenticated pipeline, fixed deploy order (P10-3) |
| Secrets ride `env_file` and could ride an image | Vault + IRSA/OIDC identity, `.dockerignore`, fail-fast (P10-4) |
| One environment, one machine, data location undefined | Two clusters + two RDS in `ap-south-1` (P10-5) |

---
### 10.1 — After P10-1 · Three Images from One Base + the Fourth Container

**What changed infrastructurally**

- **The build topology becomes multi-stage** — `Dockerfile.api` compiles
  dependencies in a `builder` stage (gcc + libpq + venv), then copies
  only the finished venv + `app/` + `alembic/` into a slim `python:3.11-
  slim` runtime stage (`agentforge-api-base`) running as a **non-root
  user** with a built-in `HEALTHCHECK` against `/health` every 30 s. The
  builder stage — and its compilers — are discarded; what ships is the
  runtime stage alone.
- **One base, three personalities** —
  - `Dockerfile.api` → runtime stage `agentforge-api-base`, `CMD uvicorn`.
  - `Dockerfile.ui` → its own two-stage build that copies **only `ui/`**;
    backend code, migrations and secrets cannot physically be in this
    image. It reaches the API solely via the `API_BASE_URL` env var.
  - `Dockerfile.worker` → `FROM agentforge-api-base` (zero rebuild, zero
    drift), sets `WORKER_MODE=1`, **exposes no port**, runs
    `python -m app.worker`.
- **`.dockerignore` is the secret firewall** — blocks `.env`, `.env.*`
  (except `.env.example`), `*.pem`, `*.key`, `credentials.json`, plus
  `tests/`, `internal/`, docs and VCS folders from the build context, so
  no secret can enter an image *layer* even by accident.
- **`requirements-prod.txt`** — the runtime-only dependency list (pytest
  and friends removed): smaller images, smaller supply chain inside the
  cloud.
- **`docker-compose.yml` grows a fourth service** — `worker`:
  `depends_on: api`, its own `DATABASE_URL` (the **second consumer** of
  the database — new in the wiring), `WORKER_MODE=1`,
  `WORKER_POLL_INTERVAL=5`, **no published port** (it terminates nothing;
  it only talks to the database).
- **`app/worker.py` reuses the existing seam** — it re-drives
  `AgentLog` rows stuck in `running` past the grace period through
  `_execute_agent`, *the exact code path the API's background task uses*.
  No new executor, no new queue infrastructure: the Phase 4/8 contract
  (AgentLog written *before* execution) already made the database the job
  table.

**Key infra decisions**

1. **Compilers never travel with the product** — the final image has no
   toolchain, no tests, no docs: a smaller attack surface *and* a smaller
   pull from the registry on every release.
2. **The worker is a mode, not a fork** — same base image, same venv,
   same code; `WORKER_MODE=1` swaps the entrypoint. When a real queue
   (Celery/Redis) arrives, only the `CMD` changes — the wiring of
   *what the worker talks to* (just the database) stays.
3. **No port is the point** — the worker publishes nothing because it
   serves nothing. On the network diagram it is a pure database client,
   which keeps the "only the API serves traffic" rule unbroken even
   though the worker now also reads the database.
4. **Image contents enforce the architecture rules** — the UI image
   literally cannot contain backend code (the REST-only rule), and the
   `.dockerignore` literally cannot let a `.env` into a layer (the
   secrets rule). Conventions became physics.

```mermaid
graph TB
    subgraph Build ["BUILD TOPOLOGY (P10-1)"]
        CTX["build context\n(.dockerignore strips .env ·\nkeys · tests/ · internal/ · docs)"]
        BLD["builder stage\npip install → venv\n(DISCARDED — compilers stay behind)"]
        BASE["agentforge-api-base\nslim runtime · non-root ·\nHEALTHCHECK /health · 30s"]
        CTX --> BLD --> BASE
        BASE -->|"FROM — no rebuild"| WST["worker stage\nWORKER_MODE=1 · no EXPOSE"]
        BASE -->|"--target runtime"| AST["api stage\nCMD uvicorn app.main:app"]
        CTX --> UST["ui build\nCOPY ui/ ONLY"]
    end

    AST --> APIIMG["agentforge-api image"]
    WST --> WKCIMG["agentforge-worker image"]
    UST --> UIIMG["agentforge-ui image"]

    subgraph Compose ["COMPOSE STACK — 4 services, 3 published ports (P10-1 delta)"]
        DB2["postgres :5432\npgdata volume"]
        APIC2["api :8000\nenv_file: .env ·\nDATABASE_URL → @postgres"]
        UIC2["ui :8501\nAPI_BASE_URL=http://api:8000"]
        WRKC["worker ★ NEW\nno port · WORKER_MODE=1 ·\nDATABASE_URL → @postgres"]
    end

    APIIMG -.-> APIC2
    WKCIMG -.-> WRKC
    UIIMG -.-> UIC2
    APIC2 -->|"run_agent: writes AgentLog\nstatus='running' FIRST"| DB2
    WRKC -->|"polls every 5s: rows stuck\n'running' past grace → re-drive\nvia _execute_agent (same path)"| DB2
    APIC2 --> DB2
    UIC2 -->|"REST only"| APIC2

    style Build fill:#cce5ff
    style Compose fill:#d4edda
    style WRKC fill:#e2d9f3
    style DB2 fill:#d4edda
```

---

### 10.2 — After P10-2 · Kubernetes: Services, Selectors and the Ingress

**What changed infrastructurally**

- **Docker DNS is replaced by Kubernetes Service DNS** — each tier gets a
  `ClusterIP` Service (`agentforge-api:8000`, `agentforge-ui:8501`)
  backed by **label selectors** (`app.kubernetes.io/component: api|ui`).
  No published ports for the internal tiers; pods are reachable only
  inside the cluster by Service name — the same "container names as
  hostnames" ergonomics as Compose, now with load-balancing across
  replicas built in.
- **The Ingress becomes the single front door** — `k8s/60-ingress.yaml`
  routes by *path*: `/api` (Prefix) → `agentforge-api:8000` with the
  prefix rewritten away (the routers are mounted at `/`, `/auth`,
  `/agents`…), `/` (Prefix) → `agentforge-ui:8501`. TLS termination and
  the http→https redirect are controller concerns (nginx annotations;
  the cloud LB + cert-manager take over in P10-5). The raw published
  ports of the compose era (5432/8000/8501 straight to the host) are
  gone.
- **Health endpoints become load-bearing wiring** — the Phase 8 probes
  are now consumed by the orchestrator: `livenessProbe → /health`
  (deliberately **never touches the DB** — a database blip must not
  restart healthy pods in a loop) and `readinessProbe → /ready` (checks
  the DB — an unready pod gets no traffic until it recovers). The UI uses
  Streamlit's `/_stcore/health`. The worker has **no probes** — it serves
  nothing, so there is nothing to probe.
- **The migration Job enters the release path** — `90-migrate-job.yaml`:
  a run-to-completion pod (`restartPolicy: Never`, TTL-cleaned) running
  `alembic upgrade head` **before** any rollout. Because production sets
  `APP_ENV=production` (which disables auto-create-tables — the Phase 2
  rule), this Job is the *only* way the schema changes: forgetting it is
  structurally impossible inside the pipeline.
- **Secrets are absent by construction** — the Kustomize root lists every
  resource **except** the Secret (`20-secret.example.yaml` is a template;
  the real file is git-ignored and P10-4's IRSA path removes even the
  `secretRef`). The ConfigMap carries non-secret config only — asserted
  by `test_cloud_deploy.py`.

**Key infra decisions**

1. **Selectors, not positions** — pods are found by labels, never by
   identity or IP; a replaced pod is picked up the instant it is Ready.
   Statelessness (any API replica serves any request) is what makes
   2-replica rolling updates with `maxUnavailable: 0` safe: new pods are
   Ready *before* old pods stop — zero-downtime by construction.
2. **The database leaves the topology** — there is no `postgres` pod in
   `k8s/` at all. The compose database becomes a managed off-cluster
   dependency reached by `DATABASE_URL` (P10-5: RDS). Fewer moving parts
   inside the cluster, backups/MultiAZ handled by the managed service.
3. **One front door, two back doors inside** — browsers and API clients
   hit only the Ingress; the UI→API hop and the API→DB hop happen on
   cluster-internal DNS only. The external surface is one hostname with
  TLS — the rule "the platform is reached one way" now holds even in
   the cloud.
4. **Migration is a gate, not a ritual** — the Job's completion is a
   precondition (`kubectl wait --for=condition=complete`) for the rollout
   in the pipeline; the order migrate→rollout→verify lives in YAML, not
   in someone's memory.

```mermaid
graph TB
    Users(["Browsers / API clients"])

    subgraph Cluster ["EKS CLUSTER — namespace 'agentforge' (P10-2)"]
        ING["Ingress 'agentforge'\n(path routing + TLS at controller)\n/api → api svc (rewrite)\n/ → ui svc"]

        subgraph SvcLayer ["ClusterIP Services — internal DNS + label selectors"]
            ASVC["agentforge-api :8000\nselector: component=api\n(L4 load-balance across replicas)"]
            USVC["agentforge-ui :8501\nselector: component=ui"]
        end

        subgraph Pods ["Pods (found by labels, not identity)"]
            P1["api pod ×2\nuvicorn :8000\nliveness /health (no DB) ·\nreadiness /ready (checks DB)\nnon-root · caps dropped"]
            P2["ui pod ×2\nstreamlit :8501\n/_stcore/health probe\nAPI_BASE_URL → http://agentforge-api:8000"]
            P3["worker pod ×1\nno Service · no probes ·\nWORKER_MODE=1"]
            MJ["migrate Job (P10-2)\nalembic upgrade head ·\nrestartPolicy: Never ·\nruns BEFORE rollout · idempotent"]
        end

        CM["ConfigMap — non-secret config\n(DEBUG · retention · worker tuning)"]
        RDS["RDS PostgreSQL (off-cluster)\nreached by DATABASE_URL —\nno postgres pod in the cluster"]

        ING -->|"path: /api (prefix rewritten)"| ASVC --> P1
        ING -->|"path: /"| USVC --> P2
        P2 -->|"REST only — internal DNS"| ASVC
        P1 & P3 & MJ -->|"5432"| RDS
        P1 & P2 & P3 -.-> CM
    end

    style Cluster fill:#d4edda
    style ING fill:#cce5ff
    style RDS fill:#e2d9f3
    style MJ fill:#fff3cd
```

---
### 10.3 — After P10-3 · The Release Plane (GitHub → ECR → Clusters)

**What changed infrastructurally**

- **A new machine joins the topology** — GitHub-hosted runners execute
  `.github/workflows/deploy.yml` on every push to `main`. This is the
  first infra component that is *not ours*: an external build fleet with
  its own identity, minted per-run.
- **OIDC replaces every static key** — the runner requests GitHub's
  signed identity token (`id-token: write`) and **assumes an IAM role**
  (`ACTIONS_ROLE_ARN`). The role is trust-policed to this repo
  (`repo:AgentForge/AgentForge:*`). There is **no AWS access key stored
  in GitHub, on a laptop, or anywhere** — the credential exists for the
  duration of one job and is then worthless.
- **ECR becomes the only artefact channel** — all three images are built
  (buildx, `type=gha` cache) and pushed to the private, encrypted Mumbai
  registry, tagged **commit SHA + `main`**. Clusters pull from ECR;
  nothing is `docker save`d, nothing is built on a cluster node.
- **The deploy order is fixed in YAML** — per environment: `kustomize`
  points the overlay at the new images → `kubectl apply` → **migrate Job
  → `kubectl wait --for=condition=complete`** → `kubectl rollout status`
  for api/ui/worker (300 s each) → **smoke test**: a throwaway pod curls
  `/health` *inside* the cluster. `concurrency: deploy-<ref>` with
  `cancel-in-progress: false` serialises releases — two pushes can never
  interleave half-deploys.
- **The promotion rule is mechanical** — `promote-production` runs only
  after a successful staging deploy (or a manual dispatch with required
  reviewers on the production environment), and re-points the production
  overlay at **the same image reference/digest staging is running** —
  production is never rebuilt, never re-tagged.

**Key infra decisions**

1. **Identity is minted, never stored** — OIDC (CI) and IRSA (pods,
   P10-4) are the same idea twice: a component proves *who it is* to AWS
   per-run. The class of incident "leaked deploy key" is designed out —
   there is no key.
2. **"Deployed" means "proven answering"** — the in-cluster smoke test
   is the pipeline's last step; a rollout that starts but never serves
   fails the pipeline. The pipeline reports what the cluster *did*, not
   what it was asked to do.
3. **One artefact, two environments** — staging and production differ in
   *overlay* (config, domain, resources), never in *artefact*. Combined
   with the promote rule, "works in staging" becomes a statement about
   the same bytes running in production.
4. **The runner needs cluster reach, nothing more** — the deploy job's
   only powers are `kubectl` against the staging/production endpoints
   (via the assumed role's kubeconfig); it cannot read secrets, cannot
   touch the database directly.

```mermaid
graph TB
    Dev["git push to main\n(Phase 9 suite green — gate)"]

    subgraph Runner ["GitHub-hosted runner (external build fleet)"]
        OIDC["request GitHub OIDC token\n→ assume ACTIONS_ROLE_ARN\n(repo-policed trust —\nno static key anywhere)"]
        BUILD["buildx (gha cache)\n3 images → push to ECR\ntags: SHA + main"]
        OIDC --> BUILD
    end

    ECR["ECR — Mumbai\nprivate · encrypted ·\nlifecycle: last 20"]

    subgraph DeployJ ["deploy job (per environment)"]
        KUZ["kustomize edit set image\n→ overlay points at new tag"]
        MIGW["apply → migrate Job →\nkubectl wait --for=condition=complete"]
        ROLL["rollout api · ui · worker →\nkubectl rollout status (300s)"]
        SMOKE["smoke: throwaway pod\ncurls /health in-cluster"]
        KUZ --> MIGW --> ROLL --> SMOKE
    end

    SCL3["STAGING EKS"]
    PCL3["PRODUCTION EKS\npromote-production job —\nsame digest, gated\n(manual dispatch + reviewers)"]

    Dev --> Runner --> ECR
    BUILD --> DeployJ
    DeployJ -->|"staging"| SCL3
    SCL3 ==>|"successful — promotes THE SAME artefact"| PCL3
    ECR -.->|"pull"| SCL3 & PCL3

    style Runner fill:#cce5ff
    style DeployJ fill:#cce5ff
    style ECR fill:#e2d9f3
    style SCL3 fill:#fff3cd
    style PCL3 fill:#d4edda
```

---

### 10.4 — After P10-4 · The Secrets Path (Pods That Pull Their Own Keys)

**What changed infrastructurally**

- **The vault becomes a runtime network dependency** — at startup, each
  pod (api, worker, migrate Job) resolves `SECRET_PROVIDER` (default
  `none`) and, when `aws`, opens an HTTPS connection from *inside the
  cluster* to **AWS Secrets Manager** (`ap-south-1`) and fetches one JSON
  bundle (`AWS_SECRETS_ARN`). The ConfigMap now carries only the bundle's
  *address* — knowing which bank holds the locker is not the combination.
- **IRSA: the pod proves who it is** — each workload has a Kubernetes
  ServiceAccount annotated with an IAM role ARN; the cloud's web-identity
  webhook projects a short-lived OIDC token into the pod, the AWS SDK
  exchanges it for scoped credentials. **The permission travels with the
  identity, not with a file**: the staging cluster's role can read only
  the staging bundle, the production role only the production bundle.
- **Env still wins, vault fills gaps** — `load_secrets()` fetches only
  fields that are empty or still placeholders; an explicit env var
  (local override, `kubectl set env` debugging) is never clobbered. The
  resolution order makes the escape hatch safe.
- **Fail-fast is a wiring choice** — in `APP_ENV=production`, a vault
  that cannot be reached **crashes the pod** (restart-loop, loudly
  visible) instead of letting it boot with placeholder credentials. In
  development it warns and continues.
- **Lazy SDK imports keep the test plane offline** — `boto3` /
  `azure-keyvault-secrets` are imported *inside* provider methods; with
  `SECRET_PROVIDER=none` (the tested default) the whole cloud path — and
  its network dependency — is never entered. The Phase 9 test plane is
  untouched by P10-4.
- **The CSI alternative** — `k8s/21-secrets-manager.yaml` documents the
  other delivery: the Secret Sync provider mounts the bundle as a file
  (never visible in `kubectl describe pod`); the app reads the file.
  Both paths keep values out of git, images and env dumps; IRSA is the
  primary because the credential is short-lived and per-identity.

**Key infra decisions**

1. **Pull, not push** — the platform never writes secrets into env
   files, ConfigMaps or pod specs; the pod fetches its own bundle at
   startup. A secret's blast radius is therefore exactly one identity in
   one cluster, for the lifetime of one token.
2. **One bundle per environment** — `agentforge/app/staging` and
   `agentforge/app/production` are separate ARNs with separate IAM
   readers: the staging vault is unreachable from the production
   cluster, and staging credentials are useless anywhere else.
3. **Crash beats corrupt** — booting with a placeholder `SECRET_KEY`
   would silently accept forged JWTs; booting with a wrong
   `DATABASE_URL` would write to the wrong database. The fail-fast rule
   converts both into a loud, restart-looping pod that is impossible to
   miss.
4. **The cloud stays optional** — `none` is the default provider and the
   tested one; no SDK import, no network, no key — the 850-test suite
   runs identically with or without the cloud installed.

```mermaid
graph TB
    subgraph Cluster2 ["EKS cluster (staging OR production)"]
        SA["ServiceAccount per workload\nIRSA annotation:\namazonaws.com/role-arn →\niam-reader-staging | -production"]
        POD["pod starts\n(projected web-identity token —\nshort-lived, minted by the cloud)"]
        PROV["app/secrets.py\nSECRET_PROVIDER: none (default) |\naws | azure — lazy SDK imports"]
        CM2["ConfigMap — ADDRESS only:\nAWS_SECRETS_ARN · AWS_REGION\n(no values, ever)"]
        SETT["Settings filled:\nDATABASE_URL · SECRET_KEY ·\nOPENAI_API_KEY\n(env vars always win —\nvault fills empty fields only)"]
        SA --> POD --> PROV --> SETT
        CM2 -.-> PROV
    end

    ASM2["AWS Secrets Manager (ap-south-1)\nagentforge/app/staging ·\nagentforge/app/production\n(separate ARNs, separate readers)"]

    Fast2["production + vault unreachable\n→ crash-loop (fail-fast)\nnever boot on placeholders"]

    POD -->|"HTTPS, identity-minted creds"| ASM2
    Fast2 -.-> PROV

    TEST2["test plane (Phase 9)\nSECRET_PROVIDER=none →\nno SDK import, no network —\nvault path never entered"]

    style Cluster2 fill:#d4edda
    style ASM2 fill:#fff3cd
    style Fast2 fill:#f8d7da
    style TEST2 fill:#cce5ff
```

---
### 10.5 — After P10-5 · The Real Topology: Two Clusters, One Region

**What changed infrastructurally**

- **`deploy/k8s/bootstrap/` — the cloud exists as scripts** — sourced
  through a shared `env.sh` (one place for every knob: account, region
  `ap-south-1`, names, instance classes):
  - `00-ecr.sh` — three private encrypted ECR repos with a `last-20-
    images` lifecycle policy (the registry tidies itself).
  - `10-cluster.sh` — one VPC, public+private subnets, **two EKS
    clusters** (`agentforge-staging` — one small node group;
    `agentforge-production` — **multi-AZ**, 3 nodes), plus the **IAM OIDC
    provider** and the two IAM roles (CI deploy + pod IRSA) that P10-3/4
    authenticate through.
  - `20-database.sh` — **two RDS PostgreSQL instances** (staging
    `db.t4g.micro`; production `db.t4g.small` + `MultiAZ`), placed in the
    clusters' subnets, **not publicly reachable**, auto-minor-upgrade on.
    The compose `postgres` container's role, now managed and off-cluster.
  - `25-secrets.sh` — generates `DATABASE_URL` + `SECRET_KEY`, writes
    them into the two Secrets Manager bundles, attaches bundle-read
    policies to the IRSA roles — the vault the pods pull from (P10-4).
  - `30-ingress.sh` — the **AWS Load Balancer Controller** (its own IRSA
    role + Helm chart) and **cert-manager + ClusterIssuer**: TLS is now
    issued and renewed automatically at the cluster's front door.
  - `40-deploy.sh` — the first-launch full deploy: migrate Job → wait →
    rollout (the same order the pipeline enforces forever after).
- **The overlays are the per-environment wiring diff** —
  `deploy/overlays/staging|production/` each set namespace, images and
  patch files: `patch-configmap.yaml` (staging `DEBUG=true`,
  `DATA_RETENTION_DAYS=30`; production `DEBUG=false`, WARNING logs,
  **365 days** — the DPDP retention decision as a number) and
  `patch-domain.yaml` (`staging.agentforge.example.com` /
  `app.agentforge.example.com` + TLS issuer annotations). Same base
  manifests, two wirings — the diff *is* the environment.
- **`tests/test_cloud_deploy.py` audits the topology as code** — the
  deployment layer's own exam: multi-stage `Dockerfile.api`, `app/worker.
  py` exists, `deploy.yml` has the promote job, **the secret template is
  NOT in the Kustomize resources**, namespace/API/Job/Ingress all
  present, production keeps its ConfigMap patch, **the base ConfigMap
  carries no secret-looking keys**, `SECRET_PROVIDER` defaults `none`.
- **`deploy/README.md`** — the runbook: prerequisites, the 30-minute
  first-launch order, the daily update flow, and the staging vs
  production comparison table.

**Key infra decisions**

1. **India region, end to end** — every component pinned `ap-south-1`:
   ECR, EKS, RDS, Secrets Manager, the LB. The Phase 8 DPDP decision
   ("data stays in India") is now a *topology fact*, not a policy
   document: there is no non-India component in the path.
2. **Two clusters, not two namespaces** — staging and production share
   the VPC but nothing else: separate node groups, separate RDS, separate
   vault bundles, separate domains, separate IRSA readers. A staging
   misconfiguration cannot reach production wiring even by typo.
3. **The database is managed and unreachable from outside** — RDS sits
   in private subnets with no public endpoint; only cluster-internal
   pods can reach it on 5432. The compose-era published `5432:5432`
   (reachable from the host and anything on the network) is gone for
   good.
4. **TLS is automated infrastructure** — cert-manager + the ClusterIssuer
   issue and renew certificates at the LB; `ssl-redirect` is annotated on
   the Ingress. No manual certificate ever touches a server.
5. **The topology is audited by tests** — `test_cloud_deploy.py` reads
   the *files*, asserts every rule, and runs offline with the rest of
   the suite. Deleting the migration Job or leaking a secret-looking key
   into the base ConfigMap fails CI instead of causing an outage.

```mermaid
graph TB
    Users2(["Users — India"])

    subgraph VPC ["VPC — ap-south-1 (Mumbai) · DPDP: data stays in region"]
        subgraph Pub ["Public subnets"]
            ALB["AWS Load Balancer Controller\n(ALB ingress class — 30-ingress.sh)\n+ cert-manager ClusterIssuer\n(TLS issued & renewed)"]
        end

        subgraph STG2 ["STAGING plane"]
            SCL4["EKS agentforge-staging\n1× node group\n(DEBUG=true · retention 30d)"]
            SRDS["RDS PostgreSQL\ndb.t4g.micro · single-AZ ·\nprivate subnets — no public endpoint"]
            SVB["Secrets bundle:\nagentforge/app/staging\n(IRSA reader: staging only)"]
            SDOM["staging.agentforge.example.com"]
        end

        subgraph PRD2 ["PRODUCTION plane"]
            PCL4["EKS agentforge-production\nmulti-AZ · 3 nodes\n(INFO/WARNING · retention 365d)"]
            PRDS["RDS PostgreSQL\ndb.t4g.small · MultiAZ ·\nprivate subnets ·\nauto-minor-upgrade"]
            PVB["Secrets bundle:\nagentforge/app/production\n(IRSA reader: production only)"]
            PDOM["app.agentforge.example.com"]
        end

        ECR3["ECR ×3 (encrypted)\nlast-20 lifecycle"]
        OIDCP["IAM OIDC provider\n(GitHub CI role + pod IRSA roles\n+ LB controller role —\nzero static credentials)"]
    end

    GHA3["GitHub Actions runner\n(OIDC → deploy role — P10-3)"]

    Users2 -->|"HTTPS 443"| ALB
    ALB --> SDOM --> SCL4
    ALB --> PDOM --> PCL4
    SCL4 --> SRDS
    PCL4 --> PRDS
    SVB -.->|"IRSA pull"| SCL4
    PVB -.->|"IRSA pull"| PCL4
    GHA3 --> ECR3 --> SCL4 & PCL4
    OIDCP -.->|"minted identities"| GHA3
    GHA3 ==>|"promote: same digest"| PCL4

    style STG2 fill:#fff3cd
    style PRD2 fill:#d4edda
    style ECR3 fill:#cce5ff
    style OIDCP fill:#e2d9f3
```

---

## Final Design — End of Phase 10

The complete cloud topology: the Phase 5 wiring rules (one direction, one
funnel per hop, secrets never in a wire-visible place) preserved exactly,
with every piece of machinery upgraded — and a worker role that finally
makes the API's statelessness real.

```mermaid
graph TB
    Users3(["Browsers / API clients — HTTPS only"])

    subgraph Cloud ["AWS ap-south-1 — Mumbai (all components, all data)"]
        LB["ALB (Ingress) — app.agentforge.example.com\nTLS via cert-manager · ssl-redirect\n/api → api svc (rewrite) · / → ui svc"]

        subgraph ProdCluster ["PRODUCTION EKS — multi-AZ"]
            UIS["ui svc ← 2 pods\nstreamlit · REST-only to api"]
            APIS["api svc ← 2 pods\nuvicorn · /health+/ready ·\nnon-root · limits ·\nRollingUpdate maxUnavailable=0"]
            WRP["worker pod ×1\nno port · WORKER_MODE=1 ·\norphan-run recovery"]
            MIG2["migrate Job\nalembic upgrade head —\nbefore every rollout"]
        end

        RDS3["RDS PostgreSQL MultiAZ\nprivate subnets — cluster-internal only"]
        VAULT3["Secrets Manager\nagentforge/app/production\n(IRSA — short-lived identity creds)"]
        CM3["ConfigMap — addresses & non-secret config\nretention 365d · worker tuning"]
        ECR4["ECR ×3 — encrypted\nlast-20 lifecycle"]
    end

    OAI4["OpenAI API — ONLY egress\n(masked payloads — Phase 6 shield)"]
    GHA4["GitHub Actions (P10-3)\nOIDC → ECR → staging →\npromote same digest → production"]
    StgMirror["STAGING EKS — mirror topology\n(DEBUG · retention 30d · own RDS +\nvault bundle + domain)"]

    Users3 --> LB --> UIS & APIS
    UIS -->|"internal DNS — REST only"| APIS
    APIS --> RDS3
    WRP --> RDS3
    MIG2 --> RDS3
    APIS & WRP --> VAULT3 & CM3
    APIS --> OAI4
    ECR4 -.->|"images"| ProdCluster
    GHA4 --> ECR4
    GHA4 -->|"deploys"| StgMirror
    GHA4 ==>|"promote"| MIG2

    style Cloud fill:#d4edda
    style ProdCluster fill:#cce5ff
    style StgMirror fill:#fff3cd
    style RDS3 fill:#e2d9f3
    style VAULT3 fill:#fff3cd
    style OAI4 fill:#f8d7da
```

**ASCII topology (end of Phase 10):**

```
┌────────────────────────────────────────────────────────────────────────┐
│  AWS ap-south-1 (Mumbai) — every component, every byte of data         │
│                                                                        │
│  Users ──HTTPS──► ALB Ingress (TLS: cert-manager)                      │
│                     │  /api → api svc (prefix rewritten)               │
│                     │  /    → ui svc                                   │
│   ┌─────────────────┴──────────── PRODUCTION EKS (multi-AZ) ──────┐    │
│   │  ui ×2 ──REST──► api ×2 (uvicorn :8000, stateless)            │    │
│   │                         │            ▲                        │    │
│   │  worker ×1 (no port) ───┤            │ /health /ready probes  │    │
│   │  migrate Job (once/rel) │            │                        │    │
│   └─────────────────────────┼─────────────────────────────────────┘    │
│                             ▼ 5432 (private subnets only)              │
│                     RDS PostgreSQL (MultiAZ)                           │
│                                                                        │
│   ECR ×3 ◄── GitHub Actions (OIDC, no static keys)                     │
│                │ build → push → deploy STAGING ──► promote (same       │
│                │                                  digest) ► PRODUCTION │
│   Secrets Manager: staging bundle / production bundle (IRSA pull)      │
│   STAGING EKS: mirror topology — DEBUG, retention 30d, own RDS,        │
│                own vault bundle, own domain                            │
│                                                                        │
│  Only egress: api/worker → OpenAI (masked payloads)                    │
└────────────────────────────────────────────────────────────────────────┘
```

**Key wiring facts:**

- **The rules survived the lift** — browser → ingress → ui → api is the
  only external path (the UI still never touches the database); the api
  and worker are the only database clients; OpenAI remains the *only*
  egress and only ever receives masked text.
- **The worker closes the last in-process hole** — agent runs are no
  longer bound to the API process: any replica schedules, the worker
  recovers, the database records. "Agent execution may be distributed
  across worker nodes" (CLAUDE.md) is now literally true.
- **Zero static credentials in the topology** — OIDC for the pipeline,
  IRSA for pods, web-identity tokens for the LB controller; every AWS
  identity is minted per-run and scoped per-environment.
- **The registry is the only artefact channel** — clusters pull from
  ECR; production runs the same digest staging ran; nothing is built on
  a node, nothing is copied by hand.
- **The test plane is untouched** — Phase 9's verification topology runs
  exactly as before (`SECRET_PROVIDER=none`, lazy SDKs); the new
  deployment layer adds one *file-reading* audit suite
  (`test_cloud_deploy.py`), not a new runtime dependency.
- **One residual gap, assigned** — bootstrap scripts are run by hand on
  first launch (`deploy/README.md` runbook); converting them to
  Terraform/CDK is the natural next infrastructure step, and the
  overlays + pipeline are already structured to consume them unchanged.

---

## What Phase 10 Enables (Infrastructure View)

```
Local (P10-1):    compose — 4 services (api · ui · worker · postgres),
                  3 images from one base, .dockerignore firewall

Cloud (P10-5):    ap-south-1 — ALB → (ui ×2 → api ×2 → RDS) + worker ×1
                  + migrate Job · two isolated planes · one registry ·
                  one pipeline · zero static keys · data in India

Release path:     git push → OIDC build → ECR → staging (migrate →
                  rollout → smoke) → promote same digest → production
```

The infrastructure story of Phase 10 is *the lift without the rewrite*:
every wiring rule drawn in Phase 5 — direction of travel, one funnel per
hop, one egress, secrets never in a wire-visible place — is still
literally correct at the end of the phase; what changed is the machinery
under each rule (Service DNS, label selectors, Ingress path routing, RDS,
IRSA, OIDC), plus one new node in the graph (the worker) that finally
separates *scheduling* a run from *executing* one. Because the application
never learned where it runs — the rule Phase 10 set at its start — the
same images that ran on a developer's `docker-compose up` on the first
day now run, two replicas and multi-AZ, over Mumbai, behind a pipeline
that cannot ship what staging did not run.