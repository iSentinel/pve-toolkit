package PVE::RPCEnvironment;

# Test stand-in: the current user is taken from $PVE::RPCEnvironment::USER.

use strict;
use warnings;

our $USER = 'operator@pam';

sub get { return bless {}, __PACKAGE__; }
sub get_user { return $USER; }

1;
