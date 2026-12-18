"""Durable Outlook pre-send checkpoint journal. No retry after final send begins."""
import base64, json, hashlib, re, time, uuid
from email import policy
from email.parser import BytesParser
from email.message import EmailMessage
from urllib.parse import quote
from datetime import datetime
import requests
import outlook_upload as up
from mailcore import ProviderError

class Paused(ProviderError): pass

def schema(c,recover=False):
    c.execute('''CREATE TABLE IF NOT EXISTS outlook_upload_jobs(oid INTEGER PRIMARY KEY REFERENCES outgoing(id),address TEXT NOT NULL,raw BLOB NOT NULL,checkpoint BLOB NOT NULL,phase TEXT NOT NULL,updated REAL NOT NULL)''')
    if recover:
        c.execute("UPDATE outgoing SET status='upload_paused',error='上传中断，可继续上传' WHERE status='sending' AND id IN (SELECT oid FROM outlook_upload_jobs WHERE phase IN ('new','upload'))")

def initial():return {'transfer_id':uuid.uuid4().hex,'phase':'new','remote':None,'index':0,'pos':0,'url':None,'expires':None,'pending':None}

def create(c,a,oid,addr,raw):
    j=initial();c.execute('INSERT INTO outlook_upload_jobs VALUES(?,?,?,?,?,?)',(oid,addr,a.FERNET.encrypt(raw),a.FERNET.encrypt(json.dumps(j).encode()),j['phase'],time.time()))

class Journal:
    def __init__(self,a,oid):self.a=a;self.oid=oid
    def load(self):
        with self.a.db() as c:r=c.execute('SELECT * FROM outlook_upload_jobs WHERE oid=?',(self.oid,)).fetchone()
        if not r:raise ProviderError('上传任务不存在')
        return self.a.FERNET.decrypt(r['raw']),json.loads(self.a.FERNET.decrypt(r['checkpoint']))
    def save(self,j):
        with self.a.db() as c:
            c.execute('UPDATE outlook_upload_jobs SET checkpoint=?,phase=?,updated=? WHERE oid=?',(self.a.FERNET.encrypt(json.dumps(j).encode()),j['phase'],time.time(),self.oid))
            c.execute('UPDATE outgoing SET remote_draft_id=? WHERE id=?',(j['remote'],self.oid))

def expected(j):
    r=j.get('nextExpectedRanges',[])
    if len(r)!=1 or not isinstance(r[0],str) or not re.fullmatch(r'\d+(?:-\d*)?',r[0]):raise Paused('无法确认服务端上传位置')
    return int(r[0].split('-')[0])

def query_session(url):
    # Some Outlook endpoints may not implement GET; never guess an offset on failure.
    with requests.Session() as s:
        s.auth=lambda req:req
        return s.get(up.upload_url(url),timeout=(10,30),allow_redirects=False)

def expired(j):
    if not j['expires']:return False
    try:return datetime.fromisoformat(j['expires'].replace('Z','+00:00')).timestamp()<=time.time()
    except (ValueError,TypeError):return True

def check_draft(client,path):
    if client.call('GET',path,params={'$select':'id,isDraft'}).json().get('isDraft') is not True:raise Paused('无法确认远端仍是草稿，请主管核实')

def confirmed_attachments(client,path,parts):
    # Match complete attachment bytes, including duplicate names, not just file size.
    from collections import Counter
    expected_files=Counter((p.get_filename() or 'attachment',hashlib.sha256(p.get_payload(decode=True) or b'').digest()) for p in parts)
    remote=client.call('GET',path+'/attachments',params={'$select':'id,name,size','$top':50}).json()
    rows=remote.get('value',[])
    if remote.get('@odata.nextLink') or len(rows)!=len(parts):return False
    actual=Counter()
    for r in rows:
        if not isinstance(r.get('id'),str) or r.get('size',0)>25*1024*1024:return False
        data=client.call('GET',path+'/attachments/'+quote(r['id'],safe='')+'/$value').content
        actual[(r.get('name'),hashlib.sha256(data).digest())]+=1
    return actual==expected_files

