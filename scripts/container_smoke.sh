#!/bin/sh
set -eu
work="$(mktemp -d)"
portal=''
cleanup() {
  [ -z "$portal" ] || docker rm -f "$portal" >/dev/null
  rm -rf "$work"
}
trap cleanup EXIT
openssl req -x509 -newkey rsa:2048 -noenc -days 1 -subj /CN=127.0.0.1 \
  -addext subjectAltName=IP:127.0.0.1 -keyout "$work/key" -out "$work/cert" 2>/dev/null
AGENTOPS_TLS_CERT_PEM="$(cat "$work/cert")"
AGENTOPS_TLS_KEY_PEM="$(cat "$work/key")"
export AGENTOPS_TLS_CERT_PEM AGENTOPS_TLS_KEY_PEM
portal="$(docker run --detach --read-only --cap-drop ALL --security-opt no-new-privileges \
  --publish 127.0.0.1::8443 --env AGENTOPS_TLS_CERT_PEM --env AGENTOPS_TLS_KEY_PEM agentops-local/web-portal:release)"
address="$(docker port "$portal" 8443/tcp)"
case "$address" in 127.0.0.1:*) ;; *) exit 1 ;; esac
attempt=0
until curl --max-time 2 --fail --silent --cacert "$work/cert" "https://$address/livez"; do
  attempt=$((attempt + 1))
  if [ "$attempt" -ge 15 ] || [ "$(docker inspect --format '{{.State.Running}}' "$portal")" != true ]; then
    docker logs "$portal" >&2
    exit 1
  fi
  sleep 1
done
curl --fail --silent --show-error --cacert "$work/cert" "https://$address/agents" | grep -q AgentOps
for image in control-api web-portal workflow-worker tool-gateway runner migration; do
  user="$(docker image inspect --format '{{.Config.User}}' "agentops-local/$image:release")"
  [ "$user" = 10001:10001 ]
done
docker run --rm --network none --read-only --cap-drop ALL --security-opt no-new-privileges \
  agentops-local/runner:release python -c 'import agentops_runner.entry, os; assert os.getuid() == 10001'
