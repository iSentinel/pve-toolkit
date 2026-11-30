# Storage package dependency contract

The Storage package provides native UI inventory and read-only diagnostics. Direct dependencies are `python3`, `pve-manager` (>= 9.3, < 10.0) and `pve-toolkit-core`. Its runtime descriptor requires Python and `pvesh`; no third-party Python modules are declared. RDMA inventory uses sysfs. Native transport and storage services remain PVE-owned. A future transport extension must justify any additional dependencies and be qualified separately.

This is source metadata, not an APT simulation or proof of the minimal whole-system dependency closure. Do not remove shared host transport packages automatically. Installation and lifecycle remain held.
