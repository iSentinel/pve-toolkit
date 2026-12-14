# Diagnostic operational adoption and independent retention review

Baseline: `215f332420496e6b785f83c49f251f6b8bd7f848`.

## Source inventory and decision

The tracked tree contains 826 files. Searches for the diagnostic report schema,
`EVIDENCE_COMPLETE`, and `PERSISTENCE_UNCERTAIN` in `source/`, `addons/`, and
`installer/` returned no matches. The new reader and consumer remain offline
QA tools rather than installed operational producers.

| Existing component | Observed behavior | Adoption decision |
| --- | --- | --- |
| QA add-on `qa_support.py` | `atomic_write`, `persist_job`, `job_lock`, and log publication explicitly raise held errors before I/O. | Not an admitted diagnostic producer or retention store. Preserve the existing holds. |
| QA add-on `qa_admission.py` | `retained` reads legacy shared metadata with repeat observation; `start`, `reset`, `bridge` refuse unqualified operations. | Existing observations do not establish independent retention or new authority. |
| Core `evidence_chain.py` | `seal` sets a self-digest; `write_json_atomic` writes, fsyncs and replaces a named file, then syncs its directory. | Existing hash-chain format is distinct. Self-digests and replacement semantics cannot establish independent receipt ownership or append-only retention. |
| Core `evidence_verify.py` | Checks self-digests and continuity of existing fault, upgrade and virtual NVMe evidence. | Do not reclassify its existing evidence as the new diagnostic schema. |
| `tools/support_retention_contract.py` | Checks supplied observations, with authentication, retention and cleanup flags false. | Data-only review, not an operational retention implementation. |
| `tools/qa_diagnostic_readback.py` | Reads an already retained local report and receipt with external pins. | Local byte agreement only. The caller must provide independently established pins. |

Operational producer integration and independent receipt retention are **HOLD**.
Do not activate dormant writers or launch paths, derive production pins from
reviewed files, or repurpose these tools to repeat a blocked live dispatch.

## Required evidence before integration

- A concrete operational producer with defined diagnostic event semantics,
  ownership, context and schema version. Existing historical V4 results are
  not equivalent to the new diagnostic report format.
- A separately controlled source of context and receipt pins, with a documented
  retention policy, access boundary and lifecycle. Same-directory files and
  producer self-digests are insufficient evidence of independence.
- A defined failure contract for partial output, failed finalization,
  uncertain persistence, cleanup failure and unavailable independent records.
  Preserve held states; do not infer authority, durability or semantic success.
- A qualified deployment and acceptance path, including package boundaries,
  runtime regression and an actual independently retained observation. This
  review establishes none of these conditions.

## Regression evidence

The parent patch and diagnostic prototype archive match their recorded SHA-256
values. The prototype manifest validates 19/19 entries and all 111 prototype
unit tests pass. The selected product regression covers 21 modules with 205
passing unit-test methods: three diagnostic modules, seven adjacent QA contract
modules, four support contracts, and seven graphical/profile review modules.
See the accompanying `pvetk-operational-evidence-regression.log` for the exact
executed methods. Total: 316 passing methods in these two separate suites.
This is not the full product suite, a package build or live qualification.

Read-only Gateway job `job_01M9F7HWNV00VDHJN7DX5BGZBA`, exit 0: all seven
server manifests match, approved V1 plan and runner unchanged, VM117 stopped,
six V1 receipts absent and active task list empty. The earlier platform block
was not retried. No source or host runtime changes in this review.

## Next action

Track the actual live qualification dependency as blocked. Do not indefinitely
expand synthetic diagnostics in place of an unavailable operational producer.
Resume implementation only against a concrete admitted producer and a defined
independent retention boundary. Existing QA and publication holds remain.
