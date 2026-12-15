"""Tests for the vzdump backup guard of VMs with Virtual NVMe disks.

vzdump saves only the disks listed in the VM config. In the lab a backup
of a VM with a Virtual NVMe disk reported success but did not contain
that disk. Core now puts one marked block into PVE/VZDump/QemuServer.pm
that refuses such a backup. The block must follow the project rules:
repeated installs give the same bytes, removal gives the stock bytes,
and a qemu-server update re-applies it through a dpkg trigger.
"""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from test_core_integration_admission import load

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / 'source/pve9/pve-toolkit-core'
HOOK = CORE / 'usr/share/perl5/PVE/PVEToolkit/QemuHook.pm'
INTEGRATION = load('integration')

# Shortened copy of prepare() from qemu-server 9.x.
STOCK_VZDUMP = '''package PVE::VZDump::QemuServer;

use strict;

sub prepare {
    my ($self, $task, $vmid, $mode) = @_;

    $task->{disks} = [];

    my $conf = $self->{vmlist}->{$vmid} = PVE::QemuConfig->load_config($vmid);

    $self->loginfo("VM Name: $conf->{name}")
        if defined($conf->{name});
}

1;
'''


class BackupGuardFixture(unittest.TestCase):
    """A temporary QemuServer.pm; the module constant points at it."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.path = base / 'QemuServer.pm'
        self.path.write_text(STOCK_VZDUMP)
        for name, value in (('VZDUMP', self.path),
                            ('PLATFORM', base / 'platform.json')):
            patcher = patch.object(INTEGRATION, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def install(self):
        """Install the guard into the temporary file."""
        INTEGRATION.install_vzdump(self.path)
        return self.path.read_text()


class Placement(BackupGuardFixture):
    """The guard runs before vzdump reads the VM config."""

    def test_guard_sits_right_before_the_config_read(self):
        text = self.install()
        self.assertTrue(INTEGRATION.vzdump_guard_valid(text))
        self.assertLess(text.index(INTEGRATION.VZDUMP_BEGIN),
                        text.index('load_config($vmid)'))
        self.assertIn('QemuHook::guard_backup($vmid)', text)

    def test_guard_keeps_the_anchor_indentation(self):
        text = self.install()
        line = next(row for row in text.splitlines()
                    if 'guard_backup' in row)
        self.assertTrue(line.startswith('    eval'))

    def test_missing_anchor_leaves_the_file_unchanged(self):
        self.path.write_text('package Other;\n1;\n')
        with self.assertRaises(RuntimeError):
            INTEGRATION.install_vzdump(self.path)
        self.assertEqual(self.path.read_text(), 'package Other;\n1;\n')

    def test_config_read_outside_prepare_is_refused(self):
        """A matching line in another sub must not get the guard.

        After a PVE update prepare() might no longer read the config with
        that line. The guard would then never run, so nothing is written
        and the check reports the guard as missing.
        """
        line = '    my $conf = $self->{vmlist}->{$vmid} = '
        moved = STOCK_VZDUMP.replace(line, '    # moved\n    my $x = ')
        moved += ('sub other {\n' + line
                  + 'PVE::QemuConfig->load_config($vmid);\n}\n')
        self.path.write_text(moved)
        with self.assertRaises(RuntimeError):
            INTEGRATION.install_vzdump(self.path)
        self.assertEqual(self.path.read_text(), moved)
        block = INTEGRATION._vzdump_block('    ')
        guarded = moved.replace('sub other {\n', 'sub other {\n' + block)
        self.assertFalse(INTEGRATION.vzdump_guard_valid(guarded))

    def test_moved_guard_is_reported(self):
        text = self.install()
        end = INTEGRATION.VZDUMP_END + '\n'
        moved = text.replace(end, end + '    1;\n', 1)
        self.assertFalse(INTEGRATION.vzdump_guard_valid(moved))


class Idempotence(BackupGuardFixture):
    """Repeated installs and removal follow the project update rules."""

    def test_repeated_install_gives_the_same_bytes(self):
        first = self.install()
        for _ in range(3):
            self.assertEqual(self.install(), first)

    def test_install_after_qemu_server_update(self):
        first = self.install()
        self.path.write_text(STOCK_VZDUMP)
        self.assertEqual(self.install(), first)

    def test_remove_gives_the_stock_bytes(self):
        self.install()
        INTEGRATION.remove(self.path, INTEGRATION.VZDUMP_BEGIN,
                           INTEGRATION.VZDUMP_END)
        self.assertEqual(self.path.read_text(), STOCK_VZDUMP)


class Wiring(unittest.TestCase):
    """The guard is part of install, remove, triggers and the Perl hook."""

    def test_trigger_reapplies_after_qemu_server_update(self):
        triggers = (CORE / 'DEBIAN/triggers').read_text().split()
        self.assertIn(str(INTEGRATION.VZDUMP), triggers)

    def test_file_is_in_the_rollback_snapshot(self):
        self.assertIn(INTEGRATION.VZDUMP, INTEGRATION._patched_files())

    def test_hook_refuses_only_virtual_nvme_vms(self):
        hook = HOOK.read_text()
        body = hook.split('sub guard_backup {')[1].split('\n}')[0]
        self.assertLess(body.index('vm_has_virtual_nvme'),
                        body.index('die '))
        self.assertIn('return 1 if !-f $VNVME_ACTIVATION', body)


if __name__ == '__main__':
    unittest.main()
