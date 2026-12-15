#!/usr/bin/env python3
"""Run the packaged ups inventory command from a checkout."""

if __package__:
    from .ups_runtime.ups_inventory import main
else:
    from ups_runtime.ups_inventory import main


if __name__ == "__main__":
    raise SystemExit(main())
