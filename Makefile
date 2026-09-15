PY_RUN := uv run --locked
PORTAL := pnpm --filter @agentops/web-portal

.PHONY: bootstrap check-config lint typecheck test security up down integration e2e demo reset-demo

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
	$(PY_RUN) pytest

security: check-config
	gitleaks git --log-opts=--all --redact .
	gitleaks git --pre-commit --staged --redact .
	gitleaks git --pre-commit --redact .
	$(PY_RUN) pip-audit --local
	pnpm audit

up down integration:
	@echo "$@ requires the Compose baseline from AO-002." >&2
	@exit 1

e2e:
	@echo "e2e requires the portal and workflows from AO-018 and AO-019." >&2
	@exit 1

demo:
	@echo "demo requires the reference agents and fixtures from AO-020." >&2
	@exit 1

reset-demo:
	@test "$${CONFIRM_LOCAL_RESET:-}" = "1" || { echo "Local demo reset requires CONFIRM_LOCAL_RESET=1." >&2; exit 1; }
	@echo "reset-demo requires local synthetic demo data from AO-020." >&2
	@exit 1
