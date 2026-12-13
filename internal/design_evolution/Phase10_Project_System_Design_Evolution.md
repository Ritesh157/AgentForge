# AgentForge — Phase 10 System Design Evolution

> **Phase 10 — Cloud Deployment & Infrastructure**
>
> Documents how the system design evolved **through each sub-task** of Phase 10.
> Start from the Phase 9 platform (a complete, verified product — 850+ tests
> green — but one that only exists as processes on a developer's machine or
> a single hand-made server, with secrets in a `.env` file, no redundancy,
> no automated releases, and no way to scale) and grow the **deployment
> layer**: containerised services, Kubernetes manifests, a stateless-worker
> recovery design, a cloud secrets provider, and a full AWS (Mumbai) setup
> with a gated CI/CD pipeline — reaching the final self-managing design at
> the end of Phase 10, where the platform runs live in India, scales by
> changing one number, and ships updates through a pipeline that physically
> cannot send untested code to production.

---

## Phase 10 — Cloud Deployment & Infrastructure

| Sub-task | Component | Responsibility |
|---|---|---|
| P10-1 | Container images + worker | Multi-stage production Docker images (API, UI, worker); the async agent-run worker (`app/worker.py`) that recovers orphaned runs; `.dockerignore` keeps tests, docs and secrets out of every image |
| P10-2 | Kubernetes manifests | The platform as code: namespace, ConfigMap, Deployments (2 API / 2 UI replicas, rolling updates, probes, resource limits, non-root), Services, Ingress, Alembic migration Job, Kustomize root |
| P10-3 | CI/CD pipeline | GitHub Actions: build → push to ECR → deploy staging → gated promotion to production; OIDC auth (no static cloud keys); migration always before rollout; smoke test after every deploy |
| P10-4 | Secrets provider | `app/secrets.py` — AWS Secrets Manager / Azure Key Vault / none; env vars always win; fail-fast in production; secret SDKs imported lazily so tests stay offline |
| P10-5 | AWS infrastructure | India region (`ap-south-1`) bootstrap: ECR, two EKS clusters, two RDS instances, secrets bundles + IRSA, load balancer; staging/production Kustomize overlays; `tests/test_cloud_deploy.py` audits every artefact |

**Result: the same proven codebase, now running as a managed cloud service —
three container images, two isolated environments, zero secrets in git, and
a release path where production only ever runs an image staging already ran.**

---

## Starting Point — Design at End of Phase 9

Phase 9 left the platform **proven but grounded**: a complete FastAPI +
Streamlit + PostgreSQL system with 852 passing tests — and none of the
machinery a live service needs.

What existed at the end of Phase 9, and what was missing:

- **Runs in one place.** `uvicorn` and `streamlit` are processes on a
  machine. One machine down = platform down. No redundancy, no scaling.
- **Secrets in a `.env` file.** `SECRET_KEY`, `DATABASE_URL` and
  `OPENAI_API_KEY` sit as plain text next to the code. One file on one
  laptop is a leak waiting to happen.
- **Releases are manual.** Updating means SSH-ing in, pulling code,
  restarting. The sequence "migrate first, then roll out, then verify"
  lives in someone's head, not in a system.
- **Agent runs die with the process.** The async run design (Phase 4/8:
  `AgentLog` written as `running` *before* execution, status updated
  after) has a hole: if the process crashes mid-run, the row stays
  `running` forever. Nothing ever picks it up again.
- **Production vs development is a convention.** `APP_ENV` switches
  behaviour, but there is no actual second environment to deploy to —
  every change goes straight to wherever the code runs.

```mermaid
graph TB
    Dev["Developer / User"]

    subgraph Machine ["One Machine (manual setup)"]
        UV["uvicorn — FastAPI API\n(agent runs as in-process\nbackground task)"]
        ST["streamlit — UI\n(REST only)"]
        ENVF[".env file\nDATABASE_URL · SECRET_KEY ·\nOPENAI_API_KEY — plain text\nnext to the code"]
    end

    PG["PostgreSQL\n(installed by hand ·\ndata retention not enforced\nby infrastructure)"]
    OAI2["OpenAI API"]

    Gap1["NO containerisation\n'works on my machine'"]
    Gap2["NO orchestrator\none process crash = outage"]
    Gap3["NO secrets manager\nplaintext .env"]
    Gap4["NO pipeline\nmanual deploys, human-ordered"]
    Gap5["NO second environment\nno staging — every change\nis a live change"]
    Gap6["ORPHANED RUNS\nprocess dies mid-run →\nAgentLog stuck 'running' forever"]

    Dev --> UV
    Dev --> ST
    UV --> PG
    UV --> OAI2
    ENVF -.->|"read at startup"| UV
    Gap1 & Gap2 & Gap3 & Gap4 & Gap5 & Gap6 -.-> Machine

    style Machine fill:#d4edda
    style ENVF fill:#fff3cd
    style Gap1 fill:#f8d7da
    style Gap2 fill:#f8d7da
    style Gap3 fill:#f8d7da
    style Gap4 fill:#f8d7da
    style Gap5 fill:#f8d7da
    style Gap6 fill:#f8d7da
```

