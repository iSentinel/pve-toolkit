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
