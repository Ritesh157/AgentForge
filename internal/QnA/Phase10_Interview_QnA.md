# AgentForge — Interview QnA (Phase 10: Cloud Deployment & Infrastructure)

> Covers all questions and answers about the work done in Phase 10 — the production container images and the worker (P10-1), the Kubernetes manifests (P10-2), the CI/CD pipeline (P10-3), the secrets provider (P10-4), and the AWS Mumbai infrastructure with its bootstrap scripts, overlays and deployment audit tests (P10-5). Final result: **the same proven codebase running as a managed cloud service — three images, two isolated environments in `ap-south-1`, zero secrets in git, and a pipeline that physically cannot send untested code to production.**

---

## P10-0 · The Phase's Design Rules (why Phase 10 looks the way it does)

**Q: What was the starting point of Phase 10?**

A: The end of Phase 9 — a complete, verified product (852 passing tests) that only existed as processes on a developer's machine: one `uvicorn` and one `streamlit` process, secrets in a plaintext `.env` file, manual deploys ordered by someone's memory, no second environment, and no redundancy. The application was finished; the *service* did not exist yet.

**Q: What four design rules governed the whole phase?**

A: One — **the application never changes its behaviour to fit the cloud**: same code, same contracts; only packaging, placement and configuration change. Two — **nothing sensitive is ever committed or baked in**: secrets live in a managed vault; images and manifests carry only *addresses*, never values. Three — **production is promoted, never deployed to**: it only ever runs the exact artefact staging already ran. Four — **data stays in India**: every component pinned to `ap-south-1` (Mumbai), per the DPDP Act 2025 decision.

**Q: Why was "the application never changes" so important?**

A: It meant the cloud migration carried zero functional risk. Everything deployed in Phase 10 had already passed 850+ tests as-is. The Phase 9 suite was the gate: deployment only began when it was green. The only genuinely new production code in the whole phase was ~130 lines — the worker (`app/worker.py`) and the secrets module (`app/secrets.py`).

**Q: What did Phase 10 produce, in one sentence?**

A: Three multi-stage container images (API, UI, worker), a complete Kubernetes blueprint, a gated CI/CD pipeline with OIDC authentication, a cloud secrets provider with fail-fast semantics, and a full AWS Mumbai topology — two isolated clusters, two managed databases — all of it audited by tests.

---

## P10-1 · Container Images + the Worker

**Q: What is a multi-stage Docker build and why did you use one?**

A: The image is built in stages: a *builder* stage installs the C toolchain (`gcc`, `libpq-dev`) and compiles the Python dependencies into a venv; a *runtime* stage — a clean `python:3.11-slim` — copies only the finished venv plus the application code and migrations. The builder stage, and its compilers, are discarded. The shipped image has no toolchain, no test suite, no docs: smaller attack surface, smaller image, faster pulls.

**Q: You have three services. Why only three Dockerfiles, and how do they relate?**

A: `Dockerfile.api` defines the runtime base (`agentforge-api-base`). `Dockerfile.worker` is literally `FROM agentforge-api-base` — it adds no dependencies, sets `WORKER_MODE=1`, exposes **no port**, and runs `python -m app.worker`. `Dockerfile.ui` is its own two-stage build that copies **only `ui/`**. So the worker's dependencies are byte-identical to the API's — nothing can drift between them.

**Q: What is the worker, and why does it exist?**

A: A long-running poller that closes a hole in the async-run design. The API writes the `AgentLog` row with status `running` *before* execution (the Phase 4/8 rule), then executes in a background task. If the process crashes mid-run, that row would stay `running` forever — an orphaned run. The worker polls for rows stuck in `running` past a grace period (`RUN_TIMEOUT_SECONDS + 60`, overridable via `WORKER_GRACE_SECONDS`) and re-drives them.

**Q: Why didn't you introduce a message queue (Celery/Redis) for the worker?**

A: Because the database already *is* the queue. The contract "write `AgentLog` as `running` before execution, update the status after" (built in Phase 4 and hardened in Phase 8) makes the run table a job table. A worker that polls it needs no new infrastructure, no new failure modes, and no new code path — the worker is ~130 lines. If load ever demands a real queue, only the polling loop changes; the contract stays.

**Q: What does the worker do when it recovers a run — does it have its own execution logic?**

