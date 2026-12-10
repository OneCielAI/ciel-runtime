"""Per-priority start delay of a dispatched Work fork (user requirement 2026-12-10)."""
import unittest

from ciel_runtime_support import work_fork_start_delay as delay
from ciel_runtime_support.work_live_settings import known_keys, settings
from ciel_runtime_support.work_plan_tree import WorkPlanError


class ForkStartDelayTests(unittest.TestCase):
    def test_defaults_follow_the_requirement(self):
        self.assertEqual({"P0": 0, "P1": 60, "P2": 180, "P3": 300, "P4": 420, "P5": 540}, delay.delays({}))
        self.assertEqual(0, delay.seconds({}, "P0"))
        self.assertEqual(0, delay.seconds({}, "unknown"))

    def test_set_validates_and_default_restores(self):
        config = {}
        delay.set_value(config, "work_parallel_start_delay_p3", "120")
        self.assertEqual(120, delay.seconds(config, "P3"))
        self.assertEqual(60, delay.seconds(config, "P1"))
        for bad in ("-1", "3601", "1.5", "soon"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                delay.set_value(config, "work_parallel_start_delay_p3", bad)
        self.assertEqual(120, delay.seconds(config, "P3"))
        delay.set_value(config, "work_parallel_start_delay_p3", "default")
        self.assertEqual(300, delay.seconds(config, "P3"))
        self.assertNotIn(delay.CONFIG_KEY, config)

    def test_an_invalid_stored_value_reads_as_the_default(self):
        self.assertEqual(540, delay.seconds({delay.CONFIG_KEY: {"P5": "nine"}}, "P5"))
        self.assertEqual(300, delay.seconds({delay.CONFIG_KEY: {"P3": 99999}}, "P3"))

    def test_p0_launch_shape_uses_the_p0_delay(self):
        config = {delay.CONFIG_KEY: {"P0": 5}}
        self.assertEqual(5, delay.assignment_delay(config, {"priority": "P1", "effective_priority": "P0"}))
        self.assertEqual(60, delay.assignment_delay(config, {"priority": "P1"}))

    def test_settings_surface_lists_and_writes_every_priority(self):
        self.assertTrue(set(delay.KEYS) <= set(known_keys()))
        config = {}
        saved = []
        view = settings(config, {"key": "work_parallel_start_delay_p5", "value": "30"}, saved.append)
        rows = {row["key"]: row for row in view["settings"]}
        self.assertEqual(30, rows["work_parallel_start_delay_p5"]["value"])
        self.assertEqual(("number", "next_dispatch"), (rows["work_parallel_start_delay_p5"]["kind"],
                                                       rows["work_parallel_start_delay_p5"]["status"]))
        self.assertEqual(0, rows["work_parallel_start_delay_p0"]["value"])
        self.assertEqual({"P5": 30}, config[delay.CONFIG_KEY])
        self.assertTrue(saved)
        with self.assertRaises(WorkPlanError):
            settings(config, {"key": "work_parallel_start_delay_p1", "value": "-5"}, saved.append)


if __name__ == "__main__":
    unittest.main()
