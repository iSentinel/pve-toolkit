package PVE::PVEToolkit::StoragePaths;

# Shared part of the two storage types of PVE Toolkit:
#   pvetk-nvme-rdma  - NVMe over RDMA  (PVE::Storage::Custom::PVEToolkitNVMeRDMA)
#   pvetk-iser       - iSCSI over RDMA (PVE::Storage::Custom::PVEToolkitISER)
#
# How a lost connection comes back:
#   1. The kernel keeps trying to restore a path that it still knows.
#   2. pvestatd asks every storage for its status about every ten seconds.
#      A path that the kernel no longer knows is connected again then.
#   3. At boot, pve-toolkit-storage-connect.service connects all paths before
#      guests start, and waits for them for a limited time.
#
# A connection attempt over RDMA can hang in the kernel. It therefore always
# runs in its own service, pve-toolkit-storage-connect@<storage>.service, and
# never inside pvestatd or an API worker.
#
# A storage type has to provide these methods:
#   path_states($scfg)      - [{ portal, state }], state: live, waiting, missing
#   prepare($scfg)          - check the node and load drivers, die with a reason
#   connect_path($scfg, $portal) - connect one path, die with a reason
#   volume_ids($scfg)       - sorted list of the world wide names of the volumes
#   is_enabled()            - false when the type is switched off on this node
#
# PVE::Storage loads the storage types and through them this file, so this
# file only calls PVE::Storage and does not load it.

use v5.36;

use Digest::SHA qw(sha256_hex);
use Fcntl qw(:flock F_SETFD);
use File::Path qw(make_path);
use JSON::PP;

use PVE::Cluster;
use PVE::INotify;
use PVE::Tools qw(file_get_contents file_set_contents run_command);

our $RUN_DIR = '/run/pve-toolkit-storage';
our $CLUSTER_DIR = '/etc/pve/nodes';
# The cluster file system keeps its data here, also while it is not running.
our $CLUSTER_DB = '/var/lib/pve-cluster/config.db';
our $SERVICE = 'pve-toolkit-storage-connect';
# Seconds before a failed path is tried again.
our $RETRY_AFTER = 60;
# Seconds a caller waits for the first connection of a storage.
our $START_WAIT = 45;
# Seconds that guests wait at boot for the paths of all storages.
our $BOOT_WAIT = 90;

my %TYPES = ('pvetk-nvme-rdma' => 1, 'pvetk-iser' => 1);
my $JSON = JSON::PP->new->canonical->utf8;

# Read a small JSON object. A missing or damaged file counts as empty.
my sub read_object($file) {
    my $data = eval { $JSON->decode(file_get_contents($file)) };
    return ref($data) eq 'HASH' ? $data : {};
}