A: No — deliberately. It calls `_execute_agent`, the *exact same function* the API's background task uses. So status transitions, timeouts, PHI masking and failure recording are identical whether a run was scheduled by the API or recovered by the worker. One code path, one set of guarantees — recovery can't introduce a subtly different behaviour.

**Q: What happens if the worker itself has a bad poll cycle — a broken row, a database blip?**

A: The exception is caught and logged inside the loop, and the worker sleeps and polls again. A bad cycle never kills the worker; the next poll retries. Same principle as everywhere else in this project: components degrade, they don't die.

**Q: What does `.dockerignore` do, and why is it an infra control rather than a convenience?**

A: It keeps the build context small — and keeps secrets out. `.env`, `*.pem`, `*.key`, `credentials.json`, `tests/`, `internal/`, docs and VCS folders never enter the build, so no secret can be accidentally baked into an image *layer* (where it would persist even if deleted in a later layer). The "no secrets in images" rule became physics rather than a code-review habit.

**Q: Why does the UI image copy only `ui/`?**

A: It makes the architecture rule "Streamlit talks REST only, never touches the database or CrewAI" *unenforceable to violate*. The UI image physically cannot contain backend code, database drivers or migrations; it reaches the API solely through the `API_BASE_URL` environment variable. The rule went from convention to image contents.

**Q: What runs as the user inside the containers?**

A: A dedicated **non-root user** (`agentforge`), with `runAsNonRoot: true` and all Linux capabilities dropped in Kubernetes. If the application were compromised, the attacker starts as an unprivileged user inside a container with no compilers, no shell tooling shipped, and no credentials on disk.

---

## P10-2 · Kubernetes Manifests

**Q: What is in `k8s/`, and what does "the platform as code" mean here?**

A: The whole platform as declarative manifests: the namespace, a non-secret ConfigMap, Deployments + Services for API (2 replicas), UI (2 replicas) and worker (1), the Ingress, the Alembic migration Job, and a Kustomize root. Nobody SSHes anywhere — you describe what the platform *is*, and Kubernetes makes reality match, including replacing crashed pods and rolling out new versions.

**Q: Why two replicas for the API, and how do you get zero-downtime updates?**

A: The API is stateless — any replica can serve any request (no in-process sessions; state lives in PostgreSQL). The Deployment uses `RollingUpdate` with `maxSurge: 1, maxUnavailable: 0`: a new pod starts and becomes **Ready** *before* an old pod stops. Users never see a gap, and a single crash leaves a healthy replica serving traffic.

**Q: Explain the two probes. Why are they different endpoints?**

A: Liveness hits `/health`, which **never touches the database** — it answers "is this process sane?". Readiness hits `/ready`, which checks the database — it answers "should this pod receive traffic?". Splitting them prevents a classic outage: a database hiccup with liveness-on-DB would restart every healthy API pod in a loop, turning a blip into an outage. With the split, pods just stop receiving traffic until the database recovers. The UI uses Streamlit's built-in `/_stcore/health`; the worker has **no probes** — it serves nothing, so there is nothing to probe.

**Q: How are pods found and addressed — is there any IP configuration?**

A: No IPs anywhere. Services select pods by **labels** (`app.kubernetes.io/component: api`) and expose a stable cluster-internal DNS name (`agentforge-api:8000`). A replaced pod is picked up the moment it's Ready. It's the same ergonomics as Docker Compose's "container names as hostnames", now with load-balancing across replicas built in.

**Q: Describe the Ingress routing.**

A: One hostname, path-based: `/api` (Prefix) goes to the API Service with the prefix **rewritten away** — because the routers are mounted at `/`, `/auth`, `/agents`, so `/api/agents` must arrive at the app as `/agents`. Everything else (`/`) goes to the UI Service on 8501. TLS termination and the http→https redirect are handled at the controller. Browsers and API clients touch exactly one front door; all internal hops happen on cluster DNS.

**Q: What is the migration Job and why is it a Job, not part of the API startup?**

A: A run-to-completion pod (`restartPolicy: Never`, auto-cleaned after ~10 minutes) that executes `alembic upgrade head`. It's separate because the *order* matters: the schema must be at the new version **before** new API pods serve traffic. And because production sets `APP_ENV=production`, which disables the dev convenience of auto-create-tables, this Job is the *only* way the schema changes in production — forgetting the migration is structurally impossible inside the pipeline. It's idempotent: a no-op when the schema is already at head.

