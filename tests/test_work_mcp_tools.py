import hashlib
import copy
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from ciel_runtime_support import work_mcp_tools as m
from ciel_runtime_support.channel_mcp_tools import channel_mcp_tool_schemas
from ciel_runtime_support.work_plan_store import WorkPlanStore


class WorkMcpToolsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="work-mcp-test-")
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.store = WorkPlanStore(self.directory / "work-plan.json")
        self.config = {}

    def call(self, name, **args):
        def respond(request_id, text, is_error=False):
            return {"id": request_id, "text": text, "error": is_error}
        args.setdefault("session_id", "claude:test-session")
        return m.dispatch_work_tool(7, name, args, load_config=lambda: self.config,
                                   state_dir=self.directory, respond=respond, store=self.store)

    def plan(self):
        response = self.call("work_plan_set", goal="goal", children=[
            {"title": "phase", "children": [{"title": "one"}, {"title": "two"}]}])
        self.assertFalse(response["error"], response)
        return self.store.read()

    def test_child_root_id_names_the_item_read_and_its_goal(self):
        doc = self.plan()
        goal, child = doc["nodes"][0]["id"], doc["nodes"][2]["id"]
        refused = self.call("work_status", root_id=child)
        self.assertTrue(refused["error"], refused)
        self.assertIn(f"item_id='{child}'", refused["text"])
        self.assertIn(f"root_id='{goal}'", refused["text"])
        self.assertFalse(self.call("work_status", item_id=child)["error"])

    def test_progress_update_preserves_execution_approval(self):
        doc = self.plan()
        execute = self.call("work_execute", expected_version=doc["version"])
        self.assertFalse(execute["error"], execute)
        running = self.store.read()
        result = self.call("work_node_update", id="n3", progress="tests passed", expected_version=running["version"])
        self.assertFalse(result["error"], result)
        updated = self.store.read()
        self.assertEqual("executing", updated["phase"])
        self.assertEqual("tests passed", next(n for n in updated["nodes"] if n["id"] == "n3")["progress"])

    def test_a_scope_edit_that_returns_the_goal_to_planning_says_so(self):
        # Andy_Main 2026-11-27 (n2976 14:52Z): a note edit returned the executing
        # goal to planning, no fork was assigned, and the update reply said only
        # "Updated n2976": nothing told main the goal now waits for work_execute.
        doc = self.plan()
        self.assertFalse(self.call("work_execute", expected_version=doc["version"])["error"])
        running = self.store.read()
        result = self.call("work_node_update", id="n3", note="widen the scope", expected_version=running["version"])
        self.assertFalse(result["error"], result)
        self.assertEqual("planning", self.store.read()["phase"])
        self.assertIn("PLANNING:", result["text"])
        self.assertIn("n1", result["text"])
        self.assertIn("work_execute", result["text"])
        # Test1 2026-12-18: the reply also listed the "Next runnable item" and
        # main ran it itself; the exact execute call is named for this goal.
        self.assertIn("work_execute(root_id=n1)", result["text"])
        # A progress note keeps approval and says nothing about planning.
        again = self.call("work_execute", expected_version=self.store.read()["version"])
        self.assertFalse(again["error"], again)
        kept = self.call("work_node_update", id="n3", progress="ran", expected_version=self.store.read()["version"])
        self.assertNotIn("PLANNING:", kept["text"])

    def test_status_json_parallel_block_is_this_conversations(self):
        # Andy_Main 2026-11-27 17:2xZ: work_status(format=json) said
        # runtime=codex and unfinished=0 for every priority while
        # work_parallel_status said runtime=claude, P1 unfinished=58: the block
        # was projected for an empty conversation identity.
        from unittest.mock import patch
        import ciel_runtime_support.runtime_paths as rp
        self.plan()
        with patch.object(rp, "CONFIG_DIR", self.directory):
            result = self.call("work_status", format="json")
        self.assertFalse(result["error"], result)
        parallel = json.loads(result["text"])["parallel"]
        self.assertEqual("claude", parallel["runtime"])

    def test_status_reads_at_capacity_without_admitting_another_fork(self):
        from ciel_runtime_support import runtime_paths as rp
        from ciel_runtime_support.channel_mcp_tools import ChannelMcpRuntimeServices, dispatch_channel_mcp_tool
        from ciel_runtime_support.work_parallel_mcp import ledger, process_identity
        from ciel_runtime_support.work_plan_store import session_work_plan_store

        scope = "claude:capacity-fixture"
        token = "test-host-token-" * 3
        config = {"work_mode": True, "work_parallel_total": 2, "work_parallel_host": {"token": token}}
        services = SimpleNamespace(runtime=ChannelMcpRuntimeServices(load_config=lambda: config))
        host = {"token": token, "fork": True, "session_pid": os.getpid(),
                "session_process_identity": process_identity(os.getpid())}

        def call(name, **args):
            return dispatch_channel_mcp_tool(7, {"name": name, "arguments": {"session_id": scope, **args}},
                                             services)["result"]

        def ok(name, **args):
            result = call(name, **args)
            self.assertFalse(result["isError"], (name, result))
            return result["content"][0]["text"]

        def add_approved(priority, title):
            ok("work_plan_set", goal=title, priority=priority,
               children=[{"title": "phase", "children": [{"title": "task"}]}])
            root = next(n for n in board.read()["nodes"] if n["title"] == title)
            ok("work_execute", root_id=root["id"], user_confirmed=True)

        with patch.multiple(rp, CONFIG_DIR=self.directory, WORKSPACE_STATE_DIR=self.directory,
                            ROUTER_INSTANCE_DIR=self.directory):
            board = session_work_plan_store(self.directory, scope)
            forks = ledger(config)
            forks.configure({"enabled": True, "priority_limits": {"P2": 1, "P3": 1}},
                            capability_ready=True, expected_version=0)
            for priority in ("P2", "P3"):
                add_approved(priority, f"Running {priority}")
                assignment = json.loads(ok("work_parallel_event", event="reserve_next", _host=host,
                                           expected_version=forks.read()["version"]))
                self.assertEqual(priority, assignment["priority"])
                ok("work_parallel_event", event="bind", lease_id=assignment["lease_id"],
                   expected_version=assignment["version"],
                   _host={**host, "host_id": "fixture-agent-" + priority})
            add_approved("P2", "Queued P2")
            add_approved("P3", "Queued P3")

            version = forks.read()["version"]
            self.assertIn("Running P2", ok("work_status", format="text"))
            display = json.loads(ok("work_status", format="json", projection="display"))
            self.assertEqual("display", display["projection"])
            for name, args in (("work_status", {"format": "json"}),
                               ("work_parallel_status", {}),
                               ("work_parallel_status", {"_host": host})):
                with self.subTest(name=name, host="_host" in args):
                    text = ok(name, **args)
                    snapshot = json.loads(text)
                    if page := snapshot.get("paged"):
                        text = "".join(json.loads(ok("work_host_page", _host=host, id=page["id"], part=i))["text"]
                                       for i in range(page["parts"]))
                        self.assertEqual(page["id"], hashlib.sha256(text.encode("utf-8")).hexdigest())
                        snapshot = json.loads(text)
                    parallel = snapshot.get("parallel", snapshot)
                    self.assertEqual(version, parallel["version"])
                    self.assertEqual(2, parallel["total_limit"])
                    self.assertEqual(1, parallel["active_by_priority"]["P2"])
                    self.assertEqual(1, parallel["active_by_priority"]["P3"])
            self.assertEqual(version, json.loads(ok("work_parallel_status", _host=host,
                                                   projection="version"))["version"])

            def refused(expected):
                result = call("work_parallel_event", event="reserve_next", _host=host, expected_version=version)
                self.assertTrue(result["isError"], result)
                self.assertEqual(expected, result["content"][0]["text"].splitlines()[0])
                self.assertEqual(version, forks.read()["version"])

            refused("active slot capacity reached for P2 (1/1), P3 (1/1)")
            # A queued item with a free priority slot hits only the total cap.
            add_approved("P4", "Queued P4")
            refused("total P1-P5 fork capacity reached (2/2)")

    def test_node_update_schema_is_visible_to_claude_code(self):
        schema = next(tool['inputSchema'] for tool in m.work_tool_schemas()
                      if tool['name'] == 'work_node_update')
        self.assertFalse({'anyOf', 'oneOf', 'allOf'} & schema.keys())
        self.assertEqual(['id'], schema['required'])
        self.assertEqual('boolean', schema['properties']['clear_wait']['type'])

    def test_update_with_only_id_and_version_is_rejected_without_mutation(self):
        doc = self.plan()
        result = self.call('work_node_update', id='n3', expected_version=doc['version'])
        self.assertTrue(result['error'])
        self.assertIn('NO CHANGE:', result['text'])
        self.assertIn("clear_wait=true", result["text"])
        self.assertEqual(doc, self.store.read())

    def test_unchanged_update_reports_real_version_and_guessed_next_is_named(self):
        # Walkie 2026-11-07 17:43: a repeated identical update kept version 1706,
        # the next call guessed 1707 and every second call failed as a conflict.
        doc = self.plan()
        version = doc['version']
        first = self.call('work_node_update', id='n3', evidence='same', expected_version=version)
        self.assertIn(f'Version: {version + 1} ', first['text'])
        repeat = self.call('work_node_update', id='n3', evidence='same', expected_version=version + 1)
        self.assertFalse(repeat['error'], repeat)
        self.assertIn(f'NO CHANGE: n3 already had these values; version {version + 1} is unchanged', repeat['text'])
        self.assertIn(f'Version: {version + 1} ', repeat['text'])
        replay_guessed = self.call('work_node_update', id='n3', evidence='same', expected_version=version + 2)
        self.assertFalse(replay_guessed['error'], replay_guessed)
        self.assertIn(f'NO CHANGE: n3 already had these values; version {version + 1} is unchanged', replay_guessed['text'])
        guessed = self.call('work_node_update', id='n3', evidence='other', expected_version=version + 2)
        self.assertTrue(guessed['error'])
        self.assertIn(f'expected_version {version + 2} was never issued; the current version is {version + 1}', guessed['text'])
        self.assertEqual(version + 1, self.store.read()['version'])
        replay_stale = self.call('work_node_update', id='n3', evidence='same', expected_version=version)
        self.assertFalse(replay_stale['error'], replay_stale)
        stale = self.call('work_node_update', id='n3', evidence='other', expected_version=version)
        self.assertIn('the plan changed', stale['text'])

    def test_clear_wait_true_clears_a_wait_without_an_empty_string(self):
        # Andy, Celly 2026-11-19: GPT-family models reasoned "send waiting_on
        # empty" but every call arrived as id/expected_version only (Andy 134,
        # Celly 645 empty updates); no GPT call in either transcript carried "".
        self.plan()
        self.call('work_execute')
        self.call('work_node_update', id='n3', waiting_on='review')
        self.assertIn('clear_wait=true', self.call('work_node_update', id='n3', evidence='x')['text'])
        empty = self.call('work_node_update', id='n3', expected_version=self.store.read()['version'])
        self.assertTrue(empty['error'])
        self.assertIn('clear_wait=true', empty['text'])
        version = self.store.read()['version']
        cleared = self.call('work_node_update', id='n3', clear_wait=True, expected_version=version)
        self.assertFalse(cleared['error'], cleared)
        self.assertEqual('', next(n for n in self.store.read()['nodes'] if n['id'] == 'n3')['waiting_on'])
        self.assertIn('waiting_on is empty on this node', cleared['text'])
        # Legacy waiting_on="" still clears; clear_wait=false alone is no mutation.
        self.call('work_node_update', id='n3', waiting_on='review again')
        self.assertFalse(self.call('work_node_update', id='n3', waiting_on='')['error'])
        self.assertTrue(self.call('work_node_update', id='n3', clear_wait=False)['error'])
        conflict = self.call('work_node_update', id='n3', clear_wait=True, waiting_on='other')
        self.assertTrue(conflict['error'])
        self.assertIn('conflicts', conflict['text'])
        self.assertTrue(self.call('work_node_update', id='n3', clear_wait='yes')['error'])

    def test_update_evidence_explicitly_reports_wait_not_cleared(self):
        self.plan()
        self.call('work_execute')
        self.call('work_node_update', id='n3', waiting_on='review')
        response = self.call('work_node_update', id='n3', evidence='claimed resumed')
        self.assertIn('WAITING:', response['text'])
        self.assertIn('Evidence/notes do NOT clear a wait', response['text'])
        self.assertIn('clear_wait=true', response['text'])
        self.assertEqual('review', next(n for n in self.store.read()['nodes'] if n['id'] == 'n3')['waiting_on'])
        response = self.call('work_node_update', id='n3', waiting_on='')
        self.assertIn('waiting_on is empty on this node', response['text'])

    def test_real_dispatch_isolates_conversations_and_preserves_resume(self):
        def call(session_id, name, **args):
            return m.dispatch_work_tool(7, name, {"session_id": session_id, **args},
                load_config=lambda: {}, state_dir=self.directory,
                respond=lambda request_id, text, is_error=False: {"text": text, "error": is_error})
        a = "claude:conversation-a"
        b = "claude:conversation-b"
        self.assertFalse(call(a, "work_plan_set", goal="A private goal", children=[
            {"title": "phase", "children": [{"title": "A step"}]}])["error"])
        self.assertFalse(call(a, "work_execute")["error"])
        snap_a = json.loads(call(a, "work_status", format="json")["text"])
        snap_b = json.loads(call(b, "work_status", format="json")["text"])
        self.assertEqual(snap_a["phase"], "executing")
        self.assertIsNone(snap_b["active_root"])
        self.assertEqual(snap_b["phase"], "planning")
        self.assertTrue(call(b, "work_node_remove", id=snap_a["active_root"]["id"])["error"])
        self.assertEqual(json.loads(call(a, "work_status", format="json")["text"]), snap_a)
        for identity in (None, "", "claude:../escape"):
            self.assertTrue(call(identity, "work_status", format="json")["error"])

    def test_codex_native_metadata_overrides_model_session_id(self):
        def call(metadata, name, **args):
            return m.dispatch_work_tool(7, name, args, metadata=metadata,
                load_config=lambda: {}, state_dir=self.directory,
                respond=lambda request_id, text, is_error=False: {"text": text, "error": is_error})
        self.assertFalse(call({"sessionId": "root-a", "threadId": "child-a"}, "work_plan_set",
                              goal="native A", session_id="claude:forged")["error"])
        a = json.loads(call({"sessionId": "root-a", "threadId": "other-child"}, "work_status", format="json")["text"])
        b = json.loads(call({"sessionId": "root-b"}, "work_status", format="json")["text"])
        self.assertEqual(a["active_root"]["title"], "native A")
        self.assertIsNone(b["active_root"])
        for metadata, args in (({}, {"session_id": "codex:root-a"}),
                               ({"sessionId": ""}, {"session_id": "claude:forged"}),
                               ({"sessionId": "../escape"}, {})):
            self.assertTrue(call(metadata, "work_status", **args)["error"])

    def test_worker_capability_resolves_read_only_status_without_session_id(self):
        from unittest.mock import patch
        from ciel_runtime_support import work_parallel_mcp as parallel
        from ciel_runtime_support import work_workflow_tools
        from ciel_runtime_support.work_parallel import hash_worker_token
        self.plan()
        token = "worker-capability-fixture"

        class _Ledger:
            def read(self):
                return {"leases": {"lease-1": {"id": "lease-1", "scope": "claude:test-session",
                                               "state": "running",
                                               "report_hash": hash_worker_token(token)}}}

        def call(name, **args):
            return m.dispatch_work_tool(7, name, args, load_config=lambda: {}, state_dir=self.directory,
                store=self.store,
                respond=lambda request_id, text, is_error=False: {"text": text, "error": is_error})

        with patch.object(parallel, "ledger", return_value=_Ledger()):
            status = call("work_status", lease_id="lease-1", worker_token=token)
            self.assertFalse(status["error"], status)
            self.assertIn("goal", status["text"].lower())
            refused = call("work_status", lease_id="lease-1", worker_token="wrong")
            self.assertTrue(refused["error"])
            self.assertIn("conversation identity is unavailable", refused["text"])
            with patch.object(parallel, "run", return_value='{"ok":true}') as run:
                parallel_status = call("work_parallel_status", lease_id="lease-1", worker_token=token)
                self.assertFalse(parallel_status["error"], parallel_status)
                self.assertEqual("claude:test-session", run.call_args.args[3])
            with patch.object(work_workflow_tools, "dispatch", return_value={"ok": True}) as dispatch:
                proposal = call("work_proposal_status", lease_id="lease-1", worker_token=token)
                self.assertFalse(proposal["error"], proposal)
                self.assertEqual("claude:test-session", dispatch.call_args.args[4])

    def test_schema_on_off(self):
        expected = set(m.WORK_TOOL_NAMES)
        self.assertEqual({s["name"] for s in m.work_tool_schemas()}, expected)
        self.assertEqual(len(m.work_tool_schemas()), len(expected))
        for config, enabled in (({}, True), ({"work_mode": True}, True), ({"work_mode": False}, False)):
            with self.subTest(config=config):
                names = {s["name"] for s in channel_mcp_tool_schemas(lambda: config)}
                self.assertEqual(names & expected, expected if enabled else {"work_mode_set", "work_live_settings", "work_side_intake", "work_side_settings", "work_side_drain", "work_side_status", "work_side_claim", "work_side_understanding", "work_side_resolve", "work_side_fail", "work_side_fallback", "work_side_ack", "work_side_reply", "work_side_wake", "work_side_handoff", "work_side_renew", "work_side_retry_reply", "work_side_code_read", "work_side_code_search", "work_host_page", "work_side_discard_failed", "work_side_texts"})
        self.assertFalse({s["name"] for s in channel_mcp_tool_schemas()} & expected)
        switch = next(s for s in m.work_tool_schemas(enabled=False) if s["name"] == "work_mode_set")
        self.assertEqual(switch["inputSchema"]["required"], ["enabled"])
        self.assertEqual(switch["inputSchema"]["properties"]["enabled"]["type"], "boolean")

    def test_work_mode_set_switches_the_menu_setting_and_keeps_plans(self):
        self.plan()
        plan_bytes = self.store.path.read_bytes()
        saved = []

        def save_config(config):
            saved.append(config)
            self.config = dict(config)

        def call(name, save=True, **args):
            return m.dispatch_work_tool(7, name, {"session_id": "claude:test-session", **args},
                load_config=lambda: dict(self.config), state_dir=self.directory, store=self.store,
                respond=lambda request_id, text, is_error=False: {"text": text, "error": is_error},
                save_config=save_config if save else None)

        off = call("work_mode_set", enabled=False)
        self.assertFalse(off["error"], off)
        self.assertIn("now off", off["text"])
        self.assertIs(self.config["work_mode"], False)
        self.assertTrue(call("work_plan_set", goal="refused while off")["error"])
        self.assertIs(json.loads(call("work_status", format="json")["text"])["enabled"], False)
        self.assertIn("already off", call("work_mode_set", enabled=False)["text"])
        self.assertEqual(len(saved), 1)
        on = call("work_mode_set", enabled=True)
        self.assertFalse(on["error"], on)
        self.assertIn("now on", on["text"])
        self.assertIs(self.config["work_mode"], True)
        self.assertIs(json.loads(call("work_status", format="json")["text"])["enabled"], True)
        self.assertEqual(self.store.path.read_bytes(), plan_bytes)
        for bad in ("false", 0, 1, None):
            with self.subTest(bad=bad):
                self.assertTrue(call("work_mode_set", enabled=bad)["error"])
        self.assertTrue(call("work_mode_set", save=False, enabled=False)["error"])
        self.assertEqual(len(saved), 2)
        self.assertIs(self.config["work_mode"], True)

    def test_off_never_accesses_store(self):
        self.config = {"work_mode": False}
        self.store = Mock()
        for name in m.WORK_TOOL_NAMES:
            self.assertTrue(self.call(name)["error"])
        response = self.call("work_status", format="json")
        self.assertFalse(response["error"])
        self.assertFalse(json.loads(response["text"])["enabled"])
        self.assertEqual(self.store.mock_calls, [])

    def test_waiting_active_can_select_exact_queued_candidate_with_cas_and_new_approval(self):
        doc = self.plan()
        root = doc["active_root"]
        self.assertFalse(self.call("work_execute")["error"])
        self.assertFalse(self.call("work_node_add", title="queue", children=[
            {"title": "queue phase", "children": [{"title": "queue step"}]}])["error"])
        queued = self.store.read()["nodes"][-3]["id"]
        for n in doc["nodes"]:
            if n["title"] in ("one", "two"):
                self.assertFalse(self.call("work_node_update", id=n["id"], waiting_on="review")["error"])
        before = self.store.read()
        stale = self.call("work_select", root_id=queued, expected_version=before["version"] - 1)
        self.assertTrue(stale["error"])
        self.assertEqual(self.store.read(), before)
        self.assertFalse(self.call("work_select", root_id=queued, expected_version=before["version"])["error"])
        after = self.store.read()
        self.assertEqual((after["active_root"], after["phase"]), (queued, "planning"))
        prior = next(n for n in after["nodes"] if n["id"] == root)
        self.assertEqual(prior["phase"], "executing")
        self.config["work_plan_approval_ask"] = True
        pending = self.call("work_execute")
        self.assertFalse(pending["error"], pending)
        self.assertIn("confirmation", pending["text"])
        self.assertEqual(self.store.read(), after)

    def test_json_status(self):
        doc = self.plan()
        response = self.call("work_status", format="json")
        snap = json.loads(response["text"])
        self.assertEqual(response["id"], 7)
        self.assertEqual((snap["enabled"], snap["phase"], snap["approval"]), (True, "planning", "auto"))
        self.assertEqual((snap["version"], snap["total"], snap["done"]), (doc["version"], 2, 0))
        self.assertEqual(snap["next"]["path"], ["goal", "phase", "one"])
        self.assertIn("goal", self.call("work_status")["text"])

    def test_detail_is_opt_in_read_only_and_active_goal_only(self):
        doc = self.plan()
        root = doc["active_root"]
        leaf = doc["nodes"][-1]["id"]
        self.call("work_node_update", id=leaf, note="Inspect this", status="done", evidence="Verified output")
        self.call("work_node_add", title="other private goal", children=[{"title": "other step"}])
        self.call("work_select", root_id=root)
        before = self.store.read()
        self.assertNotIn("nodes", json.loads(self.call("work_status", format="json")["text"]))
        detail = json.loads(self.call("work_status", format="json", detail=True)["text"])
        self.assertEqual(len(detail["nodes"]), len(doc["nodes"]))
        node = next(n for n in detail["nodes"] if n["id"] == leaf)
        self.assertEqual((node["note"], node["evidence"]), ("Inspect this", "Verified output"))
        self.assertEqual(self.store.read(), before)
        # Detail nodes stay with the active goal; the queued goal appears only as a queue entry.
        self.assertNotIn("other", json.dumps(detail["nodes"]))
        self.assertEqual([q["title"] for q in detail["queue"]], ["other private goal"])

    def test_auto_execute_and_replan(self):
        self.plan()
        self.assertFalse(self.call("work_execute")["error"])
        self.assertEqual(self.store.read()["phase"], "executing")
        version = self.store.read()["version"]
        self.assertIn("already", self.call("work_execute")["text"])
        self.assertEqual(self.store.read()["version"], version)
        self.assertFalse(self.call("work_replan", reason="changed")["error"])
        self.assertEqual(self.store.read()["phase"], "planning")

    def test_ask_requires_literal_true(self):
        self.config = {"work_plan_approval_ask": True}
        self.plan()
        before = self.store.read()
        for confirmed in (None, False, "true", 1):
            with self.subTest(confirmed=confirmed):
                response = self.call("work_execute", user_confirmed=confirmed)
                self.assertFalse(response["error"], response)
                self.assertIn("confirmation", response["text"])
                self.assertEqual(self.store.read(), before)
        self.assertEqual(json.loads(self.call("work_status", format="json")["text"])["approval"], "ask")
        self.assertFalse(self.call("work_execute", user_confirmed=True)["error"])
        self.assertEqual(self.store.read()["phase"], "executing")

    def test_execute_rejects_empty_and_shallow(self):
        self.assertTrue(self.call("work_execute")["error"])
        self.call("work_plan_set", goal="shallow", children=[{"title": "phase"}])
        before = self.store.read()
        self.assertTrue(self.call("work_execute", user_confirmed=True)["error"])
        self.assertEqual(self.store.read(), before)

    def test_side_drain_preserves_status_mail_for_classification(self):
        from ciel_runtime_support.side_intake_inbox import SideIntakeInbox
        from ciel_runtime_support.side_intake_service import receive
        self.config={'work_mode':True,'work_side_intake':{'enabled':True},
                     'work_parallel_host':{'token':'x'*40}}
        inbox=SideIntakeInbox(self.directory,'claude:test-session')
        receive(self.directory,'claude:test-session','what is the current status?','status',admit=False)
        result=self.call('work_side_drain',limit=10,_host={'token':'x'*40})
        self.assertFalse(result['error'],result)
        self.assertEqual(1,len(inbox.pending()))
        self.assertEqual([],self.store.read()['nodes'])

    def test_add_remove_update_completion(self):
        doc = self.plan()
        phase = doc["nodes"][1]["id"]
        response = self.call("work_node_add", parent_id=phase, title="three", children=[{"title": "nested"}])
        self.assertFalse(response["error"], response)
        added = self.store.read()["nodes"][-2]["id"]
        self.assertFalse(self.call("work_node_remove", id=added)["error"])
        self.assertEqual(len(self.store.read()["nodes"]), 4)
        self.call("work_execute")
        for leaf in doc["nodes"][2:]:
            response = self.call("work_node_update", id=leaf["id"], status="done", evidence="verified")
            self.assertFalse(response["error"], response)
        snap = json.loads(self.call("work_status", format="json")["text"])
        self.assertEqual((snap["phase"], snap["done"], snap["total"], snap["next"]), ("planning", 2, 2, None))
        self.assertIn("Every step", response["text"])
        self.assertTrue(self.call("work_execute")["error"])

    def test_replace_select(self):
        root = self.plan()["active_root"]
        self.call("work_node_add", title="other")
        self.assertFalse(self.call("work_select", root_id=root)["error"])
        self.assertFalse(self.call("work_plan_set", goal="revised", root_id=root,
                                  children=[{"title": "new"}])["error"])
        self.assertEqual(len(self.store.read()["nodes"]), 3)
        self.assertEqual(self.store.read()["active_root"], root)

    def test_independent_request_queues_and_activates_after_the_active_goal(self):
        doc = self.plan()
        root = doc["active_root"]
        self.assertFalse(self.call("work_execute")["error"])
        queued = self.call("work_plan_set", goal="2. next request",
                           children=[{"title": "p", "children": [{"title": "s"}]}])
        self.assertIn(f"queued behind the active goal {root}", queued["text"])
        added = self.call("work_node_add", title="3. later request")
        self.assertIn(f"queued behind the active goal {root}", added["text"])
        snap = json.loads(self.call("work_status", format="json")["text"])
        self.assertEqual((snap["active_root"]["id"], snap["phase"]), (root, "executing"))
        self.assertEqual([q["title"] for q in snap["queue"]], ["2. next request", "3. later request"])
        for leaf in doc["nodes"][2:]:
            response = self.call("work_node_update", id=leaf["id"], status="done", evidence="verified")
        self.assertIn("next queued goal", response["text"])
        snap = json.loads(self.call("work_status", format="json")["text"])
        self.assertEqual((snap["active_root"]["title"], snap["phase"]), ("2. next request", "planning"))
        self.assertEqual([q["title"] for q in snap["queue"]], ["3. later request"])

    def test_work_status_ignores_empty_optional_selectors(self):
        doc = self.plan()
        listing = self.call("work_status", format="text", projection="phase",
                            all_goals=True, item_id="", root_id="")
        self.assertFalse(listing["error"], listing)
        detail = self.call("work_status", format="json", detail=True,
                           root_id=doc["active_root"], item_id="")
        self.assertFalse(detail["error"], detail)
        self.assertGreater(len(json.loads(detail["text"])["nodes"]), 1)
        self.assertTrue(self.call("work_status", item_id="missing")["error"])

    def test_a_goal_detail_read_carries_notes_and_progress_without_format_json(self):
        # Andy 2026-11-23: side actors were told "root_id=<goal> detail=true";
        # without format=json that read returned the text tree, which has no
        # note, progress or waiting_on, so main's recorded decisions never
        # reached the side.
        doc = self.plan()
        root = doc["active_root"]
        leaf = next(n["id"] for n in doc["nodes"] if n["title"] == "one")
        self.assertFalse(self.call("work_node_update", id=leaf, note="MAIN-DECISION-NOTE",
                                   progress="MAIN-PROGRESS-LINE", waiting_on="review 7 approval")["error"])
        before = self.store.read()
        only = self.call("work_status", root_id=root, detail=True)
        self.assertFalse(only["error"], only)
        nodes = {n["id"]: n for n in json.loads(only["text"])["nodes"]}
        self.assertEqual(("MAIN-DECISION-NOTE", "MAIN-PROGRESS-LINE", "review 7 approval"),
                         (nodes[leaf]["note"], nodes[leaf]["progress"], nodes[leaf]["waiting_on"]))
        self.assertEqual(self.store.read(), before)
        # Without detail the one-goal read stays the bounded text tree.
        self.assertNotIn("MAIN-DECISION-NOTE", self.call("work_status", root_id=root)["text"])

    def test_hybrid_root_detail_scoped_refinement_and_priority_cas(self):
        doc = self.plan()
        root, phase = doc["active_root"], doc["nodes"][1]["id"]
        self.config["work_plan_approval_ask"] = True
        self.call("work_execute", user_confirmed=True)
        self.assertFalse(self.call("work_node_add", parent_id=phase, title="scoped", within_scope=True,
                                   children=[{"title": "verify scoped"}])["error"])
        self.assertEqual(self.store.read()["phase"], "executing")
        self.call("work_plan_set", goal="private queued title", note="PRIVATE-QUEUED-NOTE",
                  children=[{"title": "private phase", "children": [{"title": "PRIVATE-QUEUED-STEP"}]}])
        queued = next(n["id"] for n in self.store.read()["nodes"] if n["title"] == "private queued title")
        before = self.store.read()
        only = self.call("work_status", root_id=root, format="json", detail=True)
        self.assertNotIn("PRIVATE-QUEUED", only["text"])
        self.assertEqual({n["id"] for n in json.loads(only["text"])["nodes"]},
                         {n["id"] for n in before["nodes"] if n["title"] != "private queued title"
                          and not n["title"].startswith("private phase") and n["title"] != "PRIVATE-QUEUED-STEP"})
        self.assertEqual(self.store.read(), before)
        self.assertTrue(self.call("work_status", root_id="missing", format="json")["error"])
        # User 2026-12-19: an unrequested switch is applied and warned about, never refused.
        warned = self.call("work_select", root_id=queued, expected_version=before["version"])
        self.assertFalse(warned["error"], warned)
        self.assertIn("Warning (not a block)", warned["text"])
        self.assertEqual(self.store.read()["active_root"], queued)
        self.store.transaction(lambda d: (d.clear(), d.update(copy.deepcopy(before))))
        before = self.store.read()
        self.assertTrue(self.call("work_select", root_id=queued, user_requested=True,
                                  expected_version=before["version"] - 1)["error"])
        self.assertEqual(self.store.read(), before)
        self.assertFalse(self.call("work_select", root_id=queued, user_requested=True,
                                   expected_version=before["version"])["error"])
        self.assertEqual(self.store.read()["phase"], "planning")
        pending = self.call("work_execute")
        self.assertIn("confirmation", pending["text"])
        self.call("work_select", root_id=root, user_requested=True)
        self.assertEqual(self.store.read()["phase"], "executing")
        self.call("work_node_add", parent_id=phase, title="new scope")
        self.assertEqual(self.store.read()["phase"], "planning")
        self.assertIn("confirmation", self.call("work_execute")["text"])

    def test_expected_version_rejects_coercion(self):
        self.plan()
        before = self.store.read()
        for value in (True, False, 1.0, "1", -1):
            self.assertTrue(self.call("work_node_add", title="invalid version", expected_version=value)["error"])
            self.assertEqual(self.store.read(), before)

    def test_cas_errors_do_not_mutate(self):
        doc = self.plan()
        before = self.store.read()
        for name, args in (("work_plan_set", {"goal": "stale"}), ("work_node_add", {"title": "stale"}),
                           ("work_node_update", {"id": doc["active_root"], "title": "stale"}),
                           ("work_node_remove", {"id": doc["active_root"]})):
            with self.subTest(name=name):
                response = self.call(name, expected_version=0, **args)
                self.assertTrue(response["error"], response)
                self.assertIn("changed", response["text"])
                self.assertEqual(self.store.read(), before)

    def test_bad_requests_rollback(self):
        self.plan()
        before = self.store.read()
        for name, args in (("work_node_update", {"id": "missing", "status": "done"}),
                           ("work_node_remove", {"id": "missing"}), ("work_select", {"root_id": "missing"}),
                           ("work_node_add", {"title": "bad", "children": [None]}),
                           ("work_plan_set", {"goal": "bad", "expected_version": "nonsense"}), ("work_unknown", {})):
            with self.subTest(name=name):
                self.assertTrue(self.call(name, **args)["error"])
                self.assertEqual(self.store.read(), before)