# Storages of both types that are switched on for this node: { id => scfg }.
sub local_storages($config = undef) {
    my $ids = ($config // PVE::Storage::config())->{ids};
    my $node = PVE::INotify::nodename();
    return {
        map { $_ => $ids->{$_} } grep {
            my $scfg = $ids->{$_};
            $TYPES{ $scfg->{type} }
                && !$scfg->{disable}
                && (!$scfg->{nodes} || $scfg->{nodes}->{$node})
        } keys %$ids
    };
}

# --- Results of connection attempts: { portal => { time, error } } ---

my sub result_file($storeid) { return "$RUN_DIR/$storeid.json" }

sub read_results($storeid) { return read_object(result_file($storeid)) }

sub clear_results($storeid) { unlink(result_file($storeid)); return }

my sub save_result($storeid, $portal, $error) {
    my $results = read_results($storeid);
    delete $results->{$portal};
    $results->{$portal} = { time => time(), error => $error } if defined($error);
    file_set_contents(result_file($storeid), $JSON->encode($results));
    return;
}

# True while a failed path has to wait for its next attempt.
my sub is_waiting($result) {
    return 0 if !$result;
    my $age = time() - $result->{time};
    # A clock that was set back must not stop the attempts.
    return $age >= 0 && $age < $RETRY_AFTER;
}

# --- Connecting ---

sub assert_rdma_device($sysfs) {
    my @devices = glob("$sysfs/class/infiniband/*");
    die "this node has no RDMA device\n" if !@devices;
    return;
}

sub has_live($states) { return scalar(grep { $_->{state} eq 'live' } @$states) ? 1 : 0 }

my sub due_portals($storeid, $states) {
    my $results = read_results($storeid);
    return [map { $_->{portal} }
        grep { $_->{state} eq 'missing' && !is_waiting($results->{ $_->{portal} }) } @$states];
}

# Start the connect service. $wait is the time in seconds to wait for its end,
# 0 returns at once. A service that already runs is not started twice.
my sub start_service($storeid, $wait) {
    my $unit = "$SERVICE\@$storeid.service";
    my @options = $wait ? () : ('--no-block');
    # The state of the paths decides about success, not the exit code.
    eval {
        run_command(
            ['systemctl', 'start', @options, $unit],
            timeout => $wait || 10,
            errfunc => sub { },
        );
    };
    return;
}

my sub failure_reason($storeid, $states) {
    my $results = read_results($storeid);
    my @reasons;
    for my $path (@$states) {
        my $portal = $path->{portal};
        my $error = $path->{state} eq 'waiting' ? 'the kernel is restoring the connection'
            : $results->{$portal} ? $results->{$portal}->{error}
            : 'not connected, an attempt is running';
        push @reasons, "$portal: $error";
    }
    return join('; ', @reasons);
}

# Called through activate_storage of both types. Dies when no path works.
sub activate($class, $storeid, $scfg, $cache) {
    my $states = $class->path_states($scfg);
    my $live = has_live($states);
    # A status pass of pvestatd must stay short. With one working path there
    # is no reason to wait either.
    my $wait = $live || ($cache && $cache->{status_only}) ? 0 : $START_WAIT;
    if (due_portals($storeid, $states)->@*) {
        start_service($storeid, $wait);
        $states = $class->path_states($scfg) if $wait;
    }
    return if $live || has_live($states);
    die "no working path - " . failure_reason($storeid, $states) . "\n";
}

# Run $code while no other storage of this node connects a path.
sub run_alone($code) {
    # No storage name starts with a dot, so the file belongs to no storage.
    open(my $lock, '>>', "$RUN_DIR/.connect.lock") or die "cannot open lock file - $!\n";
    flock($lock, LOCK_EX) or die "cannot lock - $!\n";
    $code->();
    return;
}

# Try all missing paths of one storage. Runs inside the connect service.
sub connect_storage($storeid) {
    make_path($RUN_DIR, { mode => 0700 });
    open(my $lock, '>>', "$RUN_DIR/$storeid.lock") or die "cannot open lock file - $!\n";
    # A command that hangs in the kernel outlives this process and keeps the
    # lock, so that such commands do not pile up.
    fcntl($lock, F_SETFD, 0) or die "cannot set lock flags - $!\n";
    flock($lock, LOCK_EX | LOCK_NB) or die "an earlier connection attempt still hangs\n";

    my $scfg = local_storages()->{$storeid}
        // die "storage '$storeid' is not a Toolkit storage of this node\n";
    my $class = PVE::Storage::Plugin->lookup($scfg->{type});
    my $portals = due_portals($storeid, $class->path_states($scfg));
    return 1 if !@$portals;
    eval { $class->prepare($scfg) };
    my $not_ready = $@;
    # The preparation can find more portals of the storage system.
    $portals = due_portals($storeid, $class->path_states($scfg)) if !$not_ready;
    my $failed = 0;
    for my $portal (@$portals) {
        eval { $class->connect_path($scfg, $portal) } if !$not_ready;
        my $error = $not_ready || $@ || undef;
        if (defined($error)) {
            $error =~ s/\s+/ /g;
            $error =~ s/ $//;
            warn "$storeid: $portal: $error\n";
            $failed = 1;
        }
        save_result($storeid, $portal, $error);
    }
    return !$failed;
}

# True when every path of a storage works.
my sub is_complete($scfg) {
    my $states = PVE::Storage::Plugin->lookup($scfg->{type})->path_states($scfg);
    return @$states && !grep { $_->{state} ne 'live' } @$states;
}

# Time between two looks at the paths while the node starts.
sub pause() { sleep(5); return }

# Connect all storages at boot. Returns the storages that are not complete
# when the time is over. Guests start in any case.
sub connect_all() {
    my $storages = local_storages();
    # Do not wait for a type that is switched off on this node.
    delete $storages->@{ grep {
        !PVE::Storage::Plugin->lookup($storages->{$_}->{type})->is_enabled()
    } keys %$storages };
    my $deadline = time() + $BOOT_WAIT;
    while (1) {
        delete $storages->@{ grep { is_complete($storages->{$_}) } keys %$storages };
        return [sort keys %$storages] if !%$storages || time() >= $deadline;
        for my $storeid (sort keys %$storages) {
            # Networks and storage systems may still be starting, so a failed
            # path is tried again without the usual pause.
            clear_results($storeid);
            my $scfg = $storages->{$storeid};
            my $states = PVE::Storage::Plugin->lookup($scfg->{type})->path_states($scfg);
            # The kernel itself restores a path that it still knows.
            start_service($storeid, 0) if due_portals($storeid, $states)->@*;
        }
        pause();
    }
}

# --- Checks before a storage is added ---

my sub node_file($node) { return "$CLUSTER_DIR/$node/pve-toolkit-storage.json" }

# Tell the other nodes that this node has the package, and which volumes it
# sees: { storages => { id => [world wide names] } }.
sub register_node($storeid = undef, $volumes = undef) {
    my $file = node_file(PVE::INotify::nodename());
    my $old = -e $file ? $JSON->encode(read_object($file)) : '';
    my $data = read_object($file);
    $data->{storages} //= {};
    $data->{storages}->{$storeid} = $volumes if defined($storeid);
    my $new = $JSON->encode($data);
    # Every write is sent to all nodes, so write only when something changed.
    file_set_contents($file, $new) if $new ne $old;
    return;
}

# Withdraw this node before the package is removed. Dies when a storage still
# needs the package or when the cluster configuration cannot be read. Storages
# are added under the same lock, so none can appear between check and withdrawal.
sub unregister_node() {
    # PVE was never started here, for example in a container.
    return if !-e $CLUSTER_DB;
    PVE::Cluster::check_cfs_is_mounted();
    PVE::Storage::lock_storage_config(
        sub {
            PVE::Cluster::cfs_update(1);
            my $ids = PVE::Storage::config()->{ids};
            my @used = grep { $TYPES{ $ids->{$_}->{type} } } sort keys %$ids;
            die "these storages need the package: " . join(', ', @used)
                . ". Remove them in Datacenter > Storage first. Their data is not deleted.\n"
                if @used;
            my $file = node_file(PVE::INotify::nodename());
            unlink($file) or $!{ENOENT} or die "cannot remove '$file' - $!\n";
        },
        'the package cannot be withdrawn from the cluster',
    );
    return;
}

# Nodes that do not have this package.
sub missing_nodes() {
    my $nodes = PVE::Cluster::get_nodelist();
    return [grep { !-e node_file($_) } sort @$nodes];
}

# Nodes that see other volumes behind a storage than this list.
sub differing_nodes($storeid, $scfg, $volumes) {
    my $mine = join(' ', @$volumes);
    my $nodes = PVE::Cluster::get_nodelist();
    my @res;
    for my $node (sort @$nodes) {
        next if $scfg->{nodes} && !$scfg->{nodes}->{$node};
        my $other = read_object(node_file($node))->{storages}->{$storeid} // next;
        push @res, $node if join(' ', @$other) ne $mine;
    }
    return \@res;
}

# $key is the setting that names the storage system: subsysnqn or target.
sub assert_can_add($storeid, $scfg, $key) {
    my $ids = PVE::Storage::config()->{ids};
    for my $other (sort keys %$ids) {
        next if $other eq $storeid;
        die "storage '$other' already uses '$scfg->{$key}'\n"
            if ($ids->{$other}->{$key} // '') eq $scfg->{$key};
    }
    # A node without this package does not know the storage type. It would drop
    # the storage from the cluster configuration at its next change.
    my $missing = missing_nodes();
    die "package pve-toolkit-storage is missing on: " . join(', ', @$missing)
        . ". Install it on every node of the cluster. If it is installed there, run"
        . " 'systemctl start $SERVICE.service' on that node.\n"
        if @$missing;
    return;
}

# --- Report for the API ---

# A current set is meaningful only for the same storage, type and target.
# A missing identity must not turn a partial set into an apparent match.
my sub volume_evidence($class, $storeid, $scfg) {
    my $target = $scfg->{type} eq 'pvetk-iser' ? $scfg->{target} : $scfg->{subsysnqn};
    return {} if !defined($target) || !length($target);
    my $ids = $class->comparison_ids($scfg);
    return {} if ref($ids) ne 'ARRAY' || @$ids > 4096;
    return { volumes => 0 } if !@$ids;
    my %seen;
    for my $id (@$ids) {
        return {} if !defined($id) || ref($id) || $id !~ /\A[!-~]{1,512}\z/ || $seen{$id}++;
    }
    my $key = [$storeid, $scfg->{type}, $target, [sort @$ids]];
    return { volumes => scalar(@$ids), wwid_set => sha256_hex($JSON->encode($key)) };
}

# Only read the local kernel and the same config snapshot that supplied the
# digest. Never consult or refresh the cluster's last-published volume lists.
sub comparison($allowed) {
    my $config = PVE::Storage::config();
    my $storages = local_storages($config);
    my @rows;
    for my $storeid (sort keys %$storages) {
        next if !$allowed->($storeid);
        my $scfg = $storages->{$storeid};
        my $class = PVE::Storage::Plugin->lookup($scfg->{type});
        my $states = $class->path_states($scfg);
        my $evidence = {};
        if ($class->is_enabled() && has_live($states) && $config->{digest}) {
            $evidence = eval { volume_evidence($class, $storeid, $scfg) } // {};
            # A path can disappear while sysfs is being enumerated.
            my $after = $class->path_states($scfg);
            $evidence = {} if $JSON->encode($after) ne $JSON->encode($states);
            $states = $after;
        }
        for my $path (@$states) {
            my $row = { storage => $storeid, type => $scfg->{type}, %$path, %$evidence };
            $row->{config_digest} = $config->{digest} if $config->{digest};
            push @rows, $row;
        }
    }
    return \@rows;
}

# One row for each path of the Toolkit storages of this node.
sub report() {
    my $storages = local_storages();
    my @rows;
    for my $storeid (sort keys %$storages) {
        my $scfg = $storages->{$storeid};
        my $class = PVE::Storage::Plugin->lookup($scfg->{type});
        my $results = read_results($storeid);
        my $states = $class->path_states($scfg);
        my $volumes = has_live($states) ? $class->volume_ids($scfg) : undef;
        my %common = (storage => $storeid, type => $scfg->{type});
        if ($volumes) {
            $common{volumes} = scalar(@$volumes);
            $common{differs} = differing_nodes($storeid, $scfg, $volumes);
        }
        for my $path (@$states) {
            my $error = $path->{state} eq 'live' ? undef : $results->{ $path->{portal} }->{error};
            push @rows, { %common, %$path, defined($error) ? (error => $error) : () };
        }
    }
    return \@rows;
}

# Common part of the status method: (total, free, used, active).
sub status($class, $storeid, $scfg) {
    return (0, 0, 0, 0) if !has_live($class->path_states($scfg));
    eval { register_node($storeid, $class->volume_ids($scfg)) if $> == 0 };
    warn "cannot publish the volumes of storage '$storeid' - $@" if $@;
    return (0, 0, 0, 1);
}

1;
