# Native acquisition — synthetic local slice, HOLD

`tools/qa_native_acquisition.py` exercises read-only acquisition on ordinary
files in a temporary synthetic leaf. It requires a caller-supplied parent
fd, single-component leaf name and pinned local scope stat digest. It opens
relative to that descriptor with no-follow flags, compares named and opened
inode metadata, rejects symlinks, hardlinks, FIFO and child directories,
limits the directory census to 256 entries and each read to 4096 bytes,
and requires two matching complete inventories and exact fixed control bytes.
The kill control is checked for regular-file presence only; it is never read
or written. No path, raw control data or authority is returned.

The limits and exact byte order are fixture design choices, not a native
kernel interface qualification. Real cgroup pseudo-files may have zero
stat size and different textual formatting; this implementation is not a
native collector. Stat equality cannot prove absence of transient changes,
exclusive delegation or authenticated ownership. No native scope is selected,
no controller changed, and no process is admitted. External policy remains
unverified; production installation and publication remain held.

## Next: native acquisition identity and provenance review (started)

The current preflight claim contract accepts independently supplied hashes,
but no independently authenticated boot, namespace, mount or executable
identity source has been qualified. The synthetic descriptor exercise cannot
supply those claims. A future collector must establish the exact approved
lab and parent mount/namespace identity, correlate two read-only observations,
and handle native pseudo-file semantics and a hard external deadline. Scope
identity, executable provenance and delegation must be independently verified;
no automatic discovery, execution, cleanup or publication is authorized.
