package PVE::VirtualNVMe::Worker;

# Runs one change of a VM as a PVE task, under its durable record.

use strict;
use warnings;

use Exporter qw(import);
use JSON::PP qw(encode_json);
use PVE::Cluster;
use PVE::AccessControl;
use PVE::INotify;
use PVE::ProcFSTools;
use PVE::Tools;
use PVE::QemuConfig;
use PVE::QemuServer;
use PVE::RPCEnvironment;
use Time::HiRes qw(time);
use PVE::VirtualNVMe::Log qw(log_event);
use PVE::VirtualNVMe::Activation;
use PVE::VirtualNVMe::Recovery;
use PVE::VirtualNVMe::Helper qw(
    _unknown_mutation
    _run_helper
    _verify_vm
);
use PVE::VirtualNVMe::Access qw(
    _check_mutation_permissions
    _check_create_storage_access
);

our @EXPORT_OK = qw(
    _assert_vm_stopped
    _check_worker_authority
    _check_worker_identity
    _logged_fork_worker
    _worker
);

sub _assert_vm_stopped {
    my ($vmid, $action) = @_;
    PVE::VirtualNVMe::Activation::assert_not_busy($vmid);
    my $conf = PVE::QemuConfig->load_config($vmid);
    die "VM $vmid has pending changes; apply or discard them before $action\n" if scalar(keys %{$conf->{pending} || {}});
    return 1 if !PVE::QemuServer::check_running($vmid);
    my $message = "VM $vmid is running; stop it before $action";
    log_event(
        'WARN', 'mutation.blocked-running', %$PVE::VirtualNVMe::Helper::LOG_CONTEXT,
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

# Run one change under its durable record. The record is removed only when the
# result is checked. After an uncertain result it stays for an administrator.
sub _run_recorded {
    my ($vmid, $upid, $action, $code) = @_;
    my $operation = PVE::VirtualNVMe::Recovery::begin_operation($vmid, $upid, $action);
    local $ENV{$PVE::VirtualNVMe::Activation::OPERATION_ENV} = $operation->{operation_id};
    local $PVE::VirtualNVMe::Helper::BUSY_CONTEXT = { vmid => $vmid, action => $action, baseline => $operation->{config} };
    my $error = eval { $code->(); 1 } ? '' : ($@ || 'unknown error');
    if ($PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{native_unknown}) {
        die $error if $error;
        _unknown_mutation('uncertain native result');
    }
    # A failed change may only disappear from the records if it left no trace.
    my @accepted = !$error || $PVE::VirtualNVMe::Helper::BUSY_CONTEXT->{rollback_proved}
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
        local $PVE::VirtualNVMe::Helper::LOG_CONTEXT = {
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

1;
