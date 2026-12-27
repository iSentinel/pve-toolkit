# Source code, licence and rights

PVE Toolkit is licensed under AGPL-3.0-or-later. The text is in `LICENSE`.
This page says how users get the source code, what somebody who changes the
Toolkit has to do, and what the check of the rights has found. It is not
legal advice.

## Where users find the source code

The public repository is <https://github.com/iSentinel/pve-toolkit>. The
address is given in three places, and a test keeps them equal
(`tests/test_package_copyright.py`):

- the button "Source code" on the overview page of the Toolkit and on the
  tabs SR-IOV and Virtual NVMe of a VM in the PVE web interface;
- the field `Homepage` of every package (`apt show pve-toolkit-core`). In a
  package that was built for a node the address leads to the exact commit;
- the field `Source` in the `copyright` file of every package.

The browser opens the address only after a click. The Toolkit sends nothing
to that site by itself, and the site does not see the address of the PVE
node.

## The source of an installed package (section 6)

The field `Homepage` of a package that was built for a node ends with the
full ID of its commit, `.../tree/<commit>`. Read it on the node:

```sh
dpkg-query -W -f '${Package} ${Version} ${Homepage}\n' 'pve-toolkit-*'
```

The version ends with the UTC time of the commit. Do not search the commit by
this time: two commits can have the same time. Packages that were built before
2026-12-27 do not name their commit.

`git checkout` of that commit gives the complete source, with the build tools
(docs/PRIVATE_BUILD_CHECK.md). When packages are given to others:

- the commit must be in the public repository before the packages are given
  away, and it must stay there as long as the packages are offered. Do not
  remove or rewrite such commits;
- a download page for packages must name the repository next to the files;
- somebody who gets packages in another way, for example on a USB stick,
  needs the source on the same medium or one of the other ways that section 6
  allows.

## Changed versions (section 13)

Whoever changes the Toolkit and lets other people use it through the PVE web
interface must offer them the source of the changed version. In that case:

1. Publish the changed source.
2. Put its address into `S.sourceUrl` in
   `source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui/core/00-environment.js`,
   into the `Homepage` fields and into the `copyright` files.
3. Run `python3 tools/build_ui_assets.py` and build the packages.

The overview page needs the privilege `Sys.Audit`, and the VM tab SR-IOV
needs `Sys.Audit` or `Sys.Modify` on the node. Users who may only open a VM
find the same button on the VM tab Virtual NVMe; it is there also when the
tab cannot read its data.

## Check of the rights, 2026-12-27

- The owner stated on 2026-12-23 that all code belongs to the owner and was
  written by AI tools under the owner's direction, and confirmed on
  2026-12-27, when asked about the earlier repository and library, that the
  code is the owner's own. The earlier repository itself was not available
  for this check.
- All versions of the Python, Perl, JavaScript, CSS and shell files in the
  Git history were compared with
  Proxmox VE (pve-manager 9.3.1, proxmox-widget-toolkit 5.2.24, qemu-server
  9.2.0 to 9.2.26, libpve-common-perl, libpve-storage-perl,
  libpve-access-control and libpve-http-server-perl), Network UPS Tools 2.8.1
  and mstflint 4.31.0. The comparison looks for the same 14 words and signs
  in a row.
- No copied file or function was found. What is equal are short pieces that
  the interface of PVE prescribes: the registration of API methods, calls of
  PVE functions, the pattern of a task ID (UPID) and of a PCI address, and
  the table of HTML special characters. Proxmox VE has the same licence,
  AGPL-3.0-or-later.
- Tests contain a few original lines of PVE files, because they check the
  patches of these files.
- Texts of other projects than the ones above were not compared. Code that an
  AI tool may have repeated from an unknown source cannot be excluded by such
  a check.

The owner decided on 2026-12-27 to publish version 0.1.0 (docs/RELEASING.md).
