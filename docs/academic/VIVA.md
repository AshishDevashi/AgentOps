# Viva preparation

**What problem is AgentOps trying to solve?**

It lets operators ask an agent to investigate resources while retaining
deterministic authority over every external side effect.

**Why does the runner have no AWS tool role?**

A model or external response can produce unexpected proposals. The runner
is constrained to one turn and the gateway verifies the actual execution,
tool version, policy, budget and resource before dispatch.

**What does the approval digest bind?**

It binds the execution and invocation, immutable version identifiers,
canonical arguments, environment, identity profile and policy revision.
Expiry and the independent approver are checked at claim time.

**What happens if an AWS operation succeeds but its response is lost?**

The invocation becomes UNKNOWN. An operator collects provider or
CloudTrail evidence and records reconciliation. The original invocation
is unable to dispatch a second time.

**Why use Temporal and PostgreSQL together?**

Temporal persists orchestration progression and timers. PostgreSQL
stores authorized business state. The transactional outbox bridges them
without losing the execution if a worker temporarily stops.

**Can RLS prevent every administrator tampering scenario?**

Ordinary logins are scoped by grants and row policies. The hash chain and
externally signed checkpoints provide independent tamper evidence. A
privileged administrator and compromised signing key have separate risks.

**What did the performance experiment establish?**

It characterized an instrumented fake workload on one workstation with
a fixed number of users. Use the benchmark report to distinguish queued
work from running work and local measurements from cloud targets.

**Why is this a local release candidate?**

The local functional, security regression, browser and restore evidence
exists. Hosted CI, remediated image gates and independently approved AWS
validation are still required.
