#!/usr/bin/env python3
"""Run the packaged ups observation command from a checkout."""

if __package__:
    from .ups_runtime.ups_observation import main
else:
    from ups_runtime.ups_observation import main


if __name__ == "__main__":
    raise SystemExit(main())