**What's missing:** everything red/yellow. The *application* is finished;
the *service* does not exist yet. Phase 10 adds exactly that, under four
design rules:

> **1. The application never changes its behaviour to fit the cloud** —
> the same code, the same contracts; only how it is *packaged, placed and
> fed* changes.
> **2. Nothing sensitive is ever committed or baked in** — secrets live in
> a managed vault; the images and manifests carry only *addresses* of
> secrets, never values.
> **3. Production is promoted, never deployed to** — production only ever
> runs the exact artefact staging already ran.
> **4. Data stays in India** — every infrastructure component is pinned to
> `ap-south-1` (Mumbai), per the DPDP Act 2025 decision from Phase 8.

---
### 10.1 — After P10-1 · Container Images + the Worker (The Platform Becomes Portable)

**What was built** — the packaging layer, plus one genuinely new runtime
piece:

- **`Dockerfile.api`** — a **multi-stage** build:
  - *Stage 1 (`builder`)*: a throwaway workshop that installs the C
    toolchain (`gcc`, `libpq-dev`) and compiles the Python dependencies
    into a venv. This stage — and its compilers — is **discarded**.
  - *Stage 2 (`agentforge-api-base` / runtime)*: a clean
    `python:3.11-slim` image that copies only the finished venv, the
    `app/` code and the `alembic/` migrations. Runs as a **non-root
    user** (`agentforge`), with a built-in **health check** against
    `/health` every 30 s, and `uvicorn` as the entrypoint.
- **`Dockerfile.ui`** — the same two-stage pattern for Streamlit. The UI
  image ships **only `ui/`** — backend code, migrations and secrets can
  physically not be in it. It reaches the API solely through the
  `API_BASE_URL` env var (the REST-only rule, now enforced by image
  contents, not just by convention).
- **`Dockerfile.worker`** — built `FROM agentforge-api-base`, so the
  worker's dependencies are *identical* to the API's (nothing is rebuilt,
  nothing can drift). It sets `WORKER_MODE=1`, exposes **no port**, and
  runs `python -m app.worker`.
- **`app/worker.py`** — the worker entry point (NEW production code):
  seeds the template/skill registries, then polls forever. Its job is
  **orphan recovery**: `AgentLog` rows stuck in `running` past a grace
  period (`RUN_TIMEOUT_SECONDS + 60`, overridable via
  `WORKER_GRACE_SECONDS`) are re-driven through the *same* executor code
  path the API uses (`_execute_agent`), so status transitions, timeouts
  and failure recording are identical. A bad poll cycle is logged and
  swallowed — the worker never dies, the next poll retries.
- **`requirements-prod.txt`** — a runtime-only dependency list (testing
  tools removed) so production images are smaller and carry no test
  supply chain.
- **`.dockerignore`** — keeps `.git`, `tests/`, `internal/`, docs and
  — critically — `.env`, `*.pem`, `*.key`, `credentials.json` **out of
  the build context**, so no secret can be accidentally baked into an
  image layer.

**Key design decisions**

1. **Multi-stage = no tools travel with the product.** The final image
   contains no compiler, no test suite, no docs — a smaller attack
   surface and a smaller image. The workshop is torn down after the build.
2. **One base image, two personalities.** The worker reuses the API's
   runtime stage verbatim. "Same code, different mode" — the worker sets
   `WORKER_MODE=1` and skips the HTTP server entirely. When a real queue
   (Celery/Redis) arrives later, only the `CMD` changes.
3. **The database is the queue.** The worker needs no new infrastructure:
   `AgentLog` (written *before* execution — the Phase 8 rule) already is
   a job table. The worker closes Phase 4/8's crash hole: a run interrupted
   by a restart is now **recovered, not orphaned**. The contract is
   unchanged — AgentLog row before execution, terminal status committed
   after, always.
4. **Secrets cannot enter an image by accident.** `.dockerignore` blocks
   the files; the images read config from env at runtime (Phase 2 design,
   now load-bearing).

