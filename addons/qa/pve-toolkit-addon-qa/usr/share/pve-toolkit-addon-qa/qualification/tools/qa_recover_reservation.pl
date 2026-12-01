#!/usr/bin/perl
# Retired wrapper: no PVE imports, native locks or child execution.
use strict;
use warnings;
if (@ARGV == 1 && ($ARGV[0] eq '-h' || $ARGV[0] eq '--help')) {
    print "Standalone QA reservation recovery is held pending qualification\n";
    exit 0;
}
print STDERR "Standalone QA reservation recovery is held pending qualification\n";
exit 1;
