"""Isolated executed regressions for router audit candidates 30/31/32/35/36/37."""
import json
from pathlib import Path
import socket
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from ciel_runtime_support.session_api_key_markers import MARKER_FILE, SessionKeyMarkerStore
from ciel_runtime_support.session_api_key_vault import SessionApiKeyVault, SessionActivityRegistry
from ciel_runtime_support.session_api_key_http import SessionApiKeyHttpController, SessionApiKeyHttpPorts
from ciel_runtime_support.session_api_key_routing import SessionApiKeyRouting, SessionApiKeyUnavailable
from ciel_runtime_support import workspace_router_selection as selection
try:
    from ciel_runtime_support import router_registry_recovery as recovery
except ImportError:
    recovery = None
from ciel_runtime_support.provider_readiness import (ProviderReadinessServices, ProviderReadinessMode,
    ProviderReadinessCapabilities, ProviderReadinessLmStudio, launch_readiness_errors)
from ciel_runtime_support.architecture import ProviderStatusPolicy, ProviderConfig


class RouterRecoveryBlockersTests(unittest.TestCase):
    def test_30_unreadable_marker_scoped_injection_never_unblocks_other_sessions(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / MARKER_FILE
            original = b'{bad marker'
            path.write_bytes(original)
            vault = SessionApiKeyVault()
            vault.attach_markers(SessionKeyMarkerStore(path))
            routing = SessionApiKeyRouting(vault=vault, activity=SessionActivityRegistry())
            config = {'api_key': 'fake-stored-only'}
            for identity in ('claude:one', 'claude:two'):
                with self.assertRaises(SessionApiKeyUnavailable):
                    routing.overlay(identity, 'ollama', config)
            replies = []
            controller = SessionApiKeyHttpController(SessionApiKeyHttpPorts(
                write_json=lambda handler, body, status=200: replies.append((status, body)),
                admin_token=lambda: 'fake-admin', session_allowed=lambda handler: False,
                workspace_state_dir=lambda: root, current_provider=lambda: 'ollama', vault=vault,
                activity=SessionActivityRegistry()))
            handler = SimpleNamespace(client_address=('127.0.0.1', 1), headers={
                'Authorization': 'Bearer fake-admin', 'idempotency-key': 'inject-one'})
            controller.handle_post(handler, '/ca/session-api-keys', {
                'action': 'inject', 'session': 'claude:one', 'provider': 'ollama',
                'api_key': 'fake-session-only', 'expected_version': 0})
            self.assertEqual(200, replies[-1][0])
            self.assertEqual('fake-session-only', routing.overlay('claude:one', 'ollama', config)['api_key'])
            with self.assertRaises(SessionApiKeyUnavailable):
                routing.overlay('claude:two', 'ollama', config)
            self.assertEqual(original, path.read_bytes())
            self.assertTrue(vault.state_unreadable())

    def test_32_birth_token_mismatch_recovers_stale_lock_but_unknown_is_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = Path(directory) / 'workspace-router-ports.json'
            lock = registry.with_suffix('.json.lock')
            lock.write_text(json.dumps({'pid': 223344, 'identity': 'old-birth'}), encoding='ascii')
            with mock.patch.object(selection, '_process_identity', return_value='new-birth'):
                self.assertEqual(19464, selection.select_workspace_router_port(
                    19464, Path(directory), {}, registry_path=registry, health=lambda port: None,
                    available=lambda port: True, scan_size=1))
            lock.write_text(json.dumps({'pid': 223344, 'identity': 'old-birth'}), encoding='ascii')
            before = lock.read_bytes()
            with mock.patch.object(selection, '_process_identity', return_value=None), \
                    mock.patch.object(selection.time, 'monotonic', side_effect=[0, 9]):
                with self.assertRaises(RuntimeError):
                    selection.select_workspace_router_port(19464, Path(directory), {}, registry_path=registry,
                                                         health=lambda port: None, available=lambda port: True)
            self.assertEqual(before, lock.read_bytes())

    def test_35_timeout_does_not_prescribe_changing_a_reachable_base_url(self):
        services = ProviderReadinessServices(
            ProviderReadinessMode(lambda *args: False, lambda *args: False, lambda *args: False),
            ProviderReadinessCapabilities(lambda *args: False, lambda *args: (), lambda *args: ''),
            ProviderReadinessLmStudio(lambda *args: None, lambda *args: None, lambda *args: {}, lambda x: 0, 1),
            lambda *args: 'Base URL: model list unreachable (model-list probe timeout; HTTP response headers received)')
        adapter = mock.Mock()
        adapter.launch_api_key_error.return_value = None
        errors = launch_readiness_errors({}, 'ollama', {}, adapter,
            ProviderConfig(name='ollama', base_url='http://127.0.0.1:1234', model='fake', options={}),
            ProviderStatusPolicy(), services=services)
        self.assertIn('retry', errors[1].lower())
        self.assertNotIn('Set a reachable Base URL', errors[1])
        self.assertIn('timeout', errors[0])

    def test_36_explicit_release_is_pinned_and_refuses_live_or_unknown_owners(self):
        with tempfile.TemporaryDirectory() as directory:
            registry = Path(directory) / 'workspace-router-ports.json'
            workspace = str(Path(directory) / 'deleted')
            key = selection.workspace_digest(workspace)
            payload = {'version': 1, 'workspaces': {key: {'workspace': workspace, 'port': 19464,
                'reservation': 'explicit', 'launch_lease': {'pid': 223344, 'identity': 'old', 'expires_at': 1}}}}
            registry.write_text(json.dumps(payload))
            with mock.patch.object(selection, '_process_identity', return_value=''):
                with self.assertRaises(RuntimeError):
                    selection.select_workspace_router_port(19464, Path(directory), {'CIEL_RUNTIME_ROUTER_PORT': '19464'},
                        registry_path=registry, health=lambda port: None, available=lambda port: True)
                status = recovery.status(registry)
                with self.assertRaises(ValueError):
                    recovery.release(registry, workspace, 'stale', confirmed=True, health=lambda port: None, available=lambda port: True)
                result = recovery.release(registry, workspace, status['fingerprint'], confirmed=True,
                                          health=lambda port: None, available=lambda port: True)
                self.assertTrue(result['released'])
                self.assertEqual(19464, selection.select_workspace_router_port(19464, Path(directory),
                    {'CIEL_RUNTIME_ROUTER_PORT': '19464'}, registry_path=registry,
                    health=lambda port: None, available=lambda port: True))
            for identity in ('live', None):
                registry.write_text(json.dumps(payload))
                before = registry.read_bytes()
                with mock.patch.object(selection, '_process_identity', return_value=identity):
                    with self.assertRaises(ValueError):
                        recovery.release(registry, workspace, recovery.status(registry)['fingerprint'], confirmed=True,
                                         health=lambda port: None, available=lambda port: True)
                self.assertEqual(before, registry.read_bytes())

    def test_35_real_local_probe_timeout_then_latency_recovery_without_url_change(self):
        from dataclasses import replace
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import threading
        import time
        import urllib.request
        from ciel_runtime_support.provider_status import (
            ProviderStatusServices, ProviderStatusRouting, ProviderStatusCatalog,
            ProviderStatusGeneric, base_url_status_line)
        delay = [0.1]
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                time.sleep(delay[0])
                try:
                    self.send_response(200)
                    self.end_headers()
                    self.wfile.write(b'{"data":[{"id":"fixture"}]}')
                except OSError:
                    pass
            def log_message(self, *_args):
                pass
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            url = 'http://127.0.0.1:' + str(server.server_port)
            config = {'base_url': url}
            services = ProviderStatusServices(
                ProviderStatusRouting(mock.Mock(), mock.Mock(), mock.Mock(), mock.Mock(), mock.Mock(), url),
                ProviderStatusCatalog(mock.Mock(), mock.Mock(), lambda base, path: base + path, mock.Mock(), mock.Mock()),
                ProviderStatusGeneric(lambda *_: '', lambda *_: False, lambda headers: headers,
                    lambda request, **kw: urllib.request.urlopen(request, timeout=kw['timeout']), lambda *_: None))
            policy = replace(ProviderStatusPolicy(), probe_timeout_seconds=0.02)
            failed = base_url_status_line('fixture', config, policy, services=services)
            self.assertIn('model-list probe timeout', failed)
            delay[0] = 0
            recovered = base_url_status_line('fixture', config, policy, services=services)
            self.assertIn('reachable', recovered)
            self.assertEqual(url, config['base_url'])
        finally:
            server.shutdown()
            server.server_close()
            worker.join(3)

    def test_36_menu_uses_snapshot_confirmation_and_same_release_authority(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'workspace-router-ports.json'
            workspace = str(Path(directory) / 'deleted')
            with socket.socket() as probe:
                probe.bind(('127.0.0.1', 0))
                port = probe.getsockname()[1]
            payload = {'version': 1, 'workspaces': {selection.workspace_digest(workspace): {
                'workspace': workspace, 'port': port, 'reservation': 'explicit'}}}
            path.write_text(json.dumps(payload))
            replies = iter((workspace, 'no'))
            self.assertIn('Cancelled', recovery.menu_recover(path, lambda *args: next(replies))[0])
            self.assertTrue(recovery.status(path)['reservations'])
            replies = iter((workspace, 'RELEASE'))
            self.assertIn('Released', recovery.menu_recover(path, lambda *args: next(replies))[0])
            self.assertEqual([], recovery.status(path)['reservations'])

    def test_36_rest_calls_pinned_release_and_requires_literal_confirmation(self):
        from ciel_runtime_support.remote_management_http import RemoteManagementController
        from ciel_runtime_support import runtime_paths
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'workspace-router-ports.json'
            workspace = str(Path(directory) / 'deleted')
            with socket.socket() as probe:
                probe.bind(('127.0.0.1', 0))
                port = probe.getsockname()[1]
            path.write_text(json.dumps({'version': 1, 'workspaces': {selection.workspace_digest(workspace): {
                'workspace': workspace, 'port': port, 'reservation': 'explicit'}}}))
            replies = []
            controller = RemoteManagementController(SimpleNamespace(
                write_json=lambda handler, body, status=200: replies.append((status, body))))
            route = '/ca/manage/router-registry'
            with mock.patch.object(runtime_paths, 'WORKSPACE_ROUTER_REGISTRY_PATH', path):
                self.assertTrue(controller.handle_get(None, route))
                fingerprint = replies[-1][1]['fingerprint']
                body = {'workspace': workspace, 'expected_fingerprint': fingerprint}
                controller.handle_post(None, route, {**body, 'confirmed': 'true'})
                self.assertEqual(409, replies[-1][0])
                controller.handle_post(None, route, {**body, 'confirmed': True})
                self.assertEqual(200, replies[-1][0])
                self.assertTrue(replies[-1][1]['released'])


if __name__ == '__main__':
    unittest.main()
