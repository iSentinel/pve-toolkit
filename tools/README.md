# Developer tools

Scripts in this folder run on a development machine. None of them installs,
removes or changes anything on a Proxmox VE host.

## build_ui_assets.py

Builds the browser files that Core ships for the PVE web UI:

| Generated file | Built from |
| --- | --- |
| `pve-toolkit-core/usr/share/pve-manager/js/pve-toolkit.js` | translations, `ui/suite-core.js`, SR-IOV `src/*.js`, `ui/sriov-register.js`, Virtual NVMe `src/*.js`, `ui/suite-footer.js` |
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

When the translation catalog changes, also raise `I18N_REVISION` in the
script, so that browsers prefer the new catalog over an older copy.

Needs Python 3.9 or newer and the `loguru` package.
