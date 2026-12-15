# Disposable private DEB build check

Run from the checkpoint root:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 tools/private_build_check.py --root .
# keep the five standard packages for a lab node:
PYTHONDONTWRITEBYTECODE=1 python3 tools/private_build_check.py --root . --output /tmp/pve-toolkit-debs
```

The tool uses the fixed local dpkg-deb executable, checks the six package contracts, requires the private marker, requires every maintainer script to start with a shell line and have mode 0755, rejects links, unusual modes and unexpected control entries, normalizes modes (0755 for folders and owner-executable files, 0644 for other files) and timestamps in temporary copies, sets SOURCE_DATE_EPOCH, uses single-threaded xz and root-owner-group, and compares two independent archives per package. It also inspects package name, version, architecture and extracted maintainer script bytes without running scripts. By default all build outputs are disposable; only hash/size evidence remains. With `--output DIR` the five standard packages are kept in DIR for lab installation (see the Core INSTALLER.md); the QA package is never kept. This is same-environment reproducibility, not cross-toolchain reproducibility, package installation, dependency resolution, licensing approval or release admission. The builder does not rewrite source package metadata. No source directory mode changes are made by the builder. Group and other write bits from the checkout umask (for example 0664 or 0775 after umask 002) are accepted and removed, so such a checkout builds the same archives. Install these packages only on lab nodes and do not distribute them. Source inputs are assumed to be a trusted, quiescent private checkpoint, not an untrusted concurrently modified tree.

Evidence: `PRIVATE_BUILD_EVIDENCE.json` (six identical pairs in dpkg-deb 1.22.22, current package payload).
