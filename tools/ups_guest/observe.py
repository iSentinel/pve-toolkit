"""Observe two timer invocations from outside the guest service sandbox."""

import json
import sys
import time
from contextlib import closing
from pathlib import Path


def observe() -> dict:
    """Wait for the actual collector to record both attempts."""
    from pve_toolkit_ups import ups_database, ups_timeline

    folder = Path("/var/lib/pve-toolkit-ups")
    with closing(ups_database.connect(folder / "lab.db", False)) as db:
        for _ in range(100):
            rows = ups_timeline.timeline(db)
            if len(rows) >= 3:
                break
            time.sleep(1)
    lines = (folder / "checks.jsonl").read_text().splitlines()
    checks = [json.loads(line) for line in lines]
    return {"checks": checks, "samples": len(rows),
            "serial_visible_outside": Path("/dev/ttyS0").exists(),
            "error": rows[1]["error"] if len(rows) > 1 else None,
            "restored": "communication_restored" in rows[-1]["events"],
            "reading": rows[-1]["snapshot"]}


if __name__ == "__main__":
    if sys.argv[1:] == ["--help"]:
        print(__doc__)
    elif len(sys.argv) == 1 and Path("/run-ups-lab").is_file():
        print("UPS_LAB_RESULT " + json.dumps(observe()), flush=True)
    else:
        raise SystemExit(2)
