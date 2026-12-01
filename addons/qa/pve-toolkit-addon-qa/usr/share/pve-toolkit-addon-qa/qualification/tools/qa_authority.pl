#!/usr/bin/perl
# Native QA authority is held; no PVE imports or scope parsing.
use strict;
use warnings;
if (@ARGV == 1 && ($ARGV[0] eq '-h' || $ARGV[0] eq '--help')) {
    print "Native QA authority is held pending qualification\n";
    exit 0;
}
print STDERR "Native QA authority is held pending qualification\n";
exit 1;
