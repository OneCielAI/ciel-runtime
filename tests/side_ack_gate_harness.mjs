// Daniel 2026-11-27 (Walkie 162826/162830): events whose Walkie guidance asks
// for messages.work.update state="ack" with a memo before anything else were
// resolved with no ACK (162787: sent_via null on all three receipts). Drives
// side-intake.js's completeSide with a scripted router and Walkie whose
// messages.work.get shows, or does not show, this agent's ACK and memo.
import {startSide,pollSide,completeSide} from './side-intake.js'
const CONVERSATION='34886995-4a66-4527-a618-814e9cb0a5bf'
const SELF='9f0c1793-b358-471b-b8ef-0d33be683c20'
const OTHER='11111111-2222-4333-8444-555555555555'
const root={id:'40',conversation_id:CONVERSATION,text:'thread root question',thread_root_id:null}
const GUIDANCE='메시지를 받자마자 채팅 답글 대신 Walkie MCP 도구 walkie_messages_work_update(또는 walkie_call_tool '
 +'operation_id="messages.work.update", schema_version=1)로 conversation_id="'+CONVERSATION+'", message_id="41", '
 +'state="ack", version=0, client_id="<UUID>", memo="<짧은 확인 메모>" 상태 기록을 먼저 남긴다.'
const eventText=(guidance,workAck)=>JSON.stringify({specversion:'1.0',id:'ev-1',type:'com.ciel.walkie.support.message',
 source:'http://walkie.invalid/conversations/'+CONVERSATION,
 data:{conversation:CONVERSATION,message_id:'41',thread_root_id:'40',reply_to_message_id:'40',
  text:'please queue the CSV export',...(guidance || workAck ? {agent_context:{...(guidance ? {guidance} : {}),
   ...(workAck ? {work_ack:workAck} : {})}} : {})}})
const row=(agent,history)=>({agent_id:agent,display_name:agent===SELF?'Andy Ai':'Other Ai',
 state:history.at(-1)?.state ?? null,version:history.length,updated_at:null,received:true,
 memo:history.at(-1)?.state==='ack' ? history.at(-1).memo ?? null : null,history})
