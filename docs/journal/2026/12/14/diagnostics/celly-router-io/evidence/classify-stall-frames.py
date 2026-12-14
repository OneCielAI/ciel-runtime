import re,collections,sys
D="G:/ciel-bridge-service/AppData/Roaming/ciel-runtime/router-instances/9385-52ea0f8a2296"
text=open(D+"/router-fault.log.1",encoding='utf-8',errors='replace').read()+open(D+"/router-fault.log",encoding='utf-8',errors='replace').read()
blocks=re.split(r"\n(?==== router_stall kind=probe at=)",text)
IO=('runtime_logging.py','config_repository','durable_file_lock','durable_json_file','sqlite','pathlib','ntpath','genericpath','os.py','glob.py','shutil','tempfile','io.py','fileinput')
summary=collections.Counter(); per=[]
for b in blocks[1:]:
    head=b.split('\n',1)[0]
    body=b.split('\n=== router_stall kind=probe recovered')[0]
    threads=re.split(r"\n(?=Thread 0x|Current thread 0x)",body)
    kinds=collections.Counter()
    for t in threads[1:]:
        lines=[l for l in t.split('\n') if l.strip().startswith('File ')]
        if not lines: continue
        name=t.split('\n',1)[0]
        if 'process_request_thread' not in name and 'Thread-' not in name: 
            continue
        top=lines[0]
        m=re.search(r'\\([\w.]+\.py)", line (\d+) in (\w+)',top) or re.search(r'"(.*?)", line (\d+) in (\w+)',top)
        topf=f"{m[1].split(chr(92))[-1]}:{m[2]}:{m[3]}" if m else top.strip()[:60]
        # first ciel frame
        cf=next((re.search(r'ciel_runtime_support\\(\w+\.py)", line (\d+) in (\w+)',l) for l in lines if 'ciel_runtime_support' in l),None)
        cfs=f"{cf[1]}:{cf[3]}" if cf else '-'
        kinds[(topf,cfs)]+=1
    per.append((head[:90],sum(kinds.values()),kinds.most_common(4)))
    for k,v in kinds.items(): summary[k]+=v
for k,v in summary.most_common(40): print(v,k)
print()
for h,n,k in per[-25:]: print(h,'| req',n,'|',k)
