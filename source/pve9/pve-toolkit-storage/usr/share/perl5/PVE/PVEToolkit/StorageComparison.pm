package PVE::PVEToolkit::StorageComparison;

# On-demand observation only. No plugin status, activation, discovery, or
# commands. The ordinary inventory and pvestatd never use this code.
use v5.36;

use Digest::SHA qw(sha256_hex);
use JSON::PP;
use PVE::INotify;
use PVE::ISCSI::Topology;
use PVE::NVMeOF;
use PVE::PVEToolkit::StorageMultipath;
use PVE::Tools qw(file_read_firstline);

our $SYSFS = '/sys';
my $JSON = JSON::PP->new->canonical->utf8;
my %SAN = map { $_ => 1 } qw(nvmeof iscsi pvetk-nvme-rdma pvetk-iser);

# Geometry is independent of identity. Preserve a valid WWID even when
# sysfs cannot supply the queue limits. Linux reports size in 512-byte sectors.
my sub geometry($dev) {
    my $base = "$SYSFS/block/$dev";
    my $size = file_read_firstline("$base/size");
    my $logical = file_read_firstline("$base/queue/logical_block_size");
    my $physical = file_read_firstline("$base/queue/physical_block_size");
    return {} if !defined($size) || $size !~ /\A[1-9][0-9]{0,16}\z/;
    for my $bytes ($logical, $physical) {
        return {} if !defined($bytes) || $bytes !~ /\A[1-9][0-9]{2,6}\z/;
        return {} if $bytes < 512 || ($bytes & ($bytes - 1));
    }
    return {} if $physical < $logical || $size % ($logical / 512);
    return { sectors => "$size", logical => int($logical), physical => int($physical) };
}

# Keep layout entries in WWID order so a device rename does not cause
# a mismatch and swapping two equal-sized LUN numbers is still visible.
my sub evidence($storeid, $scfg, $volumes) {
    return {} if !defined($volumes);
    my $target = $scfg->{subsysnqn} // $scfg->{target};
    return {} if !defined($target) || !length($target);
    my @ids = sort keys %$volumes;
    return { volumes => 0 } if !@ids;
    return {} if @ids > 4096 || grep { $_ !~ /\A[!-~]{1,512}\z/ } @ids;
    my $key = [$storeid, $scfg->{type}, $target, \@ids];
    my $result = { volumes => scalar(@ids), wwid_set => sha256_hex($JSON->encode($key)) };
    $result->{layout} = [map { $volumes->{$_} } @ids] if @ids <= 256;
    return $result;
}

# One path per configured address and service port. A controller with the
# right NQN on another transport cannot supply the missing path.
my sub nvme_paths($scfg) {
    my $transport = $scfg->{type} eq 'nvmeof' ? 'tcp' : 'rdma';
    my $all = PVE::NVMeOF::controllers();
    my %controllers;
    my $mixed = 0;
    for my $name (keys %$all) {
        my $ctrl = $all->{$name};
        next if $ctrl->{subsystem} ne $scfg->{subsysnqn};
        if ($ctrl->{transport} ne $transport) { $mixed = 1; next; }
        $controllers{$name} = $ctrl;
    }
    my (@paths, %used);
    for my $path (PVE::NVMeOF::storage_paths($scfg)->@*) {
        my $name = PVE::NVMeOF::path_controller(\%controllers, $path);
        my $state = !defined($name) ? 'missing'
            : $controllers{$name}->{state} eq 'live' ? 'live' : 'waiting';
        $used{$name} = 1 if defined($name);
        push @paths, { portal => PVE::NVMeOF::format_path($path), state => $state };
    }
    # Namespace heads cover the whole subsystem. Extra controllers make
    # attribution to the configured paths ambiguous.
    my $ambiguous = $mixed || scalar(keys %used) != scalar(keys %controllers);
    return { paths => \@paths, controllers => \%controllers, ambiguous => $ambiguous ? 1 : 0 };
}

