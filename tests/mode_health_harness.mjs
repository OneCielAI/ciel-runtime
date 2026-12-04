import assert from 'node:assert/strict'
import {readFile,writeFile,rename,rm,mkdtemp} from 'node:fs/promises'
import {tmpdir} from 'node:os'
import {join} from 'node:path'
import {createHash} from 'node:crypto'
import {reportModeHealth} from './mode-health.js'
const root = await mkdtemp(join(tmpdir(),'work-mode-health-'))
const sid = 'claude:fixture'
const path = join(root,'work-mode-health',createHash('sha256').update(sid).digest('hex')+'.json')
let renames=0, active=0, peak=0, valid=true
const env = new Map([['CIEL_RUNTIME_WORKSPACE_STATE_DIR',root],['CIEL_RUNTIME_WORK_LAUNCHER_PID','123'],['CIEL_WORK_HOST_PROCESS_NONCE','a'.repeat(32)]])
const $={env:{get:async key=>env.get(key)},fs:{
  write:async(path,text)=>{active++;peak=Math.max(peak,active);const {mkdir}=await import('node:fs/promises');await mkdir(join(root,'work-mode-health'),{recursive:true});await writeFile(path,text);active--},
  rename:async(a,b)=>{renames++;await rename(a,b)},remove:rm}}
try {
  await reportModeHealth($,sid,'loaded')
  await Promise.all([reportModeHealth($,sid,'snapshot-ok',{version:7},10),reportModeHealth($,sid,'pane-unplaced',{version:7})])
  let row=JSON.parse(await readFile(path,'utf8'))
  assert.equal(row.snapshot_stage,'snapshot-ok');assert.equal(row.pane_stage,'pane-unplaced');assert.equal(row.snapshot_version,7)
  // There is no MCP API on this host: a disconnected transport still reports.
  await reportModeHealth($,sid,'router-disconnected',null,11)
  row=JSON.parse(await readFile(path,'utf8'))
  assert.equal(row.last_failure_stage,'router-disconnected');assert.equal(row.pane_stage,'pane-unplaced')
  assert.ok(row.last_snapshot_success_at)
  await reportModeHealth($,sid,'snapshot-ok',{version:8},2)
  row=JSON.parse(await readFile(path,'utf8'))
  assert.equal(row.pane_stage,'pane-unplaced');assert.equal(row.last_failure_stage,'router-disconnected')
  const before=renames
  valid=false
  await reportModeHealth($,sid,'pane-opened',null,null,async()=>valid)
  assert.equal(renames,before)
  valid=true
  const original=$.fs.write
  $.fs.write=async(...args)=>{await original(...args);valid=false}
  await reportModeHealth($,sid,'pane-opened',null,null,async()=>valid)
  assert.equal(renames,before)
  $.fs.write=async()=>{throw new Error('disk unavailable')}
  await reportModeHealth($,sid,'snapshot-ok',{version:9})
  assert.equal(renames,before);assert.equal(peak,1)
  console.log(JSON.stringify({ok:true,atomic_renames:renames,peak_writers:peak,disconnected_report:true,lifecycle_fenced:true,write_failure_nonblocking:true}))
} finally {await rm(root,{recursive:true,force:true})}