```mermaid
graph TB
    subgraph Build ["Image Build (P10-1) — multi-stage, on any Docker host"]
        B1["builder stage\ngcc + libpq + venv\n(DISCARDED after build)"]
        R1["agentforge-api-base\nslim runtime · non-root user ·\nhealthcheck /health ·\nCOPY app/ alembic/"]
        B1 -->|"venv copied forward\ncompilers stay behind"| R1
        R1 -->|"FROM (no rebuild)"| WK["worker stage\nWORKER_MODE=1 · no port\nCMD python -m app.worker"]
        R1 -->|"--target runtime"| APIIMG["agentforge-api image\nCMD uvicorn app.main:app"]
        UIIMG["agentforge-ui image\n(COPY ui/ ONLY — backend\ncannot be in it)"]
    end

    DI[".dockerignore\nblocks .env · *.pem · keys ·\ntests/ · internal/ · docs\n→ no secret can enter a layer"]
    DI -.-> Build

    subgraph Runtime ["Runtime — three containers, one database"]
        APIC["API container\n(stateless — any replica\nserves any request)"]
        WKC["Worker container\n(app/worker.py)\npolls every 5 s"]
        UIC["UI container\nAPI_BASE_URL only"]
        DBQ["PostgreSQL — AgentLog\nIS the job queue"]
    end

    APIIMG --> APIC
    WK --> WKC
    UIIMG --> UIC
    APIC -->|"writes AgentLog\nstatus='running' BEFORE exec"| DBQ
    WKC -->|"finds rows stuck 'running'\npast grace period →\nre-drives via _execute_agent\n(same code path, same contract)"| DBQ
    APIC --> DBQ
    UIC -->|"REST only"| APIC

    style Build fill:#cce5ff
    style Runtime fill:#d4edda
    style DI fill:#fff3cd
    style DBQ fill:#e2d9f3
```

---

### 10.2 — After P10-2 · Kubernetes Manifests (The Platform Becomes a Blueprint)

**What was built** — the `k8s/` directory: the whole platform described
as declarative configuration, deployable with one command
(`kubectl apply -k k8s/`):

- **`00-namespace.yaml`** — the `agentforge` namespace: every component
  lives in one isolated, quota-able, tear-down-able unit.
- **`10-configmap.yaml`** — **non-secret** configuration only
  (`APP_ENV=production`, log level, token lifetimes, run timeout, DPDP
  retention `DATA_RETENTION_DAYS=365`, worker tuning). The file's header
  states the rule: secrets *never* come from a ConfigMap.
- **`30-api.yaml`** — API Deployment + ClusterIP Service:
  - **2 replicas**, `RollingUpdate` with `maxSurge: 1, maxUnavailable: 0`
    — a new version starts *before* the old one stops; users never see a
    gap.
  - **Two probes**: `liveness → /health` (never touches the DB — a
    database blip must not restart healthy pods) and `readiness → /ready`
    (checks the DB — an unready pod gets no traffic).
  - **Security context**: `runAsNonRoot`, no privilege escalation, all
    Linux capabilities dropped.
  - **Resource requests/limits** — the scheduler knows the floor and the
    ceiling of every pod.
- **`40-worker.yaml`** — Worker Deployment: 1 replica, no Service, no
  probes (it's a background poller, not a server), `WORKER_MODE=1`.
- **`50-ui.yaml`** — UI Deployment + Service: 2 replicas, probes against
  Streamlit's `/_stcore/health`, `API_BASE_URL` pointed at the API's
  internal Service name.
- **`60-ingress.yaml`** — the single entry point: `/api` → API Service
  (prefix rewritten, since routers mount at `/`), everything else → UI.
  TLS termination and redirect are controller concerns, annotated here.
- **`90-migrate-job.yaml`** — the Alembic migration **Job**: a
  run-to-completion pod (`restartPolicy: Never`, auto-cleaned after
  10 min) that executes `alembic upgrade head` **before** any new API
  version rolls out. Idempotent — a no-op when the schema is already at
  head. This codifies "production uses Alembic only" (the Phase 2 rule)
  as infrastructure: in production `APP_ENV=production` disables
  auto-create-tables, so *this Job is the only way the schema changes*.
- **`20-secret.example.yaml` / `kustomization.yaml`** — the Secret is
  deliberately **not** in the Kustomize resource list. The real values
  file is git-ignored; the repo carries only the template, so a fresh
  clone can never accidentally commit a live secret.

**Key design decisions**

1. **Declarative, not imperative.** Nobody SSHes anywhere. The manifests
   say what the platform *is*; Kubernetes makes reality match — including
   replacing crashed pods and rolling out new versions with zero
   downtime. The blueprint is the source of truth.
2. **Liveness and readiness answer different questions.** "Are you
   alive?" (`/health`, no DB) vs "Are you ready for traffic?" (`/ready`,
   checks DB). Splitting them prevents the classic outage: a database
   hiccup restarting every healthy API pod in a loop.
