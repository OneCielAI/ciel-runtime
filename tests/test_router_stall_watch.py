"""Router stall watch: every thread's stack lands in the fault record during a stall (Celly 2026-12-10)."""
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ciel_runtime_support import router_stall_watch  # noqa: E402


def wait_for(predicate, seconds=10.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.05)
    return predicate()


class RouterStallWatchTests(unittest.TestCase):
    def test_a_thread_holding_the_gil_is_named_by_the_hold_timer(self):
        # One thread runs a long C call that never releases the GIL, as a
        # request thread would while building or parsing a huge body. The
        # watch's own thread cannot run, so only the C timer can write.
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "router-fault.log"
            script = textwrap.dedent(f"""
                import sys, time
                sys.path.insert(0, {str(ROOT)!r})
                from pathlib import Path
                from ciel_runtime_support import fault_log, router_stall_watch
                fault_log.enable(Path({str(path)!r}), "router")
                lines = []
                stop = router_stall_watch.start(fault_log.record_handle(), None,
                                                lambda level, text: lines.append(level + " " + text),
                                                hold_seconds=0.6, beat_seconds=0.1)
                start = time.perf_counter(); sum(range(2_000_000)); rate = 2_000_000 / max(time.perf_counter() - start, 1e-6)
                def project_huge_prompt():
                    return sum(range(int(rate * 2.5)))
                time.sleep(0.5)
                project_huge_prompt()
                time.sleep(0.5)
                stop()
                print("\\n".join(lines))
            """)
            done = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=120)
            self.assertEqual(0, done.returncode, done.stderr)
            record = path.read_text(encoding="utf-8", errors="replace")
            self.assertIn("Timeout (", record)
            self.assertIn("project_huge_prompt", record)
            self.assertIn("=== router_stall kind=hold ended=", record)
            self.assertIn("stacks=above", record)
            self.assertIn("WARN router_stall kind=hold", done.stdout)

    def test_an_unanswered_health_probe_dumps_once_per_stall_and_logs_recovery(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "router-fault.log"
            lines = []
            answers = iter([False, False, False, True, True])
            last = {"value": True}

            def probe(timeout):
                self.assertEqual(7.0, timeout)
                last["value"] = next(answers, True)
                return last["value"]

            with path.open("a", encoding="utf-8") as handle:
                stop = router_stall_watch.start(handle, probe, lambda level, text: lines.append((level, text)),
                                                hold_seconds=60.0, beat_seconds=0.05,
                                                probe_every_seconds=0.05, probe_timeout_seconds=7.0)
                try:
                    self.assertTrue(wait_for(lambda: any(text.startswith("router_stall_recovered") for _, text in lines)))
                finally:
                    stop()
            record = path.read_text(encoding="utf-8")
        self.assertEqual(1, record.count("=== router_stall kind=probe at="))
        self.assertEqual(1, record.count("=== router_stall kind=probe recovered="))
        self.assertIn("stacks=below", record)
        # The dump names this test's own thread and the probe thread.
        self.assertIn("test_an_unanswered_health_probe", record)
        self.assertIn("_probe_loop", record)
        self.assertEqual(["WARN", "INFO"], [level for level, text in lines if "router_stall" in text])

    def test_a_full_record_keeps_the_log_line_but_writes_no_stacks(self):
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / "router-fault.log"
            lines = []
            with path.open("a", encoding="utf-8") as handle:
                handle.write("x" * 200)
                handle.flush()
                stop = router_stall_watch.start(handle, lambda _timeout: False,
                                                lambda level, text: lines.append(text), hold_seconds=60.0,
                                                beat_seconds=0.05, probe_every_seconds=0.05, max_record_bytes=100)
                try:
                    self.assertTrue(wait_for(lambda: any("router_stall kind=probe" in text for text in lines)))
                finally:
                    stop()
            record = path.read_text(encoding="utf-8")
        self.assertIn("stacks=skipped (record full)", record)
        self.assertNotIn("Thread 0x", record)
        self.assertNotIn("Current thread", record)
        self.assertIn("stacks=skipped_record_full", lines[0])

    def test_a_crash_after_a_stall_dump_is_reported_by_its_own_frames(self):
        from ciel_runtime_support import fault_log
        with tempfile.TemporaryDirectory() as raw:
            path = Path(raw) / fault_log.FILE_NAME
            path.write_text(
                "\n=== router pid=1 started=2026-12-10T01:30:39 python=3.14.10\n"
                "\n=== router_stall kind=probe at=2026-12-10T02:48:30 health_unanswered_seconds=20.0 stacks=below\n"
                "Thread 0x1 (most recent call first):\n  File \"x.py\", line 1 in wait\n\n"
                "Current thread 0x2 (most recent call first):\n  File \"router_stall_watch.py\", line 9 in _probe_loop\n\n"
                "Windows fatal exception: access violation\n\n"
                "Current thread 0x3 (most recent call first):\n  File \"work.py\", line 42 in poll\n", encoding="utf-8")
            summary = fault_log.previous_fault(path)
        self.assertIn("line 42 in poll", summary)
        self.assertNotIn("_probe_loop", summary)

    def test_no_record_means_no_watch(self):
        stop = router_stall_watch.start(None, lambda _timeout: False, lambda *_: None)
        stop()

    def test_the_router_runtime_starts_and_stops_the_watch_around_serving(self):
        from ciel_runtime_support import router_server_runtime as runtime
        effects = runtime.RouterServerEffects(lambda *_: None, None, None, None, lambda _h: [])
        self.assertIsNone(effects.start_stall_watch()())


if __name__ == "__main__":
    unittest.main()