def send(client,raw,journal,on_draft=None):
    stored,j=journal.load()
    if stored!=raw:raise ProviderError('上传内容校验失败')
    msg=BytesParser(policy=policy.default).parsebytes(raw); parts=list(msg.iter_attachments())
    if j['phase'] not in ('new','upload'):raise ProviderError('远端操作结果待核实，禁止重复发送')
    try:
        if j['phase']=='new':
            plain=msg.get_body(preferencelist=('plain',)) if msg.is_multipart() else msg
            skeleton=EmailMessage(policy=policy.SMTP)
            for k,v in msg.items():
                if k.lower()!='mime-version' and not k.lower().startswith('content-'):skeleton[k]=str(v)
            skeleton.set_content(plain.get_content());__import__("stationery").copy_rich_body(msg,skeleton);encoded=base64.b64encode(skeleton.as_bytes())
            if len(encoded)>up.MIME_LIMIT:raise Paused('正文超过 Outlook 草稿限制')
            j['phase']='create';journal.save(j)
            remote=client.call('POST','/messages',data=encoded,headers={'Content-Type':'text/plain'}).json().get('id')
            if not isinstance(remote,str) or not remote:raise ProviderError('远端草稿编号未确认')
            j.update(phase='upload',remote=remote);journal.save(j)
            if on_draft:on_draft(remote)
        else:check_draft(client,'/messages/'+quote(j['remote'],safe=''))
        path='/messages/'+quote(j['remote'],safe='')
        while j['index']<len(parts):
            p=parts[j['index']];data=p.get_payload(decode=True) or b'';name=p.get_filename() or 'attachment';mime=p.get_content_type()
            if j['pending'] and (j['pending']=='small' or j['pending']==len(data)):
                if confirmed_attachments(client,path,parts[:j['index']+1]):
                    j.update(index=j['index']+1,pos=0,url=None,expires=None,pending=None);journal.save(j);continue
                if j['pending']=='small':raise Paused('小附件上传结果未确认，请重新开始上传')
            if len(data)<up.SMALL:
                j['pending']='small';journal.save(j)
                client.call('POST',path+'/attachments',json={'@odata.type':'#microsoft.graph.fileAttachment','name':name,'contentType':mime,'contentBytes':base64.b64encode(data).decode('ascii')})
            else:
                if not j['url']:
                    result=client.call('POST',path+'/attachments/createUploadSession',json={'AttachmentItem':{'attachmentType':'file','name':name,'size':len(data),'contentType':mime}}).json()
                    url=up.upload_url(result['uploadUrl'])
                    if expected(result)!=0:raise Paused('初始上传位置无效')
                    j.update(url=url,expires=result.get('expirationDateTime'),pos=0,pending=None);journal.save(j)
                if expired(j):raise Paused('上传会话已过期，请重新开始上传')
                if j['pending']:
                    # Only resume a pending chunk when Outlook confirms an exact safe byte boundary.
                    r=query_session(j['url'])
                    if r.status_code!=200:raise Paused('无法核实上次分片，请重新开始上传')
                    response=r.json();pos=expected(response)
                    if pos not in (j['pos'],j['pending']) or pos>=len(data):raise Paused('上次分片结果无法核实，请重新开始上传')
                    j.update(pos=pos,pending=None,expires=response.get('expirationDateTime',j['expires']));journal.save(j)
                while j['pos']<len(data):
                    pos=j['pos'];chunk=data[pos:pos+up.CHUNK];end=pos+len(chunk)
                    j['pending']=end;journal.save(j)
                    for attempt in range(3):
                        r=up.put_range(j['url'],chunk,pos,len(data))
                        if r.status_code!=429 or attempt==2:break
                        try:delay=min(10,max(1,int(r.headers.get('Retry-After','1'))))
                        except ValueError:delay=1
                        time.sleep(delay)
                    if r.status_code==429:
                        j['pending']=None;journal.save(j);raise Paused('Outlook 限流，可稍后继续')
                    if r.status_code==201 and end==len(data) and r.headers.get('Location'):break
                    if r.status_code not in (200,202) or end==len(data):raise Paused('附件上传未确认，请继续或重新开始上传')
                    response=r.json()
                    if expected(response)!=end:raise Paused('服务端上传位置不一致')
                    j.update(pos=end,pending=None,expires=response.get('expirationDateTime',j['expires']));journal.save(j)
            j.update(index=j['index']+1,pos=0,url=None,expires=None,pending=None);journal.save(j)
        # Persist final-send boundary before the non-idempotent request.
        j['phase']='final';journal.save(j)
        client.call('POST',path+'/send');return j['remote']
    except Exception as e:
        if j['phase'] in ('new','upload'):
            if isinstance(e,Paused):raise
            raise Paused('Outlook 上传中断，可继续或重新开始上传') from None
        raise ProviderError('Outlook 远端操作结果待核实，禁止重复发送') from None
