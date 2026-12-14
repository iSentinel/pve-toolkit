# Engineering rules

- Proxmox VE 9.3 is the development and qualification baseline; other releases require explicit capability and compatibility validation. No other hypervisors.
- Native PVE UI, API, ACL, tasks, RRD, notifications and APT first. Standard Linux facilities next. Document necessity, licensing and security for external dependencies.
- Five standard packages; QA is the only optional add-on. No vendor-specific integration anywhere in the product. Preserve generic storage safety concepts only after rights and dependency review.
- English code and technical documentation. PEP 8, typed public APIs, docstrings and functions up to 40 lines. Preserve existing behavior unless explicitly migrated.
- Offline tests by default; do not touch live workloads. Preserve active storage and data. Explicit approval for disruptive operations.
- Idempotent unattended CLI, help, stable exit codes, dry-run, bounded timeouts, clear PASS/FAIL, structured evidence and reproducible DEBs.
- Never publish until source, generated artifacts, Git history, provenance, licenses and sensitive-data audits pass and owner approves exact candidate. Preserve mandatory legal attribution; do not redistribute code without confirmed rights.
- Product identity: use an observation-first PVE Toolkit workspace, native PVE theme tokens and clearly scoped diagnostics. Do not include retired vendor-specific role registries, inherited retention/history UI or import of historical records. Existing installations and data are not removed. Replace inherited features by explicit, independently qualified equivalents, not cosmetic renaming. Preserve required copyright, license and origin records outside user-facing workflows; publication remains subject to rights review.
- Keep the PVE footprint minimal: one UI loader in `index.html.tpl` and one node API registration in `Nodes.pm`. Toolkit APIs live below `/nodes/{node}/toolkit`; services listen only on root-only Unix sockets behind the native API, never on network ports, and never check tickets themselves. The `Qemu.pm` pre-start hook and operation guards are the only accepted exception and a known upgrade risk; see docs/NATIVE_API_INTEGRATION.md.
