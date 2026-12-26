"""Tell which UPSes this node reads and which ones power it.

The page "Power Management" of the Datacenter asks every node for this
report and puts the answers together. The program only reads:

- the newest saved reading of every UPS enrolled on this node,
- the UPSes that upsmon, the NUT service for the shutdown, watches here,
- whether upsmon runs.

It asks no UPS and no NUT server, so it is quick and uses no network.

The result is one JSON line. "service" is an answer of the shutdown check,
for example "upsmon_running"; the README explains these codes. "powered_by"
names each UPS and where it is connected: "node" for a node of this
cluster, otherwise "host" as written in the settings of upsmon. "port" is
the port of the NUT server, or null for the usual one. "power" is how much
the UPS counts for upsmon, which shuts the node down when the UPSes that
still work add up to less than "minimum_supplies". The saved readings always
come from the usual port of this node.

Exit codes: 0 the report is complete, 1 it failed, 2 wrong options.
"""

import argparse
import json
import socket
from datetime import datetime, timezone
from ipaddress import ip_address
from pathlib import Path

from loguru import logger

from . import ups_api, ups_shutdown, ups_upsmon

# Proxmox VE keeps the names and addresses of all nodes in this file.
MEMBERS = Path("/etc/pve/.members")
# Longest time for the saved readings. The PVE route stops the whole
# program after 4 seconds.
READ_SECONDS = 2.0


def plain(host: str) -> str:
    """Write a host name or an address in one form, so it can be compared."""
    host = host.strip("[]").casefold()
    try:
        return str(ip_address(host))
    except ValueError:
        return host


def cluster_nodes() -> dict[str, str]:
    """Return the names of all nodes, by name and by cluster address."""
    try:
        rows = json.loads(MEMBERS.read_text()).get("nodelist", {})
        nodes = {plain(name): name for name in rows}
        # A node that was never online has no address yet.
        nodes.update({plain(row["ip"]): name for name, row in rows.items()
                      if row.get("ip")})
    except (OSError, ValueError, AttributeError, TypeError) as exc:
        logger.warning("Cluster nodes unreadable ({})", type(exc).__name__)
        return {}
    return nodes


def power_sources(node: str, monitors: list[ups_upsmon.Monitor]
                  ) -> list[dict[str, str | int | None]]:
    """Name the UPSes that power this node and where they are connected."""
    nodes = cluster_nodes() if monitors else {}
    sources = []
    for monitor in monitors:
        _, host, port = ups_upsmon.SYSTEM.fullmatch(monitor.system).groups()
        host = None if monitor.local else plain(host)
        port = int(port or ups_upsmon.NUT_PORT)
        place = node if monitor.local else nodes.get(host)
        source = {"ups": monitor.name, "node": place,
                  "host": None if place else host,
                  "port": None if port == ups_upsmon.NUT_PORT else port}
        # Two names of the same server lead to the same UPS. upsmon counts
        # the power values of both.
        same = next((row for row in sources
                     if source.items() <= row.items()), None)
        if same:
            same["power"] += monitor.power
        else:
            sources.append({**source, "power": monitor.power})
    return sources


def summary_service(settings: ups_upsmon.Settings) -> str:
    """Select a short local shutdown finding without querying the UPS."""
    codes = ups_shutdown.service_codes()
    code = codes[0]
    too_few = settings.minimum_supplies > settings.total_power()
    if code == "upsmon_stopped" and settings.monitors and too_few:
        # upsmon ends at once with such settings, so this is the cause.
        return "supplies_too_few"
    if code in ("upsmon_stopped", "upsmon_unknown"):
        return code
    if "settings_changed" in codes:
        return "settings_changed"
    if not settings.monitors:
        return "no_monitor"
    if settings.minimum_supplies == 0:
        return "never_shuts_down"
    if too_few:
        return "supplies_too_few"
    return code


def service(node: str) -> dict:
    """Describe upsmon and the UPSes it watches for this node."""
    nothing = {"minimum_supplies": None, "powered_by": []}
    try:
        settings = ups_upsmon.settings()
    except FileNotFoundError:
        return {"service": "upsmon_missing", **nothing}
    except (OSError, ValueError) as exc:
        logger.warning("Settings of upsmon unreadable ({})",
                       type(exc).__name__)
        return {"service": "upsmon_unknown", **nothing}
    return {"service": summary_service(settings),
            "minimum_supplies": settings.minimum_supplies,
            "powered_by": power_sources(node, settings.monitors)}


def report(node: str) -> dict:
    """Put the newest readings and the state of upsmon together."""
    files = ups_api.inventory(ups_api.DIRECTORY)
    found = ups_api.read_devices(node, files, READ_SECONDS, limit=1)
    devices = [{"device": name, "state": state, "report": reading}
               for name, (state, reading) in sorted(found.items())]
    return {"schema": "ups-summary-v1", "node": node,
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "devices": devices, **service(node)}


def main() -> int:
    """Print the report as one JSON line."""
    parser = argparse.ArgumentParser(
        description=__doc__, allow_abbrev=False,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--node", help="Name of this node, as a safeguard",
                        default=socket.gethostname().split(".", 1)[0])
    parser.add_argument("--dry-run", action="store_true",
                        help="Show what would be read without reading it")
    args = parser.parse_args()
    if args.dry_run:
        print(json.dumps({"reads": [
            str(ups_api.DIRECTORY), str(ups_upsmon.CONFIG), str(MEMBERS),
            ups_upsmon.SERVICE, ups_upsmon.BOOT], "dry_run": True}))
        return 0
    try:
        ups_api.require_local(args.node)
        print(json.dumps(report(args.node), allow_nan=False))
    except (OSError, *ups_api.UNREADABLE) as exc:
        logger.error("UPS summary failed ({})", type(exc).__name__)
        print(json.dumps({"result": "FAIL"}))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
