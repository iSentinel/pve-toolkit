package PVE::PVEToolkit::QemuHook;

use strict;
use warnings;
use PVE::Tools ();

my $VNVME_ACTIVATION = '/usr/share/perl5/PVE/VirtualNVMe/Activation.pm';

sub before_start {
    my ($vmid, $migratedfrom) = @_;
    return 1 if !-f $VNVME_ACTIVATION;
    # Incoming migration: the VM config still lives on the source node, so
    # it cannot be read here. VMs with Virtual NVMe disks never get this far,
    # because guard_native('migrate_vm') refuses their migration.
    return 1 if defined($migratedfrom) && length($migratedfrom);
    require PVE::VirtualNVMe::Activation;
    PVE::VirtualNVMe::Activation::activate_before_start($vmid);
    return 1;
}

# Called by vzdump before it backs up a VM. vzdump saves only the disks
# listed in the VM config, so the data of a Virtual NVMe disk would be
# missing from the backup while the job still reports success. Refuse
# the backup of such a VM with a clear message instead.
sub guard_backup {
    my ($vmid) = @_;
    return 1 if !-f $VNVME_ACTIVATION;
    require PVE::VirtualNVMe::Activation;
    return 1 if !PVE::VirtualNVMe::Activation::vm_has_virtual_nvme($vmid);
    die "Backup of VM $vmid is refused: it has custom Virtual NVMe disks, "
        . "and vzdump cannot include their data. Backups of such VMs stay "
        . "held until Virtual NVMe backup is qualified.\n";
}

sub guard_native {
    my ($action, $param) = @_;
    return 1 if !-f $VNVME_ACTIVATION;
    my $vmid = $param->{vmid};
    return 1 if !defined($vmid);
    require PVE::VirtualNVMe::Activation;
    PVE::VirtualNVMe::Activation::assert_not_busy($vmid);
    return 1 if !PVE::VirtualNVMe::Activation::vm_has_virtual_nvme($vmid);
    if ($action eq 'update_vm') {
        my $conf = PVE::QemuConfig->load_config($vmid);
        my @changes = (PVE::Tools::split_list($param->{delete}), PVE::Tools::split_list($param->{revert}), keys %$param);
        my @slots = grep { /^unused[0-9]+$/ && defined($conf->{$_}) } @changes;
        return 1 if !@slots;
        my %managed = map { $_ => 1 } @{PVE::VirtualNVMe::Activation::managed_volids($vmid)};
        for my $slot (@slots) {
            next if $slot !~ /^unused[0-9]+$/ || !defined($conf->{$slot});
            my $volid = PVE::VirtualNVMe::Activation::_volume_id($slot, $conf->{$slot});
            die "Virtual NVMe backing volume $slot ($volid) cannot be deleted or replaced through native VM config. Detach it in Virtual NVMe first.\n"
                if defined($volid) && $managed{$volid};
        }
        return 1;
    }
    die "Standard Proxmox $action is unavailable for VM $vmid with custom Virtual NVMe disks. "
        . "Offline transfers are held pending recovery qualification. Inspect the VM and retained evidence.\n";
}

1;
