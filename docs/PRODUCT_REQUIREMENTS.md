# Product requirements
## Goal
Self-hosted platform to register versioned AI agents, run constrained cloud operations, enforce deterministic authorization, request human approval, and observe/audit execution. Audience: platform engineers, operators, security reviewers and academic assessors.

## Personas and journeys
Developer publishes declarative agent with approved tools; operator starts execution and observes steps; independent approver reviews exact proposed action; auditor correlates app audit with CloudTrail; admin configures teams, environments and role profiles. A viewer can inspect only authorized team metadata. No public self-registration.

## Release scope
P0: one organization/multiple teams, OIDC, immutable agent versions, fixed tool registry, OpenAI-compatible and Bedrock providers, durable execution, scoped AWS roles, OPA, approvals, logs/metrics/traces, audit, UI, local compose and Terraform staging. Five reference agents, with three read-only categories plus incident investigation and sandbox remediation. P1: scheduled runs, notification integrations, cost budgets per team, additional tools. Out of scope: arbitrary code, multi-org SaaS, Kubernetes, autonomous production writes, external MCP servers, model training, unrestricted internet, billing.

## Demo outcomes
A read-only investigation succeeds; injected request for a forbidden action is denied; remediation waits for independent approval; approved sandbox action executes once or enters explicit reconciliation; audit and trace correlate. Offline demo must work without an API key or AWS. Real AWS demo is separately gated. Success is evidenced by test reports, not screenshots alone.
