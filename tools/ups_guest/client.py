#!/usr/bin/python3 -IB
"""Stand in for upsc only inside the disposable systemd guest."""

import json
import os
import sys
import time
from pathlib import Path


def main() -> int:
    """Report inherited restrictions and simulate one failed poll."""
    if sys.argv[1:] == ["--help"]:
        print(__doc__)
        return 0
    if not Path("/run-ups-lab").is_file() or sys.argv[1:] != ["lab@127.0.0.1"]:
        return 2
    state = Path("/var/lib/pve-toolkit-ups")
    status = dict(line.split(":", 1) for line in
                  Path("/proc/self/status").read_text().splitlines())
    evidence = {
        "seconds": time.monotonic(),
        "no_new_privileges": status["NoNewPrivs"].strip() == "1",
        "no_capabilities": int(status["CapEff"], 16) == 0,
        "system_read_only": bool(os.statvfs("/usr").f_flag & os.ST_RDONLY),
        "private_devices": not Path("/dev/ttyS0").exists(),
        "private_mask": status["Umask"].strip() == "0077",
    }
    log = state / "checks.jsonl"
    first = not log.exists()
    with log.open("a") as output:
        print(json.dumps(evidence), file=output)
    if first:
        print("Error: Driver not connected", file=sys.stderr)
        return 1
    print("ups.status: OL\nups.load: 35\ninput.voltage: 230")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
