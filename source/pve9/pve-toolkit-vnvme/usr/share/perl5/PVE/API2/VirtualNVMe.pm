package PVE::API2::VirtualNVMe;

use strict;
use warnings;

use JSON::PP qw(encode_json);
use PVE::JSONSchema qw(get_standard_option);
use PVE::QemuConfig;
use PVE::QemuServer;
use PVE::RESTHandler;
use PVE::RPCEnvironment;
use PVE::Storage;
use PVE::PVEToolkit::Bridge;
use Time::HiRes qw(time);
use PVE::VirtualNVMe::Activation;
use PVE::VirtualNVMe::Recovery;
use PVE::VirtualNVMe::Helper qw(
    _run_helper
    _helper_version
    _verify_vm
    _run_logged
);
use PVE::VirtualNVMe::Access qw(
    _check_mutation_permissions
    _unused_volid
    _check_attach_volume_access
    _check_delete_backing_access
    _check_create_storage_access
    _check_target_storage_access
    _check_move_volume_access
    _check_local_target_space
);
use PVE::VirtualNVMe::Worker qw(
    _assert_vm_stopped
    _check_worker_identity
    _check_worker_authority
    _logged_fork_worker
    _worker
);
use PVE::VirtualNVMe::Move qw(
    _devices_for_move
    _stage_one_virtual_nvme_move
    _standard_disks_for_move
    _stage_one_standard_disk_move
    _rollback_all_disk_moves
    _finish_all_disk_moves
    _assert_offline_migration_safe
    _remote_plugin_preflight
    _native_migrate_vm
    _remote_relink
);

use base qw(PVE::RESTHandler);

my $VERSION = '0.1.0';

# Every method gets the limit that keeps a busy API worker from losing
# requests. A refused call has started nothing.
sub register_method {
    my ($class, $info) = @_;
    return $class->SUPER::register_method(
        PVE::PVEToolkit::Bridge::limit_protected($info));
}

sub _delete_detached_backing {
    my ($vmid, $slot, $expected_volid) = @_;
    die "Detach did not return a PVE unusedN backing volume\n"
        if !$slot || !$expected_volid;
    my $current = _unused_volid($vmid, $slot);
    die "Refusing to delete $slot: expected '$expected_volid', found '$current'\n"
        if $current ne $expected_volid;
    PVE::VirtualNVMe::Activation::assert_not_busy($vmid);
    _run_logged(['qm', 'set', "$vmid", '--delete', $slot]);
    return { slot => $slot, volid => $expected_volid, status => 'deleted' };
}


sub _create_unused_volume {
    my ($node, $vmid, $storage, $size_gib, $format) = @_;
    my $storecfg = PVE::Storage::config();
    PVE::Storage::storage_check_enabled($storecfg, $storage, $node);
    my $scfg = PVE::Storage::storage_config($storecfg, $storage);
    die "storage '$storage' does not support VM images\n" if !$scfg->{content}->{images};

    $format ||= PVE::Storage::storage_default_format($storecfg, $storage);
    my $size_kb = int(($size_gib * 1024 * 1024) + 0.999);
    die "disk size must be greater than zero\n" if $size_kb < 1;

    my ($volid, $slot);
    my $registered = 0;
    my $error;
    eval {
        PVE::VirtualNVMe::Activation::assert_not_busy($vmid);
        $volid = PVE::Storage::vdisk_alloc(
            $storecfg, $storage, $vmid, $format, undef, $size_kb,
        );
        PVE::QemuConfig->lock_config($vmid, sub {
            PVE::VirtualNVMe::Activation::assert_not_busy($vmid);
            my $conf = PVE::QemuConfig->load_config($vmid);
            PVE::QemuConfig->check_lock($conf);
            die "VM $vmid must be stopped before creating a Virtual NVMe disk\n"
                if PVE::QemuServer::check_running($vmid);
            $slot = PVE::QemuConfig->add_unused_volume($conf, $volid);
            PVE::QemuConfig->write_config($vmid, $conf);
            $registered = 1;
        });
    };
    $error = $@ if $@;

    if ($error) {
        if ($volid && !$registered) {
            eval { PVE::Storage::vdisk_free($storecfg, $volid); };
            my $cleanup_error = $@;
            $error .= "cleanup of newly allocated volume '$volid' failed: $cleanup_error"
                if $cleanup_error;
        }
        die $error;
    }

    return {
        slot => $slot,
        volid => $volid,
        storage => $storage,
        size_gib => 0 + $size_gib,
        format => $format,
    };
}

