# PVE Toolkit 0.1.0 — Overview and health

The overview reports observations and their scope. Unknown and unavailable values are not healthy results.

## Requires attention

The first tab lists the problems, critical ones first. Every line names the node, the object, the problem and what to do. The arrow at the end of the line, or the button **Go to** for the selected line, opens the page of Proxmox VE where the problem can be checked. The overview itself changes nothing.

| Problem | Opens |
| --- | --- |
| Node is offline, or its status is unknown | Summary of the node |
| High CPU (from 80 %) or memory use (from 85 %) of a node | Summary of the node |
| PVE Toolkit on the node does not answer | System of the node, with the list of services |
| PVE Toolkit package or module is not ready, or has another version | Summary of the node; its toolbar has the Shell button |
| Storage is almost full (from 85 %) or not available on a node | The storage |
| Shared storage differs between nodes | Tab "Storage visibility" of the overview |
| Different module versions in the cluster | Tab "Capabilities" of the overview |

An offline node is one line. Its storages and modules are not listed again.

"No problems found" covers only this table. States inside the modules, for example a UPS on battery or a lost time source, are shown on the pages of the modules.

## Automatic refresh

The page reads its data every 30 seconds while it is visible. The selected line stays selected. A page in a hidden browser tab asks nothing and refreshes when it is shown again. When the cluster gives no answer, the old values are removed and the next attempt follows after 30 seconds. Values older than 75 seconds are marked as stale.

Private checkpoint: publication HOLD.
