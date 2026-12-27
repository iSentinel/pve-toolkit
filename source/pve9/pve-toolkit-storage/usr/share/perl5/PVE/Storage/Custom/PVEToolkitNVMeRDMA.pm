package PVE::Storage::Custom::PVEToolkitNVMeRDMA;

# Storage type "pvetk-nvme-rdma": connects an NVMe subsystem over RDMA.
#
# PVE itself connects NVMe over TCP only. This class keeps everything that does
# not depend on the network from the PVE class and replaces the connection
# part. The volumes are used through LVM, so the type offers no content itself.

use v5.36;

use PVE::JSONSchema;
use PVE::NVMeOF;
use PVE::PVEToolkit::StoragePaths;
use PVE::Storage::Plugin;
use PVE::Tools qw(run_command);

use base qw(PVE::Storage::NVMeOFPlugin);

push @PVE::Storage::Plugin::SHARED_STORAGE, 'pvetk-nvme-rdma';

# Longest time in seconds for one connection attempt. A working path needs far
# less. The kernel connects only one NVMe path of the node at a time, and a dead
# path would hold up all others for more than a minute.
our $CONNECT_TIMEOUT = 10;

sub api { return 17 }

sub type { return 'pvetk-nvme-rdma' }

sub plugindata {
    return {
        content => [{ none => 1 }, { none => 1 }],
        'isolate-properties' => 1,
        'advanced-properties' => { 'fast-io-fail-tmo' => 1 },
        'sensitive-properties' => {},
        meta => { 'display-name' => 'NVMe/RDMA (PVE Toolkit)' },
    };
}

sub properties {
    my $properties = PVE::Storage::NVMeOFPlugin::properties();
    $properties->{portals}->{description} =
        'RDMA portals of the NVMe subsystem, as IPv4 or bracketed IPv6 addresses with an'
        . ' optional port (default 4420). List every path.';
    return $properties;
}

sub options {
    return {
        subsysnqn => { fixed => 1 },
        portals => {},
        'fast-io-fail-tmo' => { optional => 1 },
        nodes => { optional => 1 },
        disable => { optional => 1 },
    };
}

sub on_add_hook($class, $storeid, $scfg, %param) {
    $class->SUPER::on_add_hook($storeid, $scfg, %param);
    PVE::PVEToolkit::StoragePaths::assert_can_add($storeid, $scfg, 'subsysnqn');
    PVE::PVEToolkit::StoragePaths::clear_results($storeid);
    return;
}

# RDMA controllers of the subsystem that the kernel knows.
my sub rdma_controllers($scfg) {
    my $all = PVE::NVMeOF::controllers();
    return {
        map { $_ => $all->{$_} } grep {
            $all->{$_}->{subsystem} eq $scfg->{subsysnqn} && $all->{$_}->{transport} eq 'rdma'
        } keys %$all
    };
}

sub path_states($class, $scfg) {
    my $controllers = rdma_controllers($scfg);
    my @states;
    for my $path (PVE::NVMeOF::storage_paths($scfg)->@*) {
        my $name = PVE::NVMeOF::path_controller($controllers, $path);
        my $state = !defined($name) ? 'missing'
            : $controllers->{$name}->{state} eq 'live' ? 'live'
            : 'waiting';
        push @states, { portal => PVE::NVMeOF::format_path($path), state => $state };
    }
    return \@states;
}

sub is_enabled($class) { return 1 }

sub prepare($class, $scfg) {
    run_command(['modprobe', 'nvme-rdma'], timeout => 30);
    # Also checks that nvme-cli and native NVMe multipath are available.
    PVE::NVMeOF::assert_support();
    PVE::PVEToolkit::StoragePaths::assert_rdma_device($PVE::NVMeOF::SYSFS);
    return;
}

sub connect_path($class, $scfg, $portal) {
    my $path = PVE::NVMeOF::parse_portal($portal);
    my $host = PVE::NVMeOF::host_identity();
    my @command = (
        $PVE::NVMeOF::NVME, 'connect', '--transport=rdma',
        '--nqn', $scfg->{subsysnqn},
        '--traddr', $path->{traddr},
        '--trsvcid', $path->{trsvcid},
        '--hostnqn', $host->{nqn},
        '--hostid', $host->{id},
        # Never give up: the path returns by itself after any outage.
        '--ctrl-loss-tmo=-1',
        '--fast_io_fail_tmo', $scfg->{'fast-io-fail-tmo'} // 120,
    );
    # Wait for the turn here, so that the time limit covers only this attempt.
    PVE::PVEToolkit::StoragePaths::run_alone(sub {
        run_command(\@command, timeout => $CONNECT_TIMEOUT, errmsg => 'nvme connect');
    });
    # nvme-cli can report success without a connection.
    die "no controller appeared\n"
        if !defined(PVE::NVMeOF::path_controller(rdma_controllers($scfg), $path));
    return;
}

# Namespace heads belong to an NQN, not to one controller. Do not
# attribute a mixed TCP/RDMA inventory to the configured RDMA paths.
sub comparison_ids($class, $scfg) {
    for my $controller (values PVE::NVMeOF::controllers()->%*) {
        next if $controller->{subsystem} ne $scfg->{subsysnqn};
        return undef if $controller->{transport} ne 'rdma';
    }
    return $class->volume_ids($scfg);
}

sub volume_ids($class, $scfg) {
    return [sort map { $_->{wwid} } values PVE::NVMeOF::namespaces($scfg->{subsysnqn})->%*];
}

# The connection is checked and restored in activate_storage.
sub check_connection($class, $storeid, $scfg, @) { return 1 }

sub activate_storage($class, $storeid, $scfg, $cache = undef, @) {
    return PVE::PVEToolkit::StoragePaths::activate($class, $storeid, $scfg, $cache);
}

sub status($class, $storeid, $scfg, $cache = undef, @) {
    return PVE::PVEToolkit::StoragePaths::status($class, $storeid, $scfg);
}

1;