**Q: How are secrets handled in the manifests?**

A: They're **absent by construction**. The Kustomize root lists every resource *except* the Secret; the repo carries only `20-secret.example.yaml` as a template, and the real values file is git-ignored. The ConfigMap carries non-secret config only (log level, retention, worker tuning) — and a test asserts it never grows secret-looking keys. A fresh clone cannot accidentally commit a live secret, and `kubectl apply -k k8s/` cannot apply one.

**Q: Why isn't there a `postgres` pod in the cluster?**

A: The database is a managed off-cluster dependency (RDS in P10-5), reached by `DATABASE_URL`. Fewer moving parts inside the cluster; backups, MultiAZ failover and minor-version upgrades are handled by the managed service. The cluster runs stateless compute only — which is exactly what makes replicas and rolling updates safe.
---

## P10-3 · The CI/CD Pipeline

**Q: Walk through the pipeline end to end.**

A: On every push to `main`, three jobs run. **build**: the GitHub runner authenticates to AWS via OIDC, builds all three images (buildx with Actions cache), and pushes them to ECR tagged with the commit SHA and `main`. **deploy-staging**: it points the staging Kustomize overlay at the new images, applies the manifests, runs the migration Job and *waits for it to complete*, then rolls out the three Deployments and waits for each (`kubectl rollout status`, 300 s timeout), and finishes with a smoke test — a throwaway pod curls `/health` inside the cluster. **promote-production**: gated on a successful staging deploy (or a manual dispatch with required reviewers), it re-points the production overlay at **the same image reference staging is running** — same digest — then migrates, rolls out, waits, and smoke tests.

**Q: What does "production is promoted, never deployed to" mean mechanically?**

A: The promotion step sets the production overlay to the *same artefact* staging ran — the same immutable image digest, never rebuilt, never re-tagged. So "it worked in staging" is a statement about the same bytes that production is about to run. The class of bug "staging passed but production got something different" is designed out.

**Q: How does the pipeline authenticate to AWS? Where are the cloud keys?**

A: There are none. The runner requests GitHub's signed **OIDC identity token** (`id-token: write` permission) and assumes an IAM role whose trust policy is scoped to this repository. The credential exists for the duration of one job and is then worthless. The class of incident "leaked deploy key in GitHub settings" cannot happen — there is no key to leak.

**Q: Why does the pipeline run the migration before every rollout, and how is the order enforced?**

A: New code may expect the new schema; if it rolls out first, it crashes against the old schema. The order migrate → rollout → verify is written in YAML, not in a human's memory: `kubectl apply` of the migration Job, then `kubectl wait --for=condition=complete`, then the Deployments, then `kubectl rollout status`. The pipeline literally cannot skip a step — it fails red instead.

**Q: What is the smoke test, and why does the pipeline end with one?**

A: After every rollout, a throwaway pod curls the API's `/health` from *inside* the cluster. It means "deployed" never silently means "started": if the new version doesn't answer, the pipeline reports failure. Deployment is judged by what the cluster *did*, not by what it was asked to do.

**Q: Two pushes arrive in quick succession. What happens?**

A: GitHub's `concurrency: deploy-<ref>` with `cancel-in-progress: false` serialises them — the second release waits for the first to finish. Two half-deploys can never interleave, and no in-flight release is cancelled mid-way.

**Q: How can a human push to production without the pipeline?**

A: By manual workflow dispatch, which requires **required reviewers** configured on the production GitHub environment — a human approves in the GitHub UI before the job runs. Even then the promote rule holds: production still only gets an artefact that exists in ECR and was built by the same pipeline.

---

## P10-4 · The Secrets Provider

**Q: What is `app/secrets.py` and what problem does it solve?**

A: A small module that fetches configuration from a cloud vault at startup — AWS Secrets Manager or Azure Key Vault, selected by the `SECRET_PROVIDER` env var. It replaces the plaintext `.env` file as the source of production secrets (`DATABASE_URL`, `SECRET_KEY`, `OPENAI_API_KEY`). The vault stores one JSON bundle per environment; the app fetches it and fills its Settings.

