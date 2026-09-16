package agentops.authz

default decision := {
	"decision": "deny",
	"policy_version": "bootstrap-v1",
	"reason_codes": ["no_approved_rule"],
}