sub _append_option {
    my ($args, $param, $name, $cli_name) = @_;
    return if !defined($param->{$name}) || $param->{$name} eq '';
    push @$args, "--$cli_name", "$param->{$name}";
}

sub _nvme_options {
    my ($param, $include_index) = @_;
    my @args;
    _append_option(\@args, $param, 'nvme_index', 'nvme-index') if $include_index;
    for my $name (qw(serial nsid eui64 format cache aio)) {
        _append_option(\@args, $param, $name, $name);
    }
    for my $pair (
        ['logical_block_size', 'logical-block-size'],
        ['physical_block_size', 'physical-block-size'],
        ['max_ioqpairs', 'max-ioqpairs'],
        ['msix_qsize', 'msix-qsize'],
        ['use_intel_id', 'use-intel-id'],
        [qw(mdts mdts)], [qw(ocp ocp)], [qw(ms ms)], [qw(mset mset)],
        [qw(pi pi)], [qw(pil pil)], [qw(pif pif)],
    ) {
        _append_option(\@args, $param, $pair->[0], $pair->[1]);
    }
    return @args;
}

sub _common_properties {
    return (
        node => get_standard_option('pve-node'),
        vmid => get_standard_option('pve-vmid'),
    );
}

sub _option_properties {
    return (
        nvme_index => { type => 'integer', optional => 1, minimum => 0, maximum => 255 },
        serial => { type => 'string', optional => 1, minLength => 1, maxLength => 64, pattern => '^[A-Za-z0-9_.-]+$' },
        nsid => { type => 'integer', optional => 1, minimum => 1, maximum => 4294967295 },
        eui64 => { type => 'string', optional => 1, pattern => '[0-9A-Fa-f]{16}' },
        logical_block_size => { type => 'integer', optional => 1, enum => [512, 4096] },
        physical_block_size => { type => 'integer', optional => 1, enum => [512, 4096] },
        max_ioqpairs => { type => 'integer', optional => 1, minimum => 1, maximum => 4294967295 },
        msix_qsize => { type => 'integer', optional => 1, minimum => 1, maximum => 65535 },
        mdts => { type => 'integer', optional => 1, minimum => 0, maximum => 255 },
        use_intel_id => { type => 'boolean', optional => 1 },
        ocp => { type => 'boolean', optional => 1 },
        ms => { type => 'integer', optional => 1, minimum => 0 },
        mset => { type => 'integer', optional => 1, minimum => 0, maximum => 1 },
        pi => { type => 'integer', optional => 1, minimum => 0, maximum => 3 },
        pil => { type => 'integer', optional => 1, minimum => 0, maximum => 1 },
        pif => { type => 'integer', optional => 1, enum => [0, 2] },
        format => { type => 'string', optional => 1, enum => ['raw', 'qcow2', 'vmdk'] },
        cache => { type => 'string', optional => 1, enum => ['none', 'writeback', 'writethrough', 'directsync', 'unsafe'] },
        aio => { type => 'string', optional => 1, enum => ['threads', 'native', 'io_uring'] },
    );
}

sub _object_return {
    return { type => 'object', additionalProperties => 1 };
}

__PACKAGE__->register_method({
    name => 'index',
    path => '',
    method => 'GET',
    protected => 1,
    proxyto => 'node',
    permissions => { user => 'all' },
    description => 'Return Virtual NVMe plugin metadata.',
    parameters => {
        additionalProperties => 0,
        properties => { node => get_standard_option('pve-node') },
    },
    returns => _object_return(),
    code => sub {
        return {
            name => 'pve-toolkit-vnvme',
            version => $VERSION,
            api_version => $VERSION,
            engine_version => _helper_version(),
            protocol => $PVE::VirtualNVMe::Move::PROTOCOL,
            scope => 'vm-virtual-nvme-only',
            mutation_allowed => JSON::PP::false,
            storage_volume_allocation => 0,
            storage_configuration_mutation => 0,
            storage_delete => 0,
            detach_delete_opt_in => 0,
            storage_resize => 0,
            storage_move => 0,
            node_migration_offline => 0,
            live_migration => 0,
            storage_runtime_activation => 0,
            diagnostic_history => 0,
            diagnostic_archive => 0,
        };
    },
});

