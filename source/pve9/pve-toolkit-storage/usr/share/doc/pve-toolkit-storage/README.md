# PVE Toolkit — README

The current baseline is Proxmox VE 9.3. Use native SAN inventory, storage and task workflows for supported operations. Toolkit-specific extensions require independent compatibility, ownership and permission checks.

PVE Toolkit 0.1.0 is the first public version. It is not qualified for production use: install it on lab nodes only. The QA package is internal and is not published. ROADMAP.md in the source repository says what was tested and what was not.

## Storage inventory: connection states

The page **PVE Toolkit > Storage inventory** of a node only reads. Next to the number of volumes, NVMe-oF controllers and iSCSI targets it shows how many are in each state, as PVE reports it:

| Shown | Meaning | Status |
| --- | --- | --- |
| Connected, OK | The connection or volume works. | Observed |
| Not connected | The iSCSI target is known to the node, but there is no session. | Observed |
| State not reported | PVE lists the volume without a state, so it may or may not work. | Observed |
| Connecting, Reconnecting, Disconnecting | The connection is being set up, restored or closed. | Warning |
| No volumes | The target is connected but offers no volume. Check the export on the target. | Warning |
| Degraded | Some paths to the volume do not work. | Warning |
| Unknown | PVE reported a state that this version does not know. | Warning |
| No answer | The node did not answer in time or reported an internal error, so the state is not known. A lost connection can be the reason, because storage commands of the node wait for it. | Unavailable, coloured |
| — | PVE refused the request, for example because the user has no permission. | Unavailable |
| Failed | The connection or volume does not work. | Failed |

An enabled storage that is not active on the node is a warning too. The page does not refresh by itself: press **Refresh** to see the current state. It does not name the target with the problem; use the native SAN views of PVE for that.
