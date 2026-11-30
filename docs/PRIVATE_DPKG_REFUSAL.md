# Private DEB admission test

The six guarded DEBs were built locally and passed to real `dpkg --unpack` with a separate disposable `--root` for each package in the non-PVE development container. A fresh dpkg status database and minimum local shell runtime were created per root. No chrootless scripts, no native PVE host, no dependency installation and no trigger execution. All six archive SHA-256 values match `PRIVATE_BUILD_EVIDENCE.json` exactly.

Success is defined narrowly: dpkg exit 1, the exact private checkpoint preinst refusal text and script exit 2, dpkg status `install ok not-installed`, and zero candidate regular files present in the temporary root. This is negative admission evidence, not a successful install, update, or uninstall. The chroot is not a general-purpose sandbox for untrusted maintainer scripts. The builder verifies the exact unconditional refusal before the existing body and the abort-install postrm prefix. Run only in a disposable trusted development container.

The fixture includes the required local shell runtime and libtinfo. See `PRIVATE_DPKG_REFUSAL_EVIDENCE.json` for the current results. Temporary roots and archives are removed.

Reproduction (root, disposable non-PVE Debian amd64 development container only):

```sh
python3 tools/private_dpkg_refusal.py --root . --disposable-lab
```

This is not an installation command for a PVE server. Actual clean PVE lifecycle is still blocked.