# Retain explicit refusal for stale clients. No retained file or worker access.
for my $entry (['log', 'log', 'GET'], ['bundle_last', 'bundle-last', 'GET'],
    ['bundle_download', 'bundle-download', 'GET'], ['bundle', 'bundle', 'POST']) {
    my ($name, $path, $method) = @$entry;
    __PACKAGE__->register_method({
        name => "virtual_nvme_$name", path => $path, method => $method,
        protected => 1, proxyto => 'node',
        permissions => { check => ['perm', '/vms/{vmid}', ['VM.Audit']] },
        description => 'Retired diagnostic route. Retained data is not exported.',
        parameters => { additionalProperties => 0, properties => {
            _common_properties(),
            ($path eq 'log' ? (lines => { type => 'integer', optional => 1,
                minimum => 1, maximum => 1000 }) : ()),
            ($path eq 'bundle-download' ? (filename => { type => 'string',
                optional => 1, maxLength => 255 }) : ()),
        } },
        returns => _object_return(),
        code => sub { die "Virtual NVMe diagnostic history and archive HOLD\n"; },
    });
}

__PACKAGE__->register_method({
    name => 'virtual_nvme_recovery_status', path => 'recovery-status', method => 'GET',
    protected => 1, proxyto => 'node',
    permissions => { check => ['perm', '/vms/{vmid}', ['VM.Audit']] },
    description => 'Read-only persistent operation marker inspection. Never clears markers.',
    parameters => { additionalProperties => 0, properties => { _common_properties() } },
    returns => _object_return(),
    code => sub {
        my ($param) = @_;
        # One review supplies the record and its outcome, so they always match.
        my $review = PVE::VirtualNVMe::Recovery::review($param->{vmid}, \&_verify_vm);
        my $report = $review->{record};
        my $status = eval {
            PVE::QemuConfig->load_config($report->{vmid});
            PVE::QemuServer::check_running($report->{vmid}) ? 'running' : 'stopped';
        };
        $report->{vm_status} = $status || 'unknown';
        $report->{sampled_at} = time();
        if (!$status) {
            $report->{blocked} = JSON::PP::true;
            $report->{reason} = 'VM state unavailable. Refresh status and inspect the node task log.';
        }
        # VM.Audit is not authority to disclose another actor's task or host paths.
        my %safe = map { $_ => $report->{$_} } qw(vmid state blocked read_only
            can_clear transfer_allowed vm_status sampled_at record_sha256);
        $safe{outcome} = $review->{outcome};
        $safe{reason} = $report->{blocked}
            ? 'Recovery observation held or unavailable. Review native tasks with appropriate permissions.'
            : 'No persistent operation marker observed. Transfer and release remain held.';
        return {ok => JSON::PP::true, data => \%safe};
    },
});

__PACKAGE__->register_method({
    name => 'virtual_nvme_recovery_clear',
    path => 'recovery-clear',
    method => 'POST',
    protected => 1,
    proxyto => 'node',
    permissions => { check => ['perm', '/vms/{vmid}', ['VM.Config.Disk']] },
    description => 'Release the record of an interrupted operation after checking the VM.',
    parameters => {
        additionalProperties => 0,
        properties => {
            _common_properties(),
            record_sha256 => { type => 'string', pattern => '[a-f0-9]{64}' },
            confirmed => { type => 'boolean' },
        },
    },
    returns => { type => 'string' },
    code => sub {
        my ($param) = @_;
        PVE::VirtualNVMe::Activation::assert_mutation_admitted();
        die "Confirm the release of the operation record\n" if !$param->{confirmed};
        my $rpcenv = PVE::RPCEnvironment::get();
        my $authuser = $rpcenv->get_user();
        my ($node, $vmid) = @{$param}{qw(node vmid)};
        _check_mutation_permissions($rpcenv, $authuser, $vmid);
        return $rpcenv->fork_worker('vnvmerelease', $vmid, $authuser, sub {
            my ($upid) = @_;
            _check_worker_identity($upid, $node, 'vnvmerelease', $vmid, $authuser);
            _check_worker_authority($rpcenv, $node, $vmid, $authuser, 'release', {});
            my $outcome = PVE::VirtualNVMe::Recovery::release(
                $vmid, $param->{record_sha256}, \&_verify_vm, $upid,
            );
            print "Released the operation record of VM $vmid. Result of the check: $outcome\n";
            print "Run 'qm disk rescan --vmid $vmid' to list volumes left by the operation.\n";
        });
    },
});

