'use strict';
// No cached mail, attachments, credentials, or authenticated pages.
// IndexedDB holds only numeric deduplication keys and timestamps (24 hours).
self.addEventListener('install',event=>event.waitUntil(self.skipWaiting()));
self.addEventListener('activate',event=>event.waitUntil(self.clients.claim()));
function validMail(uid,mid){return Number.isSafeInteger(uid)&&uid>0&&Number.isSafeInteger(mid)&&mid>0}
function dedupDb(){
 return new Promise((resolve,reject)=>{
   const req=indexedDB.open('skyski-notice-dedup-v1',1);
   req.onupgradeneeded=()=>{const store=req.result.createObjectStore('seen');store.createIndex('ts','ts')};
   req.onsuccess=()=>resolve(req.result);req.onerror=()=>reject(req.error);
 })
}
async function claim(uid,mid){
 const db=await dedupDb(),key=uid+':'+mid,now=Date.now();
 return new Promise((resolve,reject)=>{
   const tx=db.transaction('seen','readwrite'),store=tx.objectStore('seen'),read=store.get(key);
   let fresh=false;
   read.onsuccess=()=>{if(!read.result||read.result.ts<now-86400000){fresh=true;store.put({ts:now},key)}};
   const old=store.index('ts').openCursor(IDBKeyRange.upperBound(now-86400000));
   old.onsuccess=()=>{const c=old.result;if(c){c.delete();c.continue()}};
   tx.oncomplete=()=>{db.close();resolve(fresh)};tx.onerror=tx.onabort=()=>{db.close();reject(tx.error)}
 });
}
async function forget(uid,mid){
 const db=await dedupDb();
 await new Promise((resolve,reject)=>{const tx=db.transaction('seen','readwrite');tx.objectStore('seen').delete(uid+':'+mid);tx.oncomplete=resolve;tx.onerror=()=>reject(tx.error)});db.close();
}
const pendingDeliveries=new Map();
function showMail(uid,mid){
 if(!validMail(uid,mid))return Promise.resolve(false);
 const key=uid+':'+mid;
 if(pendingDeliveries.has(key))return pendingDeliveries.get(key);
 const delivery=deliverMail(uid,mid).finally(()=>pendingDeliveries.delete(key));
 pendingDeliveries.set(key,delivery);
 return delivery;
}
async function deliverMail(uid,mid){
 const tag='skyski-mail-'+uid+'-'+mid;
 let fresh=true;
 try{fresh=await claim(uid,mid)}catch{
   // Fall back to the platform tag if local storage is unavailable.
   if((await self.registration.getNotifications({tag})).length)return true
 }
 if(!fresh)return true;
 try{
   if((await self.registration.getNotifications({tag})).length)return true;
   await self.registration.showNotification('Skyski 协作邮件中心',{body:'收到一封新邮件，点击查看。',icon:'/static/skyski.png',tag,data:{uid,mid},renotify:false});
   return true;
 }catch{await forget(uid,mid).catch(()=>{});return false}
}
self.addEventListener('message',event=>{
 const d=event.data,port=event.ports[0];
 if(d?.kind!=='mail-notice'||!port||!validMail(d.uid,d.mid))return;
 event.waitUntil(showMail(d.uid,d.mid).then(ok=>port.postMessage({ok})).catch(()=>port.postMessage({ok:false})));
});
self.addEventListener('push',event=>{
 event.waitUntil((async()=>{
   let d;try{d=event.data?.json()}catch{return}
   if(d?.kind!=='mail'||!validMail(d.uid,d.mid)||typeof d.proof!=='string')return;
   // Recheck revocation even for delayed notifications queued by the provider.
   try{
     const res=await fetch('/api/push/verify-delivery',{method:'POST',headers:{'Content-Type':'application/json','X-Inbox-Request':'1'},body:JSON.stringify({proof:d.proof}),cache:'no-store'});
     if(!res.ok||!(await res.json()).valid)return;
   }catch{return}
   await showMail(d.uid,d.mid);
 })());
});
// Network-only authenticated traffic. Offline navigation returns an anonymous shell.
self.addEventListener('fetch',event=>{
 const url=new URL(event.request.url);
 if(event.request.mode!=='navigate'||url.origin!==self.location.origin||url.pathname!=='/')return;
 event.respondWith(fetch(event.request).catch(()=>new Response('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Skyski 暂时离线</title><h1>Skyski 协作邮件中心</h1><p>无法连接服务器。请检查网络连接后重新打开或刷新应用。</p><p>出于安全考虑，离线状态下不会保存或显示邮件、附件及登录凭据。</p></html>',{status:503,headers:{'Content-Type':'text/html; charset=utf-8','Cache-Control':'no-store','Content-Security-Policy':"default-src 'none'; frame-ancestors 'none'"}})));
});
self.addEventListener('notificationclick',event=>{
 event.notification.close();
 const {uid,mid}=event.notification.data||{};
 if(!validMail(uid,mid))return;
 event.waitUntil((async()=>{
   const tabs=await self.clients.matchAll({type:'window',includeUncontrolled:true});
   const tab=tabs.find(c=>new URL(c.url).origin===self.location.origin&&new URL(c.url).pathname==='/');
   if(tab){await tab.focus();tab.postMessage({kind:'open-mail',uid,mid});return}
   await self.clients.openWindow('/?mail='+mid+'&account='+uid);
 })());
});
