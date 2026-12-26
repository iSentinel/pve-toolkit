# Power Management browser check

Run from the repository root with Node.js, a local Playwright installation,
Chrome with sandbox support and a trusted local ExtJS distribution.
The tested distribution was extracted from the Proxmox Debian package
libjs-extjs 7.0.0-5. Its SHA-256 matched the trixie pve-no-subscription
index, `46109ae1809579a0a19f2fdeb30bec174ebfc918fefa97efcbaace4a867744b5`.
No ExtJS files are bundled. Playwright is a development dependency
(Apache-2.0). Review all licensing before any distribution.

The test uses a temporary browser profile. Page requests are intercepted
and served from local files only. The tool loads the existing suite core,
Toolkit CSS and the proposed view. Only the preview page registers the
temporary module. No server or installed Toolkit files are changed.

Use a new private directory for the following example. Set EXT to the
directory containing ext-all.js and theme-crisp. Set OUT to an empty
directory for screenshots. The browser test writes overview.png,
history.png and events.png there, replacing files of those names.

```sh
node tools/ups_browser_check.js --help
for state in online battery low recovery online; do
    python3 -B -m tools.ups_history "$OUT/demo.db" --simulate "$state"
done
python3 -B -m tools.ups_history "$OUT/demo.db" --show > "$OUT/history.json"
node tools/ups_browser_check.js --ext "$EXT" --chrome /usr/bin/google-chrome \
    --report "$OUT/history.json" --output "$OUT"
```

Use a simulator-only export with an online reading, a low battery event
and all five measurements. Dry run prints the expected arguments. Exit
0 with PASS confirms three working tabs, five overview charts and a
complete timestamp in the first history row. Exit 1 indicates failure.
An offline export remains available for historical review. The separate
live controller clears its display after 180 seconds without a new reading.

The check uses the real ExtJS grid, tab panel and Toolkit registry in
Chrome. It does not cover the node inventory, the authenticated request
path, PVE login, permissions, the installed module lifecycle or a
physical UPS. Permissions and the package lifecycle were checked on lab
nodes through the API; see [the integration review](INTEGRATION.md).

## Node tab

After checking the standalone tabs, the test opens the tab that Core adds
to the node menu, with synthetic inventory and an intercepted API
transport. It exercises the package check, the asset loader, initial
device selection, switch to a second device, automatic refresh, removal
of that selection, simulated HTTP 403 and closing the tab. The page clock
is moved forward to reach each automatic refresh. It checks that a refresh
keeps the chosen table, that a closed tab asks nothing more and that only
the exact node-local GET route was requested. The node menu of PVE itself
is not part of this test; tests/workspace_ui_test.js covers it with a
stand-in. It also opens the tabs with the power cuts and the shutdown check
and saves them as power-cuts.png and shutdown.png. It opens the charts of
30 and 365 days with made-up values that contain a gap, checks the values
under the mouse, keyboard selection and the space left for the table. It saves the charts as
30-days.png and 365-days.png. The additional node-preview.png uses synthetic samples with
times shifted to the test clock. No live PVE data is shown.

### Inspect an interval with the keyboard

Tab to a chart slider. Its name is the measurement. Left and Right move
one hour on the 30-day tab or one day on the 365-day tab. Home and End
select the first and last intervals. The accessible value gives the local
time, mean and range, or “No readings” for a gap. Empty charts have no
slider. During a refresh, the focused slider keeps the selected time
while it remains in the window. Check the spoken values separately with
a screen reader on the target browser.

## Page of the Datacenter

The test opens the page that Core adds to the Datacenter menu, with four
made-up nodes: two with the package, one without it and one that is
offline. It checks both tables and the status line and saves the page as
datacenter.png.

## Mixed builds and driver loss

The test returns HTTP 404 and then a different JavaScript file at the
same local URL. It verifies that Chrome refuses both attempts, never
executes the substituted script and sends no UPS API request. It retries
with the matching file. A second synthetic node later declares a different
digest with the same package version. The cached view must stay closed.

A simulated driver disconnect checks all five current values, the reason
in History and the subsequent recovery. The optional output directory
also receives driver-disconnected.png. These checks use local files and
intercepted responses. Actual cluster delivery still requires a PVE lab.
