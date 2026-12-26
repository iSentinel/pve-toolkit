"""Virtual NVMe management engine for Proxmox VE."""

__version__ = "0.1.0"

# Compatibility number checked before a VM moves to another node. Raise it only
# when nodes with the old and the new number cannot work together, for example
# after a change of the VM arguments or of the commands that nodes run on each
# other. It does not depend on the package version.
PROTOCOL = 1
