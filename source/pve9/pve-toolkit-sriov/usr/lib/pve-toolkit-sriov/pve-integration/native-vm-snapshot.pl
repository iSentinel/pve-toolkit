#!/usr/bin/perl
# Read native current config/status once per VM, no QGA and no mutation API.
use strict;
use warnings;
use JSON::PP qw(encode_json);
use PVE::Cluster;
use PVE::INotify;
use PVE::QemuConfig;
use PVE::QemuServer;
my ($flag, $node) = @ARGV;
die "Usage: native-vm-snapshot.pl --node LOCALNODE\n" if @ARGV != 2 || $flag ne '--node' || !defined($node) || $node !~ /^[A-Za-z0-9][A-Za-z0-9.-]*$/;
die "Native snapshot node mismatch\n" if PVE::INotify::nodename() ne $node;
sub local_ids {
    PVE::Cluster::cfs_update();
    my $inventory = PVE::Cluster::get_vmlist();
    # A cluster without guests has a version but no "ids" entry.
    return [] if ref($inventory) eq 'HASH' && $inventory->{version} && !exists($inventory->{ids});
    die "Native VM inventory is unknown\n" if ref($inventory) ne 'HASH' || ref($inventory->{ids}) ne 'HASH';
    my @ids;
    for my $id (keys $inventory->{ids}->%*) {
        my $row = $inventory->{ids}->{$id};
        die "Invalid native VM record\n" if ref($row) ne 'HASH' || !defined($row->{type}) || !defined($row->{node});
        next if $row->{type} ne 'qemu' || $row->{node} ne $node;
        die "Invalid native VM ID\n" if $id !~ /^[1-9][0-9]{0,8}$/;
        push @ids, 0+$id;
    }
    die "Native VM inventory exceeds bounded snapshot limit\n" if @ids > 2000;
    return [sort {$a <=> $b} @ids];
}
my $before = local_ids();
my @rows;
for my $vmid (@$before) {
    my $config = PVE::QemuConfig->load_current_config($vmid, 1);
    die "Current VM config is unknown\n" if ref($config) ne 'HASH';
    my $pid = PVE::QemuServer::check_running($vmid);
    my %hostpci = map { $_ => $config->{$_} } grep { /^hostpci[0-9]+$/ } keys %$config;
    push @rows, {vmid=>$vmid, name=>"".($config->{name}//''), lock=>"".($config->{lock}//''),
        digest=>"".($config->{digest}//''), status=>$pid ? 'running' : 'stopped', hostpci=>\%hostpci,
        lock_file=>PVE::QemuConfig->config_file_lock($vmid)};
}
my $after = local_ids();
die "VM inventory changed during native observation\n" if join(',',@$before) ne join(',',@$after);
print encode_json({schema=>1, node=>$node, current_config=>JSON::PP::true, read_only=>JSON::PP::true, vmids=>$before, rows=>\@rows});
