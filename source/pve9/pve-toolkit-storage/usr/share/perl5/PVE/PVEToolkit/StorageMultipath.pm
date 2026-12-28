package PVE::PVEToolkit::StorageMultipath;

# Read only the paths attributed to one visible volume by StorageComparison.
# Kernel access states do not prove that I/O succeeds or routes are independent.
use v5.36;
use JSON::PP;
use PVE::Tools qw(file_read_firstline);

my $JSON = JSON::PP->new->canonical;
my %ANA = (
    optimized => 'optimized', 'non-optimized' => 'nonoptimized',
    inaccessible => 'unavailable', 'persistent-loss' => 'unavailable', change => 'changing',
);
my %ALUA = (
    'active/optimized' => 'optimized', 'active/non-optimized' => 'nonoptimized',
    standby => 'standby', unavailable => 'unavailable', offline => 'unavailable',
    transitioning => 'changing',
);

# Ignore a partial sample, including a path that changes membership or state
# during the read. Keep the geometry and identity in the caller independent.
my sub sample($kind, $read, $details = undef) {
    my $first = $read->();
    return undef if !$first || !@$first || @$first > 64;
    my $second = $read->();
    return undef if !$second;
    my @timers = map { delete $_->{timeout} } @$first;
    my @again = map { delete $_->{timeout} } @$second;
    return undef if $JSON->encode($first) ne $JSON->encode($second);
    if ($details) {
        $details->{uuid} = $first->[0]->{map}->[1];
        if ($JSON->encode(\@timers) eq $JSON->encode(\@again)) {
            my @valid = sort { $a <=> $b } grep { defined($_) } @timers;
            $details->{timeouts} = \@valid if @valid;
        }
    }
    my $counts = { kind => $kind, map { $_ => 0 } qw(optimized nonoptimized standby unavailable changing unknown) };
    $counts->{$_->{state}}++ for @$first;
    return $counts;
}

# For namespace head nvmeSnN, the hidden disk below controller nvmeC is
# nvmeScCnN. N is a kernel instance, not the NSID. Verify both NSID and WWID.
my sub ana_path($dir, $id, $nsid) {
    my $address = file_read_firstline("$dir/nsid") // return undef;
    my $wwid = file_read_firstline("$dir/wwid") // return undef;
    return undef if $address ne "$nsid" || $wwid ne $id;
    my $state = file_read_firstline("$dir/ana_state") // '';
    return undef if (file_read_firstline("$dir/wwid") // '') ne $id;
    return $ANA{$state} // 'unknown';
}

sub nvme($sys, $dev, $id, $nsid, $controllers) {
    my ($head, $index) = $dev =~ /\A(nvme[0-9]+)n([0-9]+)\z/;
    return undef if !defined($index) || !defined($nsid) || keys(%$controllers) > 64;
    my @live = sort grep { $controllers->{$_}->{state} eq 'live' } keys %$controllers;
    return sample('nvme', sub {
        my @states;
        for my $name (@live) {
            my ($ctrl) = $name =~ /\Anvme([0-9]+)\z/;
            return undef if !defined($ctrl);
            my $dir = "$sys/class/nvme-fabrics/ctl/$name/${head}c${ctrl}n$index";
            my $state = ana_path($dir, $id, $nsid) // 'unknown';
            push @states, { state => $state };
        }
        return \@states;
    });
}

my sub entries($path) {
    opendir(my $dh, $path) or return undef;
    my @items;
    while (defined(my $entry = readdir($dh))) {
        next if $entry eq '.' || $entry eq '..';
        return undef if @items >= 64;
        push @items, $entry;
    }
    closedir($dh);
    return [sort @items];
}

my sub scsi_state($dir) {
    my $state = file_read_firstline("$dir/state") // '';
    return 'unavailable' if $state =~ /\A(?:offline|transport-offline|deleted)\z/;
    return 'changing' if $state eq 'blocked';
    return 'unknown' if $state ne 'running';
    return 'unknown' if (file_read_firstline("$dir/dh_state") // '') ne 'alua';
    return $ALUA{file_read_firstline("$dir/access_state") // ''} // 'unknown';
}

# A DM holder alone may be LVM, encryption or a partition. Prove one
# multipath map with exactly this slave set; never count foreign legs.
my sub dm_paths($sys, $id, $devices) {
    my ($map, @rows);
    for my $dev (@$devices) {
        return undef if $dev !~ /\Asd[a-z]+\z/;
        my $base = "$sys/block/$dev";
        my $holders = entries("$base/holders") // return undef;
        return undef if @$holders != 1 || $holders->[0] !~ /\Adm-[0-9]+\z/;
        $map //= $holders->[0];
        return undef if $map ne $holders->[0];
        my $state = scsi_state("$base/device");
        my $seconds = eval { file_read_firstline("$base/device/timeout") } // '';
        return undef if (file_read_firstline("$base/device/wwid") // '') ne $id;
        my $timeout = $seconds =~ /\A(?:0|[1-9][0-9]{0,9})\z/ && $seconds <= 2147483647
            ? int($seconds) : undef;
        push @rows, { state => $state, timeout => $timeout };
    }
    my $uuid = file_read_firstline("$sys/block/$map/dm/uuid") // return undef;
    return undef if $uuid !~ /\Ampath-[!-~]{1,512}\z/;
    my $slaves = entries("$sys/block/$map/slaves") // return undef;
    return undef if join(',', @$slaves) ne join(',', @$devices);
    $rows[0]->{map} = [$map, $uuid];
    return \@rows;
}

# Match the configured map WWID to the kernel DM UUID. SCSI device WWIDs
# can have a different representation. Never export either key or the alias.
sub policy($node) {
    require PVE::Multipath::Config;
    my $cfg = PVE::Multipath::Config::read_config();
    return undef if keys($cfg->{ids}->%*) > 4096;
    my $entries = {};
    for my $wwid (PVE::Multipath::Config::wwids_for_node($cfg, $node)->@*) {
        my $config = $cfg->{ids}->{$wwid};
        my $expected = $config->{'paths-expected'} // '';
        my $retry = $config->{'no-path-retry'} // '';
        my $entry = {};
        $entry->{expected} = int($expected) if $expected =~ /\A[1-9][0-9]{0,8}\z/;
        $entry->{retry} = "$retry" if $retry =~ /\A(?:fail|queue|[0-9]{1,9})\z/;
        $entries->{"mpath-$wwid"} = $entry if keys(%$entry);
    }
    return $entries;
}

sub scsi($sys, $id, $legs, $policy = undef) {
    return undef if !$legs || !@$legs || @$legs > 64;
    my @devices = sort @$legs;
    my $details = {};
    my $access = sample('dm', sub { return dm_paths($sys, $id, \@devices) }, $details) // return undef;
    my $result = { access => $access };
    $result->{command_seconds} = $details->{timeouts} if $details->{timeouts};
    if ($policy && (my $config = $policy->{$details->{uuid}})) {
        $result->{dm_policy} = $config;
    }
    return $result;
}

1;
