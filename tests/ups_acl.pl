# Use extracted PVE modules and a private user.cfg, without a running host.
use strict;
use warnings;
use Test::More;
use File::Temp qw(tempfile);

# The fixture never opens a cluster, authenticates or calls a worker.
package PVE::Cluster;
use Exporter 'import';
our @EXPORT_OK;
BEGIN { @EXPORT_OK = qw(cfs_register_file cfs_read_file cfs_write_file cfs_lock_file) }
sub cfs_register_file {}
sub cfs_update {}
sub cfs_read_file { die "unexpected cluster read" }
sub cfs_write_file { die "unexpected cluster write" }
sub cfs_lock_file { die "unexpected cluster lock" }

package PVE::INotify;
sub nodename { return 'pve1' }

package Crypt::OpenSSL::RSA;
sub import_random_seed {}

package AnyEvent;
sub postpone (&) { die "unexpected worker" }

package main;
BEGIN {
    for my $name (qw(Filesys/Df Crypt/OpenSSL/Random Crypt/OpenSSL/RSA
                     MIME/Base32 AnyEvent PVE/Cluster PVE/INotify PVE/OTP
                     PVE/Ticket PVE/DataCenterConfig PVE/RS/TFA
                     PVE/API2/Storage/Scan)) {
        $INC{"$name.pm"} = __FILE__;
    }
    for my $realm (qw(AD LDAP PAM OpenId PVE)) {
        no strict 'refs';
        $INC{"PVE/Auth/$realm.pm"} = __FILE__;
        *{"PVE::Auth::${realm}::register"} = sub {};
    }
}

use PVE::RESTHandler;
use PVE::RPCEnvironment;

@PVE::API2::Storage::Scan::ISA = ('PVE::RESTHandler');
my $rpc = PVE::RPCEnvironment->init('priv');
require './addons/ups/pve-toolkit-ups/usr/share/pve-toolkit/optional-api/UPSHistory.pm';
my ($class, $route) = PVE::API2::Storage::Scan->find_handler('GET', 'pve-toolkit-ups', {});
ok($route, 'native route loaded');

# Load each request through the PVE regression interface. No real user
# database, credentials or token secrets are involved.
sub load_config {
    my ($grants) = @_;
    my ($file, $path) = tempfile(UNLINK => 1);
    print $file <<'CFG';
user:viewer@pve:1:0::::::
user:guest@pve:1:0::::::
token:viewer@pve!limited:0:1::
token:viewer@pve!shared:0:0::
group:auditors:viewer@pve::
role:Observer:Sys.Audit:
role:GuestRead:VM.Audit:
CFG
    print $file "$grants\n";
    close($file) or die "unable to write fixture";
    $rpc->init_request(userconfig => $path);
}

sub expect_access {
    my ($name, $actor, $grants, $allowed) = @_;
    load_config($grants);
    $rpc->set_user($actor);
    my $calls = 0;
    no warnings 'once';
    local *PVEToolkitUPSHistory::run_command = sub {
        my ($cmd, %options) = @_;
        ++$calls;
        $options{outfunc}->('{"node":"pve1","schema":"ups-devices-v1","devices":["lab"],"unavailable":0}');
    };
    my $declared = eval {
        $rpc->check_api2_permissions($route->{permissions}, $actor, { node => 'pve1' });
    };
    my $error = $@;
    my $data = eval { $class->handle($route, { node => 'pve1' }, 1) };
    my $handler_error = $@;
    if ($allowed) {
        ok($declared && !$error, "$name declared ACL") or diag("$error");
        is_deeply($data && $data->{devices}, ['lab'], "$name GET") or diag("$handler_error");
    } else {
        for my $denial ($error, $handler_error) {
            ok(ref($denial) eq 'PVE::Exception' && $denial->{code} == 403,
                "$name denied with 403") or diag("$denial");
        }
    }
    is($calls, $allowed, "$name reader calls");
}

my $viewer = 'viewer@pve';
my $token = 'viewer@pve!limited';
my $node = 'acl:0:/nodes/pve1:viewer@pve:Observer:';
my $grant = 'acl:0:/nodes/pve1:viewer@pve!limited:Observer:';
my $inherited = 'acl:1:/nodes:@auditors:Observer:';
expect_access('direct', $viewer, $node, 1);
expect_access('other user', 'guest@pve', $node, 0);
expect_access('other node', $viewer, 'acl:0:/nodes/pve2:viewer@pve:Observer:', 0);
expect_access('VM only', $viewer, 'acl:0:/nodes/pve1:viewer@pve:GuestRead:', 0);
expect_access('inherited group', $viewer, $inherited, 1);
expect_access('no propagation', $viewer, 'acl:0:/nodes:@auditors:Observer:', 0);
expect_access('explicit denial', $viewer,
    $inherited . "\n" . 'acl:0:/nodes/pve1:viewer@pve:NoAccess:', 0);
expect_access('shared token', 'viewer@pve!shared', $node, 1);
expect_access('unknown token', 'viewer@pve!absent', $node, 0);
expect_access('missing owner grant', $token, $grant, 0);
expect_access('restricted token', $token, "$node\n$grant", 1);
expect_access('revoked token grant', $token, $node, 0);
expect_access('restored group and token', $token, "$inherited\n$grant", 1);
expect_access('revoked owner grant', $token, $grant, 0);
expect_access('revoked user grant', $viewer, '', 0);
done_testing();