// 166788: Walkie names the ACK target in agent_context.work_ack; for an approval
// decision with a note it is the note message, not the event's own message.
function run(label,{guidance=GUIDANCE,work=null,readbackFails=false,expires=false,workAck=null,dropWrite=false,
 readbackThrowsAfter=null,conflictWith=null}={}){
 let expired=expires
 const calls=[],sends=[],spawns=[],logs=[],writes=[]
 // A live Walkie: the host's messages.work.update lands in this agent's row.
 let mine=[]
 const rows=()=>work ? work(sends.length) : [row(OTHER,[{state:'ack',version:1,at:'z',memo:'other'}]),...(mine.length ? [row(SELF,mine)] : [])]
 let receipt=0,reads=0
 const hostStore=new Map()
 const $={
  state:{get:async ref=>{const held=hostStore.get(ref.plugin+'/'+ref.key);return {value:held?structuredClone(held.value):undefined,version:held?.version||0}},
   set:async (ref,value)=>{const name=ref.plugin+'/'+ref.key,held=hostStore.get(name)||{version:0};hostStore.set(name,{value:structuredClone(value),version:held.version+1});return {isSet:true,version:held.version+1}}},
  session:{model:async()=>'fixture-main',id:async()=>'parent-'+label,append:async()=>({uuid:'a'}),messages:async()=>[],
   send:async args=>{sends.push(args);return {isDelivered:true}}},
  prompt:{submit:async()=>({})},
  mcp:{connect:async()=>({}),call:async(server,name,args)=>{
   calls.push({server,name,args})
   const text=value=>({content:[{type:'text',text:JSON.stringify(value)}]})
   if(server==='walkie'&&name==='walkie_read_messages') return text({messages:[root]})
   if(server==='walkie'&&name==='walkie_identity') return text({user:{id:SELF,display_name:'Andy Ai',principal_type:'agent'},company_id:'c'})
   if(server==='walkie'&&name==='walkie_call_tool'&&args?.operation_id==='messages.work.get'){
    reads++
    if(readbackFails) return {isError:true,content:[{type:'text',text:'walkie unavailable'}]}
    // The read answers first, then fails (connection lost): proves nothing.
    if(readbackThrowsAfter!==null&&reads>readbackThrowsAfter) throw new Error('walkie read lost')
    // walkie_call_tool wraps the operation result in MCP content.
    return text({content:[{type:'text',text:JSON.stringify(rows())}]})}
   if(server==='walkie'&&name==='walkie_messages_work_update'){
    writes.push(args)
    // Walkie 409 (message-work.ts): another writer (main) put its ACK with a
    // memo there first; this write changes nothing and is refused.
    if(conflictWith){mine=[...mine,conflictWith];return {isError:true,content:[{type:'text',text:'409 Work status changed; read the current version'}]}}
    if(!dropWrite) mine=[...mine,{state:args.state,version:args.version+1,at:'w',memo:args.memo ?? null}]
    return text({state:args.state,version:args.version+1})}
   if(server==='walkie'&&name==='walkie_call_tool') return text([])
   if(server==='walkie') return text({ok:true})
   if(name==='work_side_claim'){
    const claim=receipt++?null:{receipt_id:'e'.repeat(64),generation:'1'.repeat(32),text:eventText(guidance,workAck),event_key:'source:one',
     lease_until:Date.now()/1000+120,source_read:{server:'walkie',classification:'thread',conversation_id:CONVERSATION,
      root_id:'40',target_message_id:'41',thread_root_id:'40'},route:{source_kind:'external_event'},
     workload:{version:3,truncated:false,nodes:[],queue_order:[]}}
    return text({claim,settings:{max_active:2},handoff_replies:[],main_wakes:[]})}
   if(name==='work_side_renew'){
    expired=false
    return text({receipt_id:args._host.receipt_id,generation:args._host.generation,lease_until:Date.now()/1000+120})}
   if(name==='work_side_understanding'&&args.state==='prepare'){
    if(expired) return {isError:true,content:[{type:'text',text:'side claim expired'}]}
    // The router's shape refusal of an empty summary (side_work_decision.py).
    if(args.decision?.summary==='') return {isError:true,content:[{type:'text',text:'side decision needs bounded summary and reply'}]}
    return text({state:'submitting',attempt_id:'u1',server:'walkie',tool:'walkie_send_message',arguments:{text:args.understanding}})}
   if(name==='work_side_understanding') return text({receipt:{receipt_id:'e'.repeat(64),stage:'received'}})
   if(name==='work_side_resolve')
    return text({receipt:{receipt_id:'e'.repeat(64),stage:'processed'},result:{action:args.decision.action,duplicate:false,version:4}})
   if(name==='work_side_reply') return text({receipt:{receipt_id:'e'.repeat(64),stage:'processed'},arguments:null})
   if(name==='work_side_fail') return text({receipt:{receipt_id:'e'.repeat(64),stage:'received'}})
   return text({})}},
  tool:{call:async args=>{calls.push({toolCall:args});return {}}},
  agent:{list:async()=>[],spawn:async args=>{spawns.push(args);return {agentId:'actor-'+label}}},
  env:{get:async()=>'x'.repeat(40)},
  usage:{},ui:{log:text=>{logs.push(String(text))},invalidate:()=>{},open:async()=>{}},clock:{after:()=>({cancel(){}})},
 }
 return {$,calls,sends,spawns,logs,writes}
}
// A decision without ack_memo: the host has no memo to write the ACK with.
const good=JSON.stringify({understanding:'You want the CSV export queued as new Work.',
 decision:{action:'create',kind:'request',title:'CSV export',summary:'queue CSV export',reply:'queued',refs:['41','40']},
 expected_version:3,sent_via:['mcp__walkie__walkie_call_tool']})
