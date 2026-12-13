#!/usr/bin/env bash
# ============================================================
# AgentForge — EKS clusters · P10-5
# Creates the staging and production EKS clusters in the India region:
#   agentforge-staging   (2x m5.large)
#   agentforge-production (3x m5.xlarge, private endpoints only)
# Both run in the VPC created by eksctl (the default one), which is
# what keeps the RDS instance private too.
#
# Usage:
#   ./deploy/k8s/bootstrap/10-cluster.sh staging
#   ./deploy/k8s/bootstrap/10-cluster.sh production
#   ./deploy/k8s/bootstrap/10-cluster.sh both
#
# Idempotent: eksctl creates the cluster only when it is missing, and
# writes the kubeconfig context on every run.
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./env.sh
. "${SCRIPT_DIR}/env.sh"

for tool in aws eksctl kubectl; do
  command -v "${tool}" >/dev/null || { echo "${tool} CLI not found" >&2; exit 1; }
done

create_cluster() {
  local env="$1" node_count="$2" node_type="$3"
  local name="${PROJECT}-${env}"

  echo "==> cluster ${name} (${node_count}x ${node_type}, ${AWS_REGION})"

  if eksctl get cluster --name "${name}" --region "${AWS_REGION}" >/dev/null 2>&1; then
    echo "    already exists"
  else
    eksctl create cluster \
      --name "${name}" \
      --region "${AWS_REGION}" \
      --version "${K8S_VERSION}" \
      --managed-nodes-role-auto-name "${name}-node-role" \
      --nodegroup-name "${env}-ng" \
      --nodes "${node_count}" \
      --nodes-min 1 \
      --nodes-max "${node_count}" \
      --node-type "${node_type}" \
      --node-private-networking \
      --vpc-private-subnets "" \
      --manage-shared-node-security-group
  fi

  # Point kubectl at the new cluster (context name = arn/role/cluster).
  aws eks update-kubeconfig --name "${name}" --region "${AWS_REGION}" >/dev/null
  echo "    kubeconfig context updated for ${name}"
}

case "${1:-both}" in
  staging)    create_cluster staging    "${STAGING_NODE_COUNT}"    "${STAGING_NODE_TYPE}" ;;
  production) create_cluster production "${PRODUCTION_NODE_COUNT}" "${PRODUCTION_NODE_TYPE}" ;;
  both)
    create_cluster staging    "${STAGING_NODE_COUNT}"    "${STAGING_NODE_TYPE}"
    create_cluster production "${PRODUCTION_NODE_COUNT}" "${PRODUCTION_NODE_TYPE}"
    ;;
  *) echo "usage: $0 {staging|production|both}" >&2; exit 2 ;;
esac

echo "==> Done. Namespaces are created by the overlays (kubectl apply -k)."