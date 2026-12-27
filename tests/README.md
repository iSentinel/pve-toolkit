# Offline tests

These tests run on a development machine. They do not need Proxmox VE, do
not connect to a node and do not touch hardware. A green run is offline
evidence only: it does not replace a check on a lab node.

## Run the tests

You need Linux with IPv6, Python 3.13, Node.js 22, Perl, `dpkg-deb`, `gpg`,
`gpgv` and `systemctl`. Run the commands from the repository root:

```sh
python3 -m pip install -r tests/requirements.txt
export PYTHONDONTWRITEBYTECODE=1 PYTHONPATH=.:tools

# Python tests; they also start the Perl tests
python3 -m pytest -p no:cacheprovider -q -rs tests \
    source/pve9/pve-toolkit-timesync/usr/share/doc/pve-toolkit-timesync/tests

# Browser code
node --test tests/*_test.js

# Generated browser files and packages
python3 tools/build_ui_assets.py --check
python3 tools/private_build_check.py --root .
python3 tools/private_payload_audit.py --root .
```

Keep `PYTHONDONTWRITEBYTECODE=1`. Without it Python leaves `__pycache__`
folders in the package sources, and two tests fail because of them.

On a machine without IPv6 the 37 tests that read `/proc/self/net/tcp6` fail.

## On GitHub

`.github/workflows/product-tests.yml` runs the same commands for every
pull request and for every push to `stage96bb3`. A pull request is tested as
merged into its base. A branch without a pull request is not tested; start the
workflow by hand on the "Actions" page for it.
The page of each run shows the totals, the commit and every skipped Python
test with its reason. `.github/workflows/privacy-audit.yml` is separate and
looks for private data only (docs/PRIVACY_AUDIT.md).
`.github/workflows/ui-layout.yml` opens the pages in a real browser and checks
their layout (tools/README.md, "ui_layout_check.js").

## Tests that are skipped

- Native UPS permissions and route registration (`test_native_acl`,
  `test_native`): need Perl modules extracted from PVE packages, given
  with `PVE_UPS_TEST_PERL`. The job "UPS with PVE modules" of the product
  tests runs them with packages from
  `python3 tools/pve_package_source.py --ups FOLDER`. See
  docs/ups/INTEGRATION.md.
- Many requests at once to the real PVE web server (`RealServer` in
  `test_api_load.py`): need two unpacked PVE packages, given with
  `PVE_HTTP_TEST_PERL`. The check "PVE update matrix" runs them. See
  tools/README.md, "Load on the PVE API".
- The secret scan in `test_privacy_audit.py`: needs gitleaks. The privacy
  workflow runs it.