for my $entry (
    ['layout', 'layout'],
    ['candidates', 'candidates'],
    ['preflight', 'preflight'],
    ['verify', 'verify'],
    ['repair-preview', 'repair'],
) {
    my ($path, $command) = @$entry;
    __PACKAGE__->register_method({
        name => "virtual_nvme_$path",
        path => $path,
        method => 'GET',
        protected => 1,
        proxyto => 'node',
        permissions => { check => ['perm', '/vms/{vmid}', ['VM.Audit']] },
        description => "Virtual NVMe $path operation.",
        parameters => {
            additionalProperties => 0,
            properties => { _common_properties() },
        },
        returns => _object_return(),
        code => sub {
            my ($param) = @_;
            my @args = ($command, '--vmid', $param->{vmid});
            my $result = _run_helper(@args);
            if ($path eq 'layout') {
                $result->{data}->{operation_recovery} = PVE::VirtualNVMe::Activation::operation_report($param->{vmid});
            }
            return $result;
        },
    });
}

__PACKAGE__->register_method({
    name => 'virtual_nvme_create_unused',
    path => 'create-unused',
    method => 'POST',
    protected => 1,
    proxyto => 'node',
    permissions => { check => ['perm', '/vms/{vmid}', ['VM.Config.Disk']] },
    description => 'Create a PVE VM image, register it as unusedN, and optionally attach it as QEMU NVMe.',
    parameters => {
        additionalProperties => 0,
        properties => {
            _common_properties(),
            storage => get_standard_option('pve-storage-id'),
            size_gib => { type => 'number', minimum => 0.001, maximum => 131072 },
            attach => { type => 'boolean', optional => 1, default => 1 },
            _option_properties(),
        },
    },
    returns => { type => 'string' },
    code => sub {
        my ($param) = @_;
        PVE::VirtualNVMe::Activation::assert_mutation_admitted();
        my $rpcenv = PVE::RPCEnvironment::get();
        my $authuser = $rpcenv->get_user();
        $rpcenv->check($authuser, "/vms/$param->{vmid}", ['VM.Config.Disk']);
        _check_create_storage_access(
            $rpcenv, $authuser, $param->{node}, $param->{storage},
        );
        if ($param->{attach}) {
            $rpcenv->check(
                $authuser, "/vms/$param->{vmid}", ['VM.Config.Options'],
            );
        }

        my $vmid = $param->{vmid};
        my $code = sub {
            _assert_vm_stopped($vmid, 'creating a Virtual NVMe disk');
            my $preflight = _run_helper('preflight', '--vmid', $vmid);
            die "Virtual NVMe preflight failed; VM must be stopped and unlocked\n"
                if $preflight->{status} eq 'error';

            my $created = _create_unused_volume(
                $param->{node}, $vmid, $param->{storage},
                $param->{size_gib}, $param->{format},
            );
            print "created $created->{volid} as $created->{slot}\n";

            my $result = {
                status => 'ok',
                action => 'create-unused',
                vmid => "$vmid",
                message => "Created $created->{volid} as $created->{slot}",
                data => $created,
                engine_version => $VERSION,
            };

            if ($param->{attach}) {
                PVE::VirtualNVMe::Activation::activate_volids([$created->{volid}]);
                my @args = (
                    'attach', '--vmid', $vmid, '--slot', $created->{slot},
                );
                my %attach_param = %$param;
                $attach_param{format} = $created->{format};
                push @args, _nvme_options(\%attach_param, 1);
                my $attached = eval { _run_helper(@args) };
                if (my $attach_error = $@) {
                    print encode_json($result) . "\n";
                    die "Volume was created as $created->{slot}; current mapping requires verification: $attach_error";
                }
                $result->{action} = 'create-and-attach';
                $result->{message} =
                    "Created $created->{volid} as $created->{slot} and attached it as Virtual NVMe";
                $result->{data}->{attach_result} = $attached;
            }

            print encode_json($result) . "\n";
        };
        return _logged_fork_worker(
            $rpcenv, 'vnvmecreate', $vmid, $authuser, 'create-unused', $code,
            { storage => $param->{storage}, size_gib => 0 + $param->{size_gib}, attach => $param->{attach} ? 1 : 0 },
        );
    },
});

