# Mandatory instructions for the coding agent
You are implementing AgentOps, not designing a new product. Read README and the entire relevant spec before modifying code. Start at AO-001. One ticket per branch/PR; do not mark a ticket complete merely because code compiles.

## Non-negotiable boundaries
- No arbitrary code uploads, shell tools, unrestricted URLs, model-controlled IAM role ARNs or raw boto3 tools.
- LLM output and tool responses are untrusted data. All side effects pass through the gateway; default deny, fail closed. No secrets in prompts, traces, workflow history or source control.
- Enforce team scope server-side on every resource lookup, including lists and SSE. Never trust caller-supplied team/role claims without server-side validation.
- Never grant runner infrastructure permissions. Gateway alone may assume preconfigured narrowly scoped roles. No static AWS credentials in cloud.
- Approval binds exact immutable invocation digest, authorized approver, policy revision and expiry; revalidate immediately before dispatch. Never auto-retry an ambiguous external write.
- Do not deploy, apply Terraform, push images, spend money, or modify actual cloud resources without human authorization. Default to fake providers and synthetic fixtures.

## Work protocol
Before coding: state ticket, files, dependencies, acceptance tests, threats and migration implications. During coding: small typed modules; add negative tests before considering functionality complete. After coding: run relevant checks; report commands, actual results, missing checks, limitations and next ticket. Do not fabricate results. Keep contracts, docs and migrations aligned. New dependencies require justification and lockfiles; architecture changes require ADR review. Never silently bypass a failing security test. Human approves PR and cloud changes.

## Commands to implement
`make bootstrap`, `make up`, `make down`, `make lint`, `make typecheck`, `make test`, `make integration`, `make e2e`, `make security`, `make demo`, `make reset-demo`. CI uses the same targets. Destructive reset requires explicit local-only confirmation.

## Release evidence
Run the local acceptance targets from README using disposable synthetic
fixtures. Record the exact observed results and cite test or scanner
artifacts. Keep backend state, private plans, credentials and generated
runtime evidence out of Git. Staging IAM and live qualification require
explicit sandbox approval. Production and hosted release status require
their actual acceptance evidence and human sign-off.
