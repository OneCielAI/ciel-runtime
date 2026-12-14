import re,glob,json,os,datetime as dt,collections
D="G:/ciel-bridge-service/AppData/Roaming/ciel-runtime/router-instances/9385-52ea0f8a2296"
M="G:/ciel-bridge-service/AppData/Local/claude-cli-nodejs/Cache/G--ciel-bridge-service/mcp-logs-ciel-runtime-router"
OFF=dt.timedelta(hours=6)
starts=[];stalls=[]
for fn in [D+"/router-fault.log.1",D+"/router-fault.log"]:
    for line in open(fn,encoding='utf-8',errors='replace'):
        m=re.match(r"=== router pid=(\d+) started=(\S+)",line)
        if m: starts.append((dt.datetime.fromisoformat(m[2])+OFF,'start',m[1]))
        m=re.match(r"=== router_stall kind=(\w+) (at|recovered|ended)=(\S+) (\w+)=([\d.]+)",line)
        if m: stalls.append((dt.datetime.fromisoformat(m[3])+OFF,m[1]+':'+m[2],float(m[5])))
ev=[]
for fn in glob.glob(M+'/*.jsonl'):
    for line in open(fn,encoding='utf-8',errors='replace'):
        if not any(k in line for k in ('timed out','Connection closed','ECONNREFUSED','CONNECT_TIMEOUT')): continue
        try: d=json.loads(line)
        except: continue
        msg=str(d.get('debug') or d.get('error') or '')
        if msg.startswith('Tool '): continue
        t=dt.datetime.fromisoformat(d['timestamp'].replace('Z',''))
        k='timeout' if 'timed out' in msg else 'closed' if 'closed' in msg else 'refused' if 'REFUSED' in msg else 'connect_timeout'
        ev.append((t,'mcp_'+k,msg[:50]))
allev=sorted([e for e in starts+stalls+ev if e[0]>=dt.datetime(2026,12,10)])
# compress mcp events into bursts per minute
last=None
for e in allev:
    key=(e[0].strftime('%m-%dT%H:%M'),e[1])
    if e[1].startswith('mcp') and key==last: continue
    last=key
    print(e[0].strftime('%m-%dT%H:%M:%S')+'Z',e[1],e[2])