__PACKAGE__->register_method({
    name => 'virtual_nvme_attach',
    path => 'attach',
    method => 'POST',
    protected => 1,
    proxyto => 'node',
    permissions => { check => ['perm', '/vms/{vmid}', ['VM.Config.Options']] },
    description => 'Attach an existing unusedN volume as a QEMU NVMe device.',
    parameters => {
        additionalProperties => 0,
        properties => {
            _common_properties(),
            slot => { type => 'string', pattern => 'unused[0-9]+', maxLength => 16 },
            _option_properties(),
        },
    },
    returns => { type => 'string' },
    code => sub {
        my ($param) = @_;
        PVE::VirtualNVMe::Activation::assert_mutation_admitted();
        my $rpcenv = PVE::RPCEnvironment::get();
        my $authuser = $rpcenv->get_user();
        _check_mutation_permissions($rpcenv, $authuser, $param->{vmid});
        my $volid = _check_attach_volume_access(
            $rpcenv, $authuser, $param->{vmid}, $param->{slot},
        );
        my @args = ('attach', '--vmid', $param->{vmid}, '--slot', $param->{slot});
        push @args, _nvme_options($param, 1);
        my $vmid = $param->{vmid};
        my $code = sub {
            _assert_vm_stopped($vmid, 'attaching a Virtual NVMe disk');
            my $current = _check_attach_volume_access($rpcenv, $authuser, $vmid, $param->{slot});
            die "Virtual NVMe backing changed before attach\n" if $current ne $volid;
            PVE::VirtualNVMe::Activation::activate_volids([$volid]);
            my $result = _run_helper(@args);
            print encode_json($result) . "\n";
        };
        return _logged_fork_worker(
            $rpcenv, 'vnvmeattach', $vmid, $authuser, 'attach', $code,
            { slot => $param->{slot} },
        );
    },
});

__PACKAGE__->register_method({
    name => 'virtual_nvme_detach',
    path => 'detach',
    method => 'POST',
    protected => 1,
    proxyto => 'node',
    permissions => { check => ['perm', '/vms/{vmid}', ['VM.Config.Options']] },
    description => 'Detach a QEMU NVMe device; optionally delete its PVE backing volume.',
    parameters => {
        additionalProperties => 0,
        properties => {
            _common_properties(),
            index => { type => 'integer', minimum => 0, maximum => 255 },
            delete_backing => { type => 'boolean', optional => 1, default => 0 },
            slot => { type => 'string', optional => 1, pattern => 'unused[0-9]+', maxLength => 16 },
        },
    },
    returns => { type => 'string' },
    code => sub {
        my ($param) = @_;
        PVE::VirtualNVMe::Activation::assert_mutation_admitted();
        my $rpcenv = PVE::RPCEnvironment::get();
        my $authuser = $rpcenv->get_user();
        _check_mutation_permissions($rpcenv, $authuser, $param->{vmid});
        my $expected_volid;
        if ($param->{delete_backing}) {
            die "Delete backing disk requires a linked unusedN slot\n" if !$param->{slot};
            $expected_volid = _check_delete_backing_access(
                $rpcenv, $authuser, $param->{vmid}, $param->{slot},
            );
        }

        my $vmid = $param->{vmid};
        my $code = sub {
            _assert_vm_stopped($vmid, 'detaching a Virtual NVMe disk');
            if ($param->{delete_backing}) {
                my $current = _check_delete_backing_access($rpcenv, $authuser, $vmid, $param->{slot});
                die "Virtual NVMe backing changed before detach\n" if $current ne $expected_volid;
            }
            my $result = _run_helper(
                'detach', '--vmid', $vmid, '--index', $param->{index},
            );
            if ($param->{delete_backing}) {
                my $data = $result->{data} // {};
                my $slot = $data->{slot} // '';
                my $volid = $data->{volid} // '';
                die "Detach returned unexpected backing slot '$slot'\n"
                    if $slot ne $param->{slot};
                die "Detach returned unexpected backing volume '$volid'\n"
                    if $volid ne $expected_volid;
                my $deleted = eval {
                    _delete_detached_backing($vmid, $slot, $expected_volid);
                };
                if (my $error = $@) {
                    die "Virtual NVMe was detached; backing volume state requires verification: $error";
                }
                $result->{data}->{backing_deleted} = 1;
                $result->{data}->{delete_result} = $deleted;
                $result->{message} = 'Virtual NVMe detached and backing disk deleted';
            }
            print encode_json($result) . "\n";
        };
        return _logged_fork_worker(
            $rpcenv, 'vnvmedetach', $vmid, $authuser, 'detach', $code,
            { index => 0 + $param->{index}, delete_backing => $param->{delete_backing} ? 1 : 0 },
        );
    },
});

