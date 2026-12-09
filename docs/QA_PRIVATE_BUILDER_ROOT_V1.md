# VM117 private builder root and ELF observations (held)

## Actual inert qualification

The original authenticated 1,808,074,752-byte PVE 9.3-1 ISO stays at
`/var/lib/vz/template/iso/proxmox-ve_9.3-1.iso`. No ISO transfer, package
installation, VM boot, or production configuration change was requested.

Gateway `job_01M9DZR10D00C9YPQWJMSDEN7R` exit 0: fixed host Python process
entered new user, mount, PID and network namespaces as UID/GID 65534 mapped
to namespace 0. A private 16 MiB tmpfs root exposed only `source.iso` and
`work`; the ISO was bound read-only, nosuid, nodev, noexec. No /etc, /sys,
/proc, /run or /dev remained visible after chroot. /proc/net/dev before
chroot showed only loopback. Capabilities were dropped (bounding set,
ambient clear and effective/permitted/inheritable zero); NoNewPrivs was
set. Open-for-write without truncation was rejected; ISO9660 marker and
size matched. A scratch write and removal succeeded. Standard descriptors
were checked not to be directories; other enumerated descriptors closed.
The outer timeout was 20 s plus 3 s kill grace, and process rlimits were
CPU 3 s, address space 128 MiB, file 1 MiB, nofile 32, nproc 16, core 0.
Namespace mounts and scratch were removed; VM config pin unchanged.

Two executable-root trials (`job_01M9DZT9HP00PTPFC4D46DNP7J` and
`job_01M9DZV2N800EGCTNCRWR0VEAM`) exited 32: tmpfs remount attempted to
apply unmapped UID 65534, including with explicit namespace UID/GID options.
Both reported successful owned-workspace cleanup and unchanged stopped VM.
They are failed trials, not successes.

Revised trial `job_01M9DZWG9E0014CGS2KHAHHAWQ` exit 0: copy existing host
`/usr/bin/stat` and its four resolved loader/library files into private
32 MiB tmpfs; verify copy hashes. Bind root onto itself and remount that
bind read-only, nosuid, nodev (exec permitted), then mount the read-only
ISO and separate 8 MiB noexec workspace over its placeholders. This avoids
remounting the tmpfs superblock. Same namespace/capability/rlimit checks;
`execve` with clean fixed environment returned `EXECUTED_STAT_SIZE 1808074752`.
All private mounts and directory cleaned, VM remains stopped. Only the
already installed fixed system utility ran in the executable root; no
assistant or downloaded package ran. The underlying private tmpfs has a
writable mount layer, not accessible as a path in the observed chroot.

This is an inert substrate observation, not a security boundary proof.
No independent hard watchdog, aggregate cgroup CPU/memory/PID accounting,
seccomp policy, complete descriptor/socket exclusion, kernel attack-surface
review, production-resource budget or multi-GiB output workspace qualified.
Do not use the smoke-test limits for ISO creation. No new media or secrets.

## Static dependency review started

Gateway `job_01M9DZXHM300MNJ7R1PN3A3VXC` exit 0: exact previously authenticated
1,100,700-byte assistant 9.2.14 DEB reacquired by SHA-256, inspected control
metadata and archive listing, extracted the single ELF to a temporary file,
read program interpreter and DT_NEEDED using readelf, without execution.
ELF SHA-256 `4efc919704d9fabf43c3f3296b090f3f3f4dcdfa5a549b4369e976b2f3f3d75b`.
No RPATH/RUNPATH lines observed. Temporary input removed. Cached xorriso
candidate 1.5.6-1.2+b1 depends on libc6 and exact libisoburn1t64; cached
record alone is not signed provenance for the xorriso package.

Gateway `job_01M9DZYN3600CW310YA1Z2DZXA` exit 0: static recursive DT_NEEDED
walk of installed host libraries using readelf and ldconfig cache, exact
hashes and resolved paths, no ambiguity in selected x86-64 entries and no
RPATH/RUNPATH. Seven unique names including loader and transitive libz.
See `QA_NATIVE_LAB_BUILDER_ELF_OBSERVATION_V1.json`. Installed-library
hashes are observations, not independent package-signature provenance.
Runtime dlopen, OpenSSL providers, NSS, executable helpers, CLI compatibility
and xorriso transitive closure are unqualified. No execution of the vendor ELF.

## Next admission gate

Acquire authenticated Debian xorriso and required dependency package bytes
from signed, fresh Release/index metadata. Compare exact library files to
trusted package data without package installation; stage explicit path and
hash manifest and resource-bounded executable root. First permitted vendor
run must be separately reviewed/pinned, limited to help/version and an
inert non-deployable answer-schema check; no secrets, ISO output or install.
After successful tool compatibility and isolation review, prepare a separate
bounded output plan for the existing original ISO. Do not assume upstream
signature covers derived media. Actual ISO build, installation, native
qualification, hard watchdog, independent provenance, rights review and
publication remain HOLD.
