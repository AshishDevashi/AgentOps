PY_RUN := uv run --locked
PORTAL := pnpm --filter @agentops/web-portal
LOCAL_COMPOSE := $(PY_RUN) python scripts/local_compose.py

.PHONY: api registry-test identity-test db-upgrade db-test db-seed-identity bootstrap check-config lint typecheck test security compose-config up down status logs integration e2e demo reset-demo

bootstrap:
	@test "$$(uv --version | cut -d ' ' -f 2)" = "$$(cat .uv-version)" || { echo "Install uv $$(cat .uv-version)." >&2; exit 1; }
	@test "$$(node --version)" = "v$$(cat .node-version)" || { echo "Install Node $$(cat .node-version)." >&2; exit 1; }
	@test "pnpm@$$(pnpm --version)" = "$$(node -p 'require("./package.json").packageManager')" || { echo "Install the pnpm version pinned in package.json." >&2; exit 1; }
	uv sync --locked --python "$$(cat .python-version)"
	$(PY_RUN) python scripts/check_local_config.py
	pnpm install --frozen-lockfile --ignore-scripts

check-config:
	$(PY_RUN) python scripts/check_local_config.py

lint: check-config
	$(PY_RUN) ruff check .
	$(PY_RUN) ruff format --check .
	$(PORTAL) run lint
	actionlint .github/workflows/*.yml

typecheck:
	$(PY_RUN) mypy
	$(PORTAL) run typecheck

test:
	$(PY_RUN) pytest -m 'not integration'

security: check-config
	gitleaks git --log-opts=--all --redact .
	gitleaks git --pre-commit --staged --redact .
	gitleaks git --pre-commit --redact .
	$(PY_RUN) pip-audit --local
	pnpm audit

compose-config:
	docker compose --file compose.yaml --env-file .env.example config --quiet

db-upgrade:
	PYTHONPATH=.:packages/domain-models:packages/telemetry $(PY_RUN) alembic upgrade head

db-seed-identity:
	PYTHONPATH=.:packages/domain-models:packages/telemetry $(PY_RUN) python -m scripts.seed_local_identity

.PHONY: telemetry-up telemetry-down telemetry-test portal-build portal-contract portal-contract-check portal-e2e reference-test security-regression
telemetry-up telemetry-down: check-config
	$(PY_RUN) python -m scripts.local_observability $@

telemetry-test: check-config
	$(PY_RUN) pytest tests/security/test_telemetry.py tests/integration/test_observability.py

portal-build:
	$(PORTAL) run build

portal-contract:
	PYTHONPATH=.:packages/domain-models:packages/telemetry:apps/control-api $(PY_RUN) python -m scripts.generate_control_openapi
	$(PORTAL) exec openapi-typescript ../../contracts/control-api.openapi.json -o src/schema.d.ts </dev/null

portal-contract-check:
	PYTHONPATH=.:packages/domain-models:packages/telemetry:apps/control-api $(PY_RUN) python -m scripts.generate_control_openapi --check
	$(PORTAL) exec openapi-typescript ../../contracts/control-api.openapi.json -o src/schema.d.ts --check </dev/null

portal-e2e: portal-build check-config
	PYTHONPATH=.:packages/domain-models:packages/telemetry:packages/model-providers:apps/control-api:services/tool-gateway:services/workflow-worker $(PY_RUN) python -m scripts.portal_e2e

api:
	PYTHONPATH=.:packages/domain-models:packages/telemetry $(PY_RUN) uvicorn --app-dir apps/control-api agentops_api.main:from_environment --factory --host 127.0.0.1 --port 8090 --no-access-log --ssl-certfile "$$(printenv AGENTOPS_TLS_CERT)" --ssl-keyfile "$$(printenv AGENTOPS_TLS_KEY)"

registry-test: check-config
	$(PY_RUN) pytest tests/security/test_manifest.py tests/integration/test_registry.py

.PHONY: manifest-schema tools-schema tool-test policy-test events-test execution-test runner-test gateway model-test worker workflow-test gateway-test approval-test dispatch-test aws-tool-test
manifest-schema:
	PYTHONPATH=packages/domain-models $(PY_RUN) python -m scripts.generate_manifest_schema

tools-schema:
	PYTHONPATH=packages/domain-models $(PY_RUN) python -m scripts.generate_tool_catalog

tool-test: check-config
	$(PY_RUN) pytest tests/security/test_tools.py tests/integration/test_tool_catalog.py

policy-test: check-config
	$(PY_RUN) pytest tests/security/test_policy_response.py tests/integration/test_policy_opa.py

events-test: check-config
	$(PY_RUN) pytest tests/integration/test_events.py tests/integration/test_database.py

execution-test: check-config
	$(PY_RUN) pytest tests/integration/test_execution_api.py

gateway:
	PYTHONPATH=.:packages/domain-models:packages/telemetry:packages/model-providers $(PY_RUN) uvicorn --app-dir services/tool-gateway agentops_gateway.api:from_environment --factory --host 127.0.0.1 --port 8091 --no-access-log

gateway-test: check-config
	$(PY_RUN) pytest tests/security/test_worker_proof.py tests/integration/test_gateway_invocation.py

approval-test: check-config
	$(PY_RUN) pytest tests/integration/test_human_approval.py

dispatch-test: check-config
	$(PY_RUN) pytest tests/integration/test_dispatch.py

aws-tool-test: check-config
	$(PY_RUN) pytest tests/security/test_aws_adapter.py

runner-test: check-config
	$(PY_RUN) pytest tests/security/test_bootstrap_binding.py tests/integration/test_runner_identity.py

model-test: check-config
	$(PY_RUN) pytest tests/security/test_model_adapters.py tests/integration/test_model_budget.py tests/integration/test_runner_identity.py

worker:
	PYTHONPATH=packages/domain-models:packages/telemetry:services/workflow-worker $(PY_RUN) python -m agentops_worker.service

workflow-test: check-config
	$(PY_RUN) pytest tests/integration/test_temporal_workflow.py

identity-test: check-config
	$(PY_RUN) pytest tests/security/test_oidc.py tests/integration/test_identity.py

db-test: check-config
	$(PY_RUN) pytest -m integration tests/integration/test_database.py

up: check-config
	$(LOCAL_COMPOSE) up

down status logs reset-demo:
	$(LOCAL_COMPOSE) $@

integration: check-config
	$(PY_RUN) pytest -m integration tests/integration

e2e: portal-e2e

demo: portal-build check-config
	PYTHONPATH=.:packages/domain-models:packages/telemetry:packages/model-providers:apps/control-api:services/tool-gateway:services/workflow-worker $(PY_RUN) python -m scripts.portal_e2e --demo

reference-test: check-config
	$(PY_RUN) pytest tests/security/test_reference_agents.py

security-regression: check-config
	$(PY_RUN) pytest tests/security tests/integration/test_security_regression.py tests/integration/test_gateway_invocation.py tests/integration/test_dispatch.py tests/integration/test_human_approval.py

.PHONY: infra-fmt infra-validate infra-plan infra-security infra-check
infra-fmt:
	terraform fmt -check -recursive infrastructure/terraform

infra-validate:
	sh scripts/terraform_check.sh validate

infra-plan:
	sh scripts/terraform_check.sh plan

infra-security:
	@test "$$(trivy --version | head -n 1)" = "Version: 0.77.0" || { echo "Install Trivy 0.77.0." >&2; exit 1; }
	@cache_dir="$$(mktemp -d)" || exit 1; \
	trap 'rm -rf "$$cache_dir"' EXIT; \
	TF_VAR_account_id=123456789012 TF_VAR_bucket_name=agentops-synthetic-state TF_VAR_region=eu-west-2 \
	TF_VAR_availability_zones='["eu-west-2a","eu-west-2b"]' TF_VAR_budget_amount_usd=100 TF_VAR_budget_email=operator@example.invalid \
	TF_VAR_gateway_target_roles='["arn:aws:iam::123456789012:role/agentops-sandbox/read-only"]' \
	TF_VAR_runner_task_definition_arn=arn:aws:ecs:eu-west-2:123456789012:task-definition/agentops-staging-runner:7 \
	trivy --cache-dir "$$cache_dir" config --skip-check-update --tf-exclude-downloaded-modules --severity HIGH,CRITICAL --exit-code 1 infrastructure/terraform

infra-check: infra-fmt infra-security
	sh scripts/terraform_check.sh verify

.PHONY: container-build
container-build:
	sh scripts/build_images.sh

.PHONY: container-smoke
container-smoke:
	sh scripts/container_smoke.sh

.PHONY: container-scan
container-scan:
	sh scripts/scan_images.sh

.PHONY: recovery-test
recovery-test: check-config
	$(PY_RUN) pytest -s -q tests/integration/test_archive_restore.py

.PHONY: benchmark
benchmark: check-config
	PYTHONPATH=.:packages/domain-models:packages/telemetry:packages/model-providers:apps/control-api:services/tool-gateway:services/workflow-worker:services/agent-runner $(PY_RUN) python -m scripts.benchmark

.PHONY: resilience-test
resilience-test: check-config
	$(PY_RUN) pytest tests/integration/test_api_recovery.py tests/integration/test_temporal_workflow.py tests/integration/test_dispatch.py tests/integration/test_runner_identity.py

.PHONY: demo-serve
demo-serve: portal-build check-config
	PYTHONPATH=.:packages/domain-models:packages/telemetry:packages/model-providers:apps/control-api:services/tool-gateway:services/workflow-worker $(PY_RUN) python -m scripts.portal_e2e --serve

.PHONY: coverage
coverage: check-config
	mkdir -p .local/release
	COVERAGE_FILE=.local/release/.coverage $(PY_RUN) coverage run -m pytest
	COVERAGE_FILE=.local/release/.coverage $(PY_RUN) coverage json --fail-under=0 -o .local/release/coverage.json
	COVERAGE_FILE=.local/release/.coverage $(PY_RUN) coverage report

.PHONY: docs-check
docs-check:
	$(PY_RUN) python -m scripts.check_documentation

.PHONY: infra-security-modules
infra-security-modules:
	@test "$$(trivy --version | head -n 1)" = "Version: 0.77.0" || { echo "Install Trivy 0.77.0." >&2; exit 1; }
	@cache_dir="$$(mktemp -d)" || exit 1; \
	trap 'rm -rf "$$cache_dir"' EXIT; \
	status=0; \
	for module in infrastructure/terraform/modules/*; do \
		trivy --cache-dir "$$cache_dir" config --skip-check-update --tf-exclude-downloaded-modules --severity HIGH,CRITICAL --exit-code 1 "$$module" || status=1; \
	done; \
	exit "$$status"
