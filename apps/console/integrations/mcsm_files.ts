// Experimental legacy upload/download only. Chunk writers are deliberately not exposed.
import http from "http";
import https from "https";
import { createHash } from "crypto";
import { pipeline } from "stream";
import type { IncomingMessage } from "http";
import { identity, live, Identity } from "./skyski_socket";
import users from "./user_service";
import { isHaveInstanceByUuid } from "./permission_service";
import RemoteServiceSubsystem from "./remote_service";
import RemoteRequest from "./remote_command";
import { timeUuid } from "./password";
import { verifyProxyToken } from "./gateway_token";
import { systemConfig } from "../setting";
import { handleChunk } from "./skyski_chunks";

type Op="download"|"upload";
interface Grant extends Identity {uid:string;daemonId:string;instanceUuid:string;op:Op;expires:number}
const grants=new Map<string,Grant>();
const digest=(value:string)=>createHash("sha256").update(value).digest("hex");
function permitted(g:Grant){
  const user=users.getInstance(g.uid);
  return !!user&&user.ssoBound&&user.ssoSub===g.subject&&user.permission>=1&&
    (systemConfig?.canFileManager!==false||user.permission>=10)&&isHaveInstanceByUuid(g.uid,g.daemonId,g.instanceUuid);
}
function same(a:Identity,b:Identity){return a.host===b.host&&a.subject===b.subject&&a.epoch===b.epoch&&a.lease===b.lease}
export function bindFileToken(req:IncomingMessage,token:string,uid:string,daemonId:string,instanceUuid:string,op:Op){
  if(!process.env.SKYSKI_MCSM_GATEWAY_KEY)return;
  const id=identity(req,"file");
  if(!id)throw new Error("Managed file transfers are disabled");
  const g:Grant={...id,uid,daemonId,instanceUuid,op,expires:Date.now()+120000};
  if(!permitted(g))throw new Error("Managed file permission denied");
  for(const [k,v] of grants)if(v.expires<=Date.now())grants.delete(k);
  if(grants.size>=4096)throw new Error("Too many file grants");
  grants.set(digest(token),g);
}
function deny(ctx:any,message="Console file authorization required"){ctx.status=403;ctx.body=message}
export async function handleManagedFile(ctx:any):Promise<void>{
  const id=identity(ctx.req,"file");
  if(!id)return deny(ctx);
  if(ctx.path.startsWith("/upload-new/")||ctx.path.startsWith("/upload-piece/")){
    return await handleChunk(ctx,id,async(raw:string)=>{
      if(raw.length>4096)return null;
      const key=digest(raw),grant=grants.get(key);
      if(!grant||grant.op!=="upload"||grant.expires<=Date.now()||!same(id,grant)||!permitted(grant)||!await live(id,"file")||grants.get(key)!==grant)return null;
      const binding=verifyProxyToken(raw,"upload");grants.delete(key);
      if(!binding||binding.daemonId!==grant.daemonId||binding.instanceUuid!==grant.instanceUuid)return null;
      return {...grant,target:binding.target};
    },permitted);
  }
  const parts=ctx.path.split("/");
  const op:Op=parts[1]==="download"?"download":"upload";
  if((op==="download"&&(ctx.method!=="GET"||parts.length!==4))||(op==="upload"&&(ctx.method!=="POST"||parts.length!==3)))return deny(ctx);
  if(op==="upload"&&ctx.get("Origin")!=="https://"+id.host)return deny(ctx);
  if(op==="download"&&ctx.get("Sec-Fetch-Site")==="cross-site")return deny(ctx);
  let name="";
  if(op==="download"){
    try{name=decodeURIComponent(parts[3])}catch{return deny(ctx)}
    if(!name||name==="."||name===".."||/[\\/\x00-\x1f\x7f]/.test(name)||name.length>255)return deny(ctx);
    if(Object.keys(ctx.query).length)return deny(ctx);
  }else{
    if(Object.keys(ctx.query).some(k=>!["overwrite","unzip"].includes(k)))return deny(ctx);
    if(ctx.query.unzip!==undefined&&!["false","0"].includes(ctx.query.unzip))return deny(ctx);
    if(ctx.query.overwrite!==undefined&&!["true","false"].includes(ctx.query.overwrite))return deny(ctx);
    if(!/^multipart\/form-data\s*;/i.test(ctx.get("Content-Type")))return deny(ctx);
  }
  const token=parts[2];if(!token||token.length>4096)return deny(ctx);
  const key=digest(token),g=grants.get(key);
  if(!g||g.op!==op||g.expires<=Date.now()||!same(id,g)||!permitted(g)||!await live(id,"file"))return deny(ctx);
  // Recheck after the await, then atomically consume our grant and native nonce.
  if(grants.get(key)!==g)return deny(ctx);
  const binding=verifyProxyToken(token,op);grants.delete(key);
  if(!binding||binding.daemonId!==g.daemonId||binding.instanceUuid!==g.instanceUuid)return deny(ctx);
  const remote=RemoteServiceSubsystem.getInstance(g.daemonId);
  if(!remote||!remote.available){ctx.status=502;ctx.body="Daemon unavailable";return}
  const pass=timeUuid();
  try{
    await new RemoteRequest(remote).request("passport/register",{name:op,password:pass,parameter:op==="download"?{fileName:binding.target,instanceUuid:g.instanceUuid}:{uploadDir:binding.target,instanceUuid:g.instanceUuid}});
  }catch{ctx.status=502;ctx.body="Daemon unavailable";return}
  if(!permitted(g)||!await live(id,"file")||ctx.req.aborted||ctx.res.destroyed)return deny(ctx);
  const scheme=systemConfig?.ssl?"https":"http",transport=systemConfig?.ssl?https:http;
  const base=scheme+"://"+remote.config.addr+remote.config.canonicalPrefix;
  const url=base+"/"+op+"/"+encodeURIComponent(pass)+(op==="download"?"/"+encodeURIComponent(name):"?overwrite="+(ctx.query.overwrite==="false"?"false":"true"));
  const headers:http.OutgoingHttpHeaders={};
  for(const k of op==="download"?["range"]:["content-type","content-length"]){
    const v=ctx.req.headers[k];if(typeof v==="string")headers[k]=v;
  }
  // Claim response before starting the stream. Abort both directions if authorization changes.
  ctx.respond=false;
  await new Promise<void>(resolve=>{
    let upstream:http.ClientRequest|undefined,response:http.IncomingMessage|undefined,done=false,checking=false;
    const finish=(abort:boolean)=>{
      if(done)return;done=true;clearInterval(timer);
      if(abort){upstream?.destroy();response?.destroy();if(!ctx.res.destroyed)ctx.res.destroy()}
      resolve();
    };
    const timer=setInterval(async()=>{if(done||checking)return;checking=true;try{
      if(!permitted(g)||!await live(id,"file"))finish(true);
    }catch{finish(true)}finally{checking=false}},1000);
    ctx.res.once("finish",()=>finish(false));ctx.res.once("close",()=>finish(!ctx.res.writableFinished));
    ctx.req.once("aborted",()=>finish(true));
    try{
      upstream=transport.request(url,{method:ctx.method,headers,agent:false},res=>{
        response=res;if(done){res.destroy();return}
        // Prevent revoked or disabled sessions from receiving even the first response bytes.
        res.pause();void (async()=>{
          if(!permitted(g)||!await live(id,"file")||done){finish(true);return}
          ctx.res.statusCode=res.statusCode||502;
          for(const k of ["content-type","content-length","accept-ranges","content-range","etag","last-modified"]){
            const v=res.headers[k];if(v!==undefined)ctx.res.setHeader(k,v);
          }
          ctx.res.setHeader("Cache-Control","no-store");ctx.res.setHeader("X-Content-Type-Options","nosniff");
          if(op==="download"){
            ctx.res.setHeader("Content-Disposition","attachment; filename*=UTF-8''"+encodeURIComponent(name).replace(/['()*]/g,c=>"%"+c.charCodeAt(0).toString(16).toUpperCase()));
            ctx.res.setHeader("Content-Security-Policy","sandbox; default-src 'none'");
          }
          pipeline(res,ctx.res,err=>finish(!!err));
        })().catch(()=>finish(true));
      });
      upstream.on("error",()=>{if(done)return;if(!ctx.res.headersSent&&!ctx.res.destroyed){ctx.res.statusCode=502;ctx.res.end("Daemon transfer failed")}else finish(true)});
      upstream.setTimeout(60000,()=>finish(true));
      if(op==="download")upstream.end();else pipeline(ctx.req,upstream,err=>{if(err)finish(true)});
    }catch{finish(true)}
  });
}
