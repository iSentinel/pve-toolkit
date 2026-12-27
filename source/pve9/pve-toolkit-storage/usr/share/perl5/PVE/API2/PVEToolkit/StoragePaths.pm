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
        properties => { node => get_standard_option('pve-node') },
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
            differs => { type => 'array', optional => 1, items => { type => 'string' },
                description => 'Nodes that see other volumes behind this storage.' },
        } } },
    code => sub { return PVE::PVEToolkit::StoragePaths::report(); },
}));

1;
