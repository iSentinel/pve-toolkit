"""PVE file patches must not grow and must survive Proxmox VE updates.

The tests use small synthetic copies of the three PVE files that Core
patches (``index.html.tpl``, ``Nodes.pm`` and ``Qemu.pm``). They check:

* installing twice gives exactly the same bytes (no growth);
* after a PVE package update replaces a file with the stock version,
  installing again gives the same bytes as the first install;
* removing restores the stock bytes;
* old blocks in ``Scan.pm`` and ``AnyEvent.pm`` are cleaned up;
* dpkg triggers cover every patched file, so updates re-apply the patch.
"""

from pathlib import Path
import re
import tempfile
import unittest
from unittest.mock import patch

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

LEGACY_SCAN = (
    "package PVE::API2::Storage::Scan;\n1;\n\n"
    "# PVE-TOOLKIT BEGIN\nold\n# PVE-TOOLKIT END\n"
)
LEGACY_HTTP = (
    "sub handle_request {\n"
    "    # >>> PVE-TOOLKIT request dispatcher\n    old;\n"
    "    # <<< PVE-TOOLKIT request dispatcher\n"
    "    if ($path =~ m/^\\Q$base_uri\\E/) {\n    }\n}\n"
)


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
        ):
            patcher = patch.object(INTEGRATION, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def path(self, name):
        return self.files[name][0]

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
        self.assertEqual(
            self.path('SCAN').read_text(),
            'package PVE::API2::Storage::Scan;\n1;\n\n',
        )
        self.assertNotIn('PVE-TOOLKIT', self.path('HTTP').read_text())

    def test_unexpected_nodes_layout_is_refused(self):
        self.path('NODES').write_text('package Other;\n1;\n')
        with self.assertRaises(RuntimeError):
            INTEGRATION.install_nodes(self.path('NODES'))
        self.assertEqual(
            self.path('NODES').read_text(), 'package Other;\n1;\n'
        )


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
