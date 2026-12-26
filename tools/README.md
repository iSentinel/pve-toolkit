# Developer tools

Scripts in this folder run on a development machine. None of them installs,
removes or changes anything on a Proxmox VE host. The only exception is
`lab_acl_matrix.py`, which runs on a lab node (see below).
`pve_dpkg_update_check.py` installs packages, but only inside a container.

## build_ui_assets.py

Builds the browser files that Core ships for the PVE web UI:

| Generated file | Built from |
| --- | --- |
| `pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit.js` | translations, `ui/suite-core.js`, `ui/suite-attention.js`, SR-IOV `src/*.js`, `ui/sriov-register.js`, Virtual NVMe `src/*.js`, `ui/suite-footer.js` |
| `pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit-pve-timesync.js` | translations and Time Sync `src/*.js` |
| `00-core.js` of SR-IOV, Time Sync and Virtual NVMe | refreshed translation block |

The translation block comes from `ui/i18n.js.in`, `ui/i18n-ru.json` and
`ui/diagnostic-messages.json`.

```
python3 tools/build_ui_assets.py          # rewrite out-of-date files
python3 tools/build_ui_assets.py --check  # report only; exit 1 if out of date
python3 tools/build_ui_assets.py --help
```

Never edit the generated files by hand. Change a source file, run the
script and commit both. `tests/test_ui_assets_generated.py` fails when the
generated files are out of date.

To translate a text of a page, write it as `pvetkGettext('...')` and add it to
`i18n-ru.json`. A message that comes from the server goes into
`diagnostic-messages.json` first; `{0}` stands for one changing value.
`tests/test_ui_translation.py` names every text that has no translation.

When the translation catalog changes, also raise `I18N_REVISION` in the
script, so that browsers prefer the new catalog over an older copy.

Needs Python 3.9 or newer and the `loguru` package.

## lab_acl_matrix.py

Checks on a **lab** node that every route below `/nodes/{node}/toolkit`
answers each kind of user the way its native PVE permission rule says.
Never run it on a production cluster: it creates test users and tokens.

What it does:

1. Reads all Toolkit routes and their permission rules from the installed
   PVE API classes, so new routes are covered without editing the tool.
2. Creates test users, roles and API tokens with rights on the local node
   and one test VM only. Their names carry a random run ID
   (`pvetk-acl-<run>-...`, `ToolkitAcl-<run>-...`) and are saved in a
   root-only record in `/var/lib/pve-toolkit-lab-acl/` before they are
   created. Each user gets a random password, passed once to `pveum` on
   the command line.
3. Sends every route with every identity, by login ticket and by token:
   to the local node, to the local node through the other node, and to
   the other node (where the identities have no rights).
4. Compares each HTTP status with the expected one: 403 when the rule
   refuses the identity, 400 when it allows it, 401 without a login and
   for a write without the CSRF token.
5. Removes the users and roles listed in its own record, also after an
   error. It never deletes by name pattern, so accounts of other runs or
   people stay.

Only one changing run per node is allowed at a time (lock file
`/run/lock/pve-toolkit-lab-acl.lock`). A run first removes what the
records of earlier, interrupted runs on this node list.

The requests of step 3 carry a parameter that no route accepts. PVE checks
the permission before the parameters, so an allowed request ends with 400
and **no route handler runs**. A write route that accepts unknown
parameters is never sent, whatever its rule says, and is reported as
`NOT_RUN`. Two optional checks do run handlers:

* `--tasks` starts the read-only Time Sync actions `host.inspect` and
  `node.inspect` and checks the native task: owner, token, result, and
  that a user without rights cannot read its status.
* `--read` reads every GET route that needs no extra path value.

```
python3 -B tools/lab_acl_matrix.py --help
python3 -B tools/lab_acl_matrix.py --vmid 9001 --dry-run
python3 -B tools/lab_acl_matrix.py --vmid 9001 --peer NODE2 \
    --peer-host 192.0.2.12 --tasks --read --output acl.json
python3 -B tools/lab_acl_matrix.py --vmid 9001 --cleanup-only
```

