"""Replay GateCycle.report/finish validation against each actor's recorded manifest pages."""
import collections, json, sys
data = json.load(open(sys.argv[1], encoding='utf-8'))
totals = collections.Counter()
for key, actor in sorted(data.items()):
    manifest = collections.defaultdict(set)
    reports = collections.defaultdict(dict)
    print('##', key, 'session', actor['session'], 'events', len(actor['events']))
    for ev in actor['events']:
        rnd = ev['round']
        if ev['op'] == 'page' and isinstance(ev['page'], dict):
            manifest[rnd].update(ev['page']['ids'])
        reason = None
        if ev['op'] == 'report':
            entries = ev['entries']
            if ev['entries_type'] != 'list' or not entries:
                reason = 'entries-not-list(%s)' % ev['entries_type']
            elif rnd in ('None', None):
                reason = 'no-round-id'
            else:
                seen = set()
                for e in entries:
                    ident = e['item_id']
                    if manifest[rnd] and ident not in manifest[rnd]:
                        reason = 'not-in-manifest(%s)' % ident; break
                    if ident in seen:
                        reason = 'duplicate(%s)' % ident; break
                    if 'finding' not in e['keys'] or 'evidence' not in e['keys'] or not isinstance(e['evidence_len'], int) or not e['evidence_len']:
                        reason = 'missing-finding-or-evidence(%s keys=%s)' % (ident, e['keys']); break
                    prior = reports[rnd].get(ident)
                    if prior is not None and prior != e['digest']:
                        reason = 'different-content(%s)' % ident; break
                    seen.add(ident)
            if not ev['error'] and isinstance(entries, list):
                for e in entries:
                    reports[rnd][e['item_id']] = e['digest']
        elif ev['op'] == 'finish':
            missing = sorted(manifest[rnd] - set(reports[rnd]))
            reason = 'coverage-incomplete(%d missing: %s)' % (len(missing), missing[:6]) if missing else 'complete?'
        elif ev['op'] is None:
            reason = 'no-operation keys=%s' % ev['arg_keys']
        if ev['error']:
            totals[(reason or '?').split('(')[0]] += 1
            print('  FAIL', ev['ts'], ev['op'], rnd, 'n=%s' % (len(ev['entries']) if isinstance(ev['entries'], list) else ev['entries_type']),
                  '->', reason, '|', (ev['result'] or '')[:110])
        elif ev['op'] in ('report', 'finish', 'status'):
            print('  ok  ', ev['ts'], ev['op'], rnd, (ev['result'] or '')[:110])
    print('  manifest sizes', {k: len(v) for k, v in manifest.items()}, 'reported', {k: len(v) for k, v in reports.items()})
print('TOTALS', dict(totals))