3. **The migration is infrastructure, not ritual.** Because production
   disables auto-create-tables, forgetting the migration means the new
   code meets the old schema — a crash. The Job makes migration a
   *gate* in the release sequence, not a step someone remembers.
4. **Secrets are absent by construction.** The Kustomize root lists every
   resource *except* the secret; `10-configmap.yaml` carries no secret
   keys. The design doesn't trust people to keep secrets out — it makes
   the safe path the default path.

```mermaid
graph TB
    subgraph Cluster ["Kubernetes Cluster — 'agentforge' namespace (P10-2)"]
        NS["Namespace: agentforge\n(isolated · quota-able · one unit)"]

        subgraph Base ["Base manifests — k8s/ (kubectl apply -k)"]
            CM["ConfigMap\nagentforge-config\nNON-SECRET only:\nAPP_ENV=production · retention 365d ·\nworker tuning"]
            API["Deployment: agentforge-api\n2 replicas · rolling update\nmaxUnavailable=0 (zero-downtime)\nliveness /health · readiness /ready\nnon-root · caps dropped · limits"]
            WRK["Deployment: agentforge-worker\n1 replica · WORKER_MODE=1 ·\nno Service (background poller)"]
            UI["Deployment: agentforge-ui\n2 replicas · /_stcore/health probes"]
            ING["Ingress\n/api → API svc (prefix rewrite)\n/ → UI svc · TLS at controller"]
            MIG["Job: agentforge-migrate\nalembic upgrade head\nrun BEFORE rollout · idempotent"]
        end

        SVC1["Service: agentforge-api :8000\n(ClusterIP — internal only)"]
        SVC2["Service: agentforge-ui :8501\n(ClusterIP — internal only)"]
        SEC["Secret: agentforge-secrets\nNOT in kustomization resources —\nrepo has template only,\nreal file is git-ignored"]
        RDS["Managed PostgreSQL (RDS)\nNOT in this cluster —\nDATABASE_URL points at it"]

        ING --> SVC2
        ING --> SVC1
        MIG -.->|"schema updated first"| RDS
        API --> CM & SEC --> RDS
        WRK --> CM & SEC
        UI --> CM
        API -.->|"any replica serves any request\n(stateless)"| SVC1
    end

    Internet(["Users / API clients"]) --> ING

    style Base fill:#cce5ff
    style SEC fill:#fff3cd
    style RDS fill:#e2d9f3
    style NS fill:#d4edda
```

---
### 10.3 — After P10-3 · The CI/CD Pipeline (Releases Become a Machine)

**What was built** — **`.github/workflows/deploy.yml`**, the automated
release pipeline with three jobs:

- **`build`** — on every push to `main`: check out the code, authenticate
  to AWS **via OIDC** (GitHub mints a short-lived identity token; the
  workflow assumes an IAM role — **no static AWS access keys exist
  anywhere**), log in to Amazon ECR, and build + push **all three images**
  (`Dockerfile.api` twice — runtime and the worker base — plus
  `Dockerfile.ui` and `Dockerfile.worker`), tagged with both the **commit
  SHA** and `main`. GitHub Actions cache (`type=gha`) keeps rebuilds fast.
- **`deploy-staging`** — points the staging Kustomize overlay at the new
  images (`kustomize edit set image`), applies the manifests, **runs the
  migration Job and waits for it to complete** (`kubectl wait
  --for=condition=complete`), then rolls out all three Deployments and
  waits for each (`kubectl rollout status`, 300 s timeout), and finishes
  with a **smoke test**: a throwaway pod curls the API's `/health` inside
  the cluster. A bad release fails here — in staging.
- **`promote-production`** — gated: runs only after a *successful* build
  and either a successful staging deploy or an explicit manual dispatch
  (`promote_to_production: true`, with required reviewers on the
  production GitHub environment). It re-points the production overlay at
  **the same image references staging is running** — the tag resolved to
  its immutable digest — migrates, rolls out, waits, smoke tests, and
  records the promoted tag.

**Key design decisions**

1. **Production is promoted, never deployed to.** The promotion rule is
   mechanical: the production overlay is set to the *same artefact*
   staging ran — never rebuilt, never re-tagged. The class of bug "it
   worked in staging" is designed out: it is the same file.
2. **The release sequence is fixed and enforced.** Build → migrate →
   roll out → wait → smoke test, in that order, in YAML. No human
   remembers the order; the pipeline cannot skip it. Migration-before-
   rollout is asserted by tests, not by memory.
3. **OIDC, not keys.** The pipeline's AWS identity is minted per-run from
   GitHub's signed token (`id-token: write` permission). There is no
   long-lived cloud credential to steal, rotate or leak.
