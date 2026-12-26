package PVE::VirtualNVMe::Access;

# Checks what the user may do with a VM, a storage and a volume.

use strict;
use warnings;

use Exporter qw(import);
use PVE::QemuConfig;
use PVE::Storage;
use PVE::VirtualNVMe::Activation;

our @EXPORT_OK = qw(
    _check_attach_volume_access
    _check_create_storage_access
    _check_delete_backing_access
    _check_local_target_space
    _check_move_volume_access
    _check_mutation_permissions
    _check_target_storage_access
    _unused_value_volid
    _unused_volid
    _volume_storage
);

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

sub _check_create_storage_access {
    my ($rpcenv, $authuser, $node, $storage) = @_;
    $rpcenv->check($authuser, "/storage/$storage", ['Datastore.AllocateSpace']);
    my $storecfg = PVE::Storage::config();
    PVE::Storage::storage_check_enabled($storecfg, $storage, $node);
    my $scfg = PVE::Storage::storage_config($storecfg, $storage);
    die "storage '$storage' does not support VM images\n" if !$scfg->{content}->{images};
    return $storecfg;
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

1;
