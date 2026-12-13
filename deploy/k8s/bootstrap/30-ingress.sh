#!/usr/bin/env bash
# ============================================================
# AgentForge — ingress controller + Load Balancer · P10-5
# Installs the AWS Load Balancer Controller (nginx ingress class from
# P10-2 is kept: the controller provisions the internet-facing ALB in
# the India region and ACM terminates TLS).
#
# Usage:  ./deploy/k8s/bootstrap/30-ingress.sh
# ============================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=./env.sh
. "${SCRIPT_DIR}/env.sh"

for tool in aws helm kubectl eksctl; do
  command -v "${tool}" >/dev/null || { echo "${tool} CLI not found" >&2; exit 1; }
done

ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"

echo "==> AWS Load Balancer Controller (Helm)"
helm repo add aws-load-balancer-controller \
  https://aws.github.io/eks-charts >/dev/null 2>&1 || true
helm repo update aws-load-balancer-controller >/dev/null

for env_name in staging production; do
  cluster="${PROJECT}-${env_name}"
  if ! eksctl get cluster --name "${cluster}" --region "${AWS_REGION}" >/dev/null 2>&1; then
    echo "    skipping ${cluster} (cluster not created yet)"
    continue
  fi

  aws eks update-kubeconfig --name "${cluster}" --region "${AWS_REGION}" >/dev/null
  namespace="agentforge${env_name/staging/-staging}"
  kubectl create namespace "${namespace}" --dry-run=client -o yaml \
    | kubectl apply -f - >/dev/null

  role_name="AmazonEKSLoadBalancerControllerRole-${env_name}"
  eksctl create iamserviceaccount \
    --cluster "${cluster}" \
    --region "${AWS_REGION}" \
    --namespace kube-system \
    --name aws-load-balancer-controller \
    --attach-policy-arn "arn:aws:iam::${ACCOUNT_ID}:policy/AWSLoadBalancerControllerIAMPolicy" \
    --role-name "${role_name}" \
    --approve --override-existing-serviceaccounts >/dev/null 2>&1 || \
    echo "    IAM policy for the controller must exist (AWSLoadBalancerControllerIAMPolicy) — continuing"

  helm upgrade --install aws-load-balancer-controller \
    aws-load-balancer-controller/aws-load-balancer-controller \
    --namespace kube-system \
    --cluster-name "${cluster}" \
    --region "${AWS_REGION}" \
    --set serviceAccount.create=false \
    --set serviceAccount.name=aws-load-balancer-controller \
    --set ingressClass=nginx \
    --wait >/dev/null
  echo "    controller installed in ${cluster} (namespace ${namespace})"
done

echo "==> Annotations that give the ingress a public ALB with TLS:"
echo "    kubernetes.io/ingress.class: nginx"
echo "    alb.ingress.kubernetes.io/scheme: internet-facing"
echo "    alb.ingress.kubernetes.io/listen-ports: '[{\"HTTP\": 80}, {\"HTTPS\": 443}]'"
echo "    alb.ingress.kubernetes.io/ssl-redirect: '443'"
echo "    alb.ingress.kubernetes.io/certificate-arn: <ACM cert ARN in ap-south-1>"