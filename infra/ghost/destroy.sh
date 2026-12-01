#!/usr/bin/env bash
# Tear down everything deploy.sh created (instance, EIP, SG, IAM). Blog data is deleted.
set -euo pipefail
cd "$(dirname "$0")"

need() { command -v "$1" >/dev/null 2>&1 || { echo "ERROR: '$1' not found. $2" >&2; exit 1; }; }
need terraform "Install Terraform >= 1.10."
need aws "Install AWS CLI v2."

echo "==> AWS identity"
aws sts get-caller-identity --query '[Account, Arn]' --output text \
  || { echo "ERROR: AWS credentials not working (try 'aws sso login' or set AWS_PROFILE)." >&2; exit 1; }

if [[ ! -f terraform.tfstate ]]; then
  echo "No local terraform.tfstate here; nothing to destroy."
  exit 0
fi

echo "==> terraform destroy"
terraform init -input=false >/dev/null
terraform destroy -input=false -auto-approve
echo "==> Destroyed"
