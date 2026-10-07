#!/bin/sh
set -eu

for image in control-api web-portal workflow-worker tool-gateway runner migration opa temporal collector prometheus tempo loki grafana alertmanager; do
  docker build --file infrastructure/images/Dockerfile --target "$image" --tag "agentops-local/$image:release" .
done
