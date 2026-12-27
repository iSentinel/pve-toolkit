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
   python3 tools/private_build_check.py --root . --output "$out" \
       --installer "/tmp/pve-toolkit-$version-installer"
   tar -C /tmp --sort=name --owner=0 --group=0 --numeric-owner \
       --mtime="@$(git log -1 --format=%ct)" \
       -cf - "pve-toolkit-$version-installer" |
       gzip -n > "$out/pve-toolkit-$version-installer.tar.gz"
   (cd "$out" && sha256sum ./*.deb ./*.tar.gz > SHA256SUMS)
   ```

4. Compare the version with every build that was given out before or is
   installed on a lab node. This must hold for each of them, otherwise make
   a new commit and start again. The command ends with an error if it is not
   an upgrade:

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

The package version ends with the time of the commit. This time alone does
not make every build an upgrade: two commits can have the same time, and the
clock of a computer can be wrong (issue 85). That is why step 4 is needed.
Never move or delete a published tag: it is the source code of the packages
(docs/SOURCE_AND_RIGHTS.md).