// 166788: the same decision with the one-line memo the host ACKs with.
const memoed=JSON.stringify({...JSON.parse(good),ack_memo:'CSV export 요청을 새 Work로 등록합니다',sent_via:undefined})
const acked=[{state:'ack',version:1,at:'2026-11-27T06:00:00Z',memo:'새 Work로 큐 등록'}]
// The receipt id 'e'*64 as the event's own ACK idempotency key (UUID layout).
const CLIENT='eeeeeeee-eeee-4eee-aeee-eeeeeeeeeeee'
const prose='결정 JSON 없이 끝난 답입니다.'
const badSummary=JSON.stringify({...JSON.parse(good),decision:{...JSON.parse(good).decision,summary:''}})
const out={}
async function scenario(label,answers,options){
 const host=run(label,options)
 await startSide(host.$); await pollSide(host.$,'claude:parent-'+label)
 for (const answer of answers) await completeSide(host.$,{agentId:'actor-'+label,reason:'answer',answer,usage:null})
 const {calls,sends,spawns,logs,writes}=host
 let prompt={}
 try { prompt=JSON.parse(spawns[0]?.prompt || '{}') } catch {}
 const resolve=calls.find(c=>c.name==='work_side_resolve')
 out[label]={
  promptAck:prompt.ack || null,
  promptInstruction:typeof prompt.instruction==='string' ? prompt.instruction : '',
  sends:sends.map(s=>({to:s.to?.agentId,ackText:/ACK 메모가 없습니다/.test(s.text),asksMemo:/"ack_memo"/.test(s.text),
   namesMessage:/41|172058/.test(s.text),allowsTools:!/Do not call tools/.test(s.text),namesClient:s.text.includes(CLIENT),
   forbidsDirectWrite:/messages\.work\.update를 직접 부르지 마십시오/.test(s.text)})),
  writes,
  resolveAck:resolve?.args?._host?.work_ack || null,
  understandingBeforeAck:(()=>{const u=calls.findIndex(c=>c.name==='work_side_understanding');
   const w=calls.findIndex(c=>c.name==='walkie_messages_work_update');return u>=0&&w>=0 ? u<w : null})(),
  shortfallLogs:logs.filter(text=>/without the ACK|without the wait check/.test(text)),
  readbacks:calls.filter(c=>c.name==='walkie_call_tool'&&c.args?.operation_id==='messages.work.get')
   .map(c=>c.args.arguments),
  resolves:calls.filter(c=>c.name==='work_side_resolve').length,
  failures:calls.filter(c=>c.name==='work_side_fail').map(c=>({category:c.args.category,reason:c.args.reason,
   held:c.args.held_decision ?? null}))}
}
// No ACK of this agent yet (another agent's ACK does not count): one correction
// naming the ACK, the actor ACKs, and the second answer commits.
await scenario('missing_then_acked',[good,good],{work:sent=>sent ? [row(OTHER,acked),row(SELF,acked)] : [row(OTHER,acked),row(SELF,[])]})
// Never ACKed: one correction naming the ACK; a second answer without it still
// commits its decision (Andy 2026-11-27 9d0578fb1be6: a release of n2967/n2968
// was dropped as invalid_answer) and the host logs what was missing.
await scenario('missing_twice',[good,good],{work:()=>[row(SELF,[])]})
// A gate correction does not use up the correction for the answer's shape
// (Andy 2026-11-27 b386e8da7270): ACK missing, then prose, then a decision.
await scenario('ack_then_prose',[good,prose,good],{work:()=>[row(SELF,[])]})
// The shape refusal after a gate correction still gets its own correction
// (b386e8da7270 was an over-long summary in the answer to a wait-check correction).
await scenario('ack_then_bad_summary',[good,badSummary,good],{work:()=>[row(SELF,[])]})
// An ACK without its note is not the required ACK.
await scenario('ack_without_memo',[good,good],{work:()=>[row(SELF,[{state:'ack',version:1,at:'x',memo:null}])]})
// Already ACKed with a memo (a later state keeps the ACK in history): commits at once.
await scenario('acked',[good],{work:()=>[row(SELF,[...acked,{state:'processing',version:2,at:'y',memo:null}])]})
// No ACK in the guidance: no readback, nothing changes.
await scenario('no_guidance',[good],{guidance:null})
// The readback itself fails: that proves nothing missing, so the decision commits.
await scenario('readback_unavailable',[good],{readbackFails:true})
await scenario('expired_before_prepare',[good],{work:()=>[row(SELF,acked)],expires:true})
// 166788 H1: no status of this agent yet; the actor gives ack_memo and the host
// writes the first ACK (version 0, the event's own client_id), reads it back,
// and only then sends the understanding and commits. No correction.
await scenario('host_first_ack',[memoed])
// 166788 item 2: an approval with a note names the note message in work_ack;
// the ACK goes there, not to the event's message.
await scenario('host_ack_note_target',[memoed],{workAck:{required:true,message_id:'172058',conversation_id:CONVERSATION}})
// work_ack.required false: no ACK is written even when the guidance text names one.
await scenario('work_ack_not_required',[memoed],{workAck:{required:false,message_id:null,conversation_id:CONVERSATION}})
// The write is lost (timeout applied nowhere): read back twice, never posted or
// committed; the event fails to main once, never re-sent blindly.
await scenario('host_ack_unconfirmed',[memoed],{dropWrite:true})
// Missing memo: one correction asking only for ack_memo (no direct write), then the memo commits.
await scenario('memo_after_correction',[good,memoed])
// 166788 G1: the read-back throws after the write. That is the same as an ACK
// not read back: one re-check, then nothing posted or committed; the decision
// goes to main with the original instead of being dropped.
await scenario('host_ack_read_throws',[memoed],{readbackThrowsAfter:1})
// 166788 G5: Walkie answers 409 because main ACKed with a memo first. The host
// re-reads, takes that ACK as present, and writes once only.
await scenario('host_ack_conflict_present',[memoed],{conflictWith:{state:'ack',version:1,at:'m',memo:'메인이 먼저 확인'}})
console.log(JSON.stringify(out))
