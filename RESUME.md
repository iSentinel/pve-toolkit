# PVE Toolkit 0.1.0 — private Stage 96B-D1

Base `d317314`; archive and bundle SHA-256 verified. Added strict indexed PF/VF identity and independent MAC readback, reviewed same-count drift handling, no-op write refusal and retained receipt validation/compare-before-completion. No hardware testing. External writers, crash durability and retained receipt release remain open.

Executed grouped root regression: 617 Python tests across 86 files, 294 subtests; 95 JavaScript tests. Six reproducible private DEBs; only SR-IOV hash changed relative to C5C. 287 unique payload files, zero collisions, six isolated dpkg refusal probes. Structural source audit only.

Next D2: restore status/UI count-only agreement and retained receipt lifecycle. Multi-node Virtual NVMe qualification, native fencing and delegated cgroup remain open. No production access or mutation this session. Installation/publication HOLD; historical materials and rights review remain open.
