package PVE::API2::PVEToolkit::SRIOV;

# Native API for the SR-IOV module: /nodes/{node}/toolkit/sriov/...
#
# Every entry below becomes one native API method. The native API checks
# the user, the privileges and the target node, then passes the request to
# the local pve-toolkit-sriovd service through a root-only Unix socket.
# The service keeps its own plan/confirm/apply rules unchanged.
#
# Access levels (see PVE::PVEToolkit::Bridge):
#   node-read  - Sys.Audit or Sys.Modify on /nodes/{node}
#   node-write - Sys.Modify on /nodes/{node}
#   vm-audit   - node-read and VM.Audit on /vms/{vmid}
#   vm-read    - node-read and VM.Audit or VM.Config.HWType on /vms/{vmid}
#   vm-write   - node-write and VM.Config.HWType on /vms/{vmid}

use strict;
use warnings;

use PVE::PVEToolkit::Bridge;

use base qw(PVE::RESTHandler);

our $SOCKET = '/run/pve-toolkit-sriovd/api.sock';

# Reusable parameter definitions.
my $PCI = { type => 'string', description => 'PCI address of the adapter.',
    pattern => '(?:[0-9a-fA-F]{4}:)?[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]' };
my $TOKEN = { type => 'string', optional => 1, maxLength => 512,
    description => 'One-time confirmation token returned by the plan step.' };
my $FLAG = { type => 'boolean', optional => 1 };

my %ADAPTER_FORM = (
    pci => $PCI,
    vf_count => { type => 'integer', minimum => 0, maximum => 4096,
        description => 'Number of runtime virtual functions.' },
    mac_prefix => { type => 'string', optional => 1, maxLength => 32 },
    reset_vfs => $FLAG,
    firmware_enabled => $FLAG,
    firmware_num_vfs => { type => 'integer', optional => 1, minimum => 0, maximum => 4096 },
    confirm_token => $TOKEN,
);

my %VM_FORM = (
    pf_pci => $PCI,
    vf_pcis => { type => 'string', optional => 1, maxLength => 8192,
        description => 'Comma separated PCI addresses of the selected VFs.' },
    confirm_token => $TOKEN,
);

# Small helper that keeps the table below short and readable.
sub _route {
    my ($method, $path, $access, $description, %extra) = @_;
    (my $name = "sriov_${method}_$path") =~ s/[^a-z0-9]+/_/gi;
    return { name => lc($name), method => $method, path => $path,
        access => $access, description => $description, %extra };
}

