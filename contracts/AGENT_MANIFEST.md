# Declarative manifest v1
```yaml
apiVersion: agentops.io/v1
kind: Agent
metadata:
  name: cloud-investigator
spec:
  description: Investigate sandbox infrastructure
  instructions: Inspect allowed resources and report evidence.
  model:
    provider: fake
    model: demo-v1
  identityProfile: sandbox-readonly
  policy: infrastructure-readonly
  tools:
    - name: aws.ec2.list_instances
      version: 1
    - name: aws.cloudwatch.get_metrics
      version: 1
  limits:
    maxToolCalls: 20
    maxModelTurns: 12
    maxTotalTokens: 16000
    maxActiveSeconds: 300
    maxElapsedSeconds: 86400
```
Strict safe YAML parser with duplicate keys rejected, aliases disabled or bounded, no custom tags; max 64 KiB; same canonical JSON for portal and YAML. Required all shown fields, description max 512 chars, instructions max 8192, name DNS slug <=63, provider enum fake/openai_compatible/bedrock; model must match admin catalog. Tools unique name/version, max 20, preinstalled only. Profiles and policy aliases resolved to scoped IDs during publication. No secrets, endpoint URLs, arbitrary executable code or ARN fields. Version generated server-side. JSON Schema draft 2020-12 generated in AO-005; `additionalProperties:false` throughout.

The generated [draft 2020-12 schema](agent-manifest-v1.schema.json) can be
reproduced with `make manifest-schema`. The API also checks the configured
model catalog, tool grants, cross-field limits, and scoped registry references.
The local catalog currently allows `fake/demo-v1`.
