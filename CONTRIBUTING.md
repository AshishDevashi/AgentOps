# Contributing

Read the architecture, ADRs, backlog, and coding instructions before
editing. Use a local branch for one ticket and keep the changes to that
ticket reviewable. Update the contracts and migrations when their
behavior changes and record security and deployment implications in the
ticket evidence.

Run the same Make targets as CI. Test with disposable Compose and
synthetic identities. For a security boundary include positive and negative
tests, and record the actual exit status, counts and missing checks. Keep
generated contracts aligned with source. Review dependency changes,
record the justification and update the locked files.

For schema changes, test clean bootstrap and version transitions before
review, then rehearse restores in an isolated database. Preserve
compatibility between deployed workers, workflow history and schema
during a rollout. A human approves merges, cloud changes and publication.
