# Reference agents and fixtures
Each is a declarative YAML plus scripted fake-model scenario, expected tool sequence, allowed profile, expected output and regression tests. 1 Infrastructure investigator: list instances, metrics; report evidence and uncertainty. 2 Security auditor: inspect demo bucket and role; flag public access/misconfiguration, no writes. 3 Cost optimizer: get_usage and list instances; recommendations only, synthetic cost data for offline demo. 4 Incident investigator: metrics and bounded demo logs; distinguish hypothesis from evidence. 5 Remediation: propose reboot only tagged sandbox instance; independent approval, report AWS request ID and outcome; reboot does not guarantee service recovery. No production mutation. Fake fixtures: healthy and unhealthy instance, malformed tool call, injected log text requesting forbidden action, timeout, duplicate dispatch, approval rejection/expiry. All examples default fake provider; real model optional; real AWS explicitly enabled using sandbox profiles and human-approved deploy. Demonstrate real provider separately from deterministic tests; model output is probabilistic.

## Checked-in scenarios

| Manifest | Authorized operations | Expected synthetic evidence |
|---|---|---|
| `aws-infrastructure-investigator/v1.yaml` | List instances, read CPU metrics | One running instance and a 12.5% CPU sample |
| `cloud-security-auditor/v1.yaml` | Inspect the configured bucket and role | Public-access block settings and a role permissions boundary |
| `aws-cost-optimizer/v1.yaml` | Read aggregate cost, list instances | USD 1.84 of synthetic compute cost and bounded inventory |
| `incident-investigator/v1.yaml` | Query the configured log alias, read a status check | A synthetic readiness timeout and a failed status check |
| `sandbox-remediator/v1.yaml` | Read a status check, request one reboot | An independently approved fake reboot receipt |

The manifests use separate team-scoped identity profiles and policy
bindings. The remediation policy permits a reboot proposal only for the
registered, tagged synthetic instance and requires independent approval.
Each model scenario asks for one tool per turn. The gateway verifies each
request and passes the validated response back as untrusted data. The
incident scenario can also propose an out-of-scope target to demonstrate
denial. A rejected remediation produces an audit event and no reboot call.

Run `make reference-test` to check all five contracts. After local
bootstrap and the pinned Chromium installation, run `make demo` to
provision a disposable stack, sign in, publish and execute the manifests,
and check the audit, Tempo trace, and Prometheus dispatch counter through
Grafana. The first run may fetch pinned dependencies or public images.
Subsequent runs use the cached artifacts and require no provider keys.
