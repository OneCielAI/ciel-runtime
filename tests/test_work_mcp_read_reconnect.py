import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HOOKS = ROOT / 'ciel_runtime_support/claude_mods/ciel-work/hooks'


@unittest.skipUnless(shutil.which('node'), 'node required')
class WorkReadReconnectTests(unittest.TestCase):
    def test_transport_failure_recovers_reads_only_in_same_session(self):
        script = '''
import assert from 'node:assert/strict'
import { readWorkMcp } from './side-intake.js'
const args = { session_id: 'claude:a' }
const ok = { content: [{ type:'text', text:'{}' }] }
for (const error of ['connection closed before the tool call was answered', 'The operation timed out.', 'ECONNREFUSED']) {
  let calls = 0, connects = 0
  const $ = { session:{id:async()=> 'a'}, mcp:{
    call:async()=> { if (++calls===1) throw new Error(error); return ok },
    connect:async()=> { connects++; return {isConnected:true,server:'ciel-runtime-router'} }
  }}
  assert.equal(await readWorkMcp($,'work_parallel_status',args),ok)
  assert.deepEqual([calls,connects],[2,1])
}
let connects = 0, calls = 0, session = 'a'
const $ = {session:{id:async()=>session},mcp:{
  call:async()=> {calls++; throw new Error('MCP server disconnected')},
  connect:async()=> {connects++; session='b'; return {isConnected:true,server:'ciel-runtime-router'}}
}}
await assert.rejects(readWorkMcp($,'work_parallel_item_review',args))
assert.deepEqual([calls,connects],[0,0])
await assert.rejects(readWorkMcp($,'work_host_page',args))
assert.deepEqual([calls,connects],[1,1])
'''
        self.run_script(script)

    def test_two_retries_and_native_reconnect_does_not_replay_writes(self):
        self.run_script('''
import assert from 'node:assert/strict'
import { readWorkMcp, callWorkMcp } from './side-intake.js'
const args={session_id:'claude:retry'}
let calls=0, connects=0
const ok={content:[{type:'text',text:'{"enabled":true}'}]}
const $={session:{id:async()=> 'retry'},mcp:{
 call:async()=>{if(++calls<3)throw new Error('timeout');return ok},
 connect:async()=>{connects++;return {isConnected:true}}
}}
assert.equal(await readWorkMcp($,'work_status',args),ok)
assert.deepEqual([calls,connects],[3,2])
let commands=0, mutations=0, reads=0
const jobs=[]
const other={session:{id:async()=> 'mutations'},env:{get:async()=> 'fixture'},clock:{after:(_,fn)=>jobs.push(fn)},
 command:{run:async()=>{commands++}},ui:{log:()=>{}},mcp:{
 call:async(_,name)=>{if(name==='work_node_update'){mutations++;throw new Error('connection closed')}reads++;return ok}
}}
await assert.rejects(callWorkMcp(other,'work_node_update',{session_id:'claude:mutations'}))
await assert.rejects(callWorkMcp(other,'work_node_update',{session_id:'claude:mutations'}))
assert.equal(jobs.length,1)
await jobs[0]()
assert.deepEqual([mutations,commands,reads],[2,1,1])
let dial=0
const exhausted={...other,session:{id:async()=> 'failed'},command:{run:async()=>{dial++;throw new Error('failed')}},mcp:{call:async()=>{throw new Error('disconnected')}}}
await assert.rejects(callWorkMcp(exhausted,'work_node_update',{session_id:'claude:failed'}))
await jobs[1]()
assert.equal(dial,2)
await assert.rejects(callWorkMcp(exhausted,'work_node_update',{session_id:'claude:failed'}))
assert.equal(jobs.length,2)
const rejected={...other,session:{id:async()=> 'auth'},mcp:{call:async()=>{throw new Error('401 unauthorized connection closed')}}}
await assert.rejects(callWorkMcp(rejected,'work_status',{session_id:'claude:auth'}))
assert.equal(jobs.length,2)
let identity='before', crossed=0
const changed={...other,session:{id:async()=>identity},command:{run:async()=>{crossed++}}}
await assert.rejects(callWorkMcp({...changed,mcp:{call:async()=>{throw new Error('timeout')}}},'work_node_update',{session_id:'claude:before'}))
identity='after'
await jobs[2]()
assert.equal(crossed,0)
''')

    def test_returned_transport_errors_recover_without_replaying_mutations(self):
        self.run_script('''
import assert from 'node:assert/strict'
import {readWorkMcp,callWorkMcp,resetWorkMcpRecovery} from './side-intake.js'
resetWorkMcpRecovery()
const failed={isError:true,content:[{type:'text',text:'MCP server disconnected: connection closed'}]}
const ok={content:[{type:'text',text:'{"enabled":true}'}]}
let calls=0,connects=0
const jobs=[]
const $={session:{id:async()=> 'returned'},clock:{after:(_,fn)=>jobs.push(fn)},mcp:{
 call:async()=>++calls===1?failed:ok,connect:async()=>{connects++;return {isConnected:true}}
}}
assert.equal(await readWorkMcp($,'work_status',{session_id:'claude:returned'}),ok)
assert.deepEqual([calls,connects],[2,1])
let writes=0
$.mcp.call=async()=>{writes++;return failed}
await assert.rejects(callWorkMcp($,'work_node_update',{session_id:'claude:returned'}))
assert.equal(writes,1)
assert.equal(jobs.length,1)
const auth={isError:true,content:[{type:'text',text:'401 unauthorized connection closed'}]}
$.mcp.call=async()=>auth
assert.equal(await readWorkMcp($,'work_status',{session_id:'claude:returned'}),auth)
assert.equal(jobs.length,1)
''')

    def run_script(self, script):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)
            for name in ('side-intake.js', 'texts.generated.js'):
                shutil.copyfile(HOOKS / name, path / name)
            (path / 'package.json').write_text('{"type":"module"}', encoding='ascii')
            (path / 'test.mjs').write_text(script, encoding='utf-8')
            run = subprocess.run(['node', str(path / 'test.mjs')], capture_output=True, text=True, timeout=20)
            self.assertEqual(0, run.returncode, run.stderr)


if __name__ == '__main__':
    unittest.main()
