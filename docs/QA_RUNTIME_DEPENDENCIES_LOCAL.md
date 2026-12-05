# Local self runtime dependency observation — native admission HOLD

`tools/qa_runtime_dependencies.py` reviews a bounded local snapshot of Python
module file-origin claims and `/proc/self/maps` file-backed device/inode
claims. It hashes the named regular files via opened descriptors, checks
metadata before/after and compares the mapped inode where applicable. It
rechecks the origin and mapped-file sets around each sample, then compares two
samples with a supplied digest pin. Output contains fixed diagnostic states
and a count, not paths or identities. No fixture dispatch is performed by
this observer. Every authority and qualification flag remains false.

Provisional caps: 1 MiB of maps text, 4096 map rows and module entries, 128
unique file locators, 128 MiB of file bytes per sample and a cooperative
five-second interval for two samples. Unknown module origins, deleted maps,
unknown anonymous executable mappings, inconsistent file identities, final
symlinks, nonregular files and excessive acquisition are held. Known kernel
pseudo-maps are excluded; the observer does not authenticate them. The maps
parser accounts for Linux's trailing padding on anonymous records.

Actual local smoke: launch a fixed Python script from a fresh temporary
folder, prepend the exact restored source root and its `tools` directory,
import `qa_synthetic_runner` and `qa_runtime_dependencies` without calling
runner functions, acquire `_sample()`, and call `review()` with its digest.
`python3 -I -S -B` returned `local-observations-match-held` (79 file locators).
`python3 -I -B` refused an unknown module origin. The self-generated pin is
not independent. Neither observation grants execution or verifies closure.
The initial maps parser rejected anonymous trailing padding; the corrected
parser and added regression case passed. No native workload was dispatched.

Limitations: a module origin is a mutable Python attribute, not a loader
attestation; source-file hashing does not prove which bytecode was executed.
Mapped-file identity is not the bytes present in process memory. The mapping
set excludes virtual-address, offset and permission changes within a stable
file set. Parent-directory symlinks, interpreter startup, dynamic imports,
late dlopen, deleted/unloaded objects, and hostile concurrent changes are not
fully authenticated. This is self-only, not independent cross-process
observation. Blocking I/O is not covered by an external hard watchdog.
No native dependency closure, independent trust, resource release, durable
challenge qualification, containment, installation or publication is admitted.

## Next: child runtime identity and gate review (started)

`qa_synthetic_runner.exercise()` starts a fixed interpreter using `sys.executable`,
`-I -S` and a minimal environment. `_release_fixture()` compares two live
parent/PID/start-tick observations, then writes the stdin release byte. It
neither corroborates the actual child executable and mapped objects before
release nor establishes that loader startup has finished. A separately bounded
fixed child ready barrier, executable identity and dependency observation from
the parent, plus a matching child-incarnation claim, are required before any
native integration. The gate must hold on exit, mismatch, timeout or unknown
state; no native fixture, real delegated scope, or host mutation is authorized.
