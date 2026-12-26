package PVE::VirtualNVMe::Activation;

use strict;
use warnings;
use PVE::Tools ();
use JSON::PP qw(encode_json decode_json);
use Fcntl qw(O_RDONLY O_NOFOLLOW O_NONBLOCK S_ISREG S_ISDIR);
use Digest::SHA qw(sha256_hex);

use PVE::QemuConfig;
use PVE::Storage;
use PVE::VirtualNVMe::Log qw(log_event);

sub _volume_id {
    my ($slot, $value) = @_;
    my $volume = PVE::QemuConfig->parse_volume($slot, $value, 1);
    my $volid = ref($volume) eq 'HASH' ? $volume->{file} : undef;
    if (!$volid) {
        ($volid) = split(/,/, $value, 2);
        $volid =~ s/^(?:file|volume)=// if defined($volid);
    }
    return $volid;
}

our $BUSY_DIR = '/etc/pve/priv/pve-toolkit/virtual-nvme-operations';
our $RECORD_SCHEMA = 'pve-toolkit/vnvme-operation/1';
# The worker of an operation passes its ID to child processes in this variable.
our $OPERATION_ENV = 'PVE_TOOLKIT_VNVME_OPERATION';
my %WORKER_TYPES = (
    'create-unused' => 'vnvmecreate',
    'attach' => 'vnvmeattach',
    'detach' => 'vnvmedetach',
    'set-params' => 'vnvmeparams',
    'activate' => 'vnvmeactivate',
    'repair' => 'vnvmerepair',
    'move-storage' => 'vnvmmove',
    'migrate-node' => 'vnvmmigrate',
);

sub operation_vmid {
    my ($vmid) = @_;
    die "Invalid VM ID\n" if !defined($vmid) || $vmid !~ /\A([1-9][0-9]{0,8})\z/;
    return $1; # Deliberately untaint the filesystem component under native Perl -T.
}

