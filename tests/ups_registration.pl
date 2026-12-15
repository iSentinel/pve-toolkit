# Check actual PVE and Toolkit registration without calling storage methods.
use strict;
use warnings;
use Test::More;

BEGIN {
    for my $name (qw(Storage Storage/LVMPlugin SysFSTools Tools INotify
                     Cluster RPCEnvironment AccessControl ProcFSTools)) {
        $INC{"PVE/$name.pm"} = __FILE__;
    }
}
package PVE::Tools;
sub import {
    no strict 'refs';
    my $caller = caller();
    *{"${caller}::run_command"} = sub { die "unexpected command" };
}

package main;
use PVE::API2::Storage::Scan;
my $class = 'PVE::API2::Storage::Scan';
for my $path (qw(nfs cifs iscsi lvm lvmthin zfs pbs pve-toolkit-modules)) {
    ok($class->find_handler('GET', $path, {}), "$path still registered");
}
my ($handler, $info) = $class->find_handler('GET', 'pve-toolkit-ups', {});
my $row = { id => 'ups', ready => 1, package_installed => 1 };
PVE::API2::Storage::Scan::_with_module_capabilities({ modules => [$row] });
if ($ARGV[0] eq 'present') {
    is($info->{name}, 'pve_toolkit_ups_history', 'optional GET registered');
    ok($row->{ready}, 'ready with UPS loader');
    ok(!$class->find_handler('GET', 'pve-toolkit-ups/lab', {}), 'no child path');
} else {
    ok(!$handler && !$row->{ready}, 'missing UPS does not disable Core');
}
done_testing();
