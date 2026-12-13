#!/usr/bin/env bash
# ============================================================
# AgentForge — deploy & promote · P10-5
#
#   staging:    deploy the images the CI/CD pipeline just built
#   promote:    move the SAME image digest that is running in staging
#               into production (no rebuild — the artefact is identical)
#
# Promotion rule (CLAUDE.md "staging → production"): production only ever
# runs a digest that has been deployed to staging. The digest is read from
# the staging Deployment, then written into the production overlay with
# `kustomize edit set image`, which is the only file a release changes.
#
# Usage:
#   ./deploy/k8s/bootstrap/40-deploy.sh staging
#   ./deploy/k8s/bootstrap/40-deploy.sh promote
#
# Environment:
#   ECR_REGISTRY   e.g. 123456789012.dkr.ecr.ap-south-1.amazonaws.com
#   IMAGE_TAG      tag to deploy (default: the git SHA the pipeline built)
#   DRY_RUN=1      render and print the manifests, change nothing
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/../../.." && pwd)"
# shellcheck source=./env.sh
. "${SCRIPT_DIR}/env.sh"

for tool in kubectl kustomize; do
  command -v "${tool}" >/dev/null || { echo "${tool} not found" >&2; exit 1; }
done

STAGING_OVERLAY="${REPO_ROOT}/deploy/overlays/staging"
PROD_OVERLAY="${REPO_ROOT}/deploy/overlays/production"
IMAGE_TAG="${IMAGE_TAG:-latest}"
DRY_RUN="${DRY_RUN:-0}"

apply_overlay() {
  local env_name="$1" overlay="$2"
  local context
  context="$(kubectl config current-context)"
  echo "==> deploying ${env_name} (context ${context})"
  if [[ "${DRY_RUN}" == "1" ]]; then
    kustomize build "${overlay}"
    return 0
  fi
  kubectl create namespace "agentforge${env_name/staging/-staging}" --dry-run=client -o yaml \
    | kubectl apply -f - >/dev/null
  kustomize build "${overlay}" | kubectl apply -f -
  echo "    waiting for the rollout ..."
  kubectl -n "agentforge${env_name/staging/-staging}" rollout status \
    deployment/agentforge-api --timeout=300s
}

deploy_staging() {
  local registry="${ECR_REGISTRY:?set ECR_REGISTRY first}"
  echo "==> staging images: ${IMAGE_TAG} from ${registry}"
  ( cd "${STAGING_OVERLAY}" && \
    kustomize edit set image \
      "agentforge/api=${registry}/${PROJECT}-api:${IMAGE_TAG}" \
      "agentforge/ui=${registry}/${PROJECT}-ui:${IMAGE_TAG}" \
      "agentforge/worker=${registry}/${PROJECT}-worker:${IMAGE_TAG}" )
  apply_overlay staging "${STAGING_OVERLAY}"
}

promote_to_production() {
  local registry="${ECR_REGISTRY:?set ECR_REGISTRY first}"

  # 1. Read the exact image each staging Deployment is running (digest,
  #    so a re-tagged ':latest' can never sneak a different build in).
  local api_image ui_image worker_image
  api_image="$(kubectl -n agentforge-staging get deployment agentforge-api \
                 -o jsonpath='{.spec.template.spec.containers[0].image}')"
  ui_image="$(kubectl -n agentforge-staging get deployment agentforge-ui \
                 -o jsonpath='{.spec.template.spec.containers[0].image}')"
  worker_image="$(kubectl -n agentforge-staging get deployment agentforge-worker \
                 -o jsonpath='{.spec.template.spec.containers[0].image}')"

  for image in "${api_image}" "${ui_image}" "${worker_image}"; do
    if [[ -z "${image}" ]]; then
      echo "staging has no running image — deploy staging first" >&2
      exit 1
    fi
  done

  echo "==> promoting from staging:"
  echo "    api    ${api_image}"
  echo "    ui     ${ui_image}"
  echo "    worker ${worker_image}"

  # 2. Write those exact references into the production overlay.
  ( cd "${PROD_OVERLAY}" && \
    kustomize edit set image \
      "agentforge/api=${api_image}" \
      "agentforge/ui=${ui_image}" \
      "agentforge/worker=${worker_image}" )

  # 3. Migrate the production schema first (idempotent Alembic job),
  #    then roll the API/worker/UI forward.
  apply_overlay production "${PROD_OVERLAY}"
  if [[ "${DRY_RUN}" != "1" ]]; then
    echo "==> running the production migration job"
    kubectl -n agentforge apply -f "${REPO_ROOT}/k8s/90-migrate-job.yaml"
    kubectl -n agentforge wait --for=condition=complete \
      job/agentforge-migrate --timeout=300s || \
      echo "    migration job did not complete — check 'kubectl -n agentforge describe job agentforge-migrate'"
    kubectl -n agentforge rollout status deployment/agentforge-api --timeout=300s
  fi

  echo "==> production promoted. Commit the overlay change:"
  echo "    git add deploy/overlays/production/kustomization.yaml"
  echo "    git commit -m 'deploy: promote ${api_image} to production'"
}

case "${1:-staging}" in
  staging) deploy_staging ;;
  promote) promote_to_production ;;
  *) echo "usage: $0 {staging|promote}" >&2; exit 2 ;;
esac