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

    def test_only_live_iser_devices_provide_comparison_evidence(self) -> None:
        """A TCP session with the same IQN cannot mask a missing WWID."""
        self.add_session(1, 'iscsi_iser', '192.0.2.1', 'LOGGED_IN')
        self.add_session(2, 'iscsi_tcp', '198.51.100.1', 'LOGGED_IN')
        self.write('sys/block/sdb/device/wwid', 'tcp-id')
        devices = {'sda': {'session': 1, 'target': IQN},
                   'sdb': {'session': 2, 'target': IQN}}

        def read() -> dict:
            """Read only the test node through the comparison API."""
            answer = self.run_scenario(
                'compare', ids={'san': ISER}, devices=devices,
                allowed={'/storage/san': True}, digest='b' * 40)
            self.assertIsNone(answer['error'])
            self.assertEqual(answer['commands'], [])
            return answer['result'][0]

        self.assertNotIn('wwid_set', read())
        self.write('iser.enabled', '')
        self.assertNotIn('wwid_set', read())
        self.write('sys/block/sda/device/wwid', 'iser-id')
        result = read()
        self.assertEqual(result['volumes'], 1)
        self.assertIn('wwid_set', result)

    def test_native_iscsi_uses_only_tcp_and_deduplicates_luns(self) -> None:
        """Two sessions with one WWID count once, iSER cannot supply a LUN."""
        for i in range(1, 4):
            driver = 'iscsi_iser' if i == 3 else 'iscsi_tcp'
            self.add_session(i, driver, f'192.0.2.{i}', 'LOGGED_IN')
        devices = {}
        for i, dev in enumerate(('sda', 'sdb', 'sdc'), 1):
            devices[dev] = {'session': i, 'target': IQN, 'lun': 0}
            ident = 'other-id' if i == 3 else 'common-id'
            self.write(f'sys/block/{dev}/device/wwid', ident)
            self.write(f'sys/block/{dev}/size', '8192')
            self.write(f'sys/block/{dev}/queue/logical_block_size', '512')
            self.write(f'sys/block/{dev}/queue/physical_block_size', '4096')

        def read() -> list[dict]:
            """Read the kernel fixture in native iSCSI mode."""
            answer = self.run_scenario(
                'compare', ids={'san': {**ISER, 'type': 'iscsi'}},
                devices=devices, digest='a' * 40, allowed={'/storage/san': True})
            self.assertIsNone(answer['error'])
            self.assertEqual(answer['commands'], [])
            return answer['result']

        for i, value in enumerate(('120', '-1', '900'), 1):
            self.write(f'sys/devices/host{i}/session{i}/recovery_tmo', value)
        rows = read()
        self.assertEqual(rows[0]['timeouts'], [
            {'recovery_tmo': '120'}, {'recovery_tmo': 'off'}])
        self.assertNotIn('timeouts', rows[1])
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['volumes'], 1)
        self.assertEqual(rows[0]['layout'][0]['address'], 0)
        self.assertEqual(rows[0]['layout'][0]['logical'], 512)
        self.assertNotIn('layout', rows[1])
        self.assertNotIn('common-id', json.dumps(rows))
        devices['sdb']['lun'] = 2
        self.assertNotIn('wwid_set', read()[0])

    def dm_layout(self, devices: dict) -> dict:
        """Read the first LUN without running multipathd."""
        reply = self.run_scenario(
            'compare', ids={'san': {**ISER, 'type': 'iscsi'}},
            devices=devices, digest='a' * 40, allowed={'/storage/san': True})
        self.assertIsNone(reply['error'])
        self.assertEqual(reply['commands'], [])
        self.assertNotIn('private', json.dumps(reply))
        return reply['result'][0]['layout'][0]

    def test_dm_policy_needs_exact_map_acl_and_stable_scope(self) -> None:
        """The cluster policy is optional and separate from live evidence."""
        devices = {}
        for i, dev in enumerate(('sda', 'sdb'), 1):
            self.add_session(i, 'iscsi_tcp', f'192.0.2.{i}', 'LOGGED_IN')
            devices[dev] = {'session': i, 'target': IQN, 'lun': 0}
            self.write(f'sys/block/{dev}/device/wwid', 'private-id')
            self.write(f'sys/block/{dev}/device/timeout', str(i * 30))
            self.write(f'sys/block/{dev}/holders/dm-4', '')
            self.write(f'sys/block/dm-4/slaves/{dev}', '')
        self.write('sys/block/dm-4/dm/uuid', 'mpath-private-map')
        policy = {'no-path-retry': 'queue', 'paths-expected': 4,
                  'alias': 'private-alias', 'nodes': {'node1': 1}}

        def read(audit: bool = True, **options) -> dict:
            """Read the storage through the packaged API method."""
            maps = options.pop('maps', {'private-map': policy})
            reply = self.run_scenario(
                'compare', ids={'san': {**ISER, 'type': 'iscsi'}},
                devices=devices, digest='b' * 40, maps=maps,
                allowed={'/storage/san': True, '/': audit}, **options)
            self.assertIsNone(reply['error'])
            self.assertEqual(reply['commands'], [])
            self.assertNotIn('private', json.dumps(reply))
            return reply['result'][0]['layout'][0]

        self.assertEqual(read()['dm_policy'], {'expected': 4, 'retry': 'queue'})
        for result in (read(False), read(changed={}),
                       read(maps={'private-id': policy}),
                       read(maps={'private-map': {**policy, 'nodes': {'n': 1}}})):
            self.assertNotIn('dm_policy', result)
            self.assertEqual(result['command_seconds'], [30, 60])
        self.write('sys/block/sda/device/timeout', '-1')
        self.assertEqual(read()['command_seconds'], [60])
        self.write('sys/block/dm-4/slaves/sdc', '')
        self.assertNotIn('command_seconds', read())
        self.assertNotIn('dm_policy', read())

    def test_dm_requires_exact_membership_and_alua_handler(self) -> None:
        """Reject non-multipath holders and a map containing unrelated legs."""
        devices = {}
        for i, dev in enumerate(('sda', 'sdb'), 1):
            self.add_session(i, 'iscsi_tcp', f'192.0.2.{i}', 'LOGGED_IN')
            devices[dev] = {'session': i, 'target': IQN, 'lun': 0}
            base = f'sys/block/{dev}'
            self.write(f'{base}/device/wwid', 'private-id')
            self.write(f'{base}/device/state', 'running')
            self.write(f'{base}/device/dh_state', 'alua')
            state = 'active/optimized' if i == 1 else 'standby'
            self.write(f'{base}/device/access_state', state)
            self.write(f'{base}/holders/dm-9', '')
            self.write(f'sys/block/dm-9/slaves/{dev}', '')
        uuid = 'sys/block/dm-9/dm/uuid'
        self.write(uuid, 'LVM-private')
        self.assertNotIn('access', self.dm_layout(devices))
        self.write(uuid, 'mpath-private')
        self.assertEqual(self.dm_layout(devices)['access'], {
            'kind': 'dm', 'optimized': 1, 'nonoptimized': 0,
            'changing': 0, 'unknown': 0, 'standby': 1, 'unavailable': 0})
        self.write('sys/block/sda/device/dh_state', 'other')
        self.write('sys/block/sdb/device/state', 'offline')
        access = self.dm_layout(devices)['access']
        self.assertEqual(access['unknown'], 1)
        self.assertEqual(access['unavailable'], 1)
        self.write('sys/block/dm-9/slaves/sdc', '')
        self.assertNotIn('access', self.dm_layout(devices))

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


