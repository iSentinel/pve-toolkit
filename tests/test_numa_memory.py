"""Offline coverage for the native destination memory observation."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PERL = ROOT / 'source/pve9/pve-toolkit-core/usr/share/perl5'
REPORT = r"""
BEGIN {
    $INC{'PVE/INotify.pm'} = $INC{'PVE/Tools.pm'} = 1;
}
package PVE::INotify { sub nodename { 'node2' } }
package PVE::Tools {
    use Exporter 'import';
    our @EXPORT_OK = qw(file_read_firstline);
    sub file_read_firstline {
        my ($path) = @_;
        open(my $fh, '<', $path) or return undef;
        my $n = <$fh>;
        chomp($n) if defined $n;
        return $n;
    }
}
use JSON::PP;
require PVE::PVEToolkit::NumaMemory;
local $PVE::PVEToolkit::NumaMemory::SYSFS = shift;
print encode_json(PVE::PVEToolkit::NumaMemory::report());
"""


class NumaMemoryTests(unittest.TestCase):
    """Keep node and PCI fixtures private to each test."""

    def setUp(self) -> None:
        """Create an isolated sysfs snapshot with two host nodes."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.nodes = self.root / 'devices/system/node'
        self.pci = self.root / 'bus/pci/devices/0000:12:00.1'
        self.pci.mkdir(parents=True)
        (self.pci / 'physfn').symlink_to('../0000:12:00.0')
        (self.pci / 'numa_node').write_text('1\n')
        name = 'hugepages-1048576kB'
        (self.root / 'kernel/mm/hugepages' / name).mkdir(parents=True)
        for node in range(2):
            self.pool = self.nodes / f'node{node}/hugepages' / name
            self.pool.mkdir(parents=True)
            (self.pool / 'nr_hugepages').write_text('12\n')
            (self.pool / 'free_hugepages').write_text('3\n')

    def report(self) -> dict:
        """Run only the packaged observation with the private fixture."""
        done = subprocess.run(
            ['perl', '-I', str(PERL), '-e', REPORT, str(self.root)],
            text=True, capture_output=True, timeout=5)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn('0000:', done.stdout)
        self.assertNotIn(str(self.root), done.stdout)
        return json.loads(done.stdout)

    def test_topology(self) -> None:
        """Free counters and local VF counts remain separate by node."""
        data = self.report()
        self.assertEqual(data['node'], 'node2')
        self.assertEqual(data['schema'], 1)
        self.assertEqual(data['supports1024'], 1)
        self.assertEqual(data['supports2'], 0)
        self.assertEqual(data['nodes'], [
            {'id': i, 'vfs': i, 'pages1024': {'free': 3, 'total': 12}}
            for i in range(2)])

    def test_invalid_counts(self) -> None:
        """An unknown VF location or missing pool is never a zero."""
        (self.pci / 'numa_node').write_text('-1')
        for bad in ('13', '-1', '4294967296', 'private', ''):
            (self.pool / 'free_hugepages').write_text(bad)
            first, second = self.report()['nodes']
            self.assertNotIn('vfs', first)
            self.assertEqual(second, {'id': 1})
            self.assertIn('pages1024', first)

    def test_bounded(self) -> None:
        """Return no partial node set if the inventory is too large."""
        for node in range(2, 129):
            (self.nodes / f'node{node}').mkdir()
        self.assertEqual(self.report()['nodes'], [])

    def test_route(self) -> None:
        """The only accepted input is the destination node."""
        code = (PERL / 'PVE/API2/PVEToolkit.pm').read_text()
        route = code.split("path => 'numa-memory',")[1].split('});')[0]
        self.assertIn("method => 'GET', protected => 1, proxyto => 'node'",
                      route)
        self.assertIn("['perm', '/nodes/{node}', ['Sys.Audit']]", route)
        self.assertIn('additionalProperties => 0, properties => '
                      '{ node => _node() }', route)
        self.assertIn('NumaMemory::report()', route)


if __name__ == '__main__':
    unittest.main()
