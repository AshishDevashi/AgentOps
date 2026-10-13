# Policy examples

This constrained rule document permits inventory in the synthetic sandbox
and asks for independent approval for a known managed instance.

```json
{
  "rules": [
    {
      "tool": {"name": "aws.ec2.list_instances", "version": 1},
      "decision": "allow",
      "environments": ["sandbox"]
    },
    {
      "tool": {"name": "aws.ec2.reboot_instance", "version": 1},
      "decision": "require_approval",
      "environments": ["sandbox"],
      "resource_aliases": ["synthetic-instance"],
      "tags": {"AgentOpsManaged": "true"}
    }
  ]
}
```

A different alias, unknown resource metadata, exhausted budget or stale
policy produces a denial under the reviewed evaluator. A matching explicit
deny takes precedence. Activating a policy version invalidates stale
approvals. Preview through the authenticated portal and verify activation
evidence with `make policy-test`. The repository accepts reviewed Rego
through deployment rather than through a user-authored policy document.
