# Build and staging pipeline

Pull requests use a read-only GitHub token and run the same local Make
targets. Build and smoke checks use digest-pinned Linux images. Trivy
retains separate vulnerability reports and CycloneDX SBOMs for every image
under `.local/release/images`. High and critical findings fail the job.
PR jobs have no OIDC cloud grant.

The manual staging workflow requires main, a change-record identifier,
an explicit repository authorization flag, and the corresponding protected
GitHub environment. Configure `staging-plan` and `staging-deploy` with
main-only branch policies, independent required reviewers and no
self-approval. Provision the GitHub OIDC provider separately. Pin its
repository subject and audience in IAM. Repositories with immutable claims
must include their owner and repository IDs. [GitHub OIDC to AWS](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws)

| Operation | Authority and result |
|---|---|
| `images` | Build, smoke and scan before credential exchange. Upload to exact dedicated ECR repositories under the commit SHA and record the returned digest. |
| `plan` | Read state and AWS resource metadata with the plan role. Answer with aggregate actions. Keep full review plans in approved encrypted storage, outside Git and CI logs. |
| Review and apply | Review the exact saved plan with authorized state and infrastructure operators. This workflow does not apply Terraform. |
| `deploy` | Run the reviewed migration revision on private subnets, require exit zero, update four exact ECS services, verify ECS stability, revision convergence and HTTPS. |
| `rollback` | Select the recorded previous four revisions in the protected environment. ECS waits for stable service and verifies actual revisions. Forward-compatible schema migrations remain applied. |

Verify the account, saved plan and cost approval before a cloud operation.
The deploy role can pass only the dedicated migration execution role.
Previous revisions and approved rollback DB compatibility are required.
Use version-compatible expand/contract migrations. Escalate a failed
migration or a partially updated service set before rerunning.
