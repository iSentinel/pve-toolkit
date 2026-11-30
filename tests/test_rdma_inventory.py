"""Offline RDMA observation fixtures; no actual device access."""
from pathlib import Path
import tempfile
import unittest

from tools.rdma_inventory import inventory


class RDMAInventoryTests(unittest.TestCase):
    """Distinguish empty, incomplete and observed read-only inventory."""

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, relative, value):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)

    def test_missing_classes(self):
        data = inventory(self.root)
        self.assertIsNone(data['ports']['rows'])
        self.assertEqual(data['controllers']['state'], 'unavailable')
        self.assertFalse(data['complete'])

    def test_empty_classes(self):
        (self.root / 'infiniband').mkdir()
        (self.root / 'nvme').mkdir()
        data = inventory(self.root)
        self.assertTrue(data['complete'])
        self.assertEqual(data['ports']['rows'], [])
        self.assertFalse(data['apply_allowed'])
        self.assertFalse(data['ownership_verified'])

    def test_port_and_controller(self):
        self.write('infiniband/rdma0/ports/1/state', '4: ACTIVE\n')
        self.write('infiniband/rdma0/ports/1/link_layer', 'Ethernet\n')
        self.write('nvme/nvme2/transport', 'rdma\n')
        self.write('nvme/nvme2/state', 'live\n')
        data = inventory(self.root)
        self.assertTrue(data['complete'])
        self.assertEqual(data['ports']['rows'][0]['port_state'], '4: ACTIVE')
        self.assertEqual(data['controllers']['rows'][0]['controller'], 'nvme2')
        self.assertFalse(data['connectivity_verified'])

    def test_other_transports_excluded(self):
        for number, transport in enumerate(('pcie', 'tcp')):
            self.write(f'nvme/nvme{number}/transport', transport)
        self.assertEqual(inventory(self.root)['controllers']['rows'], [])
        self.assertEqual(inventory(self.root)['controllers']['state'], 'observed')

    def test_missing_transport_is_partial(self):
        (self.root / 'nvme/nvme1').mkdir(parents=True)
        data = inventory(self.root)
        self.assertEqual(data['controllers']['state'], 'partial')
        self.assertFalse(data['complete'])

    def test_partial_port_and_controller_states(self):
        self.write('infiniband/rdma0/ports/1/state', '1: DOWN')
        self.write('nvme/nvme2/transport', 'rdma')
        data = inventory(self.root)
        self.assertEqual(data['ports']['state'], 'partial')
        self.assertIsNone(data['ports']['rows'][0]['link_layer'])
        self.assertEqual(data['controllers']['state'], 'partial')
        self.assertIsNone(data['controllers']['rows'][0]['controller_state'])

    def test_attribute_length_limit(self):
        self.write('nvme/nvme2/transport', 'rdma')
        self.write('nvme/nvme2/state', 'x' * 300)
        data = inventory(self.root)
        self.assertEqual(data['controllers']['state'], 'partial')
        self.assertIsNone(data['controllers']['rows'][0]['controller_state'])
