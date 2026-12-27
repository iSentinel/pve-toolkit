# Publishing a version

Only the owner decides that a version is published, and the decision covers
one exact commit. The files are built from that commit and nothing else.

1. All checks on GitHub are green for the commit on `stage96bb3`.
2. The release audit passes on this commit (docs/PRIVACY_AUDIT.md):

   ```sh
   python3 tools/privacy_audit.py scan --all-refs --gitleaks auto \
       --release --build-debs --report privacy-audit.json
   ```

3. Build the files in a clean checkout of the commit:

   ```sh
   version=$(cat VERSION)
   out=/tmp/release && mkdir "$out"
   previous=/tmp/previous  # all packages that were given out before
   python3 tools/private_build_check.py --root . --output "$out" \
       --installer "/tmp/pve-toolkit-$version-installer" \
       --previous "$previous"
   tar -C /tmp --sort=name --owner=0 --group=0 --numeric-owner \
       --mtime="@$(git log -1 --format=%ct)" \
       -cf - "pve-toolkit-$version-installer" |
       gzip -n > "$out/pve-toolkit-$version-installer.tar.gz"
   (cd "$out" && sha256sum ./*.deb ./*.tar.gz > SHA256SUMS)
   ```

   `$previous` holds the packages of every published version, downloaded from
   their releases and checked with their `SHA256SUMS`. The tool compares only
   versions and commits, so a missing or changed package is not noticed. The tool stops
   if the new build is not an upgrade of each of them. Then merge the commit
   of the newer package into the branch and start again.

4. Compare the version with the builds on the lab nodes in the same way, if
   their packages are not in `$previous`. The command ends with an error if
   the new build is not an upgrade:

   ```sh
   dpkg --compare-versions "$earlier" lt "$new" ||
       { echo "STOP: $new is not an upgrade of $earlier" >&2; false; }
   ```

5. Install these files on the lab nodes, as an update and as a first
   installation.
6. Create the tag `v<version>` on the commit and the release on GitHub with
   the files and the text `docs/releases/<version>.md`. Write every paragraph
   on one line there, because GitHub shows each line break. Make a draft
   first, compare names, sizes and checksums of the files on GitHub, and only
   then publish.

The package version ends with the time of the commit. It grows with every
commit of a branch, also when two commits have the same time or the clock of
a computer was wrong. Builds of separate branches do not know each other.
That is why `--previous` and step 4 are needed.
Never move or delete a published tag: it is the source code of the packages
(docs/SOURCE_AND_RIGHTS.md).
