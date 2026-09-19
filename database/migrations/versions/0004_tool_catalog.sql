-- Immutable snapshot of reviewed AO-006 tool version 1 definitions.
INSERT INTO agentops.tools (slug) VALUES ('aws.ec2.list_instances') ON CONFLICT (slug) DO NOTHING;
INSERT INTO agentops.tool_versions (tool_id,version,input_schema,output_schema,adapter_key,risk,digest)
SELECT id, 1, $json${"additionalProperties": false, "properties": {"region": {"enum": ["eu-west-2", "us-east-1", "us-west-2"], "type": "string"}, "state": {"enum": ["pending", "running", "stopping", "stopped", "shutting-down", "terminated"], "type": "string"}}, "required": ["region"], "type": "object"}$json$,
$json${"additionalProperties": false, "properties": {"instances": {"items": {"additionalProperties": false, "properties": {"id": {"maxLength": 19, "minLength": 1, "pattern": "^i-([0-9a-f]{8}|[0-9a-f]{17})$", "type": "string"}, "state": {"enum": ["pending", "running", "stopping", "stopped", "shutting-down", "terminated"], "type": "string"}, "tags": {"additionalProperties": false, "properties": {"AgentOpsManaged": {"maxLength": 128, "minLength": 1, "type": "string"}, "Name": {"maxLength": 128, "minLength": 1, "type": "string"}}, "required": [], "type": "object"}}, "required": ["id", "state", "tags"], "type": "object"}, "maxItems": 100, "type": "array"}}, "required": ["instances"], "type": "object"}$json$, 'aws.ec2.list_instances', 'low',
decode('c33ebddd83ec717e7464b2eefac3b8307f4cbc21672a8d71cd9a297bcc1293fa','hex') FROM agentops.tools WHERE slug='aws.ec2.list_instances'
ON CONFLICT (tool_id,version) DO NOTHING;
INSERT INTO agentops.tools (slug) VALUES ('aws.cloudwatch.get_metrics') ON CONFLICT (slug) DO NOTHING;
INSERT INTO agentops.tool_versions (tool_id,version,input_schema,output_schema,adapter_key,risk,digest)
SELECT id, 1, $json${"additionalProperties": false, "properties": {"instance_id": {"maxLength": 19, "minLength": 1, "pattern": "^i-([0-9a-f]{8}|[0-9a-f]{17})$", "type": "string"}, "metric": {"enum": ["CPUUtilization", "StatusCheckFailed"], "type": "string"}, "window_minutes": {"maximum": 60, "minimum": 5, "type": "integer"}}, "required": ["instance_id", "metric", "window_minutes"], "type": "object"}$json$,
$json${"additionalProperties": false, "properties": {"points": {"items": {"additionalProperties": false, "properties": {"timestamp": {"maxLength": 20, "minLength": 1, "pattern": "^\\d{4}-\\d{2}-\\d{2}T\\d{2}:\\d{2}:\\d{2}Z$", "type": "string"}, "value": {"minimum": 0, "type": "number"}}, "required": ["timestamp", "value"], "type": "object"}, "maxItems": 60, "type": "array"}}, "required": ["points"], "type": "object"}$json$, 'aws.cloudwatch.get_metrics', 'low',
decode('7460b455c99f777e02b441b87c18e18231bf254c267b63070ecc4507dba239ca','hex') FROM agentops.tools WHERE slug='aws.cloudwatch.get_metrics'
ON CONFLICT (tool_id,version) DO NOTHING;
INSERT INTO agentops.tools (slug) VALUES ('aws.cloudwatch.query_demo_logs') ON CONFLICT (slug) DO NOTHING;
INSERT INTO agentops.tool_versions (tool_id,version,input_schema,output_schema,adapter_key,risk,digest)
SELECT id, 1, $json${"additionalProperties": false, "properties": {"log_group_alias": {"maxLength": 63, "minLength": 1, "pattern": "^[a-z0-9]([a-z0-9-]*[a-z0-9])?$", "type": "string"}, "window_minutes": {"maximum": 30, "minimum": 5, "type": "integer"}}, "required": ["log_group_alias", "window_minutes"], "type": "object"}$json$,
$json${"additionalProperties": false, "properties": {"lines": {"items": {"maxLength": 1024, "minLength": 1, "type": "string"}, "maxItems": 50, "type": "array"}}, "required": ["lines"], "type": "object"}$json$, 'aws.cloudwatch.query_demo_logs', 'medium',
decode('9cb8a95c631b4e7f90e7481a6efc1caa64b97e4f28af75e2939cc4459eab3770','hex') FROM agentops.tools WHERE slug='aws.cloudwatch.query_demo_logs'
ON CONFLICT (tool_id,version) DO NOTHING;
INSERT INTO agentops.tools (slug) VALUES ('aws.s3.inspect_bucket') ON CONFLICT (slug) DO NOTHING;
INSERT INTO agentops.tool_versions (tool_id,version,input_schema,output_schema,adapter_key,risk,digest)
SELECT id, 1, $json${"additionalProperties": false, "properties": {"bucket_alias": {"maxLength": 63, "minLength": 1, "pattern": "^[a-z0-9]([a-z0-9-]*[a-z0-9])?$", "type": "string"}}, "required": ["bucket_alias"], "type": "object"}$json$,
$json${"additionalProperties": false, "properties": {"block_public_acls": {"type": "boolean"}, "block_public_policy": {"type": "boolean"}, "ignore_public_acls": {"type": "boolean"}, "restrict_public_buckets": {"type": "boolean"}}, "required": ["block_public_acls", "ignore_public_acls", "block_public_policy", "restrict_public_buckets"], "type": "object"}$json$, 'aws.s3.inspect_bucket', 'low',
decode('d780030517a27272e430026e0d12f44f516205e328aa7bd5406f2367a13fa128','hex') FROM agentops.tools WHERE slug='aws.s3.inspect_bucket'
ON CONFLICT (tool_id,version) DO NOTHING;
INSERT INTO agentops.tools (slug) VALUES ('aws.iam.inspect_demo_role') ON CONFLICT (slug) DO NOTHING;
INSERT INTO agentops.tool_versions (tool_id,version,input_schema,output_schema,adapter_key,risk,digest)
SELECT id, 1, $json${"additionalProperties": false, "properties": {"role_alias": {"maxLength": 63, "minLength": 1, "pattern": "^[a-z0-9]([a-z0-9-]*[a-z0-9])?$", "type": "string"}}, "required": ["role_alias"], "type": "object"}$json$,
$json${"additionalProperties": false, "properties": {"has_permissions_boundary": {"type": "boolean"}, "inline_policy_count": {"maximum": 10, "minimum": 0, "type": "integer"}}, "required": ["inline_policy_count", "has_permissions_boundary"], "type": "object"}$json$, 'aws.iam.inspect_demo_role', 'medium',
decode('3a973980135486becba283159ec3db5934cd55a5ea09879c4f4dad575330cd44','hex') FROM agentops.tools WHERE slug='aws.iam.inspect_demo_role'
ON CONFLICT (tool_id,version) DO NOTHING;
INSERT INTO agentops.tools (slug) VALUES ('aws.cost.get_usage') ON CONFLICT (slug) DO NOTHING;
INSERT INTO agentops.tool_versions (tool_id,version,input_schema,output_schema,adapter_key,risk,digest)
SELECT id, 1, $json${"additionalProperties": false, "properties": {"days": {"maximum": 30, "minimum": 1, "type": "integer"}}, "required": ["days"], "type": "object"}$json$,
$json${"additionalProperties": false, "properties": {"services": {"items": {"additionalProperties": false, "properties": {"cost_microusd": {"maximum": 2147483647, "minimum": 0, "type": "integer"}, "service": {"maxLength": 128, "minLength": 1, "type": "string"}}, "required": ["service", "cost_microusd"], "type": "object"}, "maxItems": 100, "type": "array"}}, "required": ["services"], "type": "object"}$json$, 'aws.cost.get_usage', 'low',
decode('1054430985df72a6ae26833e36f83791feea072da68d71dad7bc243701a8f779','hex') FROM agentops.tools WHERE slug='aws.cost.get_usage'
ON CONFLICT (tool_id,version) DO NOTHING;
INSERT INTO agentops.tools (slug) VALUES ('aws.ec2.reboot_instance') ON CONFLICT (slug) DO NOTHING;
INSERT INTO agentops.tool_versions (tool_id,version,input_schema,output_schema,adapter_key,risk,digest)
SELECT id, 1, $json${"additionalProperties": false, "properties": {"instance_id": {"maxLength": 19, "minLength": 1, "pattern": "^i-([0-9a-f]{8}|[0-9a-f]{17})$", "type": "string"}, "reason": {"maxLength": 256, "minLength": 1, "type": "string"}}, "required": ["instance_id", "reason"], "type": "object"}$json$,
$json${"additionalProperties": false, "properties": {"request_id": {"maxLength": 32, "minLength": 1, "pattern": "^[0-9a-f]{32}$", "type": "string"}}, "required": ["request_id"], "type": "object"}$json$, 'aws.ec2.reboot_instance', 'high',
decode('aae59871ca1b5332175e3d252d56e6887ef2fc872e2f4e0170817b5f04d55352','hex') FROM agentops.tools WHERE slug='aws.ec2.reboot_instance'
ON CONFLICT (tool_id,version) DO NOTHING;
