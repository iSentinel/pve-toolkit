# Privacy audit

`tools/privacy_audit.py` checks that private data does not get into the
repository, its Git history or the built packages. It looks for:

- links to private AI chats or development sessions, and the
  `Claude-Session` commit trailer;
- secret keys and tokens (private keys, GitHub, AWS and Slack tokens);
- personal e-mail addresses (anything outside the allowed example and
  project domains);
- personal home folders such as `/home/<name>/` or `C:\Users\<name>`;
- commit authors and committers that are not approved project identities;
- every file of `HEAD` and every file version that the selected commits
  added or changed, also when a later commit removed it again. Everything
  is read from Git objects, so link targets are checked as text and links
  are never followed;
- with gitleaks: secrets anywhere in the selected history, including files
  that were deleted later;
- in built packages: all of the above inside every packed file, plus the
  required `usr/share/doc/<package>/copyright` file.

Reports and logs show only the rule name and the place (file and line,
`file@commit` for an older version, or `commit:<sha>`). The found value
itself is never printed. When a file name itself contains private data, the
place is shown as a neutral id `path-sha256:<16 hex>` (the first 16 hex
digits of the SHA-256 of the path). To find the file locally:

```sh
git ls-files | while read -r f; do
  printf '%s %s\n' "$(printf '%s' "$f" | sha256sum | cut -c1-16)" "$f"
done | grep '^<16 hex>'
```

## Requirements

- Python 3.11 or newer and `loguru` (`pip install loguru`).
- Git with the full history (a shallow clone is refused).
- For the secret scan: gitleaks, exactly the version pinned in
  `tools/privacy_policy.json` (currently 8.30.1).
- For package checks: `dpkg-deb`.

## Everyday use

Turn on the commit message check once per clone:

```sh
git config core.hooksPath tools/git-hooks
```

Git will then refuse a commit whose message contains private data. The hook
runs `privacy_audit.py message --strip-comments`; without that option `#`
lines are checked too (as needed for pull request text). The same
rule runs in CI, so skipping the hook does not skip the check.

Check the current branch, all of its history and the tracked files:

```sh
python3 tools/privacy_audit.py scan
```

Other useful forms:

```sh
# Only the commits of a pull request
python3 tools/privacy_audit.py scan --range origin/stage96bb3..HEAD

# Every branch and ref, with the secret scanner
python3 tools/privacy_audit.py scan --all-refs --gitleaks auto

# Release check: gitleaks is required and all packages are built and checked
python3 tools/privacy_audit.py scan --all-refs --gitleaks auto --release --build-debs \
    --report privacy-audit.json

# Check packages that were built somewhere else
python3 tools/privacy_audit.py scan --deb dist/pve-toolkit-core.deb

# Full help
python3 tools/privacy_audit.py --help
python3 tools/privacy_audit.py scan --help
```

## Results

| Exit code | Status | Meaning |
|---|---|---|
| 0 | PASS | Nothing blocking was found. Warnings may still be listed. |
| 1 | FAIL | At least one blocking finding. Fix it before merging or releasing. |
| 2 | ERROR | The check could not finish (shallow clone, missing or wrong gitleaks for a release, unreadable package, bad policy). The result is unknown and counts as a failure. |

The JSON report (`--report`) has the fields `status`, `coverage_complete`,
`checks`, `findings`, `artifacts` (package name and SHA-256) and
`limitations`. `coverage_complete` is `false` when a check was skipped, for
example when gitleaks was not run. A release needs `PASS` with complete
coverage.

## Policy and exceptions

All rules live in `tools/privacy_policy.json`:

- `rules`: search patterns, where they apply (`message`, `content`, `name`)
  and whether they block or only warn;
- `allowed_email_domains`: domains that are fine in text, such as
  `example.invalid` and `lists.proxmox.com`. `timer` and `service` are
  listed because a systemd unit such as `name@lab.timer` looks like an
  address but is not one; neither is an internet domain;
- `identities.approved`: commit identities for new work
  (`*@pve-toolkit.invalid`, the GitHub noreply address, `noreply@anthropic.com`);
- `identities.legacy`: older project identities. They give only a warning,
  and only on commits that are reachable from a commit listed in
  `identities.legacy_baselines` (the audit baseline `d746763`). On any newer
  commit they block;
- `exceptions`: reviewed exceptions for one rule at one exact place. Each one
  needs a reason, an owner and a `review_by` date. After that date the
  exception stops working and the finding comes back.

Never put real secrets, session links or personal data into the policy or
into tests. Tests build fake values from pieces at run time.

Gitleaks uses `.gitleaks.toml`: the standard gitleaks rules plus one narrow
exception for SHA-256 digests and public key fingerprints in QA evidence JSON.

## CI

`.github/workflows/privacy-audit.yml` runs the tests for this tool and the
audit with the pinned, checksum-verified gitleaks:

- pull requests: the commits of the pull request, plus the pull request
  title and description (also after each edit). The text is passed through
  a file and never printed;
- pushes: the newly pushed commits;
- every Monday and on manual start: all commits of all branches;
- manual start with `release`: also builds and checks all packages.

The job only has read access. The JSON report is kept for 14 days.

## Known limits

- Text patterns cannot prove that no private data exists. Pictures and
  other binary content need a separate human review.
- Commits that were already published can still exist in old clones, forks
  and caches even after a history rewrite.
- IP addresses are not checked automatically, because many private addresses
  in this project are real runtime settings. Use documentation ranges
  (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24) for examples.
- The session links found by the audit (PRIV-01) were removed from the
  PR 1 branch history on 2026-12-15 with the owner's approval. GitHub may
  keep the old commits reachable by their SHA for some time; only GitHub
  Support can remove them completely.
