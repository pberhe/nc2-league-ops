const c=require('crypto');
const {LambdaClient,InvokeCommand}=require('@aws-sdk/client-lambda');
const lam=new LambdaClient({});
const E=process.env;
const PK=c.createPublicKey({key:Buffer.concat([Buffer.from('302a300506032b6570032100','hex'),Buffer.from(E.PUBLIC_KEY,'hex')]),format:'der',type:'spki'});
const ok=o=>({statusCode:200,headers:{'content-type':'application/json'},body:JSON.stringify(o)});
const say=t=>ok({type:4,data:{content:t,flags:64}});
// perm: Discord permission bit the caller needs (16 = Manage Channels, 0 = anyone)
// flags: 64 = only the caller sees the reply, 4096 = public but silent (no notifications)
const SECTIONS=['General','Trading','Scheduling','Position changes','Streaming','Gameplay','4th down'];
const CMDS={
  'clear-archive':{fn:E.JANITOR,perm:16n,flags:64,args:o=>({dry_run:(o.mode||'delete')!=='delete'})},
  'rules':{fn:E.RULES,perm:0n,flags:4096,args:o=>({query:o.search})},
  'unplayed':{fn:E.UNPLAYED,perm:16n,flags:4096,args:()=>({action:'report'})}
};
exports.handler=async ev=>{
  const h=ev.headers||{};
  const body=ev.isBase64Encoded?Buffer.from(ev.body||'','base64').toString():(ev.body||'');
  let v=false;
  try{v=c.verify(null,Buffer.from(h['x-signature-timestamp']+body),PK,Buffer.from(h['x-signature-ed25519'],'hex'));}catch(e){}
  if(!v)return{statusCode:401,body:'invalid request signature'};
  const i=JSON.parse(body);
  if(i.type===1)return ok({type:1});
  if(i.type===4){ // autocomplete: suggest section names while typing /rules
    const q=String(i.data.options?.[0]?.value||'').trim();
    const opts=SECTIONS.filter(s=>s.toLowerCase().includes(q.toLowerCase()));
    if(q&&!opts.some(s=>s.toLowerCase()===q.toLowerCase()))opts.unshift(q);
    return ok({type:8,data:{choices:opts.slice(0,25).map(s=>({name:s.slice(0,100),value:s.slice(0,60)}))}});
  }
  const cmd=i.type===2&&CMDS[i.data.name];
  if(!cmd)return say('Unknown command.');
  if(i.guild_id!==E.GUILD_ID)return say('Not available in this server.');
  if(cmd.perm&&!(BigInt(i.member?.permissions||'0')&cmd.perm))return say('You need Manage Channels to use this.');
  const o=Object.fromEntries((i.data.options||[]).map(x=>[x.name,x.value]));
  await lam.send(new InvokeCommand({FunctionName:cmd.fn,InvocationType:'Event',
    Payload:JSON.stringify({...cmd.args(o),interaction_token:i.token,user:i.member?.user?.username})}));
  return ok({type:5,data:{flags:cmd.flags}});
};