class ComparisonTests(StoragePathCase):
    """Live reports must not treat a saved volume list as current evidence."""

    def compare(self, *, storage: dict = NVME, live: bool = True,
                allowed: bool = True, **kwargs) -> list[dict]:
        """Read the actual API handler against a fixture, without PVE."""
        controllers = {'a': {**controller('192.0.2.1'),
                             'subsystem': storage.get('subsysnqn')}} if live else {}
        answer = self.run_scenario(
            'compare', ids={'san': storage}, controllers=controllers,
            allowed={'/storage/san': allowed}, digest='a' * 40, **kwargs)
        self.assertIsNone(answer['error'])
        self.assertEqual(answer['commands'], [])
        return answer['result']

    def test_lost_paths_and_reused_name_ignore_saved_reports(self) -> None:
        """Old matching records cannot establish current agreement."""
        record = json.dumps({'storages': {'san': ['uuid.1']}})
        for node in ['node1', 'node2']:
            self.write(f'nodes/{node}/pve-toolkit-storage.json', record)
        marker = self.dir / 'nodes/node1/pve-toolkit-storage.json'
        before = marker.stat().st_mtime_ns
        previous = self.compare()[0]
        self.assertEqual(previous['config_digest'], 'a' * 40)
        self.assertNotIn('differs', previous)
        self.assertNotIn('uuid.1', json.dumps(previous))
        self.assertNotIn(NQN, json.dumps(previous))
        for row in self.compare(live=False):
            self.assertNotIn('wwid_set', row)
        replacement = self.compare(storage={**NVME, 'subsysnqn': NQN + '2'})
        self.assertNotEqual(previous['wwid_set'], replacement[0]['wwid_set'])
        self.assertEqual(marker.stat().st_mtime_ns, before)

    def test_path_loss_during_enumeration_cannot_leave_usable_ids(self) -> None:
        """The live path disappeared between the two path reads."""
        for row in self.compare(broken='disconnect'):
            self.assertEqual(row['state'], 'missing')
            self.assertNotIn('wwid_set', row)

    def test_reused_namespace_head_cannot_supply_layout(self) -> None:
        """Do not pair new block limits with the previous WWID."""
        for row in self.compare(broken='replaced'):
            self.assertNotIn('wwid_set', row)
            self.assertNotIn('layout', row)

    def test_mixed_transport_namespace_heads_are_ambiguous(self) -> None:
        """One NQN reached via TCP and RDMA cannot prove RDMA identity."""
        answer = self.run_scenario(
            'compare', ids={'san': NVME}, digest='a' * 40,
            allowed={'/storage/san': True},
            controllers={'a': controller('192.0.2.1'),
                         'b': controller('198.51.100.1', transport='tcp')})
        self.assertIsNone(answer['error'])
        self.assertEqual(answer['result'][0]['state'], 'live')
        self.assertNotIn('wwid_set', answer['result'][0])

    def test_set_order_and_genuine_difference(self) -> None:
        """Equal counts are not sufficient for matching identities."""
        first = self.compare(volumes=['uuid.1', 'uuid.2'])[0]
        second = self.compare(volumes=['uuid.2', 'uuid.1'])[0]
        changed = self.compare(volumes=['uuid.1', 'uuid.3'])[0]
        self.assertRegex(first['wwid_set'], r'^[0-9a-f]{64}$')
        self.assertEqual(first['wwid_set'], second['wwid_set'])
        self.assertNotEqual(first['wwid_set'], changed['wwid_set'])

    def test_empty_or_incomplete_sets_are_unknown(self) -> None:
        """Missing or duplicate identifiers must not generate a match."""
        for ids in [[], [None], ['x', 'x'], [''], ['bad id']]:
            self.assertNotIn('wwid_set', self.compare(volumes=ids)[0])
        self.assertNotIn('wwid_set', self.compare(broken='namespaces')[0])

    def test_node_membership_and_storage_permissions(self) -> None:
        """Visibility requires both the node and storage checks."""
        self.assertEqual(self.compare(allowed=False), [])
        self.assertEqual(self.compare(storage={**NVME, 'disable': 1}), [])
        other = {**NVME, 'nodes': {'node2': 1}}
        self.assertEqual(self.compare(storage=other), [])


