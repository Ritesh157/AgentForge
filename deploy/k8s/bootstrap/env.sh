# ============================================================
# AgentForge — cloud bootstrap shared settings · P10-5
# Sourced by every script in deploy/k8s/bootstrap/. Edit here only.
# CLAUDE.md decision: AWS, India region.
# ============================================================

# India region (Mumbai). DPDP Act 2025: keep data in-country.
export AWS_REGION="${AWS_REGION:-ap-south-1}"

# One account, two environments. Clusters and the RDS instance are
# named <project>-<env>, secrets agentforge/app/<env>.
export PROJECT="${PROJECT:-agentforge}"
export K8S_VERSION="${K8S_VERSION:-1.31}"

# Node sizing. Staging is cheap (spot-capable, 2 nodes); production
# runs 3 nodes across the cluster with a larger instance type.
export STAGING_NODE_COUNT="${STAGING_NODE_COUNT:-2}"
export PRODUCTION_NODE_COUNT="${PRODUCTION_NODE_COUNT:-3}"
export STAGING_NODE_TYPE="${STAGING_NODE_TYPE:-m5.large}"
export PRODUCTION_NODE_TYPE="${PRODUCTION_NODE_TYPE:-m5.xlarge}"

# RDS (managed PostgreSQL). db.t3.medium in staging, db.r6g.large in
# production. Multi-AZ only in production.
export STAGING_DB_CLASS="${STAGING_DB_CLASS:-db.t3.medium}"
export PRODUCTION_DB_CLASS="${PRODUCTION_DB_CLASS:-db.r6g.large}"

# ECR repositories built and pushed by .github/workflows/deploy.yml
export ECR_REPOS=(api ui worker)