4. **Every deploy ends with proof.** The smoke test means "deployed"
   never means "started" — the new version must answer `/health` from
   inside the cluster before the pipeline reports success.
5. **Concurrency is serialised.** `concurrency: deploy-<ref>` with
   `cancel-in-progress: false` — two pushes in quick succession can never
   interleave half-deploys.

```mermaid
graph TB
    Push["Developer pushes to main\n(Phase 9 suite already green —\nthe gate from Phase 9)"]

    subgraph Pipe ["deploy.yml (P10-3) — three jobs, fixed order"]
        Build["build\nOIDC → AWS (no static keys) ·\nbuild 3 images (multi-stage) ·\npush to ECR ·\ntags: commit SHA + 'main'"]
        Stag["deploy-staging\nkustomize → staging overlay ·\napply manifests ·\nMIGRATE Job → wait complete ·\nrollout api/ui/worker → wait ·\nsmoke: curl /health in-cluster"]
        Prom["promote-production\nGATED: staging succeeded OR\nmanual dispatch + required reviewers ·\nsame image digest as staging ·\nmigrate → rollout → smoke"]
        Build --> Stag --> Prom
    end

    ECR["Amazon ECR (Mumbai)\nencrypted · private ·\nlast-20-images lifecycle"]
    STG["STAGING cluster\n(small, verbose, short TTL)"]
    PROD["PRODUCTION cluster\n(large, multi-AZ, protected)"]

    Push --> Build
    Build --> ECR
    Stag -->|"deploys the new tag"| STG
    Prom -->|"promotes THE SAME artefact\nnever rebuilt"| PROD
    ECR -->|"pulled by"| STG & PROD

    Fail["Any step fails →\npipeline stops red —\nnothing reaches the next\nenvironment"]
    Fail -.-> Pipe

    style Pipe fill:#cce5ff
    style STG fill:#fff3cd
    style PROD fill:#d4edda
    style ECR fill:#e2d9f3
    style Fail fill:#f8d7da
```

---

### 10.4 — After P10-4 · The Secrets Provider (The Vault Replaces the `.env` File)

**What was built** — **`app/secrets.py`** (NEW production module) and its
wiring:

- **Three providers, one interface** (`BaseSecretsProvider`):
  - `AWSSecretsProvider` — fetches one JSON bundle from **AWS Secrets
    Manager** (identified by `AWS_SECRETS_ARN`); keys are the Settings
    field names (`DATABASE_URL`, `SECRET_KEY`, `OPENAI_API_KEY`).
  - `AzureKeyVaultProvider` — one secret per field from **Azure Key
    Vault** (`SECRET_KEY` → `secret-key`), chosen by
    `AZURE_KEYVAULT_URL`.
  - `NoneProvider` — the default: no remote fetch, env/.env remains the
    only source (development and tests unchanged).
- **`load_secrets(settings)`** — applied at startup; returns the *names*
  of filled fields, **never the values** (values are never logged).
- **Resolution order: env always wins.** A field is fetched only if it is
  empty or still a placeholder — an explicit env var (local override,
  kubectl debug) is never clobbered by the vault.
- **Fail-fast in production.** If the provider is unreachable and
  `APP_ENV=production`, the error is re-raised — **the pod crashes and
  restarts instead of running with placeholder credentials**. In
  development it warns and continues.
- **Lazy SDK imports** — `boto3` / `azure-keyvault-secrets` are imported
  *inside* the provider methods, and the provider is selected by the
  `SECRET_PROVIDER` env var (default `none`). Tests and dev machines
  never import a cloud SDK and never touch the network — the Phase 9
  rule survives the cloud.
- **Wiring manifests** — `k8s/21-secrets-manager.yaml` documents the two
  delivery options: **CSI driver** (the secret mounted as a file — never
  visible in `kubectl describe pod`) or **IRSA** (the pod's ServiceAccount
  assumes an IAM role; the app fetches the bundle itself with the
  injected web-identity token — **no static credential anywhere**).
- **`k8s/20-secret.example.yaml`** — the stopgap template, kept but
  demoted: with IRSA, the `secretRef` is dropped from the API/worker
  deployments entirely.

**Key design decisions**

1. **The app pulls; the platform never pushes secrets into env files.**
   With IRSA, the pod proves *who it is* (an IAM role bound to its
   ServiceAccount) and fetches its own bundle at startup. The vault ARN
   in a ConfigMap is an *address*, like knowing which bank holds your
   locker — not the combination.
2. **Crash beats corrupt.** A production pod that cannot reach the vault
   does not start. Running with a placeholder `SECRET_KEY` or a wrong
   `DATABASE_URL` would corrupt data or fake authentication; a crash-loop
   is loud, visible and instantly diagnosable.