# Records without these fields come from older versions and cannot be released.
sub _operation_fields {
    my ($record, $task) = @_;
    return () if ($record->{schema} // '') ne $RECORD_SCHEMA
        || ($record->{operation_id} // '') !~ /\A[0-9a-f]{32}\z/
        || ($record->{config_digest} // '') !~ /\A[0-9a-f]{40}\z/;
    return (
        operation_id => $record->{operation_id},
        config_digest => $record->{config_digest},
        pid => $task->{pid},
        pstart => $task->{pstart},
    );
}

sub operation_report {
    my ($vmid) = @_;
    $vmid = operation_vmid($vmid);
    my $path = "$BUSY_DIR/$vmid.json";
    my $base = {vmid => 0 + $vmid, marker => $path, blocked => JSON::PP::true,
        state => 'requires-verification', read_only => JSON::PP::true,
        can_clear => JSON::PP::false, transfer_allowed => JSON::PP::false};
    if (index($BUSY_DIR, '/etc/pve/priv/') == 0) {
        for my $required ('/etc/pve', '/etc/pve/priv') {
            my @info = lstat($required);
            return {%$base, state => 'invalid', reason => 'Required cluster directory unavailable'}
                if !@info || !S_ISDIR($info[2]);
        }
    }
    my $parent = $BUSY_DIR;
    while ($parent ne '' && $parent ne '/') {
        my @info = lstat($parent);
        return {%$base, state => 'invalid', reason => 'Unsafe marker directory'}
            if (@info && !S_ISDIR($info[2])) || (!@info && !$!{ENOENT});
        $parent =~ s!/[^/]+$!!;
    }
    my @before = lstat($path);
    return {%$base, blocked => JSON::PP::false, state => 'clear'} if !@before && $!{ENOENT};
    return {%$base, state => 'invalid', reason => 'Cannot inspect marker'} if !@before;
    return {%$base, state => 'invalid', reason => 'Marker is not a bounded regular file'}
        if !S_ISREG($before[2]) || $before[7] > 65536;
    sysopen(my $fh, $path, O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
        or return {%$base, state => 'invalid', reason => 'Cannot open marker safely'};
    my @opened = stat($fh);
    if (!@opened || !S_ISREG($opened[2]) || $opened[0] != $before[0] || $opened[1] != $before[1]) {
        close($fh);
        return {%$base, state => 'invalid', reason => 'Marker changed while opening'};
    }
    my $raw = '';
    my $count = sysread($fh, $raw, 65537);
    my @after = stat($fh);
    close($fh);
    my @current = lstat($path);
    return {%$base, state => 'invalid', reason => 'Cannot read bounded marker'}
        if !defined($count) || $count > 65536 || $count != $before[7]
        || !@after || !@current || grep { $before[$_] != $opened[$_]
            || $before[$_] != $after[$_] || $before[$_] != $current[$_] } (0,1,2,7,9,10);
    my $record = eval { decode_json($raw) };
    return {%$base, state => 'invalid', reason => 'Invalid operation record'}
        if ref($record) ne 'HASH' || ref($record->{vmid}) || ($record->{vmid} // '') ne "$vmid"
        || ref($record->{action}) || !$WORKER_TYPES{$record->{action} // ''}
        || ref($record->{upid}) || length($record->{upid} // '') > 512;
    my $task = eval { scalar(PVE::Tools::upid_decode($record->{upid}, 1)) };
    return {%$base, state => 'invalid', reason => 'UPID does not identify this VM operation'}
        if ref($task) ne 'HASH' || ($task->{id} // '') ne "$vmid"
        || ($task->{type} // '') ne $WORKER_TYPES{$record->{action}}
        || ($task->{node} // '') !~ /\A[A-Za-z0-9][A-Za-z0-9_.-]{0,62}\z/;
    return {%$base, upid => $record->{upid}, action => $record->{action},
        _operation_fields($record, $task),
        node => $task->{node}, record_sha256 => sha256_hex($raw),
        reason => 'Inspect the native task log and backing volumes. Recovery release is held pending cluster transaction qualification.'};
}

sub assert_not_busy {
    my ($vmid) = @_;
    my $report = operation_report($vmid);
    # The operation itself may continue under its own record.
    my $own = $ENV{$OPERATION_ENV};
    return 1 if defined($own) && ($report->{operation_id} // '') eq $own;
    die "Virtual NVMe operation is in progress or needs recovery: $BUSY_DIR/$vmid.json. Recovery release is held pending cluster transaction qualification.\n"
        if $report->{blocked};
    return 1;
}

# Absence of a marker is observation, not permission to mutate.
# Admission stays closed until PVE::VirtualNVMe::Recovery is qualified on lab nodes
# (docs/VNVME_DURABLE_RECOVERY.md).
sub assert_mutation_admitted {
    die "Virtual NVMe mutation admission HOLD: durable recovery barrier is unqualified\n";
}

sub assert_transfer_admitted {
    die "Virtual NVMe transfer admission HOLD: cluster recovery transaction is unqualified\n";
}

sub _nvme_drive_paths {
    my ($args) = @_;
    my %paths;
    my $tokens = PVE::Tools::split_args($args // '');
    for (my $i = 0; $i < @$tokens - 1; $i++) {
        next if $tokens->[$i] ne '-drive';
        my $spec = $tokens->[++$i];
        next if $spec !~ /(?:^|,)id=nvm[0-9]+(?:,|$)/;
        next if $spec !~ /(?:^|,)file=([^,]+)/;
        $paths{$1} = 1;
    }
    return \%paths;
}

sub vm_has_virtual_nvme {
    my ($vmid) = @_;
    my $conf = PVE::QemuConfig->load_config($vmid);
    my $args = $conf->{args} // '';
    my $tokens = PVE::Tools::split_args($args);
    my $found = 0;
    for (my $i = 0; $i < @$tokens - 1; $i++) {
        $found = 1 if $tokens->[$i] eq '-device' && $tokens->[$i+1] =~ /^nvme-ns(?:,|$)/;
    }
    return 0 if !$found;
    return scalar(keys %{_nvme_drive_paths($args)}) ? 1 : 0;
}

sub managed_volids {
    my ($vmid) = @_;
    my $conf = PVE::QemuConfig->load_config($vmid);
    my $paths = _nvme_drive_paths($conf->{args} // '');
    return [] if !%$paths;

    my $storecfg = PVE::Storage::config();
    my (%seen, @volids);
    for my $slot (sort grep { /^unused[0-9]+$/ } keys %$conf) {
        my $volid = _volume_id($slot, $conf->{$slot});
        next if !$volid || $seen{$volid};
        my $path = eval { PVE::Storage::path($storecfg, $volid) };
        next if !$path || !$paths->{$path};
        $seen{$volid} = 1;
        push @volids, $volid;
    }
    my %resolved = map { scalar(PVE::Storage::path($storecfg, $_)) => 1 } @volids;
    for my $path (keys %$paths) {
        die "Virtual NVMe backing path has no matching unused volume: $path. Repair cloned/moved VM configuration before start.\n"
            if !$resolved{$path};
    }
    return \@volids;
}

sub activate_volids {
    my ($volids) = @_;
    return { activated => 0, volids => [], paths => [] } if !@$volids;
    assert_mutation_admitted();
    my $storecfg = PVE::Storage::config();
    PVE::Storage::activate_volumes($storecfg, $volids);
    my @paths;
    for my $volid (@$volids) {
        my $path = PVE::Storage::path($storecfg, $volid);
        push @paths, $path;
        die "backing path is still missing after activation: $path\n"
            if defined($path) && $path =~ m!^/dev/! && !-e $path;
    }
    return { activated => scalar(@$volids), volids => [@$volids], paths => \@paths };
}

sub activate_before_start {
    my ($vmid) = @_;
    assert_not_busy($vmid);
    return { managed => 0, activated => 0, volids => [], paths => [] }
        if !vm_has_virtual_nvme($vmid);

    log_event(
        'INFO', 'activation.pre-start.start', component => 'activation',
        requested_action => 'pre-start-activate', vmid => 0 + $vmid,
    );
    my $result = eval { activate_vm($vmid) };
    if (!$result) {
        my $error = $@ || 'unknown activation error';
        log_event(
            'ERROR', 'activation.pre-start.error', component => 'activation',
            requested_action => 'pre-start-activate', vmid => 0 + $vmid, error => "$error",
        );
        die "Virtual NVMe backing activation failed for VM $vmid: $error";
    }
    log_event(
        'INFO', 'activation.pre-start.finish', component => 'activation',
        requested_action => 'pre-start-activate', vmid => 0 + $vmid,
        activated => 0 + ($result->{activated} // 0),
    );
    return { managed => 1, %$result };
}

sub volids_for_slots {
    my ($vmid, $slots) = @_;
    my $conf = PVE::QemuConfig->load_config($vmid);
    my (@volids, %seen);
    for my $slot (@$slots) {
        die "invalid unused slot '$slot'\n" if $slot !~ /^unused[0-9]+$/;
        my $value = $conf->{$slot} // die "VM $vmid has no $slot volume\n";
        my $volid = _volume_id($slot, $value);
        next if !$volid || $seen{$volid}++;
        push @volids, $volid;
    }
    return \@volids;
}

sub activate_slots {
    my ($vmid, $slots) = @_;
    assert_not_busy($vmid);
    return activate_volids(volids_for_slots($vmid, $slots));
}

sub activate_vm {
    my ($vmid) = @_;
    assert_not_busy($vmid);
    return activate_volids(managed_volids($vmid));
}

sub local_vmids {
    my @vmids;
    for my $path (glob('/etc/pve/qemu-server/*.conf')) {
        push @vmids, $1 if $path =~ m!/([0-9]+)\.conf$!;
    }
    return \@vmids;
}

sub activate_all_local {
    my @results;
    my $errors = 0;
    for my $vmid (@{local_vmids()}) {
        my $result = eval { activate_vm($vmid) };
        if (!$result) {
            $errors++;
            push @results, { vmid => "$vmid", status => 'error', message => "$@" };
            next;
        }
        push @results, { vmid => "$vmid", status => 'ok', %$result };
    }
    return { status => $errors ? 'error' : 'ok', errors => $errors, results => \@results };
}

1;
