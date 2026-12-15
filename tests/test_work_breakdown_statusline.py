import hashlib
import json
import re
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from ciel_runtime_support import work_plan_tree as tree
from ciel_runtime_support.statusline_script import STATUSLINE_SCRIPT

NL = chr(10)
ESC = chr(27)


class BreakdownStatuslineTests(unittest.TestCase):
    def render(self, directory, session_id="s1", config=None, view="expanded", columns="100"):
        directory = Path(directory)
        (directory / "config.json").write_text(json.dumps(config or {}), encoding="utf-8")
        script = directory / "statusline.py"
        script.write_text(STATUSLINE_SCRIPT, encoding="utf-8")
        env = {k:v for k,v in os.environ.items() if not k.startswith(("CIEL_RUNTIME_", "CIEL_CODE_", "CLAUDE", "ANTHROPIC", "CODEX", "OPENAI"))}
        # The external board fallback reads CIEL_CODE_CONFIG_DIR (else APPDATA);
        # pin it to the temp directory so a real user board is never rendered.
        env.update(CIEL_RUNTIME_CONFIG_DIR=str(directory), CIEL_RUNTIME_WORKSPACE_STATE_DIR=str(directory),
                   CIEL_RUNTIME_STATUSLINE_ANSI="0", CIEL_RUNTIME_WORK_VIEW=view, COLUMNS=columns, CIEL_CODE_CONFIG_DIR=str(directory / "ciel-code"))
        if view is None:
            env.pop("CIEL_RUNTIME_WORK_VIEW", None)
        payload = {} if session_id is None else {"session_id": session_id}
        result = subprocess.run([sys.executable, str(script)], input=json.dumps(payload), env=env,
            capture_output=True, text=True, encoding="utf-8", timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        return self.without_version(result.stdout)

    @staticmethod
    def without_version(out):
        """These tests check the [work] rows; the plain-session line ends with the runtime version."""
        rows = out.splitlines()
        if rows and re.sub(r"\x1b\[[0-9;]*m", "", rows[-1]).startswith("ciel-runtime "):
            rows = rows[:-1]
        return "".join(row + "\n" for row in rows)

    def test_plain_session_ends_with_the_runtime_version_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            (directory / "config.json").write_text("{}", encoding="utf-8")
            script = directory / "statusline.py"
            script.write_text(STATUSLINE_SCRIPT, encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if not k.startswith(("CIEL_RUNTIME_", "CIEL_CODE_", "CLAUDE", "ANTHROPIC", "CODEX", "OPENAI"))}
            env.update(CIEL_RUNTIME_CONFIG_DIR=tmp, CIEL_RUNTIME_WORKSPACE_STATE_DIR=tmp, CIEL_RUNTIME_STATUSLINE_ANSI="0",
                       CIEL_CODE_CONFIG_DIR=str(directory / "ciel-code"))
            self.write_board(tmp, {"items": [{"id": "n1", "title": "Run smoke", "status": "running"}], "activeItem": "n1"})
            out = subprocess.run([sys.executable, str(script)], input=json.dumps({"session_id": "s1"}), env=env,
                                 capture_output=True, text=True, encoding="utf-8", timeout=10).stdout.splitlines()
            from ciel_runtime_support.runtime_constants import VERSION
            self.assertEqual(out[-1], "ciel-runtime " + VERSION)
            self.assertTrue(out[0].startswith("[work]"), out)

    def test_resumed_session_uses_durable_canonical_board(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.plan(tmp)
            child = Path(tmp) / "work-sessions" / hashlib.sha256(b"claude:continued").hexdigest()
            child.mkdir(parents=True)
            (child / "work-lineage.json").write_text(json.dumps({
                "session": "claude:continued", "canonical": "claude:s1",
                "authority": "native-parked-handoff"}), encoding="utf-8")
            out = self.render(tmp, session_id="continued", view=None)
            self.assertEqual(["[work] 0/3 [~] Verify expiry"], out.splitlines())
            self.assertFalse((child / "work-plan.json").exists())

    def test_default_compact_shows_only_counts_and_current_leaf(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.plan(tmp)
            out = self.render(tmp, view=None)
            self.assertEqual(out.splitlines(), ["[work] 0/3 [~] Verify expiry"])
            for text in ("A Cache", "B DAG", "Three problems", "Queued", "TTL"):
                self.assertNotIn(text, out)

    def test_compact_is_cell_bounded_and_omits_completed_items(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc, path = self.plan(tmp)
            tree.update_node(doc, "n4", status="done", evidence="verified")
            doc["nodes"][5]["title"] = "한글" * 200
            path.write_text(json.dumps(doc), encoding="utf-8")
            out = self.render(tmp, view="compact", columns="42").strip()
            self.assertEqual(len(out.splitlines()), 1)
            self.assertLessEqual(sum(1 if ord(c) < 128 else 2 for c in out), 40)
            self.assertIn("1/3", out)
            self.assertNotIn("Verify expiry", out)

    def test_compact_uses_runnable_leaf_instead_of_pending_child_under_wait(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc, path = self.plan(tmp)
            tree.update_node(doc, "n2", waiting_on="external approval")
            path.write_text(json.dumps(doc), encoding="utf-8")
            out = self.render(tmp, view=None)
            self.assertIn("Cycles", out)
            self.assertNotIn("Verify expiry", out)

    def test_compact_shows_inherited_wait_and_block_when_no_work_can_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc = tree.empty_document()
            tree.set_plan(doc, {"title": "Goal", "children": [{"title": "Phase", "children": [
                {"title": "Pending check"}]}]})
            tree.set_phase(doc, "executing")
            tree.update_node(doc, "n2", status="blocked", waiting_on="official read access")
            self.write_plan(tmp, doc)
            out = self.render(tmp, view=None)
            self.assertIn("[!] BLOCKED Pending check", out)
            self.assertIn("official read access", out)
            self.assertEqual(len(out.splitlines()), 1)
            self.assertEqual(tree.snapshot(doc)["continuation"]["actionable"], 0)
            self.assertEqual(tree.snapshot(doc)["display_current"]["held_by"], "n2")

    def test_compact_external_board_uses_active_item_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write_board(tmp, {"activeItem": "a", "items": [
                {"id": "b", "title": "Finished", "status": "done"},
                {"id": "a", "title": "Active item", "status": "running"}],
                "steps": {"a": [{"state": "done"}, {"state": "todo", "title": "Run smoke"}]}})
            self.assertEqual(self.render(tmp, view="compact").splitlines(), ["[work] 1/2 Run smoke"])

    def write_plan(self, directory, doc):
        digest = hashlib.sha256(b"claude:s1").hexdigest()
        p = Path(directory) / "work-sessions" / digest / "work-plan.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(doc), encoding="utf-8")
        return p

    def plan(self, directory):
        doc = tree.empty_document()
        tree.set_plan(doc, {"title": "Three problems", "children": [
            {"title": "A Cache", "children": [{"title": "TTL", "children": [{"title": "Verify expiry"}]}]},
            {"title": "B DAG", "children": [{"title": "Cycles"}]},
            {"title": "C Ledger", "children": [{"title": "Duplicates"}]}]})
        tree.set_phase(doc, "executing")
        tree.update_node(doc, "n4", status="in_progress")
        return doc, self.write_plan(directory, doc)

    def write_board(self, directory, board, session_id="s1"):
        p = Path(directory) / "ciel-code" / "boards" / "sessions" / session_id / "active.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(board), encoding="utf-8")
        return p

    def test_current_hierarchy_branch_counts_and_active_leaf(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.plan(tmp)
            out = self.render(tmp)
            self.assertIn("[work executing] 0/3 Three problems", out)
            for label in ["A Cache", "B DAG", "C Ledger", "    [~] TTL", "in_progress n4", "A Cache > TTL > Verify expiry"]:
                self.assertIn(label, out)
            self.assertIn(NL + "  in_progress", out)

    def test_breakdown_renders_one_branch_per_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.plan(tmp)
            out = self.render(tmp)
            self.assertEqual(out.splitlines(), [
                "[work executing] 0/3 Three problems",
                "  [~] A Cache",
                "    [~] TTL",
                "  [ ] B DAG",
                "    [ ] Cycles",
                "  [ ] C Ledger",
                "    [ ] Duplicates",
                "  in_progress n4 Three problems > A Cache > TTL > Verify expiry",
            ])
            self.assertNotIn(" | ", out)

    def test_every_branch_is_listed_without_a_count_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            titles = [f"Branch {index:02d}" for index in range(1, 10)]
            doc = tree.empty_document()
            tree.set_plan(doc, {"title": "Nine problems", "children": [
                {"title": title, "children": [{"title": title + " step"}]} for title in titles]})
            tree.set_phase(doc, "executing")
            self.write_plan(tmp, doc)
            lines = self.render(tmp).splitlines()
            self.assertEqual(lines[0], "[work executing] 0/9 Nine problems")
            self.assertEqual(lines[1:19:2], ["  [ ] " + title for title in titles])
            self.assertEqual(lines[2:19:2], ["    [ ] " + title + " step" for title in titles])
            self.assertTrue(lines[19].startswith("  pending "), lines)
            self.assertEqual(len(lines), 20)
            self.assertFalse(any("branches" in line for line in lines), lines)

    def test_finished_goal_reports_complete_on_its_own_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc, path = self.plan(tmp)
            for node_id in ("n4", "n6", "n8"):
                tree.update_node(doc, node_id, status="done", evidence="verified")
            path.write_text(json.dumps(doc), encoding="utf-8")
            # Completing the active goal returns the tree to the planning phase.
            self.assertEqual(self.render(tmp).splitlines(), [
                "[work planning] 3/3 Three problems",
                "  ✓ A Cache",
                "    ✓ TTL",
                "  ✓ B DAG",
                "    ✓ Cycles",
                "  ✓ C Ledger",
                "    ✓ Duplicates",
                "  complete",
            ])

    def test_other_missing_invalid_session_never_reads_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.plan(tmp)
            for session in ["s2", None, "../s1"]:
                self.assertEqual(self.render(tmp, session), "")

    def test_disabled_mode_hides_breakdown(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.plan(tmp)
            self.assertEqual(self.render(tmp, config={"work_mode": False}), "")

    def test_terminal_controls_are_sanitized(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc, path = self.plan(tmp)
            doc["nodes"][1]["title"] = "Cache" + ESC + "[31m" + NL + "unsafe"
            doc["nodes"][3]["id"] = "n4" + ESC + "[2J" + chr(0x9b)
            path.write_text(json.dumps(doc), encoding="utf-8")
            out = self.render(tmp)
            self.assertNotIn(ESC, out)
            self.assertNotIn(chr(0x9b), out)
            self.assertIn("Cache", out)
            lines = out.splitlines()
            # A newline inside a title must not add a status-line row.
            self.assertEqual(len(lines), 8, lines)
            self.assertEqual(lines[1], "  [~] Cache [31m unsafe")
            self.assertTrue(lines[7].startswith("  in_progress n4 [2J "), lines)

    def test_snapshot_exposes_all_branches(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc, _ = self.plan(tmp)
            tree.update_node(doc, "n4", status="done", evidence="expiry test passed")
            state = tree.snapshot(doc)
            self.assertEqual([(b["title"], b["done"], b["total"]) for b in state["breakdown"]],
                             [("A Cache", 1, 1), ("B DAG", 0, 1), ("C Ledger", 0, 1)])

    def test_external_board_fallback_lists_one_item_per_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            items = [{"id": "i" + str(index), "title": "Item " + str(index), "status": "planning"}
                     for index in range(1, 8)]
            items[0]["status"] = "running"
            items[1]["status"] = "done"
            self.write_board(tmp, {"activeItem": "i1", "items": items,
                                   "steps": {"i1": [{"state": "done"}, {"state": "todo"}]}})
            self.assertEqual(self.render(tmp).splitlines(), [
                "[work]",
                "  >1/2 Item 1 <-",
                "  ✓done Item 2",
                "  ~ready Item 3",
                "  ~ready Item 4",
                "  ~ready Item 5",
                "  ~ready Item 6",
                "  ~ready Item 7",
            ])

    def test_external_board_titles_are_sanitized(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write_board(tmp, {"activeItem": "a", "items": [
                {"id": "a", "title": "Red" + ESC + "[31m" + NL + "line" + chr(0x9b) + "2J", "status": "running"},
                {"id": "b", "title": "Bell" + chr(7) + chr(13) + "tail", "status": "paused"}]})
            out = self.render(tmp)
            for control in (ESC, chr(7), chr(13), chr(0x9b)):
                self.assertNotIn(control, out)
            self.assertEqual(out.splitlines(), [
                "[work]",
                "  >ready Red [31m line 2J <-",
                "  " + chr(124) + "ready Bell tail",
            ])

    def test_plan_takes_precedence_over_external_board(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.plan(tmp)
            self.write_board(tmp, {"items": [{"id": "a", "title": "Board item", "status": "running"}]})
            out = self.render(tmp)
            self.assertIn("[work executing]", out)
            self.assertNotIn("Board item", out)

    def attention_plan(self, directory):
        doc = tree.empty_document()
        tree.set_plan(doc, {"title": "1. Attention", "children": [
            {"title": "Deploy", "children": [
                {"title": "Reserve UI save", "waiting_on": "n201 source contract, incremental run and Eric workspace routing"},
                {"title": "Admission check"},
                {"title": "Run smoke"}]},
            {"title": "Rollback", "children": [
                {"title": "Drain path", "children": [
                    {"title": "Signal forwarding", "waiting_on": "external ingress control"},
                    {"title": "Scheduler drain"}]}]}]})
        ids = {node["title"]: node["id"] for node in doc["nodes"]}
        tree.update_node(doc, ids["Admission check"], status="blocked", waiting_on="deploy approval")
        tree.update_node(doc, ids["Scheduler drain"], status="blocked")
        tree.set_phase(doc, "executing")
        tree.update_node(doc, ids["Run smoke"], status="in_progress")
        tree.add_subtree(doc, None, {"title": "2. Queued", "waiting_on": "Daniel 검수 응답",
                                     "children": [{"title": "Phase", "children": [{"title": "Step"}]}]})
        return doc, ids, self.write_plan(directory, doc)

    def test_waiting_and_blocked_items_show_clock_short_reason_and_badge(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.attention_plan(tmp)
            reason = "n201 source contract, incremental run and Eric workspace routing"
            self.assertEqual(self.render(tmp).splitlines(), [
                "[work executing] 0/5 1. Attention · ◷ 2 waiting · [!] 2 BLOCKED",
                "  [~] Deploy",
                "    ◷ Reserve UI save · waiting: " + reason[:37] + "...",
                "    [!] BLOCKED Admission check · deploy approval",
                "    [~] Run smoke",
                "  [ ] Rollback",
                "    [ ] Drain path (◷1 !1)",
                "  Queued: ◷ 2. Queued · waiting: Daniel 검수 응답",
                "  in_progress n5 1. Attention > Deploy > Run smoke",
            ])

    def test_blocked_badge_and_wait_clock_are_colored(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.attention_plan(tmp)
            directory = Path(tmp)
            script = directory / "statusline.py"
            script.write_text(STATUSLINE_SCRIPT, encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if not k.startswith(("CIEL_RUNTIME_", "CIEL_CODE_", "CLAUDE", "ANTHROPIC", "CODEX", "OPENAI"))}
            env.update(CIEL_RUNTIME_WORK_VIEW="expanded", CIEL_RUNTIME_CONFIG_DIR=tmp, CIEL_RUNTIME_WORKSPACE_STATE_DIR=tmp, CIEL_CODE_CONFIG_DIR=str(directory / "ciel-code"))
            (directory / "config.json").write_text("{}", encoding="utf-8")
            out = self.without_version(subprocess.run([sys.executable, str(script)], input=json.dumps({"session_id": "s1"}), env=env,
                                 capture_output=True, text=True, encoding="utf-8", timeout=10).stdout)
            self.assertIn(ESC + "[1;97;41m[!] BLOCKED" + ESC + "[0m Admission check · " + ESC + "[1;31mdeploy approval" + ESC + "[0m", out)
            self.assertIn(ESC + "[1;38;5;220m◷" + ESC + "[0m Reserve UI save · " + ESC + "[1;38;5;220mwaiting: n201", out)
            self.assertIn(ESC + "[1;97;41m[!] 2 BLOCKED" + ESC + "[0m", out.splitlines()[0])

    def test_next_line_flags_a_waiting_or_blocked_step(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc, ids, path = self.attention_plan(tmp)
            tree.update_node(doc, ids["Run smoke"], status="done", evidence="smoke passed")
            path.write_text(json.dumps(doc), encoding="utf-8")
            # The next pending step is the one that waits.
            self.assertEqual(self.render(tmp).splitlines()[-1],
                             "  ◷ " + ids["Reserve UI save"] + " 1. Attention > Deploy > Reserve UI save · waiting: n201 source contract, incremental run...")
            for title in ("Reserve UI save", "Signal forwarding"):
                tree.update_node(doc, ids[title], status="done", evidence="resolved")
            path.write_text(json.dumps(doc), encoding="utf-8")
            self.assertEqual(self.render(tmp).splitlines()[-1],
                             "  [!] BLOCKED " + ids["Admission check"] + " 1. Attention > Deploy > Admission check · deploy approval")

    def test_finished_item_keeps_no_wait_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            doc, ids, path = self.attention_plan(tmp)
            tree.update_node(doc, ids["Reserve UI save"], status="done", evidence="contract verified")
            path.write_text(json.dumps(doc), encoding="utf-8")
            lines = self.render(tmp).splitlines()
            self.assertIn("    ✓ Reserve UI save", lines)
            self.assertTrue(lines[0].endswith("· ◷ 1 waiting · [!] 2 BLOCKED"), lines[0])

    def test_external_board_other_session_is_not_rendered(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.write_board(tmp, {"items": [{"id": "a", "title": "Board item", "status": "running"}]}, "s2")
            self.assertEqual(self.render(tmp), "")

if __name__ == "__main__":
    unittest.main()
