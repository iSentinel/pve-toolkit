#!/usr/bin/perl -T
# Check that the Time Sync task method is registered below the native
# PVE Toolkit API (/nodes/{node}/toolkit/timesync/task).
# Read-only registration lookup: never invoke the handler or create a PVE task.
use strict;
use warnings;
use JSON::PP qw(encode_json);
use PVE::API2::PVEToolkit;
my ($class, $info) = PVE::API2::PVEToolkit->find_handler('POST', 'timesync/task', {});
my $ok = $class && ref($info) eq 'HASH' && ($info->{name} // '') eq 'pve_toolkit_timesync_task'
    && ($info->{path} // '') eq 'task'
    && ($info->{method} // '') eq 'POST' && $info->{protected} && $info->{proxyto} eq 'node';
print encode_json({ok => $ok ? JSON::PP::true : JSON::PP::false,
    method => 'POST', path => 'timesync/task', taint_mode => JSON::PP::true,
    probe => 'fresh-perl-registration', handler_executed => JSON::PP::false,
    error => $ok ? '' : 'Time Sync task route not registered in the native PVE Toolkit API'}), "\n";
exit($ok ? 0 : 1);
