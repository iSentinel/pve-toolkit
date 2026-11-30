"""
MAC address prefix helpers.

A VF MAC address is built from a 5-octet prefix plus a 1-octet VF index:
    prefix  : 02:4a:f1:3c:8e
    VF index: 0x0f
    result  : 02:4a:f1:3c:8e:0f

The prefix first octet always has:
  - bit 1 set   (0x02) → locally administered address
  - bit 0 clear (0xFC mask) → unicast address
"""

import random
import re

from .constants import (
    MAC_LOCAL_BIT,
    MAC_LOCALLY_ADMIN_MASK,
    MAC_PREFIX_RANDOM_OCTETS,
)

# Match exactly five colon-separated hexadecimal octets.
_MAC_PREFIX_PATTERN = re.compile(r"^([0-9a-fA-F]{2}:){4}[0-9a-fA-F]{2}$")


def generate_prefix() -> str:
    """
    Generate a random locally-administered unicast MAC prefix (5 octets).

    The first octet is forced to be locally administered (bit 1 = 1)
    and unicast (bit 0 = 0).

    Returns:
        MAC prefix string, e.g. "02:4a:f1:3c:8e".
    """
    # Combine mask and local bit so the address is
    # locally administered and unicast.
    first = (random.randint(0, 255) & MAC_LOCALLY_ADMIN_MASK) | MAC_LOCAL_BIT
    # Generate the remaining random octets for the prefix.
    rest = [
        random.randint(0, 255)
        for _ in range(MAC_PREFIX_RANDOM_OCTETS)
    ]
    octets = [first] + rest
    return ":".join(f"{b:02x}" for b in octets)


def is_valid_prefix(prefix: str) -> bool:
    """
    Check whether a string is a valid 5-octet MAC prefix.

    Args:
        prefix: String to validate, e.g. "04:3f:72:d4:c2".

    Returns:
        True if the format is correct, False otherwise.
    """
    return bool(_MAC_PREFIX_PATTERN.match(prefix))


def build_vf_mac(prefix: str, vf_index: int) -> str:
    """
    Build a full 6-octet MAC address for a given VF index.

    Args:
        prefix:   5-octet prefix string, e.g. "02:4a:f1:3c:8e".
        vf_index: VF index (0–255).

    Returns:
        Full MAC address string, e.g. "02:4a:f1:3c:8e:0f".
    """
    if not 0 <= vf_index <= 255:
        raise ValueError("VF index must be between 0 and 255.")
    return f"{prefix.lower()}:{vf_index:02x}"
