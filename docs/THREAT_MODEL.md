# Threat model (STRIDE + agent-specific risks)
Assets: AWS credentials, agent configurations, team data, approvals, audit history, model budget, availability. Trust boundaries browser/API, worker/runner, runner/model proxy, gateway/OPA, gateway/AWS, DB/telemetry. Model, prompts, tool results and external provider are untrusted. Trusted computing base: control API, gateway, worker, DB, OPA, deployment and identity provider. Malicious cloud admin not fully preventable; external audit checkpoints detect some tampering.

| Threat | Control | Verification / residual |
|---|---|---|
| Prompt injection | deterministic tool allowlist, strict schemas, no shell | injected fixture; allowed reads still disclose scoped info |
| Confused deputy / privilege escalation | team checks, fixed role map, session scope | cross-team/role spoof tests; gateway compromise residual |
| Approval replay or substitution | digest, expiry, transaction claim, independence | race tests; external action atomicity impossible |
| Credential exfiltration | runner no AWS access except isolated bootstrap, proxy secrets, redaction | IAM negative tests; provider sees intended prompts |
| SSRF / egress | no arbitrary URLs, fixed endpoints, restricted network | URL input rejection, network tests |
| Cross-team data leak | scoped FK/RLS, API checks, SSE reauth | negative tests across all routes |
| Audit tamper | append-only DB, signed external checkpoint, CloudTrail | chain verification; privileged admin threat residual |
| DoS / cost abuse | quotas, deadlines, token reservations, bounded output | load/budget tests; provider billing uncertainty |
| Supply chain | locks, pinned images, scans, PR review, SBOM | CI evidence; unknown vulnerabilities remain |
| Workflow replay / duplicate writes | stable IDs, dispatch journal, UNKNOWN reconciliation | fault injection |
| Model hallucination | evidence refs, output validation, no autonomous high-risk actions | scenario tests; correctness not guaranteed |

Risk acceptance requires named owner and written ADR. Do not claim prompt injection prevention in absolute terms; measure unauthorized action blocking in scoped scenarios. No real customer data or production resources in tests.
