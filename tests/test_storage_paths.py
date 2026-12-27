"""Check the NVMe/RDMA and iSER storage types without a PVE host.

``storage_paths.pl`` loads the real Perl modules with stand-ins for PVE. It
records commands instead of running them. The kernel state comes from a
temporary folder.
"""
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
STORAGE = ROOT / 'source/pve9/pve-toolkit-storage'
CATALOG = (ROOT / 'source/pve9/pve-toolkit-core/usr/share/pve-toolkit/ui'
           / 'diagnostic-messages.json')
NQN = 'nqn.2026-12.invalid.example:san'
IQN = 'iqn.2026-12.invalid.example:san'
NVME = {'type': 'pvetk-nvme-rdma', 'subsysnqn': NQN,
        'portals': '192.0.2.1,198.51.100.1'}
ISER = {'type': 'pvetk-iser', 'target': IQN, 'portal': '192.0.2.1'}
SERVICE = 'pve-toolkit-storage-connect@san.service'


def controller(address: str, state: str = 'live',
               transport: str = 'rdma') -> dict:
    """Describe one NVMe controller as the PVE module reports it."""
    return {'traddr': address, 'state': state, 'transport': transport,
            'subsystem': NQN}


class StoragePathCase(unittest.TestCase):
    """Common temporary folder and runner of the Perl scenarios."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        for name in ('run', 'nodes/node1', 'nodes/node2',
                     'sys/class/infiniband/rdma0'):
            (self.dir / name).mkdir(parents=True)

    def run_scenario(self, scenario: str, **data) -> dict:
        """Run one scenario and return its result, error and commands."""
        done = subprocess.run(
            ['perl', '-I', str(STORAGE / 'usr/share/perl5'),
             str(ROOT / 'tests/storage_paths.pl'), scenario, str(self.dir)],
            input=json.dumps(data), capture_output=True, text=True,
            timeout=20)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def write(self, name: str, text: str) -> None:
        """Create one file below the temporary folder."""
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def results(self) -> dict:
        """Read the stored results of the connection attempts."""
        return json.loads((self.dir / 'run/san.json').read_text())

    def fail_portals(self, age: int) -> None:
        """Store a failed attempt of both paths, ``age`` seconds ago."""
        row = {'time': int(time.time()) - age, 'error': 'no answer'}
        self.write('run/san.json', json.dumps(
            {'192.0.2.1:4420': row, '198.51.100.1:4420': row}))


class ActivationTests(StoragePathCase):
    """PVE calls activation for every status check and before every use."""

    def activate(self, controllers: dict, **data) -> dict:
        return self.run_scenario('activate', ids={'san': NVME},
                                 controllers=controllers, **data)

    def test_complete_storage_starts_nothing(self):
        answer = self.activate({'a': controller('192.0.2.1'),
                                'b': controller('198.51.100.1')})
        self.assertIsNone(answer['error'])
        self.assertEqual(answer['commands'], [])

    def test_one_missing_path_is_connected_in_background(self):
        answer = self.activate({'a': controller('192.0.2.1')})
        self.assertIsNone(answer['error'])
        self.assertEqual(answer['commands'],
                         [f'systemctl start --no-block {SERVICE}'])

    def test_status_check_never_waits(self):
        answer = self.activate({}, cache={'status_only': 1})
        self.assertIn('no working path', answer['error'])
        self.assertEqual(answer['commands'],
                         [f'systemctl start --no-block {SERVICE}'])

    def test_first_use_waits_for_the_connection(self):
        answer = self.activate({}, appears='192.0.2.1')
        self.assertIsNone(answer['error'])
        self.assertEqual(answer['commands'], [f'systemctl start {SERVICE}'])

    def test_path_known_to_the_kernel_is_left_to_the_kernel(self):
        answer = self.activate({
            'a': controller('192.0.2.1', 'connecting'),
            'b': controller('198.51.100.1', 'connecting')})
        self.assertIn('the kernel is restoring', answer['error'])
        self.assertEqual(answer['commands'], [])

    def test_tcp_controller_is_not_a_path(self):
        answer = self.activate({'a': controller('192.0.2.1', transport='tcp')},
                               cache={'status_only': 1})
        self.assertIn('no working path', answer['error'])

    def test_failed_path_waits_a_minute(self):
        for age, attempts in ((10, 0), (61, 1), (-500, 1)):
            with self.subTest(age=age):
                self.fail_portals(age)
                answer = self.activate({}, cache={'status_only': 1})
                self.assertEqual(len(answer['commands']), attempts)
                self.assertIn('192.0.2.1:4420: no answer', answer['error'])


class ConnectTests(StoragePathCase):
    """The service tries every missing path, and one failure is not the end."""

    def test_second_path_is_tried_after_a_failure(self):
        answer = self.run_scenario('connect', ids={'san': NVME},
                                   refuse='192.0.2.1')
        self.assertEqual(answer['result'], 0)
        self.assertEqual(self.results()['192.0.2.1:4420']['error'],
                         'portal refused')
        self.assertNotIn('198.51.100.1:4420', self.results())

    def test_paths_are_tried_at_the_same_time(self):
        answer = self.run_scenario('connect', ids={'san': NVME}, together=1)
        self.assertEqual(answer['result'], 1)

    def test_kernel_never_gives_up_a_connected_path(self):
        answer = self.run_scenario('connect', ids={'san': NVME})
        self.assertEqual(answer['result'], 1)
        connects = [c for c in answer['commands'] if 'connect' in c]
        self.assertEqual(len(connects), 2)
        for command in connects:
            self.assertIn('--transport=rdma', command)
            self.assertIn('--ctrl-loss-tmo=-1', command)

    def test_node_without_rdma_device_gets_a_clear_reason(self):
        (self.dir / 'sys/class/infiniband/rdma0').rmdir()
        self.run_scenario('connect', ids={'san': NVME})
        self.assertEqual(self.results()['192.0.2.1:4420']['error'],
                         'this node has no RDMA device')

    def test_storage_of_another_node_is_refused(self):
        other = {**NVME, 'nodes': {'node2': 1}}
        answer = self.run_scenario('connect', ids={'san': other})
        self.assertIn('not a Toolkit storage of this node', answer['error'])


class IserTests(StoragePathCase):
    """iSER is off by default and tells its sessions from plain iSCSI."""

    def add_session(self, number: int, driver: str, address: str,
                    state: str) -> None:
        """Create the kernel files of one iSCSI session."""
        base = f'sys/devices/host{number}/session{number}'
        self.write(f'{base}/targetname', IQN)
        self.write(f'{base}/state', state)
        link = self.dir / f'sys/class/iscsi_session/session{number}'
        link.parent.mkdir(parents=True, exist_ok=True)
        link.symlink_to(f'../../devices/host{number}/session{number}')
        self.write(f'sys/class/scsi_host/host{number}/proc_name', driver)
        connection = f'sys/class/iscsi_connection/connection{number}:0'
        self.write(f'{connection}/persistent_address', address)
        self.write(f'{connection}/persistent_port', '3260')

    def states(self) -> dict:
        answer = self.run_scenario('iser_states', ids={'san': ISER})
        return {row['portal']: row['state'] for row in answer['result']}

    def test_states(self):
        self.assertEqual(self.states(), {'192.0.2.1': 'missing'})
        self.add_session(1, 'iscsi_iser', '192.0.2.1', 'LOGGED_IN')
        self.add_session(2, 'iscsi_iser', '2001:db8::1', 'FAILED')
        self.add_session(3, 'iscsi_tcp', '203.0.113.1', 'LOGGED_IN')
        self.write(f'iscsi/{IQN}/198.51.100.1,3260,1/iser', '')
        self.write(f'iscsi/{IQN}/203.0.113.9,3260,1/default', '')
        self.assertEqual(self.states(), {
            '192.0.2.1:3260': 'live', '[2001:db8::1]:3260': 'waiting',
            '198.51.100.1:3260': 'missing'})

    def test_off_by_default_and_reason_is_translated(self):
        answer = self.run_scenario('iser_prepare', ids={'san': ISER})
        self.assertEqual(answer['commands'], [])
        known = [row.get('source')
                 for row in json.loads(CATALOG.read_text())['messages']]
        self.assertIn(answer['error'].strip(), known)

    def test_boot_does_not_wait_for_a_switched_off_type(self):
        answer = self.run_scenario('boot', ids={'san': ISER})
        self.assertEqual(answer['result'], [])
        self.write('iser.enabled', '')
        answer = self.run_scenario('boot', ids={'san': ISER})
        self.assertEqual(answer['result'], ['san'])


    def test_first_contact_connects_every_portal(self):
        """The way the default port is written makes no difference."""
        self.write('iser.enabled', '')
        for portal in ('192.0.2.1', '192.0.2.1:3260'):
            with self.subTest(portal=portal):
                storage = {**ISER, 'portal': portal}
                answer = self.run_scenario('iser_connect', ids={'san': storage})
                self.assertIsNone(answer['error'])
                logins = [c for c in answer['commands'] if '--login' in c]
                self.assertEqual(len(logins), 2)
                shutil.rmtree(self.dir / 'iscsi')


class BootTests(StoragePathCase):
    """Guests wait until every path works, but only for a limited time."""

    def boot(self, state: str, **data) -> dict:
        return self.run_scenario('boot', ids={'san': NVME}, controllers={
            'a': controller('192.0.2.1'),
            'b': controller('198.51.100.1', state)}, **data)

    def test_all_paths_work(self):
        self.assertEqual(self.boot('live')['result'], [])

    def test_waiting_path_is_not_complete_and_left_to_the_kernel(self):
        answer = self.boot('connecting', wait=2)
        self.assertEqual(answer['result'], ['san'])
        self.assertEqual(answer['commands'], [])

    def test_waiting_path_that_returns_ends_the_wait(self):
        started = time.monotonic()
        answer = self.boot('connecting', wait=60, recovers=1)
        self.assertEqual(answer['result'], [])
        self.assertLess(time.monotonic() - started, 15)


class ClusterTests(StoragePathCase):
    """The type must be known on every node before a storage uses it."""

    def add(self, **data) -> str | None:
        return self.run_scenario('add', new=NVME, key='subsysnqn',
                                 **data)['error']

    def test_add_needs_the_package_on_every_node(self):
        self.write('nodes/node1/pve-toolkit-storage.json', '{}')
        self.assertIsNone(self.add(nodes=['node1']))
        self.assertIn('missing on: node2', self.add(nodes=['node1', 'node2']))

    def test_one_storage_system_has_one_storage(self):
        self.write('nodes/node1/pve-toolkit-storage.json', '{}')
        native = {'type': 'nvmeof', 'subsysnqn': NQN}
        self.assertIn("storage 'tcp' already uses", self.add(ids={'tcp': native}))

    def test_report_names_nodes_with_other_volumes(self):
        for node, volume in (('node1', 'uuid.1'), ('node2', 'uuid.2')):
            self.write(f'nodes/{node}/pve-toolkit-storage.json',
                       json.dumps({'storages': {'san': [volume]}}))
        self.fail_portals(5)
        answer = self.run_scenario('report', ids={'san': NVME},
                                   nodes=['node1', 'node2'],
                                   controllers={'a': controller('192.0.2.1')})
        live, missing = answer['result']
        self.assertEqual((live['state'], live['volumes'], live['differs']),
                         ('live', 1, ['node2']))
        self.assertNotIn('error', live)
        self.assertEqual((missing['state'], missing['error']),
                         ('missing', 'no answer'))

    def test_unchanged_volumes_are_not_written_again(self):
        self.run_scenario('register', volumes=['uuid.1'])
        path = self.dir / 'nodes/node1/pve-toolkit-storage.json'
        path.chmod(0o444)
        before = path.stat().st_mtime_ns
        self.run_scenario('register', volumes=['uuid.1'])
        self.assertEqual(path.stat().st_mtime_ns, before)


class PackageTests(StoragePathCase):
    """Contracts between the package, systemd and PVE."""

    def test_types_offer_no_content_and_match_the_pve_interface(self):
        types = self.run_scenario('plugindata')['result']
        self.assertEqual(set(types), {'pvetk-nvme-rdma', 'pvetk-iser'})
        for entry in types.values():
            self.assertEqual(entry['api'], 17)
            self.assertEqual(entry['data']['content'], [{'none': 1}] * 2)
            self.assertNotIn('content', entry['options'])

    def test_boot_unit_runs_before_guests_with_a_limit(self):
        unit = (STORAGE / 'usr/lib/systemd/system'
                / 'pve-toolkit-storage-connect.service').read_text()
        self.assertIn('Before=pve-guests.service pve-ha-lrm.service', unit)
        self.assertRegex(unit, r'(?m)^TimeoutStartSec=\d+$')
        self.assertNotIn('RequiredBy', unit)

    def run_prerm(self, helper: str, action: str = 'remove') -> int:
        """Run the removal script with another program as its helper."""
        script = (STORAGE / 'DEBIAN/prerm').read_text()
        script = script.replace('/usr/lib/pve-toolkit-storage/connect', helper)
        script = script.replace('timeout 60', 'timeout 1')
        script = script.replace('deb-systemd-invoke', 'no-such-command')
        return subprocess.run(['sh', '-c', script, 'prerm', action],
                              capture_output=True, timeout=10).returncode

    def test_removal_needs_a_withdrawn_node(self):
        hanging = self.dir / 'hanging'
        hanging.write_text('#!/bin/sh\nexec sleep 5\n')
        hanging.chmod(0o755)
        self.assertEqual(self.run_prerm('true'), 0)
        self.assertEqual(self.run_prerm('false'), 1)
        self.assertEqual(self.run_prerm(str(hanging)), 1)
        self.assertEqual(self.run_prerm('false', 'upgrade'), 0)

    def test_node_is_withdrawn_only_when_nothing_needs_the_package(self):
        marker = self.dir / 'nodes/node1/pve-toolkit-storage.json'
        marker.write_text('{}')
        # Without a cluster database there is no cluster to protect.
        self.assertIsNone(self.run_scenario('unregister')['error'])
        self.write('config.db', '')
        for data, reason in (
                ({'ids': {'san': NVME}}, 'need the package: san'),
                ({'ids': {'san': ISER}}, 'need the package: san'),
                ({'broken': 'mount'}, 'not mounted'),
                ({'broken': 'read'}, 'cannot read'),
                ({'broken': 'lock'}, 'no quorum')):
            with self.subTest(reason=reason, data=data):
                answer = self.run_scenario('unregister', **data)
                self.assertIn(reason, answer['error'])
                self.assertTrue(marker.exists())
        native = {'tcp': {'type': 'nvmeof', 'subsysnqn': NQN}}
        self.assertIsNone(self.run_scenario('unregister', ids=native)['error'])
        self.assertFalse(marker.exists())
        self.assertIsNone(self.run_scenario('unregister')['error'])

    def test_iser_switch(self):
        tool = (STORAGE / 'usr/sbin/pve-toolkit-storage-iser').read_text()
        marker = self.dir / 'etc/storage-iser.enabled'
        tool, count = re.subn(r"Path\('/etc/pve-toolkit/[^']+'\)",
                              f"Path('{marker}')", tool)
        self.assertEqual(count, 1)
        for arguments, code, present in (
                ('enable', 2, False), ('enable --confirm --dry-run', 0, False),
                ('enable --confirm', 0, True), ('status', 0, True),
                ('disable', 0, False), ('disable', 0, False)):
            with self.subTest(arguments=arguments):
                done = subprocess.run(
                    ['python3', '-c', tool, *arguments.split()],
                    capture_output=True, timeout=10)
                self.assertEqual(done.returncode, code, done.stderr)
                self.assertEqual(marker.exists(), present)


if __name__ == '__main__':
    unittest.main()
