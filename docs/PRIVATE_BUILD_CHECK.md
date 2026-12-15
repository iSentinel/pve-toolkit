# Disposable private DEB build check

Run from the checkpoint root:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 tools/private_build_check.py --root .
```

The tool uses the fixed local dpkg-deb executable, checks the six package contracts, requires the private marker and exact four lifecycle refusal prefixes, rejects links, unusual modes and unexpected control entries, normalizes modes (0755 for folders and owner-executable files, 0644 for other files) and timestamps in temporary copies, sets SOURCE_DATE_EPOCH, uses single-threaded xz and root-owner-group, and compares two independent archives per package. It also inspects package name, version, architecture and extracted maintainer script bytes without running scripts. All build outputs are disposable; only hash/size evidence remains. This is same-environment reproducibility, not cross-toolchain reproducibility, package installation, dependency resolution, licensing approval or release admission. The builder does not rewrite source package metadata. No source directory mode changes are made by the builder. Group and other write bits from the checkout umask (for example 0664 or 0775 after umask 002) are accepted and removed, so such a checkout builds the same archives. Do not install or distribute these packages. Source inputs are assumed to be a trusted, quiescent private checkpoint, not an untrusted concurrently modified tree.

Evidence: `PRIVATE_BUILD_EVIDENCE.json` (six identical pairs in dpkg-deb 1.22.22, current package payload).
