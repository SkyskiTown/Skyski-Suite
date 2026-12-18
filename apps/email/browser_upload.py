"""Authenticated, durable browser-to-server attachment upload sessions."""
import hashlib, json, time, secrets
from fastapi import HTTPException, Depends, Request
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
import outgoing_files as of
CHUNK=512*1024
TTL=24*3600
USER_QUOTA=100*1024*1024
TOTAL_QUOTA=512*1024*1024

def schema(c):
    c.executescript('''CREATE TABLE IF NOT EXISTS browser_uploads(id TEXT PRIMARY KEY,draft_id INTEGER NOT NULL REFERENCES drafts(id),user_id INTEGER NOT NULL REFERENCES users(id),name TEXT NOT NULL,size INTEGER NOT NULL,sha256 TEXT NOT NULL,received INTEGER NOT NULL DEFAULT 0,expires REAL NOT NULL,result TEXT);
CREATE INDEX IF NOT EXISTS browser_upload_draft ON browser_uploads(draft_id,user_id);
CREATE TABLE IF NOT EXISTS browser_chunks(upload_id TEXT NOT NULL REFERENCES browser_uploads(id) ON DELETE CASCADE,offset INTEGER NOT NULL,data BLOB NOT NULL,PRIMARY KEY(upload_id,offset));''')

def cleanup(c):
    c.execute('DELETE FROM browser_uploads WHERE expires<=?',(time.time(),))

def pending(c,d):
    if c.execute('SELECT 1 FROM browser_uploads WHERE draft_id=? AND user_id=? AND result IS NULL AND expires>?',(d['id'],d['owner'],time.time())).fetchone():raise HTTPException(409,'草稿存在未完成附件，请继续上传或取消后再提交/发送')

def info(r):
    return {k:r[k] for k in ('id','name','size','sha256','received','expires')}|{'chunk_size':CHUNK,'complete':r['result'] is not None}

class Start(BaseModel):
    revision:int=Field(ge=1)
    name:str
    size:int=Field(ge=0,le=25*1024*1024)
    sha256:str=Field(pattern=r'^[0-9a-f]{64}$')
class Finish(BaseModel):revision:int=Field(ge=1)

def install(a,w,editable,add_tx):
    base='/api/drafts/{did}/uploads'
    def owned(c,u,did):
        d=w.getdraft(c,did)
        if d['owner']!=u['id'] or d['state'] not in ('editing','rejected','approved'):raise HTTPException(403,'草稿不可上传附件')
        w.owns_message(c,a,u,d['message_id']);return d
    def get(c,u,did,sid):
        owned(c,u,did)
        r=c.execute('SELECT * FROM browser_uploads WHERE id=? AND draft_id=? AND user_id=? AND expires>?',(sid,did,u['id'],time.time())).fetchone()
        if not r:raise HTTPException(404,'上传任务不存在或已过期')
        return r
    @a.app.get(base)
    def listing(did:int,u=Depends(a.user)):
        with a.db() as c:
            owned(c,u,did)
            return [info(r) for r in c.execute('SELECT * FROM browser_uploads WHERE draft_id=? AND user_id=? AND expires>? AND result IS NULL ORDER BY expires',(did,u['id'],time.time()))]
    @a.app.post(base)
    def start(did:int,v:Start,u=Depends(a.user)):
        name=of.filename(v.name)
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');cleanup(c);d=editable(c,u,did,v.revision)
            r=c.execute('SELECT * FROM browser_uploads WHERE draft_id=? AND user_id=? AND name=? AND size=? AND sha256=? AND result IS NULL',(did,u['id'],name,v.size,v.sha256)).fetchone()
            if r:return info(r)
            staged=[dict(x) for x in c.execute('SELECT size FROM browser_uploads WHERE draft_id=? AND user_id=? AND result IS NULL',(did,u['id']))]
            of.check_limits(d['provider'],of.metadata(c,did,d['revision'])+staged+[{'size':v.size}])
            for where,params,quota in [('user_id=?',(u['id'],),USER_QUOTA),('1=1',(),TOTAL_QUOTA)]:
                n,count=c.execute('SELECT COALESCE(SUM(size),0),COUNT(*) FROM browser_uploads WHERE result IS NULL AND '+where,params).fetchone()
                if n+v.size>quota or count>=(100 if params else 1000):raise HTTPException(413,'未完成上传任务过多，请取消旧任务')
            sid=secrets.token_hex(24);c.execute('INSERT INTO browser_uploads(id,draft_id,user_id,name,size,sha256,expires) VALUES(?,?,?,?,?,?,?)',(sid,did,u['id'],name,v.size,v.sha256,time.time()+TTL));a.audit(c,u,d['message_id'],'browser_upload_start',name)
            return info(get(c,u,did,sid))
    @a.app.get(base+'/{sid}')
    def status(did:int,sid:str,u=Depends(a.user)):
        with a.db() as c:return info(get(c,u,did,sid))
    def store(did,sid,offset,data,u):
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');r=get(c,u,did,sid)
            if r['result'] is not None:return info(r)
            if offset<r['received']:
                old=c.execute('SELECT data FROM browser_chunks WHERE upload_id=? AND offset=?',(sid,offset)).fetchone()
                if not old or old[0]!=data:raise HTTPException(409,'重复分片内容不一致')
                return info(r)
            if offset!=r['received'] or not data or len(data)!=min(CHUNK,r['size']-offset):raise HTTPException(409,'分片位置或长度不正确')
            c.execute('INSERT INTO browser_chunks VALUES(?,?,?)',(sid,offset,data));c.execute('UPDATE browser_uploads SET received=?,expires=? WHERE id=?',(offset+len(data),time.time()+TTL,sid));return info(get(c,u,did,sid))
    @a.app.put(base+'/{sid}/chunk')
    async def chunk(did:int,sid:str,offset:int,req:Request,u=Depends(a.user)):
        with a.db() as c:get(c,u,did,sid)
        data=bytearray()
        async for block in req.stream():
            if len(data)+len(block)>CHUNK:raise HTTPException(413,'分片太大')
            data.extend(block)
        return await run_in_threadpool(store,did,sid,offset,bytes(data),u)
    @a.app.post(base+'/{sid}/finish')
    def finish(did:int,sid:str,v:Finish,u=Depends(a.user)):
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');r=get(c,u,did,sid)
            if r['result'] is not None:return json.loads(r['result'])
            if r['received']!=r['size']:raise HTTPException(409,'附件尚未上传完整')
            data=b''.join(x[0] for x in c.execute('SELECT data FROM browser_chunks WHERE upload_id=? ORDER BY offset',(sid,)))
            if len(data)!=r['size'] or hashlib.sha256(data).hexdigest()!=r['sha256']:raise HTTPException(409,'完整文件 SHA-256 校验失败，请取消后重新上传')
            result=add_tx(c,did,v.revision,r['name'],data,u)
            c.execute('DELETE FROM browser_chunks WHERE upload_id=?',(sid,));c.execute('UPDATE browser_uploads SET result=?,expires=? WHERE id=?',(json.dumps(result),time.time()+TTL,sid))
            return result
    @a.app.post(base+'/{sid}/cancel')
    def cancel(did:int,sid:str,u=Depends(a.user)):
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');r=get(c,u,did,sid)
            if r['result'] is not None:raise HTTPException(409,'附件已保存，请通过草稿移除')
            c.execute('DELETE FROM browser_uploads WHERE id=?',(sid,));a.audit(c,u,w.getdraft(c,did)['message_id'],'browser_upload_cancel',r['name']);return {'ok':True}