**Q: What is the resolution order, and why does it matter?**

A: **Environment variables always win.** A field is fetched from the vault only if it is empty or still a placeholder. An explicit env var — a local override, a `kubectl set env` debugging session — is never clobbered by the vault. That keeps the escape hatch safe: operators can always override, and the vault is the default, not a tyrant.

**Q: What happens in production if the vault is unreachable at startup?**

A: The pod **crashes and restart-loop**s. That's deliberate — fail-fast. Booting with a placeholder `SECRET_KEY` would silently accept forged JWTs; booting with a wrong `DATABASE_URL` would write to the wrong database. A crash-loop is loud, visible in `kubectl get pods`, and instantly diagnosable; silent misconfiguration is neither.

**Q: How does the pod authenticate to the vault? Is there a key stored anywhere?**

A: No stored key — **IRSA** (IAM Roles for Service Accounts). Each workload's Kubernetes ServiceAccount carries an annotation naming an IAM role; the cloud's web-identity webhook projects a short-lived OIDC token into the pod, and the AWS SDK exchanges it for scoped, temporary credentials. The pod *proves who it is* and fetches its own bundle. The staging role can read only the staging bundle; the production role only the production bundle.

**Q: What does the manifest or ConfigMap carry, then?**

A: Only the bundle's **address** — the `AWS_SECRETS_ARN` and region in the non-secret ConfigMap. Knowing which bank holds your locker is not the combination. The ConfigMap is committed to git with no risk, and a test asserts it never grows secret-looking keys.

**Q: Why are the boto3/Azure SDK imports lazy?**

A: So the cloud stays optional. The SDKs are imported *inside* provider methods, and the default provider is `none` — no remote fetch at all. The entire 850-test suite still runs offline with no cloud SDK invoked and no network; a test asserts `SECRET_PROVIDER` defaults to `none`. Development and CI never touch a cloud dependency.

**Q: Are staging and production secrets isolated?**

A: Yes — two separate bundles (`agentforge/app/staging`, `agentforge/app/production`), two separate IAM readers, two separate clusters. A staging leak cannot compromise production, and the staging credentials are useless anywhere else.

**Q: Do secret values ever appear in logs?**

A: No. `load_secrets()` returns only the *names* of the fields it filled — never the values — so the startup log says "filled DATABASE_URL, SECRET_KEY", not what they contain. Combined with `.dockerignore`, the Kustomize exclusion, and the ConfigMap rule, there is no path by which a secret value reaches git, an image layer, a manifest, or a log line.

---

## P10-5 · AWS Infrastructure (Mumbai)

**Q: Describe the final cloud topology.**

A: One VPC in `ap-south-1` (Mumbai). Two EKS clusters — `agentforge-staging` (one small node group) and `agentforge-production` (multi-AZ, three nodes). Two RDS PostgreSQL instances — staging `db.t4g.micro`, production `db.t4g.small` with MultiAZ — both in private subnets, **not publicly reachable**. Three encrypted ECR repositories with a last-20-images lifecycle policy. Two Secrets Manager bundles. The AWS Load Balancer Controller and cert-manager at the front door, issuing and renewing TLS. Two domains: `staging.agentforge.example.com` and `app.agentforge.example.com`.

**Q: Why `ap-south-1` specifically? Why is the whole topology in Mumbai?**

A: The DPDP Act 2025 decision from Phase 8 — healthcare data from India, so data stays in India. Phase 10 turned that policy into a *topology fact*: every component — ECR, EKS, RDS, Secrets Manager, the load balancer — is pinned to Mumbai. There is no non-India component in the data path. The only egress is the OpenAI call, and it carries **masked** text only (the Phase 6 PHI shield).

**Q: Why two clusters instead of two namespaces in one cluster?**

A: Physical isolation. Separate node groups, separate databases, separate vault bundles, separate domains, separate IAM readers. A staging misconfiguration — a bad resource limit, a debug flag, a compromised pod — cannot reach production wiring even by typo. The cost is one more cluster; the benefit is that "staging can't hurt production" is structural, not procedural.

**Q: What are the Kustomize overlays?**

