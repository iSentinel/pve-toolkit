# Diagnostic local readback — private review

Baseline: `6baf16552a7cebda8cb1e925bf5f149f5d08ca40`. The preceding consumer had no file input. This change introduces a concrete read-only CLI for already retained offline artifacts in a caller-selected trusted local directory. No host discovery, collection, remote acquisition, publication, persistence or installation behavior is added.

## Contract

The caller provides an explicit directory with `receipt.json` (canonical receipt envelope, max 64 KiB) and `report.json` (canonical diagnostic report, max 1 MiB). Supply the context and receipt SHA-256 pins from a separately trusted record; never derive production review pins from the artifacts under review. The directory's ancestors must be trusted. The reader opens the directory and both fixed names without following final-component symlinks, rejects nonregular or multiply linked files, bounds reads, and compares metadata and contents across two sequential local observations. Trailing slashes cannot turn a final symlink into an accepted directory. The reader neither modifies nor removes files. The two observations do not constitute independently sourced evidence or prove exclusion of concurrent writers, provenance, physical durability or semantic success.

Usage: `python3 tools/qa_diagnostic_readback.py DIRECTORY --context-sha256 CONTEXT_PIN --receipt-sha256 RECEIPT_PIN`. Exit 0 means `diagnostic-observations-match-held`; exit 1 means any other held classification; exit 2 is argparse usage error. JSON output contains fixed classifications and flags, not raw paths, content or pins. `local_readback_matched` describes local byte agreement only, including possible invalid or foreign claims. All authority and independent verification flags remain false.

## Qualification

- Exact parent prototype archive and manifest 19/19 verified; 111 prototype tests passed.
- 79 selected product contract tests passed, including 14 new local readback methods (36 diagnostic tests total), 43 adjacent tests. Real temporary file cases cover missing, symlink, hardlink, FIFO, size, pair drift and same-byte replacement. No full product regression.
- Five interoperability cases using actual prototype journal finalization and persistence outputs on local temporary files passed: complete, partial, mocked directory sync failure, mocked cleanup failure, destination conflict. A cleanup failure can leave the report multiply linked; the new reader intentionally holds it at the acquisition boundary instead of trusting the producer's cleanup claim. Test fixture pins are synthetic only.
- Seven functions; maximum 24 lines. CLI help and structural audit passed. No added dependency.
- Read-only Gateway job `job_01M9F77NFX00CC8TEGADVVH6FW` exit 0: seven manifests, exact approved V1 plan and runner, VM117 stopped, six V1 receipt paths absent and no active tasks.

## Admission boundary

No actual operational producer emits the new receipt envelope in the tracked product tree. Historical V4 receipts use a different schema and cannot be relabeled as qualifying diagnostic evidence. Independent retention and context provenance, real producer wiring, deployment, full product regression, runtime integration and publication remain HOLD. Do not expand synthetic coverage without a concrete defect or use the new offline CLI to replace blocked live dispatch.
