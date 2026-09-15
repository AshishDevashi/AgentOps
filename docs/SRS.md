# Software requirements specification
| ID | Requirement | Verification |
|---|---|---|
| FR-01 | OIDC login, server-checked team membership and RBAC | cross-team negative tests |
| FR-02 | Register YAML, validate and publish immutable agent versions | schema and immutability tests |
| FR-03 | Start/cancel/list executions; durable orchestration | restart and cancellation tests |
| FR-04 | Only allowlisted versioned tools; validate both input and output | malformed and unknown tool tests |
| FR-05 | OPA allow/deny/require_approval; unavailable policy denies | policy matrix |
| FR-06 | Independent human approval with expiry and bound arguments | race/replay tests |
| FR-07 | AWS temporary credentials scoped to role and operation | sandbox IAM tests |
| FR-08 | Provider adapters and deterministic fake model | adapter contract tests |
| FR-09 | Enforce steps/tokens/time/concurrency/output limits | budget tests |
| FR-10 | Structured audit, execution events and trace correlation | end-to-end trace test |
| FR-11 | Portal pages for lifecycle, tools, policies, audit, approvals | browser tests |
| FR-12 | Local and AWS reproducible deployments | clean install and staging smoke |
| FR-13 | Disable agent, revoke access and cancel outstanding work | revocation race tests |
| FR-14 | Five reference agents with fixture-based tests | demo scenarios |

## Nonfunctional targets (unmeasured)
50 concurrent synthetic executions; control API p95 <300 ms excluding model/tool calls; local policy p95 <50 ms; core line coverage >=80% plus explicit security paths; control-plane monthly SLO 99.9% production reference, not staging guarantee; RPO 24h and RTO 4h initial backup/restore goals. Test workload and environment must be recorded. Default request limit 256 KiB, task 16 KiB, tool response 64 KiB after redaction, 20 tool calls, 12 model turns, 16k total tokens, 300 seconds active time, 24h elapsed deadline, 15 minute approval TTL. Limits configurable downwards by team; admin ceilings. UTF-8 and UTC timestamps; accessible keyboard UI; no raw prompt capture by default.
