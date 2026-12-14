# Diagnostic report adoption — private review

Baseline: fec144153d0590c571f1d64b5a04deda24fb05a6. The restored archive matches all 817 tracked files. This change adds a data-only QA review contract, not an installer or live runner integration.

## Receipt trust boundary

The local diagnostic producer owns the original persistence receipt. A separate reviewer must retain its exact canonical envelope and independently obtained digest and context pin. The context identifies the intended observation; the caller supplies it independently. No pin may be inferred from the report under review in a real qualification. The synthetic fixtures compute pins solely to exercise the contract. Missing externally retained receipt or context means HOLD. Retained receipt authenticity, ownership, storage durability and event semantics are unverified. A matching report does not turn a persistence failure into a successful claim or a partial diagnostic into a complete one. No execution, resource release, publication or cleanup permission follows from a report.

The envelope uses the existing canonical ASCII JSON contract and includes exactly `schema`, `context_sha256` and `receipt`. The report uses the producer's canonical indented UTF-8 JSON plus newline. The receipt is bounded by the existing QA decoder and the report by 1 MiB. Staging names are only metadata, never interpreted as paths. Producer integration and durable independent receipt storage remain a future review requirement; no operational consumer is wired.

## Evidence

111 parent prototype tests, 32 existing adjacent contract tests, 10 new contract tests and 3 cross-module scenarios passed locally. The latter used actual synthetic journal finalization, report persistence and readback (full, partial and mocked directory-sync failure). No full product regression, real power-loss test, source authentication or package installation performed. Gateway job job_01M9F6P2NV00B886WPZ8NAA6FJ independently confirmed seven manifests, unchanged V1 plan/runner, stopped VM117 and absent V1 receipt paths. Platform block remains; do not repeat the blocked live operation. No publication.
