"""The /work-mode view Work & SSE pane, rendered from the real register.js under Node.

The host is scripted (tests/work_observatory_harness.mjs); no Claude Code, router or network.
"""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from ciel_runtime_support import work_mode_launch as w

NODE = shutil.which("node")
HARNESS = Path(__file__).with_name("work_observatory_harness.mjs")


@unittest.skipUnless(NODE, "node is required to run the Work mod")
class WorkObservatoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory(prefix="work-observatory-")
        cls.addClassCleanup(temp.cleanup)
        root = Path(temp.name)
        stub = root / "node_modules" / "claude-code"
        stub.mkdir(parents=True)
        (root / "package.json").write_text('{"type":"module"}', encoding="utf-8")
        (stub / "package.json").write_text('{"name":"claude-code","type":"module","exports":"./index.js"}',
                                           encoding="utf-8")
        (stub / "index.js").write_text(
            "const store = new Map()\n"
            "export const atom = (key, init) => ({ key, init })\n"
            "export const read = async ($, a) => store.has(a.key.plugin + '/' + a.key.key)"
            " ? store.get(a.key.plugin + '/' + a.key.key) : (a.init ?? null)\n"
            "export const update = async ($, a, fn) => { const cur = store.has(a.key.plugin + '/' + a.key.key)"
            " ? store.get(a.key.plugin + '/' + a.key.key) : (a.init ?? null);"
            " store.set(a.key.plugin + '/' + a.key.key, fn(cur)) }\n", encoding="utf-8")
        for name in ("register.js", "side-intake.js", "texts.generated.js", "mode-health.js"):
            shutil.copyfile(w.CLAUDE_MOD_DIR / "hooks" / name, root / name)
        shutil.copyfile(HARNESS, root / HARNESS.name)
        done = subprocess.run([NODE, HARNESS.name], cwd=root, capture_output=True, text=True,
                              encoding="utf-8", timeout=60, check=False)
        if done.returncode:
            raise AssertionError(done.stderr)
        cls.result = json.loads(done.stdout)

    def test_view_opens_work_and_sse_pane_with_colored_hierarchy(self):
        r = self.result
        self.assertIn('Work & SSE pane', r['view'])
        self.assertEqual('Work & SSE Observatory', r['opened']['title'])
        self.assertTrue(r['graphical'])
        work = '\n'.join(r['work']['texts'])
        self.assertIn('WORK 7 · executing · 1/3', work)
        # Device slots (sum of per-priority limits 5+3+1+1+1) are shown apart
        # from forks. With no native evidence the fork count is unknown, never
        # inferred from the held slot.
        self.assertIn('Device 1/11', work)
        self.assertIn('Forks ?', work)
        self.assertIn('P1', work)
        self.assertIn('  Mobile layout', ''.join(t for t in r['work']['texts'] if 'Mobile layout' in t).replace('[!] ', ''))
        self.assertIn('error', r['work']['colors'])      # blocked child
        self.assertIn('warning', r['work']['colors'])    # waiting child
        self.assertEqual(0, r['work']['hovers'])
        self.assertEqual('row', r['work']['headerDirection'])

    def test_work_tree_labels_a_goal_with_its_effective_p0(self):
        # 2026-11-17 Celly: P0 is stored as canonical P1 (or keeps P3) and activated
        # in the P0 store; the tree showed the stored value only.
        effective = self.result['effective']
        self.assertEqual(['n1:P1', 'n5:P3'], effective['before'])
        self.assertEqual(['n1:P1', 'n5:P0'], effective['after'])
        # The running fork line shows the lease's effective P0, not its canonical P1.
        self.assertEqual(['n5:P0'], effective['forks'])

    def test_pane_and_parallel_text_show_the_per_priority_dispatch(self):
        # Stage 3, 2026-11-17: each priority's use/limit and why a free slot stays empty.
        dispatch = self.result['dispatch']
        self.assertEqual({'line': 'P1 1/3 P2 0/2 · P2: free slot but no runnable item (goal in planning 1)',
                          'attention': True}, dispatch['pane'])
        text = dispatch['text']
        self.assertIn('DISPATCH: P1 1/3 can fill', text)
        self.assertIn('  P1 1/3 · runnable 2 · can fill · 2 runnable; the next pump fills free slots', text)
        self.assertIn('  P2 0/2 · runnable 0 · no candidates · free slot but no runnable item (goal in planning 1)', text)
        self.assertNotIn('  P0 0', text)

    def test_sse_tab_shows_source_priority_state_and_p1_filter(self):
        side = '\n'.join(self.result['side']['texts'])
        self.assertIn('P1 side_mcp', side)
        self.assertIn('P3 quarantined', side)
        self.assertIn('Action: create → n9', side)
        # KOBE 2026-11-18: the bounded-thread fact shows on the receipt, not in main's log.
        self.assertIn('Source thread bounded: 7 older replies left out', side)
        bounded = {row['id'][:1]: row['bounded'] for row in self.result['graphicProps']['receipts']}
        self.assertEqual({'a': 7, 'b': 0}, bounded)
        self.assertIn('success', self.result['side']['colors'])
        self.assertIn('error', self.result['side']['colors'])
        p1 = '\n'.join(self.result['sideP1'])
        self.assertIn('request 1', p1)
        self.assertNotIn('request 3', p1)

    def test_every_setting_is_listed_across_pages_and_edited_by_kind(self):
        s = self.result['settings']
        self.assertEqual(10, len(s['first']))
        self.assertEqual(3, len(s['second']))
        self.assertEqual([['work_mode', 'off'], ['work_plan_approval_ask', 'ask'], ['work_parallel_p1_limit', '3']],
                         self.result['writes'])

    def test_side_actors_are_native_main_context_forks_without_model_picker(self):
        raw = json.dumps(self.result)
        for stale in ("work_side_intake_model", "Side model", "Custom id", "next SSE",
                      "inherit — follow main model", "Models 1/2"):
            self.assertNotIn(stale, raw)
        props = self.result['graphicProps']
        self.assertNotIn('model', props)
        self.assertTrue(all('model' not in actor for actor in props.get('actors', [])))

    def test_mobile_and_narrow_get_single_column_touch_layout(self):
        mobile = self.result['mobile']
        self.assertEqual({'Box', 'Text', 'Button'}, set(mobile['types']))
        self.assertEqual('column', mobile['headerDirection'])
        self.assertIn('Touch', mobile['hint'])
        self.assertEqual(6, mobile['settingsRows'])
        self.assertEqual(0, mobile['hovers'])
        self.assertIn('Touch', self.result['narrow']['hint'])

    def test_settings_command_opens_the_pane_settings_tab(self):
        self.assertIn('Settings tab', self.result['composer'])

    def test_view_opens_even_when_a_display_refresh_overlaps(self):
        race = self.result['race']
        self.assertTrue(race['opened'])
        self.assertIn('Work & SSE pane', race['text'])

    def test_pane_updates_reviews_and_slots_on_host_status_without_manual_refresh(self):
        # Andy 2026-11-26: n2866 and n2871 were finalized but stayed shown as
        # "Awaiting main review" because observatoryParallel only updated on open/Refresh.
        sync = self.result['liveReviewSync']
        self.assertEqual(2, sync['before']['active'])
        self.assertEqual(
            [('n2866', 'Awaiting main review'), ('n2871', 'Awaiting main review'), ('n2777', 'Rework')],
            [(r['item'], r['status']) for r in sync['before']['reviews']],
        )
        self.assertTrue(sync['invalidated'])
        self.assertEqual(1, sync['after']['active'])
        self.assertEqual(
            [('n2777', 'Rework')],
            [(r['item'], r['status']) for r in sync['after']['reviews']],
        )
        # An out-of-order older host status must not regress the pane back to stale reviews.
        self.assertEqual(1, sync['stale']['active'])
        self.assertEqual(
            [('n2777', 'Rework')],
            [(r['item'], r['status']) for r in sync['stale']['reviews']],
        )

    def test_pane_and_parallel_surface_all_p0_to_p5_lanes_and_parent_fork_badges(self):
        p = self.result['p0p5']
        self.assertEqual(['P0', 'P1', 'P2', 'P3', 'P4', 'P5'], [row['priority'] for row in p['lanes']])
        by_prio = {row['priority']: row for row in p['lanes']}
        self.assertEqual((1, ['n5']), (by_prio['P0']['confirmed'], by_prio['P0']['items']))
        self.assertEqual((1, ['n2']), (by_prio['P1']['confirmed'], by_prio['P1']['items']))
        self.assertEqual((0, 1), (by_prio['P3']['confirmed'], by_prio['P3']['uncertain']))
        self.assertEqual((1, ['x5']), (by_prio['P5']['confirmed'], by_prio['P5']['items']))
        # Not truncated to 3 confirmed forks.
        self.assertEqual(['P0:n5', 'P1:n2', 'P2:x2', 'P4:x4', 'P5:x5'], p['confirmedItems'])
        # Parent goal n1 carries forkChildren=1 from child n2, while n3 is tagged uncertain.
        nodes = {n['id']: n for n in p['nodes']}
        self.assertTrue(nodes['n2']['fork'])
        self.assertEqual(1, nodes['n1']['forkChildren'])
        self.assertEqual('uncertain', nodes['n3']['forkGroup'])
        # Plain desktop/mobile pane includes the P0-P5 LANES strip.
        for tier in ('P0', 'P1', 'P2', 'P3', 'P4', 'P5'):
            self.assertIn(tier, p['desktopLanes'])
        # /work-mode parallel prints P0 (effective_priority) rather than canonical P1.
        self.assertIn('n5 Queued goal → work-p0 · P0 ', p['parallelText'])


if __name__ == '__main__':
    unittest.main()
