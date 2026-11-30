"""Verify product-owned proxy routes and removal boundaries offline."""
from pathlib import Path
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'source/pve9'


class PrivateProxyNamespace(unittest.TestCase):
    """Exercise real Perl route matching without a live host."""

    def test_perl_proxy_target(self):
        for module, package, port in (
            ('timesync', 'PVEToolkitTimeSyncProxy', 9877),
            ('sriov', 'PVEToolkitSriovProxy', 9876),
        ):
            proxy = next(SOURCE.rglob(f'{package}.pm'))
            script = (
                f'require $ARGV[0]; '
                f'${package}::ENV_FILE = "/nonexistent-private-fixture"; '
                f'print {package}::_target_url(URI->new($ARGV[1]));'
            )
            result = subprocess.run(
                ['perl', '-MURI', '-e', script, str(proxy),
                 f'/pve-toolkit-{module}/api?x=1'],
                capture_output=True, text=True, check=True, timeout=5,
            )
            self.assertEqual(result.stdout, f'http://127.0.0.1:{port}/api?x=1')

    def test_no_foreign_cleanup(self):
        for module in ('timesync', 'sriov'):
            base = SOURCE / f'pve-toolkit-{module}'
            scripts = base / f'usr/lib/pve-toolkit-{module}/pve-integration'
            for name in ('install.sh', 'uninstall.sh'):
                body = (scripts / name).read_text()
                self.assertNotIn('rm -', body)
                self.assertNotIn('rmdir ', body)
        postrm = SOURCE / 'pve-toolkit-vnvme/DEBIAN/postrm'
        self.assertEqual(postrm.read_text().splitlines()[-1], 'exit 2')

    def test_core_dispatch_matches_only_product_routes(self):
        proxy = next(SOURCE.rglob('PVEToolkit/Proxy.pm'))
        script = '''
require $ARGV[0];
no warnings 'redefine';
*PVE::PVEToolkit::Proxy::_load_handler = sub { 1 };
*PVEToolkitTimeSyncProxy::handle = sub {};
*PVEToolkitSriovProxy::handle = sub {};
for my $path (@ARGV[1..$#ARGV]) {
    print PVE::PVEToolkit::Proxy::handle(undef, undef, 'GET', undef, $path);
}
'''
        paths = ['/pve-toolkit-timesync/api', '/pve-toolkit-sriov/api',
                 '/foreign-sriov/api', '/foreign-clock/api', '/pve-toolkit-timesync-other/api']
        result = subprocess.run(['perl', '-e', script, str(proxy), *paths],
                                check=True, capture_output=True, text=True, timeout=5)
        self.assertEqual(result.stdout, '11000')
