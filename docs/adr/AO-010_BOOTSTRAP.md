# AO-010 runner bootstrap design

Implements the authenticated bootstrap broker option from the accepted identity
specification. Local verification covers identity binding with synthetic claims.
AWS staging activation requires validation against the actual task identity.

## Local launch

The worker issues one opaque capability and a separate result nonce for a
running execution turn. PostgreSQL stores their hashes and a deadline. A
fixed subprocess receives bootstrap material over standard input and inherits
only its explicit runtime environment. It can reach only the configured
loopback gateway through the runner client. The gateway accepts context and
result calls for the bound turn. Successful result submission consumes the
capability. Local mode runs within the developer's account and has the
isolation limits of a trusted subprocess.

## Staging broker binding

Use a private HTTPS bootstrap route on the gateway. The worker records the
task ARN returned by the fixed `RunTask` call and associates it with the turn,
a one-time challenge, and the expected IAM role ARN and unique role ID.
The runner signs a short-lived STS GetCallerIdentity request with its
task-role credentials, binding the audience, turn, and challenge in signed
headers. The broker reconstructs the fixed regional STS request, verifies
that these headers are covered by the signature, and obtains the caller
identity from STS. Caller-supplied URLs and action names are disallowed.

The broker accepts only the expected account, role ID, ECS task session,
audience, turn, challenge, and fresh timestamp. It consumes the challenge
before issuing the capability. The runner boot role has zero tool or
infrastructure grants. Its credentials can sign an identity proof. Network
policy restricts the runner to the private gateway, with the broker making
the STS request. Secret capabilities stay out of task overrides, environment,
workflow history, and logs.

The offline verifier tests cross-task, role, audience, challenge, turn, and
expiry rejection. It accepts only identities that a future trusted STS
verifier has verified. Confirm the actual ECS-to-STS session binding and all
network and IAM negatives in the authorized staging environment before the
broker is enabled. Production bootstrap remains disabled in this batch.

[ECS task roles](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/task-iam-roles.html)
· [ECS task role identity examples](https://docs.aws.amazon.com/AmazonECS/latest/bestpracticesguide/security-iam-roles.html)
· [STS GetCallerIdentity](https://docs.aws.amazon.com/STS/latest/APIReference/API_GetCallerIdentity.html)
