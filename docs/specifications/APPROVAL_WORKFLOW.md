# Human approval protocol
Create PENDING row and audit in same transaction as invocation WAITING_APPROVAL. Approval UI shows exact normalized arguments (redacted if needed; if redaction prevents informed decision, reject), agent/version, requester, target environment/resource, risk, reason, digest, policy revision, expiry. Default TTL 15 min, bounded by execution deadline. Approver must be active member with approver role, not requester; cannot approve after expiry, cancellation, policy epoch change, tool/profile disable or execution change. Require explicit reason and If-Match revision; transaction locks execution/invocation/approval, checks DB time and digest; write immutable decision and outbox in same transaction. Duplicate same idempotency key returns original; competing approve/reject gets conflict. Temporal signal wakes workflow, which reloads DB. Rejection/expiry returns safe denial to runtime or ends run; no dispatch. Approval consumed exactly once at dispatch claim; if authorization becomes stale invalidate; no reuse on new invocation. No approval by LLM, email link or automatic timeout. Audit approval requested, decided, invalidated, expired, consumed and dispatch outcome. Race tests with concurrent approve/reject, expire/approve, revoke/dispatch and duplicate dispatch; document irreversible external-call boundary.

AO-014 creates the request when the gateway journals a require-approval
decision. Only team approvers and auditors can read the approval. An active
approver other than the requester can decide it. Mutation replay preserves
the original result. PostgreSQL protects the approval digest, expiry, and
decision from edits.

The worker suspends progression on a Temporal timer. An outbox event
with the approval ID wakes the workflow, which reloads authoritative
state through the gateway. Periodic rechecks handle expiry and missed
signals. Elapsed deadlines include the wait. Active runtime budgets exclude
it. Approval cancellation is recorded with the execution cancellation.
The gateway exposes transactional consumption for the AO-015 dispatch claim.
