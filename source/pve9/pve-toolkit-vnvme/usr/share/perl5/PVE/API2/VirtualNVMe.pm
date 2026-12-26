package PVE::API2::VirtualNVMe;

use strict;
use warnings;

use JSON::PP qw(decode_json encode_json);
use PVE::JSONSchema qw(get_standard_option);
use PVE::Cluster;
use PVE::AccessControl;
use PVE::INotify;
use PVE::ProcFSTools;
use PVE::Tools;
use PVE::QemuConfig;
use PVE::QemuServer;
use PVE::QemuServer::Drive;
use PVE::RESTHandler;
use PVE::SSHInfo;
use PVE::RPCEnvironment;
use PVE::Storage;
use PVE::PVEToolkit::Bridge;
use PVE::VirtualNVMe::Capture qw(capture_command);
use PVE::VirtualNVMe::Activation;
use PVE::VirtualNVMe::Recovery;
use PVE::VirtualNVMe::Log qw(log_event);
use Time::HiRes qw(time);

use base qw(PVE::RESTHandler);

my $HELPER = '/usr/bin/pve-toolkit-vnvme';
my $VERSION = '0.1.0';
# Nodes with the same number can migrate Virtual NVMe disks to each other.
# Keep it equal to PROTOCOL in the Python engine, which explains when to raise it.
my $PROTOCOL = 1;
our $LOG_CONTEXT = {};
our $BUSY_CONTEXT;
my $registered = 0;

# Every method gets the limit that keeps a busy API worker from losing
# requests. A refused call has started nothing.
sub register_method {
    my ($class, $info) = @_;
    return $class->SUPER::register_method(
        PVE::PVEToolkit::Bridge::limit_protected($info));
}

