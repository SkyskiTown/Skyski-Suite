// Daemon-side prerequisite for managed chunk upload. Off by default.
// The panel must eventually derive the owner from a validated Console session.
// Never accept browser-supplied owner/key headers at the public gateway.
import { createHmac, timingSafeEqual } from "crypto";

const owners=new WeakMap<object,string>();
let queue:Promise<unknown>=Promise.resolve();
export function managedChunks(){return process.env.SKYSKI_MCSM_CHUNK_KEY!==undefined}
export function chunkOwner(ctx:any):string|null{
  if(!managedChunks())return null;
  const secret=process.env.SKYSKI_MCSM_CHUNK_KEY||"";
  const supplied=ctx.get("X-Skyski-Chunk-Key"),owner=ctx.get("X-Skyski-Chunk-Owner");
  if(!/^[A-Za-z0-9_-]{32,128}$/.test(secret)||!/^[A-Za-z0-9_-]{32,128}$/.test(supplied)||
    !/^[a-f0-9]{64}$/.test(owner))throw new Error("Managed chunk authorization required");
  const a=Buffer.from(secret),b=Buffer.from(supplied);
  if(a.length!==b.length||!timingSafeEqual(a,b))throw new Error("Managed chunk authorization required");
  return owner;
}
export function checkMissionOwner(owner:string|null,mission:any){
  if(owner!==null&&(mission?.parameter?.skyskiChunkOwner!==owner))throw new Error("Managed chunk mission owner mismatch");
}
export function checkWriterOwner(owner:string|null,writer:object){
  if(owner!==null&&owners.get(writer)!==owner)throw new Error("Managed chunk writer owner mismatch");
}
export function setWriterOwner(owner:string|null,writer:object){
  if(owner===null)return;
  if(owners.has(writer))throw new Error("Managed chunk writer already owned");
  owners.set(writer,owner);
}
export function serializeChunkInit<T>(work:()=>Promise<T>):Promise<T>{
  const result=queue.then(work);
  queue=result.then(()=>undefined,()=>undefined);
  return result;
}
export function validChunkSize(value:number){return Number.isSafeInteger(value)&&value>=0}
export function validChunkOffset(offset:number,length:number,size:number){
  return Number.isSafeInteger(offset)&&offset>=0&&Number.isSafeInteger(length)&&length>0&&
    validChunkSize(size)&&offset<=size&&length<=size-offset;
}
// Half-open byte ranges. Adjacent ranges merge; a one-byte hole must not.
export type ChunkRange={start:number;end:number};
export function mergeChunkRanges(ranges:ChunkRange[],start:number,end:number){
  let i=0;
  while(i<ranges.length&&ranges[i].end<start)i++;
  let first=start,last=end,count=0;
  while(i+count<ranges.length&&ranges[i+count].start<=last){
    first=Math.min(first,ranges[i+count].start);
    last=Math.max(last,ranges[i+count].end);count++;
  }
  ranges.splice(i,count,{start:first,end:last});
}

export function chunkProof(nonce:string){
  if(!/^[a-f0-9]{64}$/.test(nonce)||!managedChunks())throw new Error("Invalid chunk probe");
  return createHmac("sha256",process.env.SKYSKI_MCSM_CHUNK_KEY||"").update("skyski-chunk-v1:"+nonce).digest("hex");
}
export function ownsWriter(owner:string,writer:object){return owners.get(writer)===owner}
const canceled=new Map<string,number>();
export function cancelOwner(owner:string){
  const now=Date.now();for(const [key,expiry] of canceled)if(expiry<=now)canceled.delete(key);
  if(canceled.size>=8192&&!canceled.has(owner))throw new Error("Chunk cancellation capacity exhausted");
  canceled.set(owner,now+2*60*60*1000);
}
export function checkActiveOwner(owner:string|null){
  if(owner!==null&&(canceled.get(owner)||0)>Date.now())throw new Error("Managed chunk task canceled");
}