my @ROUTES = (
    _route('GET', 'health', 'node-read', 'Service liveness.'),
    _route('GET', 'status', 'node-read', 'SR-IOV summary for this node.'),
    _route('GET', 'attention', 'node-read', 'Short report of SR-IOV problems.'),
    _route('GET', 'recovery/status', 'node-read', 'Manual recovery state.'),
    _route('GET', 'cluster', 'node-read', 'Cluster nodes seen by the service.'),
    _route('GET', 'backups', 'node-read', 'Configuration snapshots.'),
    _route('GET', 'backups/readiness', 'node-read', 'Snapshot restore readiness.'),
    # PVE cannot mix a "{value}" part with fixed names (readiness, restore)
    # at the same level, so the native path puts the id last. The service
    # keeps its own path.
    _route('GET', 'backups/readiness/{backup_id}', 'node-read',
        'Restore readiness for one snapshot.',
        service_path => 'backups/{backup_id}/readiness',
        params => { backup_id => { type => 'string', pattern => '[A-Za-z0-9._-]{1,128}' } }),
    _route('GET', 'preflight', 'node-read', 'Host prerequisites.'),
    _route('GET', 'preflight/readiness', 'node-read', 'Host prerequisites and allowed actions.'),
    _route('GET', 'boot', 'node-read', 'Kernel command line and IOMMU state.'),
    _route('GET', 'adapters', 'node-read', 'SR-IOV capable adapters.'),
    _route('GET', 'adapters/{pci}', 'node-read', 'One adapter.', params => { pci => $PCI }),
    _route('GET', 'adapters/{pci}/readiness', 'node-read',
        'One adapter and allowed actions.', params => { pci => $PCI }),
    _route('GET', 'cards', 'node-read', 'Physical cards.'),
    _route('GET', 'cards/{card}/diagnostics', 'node-read', 'Read-only card diagnostics.',
        params => { card => { type => 'string', pattern => '[A-Za-z0-9._:-]{1,128}' } }),
    _route('GET', 'vf-usage', 'node-read', 'Virtual function owners.'),
    _route('GET', 'firmware/tool', 'node-read', 'Firmware tool information.'),
    _route('GET', 'jobs', 'node-read', 'Recent change jobs.'),
    _route('GET', 'jobs/{job}', 'node-read', 'One change job.',
        params => { job => { type => 'string', pattern => '[a-f0-9]{32}' } }),
    _route('GET', 'health-check', 'node-read', 'Read-only health checks.'),
    _route('GET', 'restore/readiness', 'node-read', 'Persisted VF restore readiness.'),
    _route('GET', 'vms/{vmid}/sriov', 'vm-read', 'Selectable VFs for one VM.'),
    _route('POST', 'adapters/{pci}/plan', 'node-write', 'Plan an adapter change.',
        params => \%ADAPTER_FORM),
    _route('POST', 'adapters/{pci}/apply', 'node-write', 'Apply a confirmed adapter plan.',
        params => \%ADAPTER_FORM),
    _route('POST', 'boot/plan', 'node-write', 'Plan a kernel command line change.',
        params => { cmdline => { type => 'string', optional => 1, maxLength => 4096 } }),
    _route('POST', 'boot/apply', 'node-write', 'Apply a confirmed boot plan.',
        params => { cmdline => { type => 'string', optional => 1, maxLength => 4096 },
            confirm_token => $TOKEN }),
    _route('POST', 'firmware/install-mlxup', 'node-write', 'Install the firmware update tool.'),
    _route('POST', 'firmware/update/plan', 'node-write', 'Plan a firmware update.'),
    _route('POST', 'firmware/update/apply', 'node-write', 'Apply a confirmed firmware update.',
        params => { confirm_token => $TOKEN }),
    _route('POST', 'preflight/packages', 'node-write', 'Install missing packages.',
        lists => ['packages'],
        params => { packages => { type => 'string', maxLength => 4096,
            pattern => '[a-z0-9][a-z0-9+.,\s-]*',
            description => 'Comma separated Debian package names.' } }),
    _route('POST', 'preflight/apply', 'node-write', 'Apply safe host repairs.',
        params => { map { $_ => $FLAG }
            qw(packages iommu modules boot_cleanup runtime_restore) }),
    _route('POST', 'preflight/repair/plan', 'node-write', 'Plan host repairs.'),
    _route('POST', 'preflight/repair/apply', 'node-write', 'Apply confirmed host repairs.',
        params => { confirm_token => $TOKEN }),
    _route('POST', 'restore/plan', 'node-write', 'Plan persisted VF restore.'),
    _route('POST', 'restore/apply', 'node-write', 'Apply a confirmed VF restore.',
        params => { confirm_token => $TOKEN }),
    _route('POST', 'backups/restore/plan', 'node-write', 'Plan a snapshot restore.',
        params => { backup_id => { type => 'string', pattern => '[A-Za-z0-9._-]{1,128}' } }),
    _route('POST', 'backups/restore/apply', 'node-write', 'Apply a confirmed snapshot restore.',
        params => { backup_id => { type => 'string', pattern => '[A-Za-z0-9._-]{1,128}' },
            confirm_token => $TOKEN }),
    _route('POST', 'vms/{vmid}/sriov/plan', 'vm-write', 'Plan VF assignment for one VM.',
        lists => ['vf_pcis'], params => \%VM_FORM),
    _route('POST', 'vms/{vmid}/sriov/apply', 'vm-write', 'Apply confirmed VF assignment.',
        lists => ['vf_pcis'], params => \%VM_FORM),
);

# Route table, exposed for offline consistency tests.
sub routes { return \@ROUTES; }

PVE::PVEToolkit::Bridge::register_routes(__PACKAGE__, $SOCKET, \@ROUTES);

1;
