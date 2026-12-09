const c=require('crypto');
const {LambdaClient,InvokeCommand}=require('@aws-sdk/client-lambda');
const lam=new LambdaClient({});
const E=process.env;
const PK=c.createPublicKey({key:Buffer.concat([Buffer.from('302a300506032b6570032100','hex'),Buffer.from(E.PUBLIC_KEY,'hex')]),format:'der',type:'spki'});
const ok=o=>({statusCode:200,headers:{'content-type':'application/json'},body:JSON.stringify(o)});
const say=t=>ok({type:4,data:{content:t,flags:64}});
exports.handler=async ev=>{
  const h=ev.headers||{};
  const body=ev.isBase64Encoded?Buffer.from(ev.body||'','base64').toString():(ev.body||'');
  let v=false;
  try{v=c.verify(null,Buffer.from(h['x-signature-timestamp']+body),PK,Buffer.from(h['x-signature-ed25519'],'hex'));}catch(e){}
  if(!v)return{statusCode:401,body:'invalid request signature'};
  const i=JSON.parse(body);
  if(i.type===1)return ok({type:1});
  if(i.type!==2||i.data.name!=='clear-archive')return say('Unknown command.');
  if(i.guild_id!==E.GUILD_ID)return say('Not available in this server.');
  if(!(BigInt(i.member?.permissions||'0')&16n))return say('You need Manage Channels to use this.');
  const mode=(i.data.options||[]).find(o=>o.name==='mode')?.value||'preview';
  await lam.send(new InvokeCommand({FunctionName:E.JANITOR,InvocationType:'Event',
    Payload:JSON.stringify({dry_run:mode!=='delete',interaction_token:i.token,user:i.member?.user?.username})}));
  return ok({type:5,data:{flags:64}});
};