| Option | Meaning |
| --- | --- |
| `--vmid ID` | Existing test VM on this node (required). |
| `--peer NAME` | Other cluster node; adds the forwarding checks. |
| `--peer-host HOST` | Address of the other node's web service, when its node name does not resolve. |
| `--output FILE` | Evidence file, JSON, readable by root only. An existing file or link of that name is replaced, never written through. |
| `--tasks`, `--read` | Optional checks described above. |
| `--timeout SEC` | Limit for one request (default 60). |
| `--dry-run` | List routes, profiles and unfinished runs; change nothing. |
| `--cleanup-only` | Remove what the records of interrupted runs list. |

Verdicts in the evidence file: `PASS`, `FAIL`, `NOT_RUN` (the rule is of a
kind the tool cannot judge, or the route accepts unknown parameters) and
`REVIEW` (a real read did not answer 200; look at the reason).

Exit codes: 0 all checks passed, 1 a check failed, 2 the tool could not
run, 3 no failure but some rows are `NOT_RUN` or `REVIEW`.

The evidence file holds routes, test identity names, HTTP statuses and
package versions. It never holds passwords, tickets or token secrets.

Needs root on a PVE 9.3 node, Python 3.11 or newer and `python3-loguru`.
Offline tests: `tests/test_lab_acl_matrix.py`.

## Load on the PVE API

`api_load_check.py` sends requests from many clients at once to the web
server of PVE and counts the lost ones. The server runs from its unpacked
packages on 127.0.0.1, with the request limit of the Toolkit. No node is
needed. Why requests can get lost: docs/NATIVE_API_INTEGRATION.md, "Many
requests at once".

```
python3 -B tools/pve_package_source.py /tmp/pve-debs
for name in http-server common; do
  dpkg-deb -x /tmp/pve-debs/libpve-$name-perl_*.deb /tmp/pve
done
python3 -B tools/api_load_check.py /tmp/pve/usr/share/perl5
```

It prints one line for 2, 8 and 16 clients: `answered`, `refused` (HTTP 503,
"try again") and `lost`. `--call-seconds 2` stands for a slow node and
`--limit 0` shows the behaviour without the limit. `--help` lists the rest.
Exit codes: 0 nothing lost, 1 a request was lost, 2 the tool could not run.

Needs Python 3.11 or newer, `loguru` and the Perl packages listed in the job
"load" of `.github/workflows/pve-update-matrix.yml`.

## PVE update matrix

Three scripts check that the Toolkit patches fit different versions of the
PVE packages. The GitHub check "PVE update matrix" runs them every day.

```
python3 -B tools/pve_package_source.py /tmp/pve-debs
python3 -B tools/pve_update_matrix.py /tmp/pve-debs --output files.json
```

`pve_package_source.py` downloads the packages. It accepts the package list
only with the signature of the Proxmox release key, and every package only
with the checksum from that list. About 60 files are saved.

`pve_update_matrix.py` unpacks the patched files into a temporary folder and
runs the Core integration code on every version, from the oldest to the
newest. It checks the place of each patch, that repeated installs give the
same bytes, and that removal gives back the shipped files.

`pve_dpkg_update_check.py` goes further: it installs PVE and Core in a
throw-away Debian 13 container and updates PVE with APT, so dpkg itself has
to put the patches back. It refuses to run outside a container. It takes
about three minutes. `private_build_check.py` builds the Core package:

```
mkdir /tmp/debs
python3 -B tools/private_build_check.py --root . --output /tmp/debs
docker run --rm -v "$PWD:/src:ro" -v /tmp/debs:/debs:ro debian:13 sh -c '
  apt-get update && apt-get install -y ca-certificates python3-loguru &&
  python3 -B /src/tools/pve_dpkg_update_check.py /debs/pve-toolkit-core_*.deb'
```

Exit codes: 0 no step failed, 1 a step failed, 2 the tool could not run
(for `pve_package_source.py` only 0 and 2). A step is `NOT_RUN` when APT
says that the versions do not fit together.

Needs Python 3.11 or newer, `loguru`, `dpkg` and `gpgv`; the last script also
needs Docker. Offline tests: `tests/test_pve_update_matrix.py`.