3. **Cloud code stays offline by default.** `SECRET_PROVIDER` defaults
   to `none` and SDK imports are lazy — the entire 850-test suite still
   runs with no network and no cloud dependency. A test asserting
   `Settings().SECRET_PROVIDER == "none"` locks this in.
4. **One bundle per environment.** Staging and production have separate
   vault entries (`agentforge/app/staging`, `agentforge/app/production`):
   a staging leak cannot compromise production, and the staging
   credentials are useless anywhere else.

```mermaid
graph TB
    subgraph Vault ["Cloud Vault (Mumbai) — P10-4"]
        ASM["AWS Secrets Manager\nagentforge/app/staging ·\nagentforge/app/production\n(one JSON bundle each)"]
        AKV["(Azure Key Vault —\nsame design, one secret per field)"]
    end

    subgraph App ["The Application (unchanged behaviour)"]
        Prov["app/secrets.py\nSECRET_PROVIDER: none | aws | azure\n(lazy imports — offline by default)"]
        Sett["Settings\nDATABASE_URL · SECRET_KEY ·\nOPENAI_API_KEY · …"]
        Resolve["Resolution order:\n1. env vars / k8s override — ALWAYS WIN\n2. vault bundle — fills only\n   empty / placeholder fields"]
    end

    Pods["API / Worker / Migrate pods\nIRSA ServiceAccount →\nIAM role (web-identity token —\nno static credential anywhere)"]

    Fast["FAIL-FAST:\nAPP_ENV=production + vault unreachable\n→ crash & restart —\nnever run with placeholder creds"]
    Never["Never: secret values logged ·\nsecrets in git · secrets in\nConfigMaps · per-agent keys"]

    Pods -->|"proves identity,\nfetches at startup"| Prov
    Prov --> Resolve --> Sett
    ASM --> Prov
    AKV -.->|"alternative cloud"| Prov
    Fast -.-> Prov
    Never -.-> App

    style Vault fill:#fff3cd
    style App fill:#d4edda
    style Pods fill:#cce5ff
    style Fast fill:#f8d7da
    style Never fill:#f8d7da
```

---
### 10.5 — After P10-5 · AWS Infrastructure (Two Environments, One Region, Data in India)

**What was built** — the actual cloud, described as code:

- **`deploy/k8s/bootstrap/`** — the one-time setup scripts, sourced
  through a shared **`env.sh`** (every knob in one place: account, region
  `ap-south-1`, cluster names, DB instance classes):
  - **`00-ecr.sh`** — three private, **encrypted** ECR repositories
    (`agentforge-api`, `-ui`, `-worker`) with a `last-20-images`
    lifecycle policy — the registry is self-tidying.
  - **`10-cluster.sh`** — two EKS clusters (`agentforge-staging`,
    `agentforge-production`), one VPC, public + private subnets,
    production with **multi-AZ node groups** (3 nodes), staging with one
    smaller group — and **IRSA OIDC provider + the two deploy/IRSA IAM
    roles**, so CI/CD and pods authenticate without static keys.
  - **`20-database.sh`** — two **RDS PostgreSQL** instances (staging
    `db.t4g.micro`, production `db.t4g.small` + `MultiAZ`), not on the
    public internet, in the cluster's subnets, with auto-minor-upgrade on.
  - **`25-secrets.sh`** — generates `DATABASE_URL` and `SECRET_KEY`,
    writes them into Secrets Manager (two bundles), and attaches the
    bundle-read policy to the IRSA role — the vault the app pulls from.
  - **`30-ingress.sh`** — the AWS Load Balancer Controller (IRSA
    role + Helm chart) and the cert-manager + ClusterIssuer for TLS.
  - **`40-deploy.sh`** — the manual full-platform deploy: migrate Job →
    wait → rollout the three Deployments (the same order the pipeline
    enforces, for the first launch before the pipeline exists).
- **`deploy/overlays/staging|production/`** — Kustomize overlays on the
  `k8s/` base: each sets its images, namespace, and patches:
  - `patch-configmap.yaml` — staging: `DEBUG=true`, log level INFO,
    `DATA_RETENTION_DAYS=30` (the purge demo runs often); production:
    `DEBUG=false`, WARNING, **365 days** (DPDP retention decision).
  - `patch-domain.yaml` — per-environment hostnames
    (`staging.agentforge.example.com`, `app.agentforge.example.com`) and
    the TLS issuer annotations.
