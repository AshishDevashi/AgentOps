# Audit integrity and database recovery

Database grants make audit rows append-only for ordinary application roles.
The ordered PostgreSQL hash chain detects row and linkage changes. The
independent KMS signature binds exported archive bytes and their sequence
boundaries. S3 Object Lock protects versions from ordinary removal during
the approved governance period. A privileged operator with governance
bypass or signing authority remains inside the threat model.

Provision the dedicated archive login using the current database role script
before migration 0017. It may call the bounded snapshot and verification
functions. It has no direct table read, write, or schema privileges. Review
the archive public key fingerprint independently and pin the public key on
the exporter and the verifier. Enable the daily schedule only after testing
a manual run in a separately authorized sandbox. Each invocation verifies the
latest archive, reads a repeatable snapshot, signs a contiguous chunk, and
conditionally creates its sequence-named object. A conflicting write fails.
Keep the audit signer and storage KMS key separate. [KMS and CloudTrail](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/how-kms-works-with-cloudtrail.html)

Use `python -m scripts.audit_archive verify ARCHIVE_FILE PUBLIC_KEY_FILE`
with the application Python paths. Compare the first sequence and previous
hash with the independent prior checkpoint, then compare the final sequence
and hash with the restored ledger. An isolated key substitution, truncation,
or sequence gap invalidates evidence. Rotate the signer by retaining all
historical trusted keys and recording an independently approved continuity
checkpoint. Keep the old verification keys available for the retention period.

CloudTrail records management events and the exact Terraform state object
prefix, including its lock. Its log-file integrity check is separate from
application signatures. ALB logs have an independent encrypted sink.
Activate and confirm the SNS recipient, test alarm delivery, and review
read access, retention, deletion protection and billable events.
[CloudTrail log validation](https://docs.aws.amazon.com/awscloudtrail/latest/userguide/cloudtrail-log-file-validation-intro.html)

## Isolated restore

Run `make recovery-test` to rehearse both stages against disposable
PostgreSQL. The test restores a logical backup into an independent
container. It rechecks the signed snapshot, schema version, execution
state, outbox record and audit history. The test removes its own volumes.

For an approved AWS rehearsal, identify the incident cutoff and chosen
snapshot or PITR time. Record the last committed checkpoint and stop
affected writes. Restore to a separate encrypted RDS instance without
public routes, then use a read-only reviewer role to confirm schema and
permissions, retained users and memberships, execution state, and audit
chain. Resume a worker only after reconciling ambiguous invocations and
matching Temporal database/history to the application database recovery point.
Record end-to-end time, data gap, integrity checks, any lost operations and
operator decisions before promoting a restore. Generate new runtime
credentials for the isolated instance. Test the original endpoint remains
unchanged. Cloud RPO and RTO require an authorized staging rehearsal.
