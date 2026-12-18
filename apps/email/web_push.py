"""Web Push: opt-in subscriptions, encrypted data, bounded background delivery."""
import base64, hashlib, io, json, logging, os, re, secrets, time
from functools import lru_cache
from urllib.parse import urlsplit
import requests
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives import serialization
from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from PIL import Image
from pywebpush import webpush, WebPushException

LOG=logging.getLogger(__name__)
TTL=900
LIFETIME=30*86400
HOSTS=('push.services.mozilla.com','push.apple.com','notify.windows.com')
def endpoint_valid(endpoint):
    try:
        p=urlsplit(endpoint);host=p.hostname or ''
        return (len(endpoint)<=4096 and not re.search(r'[\x00-\x20\\]',endpoint)
                and p.scheme=='https' and p.port in (None,443) and not p.username and not p.password
                and not p.fragment and p.path.startswith('/') and len(p.path)>1
                and (host in ('fcm.googleapis.com','android.googleapis.com') or any(host==h or host.endswith('.'+h) for h in HOSTS)))
    except ValueError:return False
def b64(data):return base64.urlsafe_b64encode(data).decode('ascii').rstrip('=')
def unb64(s):
    if not re.fullmatch(r'[A-Za-z0-9_-]+',s):raise ValueError('invalid base64url')
    return base64.urlsafe_b64decode(s+'='*((-len(s))%4))
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def contact(a):
    if os.getenv('WEB_PUSH_ENABLED','true').lower() not in ('1','true','yes'):return None
    value=os.getenv('WEB_PUSH_CONTACT','').strip() or a.PUBLIC
    if re.fullmatch(r'mailto:[^@\s]+@[^@\s]+\.[^@\s]+',value):return value
    try:
        p=urlsplit(value)
        if p.scheme=='https' and p.hostname and '.' in p.hostname and not p.hostname.endswith('.localhost') and not p.username and not p.password:return value
    except ValueError:pass
    return None
def schema(c):
    c.executescript("""
CREATE TABLE IF NOT EXISTS push_identity(id INTEGER PRIMARY KEY CHECK(id=1),private BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS push_subscriptions(
 id TEXT PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),session_id TEXT NOT NULL,
 encrypted BLOB NOT NULL,proof TEXT NOT NULL UNIQUE,expires REAL NOT NULL,cursor INTEGER NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0,next_at REAL NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS push_subscriptions_user ON push_subscriptions(user_id);
CREATE INDEX IF NOT EXISTS push_subscriptions_due ON push_subscriptions(next_at);
CREATE INDEX IF NOT EXISTS notifications_receive ON notifications(user_id,kind,id);
""")
def identity(c,a):
    row=c.execute('SELECT private FROM push_identity WHERE id=1').fetchone()
    if row is None:
        key=ec.generate_private_key(ec.SECP256R1())
        der=key.private_bytes(serialization.Encoding.DER,serialization.PrivateFormat.PKCS8,serialization.NoEncryption())
        c.execute('INSERT INTO push_identity VALUES(1,?)',(a.FERNET.encrypt(der),))
    else:
        der=a.FERNET.decrypt(row[0]);key=serialization.load_der_private_key(der,password=None)
    pub=key.public_key().public_bytes(serialization.Encoding.X962,serialization.PublicFormat.UncompressedPoint)
    # py-vapid accepts the DER-encoded private key; use traditional SEC1 format for compatibility.
    private=key.private_bytes(serialization.Encoding.DER,serialization.PrivateFormat.TraditionalOpenSSL,serialization.NoEncryption())
    return b64(pub),b64(private)
class Subscription(BaseModel):
    endpoint:str=Field(max_length=4096)
    keys:dict[str,str]
class Endpoint(BaseModel):
    endpoint:str=Field(max_length=4096)
class Proof(BaseModel):
    proof:str=Field(min_length=32,max_length=128)
def validate(v):
    if not endpoint_valid(v.endpoint):raise HTTPException(400,'不支持的浏览器推送服务地址')
    try:
        p=unb64(v.keys['p256dh']);auth=unb64(v.keys['auth'])
        if len(p)!=65 or len(auth)!=16:raise ValueError()
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(),p)
    except (KeyError,ValueError):raise HTTPException(400,'推送订阅密钥无效')
    return {'endpoint':v.endpoint,'keys':{'p256dh':v.keys['p256dh'],'auth':v.keys['auth']}}
