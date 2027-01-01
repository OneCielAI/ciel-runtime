"""A fork reviews its own result before it submits it (user 2026-12-29).

The count is enforced on the completion report and always has a way around it.
A round under the conditions of an earlier one is not counted. Main's rework
instructions reach the rework fork. Temp state only, no live runtime.
"""
import json
import tempfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from ciel_runtime_support import work_fork_reviews as reviews
from ciel_runtime_support import work_parallel_mcp as m
from ciel_runtime_support.work_guard_diagnostics import diagnose_exception
from ciel_runtime_support.work_parallel import WorkParallelError
from ciel_runtime_support.work_parallel_receipts import MAX_TEXT
from test_work_parallel_mcp import SCOPE, SECRET, _make_env
from test_work_parallel_rework_worktree import SCOPE as REWORK_SCOPE, ReworkFixture


def review(number, conditions=None, **changes):
    return {"checked": f"round {number}: compared QA-1 output with the screen",
            "conditions": conditions or f"condition set {number}: {number * 10} rows",
            "evidence": f"evidence/review{number}/run.txt",
            "findings": "none", **changes}


class RecordTests(unittest.TestCase):
    def test_defaults_per_priority_and_the_setting_is_bounded(self):
        self.assertEqual([1, 1, 1, 5, 5, 5], [reviews.minimum({}, {"priority": p}) for p in reviews.PRIORITIES])
        self.assertEqual(1, reviews.minimum(None))
        # An effective P0 launch carries the P1 lease priority.
        self.assertEqual(7, reviews.minimum({reviews.CONFIG_KEY: {"P0": 7}}, {"priority": "P1"}, p0=True))
        self.assertEqual(1, reviews.minimum({reviews.CONFIG_KEY: {"P0": 7}}, {"priority": "P1"}))
        # The fork's own number beats the priority's; the priority's beats the older single setting.
        self.assertEqual(0, reviews.minimum({reviews.CONFIG_KEY: {"P4": 2}}, {"priority": "P4", "review_min": 0}))
        self.assertEqual(2, reviews.minimum({reviews.CONFIG_KEY: {"P4": 2}, reviews.KEY: 9}, {"priority": "P4"}))
        self.assertEqual(9, reviews.minimum({reviews.KEY: 9}, {"priority": "P5"}))
        for value, expected in ((0, 0), (1, 1), (10, 10), (11, 5), (-1, 5), ("3", 5), (True, 5), (2.0, 5)):
            with self.subTest(value=value):
                self.assertEqual(expected, reviews.minimum({reviews.CONFIG_KEY: {"P3": value}}, {"priority": "P3"}))

    def test_priority_setting_is_stored_alone_and_default_restores_it(self):
        config = {}
        reviews.set_priority_value(config, "work_fork_review_min_p3", "2")
        reviews.set_priority_value(config, "work_fork_review_min_p0", "0")
        self.assertEqual({"P3": 2, "P0": 0}, config[reviews.CONFIG_KEY])
        reviews.set_priority_value(config, "work_fork_review_min_p3", "default")
        reviews.set_priority_value(config, "work_fork_review_min_p0", "reset")
        self.assertEqual({}, config)
        for bad in ("11", "-1", "x"):
            with self.assertRaisesRegex(ValueError, "whole number from 0 to 10"):
                reviews.set_priority_value(config, "work_fork_review_min_p1", bad)

    def test_set_value_stores_a_number_and_default_restores_it(self):
        config = {}
        reviews.set_value(config, "5")
        self.assertEqual({reviews.KEY: 5}, config)
        reviews.set_value(config, 0)
        self.assertEqual({reviews.KEY: 0}, config)
        reviews.set_value(config, "2")
        self.assertEqual({reviews.KEY: 2}, config)
        reviews.set_value(config, "3")
        self.assertEqual({reviews.KEY: 3}, config)
        reviews.set_value(config, "7")
        reviews.set_value(config, "default")
        self.assertEqual({}, config)
        for bad in ("11", "-1", "many", "1.5"):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "whole number from 0 to 10"):
                reviews.set_value(config, bad)
        self.assertEqual({}, config)

    def test_a_record_needs_all_four_fields(self):
        good, problems = reviews.records({"reviews": [review(1), {"checked": "x", "evidence": "y", "findings": "z"},
                                                      "not an object", review(2, evidence="  ")]})
        self.assertEqual(1, len(good))
        self.assertEqual(["review 2 has no conditions", "review 3 is not an object", "review 4 has no evidence"],
                         problems)
        self.assertEqual(([], ["reviews must be an array of {checked, conditions, evidence, findings}"]),
                         reviews.records({"reviews": "twice"}))
        self.assertEqual(([], []), reviews.records({}))
        self.assertEqual(([], []), reviews.records(None))

    def test_a_round_under_the_same_conditions_is_not_counted(self):
        """The same test under the same conditions only gives the same value."""
        same = "Admin account, 12 rows"
        good, problems = reviews.records({"reviews": [
            review(1, same), review(2, "  admin   ACCOUNT, 12 rows "), review(3, "viewer account, 0 rows")]})
        self.assertEqual([same, "viewer account, 0 rows"], [row["conditions"] for row in good])
        self.assertEqual(["review 2 has the same conditions as review 1"], problems)
        lacking = reviews.shortage({"reviews": [review(1, same), review(2, same)]}, 2)
        self.assertTrue(lacking.startswith("completion reviews required: 1 of 2 recorded in detail.reviews"))
        self.assertIn("review 2 has the same conditions as review 1", lacking)
        self.assertIn("detail.review_skip_reason", lacking)

    def test_shortage_is_empty_when_enough_or_when_a_reason_is_given(self):
        self.assertEqual("", reviews.shortage({"reviews": [review(1), review(2)]}, 2))
        self.assertEqual("", reviews.shortage({}, 0))
        self.assertEqual("", reviews.shortage({"review_skip_reason": "document-only change"}, 2))
        self.assertEqual("", reviews.shortage({"review_skip_reason": "no test rig", "reviews": [review(1)]}, 3))
        self.assertTrue(reviews.shortage({"review_skip_reason": "   "}, 2))
        self.assertTrue(reviews.shortage(None, 1))

    def test_main_is_told_the_count_the_conditions_and_the_reason(self):
        rest, text = reviews.take({"summary": "s", "reviews": [review(1), review(2)]}, 2)
        self.assertEqual({"summary": "s"}, rest)
        lines = text.splitlines()
        self.assertEqual("Self-reviews before submission: 2", lines[0])
        self.assertIn("conditions: condition set 1: 10 rows", lines[1])
        self.assertIn("evidence: evidence/review2/run.txt", lines[2])
        _, text = reviews.take({"reviews": [review(1)], "review_skip_reason": "the rig is down"}, 2)
        self.assertTrue(text.startswith(
            "Self-reviews before submission: 1 of 2 required; the fork submitted without the rest: the rig is down"))
        _, text = reviews.take({}, 2)
        self.assertEqual("Self-reviews before submission: 0 of 2 required; taken as it is after 3 returns", text)
        self.assertEqual(({"summary": "s"}, ""), reviews.take({"summary": "s"}, 0))

    def test_the_records_fit_the_receipt_text(self):
        long = "x" * 5000
        rows = [review(n, f"{n} {long}", checked=long, evidence=long, findings=long) for n in range(1, 11)]
        rest, text = reviews.take({"verification": "v" * 3000, "reviews": rows}, 2)
        self.assertLessEqual(len(text), reviews.RECORDS_LIMIT)
        merged = reviews.with_records(rest, text)["verification"]
        self.assertLessEqual(len(merged), MAX_TEXT)
        self.assertTrue(merged.endswith(text))
        self.assertTrue(merged.startswith("vvv"))

    def test_a_lease_is_returned_three_times_then_taken(self):
        lease = "lease-return-count"
        reviews.settled(lease)
        self.assertEqual([True, True, True, False, False], [reviews.returned(lease) for _ in range(5)])
        reviews.settled(lease)
        self.assertTrue(reviews.returned(lease))
        reviews.settled(lease)


class ReportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix="fork-reviews-")
        self.addCleanup(temp.cleanup)
        self.store, self.board, config, self.call = _make_env(Path(temp.name))
        # The older all-priorities setting pins three, so these tests keep their meaning.
        self.config = {**config, reviews.KEY: 3}
        self.call("configure", {}, changes={"enabled": True, "priority_limits": {"P1": 2}})
        self.worker = self.call("event", {"fork": True}, event="reserve", item_id="n1", priority="P1")
        self.ident = self.worker["lease_id"]
        self.call("event", {"host_id": "agent-1", "agent_name": "work-fixture"}, event="bind", lease_id=self.ident)
        self.addCleanup(reviews.settled, self.ident)

    def report(self, event="completion", detail=None, **changes):
        board = self.board

        class Board:
            def read(self):
                return board
        args = {"lease_id": self.ident, "worker_token": self.worker["worker_token"], "event": event,
                "evidence": "observed work evidence", "artifact": "a" * 64,
                "detail": {"summary": "completed work", "coverage": [{"item_id": "n1", "verified": True}],
                           "verification": "QA-1 exit 0", **(detail or {})}, **changes}
        with patch.object(m, "ledger", return_value=self.store):
            return json.loads(m.report(args, Board(), self.config))

    def report_raw(self, detail):
        board = self.board

        class Board:
            def read(self):
                return board
        args = {"lease_id": self.ident, "worker_token": self.worker["worker_token"], "event": "completion",
                "evidence": "observed work evidence", "artifact": "a" * 64, "detail": detail}
        with patch.object(m, "ledger", return_value=self.store):
            return json.loads(m.report(args, Board(), self.config))

    def receipt(self):
        coord = m.coordination(self.store).read()
        return coord["details"][coord["runs"][self.ident]["exit"]["digest"]]["body"]

    def state(self):
        return self.store.read()["leases"][self.ident]["state"]

    def test_too_few_reviews_come_back_and_nothing_is_written(self):
        before = self.store.read()
        coordination_before = m.coordination(self.store).read()
        with self.assertRaises(WorkParallelError) as caught:
            self.report()
        self.assertTrue(str(caught.exception).startswith(
            "completion reviews required: 0 of 3 recorded in detail.reviews"))
        with self.assertRaisesRegex(WorkParallelError, "1 of 3 recorded"):
            self.report(detail={"reviews": [review(1)]})
        self.assertEqual(before, self.store.read())
        self.assertEqual(coordination_before, m.coordination(self.store).read())
        self.assertEqual("running", self.state())
        self.assertTrue(self.store.read()["leases"][self.ident]["slot"])

    def test_the_return_is_explained_with_both_ways_out(self):
        with self.assertRaises(WorkParallelError) as caught:
            self.report()
        with tempfile.TemporaryDirectory() as raw:
            diagnostic = diagnose_exception(caught.exception, state_dir=Path(raw))
        self.assertEqual("work_guard_report_reviews", diagnostic.code)
        self.assertTrue(diagnostic.retryable)
        self.assertEqual((), diagnostic.recovery_tools)
        self.assertIn("보고 실패나 연결 오류가 아니며", diagnostic.reason)
        for phrase in ("detail.reviews=", '"conditions"', "detail.review_skip_reason", "handoff"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, diagnostic.recovery_steps[0])

    def test_enough_reviews_with_different_conditions_are_submitted_with_their_records(self):
        result = self.report(detail={"reviews": [review(1, "admin, 12 rows"), review(2, "viewer, 0 rows"), review(3, "admin, 10,000 rows")]})
        self.assertEqual("submitted", result["state"])
        body = self.receipt()
        # The receipt keeps its own fields: a router of an earlier build refuses an unknown one.
        self.assertLessEqual(set(body), {"summary", "coverage", "verification", "workspace"})
        self.assertTrue(body["verification"].startswith("QA-1 exit 0\nSelf-reviews before submission: 3\n"))
        self.assertIn("conditions: admin, 12 rows", body["verification"])
        self.assertIn("conditions: viewer, 0 rows", body["verification"])

    def test_two_rounds_under_the_same_conditions_come_back(self):
        with self.assertRaisesRegex(WorkParallelError, "1 of 3 recorded.*review 2 has the same conditions as review 1"):
            self.report(detail={"reviews": [review(1, "admin, 12 rows"), review(2, "Admin,  12 ROWS")]})
        self.assertEqual("running", self.state())
        self.report(detail={"reviews": [review(1, "admin, 12 rows"), review(2, "Admin,  12 ROWS"),
                                        review(3, "admin, 10,000 rows"), review(4, "viewer, 0 rows")]})
        self.assertEqual("submitted", self.state())

    def test_a_reason_submits_without_the_reviews(self):
        result = self.report(detail={"review_skip_reason": "문서만 바꿔 실행할 대상이 없음", "reviews": [review(1)]})
        self.assertEqual("submitted", result["state"])
        self.assertIn("Self-reviews before submission: 1 of 3 required; the fork submitted without the rest: "
                      "문서만 바꿔 실행할 대상이 없음", self.receipt()["verification"])

    def test_the_fourth_report_of_one_lease_is_taken_as_it_is(self):
        for _ in range(reviews.MAX_RETURNS):
            with self.assertRaisesRegex(WorkParallelError, "completion reviews required"):
                self.report()
        self.assertEqual("running", self.state())
        self.assertEqual("submitted", self.report()["state"])
        self.assertIn("Self-reviews before submission: 0 of 3 required; taken as it is after 3 returns",
                      self.receipt()["verification"])

    def test_questions_and_handoffs_are_never_returned(self):
        self.report("handoff", detail={"done": "half", "remaining": "the rest", "blockers": "", "next_step": "continue"})
        self.assertNotEqual("running", self.state())

    def test_a_question_is_not_returned(self):
        self.report("question", detail={"question": "which account?", "blocking_todos": ["n1"],
                                        "decision_needed": "pick one"})
        self.assertEqual("waiting_input", self.state())

    def test_the_records_reach_main_whatever_shape_the_detail_has(self):
        # A detail the receipt cannot hold is replaced by the router; the review text is still added.
        self.report(detail={"coverage": "not a list", "extra": {"a": 1},
                            "reviews": [review(1, "admin, 12 rows"), review(2, "viewer, 0 rows"), review(3, "admin, 10,000 rows")]})
        body = self.receipt()
        self.assertIn("\nSelf-reviews before submission: 3\n", body["verification"])
        self.assertIn("conditions: viewer, 0 rows", body["verification"])
        self.assertLessEqual(len(body["verification"]), MAX_TEXT)

    def test_a_detail_that_is_not_an_object_is_taken_after_three_returns_and_main_is_told(self):
        for _ in range(reviews.MAX_RETURNS):
            with self.assertRaisesRegex(WorkParallelError, "completion reviews required: 0 of 3"):
                self.report_raw("done, see evidence")
        self.assertEqual("submitted", self.report_raw("done, see evidence")["state"])
        self.assertIn("Self-reviews before submission: 0 of 3 required; taken as it is after 3 returns",
                      self.receipt()["verification"])

    def test_zero_turns_it_off(self):
        self.config[reviews.KEY] = 0
        self.assertEqual("submitted", self.report()["state"])
        self.assertEqual("QA-1 exit 0", self.receipt()["verification"])

    def test_the_setting_is_the_number_required(self):
        self.config[reviews.KEY] = 3
        with self.assertRaisesRegex(WorkParallelError, "2 of 3 recorded"):
            self.report(detail={"reviews": [review(1), review(2)]})
        self.report(detail={"reviews": [review(1), review(2), review(3)]})
        self.assertIn("Self-reviews before submission: 3\n", self.receipt()["verification"])

    def test_per_fork_review_min_overrides_workspace_setting_and_stays_pinned(self):
        self.config[reviews.KEY] = 3
        # Explicit review_min=0 disables self-review only for this fork.
        zero_worker = self.call("event", {"fork": True}, event="reserve", item_id="n3", priority="P1", review_min=0)
        self.assertEqual(0, zero_worker["fork_review_min"])
        self.assertEqual(0, zero_worker["review_min"])
        self.assertEqual(0, self.store.read()["leases"][zero_worker["lease_id"]]["review_min"])
        self.call("event", {"host_id": "agent-2", "agent_name": "work-fixture-2"},
                  event="bind", lease_id=zero_worker["lease_id"])
        self.addCleanup(reviews.settled, zero_worker["lease_id"])
        # Even if workspace setting increases to 5, the pinned lease stays at 0.
        self.config[reviews.KEY] = 5
        result = self.report(lease_id=zero_worker["lease_id"], worker_token=zero_worker["worker_token"],
                             detail={"coverage": [{"item_id": "n3", "verified": True}]})
        self.assertEqual("submitted", result["state"])

    def test_per_fork_review_min_higher_than_workspace_is_enforced_on_report(self):
        self.config[reviews.KEY] = 1
        strict = self.call("event", {"fork": True}, event="reserve", item_id="n3", priority="P1", review_min=4)
        self.assertEqual(4, strict["fork_review_min"])
        self.assertEqual(4, strict["review_min"])
        self.call("event", {"host_id": "agent-2", "agent_name": "work-fixture-2"},
                  event="bind", lease_id=strict["lease_id"])
        self.addCleanup(reviews.settled, strict["lease_id"])
        with self.assertRaisesRegex(WorkParallelError, "3 of 4 recorded"):
            self.report(lease_id=strict["lease_id"], worker_token=strict["worker_token"],
                        detail={"coverage": [{"item_id": "n3", "verified": True}],
                                "reviews": [review(1), review(2), review(3)]})
        submitted = self.report(lease_id=strict["lease_id"], worker_token=strict["worker_token"],
                                detail={"coverage": [{"item_id": "n3", "verified": True}],
                                        "reviews": [review(1), review(2), review(3), review(4)]})
        self.assertEqual("submitted", submitted["state"])

    def test_per_fork_review_min_validation_requires_explicit_item_and_valid_range(self):
        with self.assertRaisesRegex(WorkParallelError, "review_min requires an exact item_id"):
            self.call("event", {"fork": True}, event="reserve_next", priority="P1", review_min=4)
        for bad in (-1, 11, "3", True, 2.5, None):
            with self.subTest(bad=bad):
                with self.assertRaisesRegex(WorkParallelError, "review_min requires an exact item_id"):
                    self.call("event", {"fork": True}, event="reserve", item_id="n3", priority="P1", review_min=bad)

    def test_a_retry_after_the_receipt_was_stored_is_not_held(self):
        with patch.object(m, "_completion_receipt_recorded", return_value=True):
            self.assertEqual("submitted", self.report()["state"])

    def test_the_host_view_carries_the_number_for_the_fork_prompt(self):
        board = self.board

        class Board:
            def read(self):
                return board

        def status(config, **args):
            with patch.object(m, "ledger", return_value=self.store):
                return json.loads(m.run("work_parallel_status", args, Board(), SCOPE, config, None))
        host = {"_host": {"token": SECRET}}
        self.assertEqual(3, status(self.config, **host)["fork_review_min"])
        self.assertEqual(5, status({**self.config, reviews.KEY: 5}, **host)["fork_review_min"])
        self.assertEqual(0, status({**self.config, reviews.KEY: 0}, **host)["fork_review_min"])
        self.assertNotIn("fork_review_min", status(self.config))

    def test_report_tool_schema_exposes_reviews_and_completion_detail_fields(self):
        from ciel_runtime_support.work_parallel_schemas import schemas
        report = next(s for s in schemas() if s["name"] == "work_parallel_report")
        detail = report["inputSchema"]["properties"]["detail"]
        props = detail["properties"]
        for field in ("summary", "coverage", "verification", "reviews", "review_skip_reason",
                      "waiting_on", "release_hint"):
            self.assertIn(field, props, field)
        self.assertTrue(detail.get("additionalProperties"))
        review_item = props["reviews"]["items"]
        self.assertEqual(["checked", "conditions", "evidence", "findings"], review_item["required"])


