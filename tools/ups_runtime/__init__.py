"""Expose the optional UPS sources to tools without installation."""

from pathlib import Path

_PACKAGE = (Path(__file__).resolve().parents[2] / "addons/ups/pve-toolkit-ups"
            / "usr/lib/python3/dist-packages/pve_toolkit_ups")
__path__ = [str(_PACKAGE)]