class NoRedirect(requests.Session):
    def request(self,method,url,**kwargs):
        if not endpoint_valid(url):raise ValueError('invalid push endpoint')
        kwargs['allow_redirects']=False
        return super().request(method,url,**kwargs)
def transmit(subscription,payload,private,subject,ttl):
    with NoRedirect() as session:
        r=webpush(subscription_info=subscription,data=json.dumps(payload,separators=(',',':')),vapid_private_key=private,
                  vapid_claims={'sub':subject},content_encoding='aes128gcm',ttl=ttl,timeout=5,requests_session=session)
        return r.status_code
def drain(a,now=None,send=transmit):
    """One bounded batch. Failures never interrupt mail sync or SSE."""
    subject=contact(a)
    if not subject:return 0
    now=time.time() if now is None else now
    with a.db() as c:
        c.execute('BEGIN IMMEDIATE')
        c.execute('DELETE FROM push_subscriptions WHERE expires<=? OR user_id IN (SELECT id FROM users WHERE active=0 OR must_change_password=1)',(now,))
        rows=c.execute('''SELECT s.id,s.user_id,s.cursor,s.attempts,s.encrypted,n.id AS nid,n.message_id,n.ts
          FROM push_subscriptions s JOIN notifications n ON n.id=(SELECT min(id) FROM notifications
          WHERE user_id=s.user_id AND kind='receive' AND id>s.cursor AND ts>?)
          WHERE s.next_at<=? ORDER BY s.next_at,n.id LIMIT 20''',(now-TTL,now)).fetchall()
        if not rows:return 0
        _,private=identity(c,a)
    for row in rows:
        sid=row['id'];nid=row['nid'];cursor=row['cursor']
        with a.db() as c:
            still=c.execute('SELECT 1 FROM push_subscriptions s JOIN users u ON u.id=s.user_id WHERE s.id=? AND s.cursor=? AND s.encrypted=? AND s.expires>? AND u.active=1 AND u.must_change_password=0',(sid,cursor,row['encrypted'],now)).fetchone()
        if not still:continue
        try:
            value=json.loads(a.FERNET.decrypt(row['encrypted']))
            payload={'kind':'mail','uid':row['user_id'],'mid':row['message_id'],'proof':value['proof'],'nid':nid}
            code=send(value['subscription'],payload,private,subject,max(1,int(row['ts']+TTL-now)))
        except WebPushException as e:code=e.response.status_code if e.response is not None else 0
        except Exception:code=0
        with a.db() as c:
            where=(sid,cursor,row['encrypted'])
            if code in (404,410):
                c.execute('DELETE FROM push_subscriptions WHERE id=? AND cursor=? AND encrypted=?',where)
            elif 200<=code<300:
                c.execute('UPDATE push_subscriptions SET cursor=?,attempts=0,next_at=0 WHERE id=? AND cursor=? AND encrypted=?',(nid,*where))
            elif row['attempts']>=4:
                c.execute('UPDATE push_subscriptions SET cursor=?,attempts=0,next_at=? WHERE id=? AND cursor=? AND encrypted=?',(nid,now+60,*where))
            else:
                c.execute('UPDATE push_subscriptions SET attempts=attempts+1,next_at=? WHERE id=? AND cursor=? AND encrypted=?',(now+min(300,15*2**row['attempts']),*where))
        if not 200<=code<300 and code not in (404,410):LOG.warning('Web Push delivery failed (HTTP %s); SSE remains available',code or 'network')
    return len(rows)
def worker(a):
    while not a.STOP.is_set():
        try:drain(a)
        except Exception:LOG.warning('Web Push queue unavailable; SSE remains available')
        a.STOP.wait(3)
