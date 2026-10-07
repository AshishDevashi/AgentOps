#!/bin/sh
# Verify copied configuration, isolated from workstation backend metadata and credentials.
set -eu

mode=${1:?expected validate, plan, or verify}
case "$mode" in
  validate|plan|verify) ;;
  *) echo "Unknown Terraform check mode: $mode" >&2; exit 2 ;;
esac

source_dir="$(cd "$(dirname "$0")/../infrastructure/terraform" && pwd)"
check_dir="$(mktemp -d "${TMPDIR:-/tmp}/agentops-terraform.XXXXXXXX")"
trap 'rm -rf "$check_dir"' EXIT
trap 'exit 1' HUP INT TERM

roots="bootstrap environments/staging environments/production-reference"
provider_cache="${AGENTOPS_TF_PLUGIN_CACHE:-$check_dir/providers}"
mkdir -p "$provider_cache"
for root in $roots; do
  mkdir -p "$check_dir/$root"
  cp "$source_dir/$root/"*.tf "$source_dir/$root/"*.tftest.hcl \
    "$source_dir/$root/.terraform.lock.hcl" "$check_dir/$root/"
done
for module in "$source_dir"/modules/*; do
  target="$check_dir/modules/${module##*/}"
  mkdir -p "$target"
  cp "$module/"*.tf "$target/"
done

terraform_offline_backend() {
  env -i PATH="$PATH" TMPDIR="${TMPDIR:-/tmp}" \
    AWS_EC2_METADATA_DISABLED=true AWS_SHARED_CREDENTIALS_FILE=/dev/null AWS_CONFIG_FILE=/dev/null \
    TF_CLI_CONFIG_FILE=/dev/null TF_IN_AUTOMATION=1 TF_PLUGIN_CACHE_DIR="$provider_cache" \
    terraform "$@"
}

for root in $roots; do
  printf '\nChecking %s\n' "$root"
  terraform_offline_backend -chdir="$check_dir/$root" init -backend=false -input=false -lockfile=readonly -no-color
  if [ "$mode" != plan ]; then
    terraform_offline_backend -chdir="$check_dir/$root" validate -no-color
  fi
  if [ "$mode" != validate ]; then
    terraform_offline_backend -chdir="$check_dir/$root" test -no-color
  fi
done
