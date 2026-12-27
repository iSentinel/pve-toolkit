package PVE::Storage::Custom::PVEToolkitISER;

# Storage type "pvetk-iser": connects an iSCSI target over RDMA (iSER).
#
# EXPERIMENTAL and switched off by default. In tests the kernel of the node
# crashed after the network of all iSER paths was lost for 30 seconds.
# An administrator switches it on for each node with
# "pve-toolkit-storage-iser enable --confirm".

use v5.36;

use PVE::ISCSI::Topology;
use PVE::PVEToolkit::StoragePaths;
use PVE::Storage::Plugin;
use PVE::Tools qw(file_read_firstline run_command);

use base qw(PVE::Storage::Plugin);

push @PVE::Storage::Plugin::SHARED_STORAGE, 'pvetk-iser';

our $ISCSIADM = '/usr/bin/iscsiadm';
our $SYSFS = '/sys';
our $NODE_DIR = '/var/lib/iscsi/nodes';
our $ENABLED_FILE = '/etc/pve-toolkit/storage-iser.enabled';
# Longest time in seconds for one command of the iSCSI tools.
our $COMMAND_TIMEOUT = 60;

sub api { return 17 }

sub type { return 'pvetk-iser' }

sub plugindata {
    return {
        content => [{ none => 1 }, { none => 1 }],
        'sensitive-properties' => {},
        meta => { 'display-name' => 'iSER, experimental (PVE Toolkit)' },
    };
}

# "portal" and "target" are shared settings that the iSCSI type of PVE defines.
sub options {
    return {
        portal => { fixed => 1 },
        target => { fixed => 1 },
        nodes => { optional => 1 },
        disable => { optional => 1 },
    };
}

sub is_enabled($class) { return -e $ENABLED_FILE ? 1 : 0 }

my sub assert_enabled($class) {
    die "iSER is experimental and switched off on this node, because the node can crash when"
        . " the storage network is lost. See 'pve-toolkit-storage-iser --help'.\n"
        if !$class->is_enabled();
    return;
}

sub on_add_hook($class, $storeid, $scfg, %param) {
    assert_enabled($class);
    die "invalid iSCSI target name\n" if $scfg->{target} !~ /\A(?:iqn|eui|naa)\.[\w.:-]+\z/;
    PVE::PVEToolkit::StoragePaths::assert_can_add($storeid, $scfg, 'target');
    PVE::PVEToolkit::StoragePaths::clear_results($storeid);
    return;
}

# Put an IPv6 address in brackets and add the port.
my sub format_portal($address, $port) {
    return ($address =~ /:/ ? "[$address]" : $address) . ":$port";
}

