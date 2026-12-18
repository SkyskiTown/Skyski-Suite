// Opt-in chunk bridge. Browser handles never contain the daemon writer ID or credential.
import http from "http";
import https from "https";
import { createHash, createHmac, randomBytes } from "crypto";
import { pipeline } from "stream";
import { Identity, live } from "./skyski_socket";
import RemoteServiceSubsystem from "./remote_service";
import RemoteRequest from "./remote_command";
import { timeUuid } from "./password";
import { systemConfig } from "../setting";

interface Grant extends Identity {uid:string;daemonId:string;instanceUuid:string;op:"upload"|"download";expires:number;target:string}
type Authorize=(grant:Grant)=>boolean;
type Task={id:string;owner:string;index:string;grant:Grant;base:string;secret:string;nativeId?:string;expires:number;permit:Authorize;busy:boolean;inflight:number;cancelled:boolean;cleaning:boolean;abort:Set<()=>void>};
type Reply={status:number;body:string;complete:boolean};
const tasks=new Map<string,Task>(),byTarget=new Map<string,Task>();
const hex=()=>randomBytes(32).toString("hex");
const digest=(value:string)=>createHash("sha256").update(value).digest("hex");
const deny=(ctx:any,message="Console file authorization required",status=403)=>{ctx.status=status;ctx.body=message;};
const active=async(t:Task)=>!t.cancelled&&Date.now()<t.expires&&t.permit(t.grant)&&await live(t.grant,"file")&&!t.cancelled;
const match=(a:Identity,b:Identity)=>a.host===b.host&&a.subject===b.subject&&a.epoch===b.epoch&&a.lease===b.lease;
const route=(t:Task,op:string,key:string,query="")=>t.base+"/"+op+"/"+encodeURIComponent(key)+query;
function call(t:Task,url:string,method:string,ctx?:any,cleanup=false):Promise<Reply>{
  return new Promise((resolve,reject)=>{
    let settled=false,req:http.ClientRequest;
    const fail=(err:Error)=>{if(settled)return;settled=true;clearTimeout(deadline);t.abort.delete(abort);reject(err)};
    const abort=()=>{req?.destroy();fail(new Error("Chunk request canceled"))};
    const deadline=setTimeout(abort,30000);
    const headers:http.OutgoingHttpHeaders={"X-Skyski-Chunk-Key":t.secret,"X-Skyski-Chunk-Owner":t.owner};
    if(ctx){for(const k of ["content-type","content-length"]){const v=ctx.req.headers[k];if(typeof v==="string")headers[k]=v}}
    if(!ctx&&method==="POST")headers["Content-Length"]="0";
    if(!cleanup)t.abort.add(abort);
    try{
      req=(url.startsWith("https:")?https:http).request(url,{method,headers,agent:false},res=>{
        const blocks:Buffer[]=[];let size=0;
        res.on("data",(b:Buffer)=>{size+=b.length;if(size>65536){res.destroy();abort()}else blocks.push(b)});
        res.on("error",abort);
        res.on("end",()=>{if(settled)return;settled=true;clearTimeout(deadline);t.abort.delete(abort);resolve({status:res.statusCode||502,body:Buffer.concat(blocks).toString(),complete:res.headers["x-skyski-chunk-complete"]==="1"})});
      });
      req.on("error",fail);
      if(ctx){ctx.req.once("aborted",abort);ctx.res.once("close",()=>{if(!ctx.res.writableFinished)abort()});pipeline(ctx.req,req,err=>{if(err)fail(err)})}
      else req.end();
    }catch(err){fail(err as Error)}
  });
}
function forget(t:Task){tasks.delete(t.id);if(byTarget.get(t.index)===t)byTarget.delete(t.index)}
async function cancel(t:Task):Promise<boolean>{
  t.cancelled=true;for(const abort of [...t.abort])abort();
  if(t.cleaning||t.busy)return false;t.cleaning=true;
  try{
    const r=await call(t,route(t,"upload-new",t.owner,"?cancelOwner=true"),"POST",undefined,true);
    if(r.status===200&&r.body==="OK"){forget(t);return true}
    return false;
  }catch{return false}finally{t.cleaning=false}
}
let sweepRunning=false;
const timer=setInterval(async()=>{
  if(sweepRunning)return;sweepRunning=true;
  try{await Promise.all([...tasks.values()].map(async t=>{try{if(!await active(t))await cancel(t)}catch{await cancel(t)}}))}
  finally{sweepRunning=false}
},1000);timer.unref();
function parseInit(r:Reply,t:Task){
  if(r.status!==200)throw new Error("Daemon rejected chunk task");
  const b=JSON.parse(r.body),id=b?.data?.id,received=b?.data?.received;
  if(typeof id!=="string"||!/^[A-Za-z0-9_-]{1,128}$/.test(id)||!Array.isArray(received)||received.length>100000||
    received.some((x:any)=>!Number.isSafeInteger(x.start)||!Number.isSafeInteger(x.end)||x.start<0||x.end<x.start))throw new Error("Invalid daemon chunk reply");
  if(t.nativeId&&t.nativeId!==id)throw new Error("Daemon writer changed");
  t.nativeId=id;return {data:{id:t.id,received},status:200};
}
export async function handleChunk(ctx:any,id:Identity,claim:(raw:string)=>Promise<Grant|null>,permit:Authorize){
  const secret=process.env.SKYSKI_MCSM_CHUNK_KEY||"";
  if(process.env.SKYSKI_MCSM_CHUNKS_ENABLED!=="1"||!/^[A-Za-z0-9_-]{32,128}$/.test(secret)||secret===process.env.SKYSKI_MCSM_GATEWAY_KEY)return deny(ctx,"Console chunk transfers are not enabled");
  if(ctx.method!=="POST"||ctx.get("Origin")!=="https://"+id.host)return deny(ctx);
  const parts=ctx.path.split("/");if(parts.length!==3)return deny(ctx);
  const raw=parts[2],isPiece=parts[1]==="upload-piece",isStop=ctx.query.stop==="true"||ctx.query.stop==="1";
  if(isPiece||isStop){
    const t=tasks.get(raw);
    if(!t||!match(id,t.grant)||!await active(t)||!t.nativeId)return deny(ctx);
    if(isStop){
      if(isPiece||Object.keys(ctx.query).some(k=>k!=="stop"))return deny(ctx);
      const ok=await cancel(t);if(ok){ctx.body="OK";return}return deny(ctx,"Chunk cancellation pending",503);
    }
    if(Object.keys(ctx.query).some(k=>k!=="offset")||!(/^\d+$/.test(ctx.query.offset||""))||
      !Number.isSafeInteger(Number(ctx.query.offset))||!/^multipart\/form-data\s*;/i.test(ctx.get("Content-Type"))||
      !/^\d+$/.test(ctx.get("Content-Length"))||Number(ctx.get("Content-Length"))>3*1024*1024||t.inflight>=5||t.busy)return deny(ctx,"Invalid or busy chunk request",409);
    t.inflight++;
    try{
      const r=await call(t,route(t,"upload-piece",t.nativeId,"?offset="+encodeURIComponent(ctx.query.offset)),"POST",ctx);
      if(!await active(t))return deny(ctx);
      if(r.status!==200||r.body!=="OK")return deny(ctx,"Daemon rejected chunk",409);
      if(r.complete)forget(t);ctx.body="OK";
    }catch{return deny(ctx,"Chunk transfer interrupted; retry within current session",502)}
    finally{t.inflight--}
    return;
  }
  if(parts[1]!=="upload-new"||Object.keys(ctx.query).some(k=>!["filename","size","sum","overwrite","unzip","deleteAfterUnzip","code"].includes(k)))return deny(ctx);
  const name=ctx.query.filename,size=Number(ctx.query.size);
  if(typeof name!=="string"||!name||name==="."||name===".."||/[\\/\x00-\x1f\x7f]/.test(name)||name.length>255||
    !/^\d+$/.test(ctx.query.size||"")||!Number.isSafeInteger(size)||size>100*1024*1024*1024||
    ctx.query.overwrite!=="false"||[ctx.query.unzip,ctx.query.deleteAfterUnzip].some(v=>v!==undefined&&!["false","0"].includes(v))||
    (ctx.query.code!==undefined&&ctx.query.code!=="")||(ctx.query.sum!==undefined&&ctx.query.sum!=="")||
    (ctx.get("Content-Length")&&!["0"].includes(ctx.get("Content-Length"))))return deny(ctx,"Invalid managed chunk initialization");
  const grant=await claim(raw);if(!grant)return deny(ctx);
  const index=digest(JSON.stringify([grant.lease,grant.uid,grant.daemonId,grant.instanceUuid,grant.target,name,size]));
  let t=byTarget.get(index);
  if(t){
    if(!await active(t)||t.busy||t.inflight||!t.nativeId)return deny(ctx,"Chunk task busy or canceled",409);
    t.busy=true;
    try{
      const r=await call(t,route(t,"upload-new",t.nativeId,"?status=true"),"POST");
      if(!await active(t))return deny(ctx);
      if(r.status===404){forget(t);return deny(ctx,"Chunk task no longer exists",409)}
      ctx.body=parseInit(r,t);return;
    }catch{return deny(ctx,"Chunk status unavailable",502)}finally{t.busy=false}
  }
  if(tasks.size>=64)return deny(ctx,"Too many managed chunk tasks",503);
  const remote=RemoteServiceSubsystem.getInstance(grant.daemonId);
  if(!remote||!remote.available)return deny(ctx,"Daemon unavailable",502);
  const base=(systemConfig?.ssl?"https":"http")+"://"+remote.config.addr+remote.config.canonicalPrefix;
  t={id:hex(),owner:hex(),index,grant,base,secret,expires:Date.now()+60*60*1000,permit,busy:true,inflight:0,cancelled:false,cleaning:false,abort:new Set()};
  tasks.set(t.id,t);byTarget.set(index,t);
  try{
    const nonce=hex(),proof=await call(t,route(t,"_skyski/chunk-probe",nonce),"GET");
    const expected=createHmac("sha256",secret).update("skyski-chunk-v1:"+nonce).digest("hex");
    if(proof.status!==200||proof.body!==expected){forget(t);return deny(ctx,"Patched daemon chunk capability required",502)}
    if(!await active(t))throw new Error("revoked");
    const pass=timeUuid();
    await new RemoteRequest(remote).request("passport/register",{name:"upload",password:pass,parameter:{uploadDir:grant.target,instanceUuid:grant.instanceUuid,skyskiChunkOwner:t.owner}});
    if(!await active(t))throw new Error("revoked");
    const params=new URLSearchParams({filename:name,size:String(size),overwrite:"false",unzip:"false"});
    const r=await call(t,route(t,"upload-new",pass,"?"+params),"POST");
    if(!await active(t))throw new Error("revoked");
    const reply=parseInit(r,t);if(r.complete)forget(t);ctx.body=reply;
  }catch{t.cancelled=true;return deny(ctx,"Daemon chunk initialization rejected",409)}
  finally{t.busy=false;if(t.cancelled)void cancel(t)}
}
