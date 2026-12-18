const {test}=require('node:test');const assert=require('node:assert/strict');const vm=require('node:vm');const fs=require('node:fs');const path=require('node:path');const {webcrypto}=require('node:crypto');
const source=fs.readFileSync(path.join(__dirname,'../static/app.js'),'utf8');
function harness(){
  class Node{constructor(tag){this.tag=tag;this.children=[];this.value='';this.textContent='';this.handlers={};this.disabled=false;}append(...x){this.children.push(...x)}replaceChildren(...x){this.children=x}setAttribute(){}addEventListener(k,fn){this.handlers[k]=fn;}input(v){this.value=v;this.handlers.input()}}
  const detail=new Node('article'),notice=new Node('div');const context=vm.createContext({document:{getElementById:k=>k==='detail'?detail:notice,createElement:k=>new Node(k)},window:{addEventListener(){}},crypto:webcrypto,clearTimeout,setTimeout,clearInterval,setInterval,performance,AbortController,Date,console,confirm:()=>false});
  const lines=source.slice(0,source.indexOf("$('loginform').onsubmit"));vm.runInContext(lines,context);
  vm.runInContext("mode='open'; let requests=[];let server=null;let revision=0;let failOnce=false;let slow=false;let release=null; api=async(path,method,data)=>{requests.push({path,method,data}); if(slow){slow=false;await new Promise(r=>release=r)}if(path==='/drafts'){if(!server){server={...data,id:1};revision=1}if(failOnce){failOnce=false;throw Error('lost response')}return {id:1,revision:1}}if(method==='PUT'){if(data.revision!==revision)throw Object.assign(Error('conflict'),{status:409});server={...data,id:1};return {revision:++revision}}};renderDraftEditor({message_id:null,provider:'gmail',recipient:'',subject:'',body:'',reply:false});",context);
  const fields=detail.children.filter(n=>n.tag==='label').map(n=>n.children[0]);
  return {context,detail,fields,run:s=>vm.runInContext(s,context)};
}
test('debounce, response loss retry, and navigation flush',async()=>{const h=harness();h.fields[3].input('first');h.fields[3].input('final');assert.equal(h.run('requests.length'),0);await new Promise(r=>setTimeout(r,900));assert.equal(h.run('requests.length'),1);assert.equal(h.run('server.body'),'final');h.fields[3].input('next');assert.equal(await h.run('leaveEditor()'),true);assert.equal(h.run('server.body'),'next');assert.equal(h.run('revision'),2);assert.equal(h.run('activeEditor'),null);const b=harness();b.run('failOnce=true');b.fields[3].input('first');await assert.rejects(b.run('activeEditor.flush()'));b.fields[3].input('new after failure');await b.run('activeEditor.flush()');assert.equal(b.run('requests[0].data.client_key===requests[1].data.client_key'),true);assert.equal(b.run('requests[1].data.body'),'first');assert.equal(b.run('server.body'),'new after failure');await b.run('leaveEditor()')});
test('edits made while save is in flight are serialized',async()=>{const h=harness();h.run('slow=true');h.fields[3].input('one');const a=h.run('activeEditor.flush()');h.fields[3].input('two');const b=h.run('activeEditor.flush()');h.run('release()');await Promise.all([a,b]);assert.equal(h.run('requests.length'),2);assert.equal(h.run('server.body'),'two');assert.equal(h.run('revision'),2);await h.run('leaveEditor()')});

test('attachment upload serializes with draft creation and blocks navigation',async()=>{const h=harness();h.run("let uploaded=[]; let finishUpload; uploadFile=async(id,rev,file)=>{uploaded.push({id,rev,name:file.name});await new Promise(r=>finishUpload=r);revision++;return {revision,attachments:[{id:5,name:file.name,size:file.size}]}};");h.fields[3].input('body with file');const fileInput=h.fields[4];fileInput.files=[{name:'file.pdf',size:120}];const promise=fileInput.handlers.change();while(!h.run('uploaded.length'))await new Promise(r=>setTimeout(r,1));assert.equal(h.run('uploaded[0].id'),1);assert.equal(h.run('uploaded[0].rev'),1);assert.equal(await h.run('leaveEditor()'),false);h.run('finishUpload()');await promise;h.fields[3].input('edited after upload');await h.run('activeEditor.flush()');assert.equal(h.run('requests[1].data.revision'),2);assert.equal(h.run('server.body'),'edited after upload');await h.run('leaveEditor()')});