class WorkContinuationMcpTests(unittest.TestCase):
    # Reuse the temporary store helpers, without inheriting the original tests.
    setUp = WorkMcpToolsTests.setUp
    call = WorkMcpToolsTests.call
    plan = WorkMcpToolsTests.plan

    def status(self):
        response = self.call("work_status", format="json", detail=True)
        self.assertFalse(response["error"], response)
        return json.loads(response["text"])

    def test_new_schemas_have_fields_guards_version_and_exact_session(self):
        schemas = {s["name"]: s["inputSchema"] for s in m.work_tool_schemas()}
        for name in ("work_plan_set", "work_node_add", "work_node_update", "work_urgent"):
            props = schemas[name]["properties"]
            self.assertEqual(props["ref"], {"type": "string", "maxLength": m.tree.MAX_REF_CHARS})
            self.assertEqual(props["expected_version"]["minimum"], 0)
            if name != "work_urgent":
                self.assertEqual(props["waiting_on"], {"type": "string", "maxLength": m.tree.MAX_WAIT_CHARS})
            if name != "work_node_update":
                nested = props["children"]["items"]
                self.assertEqual(nested["required"], ["title"])
                self.assertIn("ref", nested["properties"])
                self.assertIn("waiting_on", nested["properties"])
        reorder = schemas["work_reorder"]
        self.assertEqual(set(reorder["required"]), {"root_id", "position"})
        self.assertEqual(reorder["properties"]["position"], {"type": "integer", "minimum": 1})
        self.assertEqual(reorder["properties"]["user_requested"], {"type": "boolean"})
        self.assertEqual(set(schemas["work_urgent"]["required"]), {"goal"})
        for name in schemas:
            identity = schemas[name]["properties"]["session_id"]
            self.assertEqual(identity["pattern"], "^claude:[A-Za-z0-9_-]{1,200}$")
            self.assertNotIn("session_id", schemas[name].get("required", []))
        for name in ("work_reorder", "work_urgent"):
            self.assertIn("expected_version", schemas[name]["properties"])
            self.assertNotIn("urgent", schemas[name]["properties"])

    def test_ref_wait_fields_roundtrip_through_plan_add_update_replace(self):
        response = self.call("work_plan_set", goal="labels", ref=" R\n 1 ", waiting_on=" review\t peer ",
                             children=[{"title": "phase", "ref": " P\n2 ", "children": [
                                 {"title": "step", "ref": " S\n3 ", "waiting_on": " build\t4 "}]}])
        self.assertFalse(response["error"], response)
        snap = self.status()
        root = snap["active_root"]["id"]
        self.assertEqual((snap["active_root"]["ref"], snap["active_root"]["waiting_on"]), ("R 1", "review peer"))
        self.assertEqual(snap["breakdown"][0]["children"][0]["ref"], "S 3")
        self.assertEqual(snap["continuation"]["actionable"], 0)
        self.assertFalse(self.call("work_node_add", parent_id=root, title="added", ref=" A\n5 ", waiting_on=" peer\t6 ")["error"])
        added = self.store.read()["nodes"][-1]
        self.assertEqual((added["ref"], added["waiting_on"]), ("A 5", "peer 6"))
        self.assertFalse(self.call("work_node_update", id=root, ref="", waiting_on="")["error"])
        self.assertFalse(self.call("work_node_update", id=added["id"], ref="", waiting_on="")["error"])
        after = self.status()
        self.assertEqual((after["active_root"]["ref"], after["active_root"]["waiting_on"]), ("", ""))
        self.assertEqual(after["continuation"]["next"]["id"], added["id"])
        self.assertFalse(self.call("work_plan_set", root_id=root, goal="replacement", ref="new", waiting_on="new wait")["error"])
        self.assertFalse(self.call("work_plan_set", root_id=root, goal="cleared", ref="", waiting_on="")["error"])
        persisted = WorkPlanStore(self.store.path).read()
        self.assertEqual((persisted["nodes"][0]["ref"], persisted["nodes"][0]["waiting_on"]), ("", ""))
        self.assertEqual(persisted, self.store.read())

    def test_aliases_resolve_with_cas_without_changing_approval(self):
        doc = self.plan()
        self.assertFalse(self.call('work_execute', expected_version=doc['version'])['error'])
        result = self.call('work_node_update', id='n3', add_aliases=['pricing', 'review', 'PRICING'], refs=['external'])
        self.assertFalse(result['error'], result)
        current = WorkPlanStore(self.store.path).read()
        item = json.loads(self.call('work_status', item_id='PRICING')['text'])['node']
        self.assertEqual(('n3', ['pricing', 'review'], ['external']), (item['id'], item['aliases'], item['refs']))
        for options in ({'id': 'n4', 'add_aliases': ['PRICING']}, {'id': 'n4', 'add_aliases': ['N99']},
                        {'id': 'pricing', 'progress': 'wrong', 'expected_version': doc['version']}):
            self.assertTrue(self.call('work_node_update', **options)['error'])
            self.assertEqual(current, self.store.read())
        result = self.call('work_node_update', id='pricing', remove_aliases=['REVIEW'], progress='verified',
                           expected_version=current['version'])
        self.assertFalse(result['error'], result)
        self.assertTrue(self.call('work_status', item_id='review')['error'])
        self.assertEqual('executing', self.store.read()['phase'])

    def test_related_ids_roundtrip_through_plan_add_update(self):
        # User 2026-11-20: main registers every related id with its own tools;
        # the schema offers refs, so a call carrying them must store them.
        self.assertFalse(self.call("work_plan_set", goal="linked", refs=["41", "40"])["error"])
        root = self.store.read()["nodes"][0]
        self.assertEqual((["41", "40"], "41"), (root["refs"], root["ref"]))
        self.assertFalse(self.call("work_node_add", parent_id=root["id"], title="child", refs=["42"])["error"])
        child = self.store.read()["nodes"][-1]
        self.assertEqual((["42"], "42"), (child["refs"], child["ref"]))
        result = self.call("work_node_update", id=child["id"], refs=["43", "42"])
        self.assertFalse(result["error"], result)
        self.assertNotIn("NO CHANGE", result["text"])
        self.assertEqual(["43", "42"], self.store.read()["nodes"][-1]["refs"])
        self.assertFalse(self.call("work_plan_set", root_id=root["id"], goal="linked", refs=["44"])["error"])
        self.assertEqual(["44"], self.store.read()["nodes"][0]["refs"])

    def test_reorder_dispatch_version_success_noop_and_invalid_rollback(self):
        first = self.plan()["active_root"]
        self.call("work_node_add", title="second")
        second = self.store.read()["nodes"][-1]["id"]
        self.call("work_node_add", title="third")
        third = self.store.read()["nodes"][-1]["id"]
        self.call("work_execute")
        before = self.store.read()
        response = self.call("work_reorder", root_id=third, position=2, expected_version=before["version"])
        self.assertFalse(response["error"], response)
        after = self.store.read()
        self.assertEqual((after["version"], after["active_root"], after["phase"]), (before["version"] + 1, first, "executing"))
        self.assertEqual([q["id"] for q in self.status()["queue"]], [third, second])
        self.assertFalse(self.call("work_reorder", root_id=third, position=2)["error"])
        self.assertEqual(self.store.read(), after)
        bytes_before = self.store.path.read_bytes()
        for position in (None, 0, -1, 4, True, False, 1.0, "2"):
            with self.subTest(position=position):
                response = self.call("work_reorder", root_id=third, position=position, user_requested=True)
                self.assertTrue(response["error"], response)
                self.assertIn("position", response["text"])
                self.assertEqual(self.store.read(), after)
                self.assertEqual(self.store.path.read_bytes(), bytes_before)
        # User 2026-12-19: an unrequested active-slot change is applied with a warning.
        for requested in (None, False, "true", 1):
            with self.subTest(user_requested=requested):
                response = self.call("work_reorder", root_id=second, position=1, user_requested=requested)
                self.assertFalse(response["error"], response)
                self.assertIn("Warning (not a block): moving goal", response["text"])
                self.assertEqual(self.store.read()["active_root"], second)
                self.store.transaction(lambda d: (d.clear(), d.update(copy.deepcopy(after))))
                after = self.store.read()
        response = self.call("work_reorder", root_id=second, position=1, user_requested=True,
                             expected_version=before["version"])
        self.assertTrue(response["error"], response)
        self.assertIn("changed", response["text"])
        self.assertEqual(self.store.read(), after)
        self.assertFalse(self.call("work_reorder", root_id=second, position=1, user_requested=True,
                                   expected_version=after["version"])["error"])
        self.assertEqual((self.store.read()["active_root"], self.store.read()["phase"]), (second, "planning"))
        self.assertEqual([q["id"] for q in self.status()["queue"]], [first, third])

    def test_urgent_dispatch_guards_stale_version_and_partial_spec_rollback(self):
        self.plan()
        before = self.store.read()
        contents = self.store.path.read_bytes()
        cases = [({"goal": "urgent", "user_requested": True, "expected_version": 0}, "changed"),
                  ({"goal": "urgent", "user_requested": True, "children": [{"title": "allocated"}, None]}, "object"),
                  ({"goal": "", "user_requested": True}, "empty")]
        for args, message in cases:
            with self.subTest(args=args):
                response = self.call("work_urgent", **args)
                self.assertTrue(response["error"], response)
                self.assertIn(message, response["text"])
                self.assertEqual(self.store.read(), before)
                self.assertEqual(self.store.path.read_bytes(), contents)
        # User 2026-12-19: without user_requested the urgent goal starts with a warning.
        for value in (None, False, "true", 1):
            with self.subTest(user_requested=value):
                warned = self.call("work_urgent", goal="urgent", user_requested=value,
                                   expected_version=before["version"])
                self.assertFalse(warned["error"], warned)
                self.assertIn("Warning (not a block): starting urgent goal", warned["text"])
                self.store.transaction(lambda d: (d.clear(), d.update(copy.deepcopy(before))))
                before = self.store.read()
        response = self.call("work_urgent", goal="urgent", ref=" U\n1 ", user_requested=True,
                             expected_version=before["version"], children=[
                                 {"title": "phase", "children": [{"title": "verify", "ref": "step"}]}])
        self.assertFalse(response["error"], response)
        self.assertIn("held until it finishes", response["text"])
        state = self.status()
        self.assertEqual((state["version"], state["phase"], state["active_root"]["ref"], state["active_root"]["urgent"]),
                         (before["version"] + 1, "planning", "U 1", True))
        self.assertEqual(state["queue"][0]["id"], before["active_root"])
        self.assertTrue(state["queue"][0]["held"])
        self.assertFalse(self.call("work_execute")["error"])
        leaf = state["continuation"]["next"]["id"]
        response = self.call("work_node_update", id=leaf, status="done", evidence="verified")
        self.assertFalse(response["error"], response)
        self.assertIn("next queued goal", response["text"])
        self.assertEqual((self.status()["active_root"]["id"], self.status()["phase"]), (before["active_root"], "planning"))
        self.assertEqual(self.status()["continuation"]["held"], 0)

    def test_auto_continue_json_is_live_config_and_status_read_is_not_a_write(self):
        self.plan()
        self.call("work_execute")
        before = self.store.read()
        contents = self.store.path.read_bytes()
        for config, expected in (({}, True), ({"work_auto_continue": False}, False),
                                 ({"work_auto_continue": True}, True), ({"work_auto_continue": "false"}, True)):
            with self.subTest(config=config):
                self.config = config
                state = self.status()
                self.assertIs(state["auto_continue"], expected)
                self.assertEqual(state["continuation"]["actionable"], 2)
                self.assertEqual(state["phase"], "executing")
                self.assertEqual(self.store.read(), before)
                self.assertEqual(self.store.path.read_bytes(), contents)

    def test_real_dispatch_new_tools_and_continuation_are_exact_session_scoped_and_off_is_readless(self):
        def call(identity, name, metadata=None, **args):
            return m.dispatch_work_tool(8, name, {"session_id": identity, **args}, metadata=metadata,
                load_config=lambda: self.config, state_dir=self.directory,
                respond=lambda request_id, text, is_error=False: {"text": text, "error": is_error})
        a, b = "claude:continuation-a", "claude:continuation-b"
        for identity, title in ((a, "private A"), (b, "private B")):
            self.assertFalse(call(identity, "work_plan_set", goal=title, waiting_on="review")["error"])
            self.assertFalse(call(identity, "work_node_add", title=title + " queue")["error"])
        b_before = call(b, "work_status", format="json", detail=True)["text"]
        self.assertFalse(call(a, "work_reorder", root_id="n2", position=1, user_requested=True)["error"])
        self.assertFalse(call(a, "work_urgent", goal="A urgent", user_requested=True)["error"])
        a_state = json.loads(call(a, "work_status", format="json")["text"])
        self.assertEqual(a_state["continuation"]["next"]["title"], "A urgent")
        self.assertEqual(a_state["continuation"]["held"], 2)
        self.assertEqual(call(b, "work_status", format="json", detail=True)["text"], b_before)
        # Native conversation metadata wins for both of the new mutation tools.
        self.assertFalse(call(a, "work_urgent", metadata={"sessionId": "native-new"},
                              goal="native urgent", user_requested=True)["error"])
        self.assertFalse(call(a, "work_reorder", metadata={"sessionId": "native-new"},
                              root_id="n1", position=1)["error"])
        self.assertEqual(json.loads(call(a, "work_status", format="json")["text"]), a_state)
        for identity in (None, "", "claude:../escape"):
            for name, args in (("work_reorder", {"root_id": "n1", "position": 1}),
                               ("work_urgent", {"goal": "bad", "user_requested": True})):
                with self.subTest(identity=identity, name=name):
                    self.assertTrue(call(identity, name, **args)["error"])
        files = {p: p.read_bytes() for p in self.directory.rglob("work-plan.json")}
        self.config = {"work_mode": False, "work_auto_continue": True}
        for identity in (a, None):
            response = call(identity, "work_status", format="json", detail=True)
            self.assertFalse(response["error"], response)
            state = json.loads(response["text"])
            self.assertIs(state["enabled"], False)
            self.assertIsNone(state["active_root"])
            self.assertEqual(state["continuation"]["actionable"], 0)
            self.assertNotIn("private", response["text"])
            self.assertTrue(call(identity, "work_urgent", goal="off", user_requested=True)["error"])
            self.assertTrue(call(identity, "work_reorder", root_id="n1", position=1)["error"])
        self.assertEqual({p: p.read_bytes() for p in self.directory.rglob("work-plan.json")}, files)


if __name__ == "__main__":
    unittest.main()
