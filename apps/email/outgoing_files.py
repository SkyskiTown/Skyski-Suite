"""Immutable attachment blobs linked to draft revisions and outgoing records."""
import hashlib, re, time, unicodedata, mimetypes
import attachment_preview as preview
from urllib.parse import quote
from fastapi import HTTPException, Depends, Request, Response
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

LIMITS={'gmail':20*1024*1024,'outlook':25*1024*1024}
MAX_FILES=20

def schema(c):
    c.executescript('''
CREATE TABLE IF NOT EXISTS draft_files(id INTEGER PRIMARY KEY,draft_id INTEGER NOT NULL REFERENCES drafts(id),name TEXT NOT NULL,mime TEXT NOT NULL,sha256 TEXT NOT NULL,size INTEGER NOT NULL,data BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS draft_version_files(draft_id INTEGER NOT NULL,revision INTEGER NOT NULL,file_id INTEGER NOT NULL REFERENCES draft_files(id),PRIMARY KEY(draft_id,revision,file_id),FOREIGN KEY(draft_id,revision) REFERENCES draft_versions(draft_id,revision));
CREATE TABLE IF NOT EXISTS outgoing_files(outgoing_id INTEGER NOT NULL REFERENCES outgoing(id),file_id INTEGER NOT NULL REFERENCES draft_files(id),PRIMARY KEY(outgoing_id,file_id));
''')

def inherit(c,d):
    c.execute('INSERT INTO draft_version_files SELECT draft_id,?,file_id FROM draft_version_files WHERE draft_id=? AND revision=?',(d['revision'],d['id'],d['revision']-1))

def metadata(c,did,rev):
    return [dict(r) for r in c.execute('SELECT f.id,f.name,f.mime,f.sha256,f.size FROM draft_files f JOIN draft_version_files v ON v.file_id=f.id WHERE v.draft_id=? AND v.revision=? ORDER BY f.id',(did,rev))]

def sent_metadata(c,oid):
    return [dict(r) for r in c.execute('SELECT f.id,f.name,f.mime,f.sha256,f.size FROM draft_files f JOIN outgoing_files o ON o.file_id=f.id WHERE o.outgoing_id=? ORDER BY f.id',(oid,))]

def check_limits(provider,files):
    if len(files)>MAX_FILES or sum(f['size'] for f in files)>LIMITS[provider]:
        raise HTTPException(413,f'附件最多 {MAX_FILES} 个，总大小不得超过 {LIMITS[provider]//1024//1024} MiB（当前发件邮箱）')

def copy_forward(c,a,w,u,d):
    # Copy immutable bytes from the same preferred source as the incoming detail.
    from mailcore import parse
    row=c.execute("SELECT raw FROM sources WHERE message_id=? ORDER BY provider='gmail' DESC,remote_id LIMIT 1",(d['message_id'],)).fetchone()
    if not row:raise HTTPException(409,'原邮件附件不可用')
    items=parse(row[0])['attachments'];check_limits(d['provider'],[{'size':len(data)} for _,_,data in items])
    for name,mime,data in items:
        name=filename(name)
        if mime.startswith(('message/','multipart/')):mime='application/octet-stream'
        digest=hashlib.sha256(data).hexdigest()
        fid=c.execute('INSERT INTO draft_files(draft_id,name,mime,sha256,size,data) VALUES(?,?,?,?,?,?)',(d['id'],name,mime,digest,len(data),data)).lastrowid
        c.execute('INSERT INTO draft_version_files VALUES(?,?,?)',(d['id'],d['revision'],fid))
        w.record(c,a,u,d,'draft_attachment_forward',name+' · SHA-256 '+digest)

def for_send(c,d):
    if d is None:return []
    files=metadata(c,d['id'],d['revision']);check_limits(d['provider'],files)
    result=[]
    for f in files:
        data=c.execute('SELECT data FROM draft_files WHERE id=?',(f['id'],)).fetchone()[0]
        if len(data)!=f['size'] or hashlib.sha256(data).hexdigest()!=f['sha256']:raise HTTPException(409,'附件完整性校验失败，禁止发送')
        result.append((f['name'],f['mime'],data))
    return result

def link_sent(c,d,oid):
    if d is not None:c.execute('INSERT INTO outgoing_files SELECT ?,file_id FROM draft_version_files WHERE draft_id=? AND revision=?',(oid,d['id'],d['revision']))

def filename(name):
    name=unicodedata.normalize('NFC',name)
    if not name.strip() or name in ('.','..') or len(name.encode('utf-8'))>240 or any(ch in '/\\' or unicodedata.category(ch).startswith('C') for ch in name):raise HTTPException(400,'附件文件名无效')
    return name

def file_response(row):
    return Response(row['data'],media_type='application/octet-stream',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(row['name'],safe=''),'Content-Security-Policy':"default-src 'none'; sandbox"})

class Remove(BaseModel):revision:int=Field(ge=1)

