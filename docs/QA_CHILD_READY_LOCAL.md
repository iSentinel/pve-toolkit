# Local fixed child readiness observation

Stage 96B-I3 development-only diagnostic. The immutable non-forking child
starts with Python `-I -S -B` and a minimal environment. After fixed imports it
sends one ready byte and waits for a single gate byte. The parent compares two
bounded live child observations before sending the gate. A completion byte,
zero exit and EOF are required. The existing synthetic runner is unchanged.

Observations bind the direct child and worker incarnation to the boot ID,
visible root and mount/cgroup namespace inode claims. The child executable
metadata must equal the local parent executable, and its device/inode must be
present in the file-backed map inventory. Each mapped path is opened and hashed
with device/inode and metadata corroboration, using the existing dependency
reader (128 file / 128 MiB limits). The process, scope, executable and map
claims are checked again after each sample. Raw paths, IDs and digests are not
returned by the public exercise. Failures before the gate withhold release;
cleanup attempts only to reap the direct child. No native fixture dispatch.

The five-second monotonic budget is cooperative: blocking kernel I/O and the
separate two-second direct-child cleanup can outlast it. It is not a hard
external watchdog. Ready is a claim by this fixed child, not attestation.
Mapping observation is not proof of loaded bytes, Python module closure,
independent runner identity, descendants or containment. Equal namespace/root
inodes are local corroboration, not an authenticated lab identity. The module
uses no externally supplied executable digest; the comparison is against the
current worker. Native permissions remain false even on local match.

Next composition review: `qa_native_provenance` validates a supplied relative
artifact inventory and two pinned signatures; `qa_challenge_ledger` consumes a
local supplied-manifest challenge. Neither links these to the actual child
sample. Before any future native gate, define an independently pinned expected
interpreter and mapped dependency inventory with explicit path mapping, bind
boot/campaign/child incarnation and challenge to a single ready observation,
and refuse stale, missing, extra, duplicate or mismatching claims. No trust
provisioning, execution or native cleanup is authorized by this review.
