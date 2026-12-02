"""Bounded fragment inspection and refusal of historical workspace writes."""
import gzip
import importlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TOOLS = next(ROOT.glob('addons/qa/*/usr/share/pve-toolkit-addon-qa/'
                       'qualification/tools'))
sys.path.insert(0, str(TOOLS))
FRAGMENT = importlib.import_module('live_rc_evidence_fragment')
CAMPAIGN = importlib.import_module('live_rc_campaign')
BUNDLE = importlib.import_module('build_live_rc_evidence_bundle')
PROMOTION = importlib.import_module('live_rc_promotion')
PREFIX = FRAGMENT.PREFIX


def manifest(payload: bytes = b'{"ok":true}') -> dict:
    """Build a synthetic historical manifest, not qualification evidence."""
    return {'schema': 1, 'kind': FRAGMENT.KIND, 'suite_version': '0.1.0',
            'platform': 'pve9', 'files': [
                {'path': 'a.json', 'sha256': FRAGMENT.sha256_bytes(payload)}]}


def archive(rows: list[tuple[str, bytes]], member_type=None) -> bytes:
    """Construct deterministic test tar bytes without filesystem extraction."""
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w', format=tarfile.USTAR_FORMAT) as tar:
        for name, payload in rows:
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            info.mode = 0o644
            info.uname = info.gname = 'root'
            if member_type is not None:
                info.type = member_type
            tar.addfile(info, io.BytesIO(payload))
    return gzip.compress(stream.getvalue(), mtime=0)


def rows(data=None, payload: bytes = b'{"ok":true}') -> list:
    """Return exact manifest and member fixture rows."""
    if data is None:
        data = manifest(payload)
    return [(f'{PREFIX}/FRAGMENT.json', json.dumps(data).encode()),
            (f'{PREFIX}/evidence/a.json', payload)]


def review(raw: bytes) -> dict:
    """Review exact pinned fixture bytes."""
    return FRAGMENT.review_fragment(raw, FRAGMENT.sha256_bytes(raw))


