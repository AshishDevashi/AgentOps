# Observability
OTel SDK in each service -> private collector -> Prometheus metrics, Tempo traces, Loki logs; ECS logs also CloudWatch. Local Grafana provision dashboards and data sources. Staging observability private via authenticated access, encrypted retention; production reference managed/HA storage options. Pin GenAI convention version; use execution_id and trace_id in logs/spans, not metric labels. Trace across API->outbox/worker via links, runner->proxy, gateway->OPA/STS/AWS; long approval wait separate spans linked to original rather than holding span for hours. Never capture raw prompts, model reasoning, credentials, tool bodies or PII by default. Structured log fields service, environment, severity, timestamp, request_id, trace_id, execution_id, event, error_code. Audit is separate mandatory transactional record, not best-effort telemetry.

Metrics (Prometheus naming): `agentops_executions_total{state}`, `agentops_execution_duration_seconds`, `agentops_active_executions`, `agentops_tool_calls_total{tool,outcome}`, `agentops_tool_call_duration_seconds{tool}`, `agentops_policy_decisions_total{decision}`, `agentops_approvals_pending`, `agentops_approval_wait_seconds`, `agentops_model_tokens_total{provider,direction}`, `agentops_model_cost_usd_total{provider}`, `agentops_model_request_duration_seconds{provider}`, `agentops_outbox_lag_seconds`, `agentops_unknown_invocations`. Bounded labels only. Dashboard groups health, execution, security, models, infrastructure. Alert proposals: API 5xx >5% 5m with minimum traffic, outbox lag >60s 5m, any UNKNOWN write, policy unavailable 1m, pending approvals near expiry, budget exhaustion. Alertmanager local; staging CloudWatch alarms/SNS configured by admin. Audit archive daily encrypted S3 with versioning, optional Object Lock chosen at bucket creation; checkpoints signed with dedicated key; CloudTrail management events plus selected S3 data events if required. Test collector outage does not bypass security; queue bounded/drop telemetry with counters, audit failure blocks dispatch.

AO-017 uses the pinned OpenTelemetry SDK and GenAI semantic conventions.
The Control API saves a W3C parent identifier on execution submission.
The worker links outbox delivery and each turn to that parent. Private
HTTP calls carry trace context to the runner and gateway. SQL spans record
the operation type and database system. SDK spans use fixed operation
names. Application payloads and exception text stay out of exported traces.

The Collector exports metrics to Prometheus, traces to Tempo, and
structured logs to Loki. Grafana provisions seven dashboards and three
data sources. Alertmanager receives local alerts. The loopback collector
and Grafana ports are opt-in, and Grafana requires local authentication.
Prometheus, Loki, Tempo, and Alertmanager remain on the internal bridge.
Dashboard data is aggregate operational telemetry available to local
infrastructure operators. The application leaves team-scoped audit data
in PostgreSQL under separate authorization.

Set `AGENTOPS_OTLP_ORIGIN` to the private collector origin for each
application process. Export is asynchronous and bounded. Model estimates
use deployment-provided `AGENTOPS_MODEL_PRICES`, a JSON map keyed by
`provider:model` with `input_microusd_per_million` and
`output_microusd_per_million`. Missing prices omit the metric for that
provider. The synthetic model has zero cost.

[OpenTelemetry GenAI conventions](https://opentelemetry.io/docs/specs/semconv/gen-ai/) · [Grafana Loki OTLP ingestion](https://grafana.com/docs/loki/latest/send-data/otel/)
