# Secure tool gateway
Gateway is only infrastructure dispatch path. Worker sends execution and invocation IDs, never authority. Load immutable agent/tool versions, identity profile, live policy epoch, user/team status, budget, environment and canonical args from DB. Reject stale or disabled configuration; validate JSON schema; normalize resource references; check tool grant, risk and fixed environment constraints; evaluate OPA; persist decision/audit. For high risk enforce approval regardless of policy allow. Critical tools absent/deny. Re-check same gates at dispatch. Atomically claim invocation and consume valid approval in DB, commit DISPATCHING and audit before calling AWS. Recheck active state at claim; document small revocation-to-external-call race (cannot make DB and AWS atomic). Do not retry uncertain writes, including crashes after claim before call; mark UNKNOWN after lease deadline, reconcile CloudTrail/resource state; only new human-approved invocation can retry when justified. Reads may retry with bounded attempts. Return sanitized typed result; reject oversized results; redact secrets and sensitive values before persisting. No raw boto3 method name from model.

| Tool v1 | Input contract | Result / constraints |
|---|---|---|
| aws.ec2.list_instances | region enum, optional state enum | max 100 id/state/tags (allowlisted tags), paginated internally, sandbox account |
| aws.cloudwatch.get_metrics | instance_id, metric enum CPUUtilization/StatusCheckFailed, window_minutes 5–60 | bounded timestamp/value array, known sandbox instance |
| aws.cloudwatch.query_demo_logs | log_group_alias, window_minutes 5–30 | fixed query template, redacted <=50 lines; no raw query |
| aws.s3.inspect_bucket | bucket_alias | boolean public-access configuration only; no object bodies |
| aws.iam.inspect_demo_role | role_alias | limited policy summary; no raw unrestricted IAM inventory |
| aws.cost.get_usage | days 1–30 | aggregated service cost, no account identifiers in output |
| aws.ec2.reboot_instance | instance_id, reason <=256 chars | approved sandbox instance with AgentOpsManaged=true; AWS request ID; high risk; no auto retry |

All schemas strict, ID format checked, aliases server-side; AWS region/environment resolved from profile. `Adapter.execute(ValidatedInvocation, ScopedCredential) -> ToolResult` with status, safe data, provider_request_id, retry classification. Tool registration via reviewed code/config deployment only; portal registry read-only v1. No arbitrary plugin uploads. Fake adapter implements same schemas and idempotency journal.

AO-006 installs the reviewed [tool catalog](../../contracts/tool-catalog-v1.json)
with a versioned migration snapshot. `make tools-schema` regenerates both
artifacts for review. The read API returns only installed versions granted by
an enabled profile in the selected team. Synthetic adapters validate input
again at entry, validate their output, and reject changed invocation digests.
Their journal is process-local and their results remain deterministic across
restarts. Durable dispatch and reconciliation are scheduled for AO-015.

AO-013 authenticates worker requests using a deployment-owned proof with a
20-second lifetime. The proof binds the audience, HTTP method, and resource
path. The runner uses a separate one-turn credential. The worker submits
references only. Under the execution lock, the gateway loads and verifies
the committed proposal, published tool and profile grants, current policy,
sandbox resource metadata, deadlines, and remaining tool budget. It
records the decision, invocation digest, timeline event, and audit event in
one transaction. A replay returns the same authorization decision.

Migration 0011 stores proposal arguments using a separate gateway-only
AES-256-GCM key with team, execution, and ordinal as associated data. Model
arguments stay out of Temporal history. The local resource resolver accepts
only the synthetic account and registered fixture aliases. Existing
unprocessed proposals without ciphertext are denied. Dispatch depends on
AO-014 and AO-015.

AO-015 rechecks the immutable digest, current configuration, OPA decision,
budget, and independent approval under the execution lock. The same
transaction consumes the approval, commits a leased dispatch claim, and
appends the audit event. Only then does the fixed fake adapter run. Retries
read the existing journal. An expired claim becomes UNKNOWN, including
when a process failed after committing the claim and before reaching the
adapter. The gateway sweeps abandoned claims after restart.

There is a small interval between the committed claim and the external
call. Cancellation or revocation during that interval cannot undo the
claim, and the gateway records the actual outcome when available. An
authorized administrator can append confirmed evidence to an UNKNOWN
invocation and close the execution. The invocation remains UNKNOWN in
the dispatch journal and cannot make another provider call.

AO-016 adds the seven fixed AWS SDK adapters. An opt-in staging gateway
loads a deployment-controlled profile map keyed by team, environment,
account, region, and alias. The gateway requires an ECS task role. STS
sessions expire after 900 seconds and bind source identity and the team
session tag. Each session policy scopes one operation. Reads of EC2
targets verify the account, registered ID, and managed tag. Reboot verifies
the tag again and uses one SDK attempt. The resolver session has read
permissions only. Live IAM, task identity, CloudTrail, and network checks
are deferred to AO-026.

Some AWS read operations require wildcard resource permissions. The
adapter limits EC2 reads to registered instance IDs, filters Cost
Explorer to the configured linked account, and fixes metric dimensions.
Configure the role trust and effective IAM policy before staging and
review the resulting permissions against the AWS service references.
[STS AssumeRole](https://docs.aws.amazon.com/STS/latest/APIReference/API_AssumeRole.html)
· [EC2 service authorization](https://docs.aws.amazon.com/service-authorization/latest/reference/list_ec2.html)
