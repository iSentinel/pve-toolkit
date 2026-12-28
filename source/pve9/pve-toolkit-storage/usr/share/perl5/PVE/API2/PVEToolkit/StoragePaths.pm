package PVE::API2::PVEToolkit::StoragePaths;

# Native API of the Toolkit storage types, read only:
#   GET /nodes/{node}/toolkit/storage-paths
# Storages are added and removed in Datacenter > Storage of PVE.

use strict;
use warnings;

use PVE::JSONSchema qw(get_standard_option);
use PVE::PVEToolkit::Bridge;
use PVE::PVEToolkit::StoragePaths;
use PVE::Storage;
use PVE::RPCEnvironment;

use base qw(PVE::RESTHandler);

__PACKAGE__->register_method(PVE::PVEToolkit::Bridge::limit_protected({
    name => 'pve_toolkit_storage_paths',
    path => '',
    method => 'GET',
    description => 'Toolkit storage paths or a passive comparison of node storage.',
    protected => 1,
    proxyto => 'node',
    permissions => { check => ['perm', '/nodes/{node}', ['Sys.Audit', 'Sys.Modify'], any => 1] },
    parameters => {
        additionalProperties => 0,
        properties => {
            node => get_standard_option('pve-node'),
            compare => { type => 'boolean', optional => 1, default => 0,
                description => 'Read current volume identities for comparison, without saved peer reports.' },
        },
    },
    returns => { type => 'array', items => { type => 'object', additionalProperties => 1,
        properties => {
            storage => { type => 'string' },
            type => { type => 'string' },
            portal => { type => 'string', optional => 1, description => 'Path address or session label.' },
            plugin => { type => 'string', optional => 1, enum => ['registered', 'missing'] },
            observation => { type => 'string', optional => 1, enum => ['empty', 'unknown', 'disabled'] },
            timeouts => { type => 'array', optional => 1,
                description => 'Live controller or session samples in seconds or off, without portal ordering.',
                items => { type => 'object', properties => {
                    map { $_ => { type => 'string', optional => 1 } }
                        qw(ctrl_loss_tmo fast_io_fail_tmo reconnect_delay recovery_tmo),
                } } },
            layout => { type => 'array', optional => 1, description => 'Volume layout in WWID order.',
                items => { type => 'object', properties => {
                    dm_policy => { type => 'object', optional => 1,
                        description => 'Explicit Proxmox map settings for this node, not daemon status.',
                        properties => {
                            expected => { type => 'integer', optional => 1, minimum => 1 },
                            retry => { type => 'string', optional => 1 },
                        } },
                    command_seconds => { type => 'array', optional => 1,
                        description => 'Stable SCSI command timeouts on verified DM members.',
                        items => { type => 'integer', minimum => 0 } },
                    iopolicy => { type => 'string', optional => 1, enum => ['numa', 'round-robin', 'queue-depth'] },
                    access => { type => 'object', optional => 1,
                        description => 'Observed per-volume kernel access states on the attributed paths.',
                        properties => {
                            kind => { type => 'string', enum => ['nvme', 'dm'] },
                            map { $_ => { type => 'integer', minimum => 0, maximum => 64 } }
                                qw(optimized nonoptimized standby unavailable changing unknown),
                        } },
                    address => { type => 'integer', optional => 1, description => 'NSID or LUN.' },
                    sectors => { type => 'string', optional => 1, description => 'Size in 512-byte sectors.' },
                    logical => { type => 'integer', optional => 1, description => 'Logical block bytes.' },
                    physical => { type => 'integer', optional => 1, description => 'Physical block bytes.' },
                } } },
            state => { type => 'string', optional => 1, enum => ['live', 'waiting', 'missing'] },
            error => { type => 'string', optional => 1,
                description => 'Why the last connection attempt failed.' },
            volumes => { type => 'integer', optional => 1, description => 'Number of volumes.' },
            config_digest => { type => 'string', optional => 1,
                description => 'Storage configuration revision used for a live comparison.' },
            wwid_set => { type => 'string', optional => 1,
                description => 'Target-bound fingerprint of the nonempty set of observed WWIDs.' },
            differs => { type => 'array', optional => 1, items => { type => 'string' },
                description => 'Nodes with different last published volumes. May be stale.' },
        } } },
    code => sub {
        my ($param) = @_;
        return PVE::PVEToolkit::StoragePaths::report() if !$param->{compare};
        my $rpcenv = PVE::RPCEnvironment::get();
        my $user = $rpcenv->get_user();
        require PVE::PVEToolkit::StorageComparison;
        my $audit = $rpcenv->check($user, '/', ['Sys.Audit'], 1);
        return PVE::PVEToolkit::StorageComparison::report(sub {
            my ($storeid) = @_;
            return $rpcenv->check($user, "/storage/$storeid", ['Datastore.Audit'], 1);
        }, $audit);
    },
}));

1;
