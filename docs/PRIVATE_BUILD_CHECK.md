# Disposable private DEB build check

Run from the checkpoint root:

```sh
PYTHONDONTWRITEBYTECODE=1 python3 tools/private_build_check.py --root .
# keep the published packages (five standard ones and UPS):
PYTHONDONTWRITEBYTECODE=1 python3 tools/private_build_check.py --root . --output /tmp/pve-toolkit-debs
# or a complete installer folder:
PYTHONDONTWRITEBYTECODE=1 python3 tools/private_build_check.py --root . --installer /tmp/pve-toolkit-installer
```

Kept packages have the UTC time of the commit at the end of their version. A commit that is not later than the commits it is based on counts as one second later than the latest of them, so a build is an upgrade for APT of every build from its own history (Core INSTALLER.md). Commits of separate branches can still have the same version, so the field `Homepage` ends with the full commit ID. `--previous DIR` stops the build unless its version is higher than that of every package in DIR; packages of the same commit are accepted. This needs a Git checkout with the whole history and without uncommitted changes in `source`, `addons` and `installer`. Without `--output` and `--installer` the version of the source is used and nothing is kept.

The tool uses the fixed local dpkg-deb executable, checks the six package contracts, requires every maintainer script to start with a shell line and have mode 0755, rejects links, unusual modes and unexpected control entries, normalizes modes (0755 for folders and owner-executable files, 0644 for other files) and timestamps in temporary copies, sets SOURCE_DATE_EPOCH, uses single-threaded xz and root-owner-group, and compares two independent archives per package. It also inspects package name, version, architecture and extracted maintainer script bytes without running scripts. By default all build outputs are disposable; only hash/size evidence remains. With `--output DIR` the five standard packages and the UPS package are kept in DIR for lab installation (see the Core INSTALLER.md); the QA package is never kept. This is same-environment reproducibility, not cross-toolchain reproducibility, package installation, dependency resolution, licensing approval or release admission. The builder does not rewrite package metadata in the source tree; only the version and the `Homepage` of a kept package are set, in the temporary copy. No source directory mode changes are made by the builder. Group and other write bits from the checkout umask (for example 0664 or 0775 after umask 002) are accepted and removed, so such a checkout builds the same archives. Install these packages only on lab nodes; docs/RELEASING.md says how packages are published. Source inputs are assumed to be a trusted, quiescent checkout, not an untrusted concurrently modified tree.

Evidence: `PRIVATE_BUILD_EVIDENCE.json` (six identical pairs in dpkg-deb 1.22.22, current package payload).