# Keep observations independent of the identity comparison. One anonymous
# sample per live controller or session, never joined to iSER by portal order.
my sub timeouts($snapshot) {
    my $nvme = $snapshot->{controllers};
    my $items = $nvme // $snapshot->{sessions};
    return undef if !keys(%$items) || keys(%$items) > 64;
    my @fields = $nvme ? qw(ctrl_loss_tmo fast_io_fail_tmo reconnect_delay) : qw(recovery_tmo);
    my @samples;
    for my $key (sort keys %$items) {
        next if $nvme && $items->{$key}->{state} ne 'live';
        return undef if $nvme && $key !~ /\Anvme[0-9]{1,10}\z/;
        my $dir = $nvme ? "$SYSFS/class/nvme-fabrics/ctl/$key" : "$SYSFS/class/iscsi_session/session$key";
        my $sample = {};
        for my $field (@fields) {
            my $value = eval { file_read_firstline("$dir/$field") } // next;
            if ($field ne 'reconnect_delay' && ($value eq 'off' || $value eq '-1')) {
                $sample->{$field} = 'off';
            } elsif ($value =~ /\A(?:0|[1-9][0-9]{0,9})\z/ && $value <= 2147483647) {
                $sample->{$field} = "$value" if $value || $field ne 'reconnect_delay';
            }
        }
        push @samples, $sample;
    }
    return @samples ? \@samples : undef;
}

