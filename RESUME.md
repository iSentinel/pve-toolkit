# PVE Toolkit 0.1.0 — private Stage 96B-H3A/H3B

Base `cb36ed2`; previous archive and bundle SHA-256 and Git fsck PASS.
H3A: strict bounded summary-only gzip/USTAR contract, canonical JSON manifest,
three fixed sections, exact external digest and member hashes. H3B: compare
explicit generation/name/digest and two supplied private regular-file identity
claims. No filesystem collection, extraction, publication, transfer, download,
retention or deletion. No live ownership or authenticity claim. Legacy support
CLI and installation/publication stay HOLD.

Full grouped regression: 783 Python tests / 541 subtests across 98 files;
99 JavaScript tests. Targeted support tests 17 / 57, repeated after minor style
cleanup. Structural audit and git diff --check PASS. Runtime trees unchanged;
package build/refusal evidence remains historical. No host or GitHub mutation.

H3C initial source review: job state uses unbounded reads and unconditional
replacement, no retained worker claim and unconditional cancellation removal.
Next: bounded exact job/caller/node/generation model and held cancellation;
actual collection consent, ACL, containment, provenance, live hardware and
rights qualification remain open. See docs/SUPPORT_ARCHIVE_REVIEW.md.
