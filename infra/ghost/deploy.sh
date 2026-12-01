#!/usr/bin/env bash
# One-click deploy of Ghost to AWS (no public SSH; admin via SSM tunnel).
# Uses your normal AWS credentials (AWS_PROFILE etc.); region is set in Terraform.
set -euo pipefail
cd "$(dirname "$0")"

WAIT_SECONDS=360

need() { command -v "$1" >/dev/null 2>&1 || { echo "ERROR: '$1' not found. $2" >&2; exit 1; }; }
need terraform "Install Terraform >= 1.10."
need aws "Install AWS CLI v2."
need session-manager-plugin "Install the AWS Session Manager plugin (needed to connect)."
need curl "Install curl."

echo "==> AWS identity"
aws sts get-caller-identity --query '[Account, Arn]' --output text \
  || { echo "ERROR: AWS credentials not working (try 'aws sso login' or set AWS_PROFILE)." >&2; exit 1; }

echo "==> terraform init"
terraform init -input=false

echo "==> terraform apply"
terraform apply -input=false -auto-approve

BLOG_URL=$(terraform output -raw blog_url)
SSM_SHELL=$(terraform output -raw ssm_shell_cmd)
SSM_TUNNEL=$(terraform output -raw ssm_admin_tunnel_cmd)

print_access() {
  cat <<EOF

Blog (public):     $BLOG_URL
Shell (SSM):       $SSM_SHELL
Admin tunnel:      $SSM_TUNNEL
  then open        http://localhost:8080/ghost  (first visit: create the owner account)
EOF
}

echo "==> Waiting for Ghost at $BLOG_URL (first boot takes a few minutes)"
deadline=$((SECONDS + WAIT_SECONDS))
until [[ "$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$BLOG_URL" || true)" == "200" ]]; do
  if (( SECONDS >= deadline )); then
    echo "WARNING: blog not responding after ${WAIT_SECONDS}s. Bootstrap may still be running." >&2
    echo "Check it with the shell command below, then: sudo tail -n 50 /var/log/ghost-bootstrap.log" >&2
    print_access
    exit 1
  fi
  printf '.'
  sleep 5
done
echo
echo "==> Ghost is up"
print_access
