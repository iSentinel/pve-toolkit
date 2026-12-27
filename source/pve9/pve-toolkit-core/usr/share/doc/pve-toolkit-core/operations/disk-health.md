# PVE Toolkit 0.1.0 — Disk health of a node

Open **node → PVE Toolkit → Disk health** to see how the local disks of a node change over time. Proxmox VE shows the state of a disk now. This page adds the history: temperature, used life, spare area and error counters, with their change in the last 30 days.

The page only reads. It starts no self-test, sends no command to a disk and does not wake a sleeping disk.

## Where the data comes from

Proxmox VE installs the service `smartd` (package `smartmontools`). It reads every disk each 30 minutes and adds one line to a file in `/var/lib/smartmontools`, one file for each disk. PVE Toolkit reads these files. It has no service and no database of its own, so the history also covers the time before PVE Toolkit was installed.

| Disk type | What is recorded |
| --- | --- |
| NVMe | Temperature, used life, spare area, errors that were not corrected, the warning flag of the disk. Needs smartmontools 7.5 or newer |
| SATA | Temperature, moved sectors, sectors that wait to be moved, errors that were not corrected, cable errors |
| SAS | Temperature, errors that were not corrected |

A value that a disk does not record is shown as **Not recorded**, never as zero. The used life of a SATA disk is not in these files, because every maker stores it in another place. Look at the column **Wearout** on the page **Disks** of the node for it.

## The table

Each line is one disk. The number in brackets is the change in the last 30 days, for example `3 (+2)`: three errors, two of them new.

| Status | Meaning |
| --- | --- |
| critical | The disk itself reports a critical state, or its spare area is below its own limit |
| warning | New errors in the last 30 days, also transfer errors of the cable or controller, sectors that wait to be moved, or 90 % and more of the rated life used |
| Unknown | No reading for more than two hours, no history at all, damaged newest lines, a last reading with missing values, a file that was cut, or an unreadable list of connected disks. The line says why |
| info | Old errors without new ones, a counter that went down, or a disk that is not connected now |
| OK | Nothing was found in the recorded data |

Missing data never hides a problem: a disk with a warning keeps it, and a disk without one becomes Unknown instead of OK.

A counter that goes down means that the disk, or its counter, was replaced. A disk that is not connected now keeps its line as long as its file exists: this is how you see the last readings of a replaced disk.

**History** opens the charts of the selected disk for 30 days or one year. The page does not refresh itself. Press **Refresh** for new data. After five minutes the result is marked as old.

## When a disk has no history

- **The node is a virtual machine.** `smartd` does not start in a virtual machine.
- **The service does not run.** Look at `smartmontools` on the page **System** of the node, or run `systemctl status smartmontools`.
- **An NVMe disk with smartmontools older than 7.5.** Update the node.
- **A disk behind a RAID controller.** `smartd` needs an entry in `/etc/smartd.conf` for such a disk.
- **The option `-A` in `/etc/default/smartmontools`** moves the files or switches them off. The page reads only `/var/lib/smartmontools`.

## Permissions

The page and its two requests need `Sys.Audit` on the node, the same as the page **Disks** of Proxmox VE. They are `GET /nodes/{node}/toolkit/disk-health` and `GET /nodes/{node}/toolkit/disk-health-history`.

## From the command line

```sh
python3 /usr/share/pve-toolkit/disk_health.py --help
python3 /usr/share/pve-toolkit/disk_health.py list
python3 /usr/share/pve-toolkit/disk_health.py readings --disk ID --days 365
```

`ID` is the value `id` of a disk in the answer of `list`. The answer is JSON. The exit status is 0 for an answer, 1 if the data could not be read and 2 for wrong arguments.

## Limits

- `smartd` never shortens its files. One request reads at most the last 2 MiB of a file for the table and 16 MiB for the charts. If this cuts the period, the page says so. A chart shows at most 300 readings.
- At most 64 disks are shown. If there are more files, the result is not called good.
- A connected disk is found by its serial number. A USB adapter that hides the serial number gives two lines: a disk without history and a file without a disk.
- The times in the files are local times of the node without a time zone. A reading from the hour of a clock change can be shown one hour off.
- A sleeping disk is not read by `smartd`, so it has no new reading until it wakes.
- The page judges only what is in the files. It is no replacement for the self-tests and the health state on the page **Disks**.

PVE Toolkit 0.1.0 is not qualified for production use.