# iSER sessions of the target: { portal => state of the kernel }.
my sub sessions($scfg, $live = undef) {
    my $res = {};
    for my $dir (glob("$SYSFS/class/iscsi_session/session*")) {
        next if (file_read_firstline("$dir/targetname") // '') ne $scfg->{target};
        my ($id) = $dir =~ /session([0-9]+)$/;
        my ($host) = (readlink($dir) // '') =~ m!/(host[0-9]+)/session!;
        next if !defined($host);
        # A plain iSCSI session over TCP reports "iscsi_tcp" here.
        next if (file_read_firstline("$SYSFS/class/scsi_host/$host/proc_name") // '') !~ /iser/;
        my $connection = "$SYSFS/class/iscsi_connection/connection$id:0";
        my $address = file_read_firstline("$connection/persistent_address") // next;
        my $port = file_read_firstline("$connection/persistent_port") // next;
        my $state = file_read_firstline("$dir/state") // '';
        $res->{ format_portal($address, $port) } = $state;
        $live->{$id} = 1 if $live && $state eq 'LOGGED_IN';
    }
    return $res;
}

# Portals of the target that the iSCSI tools have stored on this node. They
# are kept across reboots, so one lost portal does not hide the others.
my sub stored_portals($scfg) {
    my %portals;
    for my $file (glob("$NODE_DIR/$scfg->{target}/*/iser")) {
        my ($address, $port) = $file =~ m!/([^/,]+),([0-9]+),[^/]*/iser$! or next;
        $portals{ format_portal($address, $port) } = 1;
    }
    return [sort keys %portals];
}

sub path_states($class, $scfg) {
    my $sessions = sessions($scfg);
    my %portals = map { $_ => 1 } keys %$sessions, stored_portals($scfg)->@*;
    # Before the first contact only the portal of the configuration is known.
    %portals = ($scfg->{portal} => 1) if !%portals;
    return [
        map {
            my $state = $sessions->{$_};
            {
                portal => $_,
                state => !defined($state) ? 'missing'
                    : $state eq 'LOGGED_IN' ? 'live'
                    : 'waiting',
            }
        } sort keys %portals
    ];
}

my sub iscsiadm(@arguments) {
    run_command(
        [$ISCSIADM, @arguments],
        timeout => $COMMAND_TIMEOUT,
        errmsg => 'iscsiadm',
        outfunc => sub { },
    );
    return;
}

sub prepare($class, $scfg) {
    assert_enabled($class);
    die "open-iscsi is not installed\n" if !-x $ISCSIADM;
    run_command(['modprobe', 'ib_iser'], timeout => 30);
    PVE::PVEToolkit::StoragePaths::assert_rdma_device($SYSFS);
    return if stored_portals($scfg)->@*;
    # Ask the target for all its portals and store them.
    iscsiadm('--mode', 'discovery', '--type', 'sendtargets', '--portal', $scfg->{portal},
        '--interface', 'iser');
    die "the portal does not offer target '$scfg->{target}'\n" if !stored_portals($scfg)->@*;
    return;
}

sub connect_path($class, $scfg, $portal) {
    my @record = ('--mode', 'node', '--targetname', $scfg->{target}, '--portal', $portal,
        '--interface', 'iser');
    # Only this storage type starts the session, never the iSCSI service at
    # boot. One attempt is enough, the next one follows.
    iscsiadm(@record, '--op', 'update', '--name', 'node.startup', '--value', 'manual');
    iscsiadm(@record, '--op', 'update', '--name', 'node.session.initial_login_retry_max',
        '--value', '0');
    iscsiadm(@record, '--login');
    return;
}

# Only a live iSER session can supply comparison evidence. A plain TCP
# session for the same IQN or a missing WWID must not fill a gap.
sub comparison_ids($class, $scfg) {
    my %live;
    sessions($scfg, \%live);
    my $devices = PVE::ISCSI::Topology::device_map($SYSFS);
    my %ids;
    for my $device (keys %$devices) {
        my $row = $devices->{$device};
        next if $row->{target} ne $scfg->{target} || !$live{$row->{session}};
        my $id = file_read_firstline("$SYSFS/block/$device/device/wwid") // return undef;
        $ids{$id} = 1;
    }
    return [sort keys %ids];
}

sub volume_ids($class, $scfg) {
    my $devices = PVE::ISCSI::Topology::device_map($SYSFS);
    my %ids;
    for my $device (grep { $devices->{$_}->{target} eq $scfg->{target} } keys %$devices) {
        my $id = file_read_firstline("$SYSFS/block/$device/device/wwid") // next;
        $ids{$id} = 1;
    }
    return [sort keys %ids];
}

# The connection is checked and restored in activate_storage.
sub check_connection($class, $storeid, $scfg, @) { return 1 }

sub activate_storage($class, $storeid, $scfg, $cache = undef, @) {
    return PVE::PVEToolkit::StoragePaths::activate($class, $storeid, $scfg, $cache);
}

sub deactivate_storage { return }

sub status($class, $storeid, $scfg, $cache = undef, @) {
    return PVE::PVEToolkit::StoragePaths::status($class, $storeid, $scfg);
}

# The volumes are used through LVM. PVE must not manage them directly.
sub list_images { return [] }
sub list_volumes { return [] }
sub parse_volname($class, $volname) { die "iSER storage has no volumes of its own\n" }
sub alloc_image { die "can't allocate space in iSER storage\n" }
sub free_image { die "can't free space in iSER storage\n" }
sub create_base { die "can't create base images in iSER storage\n" }
sub clone_image { die "can't clone images in iSER storage\n" }

1;
