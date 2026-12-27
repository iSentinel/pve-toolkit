# Runs one scenario of the Toolkit storage types without a PVE host.
# Usage: perl storage_paths.pl SCENARIO WORK_DIR < input.json
# The scenario prints a JSON object. Called by test_storage_paths.py.
use v5.36;
use JSON::PP;

our ($IDS, @NODES, $CONTROLLERS, $ON_COMMAND, $BROKEN);
my ($scenario, $dir) = @ARGV;
my $JSON = JSON::PP->new->canonical;
# Paths are connected in processes of their own, so commands go to a file.
my $COMMAND_LOG = "$dir/commands";
unlink($COMMAND_LOG);

sub commands() {
    open(my $fh, '<', $COMMAND_LOG) or return [];
    chomp(my @lines = <$fh>);
    return \@lines;
}

sub record($command) {
    open(my $fh, '>>', $COMMAND_LOG) or die "cannot write '$COMMAND_LOG'\n";
    syswrite($fh, join(' ', @$command) . "\n");
}

# Small stand-ins for the PVE modules. They record commands and never run them.
BEGIN {
    $INC{"PVE/$_.pm"} = 1 for qw(Cluster INotify Tools JSONSchema NVMeOF Storage
        ISCSI/Topology Storage/Plugin Storage/NVMeOFPlugin);
}
package PVE::Cluster {
    sub get_nodelist { return [@main::NODES] }
    sub check_cfs_is_mounted { die "not mounted\n" if $main::BROKEN eq 'mount' }
    sub cfs_update { die "cannot read\n" if $main::BROKEN eq 'read' }
}
package PVE::INotify { sub nodename { return 'node1' } }
package PVE::Tools {
    use Exporter 'import';
    our @EXPORT_OK = qw(file_get_contents file_set_contents file_read_firstline run_command);
    sub file_get_contents($file) {
        open(my $fh, '<', $file) or die "cannot open '$file'\n";
        local $/;
        return scalar(<$fh>);
    }
    sub file_set_contents($file, $text, @) {
        open(my $fh, '>', $file) or die "cannot write '$file'\n";
        print $fh $text;
        close($fh);
    }
    sub file_read_firstline($file) {
        open(my $fh, '<', $file) or return undef;
        my $line = <$fh>;
        chomp($line) if defined($line);
        return $line;
    }
    sub run_command($command, @) {
        main::record($command);
        $main::ON_COMMAND->($command) if $main::ON_COMMAND;
    }
}
package PVE::NVMeOF {
    our ($SYSFS, $NVME) = ("$dir/sys", 'nvme');
    sub controllers { return $main::CONTROLLERS }
    sub assert_support { }
    sub host_identity { return { nqn => 'nqn.host', id => 'id' } }
    sub parse_portal($portal) {
        my ($address, $port) = split(/:/, $portal);
        return { traddr => $address, trsvcid => $port // 4420 };
    }
    sub storage_paths($scfg) { return [map { parse_portal($_) } split(/,/, $scfg->{portals})] }
    sub format_path($path) { return "$path->{traddr}:$path->{trsvcid}" }
    sub path_controller($all, $path) {
        return (grep { $all->{$_}->{traddr} eq $path->{traddr} } sort keys %$all)[0];
    }
    sub namespaces($nqn) { return { nvme0n1 => { wwid => 'uuid.1' } } }
}
package PVE::Storage::Plugin {
    our @SHARED_STORAGE;
    sub lookup($self, $type) {
        return $type eq 'pvetk-iser' ? 'PVE::Storage::Custom::PVEToolkitISER'
            : 'PVE::Storage::Custom::PVEToolkitNVMeRDMA';
    }
}
package PVE::Storage::NVMeOFPlugin {
    our @ISA = ('PVE::Storage::Plugin');
    sub on_add_hook { return }
    sub properties { return { portals => {}, subsysnqn => {}, 'fast-io-fail-tmo' => {} } }
}
package PVE::Storage {
    our $locked = 0;
    sub config { return { ids => $main::IDS } }
    sub lock_storage_config($code, $message) {
        die "$message: no quorum\n" if $main::BROKEN eq 'lock';
        local $locked = 1;
        $code->();
    }
}

package main;

require PVE::Storage::Custom::PVEToolkitNVMeRDMA;
require PVE::Storage::Custom::PVEToolkitISER;
my $PATHS = 'PVE::PVEToolkit::StoragePaths';
my $NVME = 'PVE::Storage::Custom::PVEToolkitNVMeRDMA';
my $ISER = 'PVE::Storage::Custom::PVEToolkitISER';
{
    no warnings 'once';
    $PVE::PVEToolkit::StoragePaths::RUN_DIR = "$dir/run";
    $PVE::PVEToolkit::StoragePaths::CLUSTER_DIR = "$dir/nodes";
    $PVE::PVEToolkit::StoragePaths::CLUSTER_DB = "$dir/config.db";
    $PVE::Storage::Custom::PVEToolkitISER::SYSFS = "$dir/sys";
    $PVE::Storage::Custom::PVEToolkitISER::NODE_DIR = "$dir/iscsi";
    $PVE::Storage::Custom::PVEToolkitISER::ENABLED_FILE = "$dir/iser.enabled";
    $PVE::Storage::Custom::PVEToolkitISER::ISCSIADM = '/bin/true';
}

my $input = $JSON->decode(do { local $/; <STDIN> } || '{}');
$IDS = $input->{ids} // {};
@NODES = ($input->{nodes} // ['node1'])->@*;
$CONTROLLERS = $input->{controllers} // {};
$BROKEN = $input->{broken} // '';
my $scfg = $IDS->{san};

# A controller appears in the kernel when nvme connect or its service ran.
sub appear($address) {
    $CONTROLLERS->{"nvme_$address"} = { subsystem => $scfg->{subsysnqn},
        transport => 'rdma', state => 'live', traddr => $address };
}

my %SCENARIOS = (
    activate => sub {
        $ON_COMMAND = sub { appear($input->{appears}) } if $input->{appears};
        $NVME->activate_storage('san', $scfg, $input->{cache});
        return 1;
    },
    connect => sub {
        $ON_COMMAND = sub ($command) {
            my ($address) = "@$command" =~ /--traddr (\S+)/ or return;
            die "portal\n  refused\n" if $address eq ($input->{refuse} // '');
            # With "together" a path answers only when all paths are tried.
            my $end = time() + 5;
            while ($input->{together} && (grep { /--traddr/ } commands()->@*) < 2) {
                die "the other path was not tried\n" if time() > $end;
                select(undef, undef, undef, 0.05);
            }
            appear($address);
        };
        return $PATHS->can('connect_storage')->('san') ? 1 : 0;
    },
    add => sub { $PATHS->can('assert_can_add')->('new', $input->{new}, $input->{key}); 1 },
    iser_states => sub { return $ISER->path_states($scfg) },
    iser_prepare => sub { $ISER->prepare($scfg); 1 },
    register => sub { $PATHS->can('register_node')->('san', $input->{volumes}); 1 },
    report => sub { return $PATHS->can('report')->() },
    boot => sub {
        no warnings 'once';
        $PVE::PVEToolkit::StoragePaths::BOOT_WAIT = $input->{wait} // 0;
        # With "recovers" the kernel restores its paths during the first pause.
        no warnings 'redefine';
        local *PVE::PVEToolkit::StoragePaths::pause = sub {
            $_->{state} = 'live' for $input->{recovers} ? values %$CONTROLLERS : ();
            sleep(1);
        };
        return $PATHS->can('connect_all')->();
    },
    unregister => sub { $PATHS->can('unregister_node')->(); 1 },
    iser_connect => sub {
        $ON_COMMAND = sub ($command) {
            my $target = $scfg->{target};
            return if "@$command" !~ /--mode discovery/;
            for my $address ('192.0.2.1', '198.51.100.1') {
                system('mkdir', '-p', "$dir/iscsi/$target/$address,3260,1");
                PVE::Tools::file_set_contents("$dir/iscsi/$target/$address,3260,1/iser", '');
            }
        };
        return $PATHS->can('connect_storage')->('san');
    },
    plugindata => sub {
        return { map { $_->type() => { api => $_->api(), data => $_->plugindata(),
            options => $_->options() } } $NVME, $ISER };
    },
);
local $SIG{__WARN__} = sub { };
my $result = eval { $SCENARIOS{$scenario}->() };
print $JSON->encode({ result => $result, error => $@ || undef, commands => commands() });
