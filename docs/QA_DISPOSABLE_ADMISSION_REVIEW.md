# QA disposable-resource admission — initial source review

The optional QA add-on remains held. Do not invoke campaign, reset, fault,
resource allocation or removal paths to test this review.

- `qa_admission.retained()` checks the format and campaign token but does not
  establish a strict bounded receipt schema for round, nodes, provenance,
  per-node job identities, reset state or automation options. The underlying
  pathname read is not a qualified retained observation.
- `inspect()` checks online/configured membership and quorum before its
  per-node status requests; it does not corroborate membership or quorum at
  return. `start()` does recheck them before reservation, but that does not
  bind prior node replies to a stable census or authenticate lab resources.
- `start()` writes round history and current reservation separately, calls a
  local reservation helper, and records acceptance after launch. Recovery
  needs exact receipts and qualified create-only publication, not automatic
  replay on unknown outcome. Native cfs lock and crash behavior remain open.
- `reset()` assumes the retained record and local observations are sufficient
  to call reset; partial cleanup requires exact resource and generation
  evidence. Neither old receipts nor absent jobs confer deletion authority.
- `qa_readiness.inspect_local()` labels non-template VMs as disposable test
  candidates. Its own reason states that inventory does not prove suitability.
  Counts and template flags must not be treated as explicit resource ownership,
  allocation, isolation or owner approval. SR-IOV readiness likewise does not
  qualify an adapter as disposable. Raw SAN inventory remains unqualified.
- `qa_readiness.probe()` and other subprocess probes buffer output before
  validation; per-call timeouts do not establish bounded descendant cleanup.

Next offline slice: model explicitly pinned lab/campaign/round/candidate
scope, exact disposable VM/storage/device identities and independent owner
approval claims; separate inventory from admission and refuse ambiguous,
foreign or stale observations. Define bounded retained receipt and topology
reconciliation separately. No actual resource observation, authorization,
allocation, campaign execution, or cleanup in this stage. No runtime changes.

## I1A/I1B — offline scope and receipt review

`tools/qa_disposable_contract.py` validates a bounded canonical scope pinned
by digest and explicit lab, campaign, round, candidate and node identities.
It requires exact typed VM, storage, LUN, PF and VF locators and identity
hashes, rejects aliases (including cross-node VM/storage/LUN and PF/VF BDF
collisions), and compares a separately pinned approval claim with a supplied
time interval (maximum 24 hours). Two exact resource claims must agree on
isolation, disposability, exclusivity and inactivity. No resource discovery,
owner authentication, signature verification, trusted clock or actual
physical identity validation is performed. The conservative cross-node
storage/LUN alias rule may reject legitimate shared resources. Approval is
scope-only, not a grant of any operation.

`tools/qa_receipt_contract.py` binds an exact new-format receipt to scope,
generation and separately pinned digest. It rejects duplicate node/job
identities, noncanonical records, drift, and partial/unknown job evidence in
reset claims. It compares two explicit configured/online/mounted/quorate
censuses, without inferring continuous availability. A matching terminal or
retired claim is still held; missing per-node jobs cannot prove reset.
The model does not read actual pmxcfs records, establish file identity or
verify individual native job results. It is not a migration of old receipts.
Both contracts are development-only, with all operation flags false.

## I1C — per-node job and provenance (initial source review)

- `qa_support.read_job()` uses unbounded pathname `read_text()` and accepts
  only job ID and a broad status set; it does not bind file identity, exact
  candidate, node, round, generation, kind, or worker incarnation.
- `qa_support.reserve_start()` writes a pessimistic `error` / `prewrite-refused`
  receipt before worker launch. `qa_admission.terminal()` and removal guard
  use broad terminal states; terminal alone does not corroborate execution,
  cleanup, outcome, or resource release.
- `validate_provenance()` string-coerces fields and compares caller-supplied
  reference values. It is not independent candidate authentication.
- `reset_campaign()` renames the workspace and then rewrites individual job
  records. Partial failure requires retained ownership and exact recovery
  evidence; no automatic reset replay or resource release is justified.

Next: model exact per-node job/provenance/worker claims bound to I1A/I1B,
including prewrite refusal versus genuine terminal evidence and repeat
observations. Keep all execution, reset, removal and publication held.
