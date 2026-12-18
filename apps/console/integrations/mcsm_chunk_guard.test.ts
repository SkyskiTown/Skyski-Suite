import { afterEach, describe, expect, it } from "vitest";
import { chunkOwner,checkMissionOwner,checkWriterOwner,setWriterOwner,serializeChunkInit,validChunkSize,validChunkOffset,mergeChunkRanges,managedChunks } from "./skyski_chunk_guard";
const key="local-chunk-test-key-12345678901234567890",a="a".repeat(64),b="b".repeat(64);
const ctx=(secret:string,owner:string)=>({get:(h:string)=>h==="X-Skyski-Chunk-Key"?secret:owner});
afterEach(()=>{delete process.env.SKYSKI_MCSM_CHUNK_KEY});
describe("managed daemon chunk authorization",()=>{
  it("is disabled by default and rejects missing, invalid and forged credentials in managed mode",()=>{
    expect(managedChunks()).toBe(false);expect(chunkOwner(ctx("", ""))).toBeNull();
    process.env.SKYSKI_MCSM_CHUNK_KEY="";expect(()=>chunkOwner(ctx(key,a))).toThrow();
    process.env.SKYSKI_MCSM_CHUNK_KEY=key;
    expect(()=>chunkOwner(ctx("",a))).toThrow();
    expect(()=>chunkOwner(ctx("x".repeat(40),a))).toThrow();
    expect(()=>chunkOwner(ctx(key,"not-an-owner"))).toThrow();
    expect(chunkOwner(ctx(key,a))).toBe(a);
  });
  it("cannot take over another session's mission or writer, or a legacy writer",()=>{
    const mission={parameter:{skyskiChunkOwner:a}},writer={},legacy={};
    expect(()=>checkMissionOwner(a,mission)).not.toThrow();
    expect(()=>checkMissionOwner(b,mission)).toThrow();
    expect(()=>checkMissionOwner(a,{})).toThrow();
    expect(()=>checkWriterOwner(a,legacy)).toThrow();
    setWriterOwner(a,writer);
    expect(()=>checkWriterOwner(a,writer)).not.toThrow();
    expect(()=>checkWriterOwner(b,writer)).toThrow();
    expect(()=>setWriterOwner(b,writer)).toThrow();
  });
  it("serializes initialization even if the preceding request fails",async()=>{
    const steps:string[]=[];let release!:()=>void;
    const gate=new Promise<void>(resolve=>{release=resolve});
    const first=serializeChunkInit(async()=>{steps.push("first");await gate;steps.push("failed");throw new Error("probe")});
    const observed=first.catch(()=>undefined);
    const second=serializeChunkInit(async()=>{steps.push("second");return 2});
    await Promise.resolve();expect(steps).toEqual(["first"]);
    release();await observed;expect(await second).toBe(2);expect(steps).toEqual(["first","failed","second"]);
  });
  it("validates safe integer ranges without overflow",()=>{
    expect(validChunkSize(0)).toBe(true);expect(validChunkSize(-1)).toBe(false);expect(validChunkSize(Infinity)).toBe(false);
    expect(validChunkOffset(0,4,4)).toBe(true);expect(validChunkOffset(4,1,4)).toBe(false);
    expect(validChunkOffset(-1,1,4)).toBe(false);expect(validChunkOffset(0,0,4)).toBe(false);
    expect(validChunkOffset(1.5,1,4)).toBe(false);expect(validChunkOffset(Number.MAX_SAFE_INTEGER,1,Number.MAX_SAFE_INTEGER)).toBe(false);
  });
  it("does not complete a file when even one byte is missing",()=>{
    const ranges:{start:number;end:number}[]=[];
    mergeChunkRanges(ranges,0,3);mergeChunkRanges(ranges,4,8);
    expect(ranges).toEqual([{start:0,end:3},{start:4,end:8}]);
    mergeChunkRanges(ranges,3,4);expect(ranges).toEqual([{start:0,end:8}]);
    mergeChunkRanges(ranges,2,6);expect(ranges).toEqual([{start:0,end:8}]);
  });
});