sub _failed_helper_checks {
    my ($decoded) = @_;
    return [] if ref($decoded) ne 'HASH' || ref($decoded->{data}) ne 'ARRAY';
    my @failed;
    for my $item (@{$decoded->{data}}) {
        next if ref($item) ne 'HASH' || ($item->{status} // '') ne 'error';
        push @failed, {
            id => ($item->{id} // 'check'),
            message => ($item->{message} // 'failed'),
        };
    }
    return \@failed;
}

sub _helper_error_message {
    my ($decoded, $err, $failure) = @_;
    my $message = ref($decoded) eq 'HASH' ? ($decoded->{message} // '') : '';
    my $failed = _failed_helper_checks($decoded);
    if (@$failed) {
        my $summary = join('; ', map { "$_->{id}: $_->{message}" } @$failed);
        $message = $message ? "$message; $summary" : $summary;
    }
    $message ||= $err || $failure || 'Virtual NVMe helper failed';
    $message =~ s/[\r\n]+/ /g;
    return ($message, $failed);
}

sub _unknown_mutation {
    my ($reason) = @_;
    $BUSY_CONTEXT->{native_unknown} = 1 if $BUSY_CONTEXT;
    die "Virtual NVMe mutation outcome unknown; do not replay or roll back: $reason\n";
}

sub _capture_or_die {
    my ($cmd, $timeout, $limit, $readonly) = @_;
    my $result = eval { capture_command($cmd, $timeout, $limit) };
    if (my $error = $@) {
        _unknown_mutation($error) if !$readonly;
        die "Virtual NVMe read-only capture failed: $error";
    }
    return $result;
}

sub _run_helper {
    my (@args) = @_;
    my $readonly = @args == 3 && ($args[0] // '') =~ /\A(?:preflight|layout|verify|candidates|repair)\z/
        && $args[1] eq '--vmid' && $args[2] =~ /\A[0-9]+\z/;
    my $result = _capture_or_die([$HELPER, @args], 60, 2 * 1024 * 1024, $readonly);
    my $decoded = eval { decode_json($result->{stdout}) };
    if ($result->{status} || ref($decoded) ne 'HASH'
        || ($decoded->{operation_outcome} // '') eq 'unknown') {
        my ($message, $failed) = _helper_error_message(
            $decoded, $result->{stderr}, 'helper failed or returned invalid JSON');
        log_event('ERROR', 'helper.error', %$LOG_CONTEXT,
            failed_checks => $failed, error => substr($message, 0, 4096));
        _unknown_mutation(substr($message, 0, 4096)) if !$readonly;
        die substr($message, 0, 4096) . "\n";
    }
    _unknown_mutation('helper returned non-success status')
        if !$readonly && ($decoded->{status} // '') ne 'ok';
    return $decoded;
}

sub _helper_version {
    my $result = eval { capture_command([$HELPER, '--version'], 5, 4096) };
    return 'unknown' if !$result || $result->{status};
    my $out = $result->{stdout};
    $out =~ s/[\r\n]+$//;
    return $out =~ /\A[0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.-]+)?\z/ ? $out : 'unknown';
}

sub _check_mutation_permissions {
    my ($rpcenv, $authuser, $vmid) = @_;
    $rpcenv->check($authuser, "/vms/$vmid", ['VM.Config.Options']);
    $rpcenv->check($authuser, "/vms/$vmid", ['VM.Config.Disk']);
}

sub _unused_value_volid {
    my ($slot, $value) = @_;
    return if !defined($value);

    my $volume = PVE::QemuConfig->parse_volume($slot, $value, 1);
    return $volume->{file} if ref($volume) eq 'HASH' && $volume->{file};

    # Keep a conservative fallback for older/custom PVE serializers.
    my ($first) = split(/,/, $value, 2);
    $first =~ s/^file=// if defined($first);
    return $first;
}

sub _unused_volid {
    my ($vmid, $slot) = @_;
    my $conf = PVE::QemuConfig->load_config($vmid);
    my $value = $conf->{$slot} // die "VM $vmid has no $slot volume\n";
    my $volid = _unused_value_volid($slot, $value);
    die "Unable to parse $slot on VM $vmid\n" if !$volid;
    return $volid;
}

sub _check_attach_volume_access {
    my ($rpcenv, $authuser, $vmid, $slot) = @_;
    my $volid = _unused_volid($vmid, $slot);
    my $storecfg = PVE::Storage::config();
    PVE::Storage::check_volume_access(
        $rpcenv, $authuser, $storecfg, $vmid, $volid, 'images',
    );
    return $volid;
}

sub _check_delete_backing_access {
    my ($rpcenv, $authuser, $vmid, $slot) = @_;
    my $volid = _check_attach_volume_access($rpcenv, $authuser, $vmid, $slot);
    my ($storage) = PVE::Storage::parse_volume_id($volid, 1);
    die "Unable to determine storage for '$volid'\n" if !$storage;
    $rpcenv->check($authuser, "/storage/$storage", ['Datastore.AllocateSpace']);
    return $volid;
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


sub _check_create_storage_access {
    my ($rpcenv, $authuser, $node, $storage) = @_;
    $rpcenv->check($authuser, "/storage/$storage", ['Datastore.AllocateSpace']);
    my $storecfg = PVE::Storage::config();
    PVE::Storage::storage_check_enabled($storecfg, $storage, $node);
    my $scfg = PVE::Storage::storage_config($storecfg, $storage);
    die "storage '$storage' does not support VM images\n" if !$scfg->{content}->{images};
    return $storecfg;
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

sub _assert_vm_stopped {
    my ($vmid, $action) = @_;
    PVE::VirtualNVMe::Activation::assert_not_busy($vmid);
    my $conf = PVE::QemuConfig->load_config($vmid);
    die "VM $vmid has pending changes; apply or discard them before $action\n" if scalar(keys %{$conf->{pending} || {}});
    return 1 if !PVE::QemuServer::check_running($vmid);
    my $message = "VM $vmid is running; stop it before $action";
    log_event(
        'WARN', 'mutation.blocked-running', %$LOG_CONTEXT,
        status => 'blocked', message => $message,
    );
    die "$message\n";
}

# The callback UPID is issued by PVE, not supplied by the REST client.
sub _check_worker_identity {
    my ($upid, $node, $type, $vmid, $authuser) = @_;
    my $task = PVE::Tools::upid_decode($upid // '', 1);
    my $pstart = PVE::ProcFSTools::read_proc_starttime($$);
    die "Virtual NVMe worker identity mismatch\n" if ref($task) ne 'HASH'
        || !$pstart || ($task->{pid} // 0) != $$ || ($task->{pstart} // 0) != $pstart
        || ($task->{node} // '') ne $node || PVE::INotify::nodename() ne $node
        || ($task->{type} // '') ne $type || ($task->{id} // '') ne "$vmid"
        || ($task->{user} // '') ne $authuser;
}

sub _refresh_worker_acl {
    my ($rpcenv, $authuser) = @_;
    PVE::Cluster::cfs_update(1);
    $rpcenv->init_request();
    PVE::Cluster::cfs_update(1);
    my ($username, $token) = PVE::AccessControl::split_tokenid($authuser, 1);
    $rpcenv->check_user_enabled($username // $authuser);
    if (defined($token)) {
        my $cfg = PVE::Cluster::cfs_read_file('user.cfg');
        my $info = PVE::AccessControl::check_token_exist($cfg, $username, $token);
        die "Virtual NVMe worker token expired\n"
            if $info->{expire} && $info->{expire} < time();
    }
}

sub _check_worker_authority {
    my ($rpcenv, $node, $vmid, $authuser, $action, $details) = @_;
    _refresh_worker_acl($rpcenv, $authuser);
    my $vmlist = PVE::Cluster::get_vmlist();
    my $vm = $vmlist->{ids}->{$vmid};
    die "Virtual NVMe worker VM placement changed or unavailable\n"
        if ref($vm) ne 'HASH' || ($vm->{node} // '') ne $node
        || ($vm->{type} // '') ne 'qemu';
    if ($action eq 'create-unused') {
        $rpcenv->check($authuser, "/vms/$vmid", ['VM.Config.Disk']);
        $rpcenv->check($authuser, "/vms/$vmid", ['VM.Config.Options']) if $details->{attach};
        _check_create_storage_access($rpcenv, $authuser, $node, $details->{storage});
    } elsif ($action eq 'activate') {
        $rpcenv->check($authuser, "/vms/$vmid", ['VM.Config.Disk']);
    } elsif ($action =~ /\A(?:attach|detach|set-params|repair|release)\z/) {
        _check_mutation_permissions($rpcenv, $authuser, $vmid);
    } else {
        die "Virtual NVMe worker action HOLD\n";
    }
}

# Dies if the Virtual NVMe disks of the VM are not complete.
sub _verify_vm {
    my ($vmid) = @_;
    return _run_helper('verify', '--vmid', "$vmid");
}

# Run one change under its durable record. The record is removed only when the
# result is checked. After an uncertain result it stays for an administrator.
sub _run_recorded {
    my ($vmid, $upid, $action, $code) = @_;
    my $operation = PVE::VirtualNVMe::Recovery::begin_operation($vmid, $upid, $action);
    local $ENV{$PVE::VirtualNVMe::Activation::OPERATION_ENV} = $operation->{operation_id};
    local $BUSY_CONTEXT = { vmid => $vmid, action => $action, baseline => $operation->{config} };
    my $error = eval { $code->(); 1 } ? '' : ($@ || 'unknown error');
    if ($BUSY_CONTEXT->{native_unknown}) {
        die $error if $error;
        _unknown_mutation('uncertain native result');
    }
    # A failed change may only disappear from the records if it left no trace.
    my @accepted = !$error || $BUSY_CONTEXT->{rollback_proved}
        ? qw(unchanged consistent) : qw(unchanged);
    my $finished = eval {
        PVE::VirtualNVMe::Recovery::finish_operation($vmid, $upid, \&_verify_vm, @accepted);
    };
    die $error . ($finished ? '' : $@) if $error || !$finished;
}

sub _logged_fork_worker {
    my ($rpcenv, $type, $vmid, $authuser, $action, $code, $details) = @_;
    PVE::VirtualNVMe::Activation::assert_transfer_admitted()
        if $action eq 'move-storage' || $action eq 'migrate-node';
    die "Virtual NVMe diagnostic archive HOLD\n" if $action eq 'bundle';
    PVE::VirtualNVMe::Activation::assert_not_busy($vmid);
    PVE::VirtualNVMe::Activation::assert_mutation_admitted();
    $details ||= {};
    my $node = PVE::INotify::nodename();
    my $wrapped = sub {
        my ($upid) = @_;
        PVE::VirtualNVMe::Activation::assert_not_busy($vmid);
        _check_worker_identity($upid, $node, $type, $vmid, $authuser);
        _check_worker_authority($rpcenv, $node, $vmid, $authuser, $action, $details);
        PVE::VirtualNVMe::Activation::assert_mutation_admitted();
        my $started = time();
        local $LOG_CONTEXT = {
            requested_action => $action, vmid => 0 + $vmid, user => $authuser, worker => $type,
        };
        my %context = (
            %$details,
            requested_action => $action,
            vmid => 0 + $vmid,
            user => $authuser,
            worker => $type,
        );
        log_event('INFO', 'operation.start', %context);
        my $ok = eval { _run_recorded($vmid, $upid, $action, $code); 1 };
        my $error = $@;
        my $duration = int((time() - $started) * 1000);
        if (!$ok) {
            log_event(
                'ERROR', 'operation.error', %context, duration_ms => $duration,
                error => "$error",
            );
            die $error;
        }
        log_event('INFO', 'operation.ok', %context, duration_ms => $duration);
    };
    return $rpcenv->fork_worker($type, $vmid, $authuser, $wrapped);
}

sub _worker {
    my ($type, $vmid, $args) = @_;
    my $rpcenv = PVE::RPCEnvironment::get();
    my $authuser = $rpcenv->get_user();
    my $code = sub {
        _assert_vm_stopped($vmid, $args->[0]);
        my $result = _run_helper(@$args);
        print encode_json($result) . "\n";
    };
    return _logged_fork_worker(
        $rpcenv, $type, $vmid, $authuser, $args->[0], $code, {},
    );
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
            protocol => $PROTOCOL,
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


sub _layout_devices {
    my ($vmid) = @_;
    my $layout = _run_helper('layout', '--vmid', $vmid);
    my $devices = $layout->{data}->{devices} // [];
    die "Virtual NVMe layout returned invalid device list\n" if ref($devices) ne 'ARRAY';
    return $devices;
}

sub _devices_for_move {
    my ($vmid, $index, $skip_unlinked, $allow_empty) = @_;
    my $devices = _layout_devices($vmid);
    my @selected = defined($index)
        ? grep { defined($_->{index}) && $_->{index} == $index } @$devices
        : @$devices;
    return [] if !@selected && $allow_empty;
    die "No Virtual NVMe devices selected on VM $vmid\n" if !@selected;

    my @linked;
    for my $device (@selected) {
        if (!$device->{slot} || !$device->{volid}) {
            if ($skip_unlinked && !defined($index)) {
                my $message = "skipping orphan nvme$device->{index}: not linked to an unusedN volume";
                log_event('WARN', 'move.skip-orphan', %$LOG_CONTEXT, message => $message);
                warn "$message\n";
                next;
            }
            die "nvme$device->{index} is not linked to an unusedN volume; "
                . "remove/recover the orphan before this operation\n";
        }
        push @linked, $device;
    }
    return [] if !@linked && $allow_empty;
    die "No linked Virtual NVMe backing volumes are available on VM $vmid\n" if !@linked;
    return \@linked;
}

sub _volume_storage {
    my ($volid) = @_;
    my ($storage) = split(/:/, $volid, 2);
    die "Invalid PVE volume ID '$volid'\n" if !$storage;
    return $storage;
}

sub _check_target_storage_access {
    my ($rpcenv, $authuser, $node, $storage) = @_;
    my $storecfg = PVE::Storage::config();
    my $type = (($storecfg->{ids} || {})->{$storage} || {})->{type} // '';
    die "Virtual NVMe moves require a local block/file backing path; target backend '$type' is unsupported\n"
        if $type =~ /^(?:rbd|iscsi|iscsidirect)$/;
    return _check_create_storage_access($rpcenv, $authuser, $node, $storage);
}

sub _check_move_volume_access {
    my ($rpcenv, $authuser, $vmid, $volid) = @_;
    my $storecfg = PVE::Storage::config();
    PVE::Storage::check_volume_access(
        $rpcenv, $authuser, $storecfg, $vmid, $volid, 'images',
    );
}

sub _check_local_target_space {
    my ($target, $devices) = @_;
    my $storecfg = PVE::Storage::config();
    my $required = 0;
    for my $device (@$devices) {
        next if _volume_storage($device->{volid}) eq $target;
        PVE::VirtualNVMe::Activation::activate_volids([$device->{volid}]);
        my ($size) = PVE::Storage::volume_size_info($storecfg, $device->{volid}, 10);
        $required += $size // 0;
    }
    return if !$required;
    my $info = PVE::Storage::storage_info($storecfg)->{$target} // {};
    return if !defined($info->{avail});
    my $avail = $info->{avail};
    die "Target storage '$target' has insufficient free space: need $required bytes, have $avail bytes\n"
        if $required > $avail;
}

sub _unused_map_from_conf {
    my ($conf) = @_;
    my %map;
    for my $slot (keys %$conf) {
        next if $slot !~ /^unused[0-9]+$/;
        my $volid = _unused_value_volid($slot, $conf->{$slot});
        $map{$volid} = $slot if $volid;
    }
    return \%map;
}

sub _unused_map {
    my ($vmid) = @_;
    return _unused_map_from_conf(PVE::QemuConfig->load_config($vmid));
}

sub _ensure_unused_registration {
    my ($vmid, $volid) = @_;
    my $slot;

    PVE::QemuConfig->lock_config($vmid, sub {
        my $conf = PVE::QemuConfig->load_config($vmid);
        my $map = _unused_map_from_conf($conf);
        $slot = $map->{$volid};
        return if $slot;

        $slot = PVE::QemuConfig->add_unused_volume($conf, $volid);
        die "Unable to register moved volume '$volid' as unusedN\n" if !$slot;
        PVE::QemuConfig->write_config($vmid, $conf);
        print "registered moved volume '$volid' as '$slot'\n";
    });

    return $slot;
}

sub _cleanup_preserved_source {
    my ($vmid, $source) = @_;
    my $map = _unused_map($vmid);
    my $slot = $map->{$source};
    if (!$slot) {
        my $message = "source volume '$source' was not found as unusedN after move; preserving it for manual review";
        log_event('WARN', 'cleanup.preserved', %$LOG_CONTEXT, message => $message, volid => $source);
        warn "$message\n";
        return { status => 'preserved', volid => $source, reason => 'not registered as unusedN' };
    }

    eval { _run_logged(['qm', 'set', "$vmid", '--delete', $slot]); };
    if (my $err = $@) {
        die $err if $BUSY_CONTEXT && $BUSY_CONTEXT->{native_unknown};
        log_event(
            'WARN', 'cleanup.error', %$LOG_CONTEXT, volid => $source, error => "$err",
        );
        warn "cleanup of preserved source '$source' failed: $err";
        return { status => 'preserved', volid => $source, slot => $slot, reason => "$err" };
    }

    return { status => 'deleted', volid => $source, slot => $slot };
}

sub _run_logged {
    my ($cmd) = @_;
    my $command = join(' ', @$cmd);
    log_event('INFO', 'command.start', %$LOG_CONTEXT, command => $command);
    # Treat native and remote commands as mutations unless separately proven.
    my $result = _capture_or_die($cmd, 60, 2 * 1024 * 1024, 0);
    my ($out, $err) = @{$result}{qw(stdout stderr)};
    print $out;
    print STDERR $err;
    if ($result->{status}) {
        log_event('ERROR', 'command.error', %$LOG_CONTEXT, command => $command,
            error => 'nonzero child status', message => substr($err, 0, 4096));
        _unknown_mutation('native command returned nonzero status');
    }
    if ($err ne '') {
        log_event('WARN', 'command.stderr', %$LOG_CONTEXT, command => $command,
            message => substr($err, 0, 4096));
    }
    log_event('INFO', 'command.ok', %$LOG_CONTEXT, command => $command);
    return ($out, $err);
}

sub _new_move_volume {
    my ($target, $before, $after, $output) = @_;
    my @created = sort grep {
        index($_, "$target:") == 0 && !exists($before->{$_})
    } keys %$after;
    return $created[-1] if @created;
    my @matches = ($output =~ /(\Q$target\E:[^\s',]+)/g);
    return $matches[-1] if @matches;
    die "Could not determine target volume after native PVE disk move\n";
}

sub _prove_clean_rollback {
    my ($vmid)=@_;
    return 0 if !$BUSY_CONTEXT || $BUSY_CONTEXT->{native_unknown} || ref($BUSY_CONTEXT->{baseline}) ne 'HASH';
    my $ok=eval {
        my $current=PVE::QemuConfig->load_config($vmid);my $before=$BUSY_CONTEXT->{baseline};
        die "VM state changed\n" if PVE::QemuServer::check_running($vmid) || ($current->{args}//'') ne ($before->{args}//'');
        for my $key (keys %$before) {
            next if $key !~ /\A(?:scsi|virtio|sata|ide)[0-9]+\z/ && $key !~ /\A(?:efidisk0|tpmstate0)\z/;
            die "Original disk config changed\n" if ($current->{$key}//'') ne $before->{$key};
        }
        _verify_vm($vmid);
        1;
    };
    return $ok ? 1 : 0;
}

sub _stage_one_virtual_nvme_move {
    my ($vmid, $device, $target) = @_;
    my $source = $device->{volid};
    return {
        index => 0 + $device->{index},
        slot => $device->{slot},
        old_slot => $device->{slot},
        old_volid => $source,
        new_slot => $device->{slot},
        new_volid => $source,
        source_slot => $device->{slot},
        skipped => 1,
        reason => 'already on target storage',
    } if _volume_storage($source) eq $target;

    my $before = _unused_map($vmid);
    print "Moving nvme$device->{index} backing volume $source -> $target\n";

    # Native PVE performs the storage copy. Do not ask it to delete the source:
    # the source is our rollback point until every selected NVMe has been moved,
    # activated, remapped and verified as one consistent VM configuration.
    local $ENV{PVE_TOOLKIT_VNVME_OFFLINE_DISK_MOVE} = join(':', $vmid, $device->{slot}, $target);
    $BUSY_CONTEXT->{native_unknown}=1 if $BUSY_CONTEXT;
    my ($output) = _run_logged([
        'qm', 'disk', 'move', "$vmid", $device->{slot},
        '--storage', $target,
    ]);
    $BUSY_CONTEXT->{native_unknown}=0 if $BUSY_CONTEXT;
    my $after = _unused_map($vmid);
    my $new_volid = _new_move_volume($target, $before, $after, $output);
    my $new_slot = $after->{$new_volid} // _ensure_unused_registration($vmid, $new_volid);

    # PVE normally registers the preserved source as another unusedN entry. If a
    # storage/plugin combination did not, register it ourselves before continuing
    # so rollback always has an explicit PVE volume reference.
    $after = _unused_map($vmid);
    my $source_slot = $after->{$source} // _ensure_unused_registration($vmid, $source);

    return {
        index => 0 + $device->{index},
        slot => $new_slot,
        old_slot => $device->{slot},
        old_volid => $source,
        new_slot => $new_slot,
        new_volid => $new_volid,
        source_slot => $source_slot,
        skipped => 0,
    };
}


sub _standard_disks_for_move {
    my ($vmid) = @_;
    my $conf = PVE::QemuConfig->load_config($vmid);
    my @disks;

    for my $disk (PVE::QemuServer::Drive::valid_drive_names()) {
        next if !defined($conf->{$disk});
        my $drive = PVE::QemuServer::Drive::parse_drive($disk, $conf->{$disk});
        next if !$drive || !$drive->{file};
        next if PVE::QemuServer::Drive::drive_is_cdrom($drive);
        my ($storage) = PVE::Storage::parse_volume_id($drive->{file}, 1);
        next if !$storage;
        push @disks, {
            disk => $disk,
            volid => $drive->{file},
            storage => $storage,
            config => $conf->{$disk},
        };
    }
    return \@disks;
}

sub _configured_disk_volid {
    my ($conf, $disk) = @_;
    my $value = $conf->{$disk} // die "VM config no longer contains standard disk '$disk'\n";
    my $drive = PVE::QemuServer::Drive::parse_drive($disk, $value);
    die "Unable to parse standard disk '$disk' after move\n" if !$drive || !$drive->{file};
    return $drive->{file};
}

sub _fresh_vm_config {
    my ($vmid) = @_;
    PVE::Cluster::cfs_update(1);
    return PVE::QemuConfig->load_config($vmid);
}

sub _target_from_move_output {
    my ($target, $output) = @_;
    my @matches = ($output =~ /allocated target volume '([^']+)'/g);
    for my $volid (reverse @matches) {
        return $volid if _volume_storage($volid) eq $target;
    }
    return undef;
}

sub _wait_standard_disk_target {
    my ($vmid, $disk, $target, $expected) = @_;
    my $last = '';
    for (1 .. 50) {
        my $conf = _fresh_vm_config($vmid);
        my $volid = _configured_disk_volid($conf, $disk);
        $last = $volid;
        if (_volume_storage($volid) eq $target) {
            return ($conf, $volid)
                if !$expected || $volid eq $expected;
        }
        select(undef, undef, undef, 0.10);
    }
    my $want = $expected ? " expected '$expected'," : '';
    die "Standard disk '$disk' did not converge to storage '$target';$want last config volume '$last'\n";
}

sub _stage_one_standard_disk_move {
    my ($vmid, $device, $target) = @_;
    my $source = $device->{volid};
    return {
        disk => $device->{disk},
        old_volid => $source,
        new_volid => $source,
        old_config => $device->{config},
        source_slot => '',
        skipped => 1,
        reason => 'already on target storage',
    } if _volume_storage($source) eq $target;

    print "Moving standard disk $device->{disk} $source -> $target\n";
    local $ENV{PVE_TOOLKIT_VNVME_OFFLINE_DISK_MOVE} = join(':', $vmid, $device->{disk}, $target);
    $BUSY_CONTEXT->{native_unknown}=1 if $BUSY_CONTEXT;
    my ($output) = _run_logged([
        'qm', 'disk', 'move', "$vmid", $device->{disk},
        '--storage', $target,
    ]);
    $BUSY_CONTEXT->{native_unknown}=0 if $BUSY_CONTEXT;

    # qm runs in a child process and writes the VM config through pmxcfs. The
    # long-lived pvedaemon worker can still have the previous CFS generation
    # cached when the command exits. Refresh and wait briefly for the attached
    # drive mapping to converge before judging the native move result.
    my $expected = _target_from_move_output($target, $output);
    my ($conf, $new_volid) = _wait_standard_disk_target(
        $vmid, $device->{disk}, $target, $expected,
    );

    my $after = _unused_map_from_conf($conf);
    my $source_slot = $after->{$source} // _ensure_unused_registration($vmid, $source);
    return {
        disk => $device->{disk},
        old_volid => $source,
        new_volid => $new_volid,
        old_config => $device->{config},
        source_slot => $source_slot,
        skipped => 0,
    };
}

sub _verify_standard_moves_or_die {
    my ($vmid, $results, $context) = @_;
    my @moved = grep { !$_->{skipped} } @$results;
    return { status => 'ok', checked => 0 } if !@moved;

    my $conf = PVE::QemuConfig->load_config($vmid);
    my $storecfg = PVE::Storage::config();
    my @checked;
    for my $item (@moved) {
        my $volid = _configured_disk_volid($conf, $item->{disk});
        die "Standard disk '$item->{disk}' verification failed $context: expected '$item->{new_volid}', got '$volid'\n"
            if $volid ne $item->{new_volid};
        PVE::Storage::volume_size_info($storecfg, $volid, 10);
        my $path = PVE::Storage::path($storecfg, $volid);
        push @checked, { disk => $item->{disk}, volid => $volid, path => $path };
    }
    return { status => 'ok', checked => scalar(@checked), disks => \@checked };
}

sub _rollback_standard_moves {
    my ($vmid, $results) = @_;
    my @moved = grep { !$_->{skipped} } @$results;
    return { status => 'not-needed' } if !@moved;

    my $error = '';
    eval {
        PVE::QemuConfig->lock_config($vmid, sub {
            die "Refusing rollback on a running VM $vmid\n" if PVE::QemuServer::check_running($vmid);
            my $conf = PVE::QemuConfig->load_config($vmid);
            for my $item (@moved) {
                my $map = _unused_map_from_conf($conf);
                my $source_slot = $map->{$item->{old_volid}};
                delete $conf->{$source_slot} if $source_slot;
                $conf->{$item->{disk}} = $item->{old_config};
                $map = _unused_map_from_conf($conf);
                PVE::QemuConfig->add_unused_volume($conf, $item->{new_volid})
                    if !$map->{$item->{new_volid}};
            }
            PVE::QemuConfig->write_config($vmid, $conf);
        });
        my @sources = map { $_->{old_volid} } @moved;
        PVE::VirtualNVMe::Activation::activate_volids(\@sources);
        my $conf = PVE::QemuConfig->load_config($vmid);
        for my $item (@moved) {
            my $volid = _configured_disk_volid($conf, $item->{disk});
            die "rollback of '$item->{disk}' restored '$volid' instead of '$item->{old_volid}'\n"
                if $volid ne $item->{old_volid};
        }
    };
    $error = $@ if $@;
    return { status => $error ? 'error' : 'ok', error => "$error" };
}

sub _batch_remap_args {
    my ($vmid, $results, $which) = @_;
    my @args = ('remap', '--vmid', "$vmid");
    for my $item (@$results) {
        next if $item->{skipped};
        my $slot = $which eq 'source' ? $item->{source_slot} : $item->{new_slot};
        push @args, '--map', "$item->{index}=$slot";
    }
    return \@args;
}

sub _verify_or_die {
    my ($vmid, $context) = @_;
    my $verify = _run_helper('verify', '--vmid', "$vmid");
    die "Virtual NVMe verification failed $context: " . ($verify->{message} // 'unknown error') . "\n"
        if ($verify->{status} // '') eq 'error';
    return $verify;
}

sub _verify_moved_or_die {
    my ($vmid, $context, $results) = @_;
    my $verify = _run_helper('verify', '--vmid', "$vmid");
    my %moved = map { (0 + $_->{index}) => 1 } grep { !$_->{skipped} } @$results;
    my @blocking;
    for my $check (@{$verify->{data} // []}) {
        next if ($check->{status} // '') ne 'error';
        my $id = $check->{id} // '';
        if ($id =~ /^nvme([0-9]+)-/ && $moved{0 + $1}) {
            push @blocking, $check;
            next;
        }
        push @blocking, $check if $id =~ /^(?:controller-id|drive-id|eui64)$/;
    }
    if (@blocking) {
        my $details = join('; ', map { ($_->{id} // 'check') . ': ' . ($_->{message} // '') } @blocking);
        die "Virtual NVMe verification failed $context: $details\n";
    }
    my @ignored = grep {
        ($_->{status} // '') eq 'error' &&
        (($_->{id} // '') =~ /^nvme([0-9]+)-/) && !$moved{0 + $1}
    } @{$verify->{data} // []};
    if (@ignored) {
        my $message = "ignoring " . scalar(@ignored)
            . " pre-existing unrelated Virtual NVMe error(s) during move verify";
        log_event('WARN', 'verify.ignored-errors', %$LOG_CONTEXT, message => $message);
        warn "$message\n";
    }
    return $verify;
}

sub _rollback_staged_move {
    my ($vmid, $results) = @_;
    my @moved = grep { !$_->{skipped} } @$results;
    return { status => 'not-needed' } if !@moved;

    my @sources = map { $_->{old_volid} } @moved;
    my $activation = eval { PVE::VirtualNVMe::Activation::activate_volids(\@sources) };
    my $activation_error = $@;

    my $remap;
    my $remap_error = '';
    eval {
        $remap = _run_helper(@{_batch_remap_args($vmid, \@moved, 'source')});
    };
    $remap_error = $@ if $@;

    my $verify;
    my $verify_error = '';
    if (!$remap_error) {
        eval {
            PVE::VirtualNVMe::Activation::activate_vm($vmid);
            $verify = _verify_moved_or_die($vmid, 'after rollback to source volumes', \@moved);
        };
        $verify_error = $@ if $@;
    }

    my $ok = !$activation_error && !$remap_error && !$verify_error
        && (($verify->{status} // '') ne 'error');
    return {
        status => $ok ? 'ok' : 'error',
        activation => $activation,
        activation_error => "$activation_error",
        remap => $remap,
        remap_error => "$remap_error",
        verify => $verify,
        verify_error => "$verify_error",
    };
}

sub _rollback_all_disk_moves {
    my ($vmid, $nvme_results, $standard_results) = @_;
    _unknown_mutation('rollback refused') if $BUSY_CONTEXT && $BUSY_CONTEXT->{native_unknown};
    my $standard = _rollback_standard_moves($vmid, $standard_results);
    my $nvme = _rollback_staged_move($vmid, $nvme_results);
    my $ok = ($standard->{status} // '') ne 'error' && ($nvme->{status} // '') ne 'error';
    $BUSY_CONTEXT->{rollback_proved}=1 if $ok && _prove_clean_rollback($vmid);
    return { status => $ok ? 'ok' : 'error', standard => $standard, nvme => $nvme };
}

sub _finish_all_disk_moves {
    my ($vmid, $nvme_results, $standard_results) = @_;
    my @moved_nvme = grep { !$_->{skipped} } @$nvme_results;
    my @moved_standard = grep { !$_->{skipped} } @$standard_results;
    my @targets = (
        (map { $_->{new_volid} } @moved_nvme),
        (map { $_->{new_volid} } @moved_standard),
    );
    return {
        moved => 0,
        moved_nvme => 0,
        moved_standard => 0,
        devices => $nvme_results,
        standard_disks => $standard_results,
    } if !@targets;

    my $activation = PVE::VirtualNVMe::Activation::activate_volids(\@targets);
    my ($remap, $nvme_verify, $standard_verify);
    my $final_error = '';
    eval {
        if (@moved_nvme) {
            $remap = _run_helper(@{_batch_remap_args($vmid, \@moved_nvme, 'target')});
            PVE::VirtualNVMe::Activation::activate_vm($vmid);
            $nvme_verify = _verify_moved_or_die(
                $vmid, 'after whole-VM storage move', \@moved_nvme,
            );
        }
        $standard_verify = _verify_standard_moves_or_die(
            $vmid, \@moved_standard, 'after whole-VM storage move',
        );
    };
    $final_error = $@ if $@;

    if ($final_error) {
        my $rollback = _rollback_all_disk_moves(
            $vmid, \@moved_nvme, \@moved_standard,
        );
        my $rollback_state = $rollback->{status} // 'error';
        die "Whole-VM storage move could not be committed: $final_error"
            . "Rollback to preserved source volumes: $rollback_state\n";
    }

    for my $item (@moved_nvme, @moved_standard) {
        $item->{source_cleanup} = _cleanup_preserved_source($vmid, $item->{old_volid});
        $item->{activation} = $activation;
    }
    for my $item (@moved_nvme) {
        $item->{remap} = $remap;
        $item->{verify} = $nvme_verify;
    }
    for my $item (@moved_standard) {
        $item->{verify} = $standard_verify;
    }

    return {
        moved => scalar(@moved_nvme) + scalar(@moved_standard),
        moved_nvme => scalar(@moved_nvme),
        moved_standard => scalar(@moved_standard),
        activation => $activation,
        remap => $remap,
        verify => $nvme_verify,
        standard_verify => $standard_verify,
        devices => $nvme_results,
        standard_disks => $standard_results,
    };
}

sub _finish_staged_moves {
    my ($vmid, $results) = @_;
    return _finish_all_disk_moves($vmid, $results, []);
}

sub _remote_command {
    my ($target, @command) = @_;
    my $sshinfo = PVE::SSHInfo::get_ssh_info($target);
    my $ssh = PVE::SSHInfo::ssh_info_to_command($sshinfo);
    return [@$ssh, '--', @command];
}

sub _remote_run {
    my ($target, @command) = @_;
    return _run_logged(_remote_command($target, @command));
}

sub _assert_offline_migration_safe {
    my ($vmid, $target) = @_;
    PVE::Cluster::check_cfs_quorum();
    PVE::Cluster::check_node_exists($target);
    eval { require PVE::HA::Config; };
    if (!$@ && PVE::HA::Config::vm_is_ha_managed($vmid)) {
        die "Virtual NVMe offline migration currently refuses HA-managed VM $vmid; "
            . "disable HA for this VM before migration\n";
    }
}

sub _remote_plugin_preflight {
    my ($target) = @_;
    # This only reads, so a failure must not mark the operation as uncertain.
    my $command = _remote_command($target, $HELPER, '--protocol');
    my $result = _capture_or_die($command, 30, 4096, 1);
    my ($protocol) = $result->{stdout} =~ /\A([0-9]{1,4})\s*\z/;
    die "Node '$target' did not report its Virtual NVMe protocol. "
        . "Install or update pve-toolkit-vnvme there.\n"
        if $result->{status} || !defined($protocol);
    die "Node '$target' uses Virtual NVMe protocol $protocol, this node uses $PROTOCOL. "
        . "Install the same version of pve-toolkit-vnvme on both nodes.\n"
        if $protocol != $PROTOCOL;
    return $protocol;
}

sub _native_migrate_vm {
    my ($vmid, $target_node, $target_storage) = @_;
    my @cmd = ('qm', 'migrate', "$vmid", $target_node, '--with-local-disks', '1');
    push @cmd, '--targetstorage', $target_storage if $target_storage;
    local $ENV{PVE_TOOLKIT_VNVME_OFFLINE_MIGRATION} = "$vmid";
    $BUSY_CONTEXT->{native_unknown}=1 if $BUSY_CONTEXT;
    _run_logged(\@cmd);
    $BUSY_CONTEXT->{native_unknown}=0 if $BUSY_CONTEXT;
}

sub _remote_relink {
    my ($target_node, $vmid, $devices) = @_;
    my @slots = map { $_->{slot} } @$devices;
    my @activate = ('/usr/sbin/pve-toolkit-vnvme-activate', '--vmid', "$vmid", '--json');
    push @activate, map { ('--slot', $_) } @slots;
    my ($activation) = _remote_run($target_node, @activate);

    my @remap = ('/usr/bin/pve-toolkit-vnvme', 'remap', '--vmid', "$vmid");
    for my $device (@$devices) {
        push @remap, '--map', "$device->{index}=$device->{slot}";
    }
    my ($remap_output) = _remote_run($target_node, @remap);
    my ($verify_output) = _remote_run(
        $target_node, '/usr/bin/pve-toolkit-vnvme', 'verify', '--vmid', "$vmid",
    );
    return {
        activation => $activation,
        remap => $remap_output,
        verify => $verify_output,
    };
}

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

sub register_into_nodes {
    return if $registered;
    require PVE::API2::Nodes;
    PVE::API2::Nodes::Nodeinfo->register_method({
        subclass => __PACKAGE__,
        path => 'virtual-nvme',
    });
    $registered = 1;
}

# Core registers this class below /nodes/<node>/toolkit/virtual-nvme.
# register_into_nodes() remains for explicit legacy recovery only.

1;