test('resumable file uses confirmed offset, retries same chunk, finishes once',async()=>{
 const h=harness();const data=new Uint8Array([1,2,3,4,5,6]);const hash=Array.from(new Uint8Array(await webcrypto.subtle.digest('SHA-256',data)),x=>x.toString(16).padStart(2,'0')).join('');
 h.context.file={name:'data.bin',size:6,arrayBuffer:async()=>data.buffer,slice:(a,b)=>data.slice(a,b)};
 h.context.job={id:'session',name:'data.bin',size:6,sha256:hash,received:2,chunk_size:2};h.context.progress=[];h.context.offsets=[];h.context.fetch=()=>{};
 h.run(`let finishes=0;api=async(path,method,body)=>{if(path.endsWith('/finish')){finishes++;return {revision:2,attachments:[]}}return job};let lost=true;fetch=async(path,options)=>{let offset=Number(path.split('offset=')[1]);offsets.push(offset);job={...job,received:offset+options.body.length};if(lost){lost=false;throw Error('connection lost after server commit')}return {ok:true,json:async()=>job}};`);
 const result=await h.run('uploadFile(1,1,file,v=>progress.push(v),job)');assert.equal(result.revision,2);assert.deepEqual(h.context.offsets,[2,2,4]);assert.equal(h.run('finishes'),1);assert.equal(h.context.progress.at(-1).phase,'done');assert.equal(h.context.progress.at(-1).received,6);
 h.context.bad={...h.context.file,arrayBuffer:async()=>new Uint8Array([0,0,0,0,0,0]).buffer};await assert.rejects(h.run('uploadFile(1,1,bad,()=>{},job)'),/原始文件/);
});

