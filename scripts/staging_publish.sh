#!/bin/sh
set -eu
: "${AGENTOPS_AWS_ACCOUNT:?Configure the approved sandbox account}"
: "${AWS_REGION:?Configure the approved region}"
: "${GITHUB_SHA:?Use the reviewed source commit}"
case "$GITHUB_SHA" in *[!a-f0-9]*) exit 1 ;; esac
[ "${#GITHUB_SHA}" -eq 40 ]
[ "$(aws sts get-caller-identity --query Account --output text)" = "$AGENTOPS_AWS_ACCOUNT" ]
registry="$AGENTOPS_AWS_ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com"
DOCKER_CONFIG="$(mktemp -d)"
export DOCKER_CONFIG
trap 'rm -rf "$DOCKER_CONFIG"' EXIT
aws ecr get-login-password | docker login --username AWS --password-stdin "$registry"
for image in control-api web-portal workflow-worker tool-gateway runner migration opa temporal collector prometheus tempo loki grafana alertmanager; do
  repository="agentops-staging/$image"
  target="$registry/$repository:$GITHUB_SHA"
  docker tag "agentops-local/$image:release" "$target"
  docker push "$target"
  digest="$(aws ecr describe-images --repository-name "$repository" --image-ids imageTag="$GITHUB_SHA" --query 'imageDetails[0].imageDigest' --output text)"
  printf '%s@%s\n' "$repository" "$digest"
done