@lru_cache(maxsize=8)
def icon(path,size,maskable):
    with Image.open(path) as src:
        src=src.convert('RGBA')
        canvas=Image.new('RGBA',(size,size),'#f4f7fb' if maskable else (0,0,0,0))
        width=int(size*(.68 if maskable else .9))
        src.thumbnail((width,width),Image.Resampling.NEAREST)
        # Upscale small pixel-art logos without cropping.
        scale=min(width/src.width,width/src.height)
        if scale>1:src=src.resize((max(1,round(src.width*scale)),max(1,round(src.height*scale))),Image.Resampling.NEAREST)
        canvas.alpha_composite(src,((size-src.width)//2,(size-src.height)//2));buf=io.BytesIO();canvas.save(buf,format='PNG');return buf.getvalue()
def install(a):
    app=a.app
    @app.get('/manifest.webmanifest')
    def manifest():
        return Response(json.dumps({'id':'/','name':'Skyski 协作邮件中心','short_name':'Skyski','lang':'zh-CN','start_url':'/','scope':'/','display':'standalone','background_color':'#f4f7fb','theme_color':'#f4f7fb','icons':[{'src':'/pwa-icon/192.png','sizes':'192x192','type':'image/png','purpose':'any'},{'src':'/pwa-icon/512.png','sizes':'512x512','type':'image/png','purpose':'any'},{'src':'/pwa-icon/512-maskable.png','sizes':'512x512','type':'image/png','purpose':'maskable'}]},ensure_ascii=False),media_type='application/manifest+json')
    @app.get('/pwa-icon/{name}')
    def pwa_icon(name:str):
        sizes={'192.png':(192,False),'512.png':(512,False),'512-maskable.png':(512,True),'180.png':(180,False)}
        if name not in sizes:raise HTTPException(404)
        return Response(icon(str(a.ROOT/'static'/'skyski.png'),*sizes[name]),media_type='image/png')
    @app.get('/api/push/config')
    def config(u=Depends(a.user)):
        if not contact(a):return {'enabled':False}
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');public,_=identity(c,a)
        return {'enabled':True,'public_key':public}
    @app.post('/api/push/status')
    def status(v:Endpoint,u=Depends(a.user)):
        with a.db() as c:
            row=c.execute('SELECT expires FROM push_subscriptions WHERE id=? AND user_id=?',(digest(v.endpoint),u['id'])).fetchone()
        return {'registered':bool(row and row[0]>time.time() and contact(a))}
    @app.post('/api/push/subscribe')
    def subscribe(v:Subscription,req:Request,u=Depends(a.user)):
        if not contact(a):raise HTTPException(503,'服务器尚未配置 Web Push')
        sub=validate(v);sid=digest(v.endpoint);session=digest(req.cookies.get('sid',''));now=time.time()
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if not c.execute('SELECT 1 FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND u.id=? AND u.active=1 AND u.must_change_password=0 AND s.expires>?',(session,u['id'],now)).fetchone():raise HTTPException(401,'请重新登录')
            old=c.execute('SELECT * FROM push_subscriptions WHERE id=?',(sid,)).fetchone()
            if old and old['user_id']!=u['id'] and old['expires']>now:raise HTTPException(409,'此浏览器订阅属于其他账户，请先取消旧订阅')
            if c.execute('SELECT count(*) FROM push_subscriptions WHERE user_id=? AND expires>? AND id<>?',(u['id'],now,sid)).fetchone()[0]>=20:raise HTTPException(409,'后台订阅已达上限（20）')
            latest=c.execute("SELECT coalesce(max(id),0) FROM notifications WHERE user_id=? AND kind='receive'",(u['id'],)).fetchone()[0]
            if old and old['user_id']==u['id'] and old['expires']>now:
                value=json.loads(a.FERNET.decrypt(old['encrypted']));proof=value['proof']
                cursor=old['cursor']
            else:proof=secrets.token_urlsafe(32);cursor=latest
            value=a.FERNET.encrypt(json.dumps({'subscription':sub,'proof':proof}).encode())
            c.execute('INSERT OR REPLACE INTO push_subscriptions(id,user_id,session_id,encrypted,proof,expires,cursor) VALUES(?,?,?,?,?,?,?)',(sid,u['id'],session,value,digest(proof),now+LIFETIME,cursor))
        return {'ok':True,'expires':now+LIFETIME}
    @app.post('/api/push/unsubscribe')
    def unsubscribe(v:Endpoint,u=Depends(a.user)):
        with a.db() as c:c.execute('DELETE FROM push_subscriptions WHERE id=? AND user_id=?',(digest(v.endpoint),u['id']))
        return {'ok':True}
    @app.post('/api/push/verify-delivery')
    def verify(v:Proof):
        # Capability in an encrypted push, not a login credential; only a boolean is returned.
        with a.db() as c:
            row=c.execute('SELECT 1 FROM push_subscriptions s JOIN users u ON u.id=s.user_id WHERE s.proof=? AND s.expires>? AND u.active=1 AND u.must_change_password=0',(digest(v.proof),time.time())).fetchone()
        return {'valid':bool(row and contact(a))}
