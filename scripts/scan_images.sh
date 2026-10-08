#!/bin/sh
set -eu
out="${AGENTOPS_IMAGE_EVIDENCE_DIR:-.local/release/images}"
mkdir -p "$out"
status=0
for image in control-api web-portal workflow-worker tool-gateway runner migration opa temporal collector prometheus tempo loki grafana alertmanager; do
  target="agentops-local/$image:release"
  trivy image --image-src docker --scanners vuln --format json --output "$out/$image.vulnerabilities.json" "$target" || status=1
  trivy image --image-src docker --format cyclonedx --output "$out/$image.cdx.json" "$target" || status=1
  if [ ! -s "$out/$image.vulnerabilities.json" ] ||
    ! jq -e '[.Results[]?.Vulnerabilities[]? | select(.Severity == "HIGH" or .Severity == "CRITICAL")] | length == 0' "$out/$image.vulnerabilities.json" >/dev/null; then
    printf 'Image gate failed for %s\n' "$image" >&2
    status=1
  fi
done
exit "$status"
