// Test-only daemon wire protocol fixture. No real game process or file storage.
const { createRequire } = require("node:module");
const { Server } = createRequire(process.argv[2])("socket.io");
const http=require("node:http");
const crypto=require("node:crypto");
const passes=new Map(),writers=new Map(),canceled=new Set(),completed=new Map();
const chunkKey="local-fixture-chunk-key-12345678901234567890";
const server=http.createServer((req,res)=>{
  const url=new URL(req.url,"http://localhost");const [,op,key]=url.pathname.split("/");
  const json=(status,obj)=>{res.writeHead(status,{"Content-Type":"application/json"});res.end(JSON.stringify(obj))};
  if(op==="_fixture"){json(200,{writers:[...writers.values()].map(w=>({name:w.name,received:w.received,bytes:w.bytes.toString("hex")})),canceled:canceled.size,completed:Object.fromEntries(completed)});return}
  if(op==="_skyski"||op==="upload-new"||op==="upload-piece"){
    const owner=req.headers["x-skyski-chunk-owner"];
    if(req.headers["x-skyski-chunk-key"]!==chunkKey||!/^[a-f0-9]{64}$/.test(owner||"")){res.writeHead(403);res.end("denied");return}
    if(op==="_skyski"){res.end(crypto.createHmac("sha256",chunkKey).update("skyski-chunk-v1:"+url.pathname.split("/")[3]).digest("hex"));return}
    if(url.searchParams.get("cancelOwner")==="true"){
      if(key!==owner){res.writeHead(403);res.end();return}
      canceled.add(owner);for(const [id,w] of writers)if(w.owner===owner)writers.delete(id);res.end("OK");return;
    }
    if(canceled.has(owner)){res.writeHead(403);res.end();return}
    if(url.searchParams.get("status")==="true"){
      const w=writers.get(key);if(!w){res.writeHead(404);res.end();return}
      if(w.owner!==owner){res.writeHead(403);res.end();return}
      json(200,{status:200,data:{id:key,received:w.received}});return;
    }
    if(op==="upload-new"){
      const pass=passes.get(key),name=url.searchParams.get("filename"),size=Number(url.searchParams.get("size"));
      if(!pass||pass.name!=="upload"||pass.parameter.skyskiChunkOwner!==owner||url.searchParams.get("overwrite")!=="false"||!Number.isSafeInteger(size)||size<0||size>1024){res.writeHead(403);res.end();return}
      passes.delete(key);
      if([...writers.values()].some(w=>w.name===name)){res.writeHead(409);res.end("collision");return}
      const id=crypto.randomUUID();writers.set(id,{owner,name,size,bytes:Buffer.alloc(size),received:[]});
      json(200,{status:200,data:{id,received:[]}});return;
    }
    const w=writers.get(key);if(!w||w.owner!==owner){res.writeHead(403);res.end();return}
    const body=[];req.on("data",b=>body.push(b));req.on("end",()=>{
      if(canceled.has(owner)||writers.get(key)!==w){res.writeHead(403);res.end();return}
      const raw=Buffer.concat(body),boundary=req.headers["content-type"].split("boundary=")[1];
      const start=raw.indexOf(Buffer.from("\r\n\r\n"))+4,end=raw.lastIndexOf(Buffer.from("\r\n--"+boundary));
      const piece=raw.subarray(start,end),offset=Number(url.searchParams.get("offset"));
      if(offset<0||offset+piece.length>w.size||offset!==(w.received[0]?.end||0)){res.writeHead(400);res.end();return}
      piece.copy(w.bytes,offset);w.received=[{start:0,end:offset+piece.length}];
      if(w.received[0].end===w.size){res.setHeader("X-Skyski-Chunk-Complete","1");writers.delete(key);completed.set(w.name,w.bytes.toString("hex"))}
      res.end("OK");
    });return;
  }
  if(op!=="download"&&op!=="upload"){res.writeHead(404);res.end();return}
  const pass=passes.get(key);
  if(!pass||pass.name!==op){res.writeHead(403);res.end("Denied");return}
  passes.delete(key);
  if(op==="download"){
    if(pass.parameter.fileName==="slow.bin"){
      const chunk=Buffer.alloc(65536,65);let count=0;
      res.writeHead(200,{"Content-Type":"application/octet-stream","Content-Length":chunk.length*160});res.flushHeaders();
      const timer=setInterval(()=>{if(++count===160){clearInterval(timer);res.end(chunk)}else res.write(chunk)},100);
      res.on("close",()=>clearInterval(timer));return;
    }
    const bytes=Buffer.from("fixture-download-bytes");
    if(req.headers.range==="bytes=0-6"){res.writeHead(206,{"Content-Range":"bytes 0-6/"+bytes.length,"Content-Length":7});res.end(bytes.subarray(0,7));return}
    res.writeHead(200,{"Content-Length":bytes.length,"Content-Type":"text/html"});res.end(bytes);return;
  }
  const chunks=[];let size=0;
  req.on("data",b=>{size+=b.length;if(size>1000000)req.destroy();else chunks.push(b)});
  req.on("end",()=>{const raw=Buffer.concat(chunks);if(!raw.includes(Buffer.from("fixture-upload-bytes"))){res.writeHead(400);res.end("wrong bytes");return}
    res.writeHead(200,{"Content-Type":"text/plain"});res.end("OK")});
});
const io=new Server(server,{path:"/socket.io"});
server.listen(Number(process.argv[3]),"127.0.0.1");
io.on("connection",socket=>{
  let control=false,stream=false;
  function reply(event,packet,data,status=200){socket.emit(event,{uuid:packet.uuid,event,status,data})}
  socket.on("auth",p=>{control=p.data==="local-fixture-daemon-key";reply("auth",p,control)});
  socket.on("info/setting",p=>reply("info/setting",p,control));
  socket.on("instance/detail",p=>reply("instance/detail",p,{config:{nickname:"fixture"}}));
  socket.on("passport/register",p=>{
    if(!control||!["stream_channel","download","upload"].includes(p.data?.name)||p.data?.parameter?.instanceUuid!=="fixture-instance"){reply("passport/register",p,{err:"denied"},403);return}
    passes.set(p.data.password,p.data);reply("passport/register",p,true);
  });
  socket.on("stream/auth",p=>{const pass=passes.get(p.data?.password);stream=pass?.name==="stream_channel";if(stream)passes.delete(p.data.password);socket.emit("stream/auth",{data:stream});if(!stream)socket.disconnect(true)});
  socket.on("stream/input",p=>{if(stream)socket.emit("instance/stdout",{data:{instanceUuid:"fixture-instance",text:p.data.command}})});
  socket.on("stream/detail",()=>{if(stream)socket.emit("stream/detail",{data:{fixture:true}})});
});
