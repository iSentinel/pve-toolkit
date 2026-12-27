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
    description => 'Paths of the NVMe/RDMA and iSER storages of this node.',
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
            portal => { type => 'string', description => 'Address and port of the path.' },
            state => { type => 'string', enum => ['live', 'waiting', 'missing'] },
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
        return PVE::PVEToolkit::StoragePaths::comparison(sub {
            my ($storeid) = @_;
            return $rpcenv->check($user, "/storage/$storeid", ['Datastore.Audit'], 1);
        });
    },
}));

1;