- **`tests/test_cloud_deploy.py`** — the **auditor**: every design rule
  of the deployment layer, as executable assertions over the real files:
  `Dockerfile.api` exists and is multi-stage; `app/worker.py` exists;
  `deploy.yml` exists with the promote-production job; **`20-secret.yaml`
  is absent from the Kustomize resources** (the template must not be
  applied by accident); the namespace, the API Deployment, the migrate Job,
  and the Ingress all exist in `k8s/`; production keeps its ConfigMap
  patched; **the base ConfigMap carries no secret-looking keys**; and
  `Settings.SECRET_PROVIDER` defaults to `none`.
- **`deploy/README.md`** — the runbook: prerequisites, the 30-minute
  first-time setup order, the daily update flow, and the staging/
  production comparison table.

**Key design decisions**

1. **India region, everywhere.** Every script pins `ap-south-1`. RDS,
   ECR, EKS, Secrets Manager — all Mumbai. This is the Phase 8 DPDP
   decision ("data stays in India") now expressed as infrastructure:
   patient-adjacent data never leaves the region.
2. **Two clusters, not two namespaces.** Staging and production are
   physically separate clusters — separate node groups, separate RDS
   instances, separate vault bundles, separate domains. Staging's debug
   flags and short retention cannot touch production even by accident.
3. **Infrastructure is audited like code.** The deployment layer gets the
   same treatment as the application: if someone deletes the migration
   Job or sneaks a secret-looking key into the base ConfigMap,
   `test_cloud_deploy.py` fails. The design's rules survive refactors.
4. **The runbook is the design.** `deploy/README.md` documents the exact
   first-launch order (cluster → database → secrets → ingress →
   bootstrap deploy) — the same sequence the scripts enforce and the
   pipeline repeats on every release.

```mermaid
graph TB
    subgraph India ["AWS ap-south-1 — Mumbai (DPDP: data stays in India)"]
        subgraph Reg ["Shared Registry & Pipeline Identity"]
            ECR["ECR — 3 repos\nencrypted · lifecycle: last 20\napi · ui · worker"]
            OIDC["IAM OIDC provider\n(GitHub Actions + pod IRSA —\nno static keys anywhere)"]
        end

        subgraph STGE ["STAGING (ap-south-1)"]
            SCL["EKS: agentforge-staging\n1× small node group"]
            SRDS["RDS PostgreSQL\ndb.t4g.micro · single-AZ ·\nno public access"]
            SV["Secrets bundle:\nagentforge/app/staging\nDEBUG=true · retention 30d"]
            SD["staging.agentforge.example.com"]
        end

        subgraph PRODE ["PRODUCTION (ap-south-1)"]
            PCL["EKS: agentforge-production\nmulti-AZ · 3 nodes"]
            PRDS["RDS PostgreSQL\ndb.t4g.small · MultiAZ ·\nno public access ·\nauto-minor-upgrade"]
            PV["Secrets bundle:\nagentforge/app/production\nretention 365d (DPDP)"]
            PD["app.agentforge.example.com\n(ALB + cert-manager TLS)"]
        end

        GHA["GitHub Actions\nOIDC → assume deploy role"]
    end

    GHA -->|"push images"| ECR
    GHA -->|"deploy"| SCL
    GHA -->|"promote (same digest)"| PCL
    SCL & PCL -->|"pull"| ECR
    SCL --> SRDS
    PCL --> PRDS
    SV -.->|"IRSA fetch"| SCL
    PV -.->|"IRSA fetch"| PCL
    SD & PD -.-> SCL & PCL

    Audit["tests/test_cloud_deploy.py\naudits every artefact:\nmulti-stage · no secret in base ·\nmigrate Job present ·\nSECRET_PROVIDER defaults 'none'"]

    style STGE fill:#fff3cd
    style PRODE fill:#d4edda
    style Reg fill:#cce5ff
    style Audit fill:#f8d7da
```

---

## Final Design — End of Phase 10

The complete service: the Phase 9 platform (untouched at the application
level), packaged into three images, placed on two isolated Mumbai
clusters, fed from a cloud vault, and released by a pipeline that only
promotes what staging already ran.

