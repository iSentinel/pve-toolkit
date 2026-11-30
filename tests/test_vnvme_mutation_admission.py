"""Verify public writes fail closed before any native worker or command."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from test_vnvme_recovery_authority import PERL, STUBS

ENGINE = (Path(__file__).resolve().parents[1] /
          'source/pve9/pve-toolkit-vnvme/usr/lib/pve-toolkit-vnvme/engine')
sys.path.insert(0, str(ENGINE))
from pve_toolkit_vnvme import cli, client  # noqa: E402


class MutationAdmissionTests(unittest.TestCase):
    """Keep the independent qualification gate closed with or without markers."""

    def perl(self, code):
        """Exercise the real Perl modules against isolated native stubs."""
        with tempfile.TemporaryDirectory() as directory:
            result = subprocess.run(
                ['perl', '-I', str(PERL), '-e', STUBS + code, directory],
                capture_output=True, check=True, timeout=5)
        return json.loads(result.stdout)

    def test_all_api_writes_refuse_before_native_access(self):
        errors = self.perl(r'''
my @errors;
for my $name (qw(create_unused attach detach set_params activate repair)) {
    eval { $PVE::RESTHandler::methods{"virtual_nvme_$name"}->{code}->({}); };
    push @errors, "$@";
}
print encode_json(\@errors);
''')
        self.assertEqual(len(errors), 6)
        self.assertTrue(all('mutation admission HOLD' in e for e in errors), errors)

    def test_worker_cannot_be_submitted(self):
        result = self.perl(r'''
my $rpc = PVE::RPCEnvironment::get();
eval { PVE::API2::VirtualNVMe::_logged_fork_worker($rpc, 'vnvmerepair',
    101, 'fixture@pam', 'repair', sub {die 'unexpected callback'}, {}); };
print encode_json({error=>"$@"});
''')
        self.assertIn('mutation admission HOLD', result['error'])

    def test_capabilities_do_not_advertise_writes(self):
        result = self.perl(r'''
no warnings 'redefine';
local *PVE::API2::VirtualNVMe::_helper_version=sub {'0.1.0'};
print encode_json($PVE::RESTHandler::methods{index}->{code}->({}));
''')
        for key in ('mutation_allowed', 'storage_volume_allocation', 'storage_delete',
                    'detach_delete_opt_in', 'storage_runtime_activation'):
            self.assertFalse(result[key], key)

    def test_cli_writes_refuse_before_dispatch(self):
        commands = [('attach', '--slot', 'unused0'), ('detach', '--index', '0'),
                    ('set-params', '--index', '0'), ('remap', '--map', '0=unused0'),
                    ('repair', '--apply')]
        for action, *extra in commands:
            for prefix in ([], ['--dry-run']):
                with self.subTest(action=action, prefix=prefix):
                    adapter = Mock()
                    args = cli.parser().parse_args(prefix + [action, '--vmid', '101'] + extra)
                    with self.assertRaisesRegex(client.VirtualNvmeError, 'mutation admission HOLD'):
                        cli.dispatch(args, adapter)
                    self.assertEqual(adapter.mock_calls, [])

    def test_read_only_dispatch_remains_available(self):
        adapter = Mock()
        for action in ('layout', 'candidates', 'preflight', 'verify', 'repair'):
            with self.subTest(action=action), patch.object(cli, action, return_value={}) as fn:
                cli.dispatch(cli.parser().parse_args([action, '--vmid', '101']), adapter)
                fn.assert_called_once()
                self.assertEqual(fn.call_args.args[:2], (adapter, '101'))

    def test_nonempty_activation_refused_before_storage_access(self):
        """Direct activation, VM start and bulk activation cannot bypass HOLD."""
        result = self.perl(r'''
no warnings 'redefine';
my $calls=0;
local *PVE::Storage::config=sub { $calls++; die 'unexpected storage'; };
local *PVE::VirtualNVMe::Activation::managed_volids=sub { ['fixture:vm-101-disk-0'] };
local *PVE::VirtualNVMe::Activation::volids_for_slots=sub { ['fixture:vm-101-disk-0'] };
local *PVE::VirtualNVMe::Activation::vm_has_virtual_nvme=sub { $_[0] == 101 };
local *PVE::VirtualNVMe::Activation::local_vmids=sub { [101] };
my @errors;
for my $code (
    sub { PVE::VirtualNVMe::Activation::activate_volids(['fixture:disk']) },
    sub { PVE::VirtualNVMe::Activation::activate_vm(101) },
    sub { PVE::VirtualNVMe::Activation::activate_slots(101,['unused0']) },
    sub { PVE::VirtualNVMe::Activation::activate_before_start(101) }) {
    eval { $code->() }; push @errors,"$@";
}
my $empty=PVE::VirtualNVMe::Activation::activate_volids([]);
my $unmanaged=PVE::VirtualNVMe::Activation::activate_before_start(102);
my $bulk=PVE::VirtualNVMe::Activation::activate_all_local();
print encode_json({errors=>\@errors,calls=>$calls,empty=>$empty,
    unmanaged=>$unmanaged,bulk=>$bulk});
''')
        self.assertEqual(result['calls'], 0)
        self.assertTrue(all('mutation admission HOLD' in err
                            for err in result['errors']), result)
        self.assertEqual(result['empty']['activated'], 0)
        self.assertEqual(result['unmanaged']['managed'], 0)
        self.assertEqual(result['bulk']['status'], 'error')
        self.assertEqual(result['bulk']['errors'], 1)
