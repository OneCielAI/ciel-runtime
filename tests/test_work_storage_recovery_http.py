"""Actual loopback GET preview works while corrupt intent prevents commands."""
import hashlib
import json
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from ciel_runtime_support.http_response import HttpResponseAdapter
from ciel_runtime_support.work_http_controller import WorkHttpController, WorkHttpServices
from ciel_runtime_support.work_operator_intents import _empty
from ciel_runtime_support.work_plan_tree import empty_document


class StorageRecoveryHttpTests(unittest.TestCase):
    def test_actual_storage_get_exposes_safe_own_preview_without_reading_corrupt_intent_audit(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            identity = 'claude:storage-http-fixture'
            scope = hashlib.sha256(identity.encode()).hexdigest()
            home = root / 'state' / 'work-sessions' / scope
            home.mkdir(parents=True)
            row = {'digest': 'a' * 64, 'command': 'side-wake-retry', 'source': 'rest',
                   'origin': {}, 'state': 'prepared', 'created_at': 1.0, 'request': {},
                   'receipt_version': 1, 'last_reconcile': None, 'response': {'ok': False}}
            board = empty_document()
            board['rest_operations'] = {'operation-1': dict(row)}
            (home / 'work-plan.json').write_text(json.dumps(board))
            intent = _empty()
            intent['intents'] = {'operation-1': {**row, 'source': 'invalid SECRET'}}
            source = home / 'work-operator-intents-v1.json'
            original = json.dumps(intent).encode()
            source.write_bytes(original)
            controller = WorkHttpController(WorkHttpServices(root / 'state', lambda: {}, lambda: identity,
                lambda who: {}, HttpResponseAdapter.write_json, 'fixture'))

            class Handler(BaseHTTPRequestHandler):
                def do_GET(self):
                    controller.get(self, self.path.split('?')[0])
                def log_message(self, *args):
                    pass

            server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with patch('ciel_runtime_support.runtime_paths.CONFIG_DIR', root / 'config'):
                    url = f'http://127.0.0.1:{server.server_port}/ca/work/api/v1/storage?session_id={identity}&action=repair-preview&target=workspace&store_name=operator_intents&record_key=operation-1'
                    try:
                        response = urllib.request.urlopen(url, timeout=5)
                    except urllib.error.HTTPError as error:
                        self.fail(f'HTTP {error.code}: {error.read().decode()}')
                    with response:
                        self.assertEqual(200, response.status)
                        payload = json.load(response)
                self.assertEqual('source', payload['results']['workspace']['field'])
                self.assertNotIn('SECRET', str(payload))
                self.assertEqual(original, source.read_bytes())
            finally:
                server.shutdown()
                server.server_close()
                thread.join(3)


if __name__ == '__main__':
    unittest.main()
