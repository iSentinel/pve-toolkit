#!/usr/bin/perl
# Fresh native identity/expiry/ACL checks for the exact accepted QA actor.
use strict;
use warnings;
use JSON::PP qw(decode_json encode_json);
use PVE::Cluster;
use PVE::AccessControl;
use PVE::RPCEnvironment;
die "Expected fixed scope JSON\n" if @ARGV != 1 || length($ARGV[0]) > 16384;
my $s=decode_json($ARGV[0]);
die "Invalid authority scope\n" if ref($s) ne 'HASH' || join(',',sort keys %$s) ne 'actor,flavor,nodes,storages,vmids';
my $actor=$s->{actor};
die "Invalid exact actor\n" if !defined($actor) || $actor !~ /\A[A-Za-z0-9_.-]+\@[A-Za-z0-9_.-]+(?:![A-Za-z0-9_.-]+)?\z/;
die "Invalid platform\n" if ($s->{flavor}//'') !~ /\Apve9\z/;
PVE::Cluster::cfs_update();
my $cfg=PVE::Cluster::cfs_read_file('user.cfg');
my ($user,$token)=PVE::AccessControl::split_tokenid($actor,1);
$user=$actor if !defined($user);
PVE::AccessControl::check_user_enabled($cfg,$user);
if (defined($token)) {
    my $entry=PVE::AccessControl::check_token_exist($cfg,$user,$token);
    die "Token expired\n" if $entry->{expire} && $entry->{expire} <= time();
}
my $rpc=PVE::RPCEnvironment->init('cli');
$rpc->init_request();
for my $field (qw(nodes storages vmids)) {
    die "Unknown resource scope\n" if ref($s->{$field}) ne 'ARRAY' || @{$s->{$field}} > 128;
}
for my $node (@{$s->{nodes}}) {
    die "Invalid node\n" if $node !~ /\A[A-Za-z0-9][A-Za-z0-9_.-]{0,62}\z/;
    $rpc->check($actor,"/nodes/$node",['Sys.Audit','Sys.Modify','Sys.Syslog']);
}
for my $vmid (@{$s->{vmids}}) {
    die "Invalid VMID\n" if $vmid !~ /\A[1-9][0-9]{2,8}\z/;
    my $rights=['VM.Audit','VM.GuestAgent.Unrestricted'];
    $rpc->check($actor,"/vms/$vmid",$rights);
}
for my $storage (@{$s->{storages}}) {
    die "Invalid storage\n" if $storage !~ /\A[A-Za-z][A-Za-z0-9_-]{0,63}\z/;
    $rpc->check($actor,"/storage/$storage",['Datastore.Audit']);
}
print encode_json({ok=>JSON::PP::true,actor=>$actor}),"\n";
