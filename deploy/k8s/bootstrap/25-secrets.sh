#!/usr/bin/env bash
# ============================================================
# AgentForge — application secrets · P10-5 (+ P10-4 provider)
# Creates the per-environment secret bundle in AWS Secrets Manager and
# the IAM role the pods assume through IRSA, so no static cloud
# credential ever reaches a container (CLAUDE.md: never commit secrets).
#
# Secret name : agentforge/app/<env>
# Secret value: JSON object whose keys are Settings field names
#               (DATABASE_URL, SECRET_KEY, OPENAI_API_KEY).
#
# Usage:
#   OPENAI_API_KEY=sk-... ./deploy/k8s/bootstrap/25-secrets.sh staging
# The OpenAI key is read from the environment, never from a file that
# could be committed, and is never echoed.
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./env.sh
. "${SCRIPT_DIR}/env.sh"

command -v aws >/dev/null || { echo "aws CLI not found" >&2; exit 1; }

env_name="${1:-staging}"
case "${env_name}" in
  staging|production) ;;
  *) echo "usage: $0 {staging|production}" >&2; exit 2 ;;
esac

if [[ -z "${OPENAI_API_KEY:-}" ]]; then
  echo "OPENAI_API_KEY must be exported before running this script" >&2
  exit 1
fi

ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
CLUSTER="${PROJECT}-${env_name}"
SECRET_NAME="agentforge/app/${env_name}"
ROLE_NAME="agentforge-${env_name}-secrets"
# Namespace rendered by deploy/overlays/<env>/kustomization.yaml
NAMESPACE="agentforge${env_name/staging/-staging}"

# JWT signing key: generated here, stored only in Secrets Manager.
SECRET_KEY_VALUE="$(python -c 'import secrets; print(secrets.token_hex(32))')"

# DATABASE_URL comes from RDS (20-database.sh) when it is available.
DB_SECRET_ID="${PROJECT}-${env_name}-db-master"
DB_URL=""
if aws secretsmanager describe-secret --secret-id "${DB_SECRET_ID}" \
    --region "${AWS_REGION}" >/dev/null 2>&1; then
  DB_URL="$(aws secretsmanager get-secret-value --secret-id "${DB_SECRET_ID}" \
              --region "${AWS_REGION}" --query SecretString --output text | python -c '
import json, sys
payload = json.load(sys.stdin)
print("postgresql+psycopg2://{}:{}@{}:{}/agentforge".format(
    payload["username"], payload["password"], payload["host"], payload["port"]))')"
fi

echo "==> secret ${SECRET_NAME} in ${AWS_REGION}"

# Build the bundle without printing any value.
BUNDLE="$(python - "$DB_URL" "$SECRET_KEY_VALUE" "$OPENAI_API_KEY" <<'PY'
import json, sys
db_url, secret_key, openai_key = sys.argv[1:4]
bundle = {"SECRET_KEY": secret_key, "OPENAI_API_KEY": openai_key}
if db_url:
    bundle["DATABASE_URL"] = db_url
print(json.dumps(bundle))
PY
)"

if aws secretsmanager describe-secret --secret-id "${SECRET_NAME}" \
    --region "${AWS_REGION}" >/dev/null 2>&1; then
  aws secretsmanager put-secret-value \
    --secret-id "${SECRET_NAME}" \
    --secret-string "${BUNDLE}" \
    --region "${AWS_REGION}" >/dev/null
  echo "    updated existing secret"
else
  aws secretsmanager create-secret \
    --name "${SECRET_NAME}" \
    --description "AgentForge ${env_name} application secrets" \
    --secret-string "${BUNDLE}" \
    --tags Key=Project,Value="${PROJECT}" Key=Environment,Value="${env_name}" \
    --region "${AWS_REGION}" >/dev/null
  echo "    created secret"
fi

# ---- IRSA role: the pod's service account assumes this role ----
echo "==> IRSA role ${ROLE_NAME} for cluster ${CLUSTER}"
OIDC_ISSUER="$(aws eks describe-cluster --name "${CLUSTER}" --region "${AWS_REGION}" \
                 --query 'cluster.identity.oidc.issuer' --output text 2>/dev/null | sed 's#https://##' || true)"
if [[ -z "${OIDC_ISSUER}" || "${OIDC_ISSUER}" == "None" ]]; then
  echo "    cluster ${CLUSTER} not found — create it with 10-cluster.sh first" >&2
  exit 1
fi

cat > /tmp/agentforge-trust.json <<JSON
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Federated": "arn:aws:iam::${ACCOUNT_ID}:oidc-provider/${OIDC_ISSUER}"},
    "Action": "sts:AssumeRoleWithWebIdentity",
    "Condition": {
      "StringEquals": {
        "${OIDC_ISSUER}:sub": "system:serviceaccount:${NAMESPACE}:agentforge-secrets"
      }
    }
  }]
}
JSON

aws iam create-role \
  --role-name "${ROLE_NAME}" \
  --assume-role-policy-document file:///tmp/agentforge-trust.json \
  --region "${AWS_REGION}" >/dev/null 2>&1 || echo "    role already exists"
rm -f /tmp/agentforge-trust.json

# Narrow policy: only the one secret the app needs.
aws iam put-role-policy \
  --role-name "${ROLE_NAME}" \
  --policy-name "agentforge-${env_name}-read-secret" \
  --policy-document "{
    \"Version\": \"2012-10-17\",
    \"Statement\": [{
      \"Effect\": \"Allow\",
      \"Action\": \"secretsmanager:GetSecretValue\",
      \"Resource\": \"arn:aws:secretsmanager:${AWS_REGION}:${ACCOUNT_ID}:secret:${SECRET_NAME}-*\"
    }]
  }" \
  --region "${AWS_REGION}" >/dev/null

eksctl create iamserviceaccount \
  --cluster "${CLUSTER}" \
  --region "${AWS_REGION}" \
  --namespace "${NAMESPACE}" \
  --name agentforge-secrets \
  --role-name "${ROLE_NAME}" \
  --attach-policy-arn "arn:aws:iam::aws:policy/AmazonEC2ContainerRegistryReadOnly" \
  --approve --override-existing-serviceaccounts >/dev/null

SECRET_ARN="$(aws secretsmanager describe-secret --secret-id "${SECRET_NAME}" \
                 --region "${AWS_REGION}" --query ARN --output text)"
echo
echo "==> Done. Put these in deploy/overlays/${env_name}/kustomization.yaml:"
echo "    SECRET_PROVIDER=aws"
echo "    AWS_REGION=${AWS_REGION}"
echo "    AWS_SECRETS_ARN=${SECRET_ARN}"
echo "    (namespace used: ${NAMESPACE})"