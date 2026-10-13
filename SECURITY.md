# Security policy

AgentOps separates organization teams, constrains tool execution to the
private gateway and uses independent approval for high-risk operations.
Synthetic demo credentials are valid only in the local disposable realm.
See the [threat model](docs/THREAT_MODEL.md) and [security assessment](docs/security/FINAL_ASSESSMENT.md)
for scope and residual risks.

Report suspected vulnerabilities privately to the designated project
maintainer. Once a repository is published, use its private security
advisory channel when available. Include the affected version, tested
environment, expected enforcement and minimal redacted evidence. Avoid
personal data, customer artifacts, real credentials or unrestricted
reproduction payloads.

The local release candidate has observed functional and recovery evidence.
External security review and remediation of release-image findings remain
required before deployment approval. Follow the
[staging authorization procedure](docs/runbooks/AWS_STAGING.md) for
cloud validation and credential rotation.
