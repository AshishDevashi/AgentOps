FROM ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f AS uv
FROM docker.io/library/python:3.12.16-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS python-base
FROM python-base AS python-deps
COPY --from=uv /uv /usr/local/bin/uv
WORKDIR /srv/agentops
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project --no-managed-python --no-cache

FROM docker.io/library/node:24.23.0-bookworm-slim@sha256:f3690d9da7fcdea20facb2f14f08cbd0f6e442164d8b4bae44f11e850597b48f AS portal-build
WORKDIR /src
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps/web-portal/package.json apps/web-portal/
RUN corepack pnpm install --frozen-lockfile --ignore-scripts
COPY apps/web-portal apps/web-portal
RUN corepack pnpm --filter @agentops/web-portal run build

FROM python-base AS application
WORKDIR /srv/agentops
ENV PATH="/srv/agentops/.venv/bin:${PATH}" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 AWS_EC2_METADATA_DISABLED=true
COPY --from=python-deps /srv/agentops/.venv .venv
COPY packages/domain-models packages/domain-models
COPY packages/telemetry packages/telemetry
ENV PYTHONPATH="/srv/agentops:/srv/agentops/packages/domain-models:/srv/agentops/packages/telemetry"
USER 10001:10001

FROM application AS runner
COPY services/agent-runner services/agent-runner
ENV PYTHONPATH="${PYTHONPATH}:/srv/agentops/services/agent-runner"
CMD ["python", "-m", "agentops_runner.entry"]

FROM application AS service
ADD --chmod=0444 --checksum=sha256:90a6f1a7978a1b1b096dca6c57511ca48d3b8cf052f8e704baf358f34ea2f21b https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem /etc/agentops/rds-ca.pem
COPY database database
COPY infrastructure/images/container_http.py container_http.py

FROM service AS control-api
COPY apps/control-api apps/control-api
ENV PYTHONPATH="${PYTHONPATH}:/srv/agentops/apps/control-api"
EXPOSE 8443
CMD ["python", "container_http.py", "agentops_api.main:from_environment"]

FROM application AS web-portal
COPY infrastructure/images/container_http.py infrastructure/images/container_portal.py ./
COPY apps/control-api/agentops_api/portal.py apps/control-api/agentops_api/problems.py apps/control-api/agentops_api/
COPY --from=portal-build /src/apps/web-portal/dist portal
ENV PYTHONPATH="${PYTHONPATH}:/srv/agentops/apps/control-api"
EXPOSE 8443
CMD ["python", "container_http.py", "container_portal:create_app"]

FROM service AS tool-gateway
COPY services/tool-gateway services/tool-gateway
COPY packages/model-providers packages/model-providers
COPY tools/aws tools/aws
ENV PYTHONPATH="${PYTHONPATH}:/srv/agentops/services/tool-gateway:/srv/agentops/packages/model-providers"
EXPOSE 8443
CMD ["python", "container_http.py", "agentops_gateway.api:from_environment"]

FROM service AS workflow-worker
COPY services/workflow-worker services/workflow-worker
COPY services/agent-runner services/agent-runner
ENV PYTHONPATH="${PYTHONPATH}:/srv/agentops/services/workflow-worker"
CMD ["python", "-m", "agentops_worker.service"]

FROM service AS migration
COPY alembic.ini scripts/audit_archive.py ./
CMD ["alembic", "upgrade", "head"]

FROM docker.io/openpolicyagent/opa:1.23.0-static@sha256:5eda3af02ff7b2c5f12bbf893a5bdebfde3adb8d6338e7fcf1f37d90b819e88d AS opa
COPY policies/rego /policies
USER 65532:65532
CMD ["run", "--server", "--addr=127.0.0.1:8181", "/policies/bootstrap.rego", "/policies/policy-v1.rego"]

FROM docker.io/otel/opentelemetry-collector-contrib:0.166.0@sha256:3e18fe04181de50bdd72e23ad4a4d6214b54351e63d496f1c58127cc4541ad7f AS collector-upstream
FROM python-base AS collector
COPY --from=collector-upstream /otelcol-contrib /otelcol-contrib
COPY infrastructure/images/collector.yaml /etc/agentops/collector.yaml
COPY infrastructure/images/container_http.py infrastructure/images/collector_start.py /srv/
USER 65532:65532
ENTRYPOINT ["python3", "/srv/collector_start.py"]

FROM docker.io/prom/prometheus:v3.16.0@sha256:e04987641b57704f408e31f6373ba4138ecf27cb4a165d24aabb6c38fddd0f06 AS prometheus
COPY infrastructure/images/prometheus.yaml /etc/prometheus/prometheus.yml
COPY observability/alerts.yaml /etc/prometheus/agentops-alerts.yaml

FROM docker.io/prom/alertmanager:v0.32.0@sha256:58e117eabccebbff04e6643a3432d6315a2cc3a8c24ab5849bc628886bf08857 AS alertmanager
COPY infrastructure/images/alertmanager.yaml /etc/alertmanager/alertmanager.yml

FROM docker.io/grafana/tempo:2.10.10@sha256:12b0820f13ffa10ce956b6e9acc3b03f3cffded99109be6cc09d106fe56e5d38 AS tempo
COPY infrastructure/images/tempo.yaml /etc/agentops-tempo.yaml
CMD ["-config.file=/etc/agentops-tempo.yaml"]

FROM docker.io/grafana/loki:3.7.8@sha256:1107dd5274e0ada47e42472b7a7e71f3b2a2fe878878108f3e2f9e51528f0193 AS loki
COPY infrastructure/images/loki.yaml /etc/agentops-loki.yaml
CMD ["-config.file=/etc/agentops-loki.yaml"]

FROM docker.io/grafana/grafana:13.3.0@sha256:488984b716c0862639f91a698adbe2862677a5a07bad42da5f03f3030883b205 AS grafana
COPY infrastructure/images/datasources.yaml /etc/grafana/provisioning/datasources/agentops.yaml
COPY observability/grafana/provisioning/dashboards/local.yaml /etc/grafana/provisioning/dashboards/agentops.yaml
COPY observability/grafana/dashboards /var/lib/grafana/dashboards

FROM docker.io/temporalio/server:1.32.2@sha256:7bf69188a6232fea14869b9cef3d94aa82a1601d99517f7e86c71f22da4e0670 AS temporal
ADD --chmod=0444 --checksum=sha256:90a6f1a7978a1b1b096dca6c57511ca48d3b8cf052f8e704baf358f34ea2f21b https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem /etc/agentops/rds-ca.pem
