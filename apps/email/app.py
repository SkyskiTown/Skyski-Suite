import os, sqlite3, secrets, hashlib, hmac, json, time, threading, re, argparse, getpass, asyncio, logging
from pathlib import Path
from contextlib import contextmanager, asynccontextmanager
from urllib.parse import urlencode, urlsplit
from email.utils import getaddresses
from fastapi import FastAPI, HTTPException, Request, Response, Depends
from fastapi.responses import FileResponse, RedirectResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from input_guard import JsonGuard
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from cryptography.fernet import Fernet
import requests
from mailcore import parse, compose, PROVIDERS, FIXED_MAILBOXES, config, Client
from recipient_addresses import recipient_addresses
import workflow, automation_rules as ar, outgoing_files as of, sys
import attachment_preview as preview
import mail_templates
import stationery
import resume_upload as ru
import browser_upload as bu, preview_cache as pc
from outlook_upload import needs_upload
import account_security as security
import web_push as push
import instant_messaging as im

ROOT=Path(__file__).parent; DATA=Path(os.getenv('DATA_DIR',str(ROOT/'data'))); DATA.mkdir(mode=0o700,parents=True,exist_ok=True)
pc.configure(DATA)
PUBLIC=os.getenv('PUBLIC_URL','http://localhost:8080').rstrip('/'); SECURE=PUBLIC.startswith('https://')
def mfa_config(mode,key,public):
    if mode not in ('local','console','sso'):raise ValueError('INBOX_MFA_MODE must be local, console or sso')
    if mode in ('console','sso') and (not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',key) or not public.startswith('https://')):
        raise ValueError('Console MFA requires HTTPS PUBLIC_URL and a separate SKYSKI_EMAIL_GATEWAY_KEY (32+ URL-safe characters)')
    return mode,key
MFA_MODE,EMAIL_GATEWAY_KEY=mfa_config(os.getenv('INBOX_MFA_MODE','local'),os.getenv('SKYSKI_EMAIL_GATEWAY_KEY',''),PUBLIC)
def parse_sso_bindings(raw):
    def unique(pairs):
        result={}
        for k,v in pairs:
            if k in result:raise ValueError('Duplicate SSO subject')
            result[k]=v
        return result
    value=json.loads(raw,object_pairs_hook=unique)
    if not isinstance(value,dict) or not value or any(not re.fullmatch(r'[A-Za-z0-9_-]{43}',k) or type(v) is not int or v<1 for k,v in value.items()) or len(set(value.values()))!=len(value):raise ValueError('SSO bindings must map distinct Console subjects to distinct positive mail user IDs')
    return value
SSO_BINDINGS=parse_sso_bindings(os.getenv('SKYSKI_SSO_BINDINGS','{}')) if MFA_MODE=='sso' else {}
def console_origin():
    u=urlsplit(PUBLIC)
    if u.scheme!='https' or not u.hostname or not re.fullmatch(r'email\.[a-z0-9.-]+',u.hostname) or u.netloc!=u.hostname or u.path or u.query or u.fragment:raise ValueError('SSO PUBLIC_URL must be the HTTPS email subdomain without a port or path')
    return 'https://console.'+u.hostname[6:]
if MFA_MODE=='sso':console_origin()
KEY=DATA/'token.key'
try:
    fd=os.open(KEY,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,'wb') as f: f.write(Fernet.generate_key())
except FileExistsError: pass
FERNET=Fernet(KEY.read_bytes()); LOCKS={p:threading.Lock() for p in PROVIDERS}; STOP=threading.Event(); STATUS={p:{'state':'not_connected'} for p in PROVIDERS}
@contextmanager
def db():
    c=sqlite3.connect(DATA/'inbox.db',timeout=30); c.row_factory=sqlite3.Row; c.execute('PRAGMA foreign_keys=ON')
    try: yield c; c.commit()
    except BaseException: c.rollback(); raise
    finally: c.close()
def init(recover=False):
    with db() as c:
        c.executescript('''PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, password TEXT NOT NULL, role TEXT NOT NULL, active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id), expires REAL);
CREATE TABLE IF NOT EXISTS sso_sessions(token TEXT PRIMARY KEY REFERENCES sessions(token) ON DELETE CASCADE,subject TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS oauth(state TEXT PRIMARY KEY,user_id INTEGER,provider TEXT,expires REAL);
CREATE TABLE IF NOT EXISTS accounts(provider TEXT PRIMARY KEY,address TEXT NOT NULL, token BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY, sender TEXT, reply_to TEXT, subject TEXT, body TEXT, mid TEXT, stamp INTEGER, fp TEXT, refs TEXT, status TEXT DEFAULT 'open', owner INTEGER REFERENCES users(id));
CREATE INDEX IF NOT EXISTS msg_fp ON messages(fp,stamp); CREATE INDEX IF NOT EXISTS msg_mid ON messages(mid);
CREATE TABLE IF NOT EXISTS sources(provider TEXT, remote_id TEXT, message_id INTEGER REFERENCES messages(id), raw BLOB NOT NULL, PRIMARY KEY(provider,remote_id));
CREATE TABLE IF NOT EXISTS seen(user_id INTEGER,message_id INTEGER,PRIMARY KEY(user_id,message_id));
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, ts REAL, user_id INTEGER REFERENCES users(id), actor TEXT, message_id INTEGER, action TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS outgoing(id INTEGER PRIMARY KEY, request_id TEXT UNIQUE, message_id INTEGER, user_id INTEGER, provider TEXT, recipient TEXT, subject TEXT, body TEXT, mid TEXT, status TEXT, error TEXT, ts REAL);
CREATE INDEX IF NOT EXISTS out_message ON outgoing(message_id,status);
''')
        # Never automatically choose an owner or delete historical data on upgrade.
        if c.execute("SELECT count(*) FROM users WHERE role='admin'").fetchone()[0]>1:
            raise RuntimeError('Multiple administrators: stop and resolve the sole-owner migration with a trusted server operator')
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_mail_owner ON users(role) WHERE role='admin'")
        for row in c.execute('SELECT provider,address FROM accounts'):
            if not fixed_mailbox(row['provider'],row['address']):
                raise RuntimeError('Unexpected stored mailbox: stop and migrate the database without exposing or deleting existing mail')
        if 'session_id' not in {r[1] for r in c.execute('PRAGMA table_info(oauth)')}:
            c.execute('ALTER TABLE oauth ADD COLUMN session_id TEXT')
            c.execute('DELETE FROM oauth')
        if "remote_draft_id" not in {r[1] for r in c.execute("PRAGMA table_info(outgoing)")}:c.execute("ALTER TABLE outgoing ADD COLUMN remote_draft_id TEXT")
        security.schema(c)
        im.schema(c)
        push.schema(c)
        workflow.schema(c,recover)
        mail_templates.schema(c)
        ar.schema(c)
        ru.schema(c,recover)
        bu.schema(c);bu.cleanup(c)
        # Preserve old trash contents and audit history; archive instead of deleting.
        legacy=c.execute("SELECT id FROM messages WHERE status='trash'").fetchall()
        for row in legacy:
            c.execute("UPDATE messages SET status='archived' WHERE id=?",(row['id'],))
            audit(c,None,row['id'],'legacy_trash_archive','旧版垃圾箱邮件自动迁入归档')
        # An interrupted send is ambiguous, never automatically retry it.
        if recover: c.execute("UPDATE outgoing SET status='unknown',error='进程在发送期间停止' WHERE status='sending'")
def audit(c,u,mid,action,detail=''):
    c.execute('INSERT INTO audit(ts,user_id,actor,message_id,action,detail) VALUES(?,?,?,?,?,?)',(time.time(),u['id'] if u else None,u['name'] if u else '系统',mid,action,detail))
    security.notify(c,u,mid,action,detail)
def pw(s,salt=None):
    salt=salt or secrets.token_hex(16); return salt+':'+hashlib.scrypt(s.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()
def add_user(c,name,password,role):
    if not re.fullmatch(r'[\w.\-]{2,40}',name) or len(password)<12 or role not in ('admin','supervisor','agent'): raise ValueError('用户名2-40字符，密码至少12字符，角色有效')
    c.execute('INSERT INTO users(name,password,role) VALUES(?,?,?)',(name,pw(password),role))
def ingest(provider,remote_id,raw):
    p=parse(raw)
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        old=c.execute('SELECT message_id FROM sources WHERE provider=? AND remote_id=?',(provider,remote_id)).fetchone()
        if old: return old[0]
        match=None
        if p['mid']: match=c.execute('SELECT id FROM messages WHERE mid=? AND fp=? ORDER BY id LIMIT 1',(p['mid'],p['fp'])).fetchone()
        # Content-only matching is limited to different providers and a 10-minute Date window.
        if not match and p['sender'] and p['stamp'] and (p['body'].strip() or p['attachments']):
            match=c.execute('''SELECT m.id FROM messages m WHERE m.fp=? AND m.stamp BETWEEN ? AND ? AND NOT EXISTS(SELECT 1 FROM sources s WHERE s.message_id=m.id AND s.provider=?) ORDER BY abs(m.stamp-?),m.id LIMIT 1''',(p['fp'],p['stamp']-600,p['stamp']+600,provider,p['stamp'])).fetchone()
        if match:
            mid=match[0]
            if provider=='gmail' and not c.execute("SELECT 1 FROM sources WHERE message_id=? AND provider='gmail'",(mid,)).fetchone():
                c.execute('UPDATE messages SET sender=?,reply_to=?,subject=?,body=?,mid=?,stamp=?,fp=?,refs=? WHERE id=?',tuple(p[k] for k in ('sender','reply_to','subject','body','mid','stamp','fp','refs'))+(mid,))
        else:
            mid=c.execute('INSERT INTO messages(sender,reply_to,subject,body,mid,stamp,fp,refs) VALUES(?,?,?,?,?,?,?,?)',tuple(p[k] for k in ('sender','reply_to','subject','body','mid','stamp','fp','refs'))).lastrowid
        c.execute('INSERT INTO sources VALUES(?,?,?,?)',(provider,remote_id,mid,raw)); audit(c,None,mid,'merge' if match else 'receive',provider)
        if not match: ar.apply(c,sys.modules[__name__],mid,'incoming')
        if not match and getmsg(c,mid)['status']=='open' and workflow.ai_mode()=='auto':
            try:workflow.ai_config()
            except ValueError:pass
            else:workflow.enqueue(c,mid,p['fp'])
        return mid

def fixed_mailbox(p,addr):
    return p in FIXED_MAILBOXES and isinstance(addr,str) and addr.casefold()==FIXED_MAILBOXES[p]
def save_token(p,t):
    with db() as c:
        if p not in FIXED_MAILBOXES or c.execute('UPDATE accounts SET token=? WHERE provider=? AND lower(address)=?',(FERNET.encrypt(json.dumps(t).encode()),p,FIXED_MAILBOXES[p])).rowcount!=1:
            raise ValueError('邮箱未授权或不符合固定邮箱限制')
def client(p):
    with db() as c: a=c.execute('SELECT * FROM accounts WHERE provider=?',(p,)).fetchone()
    if not a or not fixed_mailbox(p,a['address']): raise ValueError('邮箱未授权或不符合固定邮箱限制')
    return Client(p,json.loads(FERNET.decrypt(a['token'])),lambda t:save_token(p,t)),a['address']
def sync(p):
    if not LOCKS[p].acquire(blocking=False): return
    try:
        with db() as c:
            if not c.execute('SELECT 1 FROM accounts WHERE provider=?',(p,)).fetchone(): STATUS[p]={'state':'not_connected'}; return
            known={r[0] for r in c.execute('SELECT remote_id FROM sources WHERE provider=?',(p,))}
        cl,_=client(p); n=0
        for rid,raw in cl.incoming(known,max(1,int(os.getenv('SYNC_DAYS','30')))):
            ingest(p,rid,raw); n+=1
        STATUS[p]={'state':'ok','time':time.time(),'new':n}
    except Exception as e: STATUS[p]={'state':'error','error':str(e) if type(e).__name__=='ProviderError' else type(e).__name__,'time':time.time()}
    finally: LOCKS[p].release()
def worker(p):
    while not STOP.is_set(): sync(p); STOP.wait(max(30,int(os.getenv('SYNC_INTERVAL','120'))))
def maintenance():
    while not STOP.is_set():
        try:
            with db() as c:bu.cleanup(c)
            pc.cleanup()
        except Exception:pass
        STOP.wait(3600)
@asynccontextmanager
async def lifespan(app):
    init(recover=True); STOP.clear(); threads=[threading.Thread(target=worker,args=(p,),daemon=True) for p in PROVIDERS]
    if workflow.ai_mode() in ('manual','auto'):threads.append(threading.Thread(target=workflow.worker,args=(sys.modules[__name__],),daemon=True))
    threads.append(threading.Thread(target=maintenance,daemon=True))
    threads.append(threading.Thread(target=im.revocation_worker,args=(sys.modules[__name__],),daemon=True))
    if push.contact(sys.modules[__name__]):threads.append(threading.Thread(target=push.worker,args=(sys.modules[__name__],),daemon=True))
    for t in threads:t.start()
    try:
        yield
    finally:
        STOP.set()
        # Do not tear down Python/native libraries while idle background workers
        # are still exiting. Bound this wait so a provider stalled in network IO
        # cannot prevent shutdown of the whole service indefinitely.
        def join_workers():
            deadline=time.monotonic()+8
            for t in threads:t.join(max(0,deadline-time.monotonic()))
            active=sum(t.is_alive() for t in threads)
            if active:logging.getLogger(__name__).warning("Shutdown: %d background worker(s) did not exit before the grace limit",active)
        await asyncio.to_thread(join_workers)
app=FastAPI(lifespan=lifespan,docs_url=None,redoc_url=None,openapi_url=None)
def json_limit(path):
    # Attachments are arbitrary bytes, even if the selected file contains JSON.
    if re.fullmatch(r'/api/drafts/[^/]+/(?:attachments|uploads/[^/]+/chunk)',path):
        return None
    # A large escaped Unicode draft/template plus its stationery needs headroom.
    if re.fullmatch(r'/api/(?:drafts|templates)(?:/[^/]+)?|/api/send',path):
        return 12*1024*1024
    if path.startswith(('/api/login','/api/security/','/api/admin/users/')):
        return 16384
    return 1024*1024
app.add_middleware(JsonGuard, limits=json_limit)
@app.exception_handler(RequestValidationError)
async def invalid_fields(req, exc):
    return JSONResponse({'detail':'Invalid request fields'},status_code=422)
app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
@app.middleware('http')
async def guard(req,call_next):
    if MFA_MODE in ('console','sso'):
        # The trusted reverse proxy overwrites this header only on authorized upstream traffic.
        supplied=req.headers.getlist('x-skyski-email-gateway')
        if len(supplied)!=1 or not hmac.compare_digest(supplied[0].encode(),EMAIL_GATEWAY_KEY.encode()):
            return Response('Console gateway authorization required',status_code=403,headers={'Cache-Control':'no-store'})
    if MFA_MODE=='sso':
        subjects=req.headers.getlist('x-skyski-subject')
        subject=subjects[0] if len(subjects)==1 else ''
        uid=SSO_BINDINGS.get(subject)
        if uid is None:return Response('Console account is not bound to an email account',status_code=403,headers={'Cache-Control':'no-store'})
        with db() as c:active=c.execute('SELECT 1 FROM users WHERE id=? AND active=1',(uid,)).fetchone()
        if not active:return Response('Email account is disabled or missing',status_code=403,headers={'Cache-Control':'no-store'})
        req.state.sso_subject=subject;req.state.sso_uid=uid
        path=req.url.path
        if path in ('/api/login','/api/login/verify','/api/security/password') or path.startswith('/api/security/totp/') or (req.method=='POST' and (path=='/api/users' or re.fullmatch(r'/api/admin/users/[^/]+/(state|password)',path))):
            return Response('Account credentials are managed by Skyski Console',status_code=403,headers={'Cache-Control':'no-store'})
    origins=req.headers.getlist('origin')
    if req.method not in ('GET','HEAD','OPTIONS') and (req.headers.getlist('X-Inbox-Request')!=['1'] or (origins and origins!=[PUBLIC])):
        return Response('Invalid request origin',status_code=403)
    resp=await call_next(req); resp.headers['Cache-Control']='no-store'; resp.headers['X-Content-Type-Options']='nosniff'; resp.headers['Referrer-Policy']='no-referrer'; resp.headers['Content-Security-Policy']="default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; frame-ancestors 'none'; object-src 'none'; base-uri 'none'"; return resp
@app.get('/')
def home(): return FileResponse(ROOT/'static'/'index.html')
@app.get('/notification-worker.js')
def notification_worker():return FileResponse(ROOT/'static'/'notification-worker.js',media_type='application/javascript',headers={'Service-Worker-Allowed':'/'})
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def user(req:Request):
    with db() as c:
        sid=digest(req.cookies.get('sid',''));now=time.time()
        if MFA_MODE=='sso':
            u=c.execute('SELECT u.* FROM users u JOIN sessions s ON u.id=s.user_id JOIN sso_sessions i ON i.token=s.token WHERE s.token=? AND s.expires>? AND u.active=1 AND u.id=? AND i.subject=?',(sid,now,req.state.sso_uid,req.state.sso_subject)).fetchone()
        else:
            u=c.execute('SELECT u.* FROM users u JOIN sessions s ON u.id=s.user_id WHERE s.token=? AND s.expires>? AND u.active=1 AND NOT EXISTS (SELECT 1 FROM sso_sessions i WHERE i.token=s.token)',(sid,now)).fetchone()
    if not u: raise HTTPException(401,'请登录')
    if MFA_MODE!='sso' and u['must_change_password'] and req.url.path not in ('/api/me','/api/logout','/api/security/password'):
        raise HTTPException(403,'请先修改临时密码')
    return dict(u)
def admin(u=Depends(user)):
    if u['role']!='admin': raise HTTPException(403,'需要管理员权限')
    return u
class Login(BaseModel): name:str=Field(max_length=40); password:str=Field(max_length=256)

@app.get('/api/auth-mode')
def auth_mode():return {'mode':MFA_MODE,'console_url':console_origin() if MFA_MODE=='sso' else None}
@app.post('/api/sso')
def sso_login(req:Request,resp:Response):
    if MFA_MODE!='sso':raise HTTPException(404,'未启用单点登录')
    security.limited(('sso',req.state.sso_uid))
    with db() as c:
        c.execute('BEGIN IMMEDIATE');u=security.current(c,req.state.sso_uid)
        # Never re-use a local-password session, or a session belonging to another subject.
        return security.issue_session(c,sys.modules[__name__],u,resp,subject=req.state.sso_subject)
@app.post('/api/login')
def login(v:Login,req:Request,resp:Response):
    if MFA_MODE=='sso':raise HTTPException(403,'请通过 Skyski Console 登录')
    ip=req.client.host if req.client else 'local'
    # Commit the admission decision before password verification. A failed
    # password must not roll back its attempt; the limit survives restarts.
    with db() as c:
        c.execute('BEGIN IMMEDIATE')
        allowed=security.login_throttle.allow(c, [('ip',ip),('account',v.name.casefold())])
    if not allowed:raise HTTPException(429,'请稍后再试')
    return security.login(sys.modules[__name__],v.name,v.password,resp)
@app.post('/api/logout')
def logout(req:Request,resp:Response,u=Depends(user)):
    with db() as c:
        sid=digest(req.cookies['sid']);c.execute('DELETE FROM push_subscriptions WHERE session_id=? AND user_id=?',(sid,u['id']));c.execute('DELETE FROM sessions WHERE token=?',(sid,));audit(c,u,None,'logout')
    resp.delete_cookie('sid'); return {'ok':True}
@app.get('/api/me')
def me(u=Depends(user)):return {**{k:u[k] for k in ('id','name','role')},'must_change_password':MFA_MODE!='sso' and bool(u['must_change_password']),'totp_enabled':MFA_MODE=='local' and bool(u['totp_secret']),'mfa_mode':MFA_MODE}
@app.get('/api/users')
def users(u=Depends(user)):
    with db() as c:return [dict(r) for r in c.execute('SELECT id,name,role FROM users WHERE active=1 ORDER BY name')]
class NewUser(Login):role:str='agent'
@app.post('/api/users')
def create_user(v:NewUser,u=Depends(admin)):
    if v.role not in ('agent','supervisor'):raise HTTPException(403,'只能创建普通协作账户，邮箱所有者唯一')
    try:
        with db() as c: add_user(c,v.name,v.password,v.role); audit(c,u,None,'user_create',v.name)
    except (ValueError,sqlite3.IntegrityError) as e: raise HTTPException(400,'用户名已存在或输入不符合要求')
    return {'ok':True}
@app.get('/api/accounts')
def accounts(u=Depends(user)):
    with db() as c: a={r['provider']:r['address'] for r in c.execute('SELECT provider,address FROM accounts')}
    return {p:{'address':FIXED_MAILBOXES[p] if fixed_mailbox(p,a.get(p)) else None,'configured':bool(config(p)['client_id'] and config(p)['client_secret']),**STATUS[p]} for p in PROVIDERS}
def oauth_owner_session(c,req,u):
    sid=digest(req.cookies.get('sid',''))
    row=c.execute("SELECT u.id FROM users u JOIN sessions s ON s.user_id=u.id WHERE u.id=? AND u.role='admin' AND u.active=1 AND s.token=? AND s.expires>?",(u['id'],sid,time.time())).fetchone()
    if not row:raise HTTPException(403,'邮箱所有者会话已经失效')
    binding=c.execute('SELECT subject FROM sso_sessions WHERE token=?',(sid,)).fetchone()
    if (MFA_MODE=='sso' and (not binding or binding[0]!=req.state.sso_subject or req.state.sso_uid!=u['id'])) or (MFA_MODE!='sso' and binding):
        raise HTTPException(403,'邮箱所有者身份已经变化')
    return sid
@app.get('/oauth/{p}/start')
def oauth_start(p:str,req:Request,u=Depends(admin)):
    if p not in PROVIDERS or not all(config(p).values()): raise HTTPException(400,'请先配置OAuth应用')
    state=secrets.token_urlsafe(32)
    with db() as c:
        c.execute('BEGIN IMMEDIATE');sid=oauth_owner_session(c,req,u)
        c.execute('DELETE FROM oauth WHERE expires<?',(time.time(),)); c.execute('INSERT INTO oauth(state,user_id,provider,expires,session_id) VALUES(?,?,?,?,?)',(state,u['id'],p,time.time()+600,sid))
    params=dict(client_id=config(p)['client_id'],redirect_uri=PUBLIC+'/oauth/'+p+'/callback',response_type='code',scope=PROVIDERS[p]['scope'],state=state,prompt='consent',login_hint=FIXED_MAILBOXES[p])
    if p=='gmail':params['access_type']='offline'
    return RedirectResponse(PROVIDERS[p]['auth']+'?'+urlencode(params))
@app.get('/oauth/{p}/callback')
def oauth_callback(p:str,req:Request,state:str='',code:str='',u=Depends(admin)):
    if p not in PROVIDERS or not code:raise HTTPException(400,'授权未完成')
    with db() as c:
        c.execute('BEGIN IMMEDIATE');sid=oauth_owner_session(c,req,u)
        r=c.execute('SELECT * FROM oauth WHERE state=? AND user_id=? AND provider=? AND expires>? AND session_id=?',(state,u['id'],p,time.time(),sid)).fetchone()
        if not r:raise HTTPException(400,'授权状态无效')
        c.execute('DELETE FROM oauth WHERE state=?',(state,))
    with LOCKS[p]:
        try:
            r=requests.post(PROVIDERS[p]['token'],data={**config(p),'grant_type':'authorization_code','code':code,'redirect_uri':PUBLIC+'/oauth/'+p+'/callback'},timeout=25,allow_redirects=False)
            if not 200<=r.status_code<300:raise ValueError()
            t=r.json(); t['expires_at']=time.time()+t.get('expires_in',3600)
            if not t.get('refresh_token') or not t.get('access_token'):raise ValueError()
            addr=Client(p,t,lambda _:None).identity()
        except Exception:raise HTTPException(502,'授权或邮箱身份验证失败')
        if not fixed_mailbox(p,addr):raise HTTPException(403,'只能授权此服务的固定 Skyski 邮箱')
        with db() as c:
            c.execute('BEGIN IMMEDIATE');oauth_owner_session(c,req,u)
            old=c.execute('SELECT address FROM accounts WHERE provider=?',(p,)).fetchone()
            if old and not fixed_mailbox(p,old[0]):raise HTTPException(409,'现有邮箱不符合固定邮箱限制，请联系服务器所有者')
            c.execute('INSERT INTO accounts VALUES(?,?,?) ON CONFLICT(provider) DO UPDATE SET address=excluded.address,token=excluded.token',(p,FIXED_MAILBOXES[p],FERNET.encrypt(json.dumps(t).encode()))); audit(c,u,None,'account_authorize',p)
    threading.Thread(target=sync,args=(p,),daemon=True).start(); return RedirectResponse('/')
@app.post('/api/sync')
def trigger_sync(u=Depends(user)):
    for p in PROVIDERS:threading.Thread(target=sync,args=(p,),daemon=True).start()
    return {'ok':True}
@app.get('/api/messages')
def messages(status:str='open',q:str='',u=Depends(user)):
    if status not in ('open','done','archived','mine','all'):raise HTTPException(400,'状态无效')
    with db() as c:
        sql='''SELECT m.id,m.sender,m.subject,m.stamp,m.status,m.owner,u.name owner_name,(SELECT group_concat(tag,'、') FROM message_tags WHERE message_id=m.id) tags,(SELECT priority FROM message_priority WHERE message_id=m.id) rule_priority,(SELECT group_concat(DISTINCT provider) FROM sources WHERE message_id=m.id) providers,(SELECT count(*) FROM sources WHERE message_id=m.id) copies,EXISTS(SELECT 1 FROM seen WHERE user_id=? AND message_id=m.id) seen FROM messages m LEFT JOIN users u ON u.id=m.owner WHERE (m.subject LIKE ? OR m.sender LIKE ? OR m.body LIKE ? OR EXISTS(SELECT 1 FROM message_tags WHERE message_id=m.id AND tag LIKE ?))'''; args=[u['id']]+['%'+q+'%']*4
        if status=='mine':sql+=' AND m.owner=? AND m.status=\'open\'';args.append(u['id'])
        elif status!='all':sql+=' AND m.status=?';args.append(status)
        return [dict(r) for r in c.execute(sql+' ORDER BY m.stamp DESC,m.id DESC LIMIT 300',args)]
def getmsg(c,mid):
    m=c.execute('SELECT * FROM messages WHERE id=?',(mid,)).fetchone()
    if not m:raise HTTPException(404,'邮件不存在')
    return m
@app.get('/api/messages/{mid}')
def detail(mid:int,u=Depends(user)):
    with db() as c:
        m=dict(getmsg(c,mid)); c.execute('INSERT OR IGNORE INTO seen VALUES(?,?)',(u['id'],mid)); audit(c,u,mid,'view'); src=[dict(r) for r in c.execute('SELECT provider,remote_id,length(raw) size FROM sources WHERE message_id=? ORDER BY provider',(mid,))]; m['sources']=src; m['tags']=[r[0] for r in c.execute('SELECT tag FROM message_tags WHERE message_id=? ORDER BY tag',(mid,))]; pr=c.execute('SELECT priority FROM message_priority WHERE message_id=?',(mid,)).fetchone(); m['rule_priority']=pr[0] if pr else None
        raw=c.execute("SELECT raw FROM sources WHERE message_id=? ORDER BY provider='gmail' DESC,remote_id LIMIT 1",(mid,)).fetchone()[0]; m['attachments']=[{'name':n,'size':len(d)} for n,t,d in parse(raw)['attachments']]
        m['audit']=[dict(r) for r in c.execute('SELECT ts,actor,action,detail FROM audit WHERE message_id=? ORDER BY id',(mid,))]; return m
@app.post('/api/messages/{mid}/seen')
def mark_seen(mid:int,u=Depends(user)):
    with db() as c: getmsg(c,mid); c.execute('INSERT OR IGNORE INTO seen VALUES(?,?)',(u['id'],mid));audit(c,u,mid,'view')
    return {'ok':True}
@app.get('/api/messages/{mid}/attachment/{i}')
def attachment(mid:int,i:int,preview_page:int|None=None,u=Depends(user)):
    from urllib.parse import quote
    with db() as c:
        getmsg(c,mid); raw=c.execute("SELECT raw FROM sources WHERE message_id=? ORDER BY provider='gmail' DESC,remote_id LIMIT 1",(mid,)).fetchone()[0]; items=parse(raw)['attachments']
        if not 0<=i<len(items):raise HTTPException(404)
        n,t,d=items[i];audit(c,u,mid,'attachment_preview' if preview_page is not None else 'attachment_download',n)
    if preview_page is not None:return preview.render(n,d,preview_page)
    return Response(d,media_type='application/octet-stream',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(n,safe='')})
class Act(BaseModel):action:str; target:int|None=None; note:str=Field(default='',max_length=10000)
@app.post('/api/messages/{mid}/action')
def action(mid:int,v:Act,u=Depends(user)):
    with db() as c:
        c.execute('BEGIN IMMEDIATE'); m=getmsg(c,mid); owner=m['owner']; manager=u['role'] in ('admin','supervisor'); a=v.action
        if a=='claim':
            if m['status']!='open' or owner not in (None,u['id']):raise HTTPException(409,'邮件已被领取或不在待处理状态')
            c.execute('UPDATE messages SET owner=? WHERE id=?',(u['id'],mid))
        elif a=='assign':
            if not manager:raise HTTPException(403,'需要主管权限')
            if c.execute("SELECT 1 FROM outgoing WHERE message_id=? AND status IN ('sending','upload_paused')",(mid,)).fetchone():raise HTTPException(409,'上传或发件中，不能更换负责人')
            if v.target is not None and not c.execute('SELECT 1 FROM users WHERE id=? AND active=1',(v.target,)).fetchone():raise HTTPException(400,'用户不存在')
            c.execute('UPDATE messages SET owner=? WHERE id=?',(v.target,mid))
        elif a=='note':
            if not v.note.strip():raise HTTPException(400,'请输入留言')
        elif a in ('done','archive','restore','release'):
            if owner not in (None,u['id']) and not manager:raise HTTPException(403,'其他用户正在处理')
            if c.execute("SELECT 1 FROM outgoing WHERE message_id=? AND status IN ('sending','unknown','upload_paused')",(mid,)).fetchone():raise HTTPException(409,'存在未确认的发件记录')
            if a=='release':c.execute('UPDATE messages SET owner=NULL WHERE id=?',(mid,))
            else:c.execute('UPDATE messages SET status=? WHERE id=?',({'done':'done','archive':'archived','restore':'open'}[a],mid))
        else:raise HTTPException(400,'未知操作')
        audit(c,u,mid,a,v.note if a=='note' else str(v.target or '') if a=='assign' else '')
    return {'ok':True}
class Send(BaseModel):request_id:str=Field(min_length=16,max_length=80);message_id:int|None=None;provider:str='gmail';recipient:str=Field(min_length=3,max_length=1000);subject:str=Field(max_length=998);body:str=Field(max_length=200000);reply:bool=True;draft_id:int|None=None;draft_revision:int|None=None;stationery:str=Field(default="",max_length=550000)
@app.post('/api/send')
def send(v:Send,u=Depends(user)):
    v.stationery=stationery.normalize(v.stationery)
    p=v.provider
    if p not in PROVIDERS or any(x in v.recipient+v.subject for x in '\r\n'):raise HTTPException(400,'发件参数无效')
    try: recipient_addresses(v.recipient)
    except ValueError: raise HTTPException(400,'收件人地址无效')
    # Serialize provider calls, including refresh token rotation; persist reservation before sending.
    with LOCKS[p]:
        try:cl,addr=client(p)
        except ValueError:raise HTTPException(409,'邮箱尚未授权')
        with db() as c:
            c.execute('BEGIN IMMEDIATE'); existing=c.execute('SELECT id,status,user_id FROM outgoing WHERE request_id=?',(v.request_id,)).fetchone()
            if existing:
                if existing['user_id']!=u['id']:raise HTTPException(409,'请求编号冲突')
                return {'id':existing['id'],'status':existing['status']}
            draft=workflow.reserve(c,sys.modules[__name__],u,v)
            if draft is not None:bu.pending(c,draft)
            if draft is None and v.message_id is not None and not v.reply:raise HTTPException(409,'转发原邮件须先建立草稿，以保留原附件和审核记录')
            m=getmsg(c,v.message_id) if v.message_id is not None else None
            if m:
                if m['status']!='open' or m['owner']!=u['id']:raise HTTPException(409,'请先领取待处理邮件')
                if c.execute("SELECT 1 FROM outgoing WHERE message_id=? AND status IN ('sending','unknown','accepted','upload_paused')",(v.message_id,)).fetchone():raise HTTPException(409,'已经发件或结果未确认；请核对后由主管重新开启')
            try:raw,mid=compose(addr,v.recipient,v.subject,v.body,m if v.reply else None,of.for_send(c,draft),stationery=v.stationery)
            except ValueError:raise HTTPException(400,'邮件格式无效')
            # Limit the actual encoded request before committing a send reservation.
            if p=='gmail' and len(raw)>35_000_000:raise HTTPException(413,'编码后的邮件超过当前发送方式的大小限制')
            oid=c.execute('INSERT INTO outgoing(request_id,message_id,user_id,provider,recipient,subject,body,mid,status,ts,stationery) VALUES(?,?,?,?,?,?,?,?,?,?,?)',(v.request_id,v.message_id,u['id'],p,v.recipient,v.subject,v.body,mid,'sending',time.time(),v.stationery)).lastrowid; audit(c,u,v.message_id,'send_start',p+' '+v.recipient);workflow.dispatched(c,sys.modules[__name__],u,draft,oid);of.link_sent(c,draft,oid)
            resumable=p=='outlook' and isinstance(cl,Client) and needs_upload(raw)
            if resumable:ru.create(c,sys.modules[__name__],oid,addr,raw)
        def remote_draft(rid):
            with db() as c:
                c.execute('UPDATE outgoing SET remote_draft_id=? WHERE id=?',(rid,oid));audit(c,u,v.message_id,'outlook_remote_draft','发件记录 #'+str(oid))
        if isinstance(cl,Client):cl.on_remote_draft=remote_draft
        if resumable:cl.upload_journal=ru.Journal(sys.modules[__name__],oid)
        try:
            cl.send(raw); state='accepted'; error=''
        except Exception as e:
            state='upload_paused' if isinstance(e,ru.Paused) else 'unknown';error=str(e) if isinstance(e,(ru.Paused,)) or type(e).__name__=='ProviderError' else type(e).__name__
        with db() as c:
            c.execute('UPDATE outgoing SET status=?,error=? WHERE id=?',(state,error,oid));audit(c,u,v.message_id,'send_'+state,p+' '+v.recipient)
            if state=='accepted':c.execute('DELETE FROM outlook_upload_jobs WHERE oid=?',(oid,))
            if state=='accepted' and v.message_id is not None:c.execute("UPDATE messages SET status='done' WHERE id=?",(v.message_id,))
        return {'id':oid,'status':state,'error':error}
@app.get('/api/outgoing')
def outgoing(u=Depends(user)):
    with db() as c:
        rows=[dict(r) for r in c.execute('SELECT o.*,u.name actor FROM outgoing o JOIN users u ON u.id=o.user_id ORDER BY o.id DESC LIMIT 300')]
        for r in rows:
            r['attachments']=of.sent_metadata(c,r['id'])
            r['upload_progress']=upload_progress(c,r,r['attachments'])

        return rows
def upload_progress(c,o,files=None):
    files=of.sent_metadata(c,o['id']) if files is None else files
    total=sum(f['size'] for f in files)
    job=c.execute('SELECT checkpoint FROM outlook_upload_jobs WHERE oid=?',(o['id'],)).fetchone()
    if job:
        j=json.loads(FERNET.decrypt(job[0]));n=min(len(files),j['index']);pos=j['pos'] if n<len(files) else 0
        return {'completed_files':n,'confirmed_bytes':pos,'uploaded_bytes':sum(f['size'] for f in files[:n])+pos,'total_bytes':total,'phase':j['phase'],'status':o['status'],'transfer_id':j.get('transfer_id')}
    if o['status'] in ('accepted','accepted_followup'):return {'completed_files':len(files),'confirmed_bytes':0,'uploaded_bytes':total,'total_bytes':total,'phase':'accepted','status':o['status']}
    return {'completed_files':None,'confirmed_bytes':None,'uploaded_bytes':None,'total_bytes':total,'phase':'unmeasured','status':o['status']}
@app.get('/api/outgoing/{oid}/upload-progress')
def outgoing_progress(oid:int,u=Depends(user)):
    with db() as c:
        o=c.execute('SELECT * FROM outgoing WHERE id=?',(oid,)).fetchone()
        if not o:raise HTTPException(404,'发件记录不存在')
        return upload_progress(c,o)
@app.get('/api/drafts/{did}/upload-progress')
def draft_progress(did:int,u=Depends(user)):
    with db() as c:
        d=workflow.getdraft(c,did)
        if not d['outgoing_id']:return {'status':'preparing','phase':'preparing','uploaded_bytes':None,'total_bytes':None}
        o=c.execute('SELECT * FROM outgoing WHERE id=?',(d['outgoing_id'],)).fetchone()
        return upload_progress(c,o)
@app.post('/api/preview-cache/clear')
def clear_cache(u=Depends(user)):
    if u['role']!='admin':raise HTTPException(403,'需要管理员权限')
    pc.clear()
    with db() as c:audit(c,u,None,'preview_cache_clear','清理附件预览缓存')
    return {'ok':True}
class Resume(BaseModel): restart:bool=False
@app.post('/api/outgoing/{oid}/resume')
def resume(oid:int,v:Resume,u=Depends(user)):
    with LOCKS['outlook']:
        with db() as c:
            c.execute('BEGIN IMMEDIATE');o=c.execute('SELECT * FROM outgoing WHERE id=?',(oid,)).fetchone();job=c.execute('SELECT * FROM outlook_upload_jobs WHERE oid=?',(oid,)).fetchone()
            if not o or not job or o['status']!='upload_paused' or job['phase'] not in ('new','upload'):raise HTTPException(409,'当前任务不能续传')
            if o['user_id']!=u['id']:raise HTTPException(403,'仅原发件用户可继续上传')
            if o['message_id'] is not None:
                m=getmsg(c,o['message_id'])
                if m['owner']!=u['id'] or m['status']!='open':raise HTTPException(409,'请先重新取得邮件处理权限')
        try:cl,addr=client('outlook')
        except ValueError:raise HTTPException(409,'Outlook 尚未授权')
        if addr.casefold()!=job['address'].casefold():raise HTTPException(409,'当前 Outlook 账户与原上传账户不一致')
        journal=ru.Journal(sys.modules[__name__],oid);raw,j=journal.load();cl.upload_journal=journal
        with db() as c:
            c.execute('BEGIN IMMEDIATE');j['transfer_id']=ru.uuid.uuid4().hex;c.execute('UPDATE outlook_upload_jobs SET checkpoint=? WHERE oid=?',(FERNET.encrypt(json.dumps(j).encode()),oid));c.execute("UPDATE outgoing SET status='sending',error='' WHERE id=?",(oid,));audit(c,u,o['message_id'],'outlook_upload_resume','重新开始' if v.restart else '继续上传')
        try:
            if v.restart and j['remote']:
                from urllib.parse import quote
                path='/messages/'+quote(j['remote'],safe='');ru.check_draft(cl,path)
                # Delete the confirmed unsent draft before creating another; uncertain deletion blocks restart.
                j['phase']='cleanup';journal.save(j);cl.call('DELETE',path);journal.save(ru.initial())
            cl.send(raw);state='accepted';error=''
        except ru.Paused as e:state='upload_paused';error=str(e)
        except Exception:state='unknown';error='远端操作结果待核实，禁止自动重发'
        with db() as c:
            c.execute('UPDATE outgoing SET status=?,error=? WHERE id=?',(state,error,oid));audit(c,u,o['message_id'],'send_'+state,'Outlook 续传 #'+str(oid))
            if state=='accepted':
                c.execute('DELETE FROM outlook_upload_jobs WHERE oid=?',(oid,))
                if o['message_id'] is not None:c.execute("UPDATE messages SET status='done' WHERE id=?",(o['message_id'],))
        return {'id':oid,'status':state,'error':error}

class Resolve(BaseModel): result:str
@app.post('/api/outgoing/{oid}/resolve')
def resolve(oid:int,v:Resolve,u=Depends(user)):
    if u['role'] not in ('admin','supervisor'):raise HTTPException(403,'需要主管权限')
    if v.result not in ('confirmed_sent','confirmed_not_sent','allow_followup'):raise HTTPException(400,'无效状态')
    with db() as c:
        c.execute('BEGIN IMMEDIATE');o=c.execute('SELECT * FROM outgoing WHERE id=?',(oid,)).fetchone()
        if not o or (o['status']!='unknown' and not(o['status']=='accepted' and v.result=='allow_followup')) or (o['status']=='unknown' and v.result=='allow_followup'):raise HTTPException(409,'记录状态不允许操作')
        state={'confirmed_sent':'accepted','confirmed_not_sent':'failed_confirmed','allow_followup':'accepted_followup'}[v.result];c.execute('UPDATE outgoing SET status=? WHERE id=?',(state,oid));audit(c,u,o['message_id'],'send_resolve',v.result+' #'+str(oid))
        if state in ('accepted','failed_confirmed'):c.execute('DELETE FROM outlook_upload_jobs WHERE oid=?',(oid,))
        if o['message_id'] is not None and state in ('accepted','accepted_followup'):c.execute('UPDATE messages SET status=? WHERE id=?',('done' if state=='accepted' else 'open',o['message_id']))
    return {'ok':True}
@app.get('/api/audit')
def logs(u=Depends(user)):
    if u['role'] not in ('admin','supervisor'):raise HTTPException(403,'需要主管权限')
    with db() as c:return [dict(r) for r in c.execute('SELECT * FROM audit ORDER BY id DESC LIMIT 500')]
im.install(sys.modules[__name__])
security.install(sys.modules[__name__])
push.install(sys.modules[__name__])
workflow.install(sys.modules[__name__])
mail_templates.install(sys.modules[__name__])
of.install(sys.modules[__name__],workflow)
ar.install(sys.modules[__name__])
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['init-admin']);parser.add_argument('name');a=parser.parse_args();init();s=getpass.getpass('Password (at least 12 characters): ')
    if s!=getpass.getpass('Confirm password: '):raise SystemExit('Passwords differ')
    with db() as c:add_user(c,a.name,s,'admin')
    print('Administrator created.')
