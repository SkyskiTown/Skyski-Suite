"""Microsoft Graph large attachments: no final send until every upload succeeds."""
import base64, re, time
from email import policy
from email.parser import BytesParser
from email.message import EmailMessage
from urllib.parse import urlsplit, quote
import requests

CHUNK=3*1024*1024
SMALL=3_000_000
MIME_LIMIT=4_000_000

def needs_upload(raw):
    return 4*((len(raw)+2)//3)>MIME_LIMIT

def upload_url(url):
    p=urlsplit(url)
    if p.scheme!='https' or p.hostname not in ('outlook.office.com','outlook.office365.com','outlook.live.com') or p.username or p.password or p.port not in (None,443) or p.fragment or not p.query or '/attachmentsessions(' not in p.path.lower():
        raise ValueError('Unexpected Outlook upload URL')
    return url

def put_range(url,chunk,start,total):
    # Preauthenticated URL, no Graph bearer token, cookies, redirects or netrc credentials.
    # Explicit proxy environment is supported without netrc by passing a no-op auth handler.
    with requests.Session() as s:
        s.auth=lambda req:req
        return s.put(url,data=chunk,headers={'Content-Type':'application/octet-stream','Content-Length':str(len(chunk)),'Content-Range':f'bytes {start}-{start+len(chunk)-1}/{total}'},timeout=(10,60),allow_redirects=False)

def large_file(client,path,name,mime,data):
    from mailcore import ProviderError
    j=client.call('POST',path+'/attachments/createUploadSession',json={'AttachmentItem':{'attachmentType':'file','name':name,'size':len(data),'contentType':mime}}).json()
    try:url=upload_url(j['uploadUrl'])
    except (KeyError,ValueError):raise ProviderError('Outlook 上传会话地址无效') from None
    if j.get('nextExpectedRanges')!=['0']:raise ProviderError('Outlook 初始上传范围无效')
    pos=0
    while pos<len(data):
        chunk=data[pos:pos+CHUNK];end=pos+len(chunk)
        # Retry explicit throttling only, never retry ambiguous network failures.
        for attempt in range(3):
            r=put_range(url,chunk,pos,len(data))
            if r.status_code!=429 or attempt==2:break
            try:delay=min(10,max(1,int(r.headers.get('Retry-After','1'))))
            except ValueError:delay=1
            time.sleep(delay)
        if r.status_code==201 and end==len(data) and r.headers.get('Location'):return
        if r.status_code not in (200,202) or end==len(data):raise ProviderError(f'Outlook 附件分片上传未完成 HTTP {r.status_code}')
        ranges=r.json().get('nextExpectedRanges',[])
        if len(ranges)!=1 or not re.fullmatch(r'\d+(?:-\d*)?',ranges[0]) or int(ranges[0].split('-')[0])!=end:raise ProviderError('Outlook 返回的下一上传位置不一致')
        pos=end
    raise ProviderError('Outlook 未确认附件上传完成')

def send_large(client,raw,on_draft=None):
    if getattr(client,"upload_journal",None):
        from resume_upload import send
        return send(client,raw,client.upload_journal,on_draft)
    from mailcore import ProviderError
    msg=BytesParser(policy=policy.default).parsebytes(raw)
    plain=msg.get_body(preferencelist=('plain',)) if msg.is_multipart() else msg
    if plain is None:raise ProviderError('Outlook 邮件正文格式无效')
    skeleton=EmailMessage(policy=policy.SMTP)
    for k,v in msg.items():
        if k.lower()!='mime-version' and not k.lower().startswith('content-'):skeleton[k]=str(v)
    skeleton.set_content(plain.get_content())
    __import__("stationery").copy_rich_body(msg,skeleton)
    encoded=base64.b64encode(skeleton.as_bytes())
    if len(encoded)>MIME_LIMIT:raise ProviderError('Outlook 正文超过草稿接口限制')
    remote=None;final_started=False
    try:
        result=client.call('POST','/messages',data=encoded,headers={'Content-Type':'text/plain'}).json()
        remote=result.get('id')
        if not isinstance(remote,str) or not remote:raise ProviderError('Outlook 未返回草稿编号')
        path='/messages/'+quote(remote,safe='')
        if on_draft:on_draft(remote)
        for part in msg.iter_attachments():
            data=part.get_payload(decode=True) or b'';name=part.get_filename() or 'attachment';mime=part.get_content_type()
            if len(data)<SMALL:
                client.call('POST',path+'/attachments',json={'@odata.type':'#microsoft.graph.fileAttachment','name':name,'contentType':mime,'contentBytes':base64.b64encode(data).decode('ascii')})
            else:large_file(client,path,name,mime,data)
        final_started=True
        client.call('POST',path+'/send')
        return remote
    except Exception as e:
        # Before final send, delete incomplete remote draft when possible. Once send was attempted,
        # do not delete or repeat: the provider may have accepted it despite a timeout.
        if remote and not final_started:
            try:client.call('DELETE','/messages/'+quote(remote,safe=''))
            except Exception:raise ProviderError('Outlook 上传失败；远端草稿清理未确认，请主管核实') from None
        if isinstance(e,ProviderError):raise
        raise ProviderError('Outlook 大附件发送结果待核实（'+type(e).__name__+'）') from None
