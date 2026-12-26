"""Unit harness for the ciel-work-gate plugin (blocker 3).

The gate enforces Work rules inside forks ciel-work started with $.agent.spawn,
because ciel-work's own hooks never run there (measured on claude.exe 2.1.323).
These tests drive the packaged hooks module with a fake host; the real-console
acceptance (gate E1) is a separate owned run.
"""
import json
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GATE_DIR = ROOT / "ciel_runtime_support" / "claude_mods" / "ciel-work-gate"
HARNESS = Path(__file__).resolve().parent / "work_fork_gate_harness.mjs"
ALIAS_MAIN = "ciel-runtime-p-main"


@unittest.skipUnless(shutil.which("node"), "node required")
class WorkForkGateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The hooks module is an ES module named .js; node loads it as one under .mjs.
        with tempfile.TemporaryDirectory() as directory:
            module = Path(directory) / "register.mjs"
            shutil.copyfile(GATE_DIR / "hooks" / "register.js", module)
            (Path(directory) / "package.json").write_text('{"type":"module"}', encoding="utf-8")
            shutil.copyfile(GATE_DIR / "hooks" / "texts.generated.js", Path(directory) / "texts.generated.js")
            result = subprocess.run(["node", str(HARNESS), str(module)], capture_output=True, text=True,
                                    encoding="utf-8", timeout=120, cwd=str(ROOT))
        if result.returncode != 0:
            raise AssertionError("harness failed: " + result.stderr[-2000:])
        cls.out = json.loads(result.stdout)

    def scenario(self, name):
        value = self.out[name]
        self.assertNotIn("error", value, value.get("error"))
        return value

    def test_first_shell_does_not_wait_for_work_binding(self):
        value=self.scenario('bind_after_714ms')
        self.assertTrue(value['nextCalled'],value)
        self.assertIsNone(value['deny'])
        self.assertEqual(0,value['elapsed'])

    def test_missing_or_stale_work_binding_never_vetoes_native_tools(self):
        for kind,value in self.scenario('delayed_binding_negative_cases').items():
            self.assertTrue(value['next'],(kind,value))
            self.assertIsNone(value.get('deny'))
            self.assertEqual(0,value['elapsed'])

    def test_worker_parallel_status_is_scoped_to_parent(self):
        value = self.scenario("worker_parallel_status_scope")
        scoped = {"scope": "claude:sess1", "hasHost": False, "denied": False}
        self.assertEqual(scoped, value["empty"])
        self.assertEqual(scoped, value["override"])
        # Status reads are read-only: any subagent gets the parent identity, so
        # an unclassified/resumed work fork or user subagent is not refused.
        self.assertEqual(scoped, value["unrelated"])
        self.assertEqual({"scope": None, "hasHost": False, "denied": True}, value["missing"])

    def test_subagent_status_reads_carry_parent_identity_without_host_fields(self):
        value = self.scenario("subagent_status_tools_identity")
        scoped = {"scope": "claude:sess1", "hasHost": False, "denied": False}
        for tool in ("work_status", "work_parallel_status", "work_proposal_status"):
            self.assertEqual(scoped, value[tool], tool)
        self.assertEqual({**scoped, "nextCalled": True}, value["unclassified"])
        self.assertEqual({"scope": "claude:sess1", "denied": False, "nextCalled": True}, value["sideProposal"])
        self.assertEqual({"denied": True, "nextCalled": False}, value["missing"])

    def test_fork_model_follows_lease_priority_from_the_first_request(self):
        value = self.scenario("fork_model_by_host_id")
        self.assertEqual("model-p2", value["first"])
        self.assertEqual("model-p2", value["second"])
        # Cached per agent: one status read for two steps.
        self.assertEqual(1, value["statusReads"])

    def test_fork_model_before_bind_uses_dispatch_name_and_effective_p0(self):
        self.assertEqual("model-p0", self.scenario("fork_model_pre_bind_by_dispatch_name")["first"])

    def test_fork_model_without_lease_is_retried_next_step(self):
        value = self.scenario("fork_model_unknown_lease_not_cached")
        self.assertEqual(ALIAS_MAIN, value["first"])
        self.assertEqual("model-p2", value["second"])

    def test_a_fork_resumed_after_restart_keeps_its_priority_model(self):
        # test1 2026-12-26: a resumed fork is listed without spawnedBy and ran on
        # main's model. A bound lease or ciel-work's spawn record keeps its slot.
        value = self.scenario("fork_model_resumed_fork_without_spawner")
        self.assertEqual("model-p2", value["byLease"])
        self.assertEqual("model-p0", value["bySpawn"])
        # Nothing proves the other one is a Work fork: its model and calls are untouched.
        self.assertEqual(ALIAS_MAIN, value["stranger"])
        self.assertTrue(value["strangerNext"])
        self.assertLessEqual(value["strangerReads"], 1)

    def test_rework_fork_before_bind_uses_its_replacement_lease_priority(self):
        self.assertEqual("model-p2", self.scenario("fork_model_rework_name_before_bind")["first"])

    def test_agents_a_worker_starts_use_the_workers_priority_model(self):
        # test1 2026-12-26: a P3 worker's Explore/general-purpose agents ran on main's model.
        value = self.scenario("fork_model_worker_children")
        self.assertEqual("model-p2", value["worker"])
        self.assertEqual("model-p2", value["listedChild"])
        self.assertEqual("model-p2", value["grandchild"])
        self.assertEqual("model-p2", value["spawnedChild"])
        # A definition's own model gets the session's alias form, not the upstream id.
        self.assertEqual("model-p2", value["namedModel"])
        # Main's own subagent keeps its model.
        self.assertEqual(ALIAS_MAIN, value["mainChild"])
        # Only the model is inherited: Work tool rules stay those of an ordinary subagent.
        self.assertTrue(value["childToolNext"])
        self.assertIsNone(value["childToolDeny"])
        self.assertEqual("model-side", value["sideChild"])
        # A direct-gateway session (no router alias seen) sends the upstream id.
        self.assertEqual("up-p2", value["directChild"])

    def test_side_fork_uses_side_model(self):
        self.assertEqual("model-side", self.scenario("fork_model_side")["first"])

    def test_gate_checker_uses_the_side_model_slot(self):
        # User 2026-12-05: the gate checker runs on work_side_intake_model.
        value = self.scenario("fork_model_checker_uses_side_slot")
        self.assertEqual("model-side", value["checker"])
        # A retry after that model failed keeps main's chosen model.
        self.assertEqual("ciel-runtime-p-chosen", value["retry"])
        # An SSE-prefixed actor is a side actor too.
        self.assertEqual("model-side", value["sse"])

    def test_side_retry_after_side_model_failure_uses_main_model(self):
        value = self.scenario("fork_model_side_retry_uses_main_model")
        self.assertEqual("ciel-runtime-p-chosen", value["withMain"])
        # No main model chosen: the inherited engine model, main's own, not model-side.
        self.assertEqual(ALIAS_MAIN, value["inherit"])
        # Still a side fork for every other gate rule.
        self.assertTrue(value["sideBashNext"])
        # Fresh-session side actor retry uses main's model the same way.
        self.assertEqual("ciel-runtime-p-chosen", value["freshWithMain"])
        self.assertEqual(ALIAS_MAIN, value["freshInherit"])

    def test_inherit_main_and_user_agents_keep_their_model(self):
        value = self.scenario("fork_model_inherit_and_others")
        self.assertEqual(ALIAS_MAIN, value["inherit"])
        self.assertEqual(ALIAS_MAIN, value["main"])
        self.assertEqual(ALIAS_MAIN, value["user"])
        self.assertEqual(ALIAS_MAIN, value["absent"])

    def test_direct_gateway_requests_get_the_upstream_id(self):
        self.assertEqual("up-p2", self.scenario("fork_model_direct_path_uses_upstream_id")["first"])

    def test_router_failure_keeps_engine_model_and_logs_no_text(self):
        value = self.scenario("fork_model_router_failure_keeps_model")
        self.assertEqual(ALIAS_MAIN, value["first"])
        self.assertTrue(value["logged"])
        self.assertFalse(value["leaked"])

    def test_main_model_applies_from_a_turns_first_step_and_holds_for_the_turn(self):
        value = self.scenario("main_model_turn_pinned")
        self.assertEqual(("ciel-runtime-p-chosen", "ciel-runtime-p-chosen"), (value["a0"], value["a1"]))
        # The next turn reads again; with no main model configured it keeps the engine's.
        self.assertEqual("ciel-runtime-p-main", value["b0"])
        self.assertEqual("up-chosen", value["direct"])
        self.assertEqual(3, value["statusReads"])

    def test_main_model_never_switches_mid_turn_and_failure_keeps_the_engine_model(self):
        value = self.scenario("main_model_midturn_and_failure")
        main = "ciel-runtime-p-main"
        self.assertEqual((main, main, 0), (value["mid"], value["mid2"], value["midReads"]))
        self.assertEqual((main, main, 1), (value["failed"], value["failedNext"], value["failedReads"]))
        self.assertTrue(value["logged"])
        self.assertFalse(value["leaked"])
        self.assertEqual("ciel-runtime-p-main", value["forkStep"])

    def test_package_has_exactly_one_hooks_module(self):
        manifest = json.loads((GATE_DIR / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual("ciel-work-gate", manifest["name"])
        hooks = json.loads((GATE_DIR / "hooks" / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(["./register.js"], hooks["modules"])

    def test_work_fork_native_stop_is_not_held_by_bookkeeping(self):
        row=self.scenario('work_fork_exit_contract')
        for key in ('first','repeated','unrelated','submitted','parked','unavailable'):
            self.assertEqual({},row[key],key)

    def test_native_fork_write_does_not_depend_on_either_goal_phase(self):
        row=self.scenario('independent_goal_phase')
        for key in ('executing','planning','mismatch'):
            self.assertIsNone(row[key]['deny'],row)

    def test_gate_version_literal(self):
        source = (GATE_DIR / "hooks" / "register.js").read_text(encoding="utf-8")
        self.assertEqual(["1"], re.findall(r"^const GATE_VERSION = '([^']+)'$", source, re.M))

    def test_only_one_place_reads_a_router_credential(self):
        source = (GATE_DIR / "hooks" / "register.js").read_text(encoding="utf-8")
        self.assertEqual(1, source.count("$.env.get("))
        self.assertEqual(1, source.count("CIEL_RUNTIME_WORK_PARALLEL_HOST_TOKEN"))
        self.assertNotIn("$.env.set(", source)
        self.assertNotIn("$.fs.", source)

    def test_agents_outside_scope_are_untouched(self):
        main = self.scenario("main_write_passes")
        self.assertTrue(main["nextCalled"])
        self.assertIsNone(main["deny"])
        self.assertEqual(0, main["routerCalls"])
        user = self.scenario("user_subagent_passes")
        self.assertTrue(user["callNext"])
        self.assertTrue(user["checkNext"])
        self.assertEqual(0, user["routerCalls"])
        model_fork = self.scenario("model_dispatched_fork_passes")
        self.assertTrue(model_fork["nextCalled"])
        self.assertEqual(0, model_fork["routerCalls"])

    def test_side_actor_cannot_write_the_work_board(self):
        # Andy 2026-11-26 14:05:59Z: a side actor's own work_node_update replaced
        # n2459's progress and erased the 161117 complaint recorded there.
        value = self.scenario("side_actor_board_write_denied")
        for tool, result in value["writes"].items():
            self.assertFalse(result["next"], tool)
            self.assertIsNotNone(result["deny"], tool)
            self.assertTrue(result["deny"].startswith("Ciel Work side gate: "), tool)
            self.assertIn(tool, result["deny"])
            self.assertIn("decision", result["deny"])
        self.assertTrue(value["checkNext"])
        self.assertIsNone(value["checkDeny"])
        self.assertTrue(value["bash"]["next"])
        self.assertIsNone(value["bash"]["deny"])
        for key in ("fileWrite", "externalWrite", "directReply"):
            self.assertTrue(value[key]["next"], key)
            self.assertIsNone(value[key]["deny"], key)
        for key in ("status", "parallelStatus", "proposalStatus", "codeRead", "codeSearch", "walkie"):
            self.assertTrue(value[key]["next"], key)
            self.assertIsNone(value[key]["deny"], key)
        # The rule needs no router read.
        self.assertEqual(0, value["routerCalls"])

    def test_side_actor_work_api_roles_do_not_limit_native_tools(self):
        side = self.scenario("side_actor_passes")
        self.assertTrue(side["bashNext"])
        # A side actor's own work_side_resolve is a board write (side default
        # instruction: no work_* create/update/execute/report/handoff/resolve).
        self.assertFalse(side["resolveNext"])
        self.assertEqual(0, side["routerCalls"])
        self.assertTrue(self.scenario("side_actor_by_row_after_reload")["bashNext"])
        named = self.scenario("named_side_shape_is_work_fork")
        self.assertTrue(named["nextCalled"])
        self.assertIsNone(named["deny"])

    def test_prebind_tools_pass_without_lease_reads(self):
        value=self.scenario('prebind_write_and_bash_denied_after_one_reread')
        self.assertTrue(value['writeNext'])
        self.assertTrue(value['bashNext'])
        self.assertIsNone(value['writeDeny'])
        self.assertIsNone(value['bashDeny'])
        self.assertEqual(0,value['routerAfterWrite'])
        self.assertEqual(0,value['decisionLogs'])
        self.assertFalse(value['logLeaksToken'])

    def test_bind_seen_on_the_reread_allows(self):
        value = self.scenario("bind_seen_on_reread_allows")
        self.assertIsNone(value["deny"])
        self.assertTrue(value["nextCalled"])
        self.assertEqual([], value["routerCalls"])

    def test_reads_and_worker_report_pass_and_host_field_is_dropped(self):
        value = self.scenario("reads_and_worker_tools")
        self.assertTrue(value["readNext"])
        # Deferred tool discovery is how a fork loads work_parallel_report.
        self.assertTrue(value["discoveryNext"])
        self.assertEqual(0, value["routerAfterRead"])
        self.assertTrue(value["reportNext"])
        self.assertTrue(value["reportHostDropped"])
        self.assertTrue(value["reportKept"])

    def test_board_router_and_orchestration_tools_are_denied(self):
        value=self.scenario('denied_router_and_orchestration_tools')
        for tool,row in value['rows'].items():
            protected=tool.startswith('mcp__ciel-runtime-router__work_')
            self.assertEqual(protected,row['denied'],tool)
            self.assertEqual(not protected,row['nextCalled'],tool)
        self.assertEqual(0,value['routerCalls'])

    def test_worker_can_send_a_question_to_main(self):
        self.assertEqual({"main": True, "policy": True, "peerDenied": False}, self.scenario("worker_message_to_main"))

    def test_file_targets_remain_under_native_permissions(self):
        value=self.scenario('bound_writes_confined')
        for key,result in value.items():
            self.assertEqual('allowed',result,key)

    def test_worktree_projection_cases(self):
        for key,result in self.scenario('worktree_projection_cases').items():
            self.assertEqual('allowed',result,key)
        row=self.scenario('spawn_cwd_cross_check')
        self.assertIsNone(row['deny'])
        self.assertTrue(row['correctDispatch'])

    def test_board_phase_does_not_gate_native_tools(self):
        for key,result in self.scenario('board_phase').items():
            self.assertEqual('allowed',result,key)

    def test_native_call_does_not_require_active_work_lease(self):
        row=self.scenario('lease_moved_on')
        self.assertIsNone(row['deny'])
        self.assertEqual(0,row['routerCalls'])

    def test_unreadable_work_state_is_not_a_native_veto(self):
        value=self.scenario('state_unreadable')
        self.assertIsNone(value['bashDeny'])
        self.assertFalse(value['leaksRouterText'])
        self.assertTrue(value['readNext'])
        self.assertIsNone(value['noTokenDeny'])
        self.assertEqual(0,value['noTokenRouterCalls'])
        self.assertTrue(self.scenario('classification_unreadable_leaves_alone')['nextCalled'])

    def test_every_name_ciel_work_gives_is_recognized(self):
        value=self.scenario('recognized_names')
        self.assertEqual(4,len(value))
        for name,deny in value.items():
            self.assertIsNone(deny,name)

    def test_unrecognized_ciel_work_fork_is_a_work_fork(self):
        value=self.scenario('unrecognized_name')
        self.assertIsNone(value['deny'])
        self.assertIsNone(value['unnamedDeny'])

    def test_work_fork_native_agent_spawn_is_not_vetoed(self):
        value=self.scenario('agent_spawn_rules')
        self.assertIsNone(value['deny'])
        self.assertTrue(value['forkNext'])
        self.assertEqual('k2',value['mainAgent'])
        self.assertTrue(value['mainNext'])
        self.assertTrue(value['engineSpawnNotRecorded'])

    def test_presence_probe_answers_only_ciel_work_queries(self):
        value = self.scenario("presence_probe")
        self.assertEqual({"decision": "ask", "reason": "ciel-work-gate 1 " + "ab" * 16}, value["ask"])
        self.assertFalse(value["askNext"])
        self.assertTrue(value["engineNext"])
        self.assertTrue(value["realCallNext"])
        self.assertTrue(value["badNonceNext"])
        self.assertEqual(0, value["routerCalls"])

    def test_tool_check_reuses_the_tool_call_decision(self):
        value=self.scenario('check_reuses_call_decision')
        self.assertEqual(value['afterCall'],value['afterCheck'])
        self.assertTrue(value['checkNext'])
        self.assertEqual('allow',value['directDecision']['decision'])

    def test_paged_state_is_verified(self):
        value=self.scenario('paged_state')
        self.assertIsNone(value['deny'])
        self.assertTrue(value['nextCalled'])
        self.assertEqual(0,value['nativePages'])
        self.assertEqual(2,value['pageCalls'])
        self.assertEqual('model-p2',value['model'])
        self.assertEqual(ALIAS_MAIN,value['tamperedModel'])
        self.assertTrue(value['tamperLogged'])

    def test_missing_work_gate_catches_preserve_native_defaults(self):
        value=self.scenario('catch_handlers')
        self.assertIsNone(value['forFork'])
        self.assertTrue(value['forOtherNext'])
        self.assertEqual('allow',value['checkFork']['decision'])
        self.assertTrue(value['checkMainNext'])
        self.assertFalse(value['spawnCatch'])

    def test_recovery_instruction_is_managed_at_runtime(self):
        self.assertIsNone(self.scenario('managed_recovery_override')['deny'])

    def test_gate_requests_narrow_unpaged_projections(self):
        value = self.scenario("narrow_gate_projections")
        self.assertIsNone(value["leaseCall"])
        self.assertIsNone(value["statusCall"])
        self.assertEqual("gate", (value["mainModelCall"] or {}).get("projection"))
        self.assertTrue((value["mainModelCall"] or {}).get("models_only"))
        self.assertEqual("gate", (value["forkModelCall"] or {}).get("projection"))
        self.assertTrue((value["forkModelCall"] or {}).get("for_model"))
        self.assertEqual("gate", (value["sideModelCall"] or {}).get("projection"))
        self.assertTrue((value["sideModelCall"] or {}).get("models_only"))

    def test_gate_recovers_from_transient_router_disconnect(self):
        value = self.scenario("transient_router_disconnect_recovers")
        self.assertTrue(value["nextCalled"], value)
        self.assertIsNone(value["deny"], value)
        self.assertEqual(2, value["attempts"], value)
        self.assertEqual(1, value["connects"], value)


if __name__ == "__main__":
    unittest.main()
