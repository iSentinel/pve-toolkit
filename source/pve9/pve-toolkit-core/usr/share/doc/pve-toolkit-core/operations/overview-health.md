# PVE Toolkit 0.1.0 — Overview and health

The overview reports observations and their scope. Unknown and unavailable values are not healthy results.

## Requires attention

The first tab lists the problems by node. The node with the most serious problem comes first, and its critical lines are at the top. Every line names the object, the problem and what to do. The arrow at the end of the line, or the button **Go to** for the selected line, opens the page of Proxmox VE where the problem can be checked. The overview itself changes nothing.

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

### Find a line

The search field looks in the node, the object, the problem and the advice. The buttons beside it show all lines, only the critical ones, only the warnings or the hidden ones, each with its number.

### Hide a known warning

Select the line and press **Hide**. Enter a reason and choose 1, 7 or 30 days. The button **Hidden** shows these lines with the reason and the end date; **Show again** brings a line back earlier.

- A critical problem cannot be hidden. A hidden warning that becomes critical appears again at once.
- The state at the top does not change: it still says that there are warnings, and the number of hidden lines stays visible.
- The choice is kept in this browser for this user. Other administrators still see the line. Resetting the layout in "My Settings" of Proxmox VE also removes it.

## Values at the top

CPU, memory and storage count only what could be read. If something is missing, the text below the value says so: "Nodes: 2 / 3" means that one of three nodes is not part of the value.

### Lost paths to SAN volumes

The overview shows what Proxmox VE itself reports about the paths to iSCSI volumes with multipath and to NVMe over Fabrics volumes. Volumes of one storage with the same problem are one line with the names of the nodes. The numbers are the working paths and all paths of the volume that has the fewest working paths.

| Problem | Severity | Opens |
| --- | --- | --- |
| Some paths to the volume do not work. Guests continue on the other paths. | Warning | SAN |
| No path to the volume works | Critical | SAN |
| The volume is missing on a node that should have it | Critical | SAN |
| The paths are not known, for example because multipathd does not run | Warning | SAN |
| Proxmox VE does not answer within 10 seconds | Warning | SAN |

The arrow opens the page SAN of the node, or the page SAN of the Datacenter if several nodes have the problem.

- A lost path does not appear at once. In the lab Proxmox VE reported one lost path after 8 to 28 seconds and the loss of all paths after 23 to 33 seconds. The next refresh of the overview adds up to 30 seconds.
- Some minutes after the last path is lost, Proxmox VE no longer reports the storages on that volume as available. They are not listed again, but the storage use in the header is then unknown.
- A single iSCSI connection without multipath is not in this list. The page Storage inventory of the node shows it.
- The overview also says that some data is missing if Proxmox VE does not answer, if a node has sent no report for three minutes, or if the paths to a volume are not known. The state is then never "Healthy".
- Reading this list needs `Sys.Audit` on `/` or `Datastore.Allocate` on `/storage`. Without it, or on a release of Proxmox VE without this list, the overview says that some data is missing.
- Proxmox VE also sends its own notification of the type `multipath` about lost and restored paths. PVE Toolkit does not send another one.

A storage of the type iSCSI or NVMe over Fabrics only connects the node to its volumes and has no size of its own. It counts as available, shows "—" as its size and is not part of the capacity.

### Problems inside the modules

A module is asked only if it is installed and ready on the node.

| Problem | Opens |
| --- | --- |
| Time Sync: chrony is installed but does not run | System of the node |
| Time Sync: the clock is not synchronized, or no time source can be used | Time Sync of the node |
| SR-IOV: the number or the MAC addresses of virtual functions differ from the saved settings, or cannot be compared | SR-IOV of the node |
| SR-IOV: the virtual functions were not restored when the node started | SR-IOV of the node |
| SR-IOV: a restart of the node is needed, or an interrupted restore or change must be checked by hand | SR-IOV of the node |
| UPS: on battery, battery low, no reading, collection stopped and every other state that the page Power Management shows as a warning or an error | Power Management of the node |
| UPS: upsmon does not run, or does not start with the node, although a UPS powers the node | Power Management of the node |
| The module gives no usable answer within 10 seconds | Summary of the node |

A UPS is listed for the node that reads it, not for every node that it powers.

The UPS lines need the optional package pve-toolkit-ups also on the node that serves the web interface. Without it, or with an older one, a line of the lowest severity says that the UPS state is not checked.

These checks read only what a node can answer quickly. Firmware, guests that use the same virtual function, the detailed shutdown check of the UPS package and the single connections of Storage inventory are not part of them. Look at the pages of the modules for these.

A needed restart is listed only after a change made by PVE Toolkit. The page SR-IOV also asks for one if the node was never prepared for SR-IOV.

"No problems found" covers only these three tables. If you have no permission to read a node or a module, this is not listed as a problem. The headline is then "Some data is missing" if there is no other problem, or if a whole node cannot be read. With a critical problem in the list the headline is always red, also when data is missing. The headline "No problems found" is shown only when all data was read: without the values of processor, memory or storage it is "Some data is missing".

## Automatic refresh

The page reads its data every 30 seconds while it is visible. The selected line stays selected. A page in a hidden browser tab asks nothing and refreshes when it is shown again. The modules of one node are asked one after the other, and at most four nodes at the same time. The overview of one node asks only the modules of that node. When the cluster gives no answer, the old values are removed and the next attempt follows after 30 seconds. Values older than 75 seconds are marked as stale.

Measured on two lab nodes with one open page (2026-12-24, PVE 9.3.1): one refresh took about one second and raised the CPU use of each node by about half a percent point.

PVE Toolkit 0.1.0 is not qualified for production use.
