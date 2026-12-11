import glob, json, os, re, time
out = {}
now = time.time()
# Host accounts are passed on the command line (kept out of the public journal):
#   python gate-fail-probe4.py prody=<account> betty=<account>
import sys
for name, user in (arg.split('=', 1) for arg in sys.argv[1:]):
    for path in glob.glob('C:/Users/%s/.claude/projects/**/subagents/*.jsonl' % user, recursive=True):
        if now - os.path.getmtime(path) > 86400 * 2:
            continue
        data = open(path, 'rb').read()
        if b'work_side_gate_check' not in data:
            continue
        calls = {}
        events = []
        for line in data.splitlines():
            try:
                row = json.loads(line)
            except Exception:
                continue
            if row.get('timestamp') is None:
                continue
            content = (row.get('message') or {}).get('content')
            if not isinstance(content, list):
                continue
            for block in content:
                if not isinstance(block, dict):
                    continue
                if block.get('type') == 'tool_use' and 'work_side_gate_check' in str(block.get('name')):
                    calls[block.get('id')] = block.get('input')
                elif block.get('type') == 'tool_result' and block.get('tool_use_id') in calls:
                    args = calls[block.get('tool_use_id')]
                    raw = block.get('content')
                    text = raw if isinstance(raw, str) else ''.join(
                        part.get('text', '') for part in raw or [] if isinstance(part, dict))
                    match = re.search(r'Full output saved to: (\S+\.txt)', text)
                    if match:
                        try:
                            text = open(match.group(1), encoding='utf-8').read()
                        except Exception as error:
                            text = text[:300] + ' [persisted unreadable ' + repr(error)[:80] + ']'
                    entries = args.get('entries') if isinstance(args, dict) else None
                    summary = None
                    if isinstance(entries, list):
                        summary = [{'item_id': e.get('item_id') if isinstance(e, dict) else None,
                                    'keys': sorted(e.keys()) if isinstance(e, dict) else type(e).__name__,
                                    'finding': (e.get('finding') if isinstance(e.get('finding'), str) else repr(e.get('finding')))[:60] if isinstance(e, dict) else None,
                                    'evidence_len': len(e.get('evidence')) if isinstance(e, dict) and isinstance(e.get('evidence'), str) else repr(type(e.get('evidence')) if isinstance(e, dict) else None),
                                    'digest': __import__('hashlib').sha256(json.dumps(e, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:10]}
                                   for e in entries]
                    ids = None
                    if args.get('operation') == 'page' and not block.get('is_error'):
                        try:
                            body = json.loads(text)
                            ids = [i.get('id') for i in body.get('items', [])]
                            ids = {'ids': ids, 'next_offset': body.get('next_offset'), 'total': body.get('total')}
                        except Exception as error:
                            ids = 'unparsed ' + repr(error)[:80]
                    events.append({'ts': row.get('timestamp'), 'op': args.get('operation') if isinstance(args, dict) else None,
                                   'arg_keys': sorted(args.keys()) if isinstance(args, dict) else None,
                                   'round': str(args.get('round_id'))[:8] if isinstance(args, dict) else None,
                                   'entries_type': type(entries).__name__, 'entries': summary,
                                   'error': block.get('is_error'), 'result': text[:240] if args.get('operation') != 'page' else None,
                                   'page': ids})
        out[name + ':' + os.path.basename(path)] = {'session': path.replace('\\', '/').split('/')[-3][:8], 'events': events}
print(json.dumps(out, ensure_ascii=True))
