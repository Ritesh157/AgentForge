#!/usr/bin/env bash
# ============================================================
# AgentForge — managed PostgreSQL (RDS) · P10-5
# Creates the staging and production PostgreSQL instances in the India
# region, inside the same VPC as the EKS clusters (private endpoints),
# so no database traffic ever leaves the region or the VPC.
#
# Production: multi-AZ, deletion protection, encrypted storage, 30-day
# backups (DPDP Act 2025 retention/deletion duty).
# Staging:    single-AZ, no deletion protection, cheap instance class.
#
# The credentials are NOT printed. They are written straight into AWS
# Secrets Manager as the DATABASE_URL the app reads (P10-4), generated
# with a random password by RDS itself.
#
# Usage:
#   ./deploy/k8s/bootstrap/20-database.sh staging
#   ./deploy/k8s/bootstrap/20-database.sh production
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./env.sh
. "${SCRIPT_DIR}/env.sh"

command -v aws >/dev/null || { echo "aws CLI not found" >&2; exit 1; }

DB_ENGINE="postgres"
DB_ENGINE_VERSION="${DB_ENGINE_VERSION:-16.4}"
DB_NAME="agentforge"
DB_USER="agentforge"
DB_PORT=5432

create_database() {
  local env="$1" db_class="$2" multi_az="$3" deletion_protection="$4"
  local identifier="${PROJECT}-${env}-db"
  local secret_name="agentforge/app/${env}/db"

  echo "==> RDS ${identifier} (${db_class}, ${AWS_REGION}, multi-AZ=${multi_az})"

  # Reuse the default VPC created by eksctl; its subnets become the DB subnet group.
  local vpc_id subnet_a subnet_b
  vpc_id="$(aws ec2 describe-vpcs --filters Name=isDefault,Values=true \
             --query 'Vpcs[0].VpcId' --output text --region "${AWS_REGION}")"
  subnet_a="$(aws ec2 describe-subnets --filters Name=vpc-id,Values="${vpc_id}" \
                --query 'Subnets[0].SubnetId' --output text --region "${AWS_REGION}")"
  subnet_b="$(aws ec2 describe-subnets --filters Name=vpc-id,Values="${vpc_id}" \
                --query 'Subnets[1].SubnetId' --output text --region "${AWS_REGION}")"

  if aws rds describe-db-subnet-groups --db-subnet-group-name "${identifier}-sg" \
      --region "${AWS_REGION}" >/dev/null 2>&1; then
    echo "    subnet group exists"
  else
    aws rds create-db-subnet-group \
      --db-subnet-group-name "${identifier}-sg" \
      --db-subnet-group-description "AgentForge ${env} subnets" \
      --subnet-ids "${subnet_a}" "${subnet_b}" \
      --region "${AWS_REGION}" >/dev/null
  fi

  if aws rds describe-db-instances --db-instance-identifier "${identifier}" \
      --region "${AWS_REGION}" >/dev/null 2>&1; then
    echo "    instance already exists"
  else
    local multi_az_flag=() protection_flag=()
    [[ "${multi_az}" == "true" ]] && multi_az_flag=(--multi-az)
    [[ "${deletion_protection}" == "true" ]] && protection_flag=(--deletion-protection)

    aws rds create-db-instance \
      --db-instance-identifier "${identifier}" \
      --db-instance-class "${db_class}" \
      --engine "${DB_ENGINE}" \
      --engine-version "${DB_ENGINE_VERSION}" \
      --allocated-storage 50 \
      --max-allocated-storage 200 \
      --storage-type gp3 \
      --storage-encrypted \
      --db-name "${DB_NAME}" \
      --master-username "${DB_USER}" \
      --manage-master-user-password \
      --db-subnet-group-name "${identifier}-sg" \
      --vpc-security-group-ids "$(aws ec2 describe-security-groups \
        --filters Name=vpc-id,Values="${vpc_id}" Name=group-name,Values=default \
        --query 'SecurityGroups[0].GroupId' --output text --region "${AWS_REGION}")" \
      --backup-retention-period 30 \
      --no-publicly-accessible \
      "${multi_az_flag[@]}" "${protection_flag[@]}" \
      --tags Key=Project,Value="${PROJECT}" Key=Environment,Value="${env}" \
      --region "${AWS_REGION}" >/dev/null
    echo "    creating (takes ~5 minutes); wait with:"
    echo "      aws rds wait db-instance-available --db-instance-identifier ${identifier}"
  fi

  # Write the SQLAlchemy URL into Secrets Manager once the instance is up,
  # so app/secrets.py (P10-4) can fetch it without any static credential.
  local endpoint password arn
  endpoint="$(aws rds describe-db-instances --db-instance-identifier "${identifier}" \
                --query 'DBInstances[0].Endpoint.Address' --output text --region "${AWS_REGION}" 2>/dev/null || true)"
  if [[ -z "${endpoint}" || "${endpoint}" == "None" ]]; then
    echo "    endpoint not available yet — rerun 25-secrets.sh after the instance is available"
    return 0
  fi

  password="$(aws secretsmanager get-secret-value \
                --secret-id "${identifier}-master" --region "${AWS_REGION}" \
                --query SecretString --output text 2>/dev/null \
                | python -c 'import json,sys; print(json.load(sys.stdin)["password"])' || true)"
  if [[ -z "${password}" ]]; then
    echo "    master password not readable yet — rerun after RDS finishes managing it"
    return 0
  fi

  arn="$(aws secretsmanager create-secret \
          --name "${secret_name}" \
          --description "AgentForge ${env} DATABASE_URL" \
          --secret-string "{\"DATABASE_URL\":\"postgresql+psycopg2://${DB_USER}:${password}@${endpoint}:${DB_PORT}/${DB_NAME}\"}" \
          --region "${AWS_REGION}" \
          --query ARN --output text 2>/dev/null || \
        aws secretsmanager describe-secret --secret-id "${secret_name}" \
          --region "${AWS_REGION}" --query ARN --output text)"
  echo "    secret ARN: ${arn}"
  echo "    Set AWS_SECRETS_ARN=${arn} in the ${env} overlay ConfigMap."
}

case "${1:-staging}" in
  staging)    create_database staging    "${STAGING_DB_CLASS}"    "false" "false" ;;
  production) create_database production "${PRODUCTION_DB_CLASS}" "true"  "true" ;;
  *) echo "usage: $0 {staging|production}" >&2; exit 2 ;;
esac