class NativeStorageTests(StoragePathCase):
    """Read-only native paths, plugin registration and WWID-ordered layout."""

    def compare(self, storage: dict, **kwargs) -> list[dict]:
        """Get the node projection without running external commands."""
        answer = self.run_scenario(
            'compare', ids={'san': storage}, allowed={'/storage/san': True},
            digest='a' * 40, **kwargs)
        self.assertIsNone(answer['error'])
        self.assertEqual(answer['commands'], [])
        return answer['result']

    def block(self, device: str, sectors: int, logical: int,
              address: int | None = None) -> None:
        """Create a sysfs fixture for one block device."""
        base = f'sys/block/{device}'
        self.write(f'{base}/size', str(sectors))
        self.write(f'{base}/queue/logical_block_size', str(logical))
        self.write(f'{base}/queue/physical_block_size', '4096')
        if address is not None:
            self.write(f'{base}/nsid', str(address))

    def test_tcp_custom_port_and_layout_in_wwid_order(self) -> None:
        """Reject the wrong port and keep namespace IDs bound to their WWID."""
        config = {**NVME, 'type': 'nvmeof', 'portals': '192.0.2.1:8040'}
        ctrl = controller('192.0.2.1', transport='tcp')
        wrong = self.compare(config, controllers={'a': ctrl})[0]
        self.assertEqual(wrong['state'], 'missing')
        self.assertNotIn('wwid_set', wrong)
        self.block('nvme0n0', 4096, 512, 7)
        self.block('nvme0n1', 8192, 4096, 11)
        row = self.compare(config, volumes=['uuid.2', 'uuid.1'],
                           controllers={'a': {**ctrl, 'trsvcid': '8040'}})[0]
        self.assertEqual(row['plugin'], 'registered')
        self.assertEqual(row['state'], 'live')
        self.assertEqual(row['layout'], [
            {'address': 11, 'sectors': '8192', 'logical': 4096, 'physical': 4096},
            {'address': 7, 'sectors': '4096', 'logical': 512, 'physical': 4096}])
        self.assertNotIn('uuid.', json.dumps(row))
        self.assertNotIn(NQN, json.dumps(row))

    def test_policy_is_bound_to_live_controllers_and_subsystem(self) -> None:
        """Reject unrelated policies and malformed timers independently."""
        self.block('nvme0n0', 4096, 512, 21)
        base = 'sys/class/nvme-fabrics/ctl/nvme3'
        self.write(f'{base}/ctrl_loss_tmo', '600')
        self.write(f'{base}/fast_io_fail_tmo', 'off')
        self.write(f'{base}/reconnect_delay', '10')
        system = 'sys/class/nvme-subsystem/nvme-subsys0'
        self.write(f'{system}/subsysnqn', NQN)
        self.write(f'{system}/iopolicy', 'queue-depth')
        controllers = {'nvme3': controller('192.0.2.1'),
                       'nvme7': controller('198.51.100.1', 'connecting')}
        rows = self.compare(NVME, controllers=controllers)
        self.assertEqual(rows[0]['timeouts'], [{'ctrl_loss_tmo': '600',
                         'fast_io_fail_tmo': 'off', 'reconnect_delay': '10'}])
        self.assertNotIn('timeouts', rows[1])
        self.assertEqual(rows[0]['layout'][0]['iopolicy'], 'queue-depth')
        self.write(f'{system}/subsysnqn', 'other')
        self.write(f'{base}/ctrl_loss_tmo', '2147483648')
        self.write(f'{base}/fast_io_fail_tmo', 'private')
        self.write(f'{base}/reconnect_delay', '0')
        row = self.compare(NVME, controllers=controllers)[0]
        self.assertEqual(row['timeouts'], [{}])
        self.assertNotIn('iopolicy', row['layout'][0])
        self.assertEqual(row['wwid_set'], rows[0]['wwid_set'])

    def test_ana_binds_each_live_path_to_wwid_and_nsid(self) -> None:
        """A live controller need not expose the expected namespace."""
        controllers = {'nvme3': controller('192.0.2.1'),
                       'nvme7': controller('198.51.100.1')}
        self.block('nvme0n0', 4096, 512, 21)
        for index in (3, 7):
            base = f'sys/class/nvme-fabrics/ctl/nvme{index}/nvme0c{index}n0'
            self.write(f'{base}/wwid', 'uuid.1')
            self.write(f'{base}/nsid', '21')
            state = 'optimized' if index == 3 else 'non-optimized'
            self.write(f'{base}/ana_state', state)

        def counts() -> dict:
            """Get the projected counts only."""
            rows = self.compare(NVME, controllers=controllers)
            self.assertNotIn('uuid.', json.dumps(rows))
            return rows[0]['layout'][0]['access']

        self.assertEqual(counts(), {
            'kind': 'nvme', 'optimized': 1, 'nonoptimized': 1,
            'changing': 0, 'unknown': 0, 'standby': 0, 'unavailable': 0})
        self.write(f'{base}/ana_state', 'persistent-loss')
        self.assertEqual(counts()['unavailable'], 1)
        self.write(f'{base}/ana_state', 'change')
        self.assertEqual(counts()['changing'], 1)
        self.write(f'{base}/nsid', '22')
        self.assertEqual(counts()['unknown'], 1)
        self.write(f'{base}/nsid', '21')
        self.write(f'{base}/wwid', 'uuid.2')
        self.assertEqual(counts()['unknown'], 1)

    def test_sparse_or_invalid_layout_preserves_wwid_only(self) -> None:
        """Invalid geometry is not substituted with a default sector size."""
        self.block('nvme0n0', 8193, 4096, 0)
        row = self.compare(NVME, controllers={'a': controller('192.0.2.1')})[0]
        self.assertIn('wwid_set', row)
        self.assertEqual(row['layout'], [{}])

    def test_native_plugin_registry_and_permissions(self) -> None:
        """A registered non-SAN plugin requires no activation or path scan."""
        answer = self.run_scenario(
            'compare', ids={'one': {'type': 'dir'}, 'two': {'type': 'nfs'},
                            'hidden': {'type': 'dir'}, 'disabled': ISER},
            digest='a' * 40, plugins=['dir', 'pvetk-iser'],
            allowed={'/storage/one': True, '/storage/two': True,
                     '/storage/disabled': True})
        self.assertEqual(answer['commands'], [])
        self.assertIsNone(answer['error'])
        rows = {row['storage']: row for row in answer['result']}
        self.assertNotIn('hidden', rows)
        self.assertEqual(rows['one']['plugin'], 'registered')
        self.assertEqual(rows['two']['plugin'], 'missing')
        self.assertEqual(rows['disabled']['observation'], 'disabled')

    def test_empty_iscsi_session_list_is_not_a_live_path(self) -> None:
        """The discovery portal is not evidence that a session exists."""
        result = self.compare({**ISER, 'type': 'iscsi'})
        self.assertEqual(result[0]['observation'], 'empty')
        self.assertNotIn('wwid_set', result[0])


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
