package agentops.policy_v1

engine := "agentops-policy-v1"

matched contains i if {
	some i
	rule := input.rules[i]
	rule.tool == input.context.tool
	input.context.environment in rule.environments
	aliases_match(rule.resource_aliases, input.context.resource.alias)
	every key, value in rule.tags {
		input.context.resource.tags[key] == value
	}
}

aliases_match(aliases, alias) if {
	count(aliases) == 0
} else if {
	alias in aliases
}

has_decision(decision) if {
	some i in matched
	input.rules[i].decision == decision
}

valid_context if {
	input.engine == engine
	is_string(input.policy_version)
	is_number(input.epoch)
	is_string(input.team_id)
	is_array(input.rules)
	is_string(input.context.team_id)
	is_object(input.context.tool)
	is_string(input.context.environment)
	is_boolean(input.context.resource.known)
	is_object(input.context.resource.tags)
	is_number(input.context.budget_remaining)
	input.context.risk in {"low", "medium", "high", "critical"}
}

outcome := {"decision": "deny", "reason_codes": ["invalid_policy_input"]} if {
	not valid_context
} else := {"decision": "deny", "reason_codes": ["cross_team"]} if {
	input.context.team_id != input.team_id
} else := {"decision": "deny", "reason_codes": ["unknown_resource"]} if {
	input.context.resource.known != true
} else := {"decision": "deny", "reason_codes": ["budget_exhausted"]} if {
	input.context.budget_remaining <= 0
} else := {"decision": "deny", "reason_codes": ["critical_tool"]} if {
	input.context.risk == "critical"
} else := {"decision": "deny", "reason_codes": ["explicit_deny"]} if {
	has_decision("deny")
} else := {"decision": "require_approval", "reason_codes": ["rule_requires_approval"]} if {
	has_decision("require_approval")
} else := {"decision": "require_approval", "reason_codes": ["high_risk"]} if {
	input.context.risk == "high"
	has_decision("allow")
} else := {"decision": "allow", "reason_codes": ["allowed_rule"]} if {
	has_decision("allow")
} else := {"decision": "deny", "reason_codes": ["no_approved_rule"]}

evaluation := object.union(outcome, {
	"engine": engine,
	"policy_version": input.policy_version,
	"epoch": input.epoch,
})
