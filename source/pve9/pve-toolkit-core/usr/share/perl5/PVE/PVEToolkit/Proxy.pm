package PVE::PVEToolkit::Proxy;

use strict;
use warnings;

my $PVETK_SRIOV_PROXY = '/usr/lib/pve-toolkit-sriov/pve-integration/perl/PVEToolkitSriovProxy.pm';
my $PTP_PROXY = '/usr/lib/pve-toolkit-timesync/pve-integration/perl/PVEToolkitTimeSyncProxy.pm';
sub _load_handler {
    my ($path, $package) = @_;
    return 0 if !-f $path;
    require $path;
    return $package->can('handle') ? 1 : 0;
}

sub handle {
    my ($self, $reqstate, $method, $uri, $path) = @_;
    if ($path =~ m{^/pve-toolkit-sriov(?:/|$)}) {
        return 0 if !_load_handler($PVETK_SRIOV_PROXY, 'PVEToolkitSriovProxy');
        PVEToolkitSriovProxy::handle($self, $reqstate, $method, $uri);
        return 1;
    }
    if ($path =~ m{^/pve-toolkit-timesync(?:/|$)}) {
        return 0 if !_load_handler($PTP_PROXY, 'PVEToolkitTimeSyncProxy');
        PVEToolkitTimeSyncProxy::handle($self, $reqstate, $method, $uri);
        return 1;
    }
    return 0;
}

1;
