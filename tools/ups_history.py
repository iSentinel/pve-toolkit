#!/usr/bin/env python3
"""Run the packaged ups history command from a checkout."""

if __package__:
    from .ups_runtime.ups_history import main
else:
    from ups_runtime.ups_history import main


if __name__ == "__main__":
    raise SystemExit(main())
