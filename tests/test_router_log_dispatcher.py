"""A stalled log device must not hold HTTP response threads."""
from __future__ import annotations

import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
from urllib.request import urlopen

from ciel_runtime_support.runtime_logging import LogLevelRepository, RouterFileLogger, RouterLogDispatcher


class RouterLogDispatcherTests(unittest.TestCase):
    def test_cli_logging_stays_synchronous(self):
        dispatcher = RouterLogDispatcher()
        logger = mock.Mock()
        dispatcher.write(logger, "INFO", "cli")
        logger.write.assert_called_once_with("INFO", "cli")

    def test_blocked_writer_keeps_http_responses_live_and_drains_in_order(self):
        entered, release = threading.Event(), threading.Event()
        records = []

        class Sink:
            levels = mock.Mock(cached_allows=lambda _threshold: True)

            def write(self, level, message, *, timestamp=None):
                entered.set()
                if not release.wait(10):
                    raise AssertionError("test failed to release writer")
                records.append((level, message, timestamp))

        dispatcher = RouterLogDispatcher()
        dispatcher.start()
        sink = Sink()

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, fmt, *args):
                dispatcher.write(sink, "INFO", fmt % args)

            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"ok":true}')

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        runner = threading.Thread(target=server.serve_forever, daemon=True)
        runner.start()
        try:
            dispatcher.write(sink, "INFO", "first")
            self.assertTrue(entered.wait(2))
            self.assertFalse(dispatcher.flush(0.01))
            url = f"http://127.0.0.1:{server.server_port}/health"

            def get(_):
                with urlopen(url, timeout=2) as response:
                    return response.status, response.read()

            with ThreadPoolExecutor(max_workers=4) as pool:
                self.assertEqual([(200, b'{"ok":true}')] * 12, list(pool.map(get, range(12))))
            self.assertEqual([], records)
            release.set()
            self.assertTrue(dispatcher.flush())
            self.assertEqual(13, len(records))
            self.assertEqual("first", records[0][1])
            self.assertTrue(all(row[2] for row in records))
        finally:
            release.set()
            server.shutdown()
            server.server_close()
            runner.join(2)

    def test_level_file_io_is_only_in_writer_and_bad_record_does_not_kill_it(self):
        dispatcher = RouterLogDispatcher()
        dispatcher.start()
        broken = mock.Mock()
        broken.write.side_effect = ValueError("bad record")
        dispatcher.write(broken, "INFO", "bad")
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            levels = LogLevelRepository(root, root / "level", {"value": None, "checked_at": 0, "file_mtime": 0}, 3, {})
            logger = RouterFileLogger(root, root / "router.log", 100000, levels)
            threads = []
            original = LogLevelRepository.current

            def current(repository):
                threads.append(threading.current_thread().name)
                return original(repository)

            with mock.patch.object(LogLevelRepository, "current", current):
                dispatcher.write(logger, "INFO", "after bad record")
                self.assertTrue(dispatcher.flush())
            self.assertEqual(["ca-router-log-writer"], threads)
            self.assertIn("[INFO] after bad record", logger.path.read_text())

    def test_full_backlog_counts_dropped_lines_and_records_them_after_recovery(self):
        entered, release = threading.Event(), threading.Event()
        records = []

        class Sink:
            levels = mock.Mock(cached_allows=lambda _threshold: True)

            def write(self, level, message, *, timestamp=None):
                if message == "hold":
                    entered.set()
                    release.wait(10)
                records.append((level, message))

        dispatcher = RouterLogDispatcher(max_pending=2)
        dispatcher.start()
        sink = Sink()
        dispatcher.write(sink, "INFO", "hold")
        self.assertTrue(entered.wait(2))
        for index in range(5):
            dispatcher.write(sink, "INFO", f"line-{index}")
        release.set()
        self.assertTrue(dispatcher.flush())
        # The loss is recorded as soon as the stalled write returns, before the
        # two queued lines that were kept.
        self.assertEqual([
            ("INFO", "hold"),
            ("WARN", "router_log_dropped lines=3 reason=writer_backlog_full max_pending=2"),
            ("INFO", "line-0"),
            ("INFO", "line-1"),
        ], records)

    def test_fresh_cached_level_filters_before_queueing_without_file_io(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            import time as clock
            levels = LogLevelRepository(root, root / "level", {"value": 3, "checked_at": clock.time(), "file_mtime": 0}, 3, {})
            self.assertTrue(levels.cached_allows(3))
            self.assertFalse(levels.cached_allows(4))
            self.assertFalse(levels.cached_allows(0))
            levels.cache["checked_at"] = 0.0
            self.assertTrue(levels.cached_allows(4))


if __name__ == "__main__":
    unittest.main()
