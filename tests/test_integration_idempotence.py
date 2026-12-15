"""PVE file patches must not grow and must survive Proxmox VE updates.

The tests use small synthetic copies of the three PVE files that Core
patches (``index.html.tpl``, ``Nodes.pm`` and ``Qemu.pm``). They check:

* installing twice gives exactly the same bytes (no growth);
* after a PVE package update replaces a file with the stock version,
  installing again gives the same bytes as the first install;
* removing restores the stock bytes;
* old blocks in ``Scan.pm`` and ``AnyEvent.pm`` are cleaned up, and
  the files return to the bytes PVE shipped, confirmed by the dpkg
  checksum;
* dpkg triggers cover every patched file, so updates re-apply the patch.
"""

import hashlib
from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

from loguru import logger

from test_runtime_scope import INTEGRATION

ROOT = Path(__file__).resolve().parents[1]
CORE = ROOT / 'source/pve9/pve-toolkit-core'

STOCK_UI = '''<!DOCTYPE html>
<html>
  <head>
    <script src="/pve2/js/pvemanagerlib.js?ver=9.3.1"></script>
  </head>
</html>
'''

STOCK_NODES = '''package PVE::API2::Nodes::Nodeinfo;

use strict;
use base qw(PVE::RESTHandler);

__PACKAGE__->register_method({
    subclass => "PVE::API2::Hardware",
    path => 'hardware',
});

package PVE::API2::Nodes;

1;
'''


def _qemu_method(name):
    """Return one synthetic native method definition."""
    return (
        "__PACKAGE__->register_method({\n"
        f"    name => '{name}',\n"
        "    code => sub {\n"
        "        my ($param) = @_;\n\n"
        "        return;\n"
        "    }});\n\n"
    )


STOCK_QEMU = (
    "package PVE::API2::Qemu;\n\n"
    "my $update_vm_api = sub {\n"
    "    my ($param, $sync) = @_;\n\n"
    "    return;\n"
    "};\n\n"
    "__PACKAGE__->register_method({\n"
    "    name => 'update_vm',\n"
    "    code => $update_vm_api,\n"
    "});\n\n"
    "sub sync_update {\n"
    "    my ($param) = @_;\n"
    "    return &$update_vm_api($param, 1);\n"
    "}\n\n"
    + "".join(
        _qemu_method(name)
        for name in INTEGRATION.NATIVE_GUARDS
        if name != 'update_vm'
    )
    + "sub start {\n"
    "    my ($vmid) = @_;\n"
    "    PVE::QemuServer::vm_start($storecfg, $vmid, $params);\n"
    "}\n\n1;\n"
)

STOCK_SCAN = "package PVE::API2::Storage::Scan;\n\nuse strict;\n\n1;\n"
STOCK_HTTP = (
    "sub handle_request {\n"
    "    if ($path =~ m/^\\Q$base_uri\\E/) {\n    }\n}\n\n1;\n"
)
LEGACY_HTTP = STOCK_HTTP.replace(
    "    if ($path",
    "    # >>> PVE-TOOLKIT request dispatcher\n    old;\n"
    "    # <<< PVE-TOOLKIT request dispatcher\n    if ($path",
)


def old_install_scan(text):
    """Repeat what install_scan() of old releases did to Scan.pm.

    It removed its block and then added an empty line plus a new block
    at the end, so every install left one more empty line behind.
    """
    text = INTEGRATION.strip_block(
        text, INTEGRATION.SCAN_BEGIN, INTEGRATION.SCAN_END
    )
    return (
        f"{text}\n{INTEGRATION.SCAN_BEGIN}\nold\n{INTEGRATION.SCAN_END}\n"
    )


LEGACY_SCAN = old_install_scan(STOCK_SCAN)


def md5(text):
    """Return the checksum dpkg would record for this file text."""
    return hashlib.md5(text.encode('utf-8')).hexdigest()


