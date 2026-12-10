import hashlib, sqlite3, sys, collections
from pathlib import Path
cfg = Path(sys.argv[1])
db = sqlite3.connect((cfg / 'work-parallel.db').as_uri() + '?mode=ro', uri=True)
rows = db.execute('SELECT scope, state, body FROM leases').fetchall()
import json
ws_root = cfg / 'workspaces'
docs = {}
for ws in ws_root.iterdir():
    p = ws / 'work-state.db'
    keys = set()
    if p.is_file():
        try:
            c = sqlite3.connect(p.as_uri() + '?mode=ro', uri=True)
            keys = {k for (k,) in c.execute("SELECT DISTINCT scope_key FROM work_documents")}
        except Exception as e:
            keys = set()
    docs[ws.name] = keys
def where(scope):
    sha = hashlib.sha256(scope.encode()).hexdigest()
    out = []
    for ws in ws_root.iterdir():
        if (ws / 'work-sessions' / sha).is_dir() or sha in docs[ws.name] or scope in docs[ws.name]:
            out.append(ws.name)
    return out
scopes = collections.Counter(r[0] for r in rows)
active = collections.Counter(r[0] for r in rows if json.loads(r[2]).get('slot'))
nomap = multi = 0
for s, n in scopes.items():
    w = where(s)
    if not w: nomap += n
    if len(w) > 1: multi += n
    if True:
        print(s[:20], 'leases', n, 'slots', active[s], '->', w)
print('total', len(rows), 'scopes', len(scopes), 'unmapped leases', nomap, 'multi', multi)