class SettingTests(unittest.TestCase):
    def test_the_setting_is_listed_and_changed_through_the_shared_settings_path(self):
        from ciel_runtime_support.work_live_settings import known_keys, settings
        from ciel_runtime_support.work_parallel import WorkParallelStore
        from ciel_runtime_support.work_plan_tree import WorkPlanError
        self.assertIn(reviews.KEY, known_keys())
        with tempfile.TemporaryDirectory() as root:
            ledger = WorkParallelStore(Path(root) / "ledger.json")
            config = {"language": "ko"}
            saved = []
            with patch("ciel_runtime_support.work_parallel_mcp.ledger", return_value=ledger):
                row = next(r for r in settings(config, {}, None)["settings"] if r["key"] == reviews.KEY)
                self.assertEqual(("", "number", "next_completion_report"), (row["value"], row["kind"], row["status"]))
                prows = {r["key"]: r["value"] for r in settings(config, {}, None)["settings"]}
                self.assertEqual([1, 1, 1, 5, 5, 5], [prows[f"work_fork_review_min_p{n}"] for n in range(6)])
                self.assertIn("자체 리뷰 최소 횟수", row["label"])
                result = settings(config, {"key": reviews.KEY, "value": "4"}, lambda c: saved.append(dict(c)))
                self.assertEqual(4, next(r for r in result["settings"] if r["key"] == reviews.KEY)["value"])
                self.assertEqual(4, saved[-1][reviews.KEY])
                settings(config, {"key": reviews.KEY, "value": "0"}, lambda c: saved.append(dict(c)))
                self.assertEqual(0, config[reviews.KEY])
                with self.assertRaisesRegex(WorkPlanError, "whole number from 0 to 10"):
                    settings(config, {"key": reviews.KEY, "value": "11"}, lambda c: saved.append(dict(c)))
                self.assertEqual(0, config[reviews.KEY])
                settings(config, {"key": reviews.KEY, "value": "default"}, lambda c: saved.append(dict(c)))
                self.assertNotIn(reviews.KEY, config)
                self.assertEqual(3, len(saved))

    def test_applying_the_unset_shared_row_as_shown_changes_no_priority(self):
        """2027-01-01 web check: the unset row showed 1, and Apply stored 1 for P3-P5 as well."""
        from ciel_runtime_support.work_live_settings import settings
        from ciel_runtime_support.work_parallel import WorkParallelStore
        with tempfile.TemporaryDirectory() as root:
            ledger = WorkParallelStore(Path(root) / "ledger.json")
            config = {}
            with patch("ciel_runtime_support.work_parallel_mcp.ledger", return_value=ledger):
                def rows(**args):
                    return {r["key"]: r["value"] for r in settings(config, args, lambda _: None)["settings"]}
                before = rows()
                self.assertEqual("", before[reviews.KEY])
                self.assertEqual(before, rows(key=reviews.KEY, value=str(before[reviews.KEY])))
                self.assertEqual({}, config)
                shared = rows(key=reviews.KEY, value="2")
                self.assertEqual([2] * 7, [shared[key] for key in (reviews.KEY, *reviews.PRIORITY_KEYS)])
                self.assertEqual(before, rows(key=reviews.KEY, value=""))

    def test_the_menu_knows_its_range_presets_and_help(self):
        from ciel_runtime_support import work_settings_menu as menu
        from ciel_runtime_support.recent_menu_text import TEXT
        self.assertEqual((0, 10), menu.NUMBER_RANGES[reviews.KEY])
        self.assertIn(3, menu.NUMBER_PRESETS[reviews.KEY])
        self.assertIn(0, menu.NUMBER_PRESETS[reviews.KEY])
        self.assertEqual(4, len(menu.DESCRIPTIONS[reviews.KEY]))
        self.assertEqual(4, len(TEXT[reviews.KEY]))
        for key in reviews.PRIORITY_KEYS:
            self.assertEqual((0, 10), menu.NUMBER_RANGES[key])
            self.assertEqual(4, len(menu.DESCRIPTIONS[key]))
            self.assertEqual(4, len(TEXT[key]))

    def test_the_report_schema_names_the_fields(self):
        from ciel_runtime_support.work_parallel_schemas import schemas
        tools = {tool["name"]: tool["inputSchema"]["properties"] for tool in schemas()}
        detail = tools["work_parallel_report"]["detail"]
        # Names only: how to fill them is in the fork prompt and in the return message
        # (managed texts), and all tool schemas together stay under 12 kB.
        self.assertIn("reviews: [{checked, conditions, evidence, findings}], review_skip_reason", detail["description"])
        review_schema = tools["work_parallel_item_review"]
        self.assertIn("Delivered to the rework fork", review_schema["rework_instructions"]["description"])
        self.assertIn("Delivered to the rework fork", review_schema["findings"]["description"])


