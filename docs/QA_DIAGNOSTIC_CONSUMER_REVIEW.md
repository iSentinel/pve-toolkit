# Diagnostic evidence consumer review — private checkpoint

Baseline: `97e1609b43d1fbe16f6619e6776d8a88ffa791f4`.

Source census: the diagnostic report contract was used only by its tests. The neighboring QA receipt/job/result/invocation and support retention/evidence contracts compose supplied data and keep authority held. No operational diagnostic consumer was identified in the tracked source references. Do not infer that a producer is wired.

The new `tools/qa_diagnostic_consumer.py` composes the existing diagnostic report contract with two bounded receipt/report byte observations. Independent context and receipt pins must be supplied by the reviewer; a digest obtained solely from the data being reviewed is not independent. Identical observations may still be invalid, incomplete, or persistence/cleanup uncertain. State precedence is invalid pins, incomplete observations, changed observations, foreign receipt, invalid receipt/report, persistence uncertainty, cleanup uncertainty, incomplete diagnostic, then matching held observations. The classification exposes no raw evidence or identifying pins. Even the matching state does not authenticate a source, verify durability, authorize retention, establish freshness, or grant execution or resource release permission. The observations are supplied bytes, not independent live file acquisitions; an operational retention store and acquisition procedure are not implemented.

## Qualification

- Parent diagnostics archive SHA256 `f0b84f279c0eb19e0b84d3040d45682c074e3e1a9d9a09c366cc43f921f6b941`, manifest 19/19, 111 tests passed.
- 73 local contract tests passed, including 12 new consumer methods, 10 parent diagnostic contract methods, and 51 neighboring contract methods.
- Four synthetic interoperability scenarios used actual local journal finalization and report persistence outputs: complete, partial, mocked directory fsync failure and mocked cleanup failure. All passed after correcting a test-only stat-mode mistake. No physical power-loss simulation or native installer operation was performed.
- Three new functions; maximum 24 lines. No new dependency, file access, or operational code.
- Read-only Gateway job `job_01M9F6ZEMD00QE4AY5JG7YTSF1` exit 0: all seven server manifests, exact approved plan and runner, VM117 stopped, all six V1 receipt paths absent, zero active tasks.

Next: assess the actual operational producer and independent receipt-retention boundary, rather than introducing further synthetic layers. Require a real supported acquisition path, independently held pins and an explicit non-operational integration review. Until those prerequisites are established, keep runtime integration and live Country Selection blocked. No changes to the pinned V1 runner or plan, no push or publication.
