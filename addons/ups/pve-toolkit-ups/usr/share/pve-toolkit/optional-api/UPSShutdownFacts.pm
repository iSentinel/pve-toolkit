package PVEToolkitUPSShutdownFacts;

# Tell what Proxmox VE has to stop when this node shuts down. Only reads.
#
# as_json() returns one JSON object:
#   nodes       number of nodes in the cluster, 1 without a cluster
#   policy      HA shutdown policy of the datacenter
#   disarm      "freeze" or "ignore" while HA is disarmed, otherwise null
#   workers     how many guests the node stops at the same time
#   ha_workers  how many guests HA stops at the same time
#   guests      running guests: vmid, ha (HA stops it), order (null if
#               not set), down (longest time in seconds), locked
# The API route calls it inside the PVE API worker, which has loaded all
# these modules already. Loading them again in a new program takes seconds.

use strict;
use warnings;
use JSON::PP;
use List::Util qw(max min);
use PVE::Cluster;
use PVE::DataCenterConfig;
use PVE::HA::Config;
# Registers the HA resource types. Without them the HA settings look empty.
use PVE::HA::Env::PVE2;
use PVE::HA::Resources;
use PVE::INotify;
use PVE::JSONSchema;
use PVE::LXC;
use PVE::ProcFSTools;
use PVE::QemuServer::Helpers;

# Values of Proxmox VE 9.3 for guests and settings without an own value.
# They come from stopall in PVE/API2/Nodes.pm and from PVE/HA/Env/PVE2.pm.
my $DOWN = 180;
my $MAX_WORKERS = 8;
my $HA_WORKERS = 4;

sub is_running {
    my ($vmid, $type) = @_;
    return $type eq 'qemu'
        ? PVE::QemuServer::Helpers::vm_running_locally($vmid)
        : PVE::LXC::check_running($vmid);
}

sub running_guests {
    my ($node) = @_;
    my $ids = PVE::Cluster::get_vmlist()->{ids} // {};
    my $settings = PVE::Cluster::get_guest_config_properties(['startup', 'lock']);
    my @guests;
    for my $vmid (sort { $a <=> $b } keys %$ids) {
        my ($where, $type) = @{ $ids->{$vmid} }{qw(node type)};
        next if $where ne $node || !is_running($vmid, $type);
        my $conf = $settings->{$vmid} // {};
        # An invalid value counts as not set, like in Proxmox VE.
        my $startup = PVE::JSONSchema::pve_parse_startup_order($conf->{startup} // '') // {};
        my $order = $startup->{order};
        push @guests, {
            vmid => int($vmid),
            ha => PVE::HA::Config::vm_is_ha_managed($vmid) ? JSON::PP::true : JSON::PP::false,
            order => defined($order) ? int($order) : undef,
            down => int($startup->{down} // $DOWN),
            locked => $conf->{lock} ? JSON::PP::true : JSON::PP::false,
        };
    }
    return \@guests;
}

sub as_json {
    # Fail instead of taking an unreachable cluster file system for empty.
    PVE::Cluster::cfs_update(1);
    die "HA resource types are missing\n" if !@{ PVE::HA::Resources->lookup_types() };
    my $datacenter = PVE::Cluster::cfs_read_file('datacenter.cfg');
    my $disarm = PVE::HA::Config::read_manager_status()->{disarm} // {};
    my $workers = $datacenter->{max_workers};
    my $cpus = PVE::ProcFSTools::read_cpuinfo()->{cpus};
    return encode_json({
        nodes => max(1, scalar(@{ PVE::Cluster::get_nodelist() })),
        policy => $datacenter->{ha}->{shutdown_policy} // 'conditional',
        disarm => $disarm->{mode},
        workers => int($workers // min(max(1, $cpus - 1), $MAX_WORKERS)),
        ha_workers => int($workers // $HA_WORKERS),
        guests => running_guests(PVE::INotify::nodename()),
    });
}

1;
