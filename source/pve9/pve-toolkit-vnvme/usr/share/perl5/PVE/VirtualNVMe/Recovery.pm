package PVE::VirtualNVMe::Recovery;

# Durable record of one Virtual NVMe change.
#
# The record is written before the first change and removed only after the
# result has been checked. While it exists, the VM cannot be changed or
# started. If the worker or the node fails, the record stays, and an
# administrator can release it after the same check (see release()).
# Every write here also needs the general permission for Virtual NVMe writes,
# which is still switched off in PVE::VirtualNVMe::Activation.

use strict;
use warnings;

use Digest::SHA qw(sha256_hex);
use Errno ();
use Fcntl qw(O_RDONLY O_WRONLY O_CREAT O_EXCL O_NOFOLLOW);
use JSON::PP;

use PVE::Cluster;
use PVE::INotify;
use PVE::ProcFSTools;
use PVE::QemuConfig;
use PVE::QemuServer;
use PVE::RPCEnvironment;
use PVE::VirtualNVMe::Activation;

my $SCHEMA = $PVE::VirtualNVMe::Activation::RECORD_SCHEMA;
my $OPERATION_ENV = $PVE::VirtualNVMe::Activation::OPERATION_ENV;
our $PROC = '/proc'; # Tests use another folder.

sub _record_path {
    my ($vmid) = @_;
    $vmid = PVE::VirtualNVMe::Activation::operation_vmid($vmid);
    return "$PVE::VirtualNVMe::Activation::BUSY_DIR/$vmid.json";
}

sub _operation_id {
    open(my $fh, '<:raw', '/dev/urandom') or die "Cannot create an operation ID: $!\n";
    my $count = read($fh, my $bytes, 16);
    close($fh);
    die "Cannot create an operation ID\n" if !$count || $count != 16;
    return unpack('H*', $bytes);
}

# Create the file only if it does not exist. pmxcfs orders this step for the
# whole cluster, so only one of several nodes can succeed.
sub _create_record_file {
    my ($path, $raw) = @_;
    my ($parent) = $PVE::VirtualNVMe::Activation::BUSY_DIR =~ m!\A(.+)/[^/]+\z!;
    mkdir($_, 0700) for ($parent, $PVE::VirtualNVMe::Activation::BUSY_DIR);
    sysopen(my $fh, $path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600)
        or die "Cannot record the Virtual NVMe operation: $!\n";
    my $count = syswrite($fh, $raw);
    my $closed = close($fh);
    return if $closed && defined($count) && $count == length($raw);
    # This process created the file and has not changed the VM yet.
    unlink($path);
    die "Cannot write the Virtual NVMe operation record\n";
}

