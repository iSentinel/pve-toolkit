#!/usr/bin/perl
use strict;
use warnings;
use JSON::PP qw(encode_json);

my ($action, @args) = @ARGV;
if (defined($action) && $action eq 'ssh-command' && @args == 1) {
    my $node = $args[0];
    die "Invalid cluster node\n" if $node !~ /\A[A-Za-z0-9][A-Za-z0-9_.-]{0,62}\z/ || $node eq 'localhost';
    require PVE::Cluster;
    require PVE::SSHInfo;
    PVE::Cluster::cfs_update(1);
    die "Node is not a current cluster member\n" if !grep { $_ eq $node } @{PVE::Cluster::get_nodelist()};
    my $info = PVE::SSHInfo::get_ssh_info($node);
    my $command = PVE::SSHInfo::ssh_info_to_command(
        $info,
        '-o', 'StrictHostKeyChecking=yes',
        '-o', 'ConnectTimeout=10',
        '-o', 'ServerAliveInterval=10',
        '-o', 'ServerAliveCountMax=3',
        '-T',
    );
    print encode_json($command), "\n";
} elsif (defined($action) && $action eq 'ssh-repair' && @args == 2) {
    my ($verifier, $expected) = @args;
    die "Invalid repair parameters\n" if $verifier !~ /\A[A-Za-z0-9][A-Za-z0-9_.-]{0,62}\z/ || $expected !~ /\A[a-f0-9]{64}\z/;
    require PVE::Cluster;
    require PVE::Tools;
    PVE::Cluster::check_cfs_is_mounted();
    die "Cluster has no quorum\n" if !PVE::Cluster::check_cfs_quorum(1);
    PVE::Cluster::cfs_lock_domain('pve-toolkit-ssh-repair', 10, sub {
        PVE::Tools::run_command(['/usr/bin/python3', '/usr/share/pve-toolkit/ssh_trust.py', 'repair-write',
            '--verifier', $verifier, '--expected', $expected], timeout => 35);
    });
    die $@ if $@;
} elsif (defined($action) && ($action eq 'qa-start' || $action eq 'qa-reset') && @args == 1) {
    my $payload = $args[0];
    die "QA admission payload exceeds limit\n" if length($payload) > 2048;
    if ($action eq 'qa-start') {
        my $data = JSON::PP::decode_json($payload);
        die "Invalid QA admission\n" if ref($data) ne 'HASH' ||
            ($data->{campaign} // '') !~ /\A[a-f0-9]{32}\z/ || ($data->{attempt} // '') !~ /\A[a-f0-9]{32}\z/;
    } else {
        die "Invalid QA reset\n" if $payload !~ /\ARESET [a-f0-9]{32}\z/;
    }
    require PVE::Cluster; require PVE::Tools;
    PVE::Cluster::check_cfs_is_mounted();
    die "Cluster has no quorum\n" if !PVE::Cluster::check_cfs_quorum(1);
    PVE::Cluster::cfs_lock_domain('pve-toolkit-qa-admission', 10, sub {
        my @cmd=('/usr/bin/python3','/usr/share/pve-toolkit-addon-qa/qa_support.py',
            $action eq 'qa-start' ? 'admitted-start' : 'admitted-reset',
            $action eq 'qa-start' ? '--payload' : '--confirmation', $payload);
        PVE::Tools::run_command(\@cmd, timeout => 45);
    });
    die $@ if $@;
} else {
    die "Usage: cluster_bridge.pl ssh-command NODE\n";
}