test('rate and ETA use only newly confirmed bytes, including resume baseline',()=>{
 const h=harness();h.run('let meter=new UploadRate()');
 assert.equal(h.run('meter.sample(4000,10000,true,"a",0).state'),'estimating');
 assert.equal(h.run('meter.sample(6000,10000,true,"a",1000).speed'),2000);
 assert.equal(h.run('meter.sample(6000,10000,true,"a",1000).eta'),2);
 // Duplicate checkpoint cannot add throughput; elapsed time keeps accumulating.
 assert.equal(h.run('meter.sample(6000,10000,true,"a",2000).speed'),1000);
 assert.equal(h.run('meter.sample(6000,10000,true,"a",2000).eta'),4);
 assert.equal(h.run('meter.sample(10000,10000,true,"a",3000)'),null);
});
test('stall, retry, restart, rollback, and new file reset estimates safely',()=>{
 const h=harness();h.run('let meter=new UploadRate()');
 assert.equal(h.run('meter.sample(0,10000,true,"a",0).state'),'estimating');
 assert.equal(h.run('meter.sample(1000,10000,true,"a",1000).speed'),1000);
 assert.equal(h.run('meter.sample(1000,10000,true,"a",6000).state'),'stalled');
 assert.equal(h.run('meter.sample(2000,10000,true,"a",7000).state'),'measured');
 assert.equal(h.run('meter.sample(2000,10000,false,"a",8000)'),null);
 assert.equal(h.run('meter.sample(2000,10000,true,"a",9000).state'),'estimating');
 assert.equal(h.run('meter.sample(4000,10000,true,"a",10000).speed'),2000);
 assert.equal(h.run('meter.sample(4000,10000,true,"b",11000).state'),'estimating');
 assert.equal(h.run('meter.sample(1000,10000,true,"b",12000).state'),'estimating');
 assert.equal(h.run('meter.sample(2000,20000,true,"b",13000).state'),'estimating');
 assert.equal(h.run('meter.sample(null,20000,true,"b",14000)'),null);
 assert.equal(h.run('meter.sample(0,0,true,"empty",15000)'),null);
});
test('rate formats B, KiB, MiB and ETA, without fabricated zero or infinity',()=>{
 const h=harness();assert.match(h.run('rateLabel({state:"measured",speed:1024,eta:62})'),/1\.0 KiB\/s.*1 分 2 秒/);
 assert.match(h.run('rateLabel({state:"measured",speed:2*1024*1024,eta:5})'),/2\.00 MiB\/s.*5 秒/);
 assert.match(h.run('rateLabel({state:"measured",speed:0.25,eta:100000})'),/<1 B\/s.*超过 24 小时/);
 assert.match(h.run('rateLabel({state:"stalled"})'),/暂未收到新分片确认/);
 assert.equal(h.run('durationLabel(Infinity)'),'—');assert.equal(h.run('durationLabel(3660)'),'1 小时 1 分');
});
test('browser upload reports actual confirmed rate, clears it during verification and completion',async()=>{
 const h=harness(),data=new Uint8Array([1,2,3,4,5,6,7,8]);const sha256=Array.from(new Uint8Array(await webcrypto.subtle.digest('SHA-256',data)),x=>x.toString(16).padStart(2,'0')).join('');
 h.context.file={name:'data.bin',size:data.length,arrayBuffer:async()=>data.buffer,slice:(a,b)=>data.slice(a,b)};
 h.context.job={id:'session',name:'data.bin',size:8,sha256,received:2,chunk_size:2};h.context.samples=[];
 h.run(`let clock=0;performance={now:()=>clock};api=async(path)=>path.endsWith('/finish')?{revision:2,attachments:[]}:job;fetch=async(path,options)=>{clock+=1000;job={...job,received:job.received+options.body.length};return {ok:true,json:async()=>job}};`);
 await h.run('uploadFile(1,1,file,v=>samples.push(v),job)');
 const m=h.context.samples.find(v=>v.rate?.state==='measured');assert.equal(m.received,4);assert.equal(m.rate.speed,2);assert.equal(m.rate.eta,2);
 assert.equal(h.context.samples.find(v=>v.phase==='verify').rate,null);assert.equal(h.context.samples.at(-1).phase,'done');assert.equal(h.context.samples.at(-1).rate,null);
});
test('Outlook progress rendering suppresses speed after final, pause, unknown, or unmeasured MIME',()=>{
 const h=harness();h.run(`let clock=0;performance={now:()=>clock};let meter=new UploadRate();let root=E('section');let v={uploaded_bytes:100,total_bytes:1000,phase:'upload',status:'sending',transfer_id:'a'};renderOutgoingProgress(root,v,meter);clock=1000;v.uploaded_bytes=300;renderOutgoingProgress(root,v,meter);`);
 assert.match(h.run('root.children.at(-1).textContent'),/200 B\/s.*4 秒/);
 h.run(`clock=2000;v.status='upload_paused';renderOutgoingProgress(root,v,meter)`);assert.match(h.run('root.children.at(-1).textContent'),/速度：—/);
 h.run(`clock=3000;v.status='sending';v.transfer_id='b';renderOutgoingProgress(root,v,meter)`);assert.match(h.run('root.children.at(-1).textContent'),/计算中/);
 h.run(`v.phase='final';v.uploaded_bytes=1000;renderOutgoingProgress(root,v,meter)`);assert.match(h.run('root.children.at(-1).textContent'),/不代表邮件已送达/);
 h.run(`v.status='unknown';renderOutgoingProgress(root,v,meter)`);assert.match(h.run('root.children[0].textContent'),/禁止自动重发/);
 h.run(`v={phase:'unmeasured',status:'sending',uploaded_bytes:null,total_bytes:1000};renderOutgoingProgress(root,v,meter)`);assert.equal(h.run('root.children.length'),2);
});
test('Outlook polling clears stale estimates on connection error, then rebaselines and stops',async()=>{
 const h=harness();h.run(`let clock=0;performance={now:()=>clock};let tick,cleared=false;setInterval=f=>{tick=f;return 7};clearInterval=id=>{if(id===7)cleared=true};let root=E('section');root.isConnected=true;let current={phase:'upload',status:'sending',uploaded_bytes:100,total_bytes:1000,transfer_id:'a'},failure=false;api=async()=>{if(failure)throw Error('offline');return {...current}};let stop=watchProgress('/outgoing/1/upload-progress',root,true);`);
 await new Promise(r=>setImmediate(r));
 await h.run('clock=1000;current.uploaded_bytes=300;tick()');assert.match(h.run('root.children.at(-1).textContent'),/200 B\/s/);
 await h.run('clock=2000;failure=true;tick()');assert.match(h.run('root.children[0].textContent'),/重新连接/);assert.match(h.run('root.children.at(-1).textContent'),/速度：—/);
 await h.run('clock=3000;failure=false;current.uploaded_bytes=600;tick()');assert.match(h.run('root.children.at(-1).textContent'),/计算中/);
 await h.run('clock=4000;current.uploaded_bytes=800;tick()');assert.match(h.run('root.children.at(-1).textContent'),/200 B\/s/);
 await h.run('clock=5000;current.phase="accepted";current.status="accepted";current.uploaded_bytes=1000;tick()');assert.equal(h.run('cleared'),true);assert.match(h.run('root.children[0].textContent'),/已接受/);
});

test('leaving an unsaved editor freezes its controls until persistence completes',async()=>{
 const h=harness();h.fields[3].input('last saved before leaving');h.run('slow=true');
 const pending=h.run('leaveEditor()');
 assert.equal(h.detail.inert,true);
 assert.equal(await h.run('leaveEditor()'),false);
 while(!h.run('release!==null'))await new Promise(r=>setTimeout(r,1));
 h.run('release()');assert.equal(await pending,true);
 assert.equal(h.run('server.body'),'last saved before leaving');
 assert.equal(h.detail.inert,false);assert.equal(h.run('activeEditor'),null);
 const failed=harness();failed.fields[3].input('retain on error');failed.run('failOnce=true');
 assert.equal(await failed.run('leaveEditor()'),false);
 assert.equal(failed.detail.inert,false);assert.equal(failed.run('activeEditor.dirty()'),true);
 await failed.run('leaveEditor()');assert.equal(failed.run('server.body'),'retain on error');
});