__PACKAGE__->register_method({
    name => 'virtual_nvme_set_params',
    path => 'set-params',
    method => 'POST',
    protected => 1,
    proxyto => 'node',
    permissions => { check => ['perm', '/vms/{vmid}', ['VM.Config.Options']] },
    description => 'Change whitelisted QEMU NVMe controller and namespace parameters.',
    parameters => {
        additionalProperties => 0,
        properties => {
            _common_properties(),
            index => { type => 'integer', minimum => 0, maximum => 255 },
            _option_properties(),
        },
    },
    returns => { type => 'string' },
    code => sub {
        my ($param) = @_;
        PVE::VirtualNVMe::Activation::assert_mutation_admitted();
        my $rpcenv = PVE::RPCEnvironment::get();
        my $authuser = $rpcenv->get_user();
        _check_mutation_permissions($rpcenv, $authuser, $param->{vmid});
        my @args = ('set-params', '--vmid', $param->{vmid}, '--index', $param->{index});
        push @args, _nvme_options($param, 0);
        return _worker('vnvmeparams', $param->{vmid}, \@args);
    },
});

__PACKAGE__->register_method({
    name => 'virtual_nvme_activate',
    path => 'activate',
    method => 'POST',
    protected => 1,
    proxyto => 'node',
    permissions => { check => ['perm', '/vms/{vmid}', ['VM.Config.Disk']] },
    description => 'Activate backing volumes used by this VM virtual NVMe devices.',
    parameters => {
        additionalProperties => 0,
        properties => { _common_properties() },
    },
    returns => { type => 'string' },
    code => sub {
        my ($param) = @_;
        PVE::VirtualNVMe::Activation::assert_mutation_admitted();
        my $rpcenv = PVE::RPCEnvironment::get();
        my $authuser = $rpcenv->get_user();
        my $vmid = $param->{vmid};
        my $volids = PVE::VirtualNVMe::Activation::managed_volids($vmid);
        my $storecfg = PVE::Storage::config();
        for my $volid (@$volids) {
            PVE::Storage::check_volume_access(
                $rpcenv, $authuser, $storecfg, $vmid, $volid, 'images',
            );
        }
        my $code = sub {
            my $current = PVE::VirtualNVMe::Activation::managed_volids($vmid);
            die "Virtual NVMe backing inventory changed before activation\n"
                if join("\0", sort @$current) ne join("\0", sort @$volids);
            my $freshcfg = PVE::Storage::config();
            for my $volid (@$current) {
                PVE::Storage::check_volume_access($rpcenv, $authuser, $freshcfg, $vmid, $volid, 'images');
            }
            my $result = PVE::VirtualNVMe::Activation::activate_volids($current);
            print encode_json({
                status => 'ok', action => 'activate', vmid => "$vmid",
                message => "Activated $result->{activated} Virtual NVMe backing volume(s)",
                data => $result, engine_version => $VERSION,
            }) . "\n";
        };
        return _logged_fork_worker(
            $rpcenv, 'vnvmeactivate', $vmid, $authuser, 'activate', $code, {},
        );
    },
});

