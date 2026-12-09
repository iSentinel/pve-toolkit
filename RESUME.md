# PVE Toolkit 0.1.0 — private Stage 96B-I3 builder input / substrate

Restored base `1eee1feff45f1de1ba677b247196918db3dc890f`: source archive and bundle SHA-256, Git fsck, 710 tracked files byte-match; old manifest sidecar `source-audit.json` unavailable. Fresh structural audit locally.

Existing full signed ISO on Proxmox `/var/lib/vz/template/iso/proxmox-ve_9.3-1.iso`, 1808074752 bytes. Do not transfer/download it redundantly. VM117 stopped, configuration SHA-256 `db673f7fba37d9fd4ec103f7ac93f1731cb35ffce055910cd546e7efc955d62f`. No production package or VM changes.

Repository job `job_01M9DWE4YA00VQRM669JQHEH0R` exit 0 verified signed fresh Trixie InRelease, index and DEB bytes/identity; assistant 9.2.14. Verified portable input tar transfer succeeded `job_01M9DZ8C74001NT9TF83XQHJ7Y`, artifact `fil_01M9DZ8H1R00A5N2KB2D91S5CK`, SHA-256 `e86c934f253870ad497981cca31ef9be78712ccc654d1bc8bc45e4b2eba9f902`. Local import blocked; host transfer temp removed. New local importer and nine real-signature synthetic tests; related 45 Python/98 subtests and 117 JS PASS; full Python NOT_RUN.

Next: `docs/QA_ISOLATED_BUILDER_INPUT_V1.md`. Cloud builder cannot launch (insufficient cover); rootless fixed-command namespace smoke passed, but inherited sysfs exposes host interface names. Qualify minimal filesystem/resource boundary, authenticated dependency closure and actual assistant CLI/schema compatibility before executing vendor package or creating derived media. Use the original ISO read-only. No host installation, secret generation, automatic boot or disk erasure authority. Native qualification, full isolation, hard watchdog, rights and publication HOLD.
