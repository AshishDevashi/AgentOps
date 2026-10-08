#!/bin/sh
# Intended only for the protected hosted plan job after sandbox authorization.
set -eu
: "${AGENTOPS_AWS_ACCOUNT:?Configure the dedicated AWS account}"
: "${AGENTOPS_STATE_BUCKET:?Configure the approved state bucket}"
: "${AGENTOPS_STATE_KMS_ARN:?Configure the approved state key}"
: "${AGENTOPS_STAGING_TFVARS:?Supply reviewed staging variables}"
: "${AWS_REGION:?Configure the approved region}"
[ "$(aws sts get-caller-identity --query Account --output text)" = "$AGENTOPS_AWS_ACCOUNT" ]
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
umask 077
printf '%s\n' "$AGENTOPS_STAGING_TFVARS" >"$work/staging.tfvars.json"
unset AGENTOPS_STAGING_TFVARS
root=infrastructure/terraform/environments/staging
terraform -chdir="$root" init -input=false -lockfile=readonly \
  -backend-config="bucket=$AGENTOPS_STATE_BUCKET" -backend-config="region=$AWS_REGION" \
  -backend-config="kms_key_id=$AGENTOPS_STATE_KMS_ARN" \
  -backend-config="allowed_account_ids=[\"$AGENTOPS_AWS_ACCOUNT\"]"
if ! terraform -chdir="$root" plan -input=false -lock=false -var-file="$work/staging.tfvars.json" -out="$work/staging.tfplan" >"$work/plan.log" 2>&1; then
  echo "Staging plan failed. Review the configuration using the approved plan role." >&2
  exit 1
fi
terraform -chdir="$root" show -json "$work/staging.tfplan" >"$work/plan.json"
jq -r '[.resource_changes[]?.change.actions | join("/")] | group_by(.) | .[] | "\(length) \(.[0])"' "$work/plan.json"
