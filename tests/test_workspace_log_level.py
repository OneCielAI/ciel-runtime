"""Log level is a per-workspace setting (user requirement 2026-12-18)."""
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support.runtime_logging import LOG_LEVELS, LogLevelRepository


def repository(root: Path, name: str) -> LogLevelRepository:
    return LogLevelRepository(
        root, root / "workspaces" / name / "log-level",
        {"value": None, "checked_at": 0.0, "file_mtime": 0.0}, LOG_LEVELS["ERROR"], {},
        fallback_path=root / "log-level")


class WorkspaceLogLevelTest(unittest.TestCase):
    def test_setting_one_workspace_level_leaves_the_others_on_their_own(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "log-level").write_text("INFO\n", encoding="utf-8")
            alpha, beta = repository(root, "alpha"), repository(root, "beta")
            # Before either workspace sets a level, both use the global seed.
            self.assertEqual((LOG_LEVELS["INFO"], LOG_LEVELS["INFO"]), (alpha.current(), beta.current()))
            self.assertEqual("global file", beta.source())

            alpha.set("DEBUG")
            beta.reset_cache()
            self.assertEqual(LOG_LEVELS["DEBUG"], alpha.current())
            self.assertEqual(LOG_LEVELS["INFO"], beta.current())
            self.assertEqual("INFO", (root / "log-level").read_text(encoding="utf-8").strip())
            self.assertEqual("file", alpha.source())

    def test_reset_in_a_workspace_returns_to_default_not_to_the_global_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "log-level").write_text("DEBUG\n", encoding="utf-8")
            alpha = repository(root, "alpha")
            alpha.set("DEFAULT")
            self.assertEqual(LOG_LEVELS["ERROR"], alpha.current())
            self.assertEqual("default", alpha.source())
            self.assertEqual("DEBUG", (root / "log-level").read_text(encoding="utf-8").strip())


if __name__ == "__main__":
    unittest.main()