```mermaid
graph TB
    Users(["Enterprises — browsers & API clients"])

    subgraph CI ["Release Path (P10-3)"]
        GHA2["GitHub Actions (main)\nOIDC → build → ECR\n→ deploy staging → promote prod"]
        Gate2["Phase 9 gate: suite green\nbefore any of this starts"]
    end

    subgraph Prod ["PRODUCTION — EKS ap-south-1 (P10-2 / P10-5)"]
        ING2["ALB Ingress — app.agentforge.example.com\nTLS · /api → API · / → UI"]

        subgraph Pods ["Workloads (2+2+1 pods, non-root, limits)"]
            APID["agentforge-api ×2\nRollingUpdate · liveness /health\nreadiness /ready"]
            UID["agentforge-ui ×2\nREST-only to API"]
            WRKD["agentforge-worker ×1\norphan-run recovery\n(AgentLog as the job queue)"]
        end

        MIGJ["Migrate Job\nalembic upgrade head —\nbefore every rollout"]
        CM2["ConfigMap — non-secret config\nINFO logs · retention 365d"]
        VAULT2["Secrets Manager\nagentforge/app/production\n(IRSA — no static creds)"]
        RDS2["RDS PostgreSQL MultiAZ\n(no public access)"]
    end

    subgraph Stg ["STAGING — EKS ap-south-1 (mirror)"]
        SCL2["same manifests, DEBUG=true\nretention 30d · 1 node ·\ndedicated RDS + vault bundle"]
    end

    ECR2["ECR (Mumbai)\nlast-20 lifecycle"]
    OAI3["OpenAI API\n(masked payloads only —\nPhase 6 PHI shield)"]

    Users --> ING2 --> APID & UID
    ING2 --> UID
    APID --> RDS2
    WRKD --> RDS2
    APID & WRKD & MIGJ --> VAULT2
    APID & WRKD --> CM2
    APID --> OAI3
    UID -->|"API_BASE_URL"| APID
    ECR2 --> APID & UID & WRKD
    GHA2 --> ECR2
    GHA2 -->|"deploys"| SCL2
    GHA2 -->|"promotes same digest"| MIGJ
    Gate2 -.-> GHA2

    style CI fill:#cce5ff
    style Prod fill:#d4edda
    style Stg fill:#fff3cd
    style VAULT2 fill:#fff3cd
    style RDS2 fill:#e2d9f3
    style OAI3 fill:#f8d7da
```

**What the final design guarantees**

| Guarantee | Mechanism | From |
|---|---|---|
| Portable — runs anywhere Docker runs | Three multi-stage images; UI image physically cannot contain backend code | P10-1 |
| No orphaned agent runs | Worker re-drives `AgentLog` rows stuck past the grace period, same executor path | P10-1 |
| Zero downtime, redundant, self-healing | 2+2 replicas, rolling updates (`maxUnavailable=0`), probes, auto-restart | P10-2 |
| Schema changes never skipped | Migration Job before rollout; production disables auto-create-tables | P10-2 / P10-3 |
| No secrets in git, images or logs | `.dockerignore`, Kustomize excludes the secret, ConfigMap is non-secret, values never logged | P10-2 / P10-4 |
| No static cloud credentials | OIDC for CI, IRSA for pods — identities minted per-run | P10-3 / P10-5 |
| Production runs only tested artefacts | Promotion takes the *same digest* staging ran; manual promotion needs reviewers | P10-3 |
| Every deploy ends with proof | In-cluster `/health` smoke test after every rollout | P10-3 |
| Fail-fast, not fail-silent | Production + vault unreachable → crash-loop, never placeholder creds | P10-4 |
| Tests stay offline & deterministic | `SECRET_PROVIDER` defaults `none`; lazy SDK imports | P10-4 |
| Patient data stays in India | Every component pinned to `ap-south-1`; retention 365d in production | P10-5 |
| The design itself is tested | `test_cloud_deploy.py` audits every artefact against every rule | P10-5 |

---

## Key Architectural Principles (Phase 10)

1. **Package Once, Place Anywhere** — the application never learns where
   it runs. The same image runs in docker-compose on a laptop, on staging,
   and on production; only env, manifests and overlays differ.
2. **The Platform Is the Queue** — no new middleware was invented: the
   Phase 4/8 contract (`AgentLog` written before execution) already made
   the database a job table, so the worker is a ~130-line poller, not a
   distributed-systems project. When load demands, the queue can be
   swapped without touching the contract.
3. **Promotion, Not Deployment** — production is never a deploy target;
   it is a promotion target. The artefact that was tested is the artefact
   that ships, provably by digest.
4. **Secrets Have Addresses, Not Values** — images, manifests, ConfigMaps
   and git carry only *where* a secret lives (vault ARN, IRSA role);
   values are fetched at runtime by identity, and the fail-fast rule
   makes "started with placeholder credentials" impossible in production.
5. **Infrastructure Is Audited Like Code** — the deployment layer has its
   own test suite (`test_cloud_deploy.py`): every rule the design depends
   on is an assertion, so a careless edit fails CI instead of causing an
   outage.
6. **Compliance Is Infrastructure** — DPDP is not a document but a
   region pin (`ap-south-1` everywhere), a retention number (365 days in
   production ConfigMap, enforced by the Phase 8 purge design) and two
   isolated vault bundles — decisions the cloud makes, not the calendar.