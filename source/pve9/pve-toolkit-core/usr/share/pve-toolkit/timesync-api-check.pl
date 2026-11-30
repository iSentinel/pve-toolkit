#!/usr/bin/perl -T
# Read-only registration lookup: never invoke the handler or create a PVE task.
use strict;
use warnings;
use JSON::PP qw(encode_json);
use PVE::API2::Storage::Scan;
my ($class, $info) = PVE::API2::Storage::Scan->find_handler('POST', 'pve-toolkit-timesync-task', {});
my $ok = $class && ref($info) eq 'HASH' && ($info->{name} // '') eq 'pve_toolkit_timesync_task'
    && ($info->{path} // '') eq 'pve-toolkit-timesync-task'
    && ($info->{method} // '') eq 'POST' && $info->{protected} && $info->{proxyto} eq 'node';
print encode_json({ok => $ok ? JSON::PP::true : JSON::PP::false,
    method => 'POST', path => 'pve-toolkit-timesync-task', taint_mode => JSON::PP::true,
    probe => 'fresh-perl-registration', handler_executed => JSON::PP::false,
    error => $ok ? '' : 'Time Sync task route not registered in fresh taint-mode Scan bootstrap'}), "\n";
exit($ok ? 0 : 1);