A: The per-environment wiring diff on top of the shared `k8s/` base. Each overlay sets its namespace and images and applies two patches: `patch-configmap.yaml` — staging runs `DEBUG=true` with `DATA_RETENTION_DAYS=30` (the purge demo runs often), production runs `DEBUG=false`, WARNING logs, and **365 days** retention (the DPDP decision as a number); and `patch-domain.yaml` — the hostname and TLS issuer annotations per environment. Same manifests, two wirings — the diff *is* the environment.

**Q: How is the cloud created — click-ops or code?**

A: Code. `deploy/k8s/bootstrap/` holds the one-time setup scripts, all sourced through a shared `env.sh` where every knob lives: `00-ecr.sh` (registry), `10-cluster.sh` (VPC, both clusters, the OIDC provider, the IAM roles), `20-database.sh` (both RDS instances), `25-secrets.sh` (generates and stores the two bundles, attaches the IRSA read policies), `30-ingress.sh` (LB controller + cert-manager), `40-deploy.sh` (the first-launch full deploy — migrate, wait, rollout, the same order the pipeline enforces forever after). The runbook in `deploy/README.md` documents the 30-minute sequence.

**Q: What is `tests/test_cloud_deploy.py`?**

A: The deployment layer's own exam — an audit suite that reads the *files* and asserts every design rule, offline, with the rest of the pytest suite. It checks: `Dockerfile.api` exists and is multi-stage; `app/worker.py` exists; `deploy.yml` has the promote-production job; the secret template is **not** in the Kustomize resources; the namespace, API Deployment, migration Job and Ingress all exist; production keeps its ConfigMap patch; the base ConfigMap carries no secret-looking keys; and `SECRET_PROVIDER` defaults to `none`. If someone deletes the migration Job or leaks a secret key into the ConfigMap, CI fails instead of an outage happening.

**Q: The RDS databases — can anything outside the cluster reach them?**

A: No. They sit in private subnets with no public endpoint; only cluster-internal pods reach them on 5432. The compose-era `5432:5432` published port (reachable from the host and the local network) is gone. Production adds MultiAZ — the database survives an availability-zone failure — and auto-minor-version upgrades.

**Q: How does TLS work?**

A: cert-manager plus a ClusterIssuer issue certificates for each environment's domain at the load balancer, and renew them automatically before expiry. The Ingress carries `ssl-redirect: "true"`. No manual certificate ever touches a server.

---

## Cross-Cutting Questions (the whole phase)

**Q: What is the single most important design decision of Phase 10?**

A: The promotion rule — **production only ever runs the exact artefact staging already ran, by digest**. It collapses "testing" and "deployment" into one continuous statement: the bytes that passed the smoke test in staging are the bytes serving production. Everything else — images, registry, pipeline — exists to make that one sentence airtight.

**Q: How many lines of new production code did Phase 10 add?**

A: Remarkably few — roughly `app/worker.py` (~130 lines) and `app/secrets.py` (~250 lines), plus Dockerfiles, manifests, scripts and the pipeline. That's the payoff of the earlier phases: stateless API, the AgentLog-before-execution contract, the secrets-from-env rule, and the dependency seams. The cloud consumed the design; it didn't fight it.

**Q: What are the failure modes you explicitly designed against?**

A: A leaked credential (none exist — OIDC/IRSA); a secret baked into an image (`.dockerignore` + Kustomize exclusion + tests); untested code in production (same-digest promotion); a skipped migration (Job + wait, enforced order); a database blip causing an outage (liveness never touches the DB); an orphaned agent run (the worker); a crash-looping secret misconfiguration going unnoticed (fail-fast *is* the visibility); staging hurting production (separate clusters, databases, vaults); and the deployment layer drifting from its own rules (`test_cloud_deploy.py`).

**Q: What would you do differently, or next?**

A: Three honest follow-ups: convert the bootstrap shell scripts to Terraform/CDK (they're hand-run on first launch today — the documented residual gap); move the worker's polling to a real queue (Celery/Redis) if run volume demands it — the AgentLog contract makes that a contained change; and add load-testing against staging to size the production node group with data rather than judgement.

**Q: How do you know the deployment layer is correct, if it's all configuration?**

A: Because configuration is code here, and code gets tested. `test_cloud_deploy.py` audits every artefact against every rule offline; the pipeline's smoke tests prove the running system answers; and the same 850-test suite that certified the application still gates every release. Three layers — files, running pods, product tests — all have to agree before production serves traffic.