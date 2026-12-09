# Builder helper review and graphical readiness V1

Private Stage 96B-I3, 2026-12-09. Static review and draft only. No execution
or installation authority, no derived ISO, no credential creation.

## Static evidence

Gateway `job_01M9E1B2FC0096R6J2FV5XXRMV` exited 0. The assistant 9.2.14
DEB and extracted executable matched their previously authenticated hashes.
The selected byte strings include validate-answer, inspect-iso, prepare-iso,
device-info, device-match, system-info, xorriso, udevadm, /dev/tty and
/dev/urandom. The selected search did not find --verify-password. Byte-string
presence/absence does not prove reachability, command behavior, or absence
of a dependency. Original ISO marker listing showed auto-installer-capable,
.disk/info, EULA and Release.txt; neither answer.toml nor
auto-installer-mode.toml was listed. This is a marker observation, not a
new full-media authentication or proof of every configuration path.

Gateway `job_01M9E1DTPP007JKC0AWBDJV813` exited 0. Static dynamic-symbol
review observed execvp, posix_spawnp, getrandom and crypt_r in assistant,
and dlopen/dlsym in libcrypto with its exact previously authenticated hash.
Package owner metadata identifies openssl for openssl.cnf and udev for
udevadm; neither package is in the selected 19-package graph. The legacy
provider belongs to the authenticated openssl-provider-legacy package.
This does not authenticate the host configuration or helper executable and
does not imply either is required for every subcommand. No host config
contents or secrets were acquired. No downloaded code was run. Both
jobs cleaned their own temporary directories and reported stopped VM117
and unchanged config digest. See the transcribed summary in
`QA_NATIVE_LAB_BUILDER_HELPER_OBSERVATION_V1.json`.

The held validator `tools/qa_builder_helper_review.py` binds this summary
to the exact static ELF and package graph manifests. It rejects unsupported
authority and runtime proof claims, incompatible marker, symbol and owner
observations, and reports the two unqualified owner packages. Eleven new
unit tests passed. The result does not grant execution.

## Mode separation (planning only)

Upstream master (reviewed 2026-12-09):
https://github.com/proxmox/pve-installer/blob/master/proxmox-auto-install-assistant/src/main.rs

The upstream CLI distinguishes validation of the answer, ISO inspection,
ISO preparation and hardware information queries. The current master is
not the pinned 9.2.14 source and cannot establish its exact options. Do not
use master-only flags without exact CLI/schema qualification. Keep debug,
interactive password checks, sensitive output and hardware queries out of
an initial CLI qualification. ISO preparation and any bootable output are
separate higher-impact gates. Before any vendor execution, qualify actual
resource limits, independent watchdog and containment in an acceptable
separate environment, including provider/config search, entropy and
external helper behavior. Do not inherit production configuration or
credentials. Do not retry or circumvent the blocked resource smoke.

## Independent original-ISO graphical alternative

The previous TUI EULA-to-disk-page observation found stale text obscuring
the next page. Graphical UI is an independent path using the original
signed ISO and existing stopped disposable VM117, not a repeat of the
blocked builder resource operation. The held graphical readiness plan
binds the previous menu review, CPU configuration and latest EULA receipt.
It permits one boot and one fixed Enter only after exact current and fresh
Graphical-highlighted menu PNG comparisons. No Down, mouse or subsequent
input; no EULA acceptance, disk selection, credential, network settings
or installation. Observe up to 120 seconds after menu entry, stop on the
first reviewed interactive screen or error using the existing scoped
stop-review mechanism; otherwise stop at the deadline. The runner verifies
postconditions and preserves a durable attempt/result. One new owner
approval required, no automatic retry or rollback. Forced stop, possible
bootstrap disk writes and host/Gateway failure risks remain. Independent
hard watchdog, complete live isolation and disk content integrity remain
unverified. The original image is unchanged; no builder package is used.

The runner and exact plan are drafts; eight mocked menu cases plus AST and
compilation checks pass. These are not full runner execution or live
qualification. A successful graphical observation would allow review of
actual UI, not authorize EULA acceptance or installation.

Related local regression: 67 Python tests, 75 subtests across seven files,
117 JS tests; zero failures, errors or skips. Full Python NOT_RUN.
Product runtime unchanged. Native qualification, rights and publication HOLD.
