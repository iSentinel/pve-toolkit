#!/usr/bin/perl
use strict;use warnings;use JSON::PP qw(decode_json);use File::Basename qw(dirname);use PVE::Cluster;use PVE::Tools;
die "Pinned root required\n" if $>!=0;
die "Fixed recovery payload required\n" if @ARGV!=1 || length($ARGV[0])>2048;
my $p=decode_json($ARGV[0]);
for my $key (qw(campaign round job)){die "Invalid reservation\n" if ($p->{$key}//'') !~ /\A[a-f0-9]{32}\z/;}
die "Reservation is not explicitly confirmed\n" if ($p->{confirmation}//'') ne "REFUSE $p->{job}";
PVE::Cluster::check_cfs_is_mounted();die "Quorum required\n" if !PVE::Cluster::check_cfs_quorum(1);
PVE::Cluster::cfs_lock_domain('pve-toolkit-qa-admission',10,sub {
 PVE::Tools::run_command(['/usr/bin/python3','-I',dirname(__FILE__).'/qa_recover_reservation.py','--inside-lock','--campaign',$p->{campaign},'--round',$p->{round},'--job',$p->{job},'--confirmation',$p->{confirmation}],timeout=>15);
});die $@ if $@;
