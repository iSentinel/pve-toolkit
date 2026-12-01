# Support archive qualification — Stage 96B-H3 initial review

Base: the held Core support implementation in `suite_support.py`. Public support
collection and download entry points remain refused; do not invoke the dormant
collector on a host or read historical support archives during development.

## Observed source-level gaps

- `run_command()` and `_read_node_bundle()` buffer subprocess output before
  enforcing a size limit (the latter checks only after the entire read). Per-call
  timeouts do not prove a total collection deadline or descendant containment.
- `write_configs()` reads complete config files and uses general text redaction.
  This is not a proof that storage, initiator or other secrets are excluded.
  `tail_file()` bounds its read but opens pathname targets without independent
  stable regular-file identity or no-follow qualification.
- `publish_archive()` recursively adds a tree, then checks compressed size.
  It lacks a prior explicit member inventory, uncompressed aggregate budget,
  member-type policy and manifest-bound identity. `os.replace()` can replace an
  existing final name, and there is no qualified durable readback protocol.
- `_read_node_bundle()` accepts a readable nonempty gzip tar after buffering it;
  it does not verify a candidate-bound manifest, a unique allowlisted member
  scope, content digests, per-entry sizes or a decompressed byte budget.
- `prune_old_bundles()` selects by glob and age/size/count, without a current
  generation ownership receipt or stable file identity before unlinking.
  `latest_bundle()` similarly selects from retained names without provenance.
- The collected tree includes raw command/config/log-derived data. A broad
  regex redactor alone is insufficient for an independently reviewable export.

## Next offline slice

Define a deliberately narrow, versioned, explicit summary-only archive contract:
fixed permitted member names, canonical manifest, bounded compressed and decoded
bytes, unique regular entries and exact content hashes, no raw configs/logs,
no automatic archive discovery or deletion, no extraction, no transfer or
collection authority. Review actual collection, consent, per-source redaction,
node identity, ACL, retention and containment separately on an authorized lab.
The existing runtime support CLI stays HOLD. No host command, support archive
collection, historical-file deletion or live qualification was performed here.

## H3A/H3B offline contract

`tools/support_archive_contract.py` defines a deliberately incompatible
summary-only v1 format: a canonical manifest and three fixed JSON summaries
(inventory counts, module states and held/adverse/unknown check states). Each
member is limited to 4 KiB; compressed and decoded bytes to 32 KiB each. The
codec accepts a single gzip member with fixed Linux header, no optional metadata,
and exact regular-file USTAR headers and padding. It checks a supplied archive
SHA-256 and recomputes the manifest. No archive extraction or file I/O occurs.
The builder uses supplied synthetic values only. General gzip/tar formats and
historical support bundles are intentionally unsupported. The format constrains
fields, not the authenticity or sensitivity of supplied aggregate counts, and is
not a proof against covert encoding in compressed data.

`tools/support_retention_contract.py` compares explicitly pinned generation,
filename and SHA-256 against two supplied root-owned 0600 regular-file metadata
claims. Matching bytes and identity return `match-held`; malformed, changed,
foreign and invalid evidence stays held. There is no discovery, deletion,
collection, publication, download or transfer authority. Observations are
supplied claims, not live filesystem readback; no CAS, durable retention receipt,
trusted clock, ACL or ownership authentication has been qualified.

## H3C initial worker lifecycle review

Dormant `_write_job()` uses a predictable temporary pathname and unconditional
replacement; `bundle_job_status()` accepts arbitrary dictionaries from an
unbounded pathname read. `_active_job()` may rewrite historical state while
scanning, `start_bundle_job()` does not reserve under an admission lock, and
`run_bundle_worker()` does not corroborate a retained claim before terminal
publication. `cancel_bundle_job()` writes by pathname and worker `finally`
unconditionally unlinks the cancellation marker. Next: design a bounded exact
job/caller/node/generation contract, create-only reservation, retained identity
and conservative cancellation evidence. A real collector requires independently
reviewed per-source projection, consent, ACL and contained execution; do not
reuse the legacy collector or silently migrate historical archives. No H3C
runtime change or host operation was performed.

## H3C/H3D offline lifecycle contract

`tools/support_job_contract.py` accepts bounded (4 KiB) canonical ASCII JSON
job and cancel snapshots and separate metadata claims. The exact pinned job,
generation, node and caller constrain every observation. Worker PID, boot ID
and start ticks, revision increments and terminal transition rules are checked.
Reservation evidence requires explicit absence in the same claimed directory
and identical publication/readback snapshots. A claim transition corroborates
retained/current and candidate/readback bytes and metadata; it is not a CAS.
The cancellation model requires explicit absence, matching marker publication
and readback, and repeated job corroboration after marker readback. Polling
projects only a held state and withholds it when observations change or cancel
intent is present or ambiguous. A present marker is not proof of cancellation.
The model deliberately rejects historical and unsupported caller formats. It
does not authenticate observations, enforce real admission or latch evidence
across independent calls, establish time/ACL/worker liveness, or guarantee
absence of races between observations. No file I/O or subprocess execution.
The dormant collector and all public mutation/download gates remain unchanged.

## H3E initial composition review

`review_transition()` and `review_poll()` validate a claimed completed job
and digest syntax, while `support_archive_contract.review()` validates supplied
archive bytes and `support_retention_contract.review_retained()` validates
separate generation and file identity claims. No composed contract currently
binds the completed job digest to those exact archive bytes and retention
observations. Next: compose the contracts with repeated job and cancellation
observations and a redacted held integrity projection. Do not infer actual
archive ownership, consent, durability or download authority. H3E is initial
interface review only; no runtime implementation or live qualification.

## H3E offline composition

`tools/support_evidence_contract.py` composes the held job, archive and
retention contracts. It requires an externally pinned job scope and worker
incarnation, a completed revision of at least two, three identical supplied
job snapshots, and consistent explicit cancellation absence in the claimed
job directory. Both named archive observations must match the job generation
and digest-derived filename; their contents and private regular-file identity
claims must match and pass the summary archive codec. An archive claiming the
same device/inode as the job record is rejected. A marker observed at either
end cannot produce a successful composition; marker appearance/disappearance
is unknown. The result projects only a classification and false authority
flags, never raw identities, digests or archive contents.

This is consistency of supplied claims, not proof of a complete transition
history, real worker liveness, freshness, actual filesystem ownership, durable
publication, or ACL. The model does not independently authenticate the caller,
observe intermediate races, or establish that data came from an approved
collector. No actual collection, download, replay, cleanup or host mutation.
