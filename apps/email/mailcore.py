import base64, hashlib, re, unicodedata, time, os, threading
from email import policy
from email.parser import BytesParser
from email.utils import parseaddr, getaddresses, parsedate_to_datetime, formatdate, make_msgid
from email.message import EmailMessage
from html.parser import HTMLParser
from urllib.parse import quote
import requests
from recipient_addresses import recipient_addresses

class Plain(HTMLParser):
    def __init__(self): super().__init__(convert_charrefs=True); self.out=[]; self.hidden=0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'): self.hidden+=1
        if tag in ('br','p','div','li','tr'): self.out.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style') and self.hidden: self.hidden-=1
        if tag in ('p','div','li','tr'): self.out.append('\n')
    def handle_data(self,data):
        if not self.hidden: self.out.append(data)

def norm(s): return re.sub(r'\s+', ' ', unicodedata.normalize('NFC',s or '')).strip()
def sha(b): return hashlib.sha256(b).hexdigest()
def decode64(s): return base64.urlsafe_b64decode(s+'='*(-len(s)%4))
def parse(raw):
    m=BytesParser(policy=policy.default).parsebytes(raw)
    text=m.get_body(preferencelist=('plain','html')) if m.is_multipart() else m
    body=''
    if text and text.get_content_maintype()=='text':
        try: body=text.get_content()
        except (LookupError,UnicodeError): body=(text.get_payload(decode=True) or b'').decode('utf-8','replace')
        if text.get_content_type()=='text/html':
            p=Plain(); p.feed(body); body=''.join(p.out)
    attachments=[]
    for part in m.walk():
        if part.is_multipart() or part is text: continue
        if part.get_filename() or part.get_content_disposition() in ('attachment','inline') or part.get_content_maintype()!='text':
            data=part.get_payload(decode=True) or b''
            attachments.append((part.get_filename() or 'attachment',part.get_content_type(),data))
    sender=parseaddr(str(m.get('From','')))[1].lower(); subject=str(m.get('Subject','')); mid=str(m.get('Message-ID','')).strip(); reply=parseaddr(str(m.get('Reply-To','')))[1] or sender
    try: stamp=int(parsedate_to_datetime(str(m.get('Date',''))).timestamp())
    except (ValueError,TypeError,OverflowError): stamp=0
    import json
    # Do not ignore differences in attachments, sender, or subject. No fuzzy/quoted-text stripping.
    # Include HTML alternative and inline content in signature to avoid merging distinct links/images.
    html_parts=[]
    for p in m.walk():
        if p.get_content_type()=='text/html' and not p.get_filename():
            try: html_parts.append(norm(p.get_content()))
            except Exception: html_parts.append(sha(p.get_payload(decode=True) or b''))
    fp=sha(json.dumps([sender,reply.lower(),norm(subject),norm(body),sorted(html_parts),sorted((n,t,sha(d)) for n,t,d in attachments)],ensure_ascii=False).encode())
    return dict(sender=sender,reply_to=reply,subject=subject,body=body,mid=mid,stamp=stamp,fp=fp,attachments=attachments,refs=str(m.get('References','')))

def compose(sender,to,subject,body,parent=None,attachments=(),stationery=""):
    m=EmailMessage(policy=policy.SMTP); m['From']=sender; m['To']=', '.join(recipient_addresses(to)); m['Subject']=subject; m['Date']=formatdate(localtime=False); m['Message-ID']=make_msgid(domain=sender.split('@')[-1]); m.set_content(body)
    if parent and parent['mid'] and re.fullmatch(r'<[^<>\s]+>',parent['mid']):
        m['In-Reply-To']=parent['mid']; m['References']=' '.join(re.findall(r'<[^<>\s]+>',parent['refs'])+[parent['mid']])[-8000:]
    if stationery:
        from stationery import render
        rich,images=render(body,stationery);m.add_alternative(rich,subtype="html")
        part=m.get_payload()[-1]
        for kind,data,cid in images:part.add_related(data,maintype="image",subtype=kind,cid="<"+cid+">")
    for name,mime,data in attachments:
        main,sub=mime.split('/',1)
        m.add_attachment(data,maintype=main,subtype=sub,filename=name)
    return m.as_bytes(),str(m['Message-ID'])

