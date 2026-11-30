# PVE 9.3.1 upstream compatibility observation (2026-11-28)

Gateway read-only snapshot: installed PVE manager 9.3.1, 923 dpkg file lists.
The namespace filter `pve-toolkit|pve_toolkit|pvetoolkit|virtualnvme` covers all 297 candidate regular files, 61 top-level namespace roots and 21 shared parent directories. No matching candidate root existed in the live filesystem. Two unrelated pyVmomi files matched the broad filter, but neither overlaps candidate paths. No matching dpkg diversions. Twenty parents were directories; the `pve-guests.service.d` parent did not exist. This is a point-in-time observation, not installation approval; no package files were copied to the host. It does not cover arbitrary legacy package conflicts, runtime patch hooks, or future drift.

The 32 unique external mandatory package names were queried with dpkg-query; 29 are installed. The missing direct dependencies and APT indexed candidates were:

| Package | Candidate |
|---|---|
| mstflint | 4.31.0+1-4 |
| python3-loguru | 0.7.3-1 |
| python3-rich | 13.9.4-1 |

Installed python3 and python3-minimal 3.13.5-1, libjs-extjs 7.0.0-9, init-system-helpers 1.69~deb13u1, pve-manager 9.3.1 meet the declared direct version bounds. `dpkg --audit` had no output. `apt-get -s --no-install-recommends install` on the 32 external mandatory package names reported 0 upgraded, 12 newly installed, 0 removed, 3 not upgraded. The 12 additions were libibumad3, libibmad5, libmuparser2v5, mstflint, python3-colorama, python3-uc-micro, python3-linkify-it, python3-loguru, python3-mdurl, python3-markdown-it, python3-pygments and python3-rich. No actual APT transaction ran. The command did not include candidate Toolkit DEBs or recommended packages, and a repeated run with pipefail recorded exit 0; dependency closure is not fully qualified. Do not interpret this as successful installation of Toolkit.

Replay the candidate-path comparison locally: `python3 tools/upstream_path_audit.py --root . --observation docs/UPSTREAM_PATH_OBSERVATION.json`. The JSON is a recorded observation, not authenticated live evidence. Re-observe the host before any proposed installation.
