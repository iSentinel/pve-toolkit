# Check actual PVE and Toolkit registration without calling storage methods.
use strict;
use warnings;
use Test::More;

BEGIN {
    for my $name (qw(Storage Storage/LVMPlugin SysFSTools Tools INotify
                     Cluster Corosync RPCEnvironment AccessControl ProcFSTools)) {
        $INC{"PVE/$name.pm"} = __FILE__;
    }
}
package PVE::Tools;
sub import {
    no strict 'refs';
    my $caller = caller();
    *{"${caller}::run_command"} = sub { die "unexpected command" };
}

package PVE::Cluster;
our $corosync;
sub cfs_read_file { die "cannot read\n" if !$corosync; return $corosync }

package main;
use PVE::API2::PVEToolkit;
my $class = 'PVE::API2::PVEToolkit';
for my $path (qw(modules node-capabilities doctor disk-health disk-health-history)) {
    ok($class->find_handler('GET', $path, {}), "$path still registered");
}
# The disk history only reads, for every user who may look at the node.
for my $path (qw(disk-health disk-health-history)) {
    my (undef, $route) = $class->find_handler('GET', $path, {});
    is_deeply($route->{permissions}, { check => ['perm', '/nodes/{node}', ['Sys.Audit']] },
        "$path needs Sys.Audit on the node");
    ok(!eval { $class->find_handler('POST', $path, {}) }, "$path has no method that changes");
}
my (undef, $history) = $class->find_handler('GET', 'disk-health-history', {});
my $disk = qr/\A(?:$history->{parameters}{properties}{disk}{pattern})\z/;
like('Example_SSD-S1-n1.nvme', $disk, 'a disk id of the list is accepted');
unlike($_, $disk, "the disk id '$_' is refused") for ('../x.ata', 'a/b.nvme', 'a.csv', '');
# The saved QDevice: no answer, none, and one with its algorithm.
my $qdevice = \&PVE::API2::PVEToolkit::_configured_qdevice;
is($qdevice->(), undef, 'an unreadable corosync.conf gives no answer');
$PVE::Cluster::corosync = {};
ok(!$qdevice->()->{configured}, 'a node without a cluster has no QDevice');
$PVE::Cluster::corosync = { main => { quorum => { device => {
    model => 'net', net => { algorithm => 'lms' } } } } };
is_deeply($qdevice->(), { configured => JSON::PP::true, algorithm => 'lms' }, 'QDevice found');
my ($handler, $info) = $class->find_handler('GET', 'ups', {});
my $row = { id => 'ups', ready => 1, package_installed => 1 };
PVE::API2::PVEToolkit::_with_module_capabilities({ modules => [$row] });
if ($ARGV[0] eq 'present') {
    is($info->{name}, 'pve_toolkit_ups_history', 'optional GET registered');
    ok($row->{ready}, 'ready with UPS loader');
    ok(!$class->find_handler('GET', 'ups/lab', {}), 'no child path');
} else {
    ok(!$handler && !$row->{ready}, 'missing UPS does not disable Core');
}
done_testing();
