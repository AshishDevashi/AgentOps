# AWS staging authorization and verification

**BLOCKED.** The staging account and cost ceiling are pending. Obtain
explicit approval before any live AWS command. A high or critical image
finding blocks publication under the release gate.

## Information required for approval

| Decision | Required input |
|---|---|
| Account and region | Dedicated sandbox account ID, approved region and two available zones. eu-west-2 is the proposed region. |
| Footprint | S3 state and locks, KMS, VPC/endpoints, ECR, budget, HTTPS ALB, private ECS, RDS, task roles, Secrets Manager, CloudWatch, CloudTrail, archive and optional outbound proxy. |
| Costs | Dated estimate, budget amount and teardown deadline. Include endpoint hours by zone, ALB, Fargate, RDS and retained backups, KMS, ECR, S3, logs, optional egress proxy and bounded model requests. Alerts do not impose a hard cap. |
| Permissions | Federated state and infrastructure operators, distinct GitHub OIDC plan and deploy roles, and exact gateway and sandbox tool task roles. |
| Security | Approved ingress CIDRs, workload trust materials, identity issuer, state and archive retention, and the exact tagged synthetic reboot target. |
| Cleanup | Name the operator who will pause jobs, review retained storage, tear down authorized resources and check billing. |

Confirm an issuer compatible with same-origin discovery. External OIDC
and staging Keycloak are reviewable candidates. Cognito hosted endpoints
may use a distinct origin and require a reviewed endpoint allowlist.
Confirm the selected Bedrock model, entitlement, and exact IAM resource,
and the quotas for its region, Fargate vCPU and launch rate, subnet IPs,
RDS, and interface endpoints. No live quota or model check has run.
An active turn requires one Fargate task. Waiting for approval releases
that compute, and real startup time remains to be measured.

Review the gateway's allowlisted service routes and ensure the runner
reaches only the private gateway and artifact paths. The S3 endpoint
permits exact ECR layers and configured checkpoint traffic. IAM and Cost
Explorer connectivity, sandbox bucket aliases, Bedrock, and outbound
OIDC or external model proxy rules need separate approval. Confirm
audit retention, RDS final snapshot choice, alarm recipient, and the
independent verifier of the checkpoint public key.

## Authorized procedure

1. Record account, role, region, commit, change approval, dated estimate
   and quota evidence. Verify identity with AWS STS before using the role.
2. Initialize and plan the separate bootstrap and staging roots. Review
   and sign off on the exact saved plan in approved encrypted storage.
   The current batch runs no apply.

   ```sh
   terraform -chdir=infrastructure/terraform/bootstrap init -lockfile=readonly
   terraform -chdir=infrastructure/terraform/bootstrap plan -var-file=/secure/bootstrap.tfvars -out=/secure/bootstrap.tfplan
   terraform -chdir=infrastructure/terraform/environments/staging init -lockfile=readonly -backend-config=/secure/staging.backend.hcl
   terraform -chdir=infrastructure/terraform/environments/staging plan -var-file=/secure/staging.tfvars -out=/secure/staging.tfplan
   ```

3. Publish passed scan-tested image digests. Begin with zero desired
   counts. Provision ACM and DNS, SQL roles, service secrets and Temporal
   schemas and namespace. Run the standalone migration and verify its
   role, exit code, version and forward compatibility. Review the exact
   launcher revision and ECS PassRole before enabling the private broker.
4. Verify TLS and ALB health, the BFF PKCE callback, active membership
   scope and role separation. Verify an ECS identity can obtain one bound
   capability, and replay, another task identity, arbitrary task revisions,
   and direct runner AWS, STS, database and Temporal access are denied.
5. Verify KMS encryption, archive object retention, CloudTrail management
   and state access events, alarm delivery, signature continuity and an
   isolated restore. Record CloudWatch service evidence.
6. With a separately approved provider budget, run one bounded model
   smoke and scoped AWS read. Reboot only the exact synthetic instance
   after independent invocation approval. Correlate the invocation digest,
   trace, STS source identity, CloudTrail request and provider result.
   Verify rejection or expiry produced no reboot, and keep reconciliation
   evidence for any uncertain outcome.
7. Pause new work and archive schedules, revoke temporary access and
   capture approved evidence. Review the destruction plan. Account for
   retained snapshots, CloudTrail logs, locked objects, ECR, log groups,
   DNS and KMS deletion windows. Check billing and sign off on teardown.

All live steps are **NOT RUN**. See the [pipeline procedure](PIPELINE.md),
[workload configuration](../../infrastructure/terraform/WORKLOADS.md) and
[audit restore procedure](AUDIT_RECOVERY.md).
