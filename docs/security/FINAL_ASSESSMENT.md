# Final security assessment

The assessment covers local AgentOps code and pinned release images.
The local controls map to the [threat model](../THREAT_MODEL.md),
[security regression matrix](REGRESSION_MATRIX.md), and
[observed test evidence](../progress/TEST_EVIDENCE.md).

| Control | Local evidence | Residual validation |
|---|---|---|
| OIDC, server-checked roles, CSRF and tenant scope | Real Keycloak browser login, forged and expired identity tests, cross-team API/SSE negatives | Approved staging issuer and hosted verification |
| Database role isolation, RLS and migration privilege | Dedicated role grants, scope reset and cross-team FK tests | Review live RDS task logins and parameter settings |
| Fixed runner and gateway authorization | Signed proof wire tests, one-time PostgreSQL binding, fail-closed OPA, disallowed resource and schema negatives | ECS task identity binding, endpoints, quotas and direct-runner denial |
| Independent approval and dispatch reliability | Correct digest, cancellation and expiry races, replay, UNKNOWN and human reconciliation | CloudTrail correlation and approved sandbox write |
| Credential handling and telemetry | No logged prompts, secrets or arbitrary tool identifiers under tested fixtures. Redacted results and bounded metric labels. | Provider redaction and external operational review |
| Audit integrity | Append permissions, hash chain, external signature tamper checks and isolated restore | Real KMS, CloudTrail, Object Lock delivery and restore |
| Supply chain | Locked package and image versions, Gitleaks, advisories, Trivy, SBOM reports and checked workflow syntax | Remediate image findings and verify protected hosted jobs |

## Open findings

| Severity and scope | Exploitability and observed mitigation | Release impact |
|---|---|---|
| High container findings across 12 of 14 images | Some reports concern shared OS and compiled dependencies. Network exposure and enabled code paths vary by service. Non-root tasks and private routing reduce exposure, and current reachability remains unverified. Review each advisory and upstream patch or rebuild, then re-scan. | Publication and hosted deployment remain blocked. |
| High OS findings in the Python Trixie images and Collector runtime | Trivy reports shared util-linux, library and embedded native dependency findings. A recent base update removed the two detected Bookworm critical findings. Many remaining library findings have no fixed version in the report. | The gate remains failed even when application package advisories pass. |
| High findings in Temporal and observability | The reports include component code and dependencies including TLS or network libraries. Loki passed after a patch update. The Grafana and Alertmanager updates reduced their findings. The remaining exposure and feasible upstream fixes require review. | Keep cloud release blocked and maintain the private local evaluation boundary. |
| High AWS-0053 on the internet-facing ALB | The approved browser entry uses ACM HTTPS and explicit operator CIDRs. Other services are private. Verify actual CIDRs and route exposure during authorized staging. | Pending review of the intended ingress and residual network risk. |
| High AWS-0132 on the ALB log sink | ALB access log delivery supports SSE-S3. The separate private bucket uses TLS, SSE-S3, a constrained service principal and a lifecycle. The signed audit archive uses a customer-managed KMS key. | Pending review of the intended telemetry encryption. |
| Low S3 state bucket access logging | Trivy detects absent server access logging on the state bucket. AO-025 adds CloudTrail S3 data-event scope for the state and locking prefix. Delivery and retention still require real validation. | Track for staging review. |
| Residual privileged administrator and signer risk | Ordinary users cannot modify records. A privileged operator or compromised signer still affects the trust model. Separate key, governance retention and independent verification narrow the risk. | Requires external review and release sign-off. |

The remediated Trivy run reported 411 high finding instances and zero
critical across 14 images. Shared dependencies can repeat a finding
across images. Raw reports and CycloneDX SBOMs are generated locally
under `.local/release/images-final/`. No findings were suppressed.
[Image results and reported fix availability](../release/CONTAINER_EVIDENCE.md)

The separate `make infra-security-modules` gate exposes both ALB findings without suppression.
[AWS ALB access log encryption](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/enable-access-logging.html)

These counts establish a release gate failure and do not establish
exploitability for every occurrence. Review risks against the
[OWASP GenAI project](https://genai.owasp.org/llm-top-10/) and relevant
component advisories without treating tests as universal resistance to
prompt injection.
