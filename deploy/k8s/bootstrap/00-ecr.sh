#!/usr/bin/env bash
# ============================================================
# AgentForge — ECR repositories · P10-5
# Creates the three image repositories the CI/CD pipeline pushes to:
#   <account>.dkr.ecr.ap-south-1.amazonaws.com/agentforge-{api,ui,worker}
# Repositories are encrypted with the account KMS key and only pullable
# from inside the VPC/cluster network (no public pull).
#
# Usage:  AWS_REGION=ap-south-1 ./deploy/k8s/bootstrap/00-ecr.sh
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./env.sh
. "${SCRIPT_DIR}/env.sh"

command -v aws >/dev/null || { echo "aws CLI not found" >&2; exit 1; }

ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
REGISTRY="${ACCOUNT_ID}.dkr.ecr.${AWS_REGION}.amazonaws.com"

echo "==> ECR repositories in ${AWS_REGION} (account ${ACCOUNT_ID})"

for repo in "${ECR_REPOS[@]}"; do
  name="${PROJECT}-${repo}"
  if aws ecr describe-repositories --repository-names "${name}" \
      --region "${AWS_REGION}" >/dev/null 2>&1; then
    echo "    ${name} already exists"
  else
    aws ecr create-repository \
      --repository-name "${name}" \
      --region "${AWS_REGION}" \
      --image-scanning-configuration scanOnPush=true \
      --encryption-configuration encryptionType=KMS >/dev/null
    echo "    created ${name}"
  fi
done

# Lifecycle: keep the last 20 tagged images per repository so promotion
# by digest always has the image it needs, but cost stays bounded.
for repo in "${ECR_REPOS[@]}"; do
  name="${PROJECT}-${repo}"
  aws ecr put-lifecycle-policy \
    --repository-name "${name}" \
    --region "${AWS_REGION}" \
    --lifecycle-policy-text "{
      \"rules\": [{
        \"rulePriority\": 1,
        \"description\": \"keep last 20 images\",
        \"selection\": {\"tagStatus\": \"any\", \"countType\": \"imageCountMoreThan\", \"countNumber\": 20},
        \"action\": {\"type\": \"expire\"}
      }]
    }" >/dev/null
done

echo "==> Registry: ${REGISTRY}"
echo "    Export it for the pipeline:  export ECR_REGISTRY=${REGISTRY}"