# Native identity / provenance — self-only local slice, HOLD

`tools/qa_native_identity.py` observes only the running interpreter and
visible standard cgroup root. It hashes `/proc/self/exe` through an opened
regular-file descriptor (64 MiB cap), checks exact byte count and metadata
before and after reading, and compares against the current proc executable.
Bounded proc reads do not rely on stat size. Boot UUID, mount/cgroup namespace
inode identity, process start ticks and parent PID become opaque digests.
The visible root's descriptor mount ID must match a unique cgroup2 mountinfo
record at `/sys/fs/cgroup`; named/opened inode and statvfs read-only status
must agree. Two matching snapshots and explicit caller pins are required.
No raw path, process ID or observed digest is included in the review report.

This is not executable authentication: self-generated pins are not independent,
interpreter bytes do not authenticate Python source, dynamic libraries, or the
actual native runner, and mountinfo/stat equality cannot exclude transient
changes or prove trusted kernel, namespace, owner, or scope. The five-second
cooperative elapsed limit is not a hard I/O timeout. No scope discovery,
control writes, signals, execution admission or release authority is added.
Local observation found read-only cgroup2; native qualification remains HOLD.

## Next: independent provenance composition (initial review)

The preflight and lab plan currently contain opaque scope, namespace and
runner digests. They do not bind the actual runner source/dependency closure
or prove an independent trust origin. Do not substitute the interpreter hash
for runner_sha256, or the visible mount root hash for delegated-scope identity.
A later exact lab-specific contract must bind authenticated candidate/runner
and dependency inventory, boot/namespace and scope incarnation, approved
lab/campaign, observation interval and independent signer/trust policy.
Require actual delegated leaf, writable controllers, bounded external
watchdog and separate owner admission before a native round. No native
execution or installation is authorized by this design review.
