"""Generated browser files must match their source files.

If this test fails, run ``python3 tools/build_ui_assets.py`` and commit
the updated files.
"""

import unittest

from tools import build_ui_assets


class GeneratedAssets(unittest.TestCase):
    """Compare every generated file with a fresh build in memory."""

    def test_no_stale_files(self):
        stale = [
            str(path.relative_to(build_ui_assets.ROOT))
            for path in build_ui_assets.stale_files()
        ]
        self.assertEqual(stale, [], 'run: python3 tools/build_ui_assets.py')

    def test_bundle_has_one_translation_block(self):
        for name in ('pve-toolkit.js', 'pve-toolkit-pve-timesync.js'):
            text = (build_ui_assets.CORE_JS / name).read_text(encoding='utf-8')
            self.assertEqual(
                len(build_ui_assets.I18N_BLOCK.findall(text)), 1, name
            )

    def test_check_mode_exit_status(self):
        self.assertEqual(build_ui_assets.main(['--check']), 0)


if __name__ == '__main__':
    unittest.main()