FIXED_MAILBOXES={'gmail':'skyskitown@gmail.com','outlook':'skyskitown@outlook.com'}
PROVIDERS={
'gmail':dict(auth='https://accounts.google.com/o/oauth2/v2/auth',token='https://oauth2.googleapis.com/token',scope='https://www.googleapis.com/auth/gmail.modify',base='https://gmail.googleapis.com/gmail/v1/users/me'),
'outlook':dict(auth='https://login.microsoftonline.com/common/oauth2/v2.0/authorize',token='https://login.microsoftonline.com/common/oauth2/v2.0/token',scope='offline_access Mail.ReadWrite Mail.Send User.Read',base='https://graph.microsoft.com/v1.0/me')}
def config(p):
    return {k:os.getenv(p.upper()+'_'+k.upper(),'') for k in ('client_id','client_secret')}
class ProviderError(Exception): pass
class Client:
    def __init__(self,p,token,save): self.p=p; self.token=token; self.save=save; self.info=PROVIDERS[p]
    def refresh(self):
        cfg=config(self.p); r=requests.post(self.info['token'],data={**cfg,'grant_type':'refresh_token','refresh_token':self.token['refresh_token']},timeout=25,allow_redirects=False)
        if not 200 <= r.status_code < 300: raise ProviderError(f'{self.p} token HTTP {r.status_code}')
        new=r.json(); self.token={**self.token,**new,'expires_at':time.time()+new.get('expires_in',3600)}; self.save(self.token)
    def call(self,method,path,**kwargs):
        if self.token.get('expires_at',0)<time.time()+60: self.refresh()
        url=path if path.startswith('https://') else self.info['base']+path
        if not url.startswith(self.info['base']+'/'): raise ProviderError('Unexpected provider URL')
        headers={'Authorization':'Bearer '+self.token['access_token'],**kwargs.pop('headers',{})}
        if self.p=='outlook': headers['Prefer']='IdType="ImmutableId"'
        r=requests.request(method,url,headers=headers,timeout=(10,45),allow_redirects=False,**kwargs)
        if not 200 <= r.status_code < 300: raise ProviderError(f'{self.p} HTTP {r.status_code}')
        return r
    def identity(self):
        if self.p=='gmail': return self.call('GET','/profile').json()['emailAddress']
        # /me itself is intentionally not allowed in call; use explicit trusted URL with query below
        r=requests.get(self.info['base'],headers={'Authorization':'Bearer '+self.token['access_token']},params={'$select':'mail,userPrincipalName'},timeout=25,allow_redirects=False)
        if not 200 <= r.status_code < 300: raise ProviderError(f'outlook identity HTTP {r.status_code}')
        j=r.json(); return j.get('mail') or j['userPrincipalName']
    def incoming(self,known,days):
        if self.p=='gmail':
            params={'labelIds':'INBOX','maxResults':100,'q':f'newer_than:{days}d'}
            while True:
                j=self.call('GET','/messages',params=params).json()
                for v in j.get('messages',[]):
                    if v['id'] not in known:
                        item=self.call('GET','/messages/'+quote(v['id'],safe=''),params={'format':'raw'}).json(); yield v['id'],decode64(item['raw'])
                if not j.get('nextPageToken'): break
                params['pageToken']=j['nextPageToken']
        else:
            from datetime import datetime,timezone,timedelta
            cutoff=(datetime.now(timezone.utc)-timedelta(days=days)).strftime('%Y-%m-%dT%H:%M:%SZ')
            path='/mailFolders/inbox/messages'; params={'$select':'id','$top':100,'$filter':f'receivedDateTime ge {cutoff}'}
            while path:
                j=self.call('GET',path,params=params).json()
                for v in j.get('value',[]):
                    if v['id'] not in known: yield v['id'],self.call('GET','/messages/'+quote(v['id'],safe='')+'/$value').content
                path=j.get('@odata.nextLink'); params=None
    def send(self,raw):
        if self.p=='gmail': return self.call('POST','/messages/send',json={'raw':base64.urlsafe_b64encode(raw).decode()}).json().get('id','')
        from outlook_upload import needs_upload, send_large
        if needs_upload(raw): return send_large(self,raw,getattr(self,"on_remote_draft",None))
        self.call('POST','/sendMail',data=base64.b64encode(raw),headers={'Content-Type':'text/plain'}); return ''
