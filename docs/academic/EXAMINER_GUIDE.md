# Examiner setup and evaluation

Use an isolated checkout with the toolchain pinned in README. Start a
local Docker engine and run the automated demo command. Expect all five
agent outcomes, denial and independent approval evidence, and cleanup
of the disposable stack. The provider outputs are synthetic. Consult
the generated OpenAPI contract and the manifest schema to repeat a
controlled scenario manually.

Review the negative tests using `make security-regression`. Run
`make recovery-test resilience-test` to verify the archive and failure
handling. Use `make benchmark` for the ten-minute synthetic load.
Compare the results with the same selectors and workload before judging
a different workstation. Inspect the status and commands in the
[release matrix](../progress/FINAL_RELEASE_STATUS.md), then consult the
[architecture diagrams](ARCHITECTURE_DIAGRAMS.md) and
[AI development disclosure](ACADEMIC_REPORT.md#ai-assisted-development-disclosure).
