# Fixed tool development

Tools belong to reviewed repository code. A typical addition requires a
new immutable catalog version, strict input and result schemas, a fixed
adapter and scoped resource metadata rules. Use symbolic aliases resolved
by trusted deployment configuration. The API, model output and runner
cannot select a different SDK method or role.

1. Add an explicit contract with bounds, risk, idempotency and failure
   classification. Document the data returned to the model and how it is
   redacted. Give critical actions a deny outcome and high-risk writes
   independent approval.
2. Implement the deterministic fake operation and a narrowly scoped AWS
   adapter. Verify account, region, aliases and trusted tags where required.
   Use strict SDK request stubs before any authorized staging call.
3. Extend the reviewed install migration and regenerate catalog evidence
   using `make tools-schema`. Keep the prior migration snapshot immutable.
4. Test invalid inputs and outputs, missing grants, resource mismatch,
   stale policy or approval, duplicate dispatch, and the outcome when a
   provider call may have completed. Exercise gateway and audit evidence.
5. Review the target role and exact resource permissions. AWS staging and
   publication require separate approval.

The existing [tool gateway specification](TOOL_GATEWAY.md) lists the
supported methods and their result limits.