my sub io_policy($dev, $nqn) {
    my ($number) = $dev =~ /\Anvme([0-9]{1,10})n[0-9]+\z/;
    return undef if !defined($number);
    my $base = "$SYSFS/class/nvme-subsystem/nvme-subsys$number";
    return undef if (file_read_firstline("$base/subsysnqn") // '') ne $nqn;
    my $policy = file_read_firstline("$base/iopolicy") // '';
    return undef if $policy !~ /\A(?:numa|round-robin|queue-depth)\z/;
    return undef if (file_read_firstline("$base/iopolicy") // '') ne $policy;
    return undef if (file_read_firstline("$base/subsysnqn") // '') ne $nqn;
    return $policy;
}

my sub nvme_volumes($scfg, $controllers) {
    my $namespaces = PVE::NVMeOF::namespaces($scfg->{subsysnqn});
    return undef if keys(%$namespaces) > 4096;
    my %volumes;
    for my $dev (keys %$namespaces) {
        return undef if $dev !~ /\Anvme[0-9]+n[0-9]+\z/;
        my $id = $namespaces->{$dev}->{wwid};
        return undef if !defined($id) || exists($volumes{$id});
        my $info = geometry($dev);
        my $nsid = file_read_firstline("$SYSFS/block/$dev/nsid");
        $info->{address} = int($nsid) if defined($nsid) && $nsid =~ /\A[1-9][0-9]{0,9}\z/
            && $nsid < 4294967295;
        if (keys(%$namespaces) <= 256 && keys(%$namespaces) * keys(%$controllers) <= 2048) {
            my $access = eval {
                PVE::PVEToolkit::StorageMultipath::nvme($SYSFS, $dev, $id, $info->{address}, $controllers);
            };
            $info->{access} = $access if $access;
            my $policy = $info->{address} ? eval { io_policy($dev, $scfg->{subsysnqn}) } : undef;
            $info->{iopolicy} = $policy if defined($policy);
        }
        # A namespace head can be reused while reading the queue limits.
        my $current = PVE::NVMeOF::namespace_wwid($dev);
        return undef if !defined($current) || $current ne $id;
        $volumes{$id} = $info;
    }
    return \%volumes;
}

# The PVE topology includes TCP and iSER sessions for the same IQN.
# Resolve the host driver before accepting any LUN from a session.
my sub scsi_paths($scfg, $class) {
    my $iser = $scfg->{type} eq 'pvetk-iser';
    my $sessions = PVE::ISCSI::Topology::sessions($SYSFS);
    my (@paths, %live);
    for my $sid (sort keys %$sessions) {
        my $session = $sessions->{$sid};
        next if $session->{target} ne $scfg->{target};
        die "invalid session\n" if $sid !~ /\A[0-9]+\z/;
        my $link = readlink("$SYSFS/class/iscsi_session/session$sid") // '';
        my ($host) = $link =~ m!/(host[0-9]+)/session!;
        die "unknown session host\n" if !defined($host);
        my $driver = file_read_firstline("$SYSFS/class/scsi_host/$host/proc_name") // '';
        die "unknown session driver\n" if $driver eq '';
        next if $iser && $driver !~ /iser/;
        next if !$iser && $driver ne 'iscsi_tcp';
        my $state = $session->{state} eq 'LOGGED_IN' ? 'live' : 'waiting';
        $live{$sid} = $session if $state eq 'live';
        # Count sessions separately even if the same portal is used twice.
        push @paths, { portal => "session$sid", state => $state };
    }
    my $paths = $iser ? $class->path_states($scfg) : \@paths;
    return { paths => $paths, sessions => \%live };
}

my sub scsi_volumes($sessions, $policy) {
    my (%volumes, %legs);
    my $count = 0;
    for my $session (values %$sessions) {
        my $devices = $session->{devices};
        for my $dev (keys %$devices) {
            return undef if ++$count > 4096 || $dev !~ /\Asd[a-z]+\z/;
            my $id = file_read_firstline("$SYSFS/block/$dev/device/wwid") // return undef;
            my $info = geometry($dev);
            my $lun = $devices->{$dev}->{lun};
            $info->{address} = int($lun) if defined($lun) && $lun =~ /\A[0-9]{1,15}\z/;
            my $current = file_read_firstline("$SYSFS/block/$dev/device/wwid");
            return undef if !defined($current) || $current ne $id;
            # Multiple paths to one volume must agree on its LUN and geometry.
            if (exists($volumes{$id}) && $JSON->encode($volumes{$id}) ne $JSON->encode($info)) {
                return undef;
            }
            $volumes{$id} = $info;
            push $legs{$id}->@*, $dev;
        }
    }
    if (keys(%volumes) <= 256 && $count <= 2048) {
        for my $id (keys %volumes) {
            my $details = eval { PVE::PVEToolkit::StorageMultipath::scsi($SYSFS, $id, $legs{$id}, $policy) };
            $volumes{$id} = { $volumes{$id}->%*, %$details } if $details;
        }
    }
    return \%volumes;
}

my sub observe($base, $scfg, $class, $dm) {
    my $nvme = $scfg->{type} eq 'nvmeof' || $scfg->{type} eq 'pvetk-nvme-rdma';
    my $read = sub { return $nvme ? nvme_paths($scfg) : scsi_paths($scfg, $class) };
    my $before = $read->();
    my $data = {};
    if (!$before->{ambiguous} && $base->{config_digest} &&
        grep { $_->{state} eq 'live' } $before->{paths}->@*) {
        my $policy = timeouts($before);
        my $volumes = eval { $nvme ? nvme_volumes($scfg, $before->{controllers})
            : scsi_volumes($before->{sessions}, $dm) };
        $data = evidence($base->{storage}, $scfg, $volumes);
        my $check = timeouts($before);
        my $after = $read->();
        if ($JSON->encode($before) ne $JSON->encode($after)) {
            $data = {};
        } elsif ($policy && $check && $JSON->encode($policy) eq $JSON->encode($check)) {
            $data->{timeouts} = $policy;
        }
        $before = $after;
    }
    my $timeouts = delete $data->{timeouts};
    my $layout = delete $data->{layout};
    my @rows = map { { %$base, %$_, %$data } } $before->{paths}->@*;
    return [{ %$base, observation => 'empty' }] if !@rows;
    $rows[0]->{timeouts} = $timeouts if $timeouts;
    $rows[0]->{layout} = $layout if $layout;
    return \@rows;
}

my sub verify_policy($node, $dm, $rows) {
    my $again = eval { PVE::PVEToolkit::StorageMultipath::policy($node) };
    return if $again && $JSON->encode($dm) eq $JSON->encode($again);
    for my $row (@$rows) {
        delete $_->{dm_policy} for @{ $row->{layout} // [] };
    }
}

# Plugin registration is local. Do not ask third-party plugins to execute
# any methods to establish presence. Isolate failures to one storage.
sub report($allowed, $audit = 0) {
    my $config = PVE::Storage::config();
    my $node = PVE::INotify::nodename();
    my %plugins = map { $_ => 1 } PVE::Storage::Plugin->lookup_types()->@*;
    my ($dm, $checked);
    my @rows;
    for my $id (sort keys $config->{ids}->%*) {
        my $scfg = $config->{ids}->{$id};
        next if $scfg->{disable} || ($scfg->{nodes} && !$scfg->{nodes}->{$node});
        next if !$allowed->($id);
        my $type = $scfg->{type};
        my $plugin = $plugins{$type} ? 'registered' : 'missing';
        my $base = { storage => $id, type => $type, plugin => $plugin };
        $base->{config_digest} = $config->{digest} if $config->{digest};
        if (!$SAN{$type} || !$plugins{$type}) { push @rows, $base; next; }
        my $report = eval {
            my $class = PVE::Storage::Plugin->lookup($type);
            if ($type eq 'pvetk-iser' && !$class->is_enabled()) {
                [{ %$base, observation => 'disabled' }];
            } else {
                if ($audit && !$checked && ($type eq 'iscsi' || $type eq 'pvetk-iser')) {
                    $checked = 1;
                    $dm = eval { PVE::PVEToolkit::StorageMultipath::policy($node) };
                }
                observe($base, $scfg, $class, $dm);
            }
        };
        push @rows, @{ $report // [{ %$base, observation => 'unknown' }] };
    }
    verify_policy($node, $dm, \@rows) if $dm;
    return \@rows;
}

1;