def install(a,w):
    def editable(c,u,did,rev):
        d=w.getdraft(c,did);w.check_revision(d,rev)
        if d['owner']!=u['id'] or d['state'] not in ('editing','rejected','approved'):raise HTTPException(403,'当前用户或状态不允许修改附件')
        w.owns_message(c,a,u,d['message_id']);return d
    def bump(c,u,d):
        c.execute("UPDATE drafts SET revision=revision+1,state='editing',reviewer=NULL,review_note='',updated=? WHERE id=?",(time.time(),d['id']));d=w.getdraft(c,d['id']);w.snapshot(c,d,u['name']);return d
    def add_tx(c,did,revision,name,data,u):
        mime=mimetypes.guess_type(name)[0] or 'application/octet-stream'
        # Treat attached messages/containers as opaque bytes, not nested MIME structures.
        if mime.startswith(('message/','multipart/')):mime='application/octet-stream'
        digest=hashlib.sha256(data).hexdigest()
        d=editable(c,u,did,revision);files=metadata(c,did,revision)
        check_limits(d['provider'],files+[{'size':len(data)}]);d=bump(c,u,d)
        fid=c.execute('INSERT INTO draft_files(draft_id,name,mime,sha256,size,data) VALUES(?,?,?,?,?,?)',(did,name,mime,digest,len(data),data)).lastrowid
        c.execute('INSERT INTO draft_version_files VALUES(?,?,?)',(did,d['revision'],fid));w.record(c,a,u,d,'draft_attachment_add',name+' · SHA-256 '+digest)
        return {'revision':d['revision'],'attachments':metadata(c,did,d['revision'])}
    def add(did,revision,name,data,u):
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');return add_tx(c,did,revision,name,data,u)
    import browser_upload
    browser_upload.install(a,w,editable,add_tx)
    @a.app.post('/api/drafts/{did}/attachments')
    async def upload(did:int,revision:int,name:str,req:Request,u=Depends(a.user)):
        name=filename(name)
        # Check permissions before reading payload, then check again inside transaction.
        with a.db() as c:d=editable(c,u,did,revision);limit=LIMITS[d['provider']]-sum(f['size'] for f in metadata(c,did,revision))
        data=bytearray()
        async for chunk in req.stream():
            if len(data)+len(chunk)>limit:raise HTTPException(413,'附件超过当前邮箱的大小限制')
            data.extend(chunk)
        return await run_in_threadpool(add,did,revision,name,bytes(data),u)
    @a.app.post('/api/drafts/{did}/attachments/{fid}/remove')
    def remove(did:int,fid:int,v:Remove,u=Depends(a.user)):
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');d=editable(c,u,did,v.revision);f=next((f for f in metadata(c,did,v.revision) if f['id']==fid),None)
            if not f:raise HTTPException(404,'附件不存在')
            d=bump(c,u,d);c.execute('DELETE FROM draft_version_files WHERE draft_id=? AND revision=? AND file_id=?',(did,d['revision'],fid));w.record(c,a,u,d,'draft_attachment_remove',f['name']+' · SHA-256 '+f['sha256']);return {'revision':d['revision'],'attachments':metadata(c,did,d['revision'])}
    @a.app.get('/api/drafts/{did}/versions/{rev}/attachments/{fid}')
    def download(did:int,rev:int,fid:int,preview_page:int|None=None,u=Depends(a.user)):
        with a.db() as c:
            d=w.getdraft(c,did);r=c.execute('SELECT f.* FROM draft_files f JOIN draft_version_files v ON v.file_id=f.id WHERE v.draft_id=? AND v.revision=? AND f.id=?',(did,rev,fid)).fetchone()
            if not r:raise HTTPException(404,'附件不存在')
            a.audit(c,u,d['message_id'],'draft_attachment_preview' if preview_page is not None else 'draft_attachment_download',f'草稿 #{did} V{rev} · '+r['name'])
        if preview_page is not None:
            if len(r['data'])!=r['size'] or hashlib.sha256(r['data']).hexdigest()!=r['sha256']:raise HTTPException(409,'附件完整性校验失败')
            return preview.render(r['name'],r['data'],preview_page)
        return file_response(r)
    @a.app.get('/api/outgoing/{oid}/attachments/{fid}')
    def sent_download(oid:int,fid:int,preview_page:int|None=None,u=Depends(a.user)):
        with a.db() as c:
            r=c.execute('SELECT f.*,o.message_id FROM draft_files f JOIN outgoing_files l ON l.file_id=f.id JOIN outgoing o ON o.id=l.outgoing_id WHERE o.id=? AND f.id=?',(oid,fid)).fetchone()
            if not r:raise HTTPException(404,'附件不存在')
            a.audit(c,u,r['message_id'],'outgoing_attachment_preview' if preview_page is not None else 'outgoing_attachment_download',f'发件 #{oid} · '+r['name'])
        if preview_page is not None:
            if len(r['data'])!=r['size'] or hashlib.sha256(r['data']).hexdigest()!=r['sha256']:raise HTTPException(409,'附件完整性校验失败')
            return preview.render(r['name'],r['data'],preview_page)
        return file_response(r)