__PACKAGE__->register_method({
    name => 'virtual_nvme_repair',
    path => 'repair',
    method => 'POST',
    protected => 1,
    proxyto => 'node',
    permissions => { check => ['perm', '/vms/{vmid}', ['VM.Config.Options']] },
    description => 'Apply storage-neutral repair of legacy/incomplete virtual NVMe args.',
    parameters => {
        additionalProperties => 0,
        properties => { _common_properties() },
    },
    returns => { type => 'string' },
    code => sub {
        my ($param) = @_;
        PVE::VirtualNVMe::Activation::assert_mutation_admitted();
        my $rpcenv = PVE::RPCEnvironment::get();
        my $authuser = $rpcenv->get_user();
        _check_mutation_permissions($rpcenv, $authuser, $param->{vmid});
        my $vmid = $param->{vmid};
        my $code = sub {
            _assert_vm_stopped($vmid, 'repairing Virtual NVMe configuration');
            my $result = _run_helper('repair', '--vmid', $vmid, '--apply');
            my $activation = PVE::VirtualNVMe::Activation::activate_vm($vmid);
            $result->{data}->{activation} = $activation;
            print encode_json($result) . "\n";
        };
        return _logged_fork_worker(
            $rpcenv, 'vnvmerepair', $vmid, $authuser, 'repair', $code, {},
        );
    },
});



