# Builder package graph and provisional installation profile V1

Private Stage 96B-I3, 2026-12-09. Held review only. No new execution,
installation, credential, image creation, disk erasure or publication authority.

## Additional authenticated packages

Gateway `job_01M9E0Y7FN00YV2V0HZ2ZS21YE` exited 0. Debian signed index
verification and exact DEB size/hash/identity checks passed for gcc-14-base
14.2.0-19 and openssl-provider-legacy 3.5.9-1~deb13u1. Together with the
previous 16 Debian DEBs and one Proxmox assistant DEB, this is 19 package
inputs. The two added DEBs total 371872 bytes. No maintainer script or
extracted vendor executable was run. The provider ELF legacy.so has
DT_NEEDED libcrypto.so.3 and libc.so.6, both in the prior authenticated
static tree. Provider load behavior remains unverified. Host temporary
files were removed; VM117 was stopped with the unchanged config pin.

Gateway `job_01M9E0ZYQ7006ZQYCME7CZ3QAC` exited 0: recorded Depends,
Pre-Depends and Recommends from cached package fields at the exact selected
package versions/hashes. Three Debian index bytes matched the previous
signed index digests; the Proxmox cache fields were not independently
signature-verified again in that job. Assistant required dependencies
match the earlier authenticated package inspection. The new JSON is a
transcribed observation summary, not original signed repository bytes.

`qa_builder_package_graph.py` validates the externally pinned summary and
parent static manifest; rejects missing/unreachable packages, unsupported
relation syntax, mismatched parent versions/hashes, failed dpkg version
comparisons, invalid provider paths and authority claims. The selected
Depends/Pre-Depends graph closes at 19 packages. This is not a general
Debian package solver, a complete runtime root, or a verification of all
Recommends. In particular libc6 recommends libidn2-0, which is outside
this graph. Config files, loader search, optional modules, external
helpers, actual loaded files and independent provenance remain held.

## Held provisional profile review

`qa_unattended_profile_review.py` checks exact externally pinned prior
review and host observation bytes. The provisional 32 GiB sda target,
internal NIC MAC, documentation-only subnet, ext4, region, keyboard,
hostname and NOT_GENERATED credential placeholder must match the existing
proposal. The original ISO and QEMU topology are cross-checked against
prior held observations. This does not establish current live identity,
installer device matching, valid upstream TOML, or actual network
isolation. No executable answer or secret is produced. Any changed
profile needs a new review rather than silent acceptance.

## Validation and next gate

New tests: 13 package-graph and 8 profile review tests. Related local
regression 61 Python tests / 67 subtests and 117 JavaScript tests, zero
failures/errors/skips. New implementation functions are <=40 lines.
Full Python regression NOT_RUN. Product runtime unchanged.

Continue with offline review of loader/provider/helper requirements and
an acceptable independent execution environment. The earlier aggregate
resource/deadline dispatch was blocked before a Gateway job ID; it was not
retried or circumvented. Actual aggregate enforcement, hard watchdog,
complete isolation, assistant CLI/schema and ISO compatibility remain
HOLD. Do not run downloaded code or generate a derived ISO until the
appropriate containment and exact execution admission gates are satisfied.
Protected credentials, exact disk-erasure approval, installation, nested
KVM/native qualification, rights and publication remain HOLD.
