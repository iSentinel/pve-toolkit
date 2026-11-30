"""Verify both packaged HTTP transports always use PVE authentication."""
import importlib
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
MODULES = []
for name, prefix, handler in (
    ('timesync', 'PVETK_TIMESYNC', 'RequestHandler'),
    ('sriov', 'PVETK_SRIOV', 'SriovRequestHandler'),
):
    sys.path.insert(0, str(ROOT / f'source/pve9/pve-toolkit-{name}/usr/lib/python3/dist-packages'))
    with patch.dict(os.environ, {f'{prefix}_AUTH_MODE': 'dev'}):
        module = importlib.import_module(f'pve_toolkit_{name}.api.server')
    MODULES.append((module, getattr(module, handler), prefix))


class HttpAuthentication(unittest.TestCase):
    """Exercise real authentication methods without host access."""

    def test_no_environment_bypass(self):
        """Reject missing tickets despite old development environment settings."""
        for module, handler, prefix in MODULES:
            with self.subTest(module=prefix), patch.dict(os.environ, {f'{prefix}_AUTH_MODE': 'dev'}):
                request = Mock(headers={}, command='GET', auth_mode='dev')
                with patch.object(module, 'authenticate_ticket', return_value=None) as ticket:
                    with self.assertRaises(module.ApiError) as error:
                        handler._authenticate(request)
                self.assertEqual(error.exception.status, 401)
                ticket.assert_called_once_with(None)
                self.assertFalse(hasattr(handler, 'auth_mode'))

    def test_valid_ticket_preserves_principal(self):
        """Never substitute root for a verified non-root principal."""
        for module, handler, prefix in MODULES:
            with self.subTest(module=prefix):
                user = module.AuthUser('operator@pam')
                request = Mock(headers={'Cookie': 'fixture'}, command='GET')
                with patch.object(module, 'authenticate_ticket', return_value=user), \
                     patch.object(module, 'validate_csrf') as csrf:
                    self.assertIs(handler._authenticate(request), user)
                    csrf.assert_not_called()

    def test_post_requires_csrf(self):
        """A valid ticket alone never authorizes an HTTP mutation."""
        for module, handler, prefix in MODULES:
            with self.subTest(module=prefix):
                user = module.AuthUser('operator@pam')
                request = Mock(headers={'Cookie': 'fixture'}, command='POST')
                with patch.object(module, 'authenticate_ticket', return_value=user), \
                     patch.object(module, 'validate_csrf', return_value=False) as csrf:
                    with self.assertRaises(module.ApiError) as error:
                        handler._authenticate(request)
                self.assertEqual(error.exception.status, 403)
                csrf.assert_called_once_with(user, None)
                request.headers['CSRFPreventionToken'] = 'fixture-token'
                with patch.object(module, 'authenticate_ticket', return_value=user), \
                     patch.object(module, 'validate_csrf', return_value=True) as csrf:
                    self.assertIs(handler._authenticate(request), user)
                    csrf.assert_called_once_with(user, 'fixture-token')