# Record the change before it starts. Returns the operation ID and the VM
# configuration at this moment.
sub begin_operation {
    my ($vmid, $upid, $action) = @_;
    PVE::VirtualNVMe::Activation::assert_mutation_admitted();
    PVE::Cluster::check_cfs_is_mounted();
    PVE::Cluster::check_cfs_quorum();
    my $path = _record_path($vmid);
    my $config = PVE::QemuConfig->load_config($vmid);
    my $record = {
        schema => $SCHEMA,
        operation_id => _operation_id(),
        vmid => 0 + $vmid,
        upid => $upid,
        action => $action,
        config_digest => $config->{digest},
    };
    my $raw = JSON::PP->new->canonical->ascii->encode($record);
    _create_record_file($path, $raw);
    my $report = PVE::VirtualNVMe::Activation::operation_report($vmid);
    die "Virtual NVMe operation record is not confirmed: " . ($report->{reason} // '') . "\n"
        if !$report->{operation_id} || $report->{record_sha256} ne sha256_hex($raw);
    return { operation_id => $record->{operation_id}, config => $config };
}

# Read the start environment of a process. Returns nothing if the process has
# ended or is a kernel thread. Any other error leaves the answer open, so it
# stops the check.
sub _process_environment {
    my ($pid) = @_;
    my $raw = '';
    if (sysopen(my $fh, "$PROC/$pid/environ", O_RDONLY)) {
        while (1) {
            my $count = sysread($fh, $raw, 65536, length($raw));
            return $raw if defined($count) && $count == 0;
            next if defined($count) || $!{EINTR};
            last;
        }
    }
    return if $!{ENOENT} || $!{ESRCH};
    die "process $pid cannot be inspected: $!\n";
}

# Find processes started by the operation, also those in another session.
sub _operation_processes {
    my ($operation_id) = @_;
    my $needle = "$OPERATION_ENV=$operation_id";
    opendir(my $dh, $PROC) or die "processes cannot be listed: $!\n";
    my @pids = grep { /\A[0-9]+\z/ } readdir($dh);
    closedir($dh);
    # The list always contains this process. Otherwise it is not complete.
    die "the list of processes is not complete\n" if !grep { $_ == $$ } @pids;
    my @found;
    for my $pid (grep { $_ != $$ } @pids) {
        my $environment = _process_environment($pid) // next;
        push @found, $pid if grep { $_ eq $needle } split(/\0/, $environment);
    }
    return @found;
}

# PVE tasks hide their environment, so they are looked up in the task list.
sub _native_tasks {
    my ($vmid, @ignored) = @_;
    my %ignored = map { $_ => 1 } @ignored;
    my $tasks = PVE::RPCEnvironment::get()->active_workers();
    return grep { $_->{pid} && ($_->{id} // '') eq "$vmid" && !$ignored{$_->{upid}} } @$tasks;
}

# Explain why the VM cannot be checked now, or return nothing.
sub _check_obstacle {
    my ($report, $own_upid) = @_;
    my $vmid = $report->{vmid};
    return 'the operation record is not readable' if !$report->{operation_id};
    return "the operation belongs to node $report->{node}"
        if $report->{node} ne PVE::INotify::nodename();
    return 'the worker of the operation is still running'
        if $report->{upid} ne $own_upid
        && PVE::ProcFSTools::check_process_running($report->{pid}, $report->{pstart});
    return 'a process of the operation is still running'
        if _operation_processes($report->{operation_id});
    return 'another PVE task of this VM is running'
        if _native_tasks($vmid, $report->{upid}, $own_upid);
    return 'the VM is running' if PVE::QemuServer::check_running($vmid);
    return;
}

# Compare the VM with the record. Changes nothing.
#
# Outcomes: none (no record), blocked (cannot be checked now), unchanged (the
# VM configuration is the same as before), consistent (it changed, and every
# Virtual NVMe disk is complete), inconsistent (needs manual repair).
# $verify runs the read-only "verify" command and dies if it finds an error.
# The returned record and outcome always belong together.
sub review {
    my ($vmid, $verify, $own_upid) = @_;
    my $report = PVE::VirtualNVMe::Activation::operation_report($vmid);
    my $result = _review_record($report, $verify, $own_upid);
    return $result if !$report->{blocked};
    my $current = PVE::VirtualNVMe::Activation::operation_report($vmid);
    return $result if ($current->{record_sha256} // '') eq ($report->{record_sha256} // '');
    return { %$result, outcome => 'blocked', reason => 'the record changed during the check' };
}

sub _review_record {
    my ($report, $verify, $own_upid) = @_;
    my $vmid = $report->{vmid};
    my $result = { record => $report, outcome => 'none', reason => '' };
    return $result if !$report->{blocked};

    PVE::Cluster::cfs_update(1);
    my $config = eval { PVE::QemuConfig->load_config($vmid) };
    my $obstacle = $config
        ? eval { _check_obstacle($report, $own_upid // '') // '' }
        : 'the VM configuration is not on this node';
    $obstacle = "the check failed: $@" if !defined($obstacle);
    $obstacle ||= "the VM is locked ($config->{lock})" if $config && $config->{lock};
    return { %$result, outcome => 'blocked', reason => $obstacle } if $obstacle;

    return { %$result, outcome => 'unchanged' }
        if ($config->{digest} // '') eq $report->{config_digest};
    return { %$result, outcome => 'consistent' } if eval { $verify->($vmid); 1 };
    return { %$result, outcome => 'inconsistent', reason => "$@" };
}

sub _remove_record {
    my ($vmid, $sha256) = @_;
    my $report = PVE::VirtualNVMe::Activation::operation_report($vmid);
    die "Virtual NVMe operation record changed; check it again\n"
        if ($report->{record_sha256} // '') ne $sha256;
    unlink(_record_path($vmid)) or die "Cannot remove the operation record: $!\n";
}

sub _refuse {
    my ($vmid, $review) = @_;
    my $reason = $review->{reason} || 'unexpected state';
    $reason =~ s/\s+\z//;
    die "Virtual NVMe operation record of VM $vmid is kept ($review->{outcome}): $reason\n";
}

# Called by the worker of the operation itself. Keeps the record if the
# outcome is not one of the accepted ones.
sub finish_operation {
    my ($vmid, $upid, $verify, @accepted) = @_;
    PVE::VirtualNVMe::Activation::assert_mutation_admitted();
    my $review = review($vmid, $verify, $upid);
    _refuse($vmid, $review) if ($review->{record}->{upid} // '') ne $upid
        || !grep { $_ eq $review->{outcome} } @accepted;
    _remove_record($vmid, $review->{record}->{record_sha256});
    return $review->{outcome};
}

# Called by an administrator after a failure. $sha256 names the exact record
# that the administrator has seen. $own_upid is the task that runs the release.
sub release {
    my ($vmid, $sha256, $verify, $own_upid) = @_;
    PVE::VirtualNVMe::Activation::assert_mutation_admitted();
    PVE::Cluster::check_cfs_quorum();
    # The lock stops other changes of this VM on the node during the check.
    return PVE::QemuConfig->lock_config($vmid, sub {
        my $review = review($vmid, $verify, $own_upid);
        my $action = $review->{record}->{action} // '';
        _refuse($vmid, $review) if $review->{outcome} !~ /\A(?:unchanged|consistent)\z/;
        # A transfer also moves ordinary disks, which "verify" does not check.
        die "Release after an interrupted $action is not supported yet\n"
            if $review->{outcome} ne 'unchanged' && $action =~ /\A(?:move-storage|migrate-node)\z/;
        _remove_record($vmid, $sha256);
        return $review->{outcome};
    });
}

1;
