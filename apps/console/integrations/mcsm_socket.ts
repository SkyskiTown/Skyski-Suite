// Experimental managed terminal: dedicated connection per browser, fail closed.
import http, { IncomingMessage } from "http";
import { createHash, timingSafeEqual } from "crypto";
import type { Socket } from "socket.io";
import { io, Socket as DaemonSocket } from "socket.io-client";
import { systemConfig } from "../setting";
import users from "./user_service";
import { isHaveInstanceByUuid } from "./permission_service";
import RemoteServiceSubsystem from "./remote_service";
import RemoteRequest from "./remote_command";
import { timeUuid } from "./password";
import { verifyProxyToken, revokeStreamNonce } from "./gateway_token";

export interface Identity {subject:string;epoch:string;lease:string;host:string}
interface Grant extends Identity {uid:string;daemonId:string;instanceUuid:string;expires:number}
const grants=new Map<string,Grant>();
const commands=["stream/input","stream/write","stream/resize","stream/detail"];
const outputs=["instance/stdout","instance/stopped","instance/opened","instance/failure","stream/detail"];
const digest=(value:string)=>createHash("sha256").update(value).digest("hex");
function same(a:string,b:string){const x=Buffer.from(a),y=Buffer.from(b);return x.length===y.length&&timingSafeEqual(x,y)}
function header(req:IncomingMessage,key:string){const v=req.headers[key];return typeof v==="string"?v:""}
function enabled(feature:"socket"|"file"="socket"){
  return process.env[feature==="socket"?"SKYSKI_MCSM_SOCKET_ENABLED":"SKYSKI_MCSM_FILES_ENABLED"]==="1"&&!!process.env.SKYSKI_MCSM_GATEWAY_KEY&&
    systemConfig?.dataPlane==="proxy"&&systemConfig?.ssoEnabled&&systemConfig?.ssoOnlyMode&&
    !systemConfig?.enableApiKey&&!systemConfig?.prefix;
}
export function identity(req:IncomingMessage,feature:"socket"|"file"="socket"):Identity|null {
  const key=process.env.SKYSKI_MCSM_GATEWAY_KEY||"",host=process.env.SKYSKI_MCSM_GATEWAY_HOST||"";
  const subject=header(req,"x-skyski-subject"),epoch=header(req,"x-skyski-session"),lease=header(req,"x-skyski-mcsm-lease");
  if(!enabled(feature)||!/^[A-Za-z0-9_-]{32,128}$/.test(key)||!same(header(req,"x-skyski-mcsm-gateway"),key)||
    !/^[a-z0-9.-]+$/.test(host)||header(req,"host")!==host||
    !/^[A-Za-z0-9_-]{43}$/.test(subject)||!/^[a-f0-9]{64}$/.test(epoch)||!/^[a-f0-9]{64}\.[a-f0-9]{64}$/.test(lease))return null;
  return {subject,epoch,lease,host};
}
export function live(id:Identity,feature:"socket"|"file"="socket"):Promise<boolean>{
  const port=Number(process.env.SKYSKI_MCSM_CONSOLE_PORT);
  if(!enabled(feature)||!Number.isInteger(port)||port<1||port>65535)return Promise.resolve(false);
  return new Promise(resolve=>{
    let settled=false;
    const finish=(ok:boolean)=>{if(!settled){settled=true;clearTimeout(deadline);resolve(ok)}};
    const req=http.request({hostname:"127.0.0.1",port,path:"/internal/mcsm/revalidate",method:"GET",agent:false,
      headers:{Host:id.host,"X-Skyski-Mcsm-Gateway":process.env.SKYSKI_MCSM_GATEWAY_KEY||"",
        "X-Skyski-Subject":id.subject,"X-Skyski-Session":id.epoch,"X-Skyski-Mcsm-Lease":id.lease}},
      res=>{res.resume();finish(res.statusCode===204)});
    const deadline=setTimeout(()=>{req.destroy();finish(false)},1500);
    req.on("error",()=>finish(false));req.end();
  });
}
function permitted(g:Grant){
  const user=users.getInstance(g.uid);
  return !!user&&user.ssoBound&&user.ssoSub===g.subject&&user.permission>=1&&
    isHaveInstanceByUuid(g.uid,g.daemonId,g.instanceUuid);
}
export async function authorizeSocket(req:IncomingMessage){
  if(!process.env.SKYSKI_MCSM_GATEWAY_KEY)return true;
  const id=identity(req);
  return !!id&&header(req,"origin")==="https://"+id.host&&await live(id);
}
export function bindStreamToken(req:IncomingMessage,token:string,uid:string,daemonId:string,instanceUuid:string){
  if(!process.env.SKYSKI_MCSM_GATEWAY_KEY)return;
  const id=identity(req);
  if(!id)throw new Error("Managed terminal is disabled");
  const g={...id,uid,daemonId,instanceUuid,expires:Date.now()+300000};
  if(!permitted(g))throw new Error("Managed terminal permission denied");
  for(const [k,v] of grants)if(v.expires<=Date.now())grants.delete(k);
  if(grants.size>=4096)throw new Error("Too many terminal grants");
  grants.set(digest(token),g);
}
export function bindManagedSocket(socket:Socket){
  const id=identity(socket.request);
  if(!id){socket.disconnect(true);return}
  let grant:Grant|undefined, token="", daemon:DaemonSocket|undefined, closed=false, authenticating=false, ready=false;
  let pending=0, chain=Promise.resolve(), checking=false;
  const stop=()=>{if(closed)return;closed=true;clearInterval(timer);clearTimeout(authDeadline);
    if(token)revokeStreamNonce(token);daemon?.removeAllListeners();daemon?.disconnect();if(socket.connected)socket.disconnect(true);else socket.conn.close()};
  const authorized=async()=>!closed&&await live(id)&&!closed&&(!grant||permitted(grant));
  const enqueue=(work:()=>Promise<void>)=>{
    if(closed)return;
    if(++pending>64){stop();return}
    chain=chain.then(async()=>{if(!closed)await work()}).catch(()=>stop()).finally(()=>{pending--});
  };
  const timer=setInterval(async()=>{if(checking||closed)return;checking=true;try{if(!await authorized())stop()}catch{stop()}finally{checking=false}},1000);
  const authDeadline=setTimeout(()=>{if(!ready)stop()},12000);
  socket.on("disconnect",stop);
  socket.onAny((event:string)=>{if(event!=="stream/auth"&&!commands.includes(event))stop()});
  socket.on("stream/auth",(arg:any)=>{
    if(authenticating||ready){stop();return}
    authenticating=true;
    enqueue(async()=>{
      const raw=arg?.data?.password;if(typeof raw!=="string"||raw.length>4096){stop();return}
      const key=digest(raw),g=grants.get(key);
      if(!g||g.expires<=Date.now()||g.subject!==id.subject||g.epoch!==id.epoch||g.lease!==id.lease||!permitted(g)||!await authorized()){stop();return}
      // Recheck after awaiting: a concurrent socket may have consumed this grant.
      if(grants.get(key)!==g){stop();return}
      const native=verifyProxyToken(raw,"stream");
      if(!native||native.daemonId!==g.daemonId||native.instanceUuid!==g.instanceUuid){grants.delete(key);stop();return}
      grants.delete(key);grant=g;token=raw;
      const remote=RemoteServiceSubsystem.getInstance(g.daemonId);
      if(!remote||!remote.available||!await authorized()){stop();return}
      const pass=timeUuid();
      await new RemoteRequest(remote).request("passport/register",{name:"stream_channel",password:pass,parameter:{instanceUuid:g.instanceUuid}});
      if(!await authorized()){stop();return}
      daemon=io(remote.realUrl,{path:remote.config.canonicalPrefix+"/socket.io",transports:["websocket"],reconnection:false,forceNew:true});
      daemon.on("connect",()=>daemon?.emit("stream/auth",{data:{password:pass}}));
      daemon.on("connect_error",stop);daemon.on("disconnect",stop);
      daemon.on("stream/auth",(packet:any)=>enqueue(async()=>{
        if(ready||packet?.data!==true||!await authorized()){stop();return}
        ready=true;clearTimeout(authDeadline);socket.emit("stream/auth",{data:true});
      }));
      for(const event of outputs)daemon.on(event,(arg:any)=>enqueue(async()=>{
        if(!ready||!await authorized()){stop();return}socket.emit(event,arg);
      }));
    });
  });
  for(const event of commands)socket.on(event,(arg:any)=>enqueue(async()=>{
    if(!ready||!daemon?.connected||!await authorized()){stop();return}
    daemon.emit(event,arg);
  }));
}