class FragmentTests(unittest.TestCase):
    """Inspect only bounded bytes and reject malformed historical scope."""

    def test_integrity_is_not_authority(self):
        result = review(archive(rows()))
        self.assertEqual(result['payload_count'], 1)
        self.assertTrue(result['integrity_verified'])
        for field in ('source_authenticated', 'candidate_verified',
                      'freshness_verified', 'import_allowed', 'publication_allowed'):
            with self.subTest(field=field):
                self.assertIs(result[field], False)
        self.assertNotIn('a.json', str(result))

    def test_identity_and_gzip(self):
        raw = archive(rows())
        with self.assertRaises(ValueError):
            FRAGMENT.review_fragment(raw, 'a' * 64)
        for bad in (raw + raw, raw + b'x', raw[:-1], b'x',
                    gzip.compress(b'0' * (FRAGMENT.MAX_DECODED + 1)),
                    b'x' * (FRAGMENT.MAX_COMPRESSED + 1)):
            with self.subTest(size=len(bad)):
                with self.assertRaises(ValueError):
                    review(bad)

    def test_wrong_manifest_scope(self):
        for key, value in (('platform', 'pve8'), ('suite_version', 'old'),
                           ('schema', True), ('files', []), ('kind', 'other')):
            with self.subTest(key=key):
                data = manifest()
                data[key] = value
                with self.assertRaises(ValueError):
                    review(archive(rows(data)))

    def test_paths_and_duplicate_manifest_rows(self):
        for path in ('../a.json', '/a.json', 'x/../a.json', 'x//a.json',
                     'x\\a.json', 'a.txt', './a.json'):
            with self.subTest(path=path):
                data = manifest()
                data['files'][0]['path'] = path
                with self.assertRaises(ValueError):
                    review(archive(rows(data)))
        data = manifest()
        data['files'] *= 2
        with self.assertRaises(ValueError):
            review(archive(rows(data)))

    def test_tar_member_scope(self):
        valid = rows()
        for items in (valid + valid[1:], valid + [('unexpected', b'{}')],
                      valid[:1], valid[::-1]):
            with self.subTest(count=len(items)):
                with self.assertRaises(ValueError):
                    review(archive(items))
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.XHDTYPE):
            with self.subTest(kind=kind):
                with self.assertRaises(ValueError):
                    review(archive(valid, kind))

    def test_invalid_payloads(self):
        for payload in (b'{"x":1,"x":2}', b'{"x":NaN}', b'{"x":1e999}',
                        b'[]', b'\xff', b'x' * (FRAGMENT.MAX_MEMBER + 1)):
            with self.subTest(size=len(payload)):
                with self.assertRaises(ValueError):
                    review(archive(rows(payload=payload)))
        with self.assertRaises(ValueError):
            review(archive(rows(manifest(), b'{"ok":false}')))
        duplicate = rows()
        duplicate[0] = (duplicate[0][0], b'{"schema":1,"schema":1}')
        with self.assertRaises(ValueError):
            review(archive(duplicate))

    def test_padding_and_member_count(self):
        raw = gzip.decompress(archive(rows()))
        for bad in (raw + bytes(10240), raw[:-512], raw[:-1] + b'x'):
            with self.subTest(size=len(bad)):
                with self.assertRaises(ValueError):
                    review(gzip.compress(bad, mtime=0))
        many = [(f'x{i}', b'{}') for i in range(FRAGMENT.MAX_FILES + 2)]
        with self.assertRaises(ValueError):
            review(archive(many))

    def test_path_helpers_refuse_before_io(self):
        path = Path('/nonexistent/qa')
        calls = [(FRAGMENT.read_fragment, (path,)),
                 (FRAGMENT.import_fragment, (path, path)),
                 (FRAGMENT.export_fragment, (path, 'pve9', path)),
                 (CAMPAIGN.prepare, (path, ('pve9',))),
                 (CAMPAIGN.status, (path, ('pve9',))),
                 (CAMPAIGN.doctor, (path,)), (CAMPAIGN.seal, (path, path, True)),
                 (BUNDLE.build_archive, (path, path, 0)),
                 (BUNDLE.write_sidecar, (path,)),
                 (BUNDLE.verify_reproducible, (path, path, 0)),
                 (PROMOTION.bundle_records, (path,)),
                 (PROMOTION.promotion, (path, path))]
        with patch.object(Path, 'open') as opened, patch.object(Path, 'mkdir') as mkdir:
            for function, args in calls:
                with self.subTest(function=function.__name__):
                    with self.assertRaisesRegex(PermissionError, 'held'):
                        function(*args)
        opened.assert_not_called()
        mkdir.assert_not_called()

    def test_cli_refusals_and_help(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = str(Path(tmp) / 'absent')
            cases = [('live_rc_evidence_fragment.py', ['import', '--root', root,
                                                      '--archive', root]),
                     ('live_rc_evidence_fragment.py', ['export', '--root', root,
                                                      '--platform', 'pve9', '--output', root]),
                     ('live_rc_campaign.py', ['verify', '--root', root]),
                     ('live_rc_campaign.py', ['status', '--root', root]),
                     ('build_live_rc_evidence_bundle.py', ['--root', root, '--output', root]),
                     ('live_rc_promotion.py', ['--root', root, '--evidence-bundle', root,
                                               '--output', root])]
            for name, args in cases:
                with self.subTest(name=name, args=args):
                    for params, code in ((args, 1), (['--help'], 0)):
                        result = subprocess.run([sys.executable, str(TOOLS / name), *params],
                                                capture_output=True, text=True, timeout=5)
                        self.assertEqual(result.returncode, code, result.stderr)
                        if code:
                            self.assertFalse(json.loads(result.stdout)['ok'])
            self.assertFalse(Path(root).exists())
