# PVE Toolkit — INSTALLER

For PVE Toolkit 0.1.0 and Proxmox VE 9.3.

Version 0.1.0 is not qualified for production use. Do not install it on nodes with production workloads. The QA package is internal: it tests the product and is not published.

The optional UPS package `pve-toolkit-ups` is installed separately, after the standard packages. Put the package and the file `SHA256SUMS` of the same release into one folder and run there as root:

```sh
deb=$(grep -o './pve-toolkit-ups_.*' SHA256SUMS)
[ "$(grep -c ' ./pve-toolkit-ups_' SHA256SUMS)" = 1 ] &&
    grep -F "$deb" SHA256SUMS | sha256sum -c - &&
    apt-get -o DPkg::Lock::Timeout=600 install "$deb"
```

It is installed only when `SHA256SUMS` names exactly one UPS package and its checksum is right. The command waits up to ten minutes if the first installer is still finishing its work. A package that you built yourself has no `SHA256SUMS`; install it with `apt-get install ./pve-toolkit-ups_*_all.deb`.

## Build the packages

On a Debian machine with `dpkg-deb`, from the source checkout:

```sh
python3 tools/private_build_check.py --root . --output /tmp/pve-toolkit-debs --installer /tmp/pve-toolkit-installer
```

The tool builds every package twice and checks that both builds are identical. `--output` keeps the five standard packages and the optional UPS package in a folder. `--installer` creates a new folder with `install.sh`, the packages and their checksums. Use one of them or both. Exit code 0 means all packages were built and are reproducible.

The version of a kept package ends with the UTC time of its commit, for example `0.1.0-1+pve9.20261226045855`. The time always grows from one commit to the next: if the clock of a computer was wrong, the next commit counts as one second later than the one before. So APT sees a build as an upgrade of every build from an earlier commit of the same branch. Builds from separate branches can have the same or a lower version. Add `--previous FOLDER` with the packages that you gave out before, and the tool stops if the new build is not an upgrade of them. The tool needs the whole Git history (`git fetch --unshallow`). Commit your changes first: with uncommitted changes the tool stops, because two different packages could get the same version.

## Install on a lab node

Copy the files to the node and run as root:

```sh
apt-get install ./pve-toolkit-core_*_all.deb \
    ./pve-toolkit-storage_*_all.deb \
    ./pve-toolkit-sriov_*_all.deb \
    ./pve-toolkit-timesync_*_all.deb \
    ./pve-toolkit-vnvme_*_all.deb
```

Core is required; the other four are optional. Before anything is unpacked, the Core `preinst` checks that the node runs Debian 13 and Proxmox VE 9.3 or a later 9.x (only 9.3 was tested), that `/` has at least 1 GiB free and that the PVE files Core patches have a normal size. These checks also apply to a direct `dpkg -i`.

`./install.sh --all --yes` in the installer folder does the same install with more checks: it verifies the DEB checksums, copies the DEBs to a new `/var/lib/pve-toolkit-installer/staged-<run id>` folder (root only), checks each copy against the verified checksum and its control fields again, and writes `/var/lib/pve-toolkit-installer/receipt.json` before the first package change. Copies, receipt and their folders are synced with fsync, and a new receipt replaces the old one only after it is synced. On a file system that honours fsync, an interrupted run therefore leaves either the old or the new receipt; this is not a guarantee against every kind of power loss or disk fault. A receipt that is missing, unreadable, not private to root or not in the exact expected format stops the installer. In that case, look at `dpkg --audit`; if only Toolkit packages are listed, run `dpkg --configure -a` and then the installer again. If dpkg is interrupted, the next installer run resumes only when the receipt names the same packages, versions and files; otherwise it stops and asks you to check `dpkg --audit`. Only one installer runs at a time. Other APT or dpkg commands started at the same time are not blocked by the installer; dpkg's own lock covers them. The package scripts patch the PVE files listed in `docs/NATIVE_API_INTEGRATION.md`, then reload `pvedaemon` and `pveproxy` once APT has finished. After a PVE package update, dpkg triggers apply the patches again.

## Update or go back

Run the installer of the newer build in the same way. Add `--dry-run` to see what would change without changing anything. For each package it prints one of these lines:

| Line | Meaning |
| --- | --- |
| `install` | The package is not installed yet |
| `upgrade OLD -> NEW` | The node has an older build |
| `replace ..., same version with other files` | Same version, but files or package scripts differ. The installer replaces this package by itself and leaves unchanged ones alone |
| `install ... again, as requested` | The package is unchanged, but you added `--reinstall` |
| `no change` | The node has exactly this package. Edited settings files do not count as a difference |
| `downgrade NEW -> OLD` | The node has a newer build. The installer stops unless you add `--allow-downgrades` |

`--reinstall` replaces all selected packages, also unchanged ones. After an interrupted run the installer first says that dpkg unpacks and configures all selected packages again. Without the installer APT compares version numbers only: use `apt-get install --reinstall ./package.deb` for a package of the same version and `--allow-downgrades` to go back.

Use the same build on all nodes of a cluster.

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

Purge restores the patched PVE files to their original bytes and deletes logs and most state folders. `/etc/pve-toolkit`, `/var/lib/pve-toolkit-sriov` and `/var/lib/pve-toolkit-installer` can stay; delete them by hand when you do not need their settings and records any more.