__PACKAGE__->register_method({
    name => 'virtual_nvme_move_storage',
    path => 'move-storage',
    method => 'POST',
    protected => 1,
    proxyto => 'node',
    permissions => { check => ['perm', '/vms/{vmid}', ['VM.Config.Disk']] },
    description => 'Move Virtual NVMe and optionally all standard VM disks to another PVE storage on the same node.',
    parameters => {
        additionalProperties => 0,
        properties => {
            _common_properties(),
            target_storage => get_standard_option('pve-storage-id'),
            index => { type => 'integer', optional => 1, minimum => 0, maximum => 255 },
            include_standard => {
                type => 'boolean', optional => 1, default => 0,
                description => 'Also move all standard attached VM disks (excluding CD-ROM/ISO).',
            },
        },
    },
    returns => { type => 'string' },
    code => sub {
        my ($param) = @_;
        my $rpcenv = PVE::RPCEnvironment::get();
        my $authuser = $rpcenv->get_user();
        _check_mutation_permissions($rpcenv, $authuser, $param->{vmid});
        PVE::VirtualNVMe::Activation::assert_transfer_admitted();
        _check_target_storage_access(
            $rpcenv, $authuser, $param->{node}, $param->{target_storage},
        );

        my $include_standard = $param->{include_standard} ? 1 : 0;
        my $allow_empty_nvme = $include_standard && !defined($param->{index});
        my $devices = _devices_for_move(
            $param->{vmid}, $param->{index}, 1, $allow_empty_nvme,
        );
        my $standard = $include_standard
            ? _standard_disks_for_move($param->{vmid})
            : [];
        die "No movable VM disks found on VM $param->{vmid}\n"
            if !@$devices && !@$standard;

        _check_move_volume_access($rpcenv, $authuser, $param->{vmid}, $_->{volid})
            for (@$devices, @$standard);
        my $vmid = $param->{vmid};
        my $code = sub {
            _assert_vm_stopped($vmid, 'moving VM disks');
            my $preflight = _run_helper('preflight', '--vmid', "$vmid");
            die "Whole-VM storage move requires a stopped, unlocked VM\n"
                if $preflight->{status} eq 'error';
            my @capacity = (@$devices, @$standard);
            _check_local_target_space($param->{target_storage}, \@capacity);

            my (@nvme_results, @standard_results);
            my $stage_error = '';
            eval {
                push @nvme_results, _stage_one_virtual_nvme_move(
                    $vmid, $_, $param->{target_storage},
                ) for @$devices;
                push @standard_results, _stage_one_standard_disk_move(
                    $vmid, $_, $param->{target_storage},
                ) for @$standard;
            };
            $stage_error = $@ if $@;
            if ($stage_error) {
                my $rollback = _rollback_all_disk_moves(
                    $vmid, \@nvme_results, \@standard_results,
                );
                die "Storage move staging failed: $stage_error"
                    . "Rollback to preserved source volumes: "
                    . ($rollback->{status} // 'error') . "\n";
            }

            my $moved = scalar(grep { !$_->{skipped} } (@nvme_results, @standard_results));
            die "No VM disks need moving to '$param->{target_storage}'\n" if !$moved;
            my $commit = _finish_all_disk_moves(
                $vmid, \@nvme_results, \@standard_results,
            );
            print encode_json({
                status => 'ok', action => 'move-storage', vmid => "$vmid",
                message => "Moved $moved VM disk(s) to $param->{target_storage}",
                data => {
                    target_storage => $param->{target_storage},
                    include_standard => $include_standard,
                    %$commit,
                },
                engine_version => $VERSION,
            }) . "\n";
        };
        return _logged_fork_worker(
            $rpcenv, 'vnvmmove', $vmid, $authuser, 'move-storage', $code,
            { target_storage => $param->{target_storage}, include_standard => $include_standard, index => (defined($param->{index}) ? 0 + $param->{index} : '') },
        );
    },
});

__PACKAGE__->register_method({
    name => 'virtual_nvme_migrate_node',
    path => 'migrate-node',
    method => 'POST',
    protected => 1,
    proxyto => 'node',
    permissions => { check => ['perm', '/vms/{vmid}', ['VM.Migrate']] },
    description => 'Offline-migrate a VM to another PVE cluster node and relink its Virtual NVMe backing paths.',
    parameters => {
        additionalProperties => 0,
        properties => {
            _common_properties(),
            target_node => get_standard_option('pve-node'),
            target_storage => get_standard_option('pve-storage-id', { optional => 1 }),
        },
    },
    returns => { type => 'string' },
    code => sub {
        my ($param) = @_;
        die "Source and target node must differ\n" if $param->{node} eq $param->{target_node};
        my $rpcenv = PVE::RPCEnvironment::get();
        my $authuser = $rpcenv->get_user();
        $rpcenv->check($authuser, "/vms/$param->{vmid}", ['VM.Migrate']);
        _check_mutation_permissions($rpcenv, $authuser, $param->{vmid});
        PVE::VirtualNVMe::Activation::assert_transfer_admitted();
        if ($param->{target_storage}) {
            _check_target_storage_access(
                $rpcenv, $authuser, $param->{target_node}, $param->{target_storage},
            );
        }
        my $devices = _devices_for_move($param->{vmid}, undef, 0);
        _check_move_volume_access($rpcenv, $authuser, $param->{vmid}, $_->{volid})
            for @$devices;
        my $vmid = $param->{vmid};
        my $code = sub {
            _assert_vm_stopped($vmid, 'migrating the VM');
            my $preflight = _run_helper('preflight', '--vmid', "$vmid");
            die "Virtual NVMe node migration is offline-only; stop and unlock VM $vmid first\n"
                if $preflight->{status} eq 'error';
            _assert_offline_migration_safe($vmid, $param->{target_node});
            my $protocol = _remote_plugin_preflight($param->{target_node});
            print "Virtual NVMe protocol of both nodes: $protocol\n";
            _native_migrate_vm($vmid, $param->{target_node}, $param->{target_storage});
            print "Native PVE migration completed; relinking Virtual NVMe on $param->{target_node}\n";
            my $post = eval {
                _remote_relink($param->{target_node}, $vmid, $devices);
            };
            if (my $error = $@) {
                die "VM migration completed, but destination Virtual NVMe relink failed. "
                    . "Leave VM stopped and run Activate backing/Repair on '$param->{target_node}': $error";
            }
            print encode_json({
                status => 'ok', action => 'migrate-node', vmid => "$vmid",
                message => "Migrated VM $vmid to $param->{target_node} and relinked Virtual NVMe",
                data => {
                    target_node => $param->{target_node},
                    target_storage => ($param->{target_storage} // ''),
                    destination => $post,
                },
                engine_version => $VERSION,
            }) . "\n";
        };
        return _logged_fork_worker(
            $rpcenv, 'vnvmmigrate', $vmid, $authuser, 'migrate-node', $code,
            { target_node => $param->{target_node}, target_storage => ($param->{target_storage} // '') },
        );
    },
});

# Core registers this class below /nodes/<node>/toolkit/virtual-nvme.

1;
