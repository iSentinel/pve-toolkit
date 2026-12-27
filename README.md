# PVE Toolkit 0.1.0 — private development checkpoint

Target: Proxmox VE 9.3. Five standard packages and two optional packages (QA and UPS).
The five standard packages and the optional UPS package may be installed
and removed on lab nodes
(source/pve9/pve-toolkit-core/usr/share/doc/pve-toolkit-core/INSTALLER.md).
Publication, the optional QA package and QA campaign admission remain on hold.
See ROADMAP.md, RESUME.md and docs/PVE93_NATIVE_REVIEW.md for current scope and qualification.

Source code of the packages, licence and rights: docs/SOURCE_AND_RIGHTS.md.
Integration with the PVE UI and API: docs/NATIVE_API_INTEGRATION.md.
Developer tools, including the UI bundle builder: tools/README.md.
Offline tests, run locally or on GitHub: tests/README.md.
Privacy checks for commits, files and packages: docs/PRIVACY_AUDIT.md.

[Power Management development tools](docs/ups/README.md) provide offline
examples, local NUT observation, a collection timer that is off by default
and a node history tab. See the [private integration review](docs/ups/INTEGRATION.md).

Use GET /nodes/{node}/toolkit/ups for device names and add the
optional device query parameter for history.

The optional UPS package uses a local NUT server, a separate history
per device and a node-scoped Sys.Audit check. Try the simulator from the
repository root with Python 3.13 and Loguru.

```sh
python3 -B tools/ups_observation.py --simulate online
python3 -B -m tools.ups_runtime.ups_collect --ups lab --dry-run
```

See [the lab guide](docs/ups/LAB.md) for isolated driver and timer tests.
No standard installer profile includes UPS. No power control is provided.

The UPS overview and exports summarize battery operation in the displayed
history. See [how observed time is calculated](docs/ups/README.md#battery-operation).

If some UPS histories cannot be read, the toolbar shows how many are
unavailable. You can still select devices with readable histories.

The node tab checks that the web node serves the selected node's UPS
browser build. Recent driver failures leave current values blank while
preserving the history. See [the node tab guide](docs/ups/README.md#reading-the-node-tab).
