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

Core is required; the other four are optional. The package scripts patch the PVE files listed in `docs/NATIVE_API_INTEGRATION.md`, then reload `pvedaemon` and `pveproxy` once APT has finished. After a PVE package update, dpkg triggers apply the patches again.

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