class PatchFixture(unittest.TestCase):
    """Temporary PVE files; the module constants point at them."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name)
        self.files = {
            'UI': (base / 'index.html.tpl', STOCK_UI),
            'NODES': (base / 'Nodes.pm', STOCK_NODES),
            'QEMU': (base / 'Qemu.pm', STOCK_QEMU),
            'SCAN': (base / 'Scan.pm', LEGACY_SCAN),
            'HTTP': (base / 'AnyEvent.pm', LEGACY_HTTP),
        }
        for name, (path, text) in self.files.items():
            path.write_text(text)
            patcher = patch.object(INTEGRATION, name, path)
            patcher.start()
            self.addCleanup(patcher.stop)
        for name, value in (
            ('OPTIONAL_UI_DIR', base / 'js'),
            ('PLATFORM', base / 'platform.json'),
            ('DPKG_INFO', base / 'dpkg'),
        ):
            patcher = patch.object(INTEGRATION, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        INTEGRATION.DPKG_INFO.mkdir()
        self.write_md5sums('libpve-storage-perl', 'SCAN', md5(STOCK_SCAN))
        self.write_md5sums('libpve-http-server-perl', 'HTTP', md5(STOCK_HTTP))

    def path(self, name):
        return self.files[name][0]

    def write_md5sums(self, owner, name, digest):
        """Write a dpkg checksum list with one file of a PVE package."""
        relative = str(self.path(name)).lstrip('/')
        (INTEGRATION.DPKG_INFO / f'{owner}.md5sums').write_text(
            f'{digest}  {relative}\n'
        )

    def install(self):
        """Run the three installers and the legacy cleanup."""
        INTEGRATION.install_ui(self.path('UI'))
        INTEGRATION.install_nodes(self.path('NODES'))
        INTEGRATION.install_qemu(self.path('QEMU'))
        INTEGRATION.remove_legacy_hooks()

    def snapshot(self):
        return {
            name: path.read_bytes() for name, (path, _) in self.files.items()
        }


class Idempotence(PatchFixture):
    """Repeated installs never change or grow the patched files."""

    def test_install_places_every_block(self):
        self.install()
        qemu = self.path('QEMU').read_text()
        self.assertEqual(
            self.path('UI').read_text().count(INTEGRATION.UI_BEGIN), 1
        )
        self.assertEqual(
            self.path('NODES').read_text().count(INTEGRATION.NODES_BEGIN), 1
        )
        self.assertTrue(INTEGRATION.pre_start_valid(qemu))
        for action in INTEGRATION.NATIVE_GUARDS:
            self.assertTrue(
                INTEGRATION.native_guard_valid(qemu, action), action
            )

    def test_pre_start_hook_knows_incoming_migration(self):
        """On a migration target the VM config is still on the source node.

        The hook gets ``$migratedfrom`` and returns before it reads the
        config; otherwise every live migration fails (seen in the lab).
        """
        self.install()
        block = self.path('QEMU').read_text().split(INTEGRATION.QEMU_BEGIN)[1]
        self.assertIn('before_start($vmid, $migratedfrom)', block)
        hook = (CORE / 'usr/share/perl5/PVE/PVEToolkit/QemuHook.pm').read_text()
        body = hook.split('sub before_start {')[1].split('\n}')[0]
        self.assertLess(body.index('$migratedfrom'), body.index('require'))

    def test_nodes_block_sits_in_nodeinfo_package(self):
        self.install()
        text = self.path('NODES').read_text()
        block = text.index(INTEGRATION.NODES_BEGIN)
        self.assertLess(
            text.index('package PVE::API2::Nodes::Nodeinfo;'), block
        )
        self.assertLess(block, text.index('package PVE::API2::Nodes;'))
        self.assertLess(block, text.index('PVE::API2::Hardware'))

    def test_second_install_is_byte_identical(self):
        self.install()
        first = self.snapshot()
        for _ in range(3):
            self.install()
        self.assertEqual(self.snapshot(), first)

    def test_reinstall_after_package_update(self):
        """A PVE update restores stock files; the next install matches."""
        self.install()
        first = self.snapshot()
        for name in ('UI', 'NODES', 'QEMU'):
            path, stock = self.files[name]
            path.write_text(stock)
        self.install()
        self.assertEqual(self.snapshot(), first)

    def test_remove_restores_stock_bytes(self):
        self.install()
        INTEGRATION.remove(
            self.path('UI'), INTEGRATION.UI_BEGIN, INTEGRATION.UI_END
        )
        INTEGRATION.remove(
            self.path('NODES'), INTEGRATION.NODES_BEGIN, INTEGRATION.NODES_END
        )
        INTEGRATION.remove(
            self.path('QEMU'), INTEGRATION.QEMU_BEGIN, INTEGRATION.QEMU_END
        )
        qemu = INTEGRATION._strip_native_guards(self.path('QEMU').read_text())
        self.assertEqual(self.path('UI').read_text(), STOCK_UI)
        self.assertEqual(self.path('NODES').read_text(), STOCK_NODES)
        self.assertEqual(qemu, STOCK_QEMU)

    def test_legacy_blocks_are_removed(self):
        self.install()
        self.assertEqual(self.path('SCAN').read_text(), STOCK_SCAN)
        self.assertEqual(self.path('HTTP').read_text(), STOCK_HTTP)

    def test_unexpected_nodes_layout_is_refused(self):
        self.path('NODES').write_text('package Other;\n1;\n')
        with self.assertRaises(RuntimeError):
            INTEGRATION.install_nodes(self.path('NODES'))
        self.assertEqual(
            self.path('NODES').read_text(), 'package Other;\n1;\n'
        )

    def test_empty_nodeinfo_is_refused(self):
        """A registration after the next package is not used.

        Here Nodeinfo exists but has no registration of its own. The
        first one belongs to PVE::API2::Nodes, and putting the block
        there would register /toolkit at the wrong API level.
        """
        text = STOCK_NODES.replace(
            '__PACKAGE__->register_method({\n'
            '    subclass => "PVE::API2::Hardware",\n'
            "    path => 'hardware',\n"
            '});\n\n',
            '# __PACKAGE__->register_method( in a comment is ignored\n\n',
        ).replace(
            'package PVE::API2::Nodes;\n',
            'package PVE::API2::Nodes;\n\n'
            '__PACKAGE__->register_method({\n'
            '    subclass => "PVE::API2::Nodes::Nodeinfo",\n'
            "    path => '{node}',\n"
            '});\n',
        )
        self.path('NODES').write_text(text)
        with self.assertRaisesRegex(RuntimeError, 'left unchanged'):
            INTEGRATION.install_nodes(self.path('NODES'))
        self.assertEqual(self.path('NODES').read_text(), text)


class LegacyCleanup(PatchFixture):
    """Files patched by old releases return to the bytes PVE shipped."""

    def setUp(self):
        super().setUp()
        self.warnings = []
        handler = logger.add(self.warnings.append, level='WARNING')
        self.addCleanup(logger.remove, handler)

    def old_installs(self, count):
        """Leave Scan.pm as an old release would after ``count`` installs."""
        text = STOCK_SCAN
        for _ in range(count):
            text = old_install_scan(text)
        self.path('SCAN').write_text(text)

    def test_old_installs_restore_stock_scan(self):
        for count in (1, 3):
            with self.subTest(installs=count):
                self.old_installs(count)
                INTEGRATION.remove_legacy_hooks()
                self.assertEqual(self.path('SCAN').read_text(), STOCK_SCAN)
                self.assertEqual(self.warnings, [])

    def test_cleanup_twice_changes_nothing(self):
        self.old_installs(3)
        INTEGRATION.remove_legacy_hooks()
        before = self.path('SCAN').stat()
        INTEGRATION.remove_legacy_hooks()
        after = self.path('SCAN').stat()
        self.assertEqual(self.path('SCAN').read_text(), STOCK_SCAN)
        self.assertEqual(before.st_ino, after.st_ino)

    def test_unknown_stock_keeps_empty_lines(self):
        """Without a matching dpkg checksum no empty line is guessed away."""
        md5sums = INTEGRATION.DPKG_INFO / 'libpve-storage-perl.md5sums'
        for case in ('missing', 'mismatch'):
            with self.subTest(checksum=case):
                md5sums.unlink(missing_ok=True)
                if case == 'mismatch':
                    self.write_md5sums('libpve-storage-perl', 'SCAN', '0' * 32)
                self.warnings.clear()
                self.old_installs(3)
                INTEGRATION.remove_legacy_hooks()
                text = self.path('SCAN').read_text()
                self.assertEqual(text, STOCK_SCAN + '\n' * 3)
                self.assertEqual(len(self.warnings), 1)
                self.assertIn('dpkg --verify', self.warnings[0])


class UpdateTriggers(unittest.TestCase):
    """dpkg re-runs the Core refresh whenever PVE replaces a patched file."""

    def setUp(self):
        self.triggers = (CORE / 'DEBIAN/triggers').read_text().split('\n')
        self.postinst = (CORE / 'DEBIAN/postinst').read_text()

    def test_every_patched_file_has_a_trigger(self):
        interests = {
            line.split()[1]
            for line in self.triggers
            if line.startswith('interest')
        }
        for path in (INTEGRATION.UI, INTEGRATION.NODES, INTEGRATION.QEMU):
            self.assertIn(str(path), interests)
        self.assertIn('pve-toolkit-pve-refresh', interests)

    def test_legacy_files_have_no_trigger(self):
        text = '\n'.join(self.triggers)
        self.assertNotIn(str(INTEGRATION.SCAN), text)
        self.assertNotIn(str(INTEGRATION.HTTP), text)

    def test_triggered_refresh_reloads_the_pve_api(self):
        """After re-patching, PVE reloads pvedaemon and pveproxy itself."""
        branch = self.postinst.split('else', 1)[1]
        self.assertRegex(branch, r'pvetk_refresh')
        self.assertRegex(branch, r'dpkg-trigger --no-await pve-api-updates')
        self.assertLess(
            branch.index('pvetk_refresh'), branch.index('pve-api-updates')
        )


class GrowthLimits(PatchFixture):
    """A runaway patch is refused before it is written."""

    def test_abnormal_growth_is_refused(self):
        path = self.path('NODES')
        with self.assertRaises(RuntimeError):
            INTEGRATION.write_atomic(
                path, STOCK_NODES + 'x' * (INTEGRATION.MAX_WRITE_GROWTH + 1)
            )
        self.assertEqual(path.read_text(), STOCK_NODES)

    def test_install_growth_is_small_and_fixed(self):
        before = {name: len(text) for name, (_, text) in self.files.items()}
        self.install()
        self.install()
        after = {
            name: len(p.read_text()) for name, (p, _) in self.files.items()
        }
        for name in ('UI', 'NODES', 'QEMU'):
            self.assertLess(after[name] - before[name], 8192, name)
        self.assertIsNone(re.search(r'\n{3,}', self.path('NODES').read_text()))


if __name__ == '__main__':
    unittest.main()
