# PVE Toolkit — INSTALLER

Private development checkpoint, target 0.1.0, Proxmox VE 9.3.

The five standard packages may be installed and removed on lab nodes; they are not qualified for production use. Publication, the optional QA package and QA campaign admission remain on hold. Do not install on nodes with production workloads.

## Build the packages

On a Debian machine with `dpkg-deb`, from the source checkout:

```sh
python3 tools/private_build_check.py --root . --output /tmp/pve-toolkit-debs
```

The tool builds every package twice, checks that both builds are identical and keeps the five standard packages in the output folder. Exit code 0 means all packages were built and are reproducible.

## Install on a lab node

Copy the files to the node and run as root:

```sh
apt-get install ./pve-toolkit-core_0.1.0-1+pve9_all.deb \
    ./pve-toolkit-storage_0.1.0-1+pve9_all.deb \
    ./pve-toolkit-sriov_0.1.0-1+pve9_all.deb \
    ./pve-toolkit-timesync_0.1.0-1+pve9_all.deb \
    ./pve-toolkit-vnvme_0.1.0-1+pve9_all.deb
```

Core is required; the other four are optional. Before anything is unpacked, the Core `preinst` checks that the node runs Debian 13 and Proxmox VE 9.3 or a later 9.x, that `/` has at least 1 GiB free and that the PVE files Core patches have a normal size. These checks also apply to a direct `dpkg -i`.

`installer/standard/install.py --all --yes` does the same install with more checks: it verifies the DEB checksums, copies the DEBs to a new `/var/lib/pve-toolkit-installer/staged-<run id>` folder (root only), checks each copy against the verified checksum and its control fields again, and writes `/var/lib/pve-toolkit-installer/receipt.json` before the first package change. Copies, receipt and their folders are synced with fsync, and a new receipt replaces the old one only after it is synced. On a file system that honours fsync, an interrupted run therefore leaves either the old or the new receipt; this is not a guarantee against every kind of power loss or disk fault. A receipt that is missing, unreadable, not private to root or not in the exact expected format stops the installer. In that case, look at `dpkg --audit`; if only Toolkit packages are listed, run `dpkg --configure -a` and then the installer again. If dpkg is interrupted, the next installer run resumes only when the receipt names the same packages, versions and files; otherwise it stops and asks you to check `dpkg --audit`. Only one installer runs at a time. Other APT or dpkg commands started at the same time are not blocked by the installer; dpkg's own lock covers them. The package scripts patch the PVE files listed in `docs/NATIVE_API_INTEGRATION.md`, then reload `pvedaemon` and `pveproxy` once APT has finished. After a PVE package update, dpkg triggers apply the patches again.

APT compares version numbers only. When a package is already installed in the same version, for example after a rebuild of the same source version, APT keeps the installed one and the installer prints a note. Add `--reinstall` to the installer, or use `apt-get install --reinstall ./package.deb`, to replace it.

## Check

```sh
pve-toolkit-pve-refresh --dry-run   # check the patches; nothing is changed
pve-toolkit-pve-refresh --status    # last refresh and patch result as JSON
pve-toolkit-doctor local
```

Run `pve-toolkit-pve-refresh` without options to apply the patches again by hand.

## Remove

```sh
apt-get purge pve-toolkit-storage pve-toolkit-sriov pve-toolkit-timesync \
    pve-toolkit-vnvme pve-toolkit-core
```

Purge restores the patched PVE files to their original bytes and deletes the Toolkit state folders.
