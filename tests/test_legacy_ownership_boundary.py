"""Test the private checkpoint's non-adoption boundary without host access."""
import unittest
from unittest.mock import patch
from pathlib import Path
import test_timesync_state_contract as fixture
from pve_toolkit_timesync import guest_time
from pve_toolkit_timesync.api import application
from test_runtime_scope import INTEGRATION


class OwnershipBoundary(unittest.TestCase):
    """No unqualified write or removal of foreign state."""

    def test_guest_direct_mutations_refused(self):
        with patch.object(guest_time, 'run') as run, \
                patch.object(guest_time, '_guest_exec') as guest:
            for operation in (lambda: guest_time.configure_vm(101, True),
                              lambda: guest_time.disable_vm(101)):
                with self.assertRaisesRegex(RuntimeError, 'ownership is not qualified'):
                    operation()
            run.assert_not_called()
            guest.assert_not_called()
        self.assertFalse(hasattr(guest_time, 'CONFIGURE_SCRIPT'))
        self.assertFalse(hasattr(guest_time, 'DISABLE_SCRIPT'))
        self.assertFalse(hasattr(guest_time, '_set_vmclock_arg'))

    def test_worker_mutations_refused_before_guest_or_host(self):
        app = application.ApiApplication()
        with patch.object(application, 'authorize', return_value=True), \
                patch.object(application, 'authorize_vm', return_value=True), \
                patch.object(app, '_local_vm') as local, \
                patch.object(application, 'qga_readiness') as qga:
            for action in ('vm.configure', 'vm.disable'):
                with self.assertRaises(application.ApiError) as error:
                    app.dispatch_task(action, '101', {}, fixture.USER)
                self.assertEqual(error.exception.status, 409)
            local.assert_not_called()
            qga.assert_not_called()

    def test_remove_only_current_marker_block(self):
        foreign = '# >>> Foreign hook\nbody\n# <<< Foreign hook\n'
        own = INTEGRATION.HTTP_BEGIN + '\nowned\n' + INTEGRATION.HTTP_END + '\n'
        self.assertEqual(INTEGRATION.strip_block(foreign + own, INTEGRATION.HTTP_BEGIN,
                                                INTEGRATION.HTTP_END), foreign)

    def test_native_submission_held_before_worker(self):
        path = next((fixture.ROOT / 'source').rglob('PVEToolkit/TimeSync.pm'))
        text = path.read_text()
        self.assertLess(text.index('Guest time configuration ownership is not qualified'),
                        text.index('fork_worker('))


if __name__ == '__main__':
    unittest.main()
