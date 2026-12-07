// 166788 H5/H6: after a pure answer's public reply is sent, the host passes the
// reply's own message id to the router and, when the router says completed is
// owed, writes it on the ACKed message after reading that ACK, then reads it back.
import {startSide,pollSide} from './side-intake.js'
const ROOM='256a28fd-f1c3-443a-9782-19405288a8d3'
const SELF='9f0c1793-b358-471b-b8ef-0d33be683c20'
const mode=process.argv[2]||'answer'
const calls=[],timers=[]
let row={agent_id:SELF,state:'ack',version:1,memo:'export 상태 문의에 답합니다',history:[]}
let statusJobs=mode==='answer'?1:0
const saved={understanding:'export 상태를 묻습니다',expected_version:4,
 decision:{action:'answer',kind:'status',summary:'export done',reply:'The export finished at 10:00.'}}
let events=[{receipt_id:'e'.repeat(64),generation:'5'.repeat(32),text:'question',event_key:'source:done',
 lease_until:Date.now()/1000+120,work_digest:'d'.repeat(64),
 route:{channel:'external:default',sender_id:'sender',source_kind:'external_event'},proposal:saved}]
const text=value=>({content:[{type:'text',text:JSON.stringify(value)}]})
const hostStore=new Map()
const $={
 state:{get:async ref=>{const held=hostStore.get(ref.plugin+'/'+ref.key);return {value:held?structuredClone(held.value):undefined,version:held?.version||0}},
  set:async (ref,value)=>{const name=ref.plugin+'/'+ref.key,held=hostStore.get(name)||{version:0};hostStore.set(name,{value:structuredClone(value),version:held.version+1});return {isSet:true,version:held.version+1}}},
 session:{model:async()=>'fixture-main',id:async()=>'parent',append:async()=>({uuid:'a'}),messages:async()=>[]},
 prompt:{submit:async args=>({text:args.text})},
 mcp:{connect:async()=>({}),call:async(server,name,args)=>{
  calls.push({server,name,args})
  if(name==='work_side_claim') return text({claim:events.shift()||null,settings:{max_active:2},handoff_replies:[],main_wakes:[]})
  if(name==='work_side_understanding') return text({state:'submitted',receipt_id:args._host.receipt_id})
  if(name==='work_side_resolve') return text({receipt:{receipt_id:args._host.receipt_id,stage:'processed'},
   result:{action:'answer',kind:'status',duplicate:false}})
  if(name==='work_side_reply'&&args._host?.source_status){
   if(args.state==='prepare'){
    if(!statusJobs) return text({state:'submitted',receipt_id:args.receipt_id})
    return text({state:'submitting',attempt_id:'s1',source_status:{adapter:'walkie',server:'walkie',
     target:{conversation_id:ROOM,message_id:'172058'},memo:null,after_ack:true,ack_key:'ack-key',
     complete_key:'complete-key',phase:'completed',send:true}})}
   statusJobs=0
   return text({receipt:{receipt_id:args.receipt_id,stage:'processed'}})}
  if(name==='work_side_reply'&&args.state==='prepare')
   return text({receipt:{receipt_id:args.receipt_id,stage:'processed'},state:'submitting',attempt_id:'r1',
    server:'walkie',tool:'walkie_send_message',arguments:{conversation_id:ROOM,text:'final'}})
  if(name==='work_side_reply') return text({receipt:{receipt_id:args.receipt_id,stage:'processed'},
   ...(mode==='answer'?{source_status_owed:true}:{})})
  // Walkie's send result: {id, client_id} (chat-messages.ts sendChatMessage).
  if(name==='walkie_send_message') return text({id:'172099',client_id:'c'})
  if(name==='walkie_identity') return text({user:{id:SELF}})
  if(name==='walkie_call_tool'&&args.operation_id==='messages.work.get') return text([{agent_id:'other',state:'completed'},row])
  if(name==='walkie_messages_work_update'){row={...row,state:args.state,version:args.version+1,memo:args.memo ?? null};return text(row)}
  if(name==='work_side_fail') return text({receipt:{receipt_id:args._host.receipt_id,stage:'received'}})
  return text({})
 }},
 tool:{list:async()=>[],call:async()=>({text:'stopped'})},
 agent:{list:async()=>[],register:async()=>{},spawn:async()=>({agentId:'actor'})},
 env:{get:async key=>key==='CIEL_RUNTIME_DIRECT_GATEWAY_ACTIVE'?'0':'x'.repeat(40)},
 ui:{log:()=>{},status:()=>{},invalidate:()=>{}},clock:{after:(ms,callback)=>{if(ms<5000) timers.push(callback);return {cancel(){}}}},
}
await startSide($)
await pollSide($,'claude:parent')
while(timers.length) await timers.shift()()
const replyRecord=calls.find(c=>c.name==='work_side_reply'&&c.args.state==='submitted'&&!c.args._host?.source_status)
console.log(JSON.stringify({
 replyMessageId:replyRecord?.args?.message_id ?? null,
 statusWrites:calls.filter(c=>c.name==='walkie_messages_work_update').map(c=>c.args),
 statusRecords:calls.filter(c=>c.name==='work_side_reply'&&c.args._host?.source_status&&c.args.state!=='prepare').map(c=>c.args.state),
 finalState:row.state,
}))