class ReworkDetailTests(ReworkFixture):
    """Main's rework text was hashed into the decision and never delivered."""

    def setUp(self):
        super().setUp()
        self.config[reviews.KEY] = 0  # the fixture's own report carries no reviews

    INSTRUCTIONS = ("고칠 것: export.py write_row()에서 쉼표가 든 값을 감싼다.\n건드리지 말 것: 머리글 순서.\n"
                    "QA-1 성공 조건: pytest -k quotes exit 0, '1 passed'.")
    FINDINGS = ["이름이 '김,철수'인 행을 내보내면 열이 4개 (기대 3개)", "빈 이름에서 KeyError"]

    def decide(self, lease_id, decision_id="rework-1", **changes):
        version = self.call("status", {})["review"]["version"]
        return self.call("item_review", None, lease_id=lease_id, decision="rework", decision_id=decision_id,
                         evidence="result.txt is wrong", expected_finalization_version=version, **changes)

    def model_status(self):
        with patch.object(m, "ledger", return_value=self.store):
            return json.loads(m.run("work_parallel_status", {}, self.board, "claude:rework-worktree",
                                    self.config, None))

    def test_instructions_and_findings_reach_the_host_row_and_not_the_frozen_row(self):
        first, _ = self.submitted()
        decided = self.decide(first, rework_instructions=self.INSTRUCTIONS, findings=self.FINDINGS,
                              rework={"failed_qa": ["QA-1"], "observed": ["4 columns"], "fix": ["quote the value"],
                                      "evidence_required": ["evidence/rework1/quotes.txt"]})
        self.assertEqual("rework_ready", decided["state"])
        self.assertNotIn("rework_advice", decided)
        row = next(row for row in self.pending() if row["lease_id"] == first)
        details = row["rework_details"]
        self.assertFalse(details["truncated"])
        self.assertTrue(Path(details["path"]).name.endswith(".rework.json"))
        text = details["text"]
        self.assertTrue(text.startswith(self.INSTRUCTIONS + "\nfindings:\n- " + self.FINDINGS[0]))
        for part in ("- 빈 이름에서 KeyError", "failed_qa:\n- QA-1", "observed:\n- 4 columns", "fix:\n- quote the value",
                     "evidence_required:\n- evidence/rework1/quotes.txt"):
            with self.subTest(part=part):
                self.assertIn(part, text)
        # Line breaks are kept: the fork reads it as main wrote it.
        self.assertEqual(3, len(self.INSTRUCTIONS.splitlines()))
        self.assertIn("건드리지 말 것: 머리글 순서.\nQA-1 성공 조건", text)
        # The frozen row is unchanged: the text is in its own file beside the journal.
        stored = self.reviews()[first]
        self.assertNotIn("rework_details", stored)
        self.assertNotIn("rework_instructions", stored)
        self.assertNotIn("findings", stored)
        # A model's own status never carries main's instructions for another fork.
        for pending in self.model_status()["review"]["pending"]:
            self.assertNotIn("rework_details", pending)

    def test_a_router_of_an_earlier_build_still_reads_the_stores(self):
        """Skipped where the 57dbfb3 source is not in the checkout (shallow clones)."""
        first, _ = self.submitted()
        self.decide(first, rework_instructions=self.INSTRUCTIONS, findings=self.FINDINGS)
        self.assert_beta_reads_every_store()

    def test_a_rework_with_evidence_alone_is_accepted_with_advice(self):
        first, _ = self.submitted()
        decided = self.decide(first)
        self.assertEqual("rework_ready", decided["state"])
        self.assertIn("리워크는 접수됐습니다(차단 아님)", decided["rework_advice"])
        for phrase in ("재현 조건", "QA별 성공 조건", "설정된 횟수만큼 회차마다 조건을 바꾼 자체 리뷰"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, decided["rework_advice"])
        row = next(row for row in self.pending() if row["lease_id"] == first)
        self.assertNotIn("rework_details", row)

    def test_an_addendum_alone_needs_no_advice(self):
        first, _ = self.submitted()
        decided = self.decide(first, sow_addendum="SOW/1-export/export-rework-1.md")
        self.assertNotIn("rework_advice", decided)

    def test_the_same_decision_sent_again_keeps_the_instructions(self):
        first, _ = self.submitted()
        self.decide(first, rework_instructions=self.INSTRUCTIONS)
        again = self.decide(first, rework_instructions=self.INSTRUCTIONS)
        self.assertEqual("rework_ready", again["state"])
        row = next(row for row in self.pending() if row["lease_id"] == first)
        self.assertEqual(self.INSTRUCTIONS, row["rework_details"]["text"])

    def test_long_instructions_are_accepted_up_to_the_limit_and_named_beyond_it(self):
        from ciel_runtime_support.work_sow_addenda import INSTRUCTIONS_LIMIT
        first, _ = self.submitted()
        with self.assertRaisesRegex(WorkParallelError, "rework_instructions must be at most 20000 characters.*sow_addendum"):
            self.decide(first, rework_instructions="가" * (INSTRUCTIONS_LIMIT + 1))
        self.assertIsNone(self.reviews()[first]["decision"])
        decided = self.decide(first, rework_instructions="가" * INSTRUCTIONS_LIMIT)
        self.assertEqual("rework_ready", decided["state"])
        row = next(row for row in self.pending() if row["lease_id"] == first)
        self.assertEqual(INSTRUCTIONS_LIMIT, len(row["rework_details"]["text"]))

    def test_the_rework_fork_reviews_its_result_again(self):
        """A rework is a new lease: earlier rounds do not count for it."""
        self.config[reviews.KEY] = 3
        reserve = self.call("event", {"fork": True, "workspace_repo": str(self.repo)},
                            event="reserve", item_id=self.board.item, priority="P1", review_min=2)
        self.assertEqual(2, reserve["fork_review_min"])
        first = reserve["lease_id"]
        self.call("event", {"host_id": "worker-1"}, event="bind", lease_id=first)
        detail = {"summary": "first", "verification": "first",
                  "coverage": [{"item_id": self.board.item, "verified": True}],
                  "reviews": [review(1), review(2)]}

        def report(lease_id, token, **changes):
            with patch.object(m, "ledger", return_value=self.store):
                return json.loads(m.report({
                    "lease_id": lease_id, "worker_token": token, "event": "completion",
                    "plan_version": self.board.read()["version"], "artifact": "a" * 64, "evidence": "first",
                    "detail": {**detail, **changes}}, self.board, self.config, bind_wait=0))
        report(first, reserve["worker_token"])
        self.idle(first)
        replacement = self.decide(first, rework_instructions=self.INSTRUCTIONS)["dispatch"]["lease_id"]
        self.assertEqual(2, self.lease(replacement)["review_min"])
        token, name = self.launch(replacement, 1, "agent-a1")
        self.bind(replacement, "agent-a1", name)
        self.addCleanup(reviews.settled, replacement)
        with self.assertRaisesRegex(WorkParallelError, "completion reviews required: 0 of 2"):
            report(replacement, token, reviews=[])
        self.assertEqual("running", self.lease(replacement)["state"])
        self.assertEqual("submitted", report(replacement, token, reviews=[review(3), review(4)])["state"])

    def test_a_p0_rework_is_told_the_count_its_report_is_checked_against(self):
        """2026-12-31: the rework dispatch carries only the stored P1, so the fork was told
        P1's count (4) while its completion report needed P0's (2)."""
        del self.config[reviews.KEY]
        self.config[reviews.CONFIG_KEY] = {"P0": 2, "P1": 4}
        item = self.board.item
        nodes = {node["id"]: node for node in self.board.read()["nodes"]}
        root = nodes[item]
        while root.get("parent_id"):
            root = nodes[root["parent_id"]]
        m.p0_state(self.store).activate_root(REWORK_SCOPE, root["id"], root.get("created_at"), set_by="user",
                                             expected_version=0)

        def report(lease_id, token, *rounds):
            with patch.object(m, "ledger", return_value=self.store):
                return json.loads(m.report({
                    "lease_id": lease_id, "worker_token": token, "event": "completion",
                    "plan_version": self.board.read()["version"], "artifact": "a" * 64, "evidence": "e",
                    "detail": {"summary": "s", "verification": "v", "coverage": [{"item_id": item, "verified": True}],
                               "reviews": [review(n) for n in rounds]}}, self.board, self.config, bind_wait=0))

        reserved = self.call("event", {"fork": True, "workspace_repo": str(self.repo)}, event="p0_reserve", item_id=item)
        launch = {key: reserved[key] for key in ("intent_id", "lease_id", "dispatch_name")}
        assigned = self.call("event", {"internal": True}, event="p0_launch_assignment", **launch)
        self.assertEqual((2, 2), (reserved["fork_review_min"], assigned["fork_review_min"]))
        self.call("event", {"internal": True}, event="p0_launch_spawning", **launch)
        first = reserved["lease_id"]
        self.call("event", {"host_id": "worker-1", "agent_name": reserved["dispatch_name"]}, event="bind", lease_id=first)
        report(first, assigned["worker_token"], 1, 2)
        self.idle(first)
        replacement = self.decide(first, rework_instructions=self.INSTRUCTIONS)["dispatch"]["lease_id"]
        told = self.call("event", {"fork": True}, event="rework_dispatch", lease_id=replacement)
        self.assertEqual(("P1", 2), (told["priority"], told["fork_review_min"]))
        token, name = self.launch(replacement, 1, "agent-a1")
        self.bind(replacement, "agent-a1", name)
        self.addCleanup(reviews.settled, replacement)
        with self.assertRaisesRegex(WorkParallelError, "completion reviews required: 0 of 2"):
            report(replacement, token)
        self.assertEqual("submitted", report(replacement, token, 3, 4)["state"])


if __name__ == "__main__":
    unittest.main()
