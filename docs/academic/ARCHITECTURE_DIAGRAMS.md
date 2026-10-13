# Architecture diagrams

## System context

```mermaid
flowchart LR
  Dev[Developer] --> Platform[AgentOps]
  Operator[Operator] --> Platform
  Reviewer[Independent approver] --> Platform
  Auditor[Auditor] --> Platform
  Platform --> OIDC[Identity provider]
  Platform --> Model[Configured model provider]
  Platform --> Sandbox[Approved sandbox resources]
```

## Components

```mermaid
flowchart LR
  Portal[React portal] --> BFF[FastAPI BFF]
  BFF --> DB[(PostgreSQL)]
  DB --> Outbox[Leased outbox consumer]
  Outbox --> Temporal[Temporal]
  Temporal <--> Worker[Worker activities]
  Worker --> Runner[Fixed runner]
  Runner --> Gateway[Private gateway]
  Worker --> Gateway
  Gateway --> Policy[OPA decision]
  Gateway --> DB
  Gateway --> Proxy[Model adapter]
  Gateway --> Adapter[Fixed infrastructure adapter]
  BFF & Worker & Gateway --> Collector[OTel Collector]
  Collector --> Observability[Prometheus Tempo Loki and Grafana]
```

## Staging deployment reference

```mermaid
flowchart TB
  Browser[Approved browser CIDRs] --> ALB[HTTPS ALB with ACM]
  subgraph VPC[Two-zone sandbox VPC]
    ALB --> Web[Private portal and control tasks]
    Web --> RDS[(Encrypted private RDS)]
    W[Worker task with launcher role] --> T[Temporal with mutual TLS]
    W --> R[Private one-off runner task]
    R --> G[Private gateway with gateway role]
    G --> RDS
    T --> RDS
    G --> VPCE[Approved private endpoints or egress]
    Web & W & G --> OTel[Private telemetry task]
  end
  VPCE --> AWS[STS and scoped sandbox resources]
  CloudTrail[CloudTrail] --> Archive[(Locked encrypted archive)]
  RDS --> Checkpoint[Dedicated audit exporter]
  Checkpoint --> Archive
```

The deployment configuration is validated with mock plans. Cloud
connectivity, role binding and service startup are live acceptance gates.

## Entity relationships

```mermaid
erDiagram
  ORGANIZATION ||--o{ TEAM : contains
  TEAM ||--o{ MEMBERSHIP : scopes
  USER ||--o{ MEMBERSHIP : holds
  TEAM ||--o{ AGENT : owns
  AGENT ||--o{ AGENT_VERSION : publishes
  POLICY ||--o{ POLICY_VERSION : activates
  AGENT_VERSION ||--o{ EXECUTION : starts
  POLICY_VERSION ||--o{ EXECUTION : governs
  IDENTITY_PROFILE ||--o{ EXECUTION : constrains
  ENVIRONMENT ||--o{ IDENTITY_PROFILE : permits
  EXECUTION ||--o{ RUNNER_SESSION : issues
  EXECUTION ||--o{ TOOL_INVOCATION : records
  TOOL_VERSION ||--o{ TOOL_INVOCATION : validates
  TOOL_INVOCATION ||--o| APPROVAL : requires
  EXECUTION ||--o{ AUDIT_EVENT : correlates
  EXECUTION ||--o{ OUTBOX_EVENT : commits
```

## Execution sequence

```mermaid
sequenceDiagram
  actor Operator
  participant BFF
  participant PG as PostgreSQL
  participant T as Temporal
  participant W as Worker
  participant R as Runner
  participant G as Gateway
  Operator->>BFF: Submit immutable version and task
  BFF->>PG: Commit execution, audit and outbox
  W->>PG: Claim outbox
  W->>T: Start stable workflow ID
  T->>W: Execute one bounded turn
  W->>R: Launch fixed runner
  R->>G: Authorize one-turn model request
  G->>PG: Reserve budget and commit result
  W->>G: Evaluate and dispatch allowed tool
  G->>PG: Commit claim, result and audit
  BFF-->>Operator: Scoped timeline and final state
```

## Approval workflow

```mermaid
stateDiagram-v2
  [*] --> Pending
  Pending --> Approved: Independent authorized decision
  Pending --> Rejected
  Pending --> Expired
  Pending --> Invalidated: Cancel or policy change
  Approved --> Invalidated: Revocation or stale policy
  Approved --> Consumed: Revalidation and journal claim
  Consumed --> Completed: Confirmed external outcome
  Consumed --> Unknown: Ambiguous or expired dispatch
  Unknown --> Reconciled: Human review and receipt
```

## Security trust boundaries

```mermaid
flowchart LR
  subgraph Untrusted
    Browser[Browser request]
    Prompt[Prompt and model proposal]
    Provider[External provider response]
  end
  subgraph Platform
    BFF[Server-side session and team checks]
    Runner[Scoped capability and result nonce]
    Gateway[Schema, scope, OPA and approval checks]
    DB[Role separation and RLS]
  end
  subgraph Operators
    OIDC[Trusted identity provider]
    Role[Approved task and sandbox roles]
    Key[Independent archive key]
  end
  Browser --> BFF
  OIDC --> BFF
  Prompt --> Runner --> Gateway
  Provider --> Gateway
  BFF & Gateway --> DB
  Gateway --> Role
  DB --> Key
```

## CI and release process

```mermaid
flowchart LR
  PR[Unprivileged pull request] --> Tests[Locked tests and mock Terraform]
  PR --> Scan[Image scan and SBOM]
  Tests & Scan --> Review[Review and local or hosted evidence]
  Review --> Auth[Out-of-band sandbox authorization]
  Auth --> Plan[Protected read-only plan job]
  Plan --> Approval[Human review of exact plan and budget]
  Approval --> Rollout[Private migrations and pinned ECS revisions]
  Rollout --> Health[Health and evidence]
  Health --> Restore[Approved rollback if needed]
```
