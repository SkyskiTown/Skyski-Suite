"""Skyski Console: standalone access gateway. Run behind a trusted HTTPS proxy."""
import argparse, base64, contextlib, getpass, hashlib, hmac, ipaddress, json, os, re, secrets, sqlite3, struct, time
from pathlib import Path
from urllib.parse import urlencode
from cryptography.fernet import Fernet
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.exceptions import RequestValidationError
from input_guard import JsonGuard
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, StrictStr

ROOT=Path(__file__).resolve().parent
CENTRAL='__Host-skyski_console'; CHALLENGE='__Host-skyski_challenge'; SERVICE='__Host-skyski_service'; STATE='__Host-skyski_state'
TRUSTED='__Host-skyski_trusted_device'
SESSION_TTL=8*3600; TRUST_COOKIE_TTL=400*24*3600; CHALLENGE_TTL=300; STATE_TTL=600; GRANT_TTL=45
NAME=re.compile(r'[A-Za-z0-9_.-]{2,40}\Z'); LABEL=re.compile(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z')
def digest(value): return hashlib.sha256(value.encode()).hexdigest()
def token(): return secrets.token_urlsafe(32)
def device_context(req):
    # Only the reverse proxy may supply X-Skyski-Client; never trust client X-Forwarded-For.
    try: ip=ipaddress.ip_address(req.headers.get('x-skyski-client',''))
    except ValueError: return None
    if isinstance(ip,ipaddress.IPv6Address) and ip.ipv4_mapped:ip=ip.ipv4_mapped
    agent=req.headers.get('user-agent','')
    if not agent or len(agent)>2048:return None
    return digest(str(ip)+'\n'+agent)
def password_hash(p,salt=None):
    salt=salt or secrets.token_hex(16)
    return salt+':'+hashlib.scrypt(p.encode(),salt=bytes.fromhex(salt),n=16384,r=8,p=1).hex()
def totp(key,step):
    raw=base64.b32decode(key+'='*((-len(key))%8)); value=hmac.new(raw,struct.pack('>Q',step),hashlib.sha1).digest(); offset=value[-1]&15
    return f'{(int.from_bytes(value[offset:offset+4],"big")&0x7fffffff)%1000000:06d}'
def verify_totp(key,code,last,now):
    if not re.fullmatch(r'[0-9]{6}',code):return None
    step=int(now)//30
    for n in (step,step-1,step+1):
        if n>=0 and n>last and hmac.compare_digest(totp(key,n),code): return n
    return None

def cookie(resp,name,value,ttl):resp.set_cookie(name,value,max_age=ttl,secure=True,httponly=True,samesite='lax',path='/')
def clear(resp,name):resp.delete_cookie(name,path='/',secure=True,httponly=True,samesite='lax')
class Login(BaseModel):
    name:str=Field(max_length=40); password:str=Field(max_length=256)
class Factor(BaseModel):
    code:str=Field(max_length=64); remember:bool=False
class ServiceEdit(BaseModel):
    host:str=Field(max_length=253); title:str=Field(min_length=1,max_length=80); description:str=Field(default='',max_length=240); active:bool=True; order:int=Field(default=0,ge=0,le=10000)
class AccessEdit(BaseModel):allowed:bool
class UserCreate(BaseModel):
    name:str=Field(max_length=40); password:str=Field(min_length=12,max_length=256); owner_password:str=Field(max_length=256)
class UserAction(BaseModel):
    owner_password:str=Field(max_length=256); action:str=Field(max_length=16)

class EmailRevocationQuery(BaseModel):
    model_config=ConfigDict(extra='forbid')
    subjects:list[StrictStr]=Field(min_length=1,max_length=128)


def install_email_revocation_schema(c):
    """Durable epochs, bumped in the same transaction as loss of access."""
    c.execute("""CREATE TABLE IF NOT EXISTS email_revocation_epochs (
        uid INTEGER PRIMARY KEY REFERENCES users(id),
        generation INTEGER NOT NULL DEFAULT 0 CHECK(typeof(generation)='integer' AND generation>=0)
    )""")
    c.execute("INSERT OR IGNORE INTO email_revocation_epochs(uid) SELECT id FROM users")
    # Both web and CLI account operations, even during a fast disable/enable.
    c.execute("""CREATE TRIGGER IF NOT EXISTS email_revocation_user_insert AFTER INSERT ON users
        BEGIN INSERT INTO email_revocation_epochs(uid) VALUES(NEW.id); END""")
    c.execute("""CREATE TRIGGER IF NOT EXISTS email_revocation_user_disable AFTER UPDATE OF active ON users
        WHEN OLD.active<>0 AND NEW.active=0
        BEGIN UPDATE email_revocation_epochs SET generation=generation+1 WHERE uid=NEW.id; END""")
    c.execute("""CREATE TRIGGER IF NOT EXISTS email_revocation_user_retire AFTER INSERT ON retired_users
        BEGIN UPDATE email_revocation_epochs SET generation=generation+1 WHERE uid=NEW.uid; END""")
    # The service catalog permits only one subdomain under the configured base
    # domain, so email.* is the email service. Other service ACLs are unrelated.
    c.execute("""CREATE TRIGGER IF NOT EXISTS email_revocation_acl_delete AFTER DELETE ON grants
        WHEN substr(OLD.host,1,6)='email.'
        BEGIN UPDATE email_revocation_epochs SET generation=generation+1 WHERE uid=OLD.uid; END""")
    c.execute("""CREATE TRIGGER IF NOT EXISTS email_revocation_service_disable AFTER UPDATE OF active ON services
        WHEN OLD.active<>0 AND NEW.active=0 AND substr(OLD.host,1,6)='email.'
        BEGIN UPDATE email_revocation_epochs SET generation=generation+1; END""")
    c.execute("""CREATE TRIGGER IF NOT EXISTS email_revocation_service_delete AFTER DELETE ON services
        WHEN substr(OLD.host,1,6)='email.'
        BEGIN UPDATE email_revocation_epochs SET generation=generation+1; END""")


class Store:
    def __init__(self,path,domain,proxy_key):
        if not re.fullmatch(r'[a-z0-9.-]+',domain) or any(not LABEL.fullmatch(x) for x in domain.split('.')):raise ValueError('Invalid base domain')
        if not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',proxy_key):raise ValueError('CONSOLE_PROXY_KEY must be 32+ URL-safe characters')
        self.domain=domain;self.host='console.'+domain;self.proxy_key=proxy_key;self.path=Path(path);self.path.mkdir(parents=True,exist_ok=True,mode=0o700)
        key=self.path/'token.key'
        if (self.path/'console.db').exists() and not key.exists():raise ValueError('Existing database has no token.key; restore it from the same backup')
        try:
            fd=os.open(key,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,'wb') as f:f.write(Fernet.generate_key())
        except FileExistsError:pass
        self.fernet=Fernet(key.read_bytes());self.dummy=password_hash('not-a-user')
        with self.db() as c:
            c.executescript('''PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL,password TEXT NOT NULL,secret BLOB NOT NULL,role TEXT NOT NULL CHECK(role IN ('admin','member')),active INTEGER NOT NULL DEFAULT 1,last_step INTEGER NOT NULL DEFAULT -1);
CREATE TABLE IF NOT EXISTS user_subjects(uid INTEGER PRIMARY KEY REFERENCES users(id),subject TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS retired_users(uid INTEGER PRIMARY KEY REFERENCES users(id),retired_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS recovery(uid INTEGER REFERENCES users(id),digest TEXT,PRIMARY KEY(uid,digest));
CREATE TABLE IF NOT EXISTS services(host TEXT PRIMARY KEY,title TEXT NOT NULL,description TEXT NOT NULL,active INTEGER NOT NULL,sort_order INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS grants(uid INTEGER REFERENCES users(id),host TEXT REFERENCES services(host),PRIMARY KEY(uid,host));
CREATE TABLE IF NOT EXISTS challenges(id TEXT PRIMARY KEY,uid INTEGER REFERENCES users(id),expires REAL,attempts INTEGER DEFAULT 0,remember INTEGER NOT NULL DEFAULT 0 CHECK(remember IN (0,1)));
CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY,uid INTEGER REFERENCES users(id),expires REAL,remember INTEGER NOT NULL DEFAULT 0 CHECK(remember IN (0,1)));
CREATE TABLE IF NOT EXISTS trusted_devices(id TEXT PRIMARY KEY,uid INTEGER NOT NULL REFERENCES users(id),expires REAL NOT NULL,context TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS trusted_devices_uid ON trusted_devices(uid);
CREATE TABLE IF NOT EXISTS states(id TEXT PRIMARY KEY,host TEXT REFERENCES services(host),expires REAL);
CREATE TABLE IF NOT EXISTS tickets(id TEXT PRIMARY KEY,state TEXT REFERENCES states(id) ON DELETE CASCADE,sid TEXT REFERENCES sessions(id) ON DELETE CASCADE,host TEXT REFERENCES services(host),expires REAL);
CREATE TABLE IF NOT EXISTS service_sessions(id TEXT PRIMARY KEY,sid TEXT REFERENCES sessions(id) ON DELETE CASCADE,host TEXT REFERENCES services(host),expires REAL);
CREATE TABLE IF NOT EXISTS rate_limits(key TEXT PRIMARY KEY,count INTEGER,until REAL);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY,ts REAL NOT NULL,uid INTEGER,action TEXT NOT NULL,detail TEXT NOT NULL);
''')
            c.execute('BEGIN IMMEDIATE')
            if c.execute("SELECT count(*) FROM users WHERE role='admin'").fetchone()[0]>1:
                raise ValueError('Multiple administrator accounts detected. Restore a single-owner database before starting.')
            c.execute("CREATE UNIQUE INDEX IF NOT EXISTS single_console_owner ON users(role) WHERE role='admin'")
            for table in ('challenges','sessions'):
                if 'remember' not in {r['name'] for r in c.execute('PRAGMA table_info('+table+')')}:
                    c.execute('ALTER TABLE '+table+' ADD COLUMN remember INTEGER NOT NULL DEFAULT 0 CHECK(remember IN (0,1))')
            for row in c.execute('SELECT id FROM users WHERE id NOT IN (SELECT uid FROM user_subjects)').fetchall():
                c.execute('INSERT INTO user_subjects VALUES(?,?)',(row['id'],token()))
            install_email_revocation_schema(c)
            # Retired identities are permanently reserved to avoid account-binding reuse.
            c.execute("CREATE TRIGGER IF NOT EXISTS retired_users_no_enable BEFORE UPDATE OF active ON users WHEN NEW.active<>0 AND EXISTS(SELECT 1 FROM retired_users WHERE uid=NEW.id) BEGIN SELECT RAISE(ABORT,'Retired account'); END")
            # Old seven-day device proofs were not bound to the network/browser.
            if 'context' not in {r['name'] for r in c.execute('PRAGMA table_info(trusted_devices)')}:
                c.execute("ALTER TABLE trusted_devices ADD COLUMN context TEXT NOT NULL DEFAULT ''")
            c.execute("DELETE FROM trusted_devices WHERE context='' OR expires<>0")
            # Legacy persistent login cookies must never become trusted-device credentials.
            c.execute('DELETE FROM sessions WHERE remember=1')
            c.execute('DELETE FROM challenges WHERE remember=1')
    @contextlib.contextmanager
    def db(self):
        c=sqlite3.connect(self.path/'console.db',timeout=15);c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON')
        try:yield c;c.commit()
        except BaseException:c.rollback();raise
        finally:c.close()
    def valid_service(self,host):
        suffix='.'+self.domain
        return host.endswith(suffix) and host!=self.host and bool(LABEL.fullmatch(host[:-len(suffix)]))
    def audit(self,c,uid,action,detail=''):
        c.execute('INSERT INTO audit(ts,uid,action,detail) VALUES(?,?,?,?)',(time.time(),uid,action,detail))
    def cleanup(self,c,now):
        for t in ('challenges','tickets','states','service_sessions','sessions'):c.execute('DELETE FROM '+t+' WHERE expires<=?',(now,))
        c.execute('DELETE FROM rate_limits WHERE until<=?',(now,))
    def allowed(self,c,uid,host):
        return bool(c.execute('''SELECT 1 FROM users u JOIN services s ON s.host=? AND s.active=1 WHERE u.id=? AND u.active=1 AND (u.role='admin' OR EXISTS(SELECT 1 FROM grants WHERE uid=u.id AND host=s.host))''',(host,uid)).fetchone())
    def principal(self,c,raw):
        if not raw:return None
        return c.execute('SELECT u.id,u.name,u.role,s.id AS sid,s.expires FROM sessions s JOIN users u ON u.id=s.uid WHERE s.id=? AND s.expires>? AND u.active=1',(digest(raw),time.time())).fetchone()
    def revoke(self,c,uid):
        c.execute('DELETE FROM sessions WHERE uid=?',(uid,));c.execute('DELETE FROM challenges WHERE uid=?',(uid,));c.execute('DELETE FROM trusted_devices WHERE uid=?',(uid,))
    def provision(self,name,password,role='member',reset=False,*,connection=None,actor=None):
        if not NAME.fullmatch(name) or not 12<=len(password)<=256 or role not in ('admin','member'):raise ValueError('Username 2-40 ASCII characters; password 12-256 characters')
        secret=base64.b32encode(secrets.token_bytes(20)).decode().rstrip('=');codes=['-'.join(secrets.token_hex(2) for _ in range(4)) for _ in range(8)]
        with (self.db() if connection is None else contextlib.nullcontext(connection)) as c:
            if connection is None:c.execute('BEGIN IMMEDIATE')
            u=c.execute('SELECT id,role FROM users WHERE name=?',(name,)).fetchone()
            if reset:
                if not u or c.execute('SELECT 1 FROM retired_users WHERE uid=?',(u['id'],)).fetchone():raise ValueError('No such active identity')
                uid=u['id'];self.revoke(c,uid);c.execute('UPDATE users SET password=?,secret=?,last_step=-1 WHERE id=?',(password_hash(password),self.fernet.encrypt(secret.encode()),uid));c.execute('DELETE FROM recovery WHERE uid=?',(uid,))
            else:
                if u:raise ValueError('Account already exists')
                if role=='admin' and c.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():raise ValueError('Only one administrator account is permitted')
                uid=c.execute('INSERT INTO users(name,password,secret,role) VALUES(?,?,?,?)',(name,password_hash(password),self.fernet.encrypt(secret.encode()),role)).lastrowid
            if not reset:c.execute('INSERT INTO user_subjects VALUES(?,?)',(uid,token()))
            c.executemany('INSERT INTO recovery VALUES(?,?)',[(uid,digest(x)) for x in codes]);self.audit(c,actor if actor is not None else uid,'user_create' if actor is not None else ('local_reset' if reset else 'local_provision'),name if actor is not None else '')
        return secret,codes
    def limit(self,c,key,limit,now,window=300):
        row=c.execute('SELECT count,until FROM rate_limits WHERE key=?',(key,)).fetchone()
        if row and row['until']>now:
            if row['count']>=limit:return False
            c.execute('UPDATE rate_limits SET count=count+1 WHERE key=?',(key,))
        else:c.execute('INSERT OR REPLACE INTO rate_limits VALUES(?,?,?)',(key,1,now+window))
        return True

def create_app(store):
    app=FastAPI(docs_url=None,redoc_url=None,openapi_url=None);app.state.store=store
    app.add_middleware(JsonGuard, limits=lambda path: 8192 if path=='/internal/email/revocation-state' else 65536)
    @app.exception_handler(RequestValidationError)
    async def invalid_fields(req, exc):
        # Never reflect raw submitted credentials or other request values.
        return JSONResponse({'detail':'Invalid request fields'},status_code=422)
    # Opt-in private MCSManager session revalidation. Never share the main proxy key.
    mcsm_key=os.getenv('SKYSKI_MCSM_GATEWAY_KEY','');mcsm_host=os.getenv('SKYSKI_MCSM_GATEWAY_HOST','')
    if mcsm_key or mcsm_host:
        if not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',mcsm_key) or mcsm_key==store.proxy_key or not store.valid_service(mcsm_host) or mcsm_host=='email.'+store.domain:raise ValueError('Invalid MCSManager revalidation configuration')
    email_revocation_key=os.getenv('SKYSKI_EMAIL_REVOCATION_KEY','')
    if email_revocation_key and (not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',email_revocation_key) or
        email_revocation_key in (store.proxy_key,mcsm_key,os.getenv('SKYSKI_EMAIL_GATEWAY_KEY',''),os.getenv('SKYSKI_FOXEL_GATEWAY_KEY',''))):
        raise ValueError('Email revocation requires a separate random service credential')
    email_host='email.'+store.domain
    def mcsm_epoch(host,sid):return hmac.new(store.proxy_key.encode(),('mcsm-session:'+host+':'+sid).encode(),hashlib.sha256).hexdigest()
    def mcsm_lease(host,service_id,subject,epoch):
        proof=hmac.new(store.proxy_key.encode(),('mcsm-lease:'+host+':'+service_id+':'+subject+':'+epoch).encode(),hashlib.sha256).hexdigest()
        return service_id+'.'+proof
    @app.middleware('http')
    async def trusted(req,call_next):
        # Internal email lifecycle polling requires a distinct machine key.
        if req.url.path=='/internal/email/revocation-state':
            denied=Response(status_code=403,headers={'Cache-Control':'no-store'})
            keys=req.headers.getlist('x-skyski-email-revocation-key')
            if (req.method!='POST' or not email_revocation_key or req.headers.getlist('host')!=[email_host]
                or len(keys)!=1 or not hmac.compare_digest(keys[0].encode(),email_revocation_key.encode())
                or req.headers.get('origin') is not None or req.headers.get('cookie') is not None):
                return denied
            lengths=req.headers.getlist('content-length')
            if (len(lengths)!=1 or not re.fullmatch(r'[0-9]{1,4}',lengths[0])
                or not 1<=int(lengths[0])<=8192 or req.headers.get('transfer-encoding') is not None):
                return Response(status_code=400,headers={'Cache-Control':'no-store'})
            resp=await call_next(req);resp.headers['Cache-Control']='no-store';return resp
        # Separate machine-only endpoint, never forwarded by the public virtual hosts.
        if req.url.path=='/internal/mcsm/revalidate':
            denied=Response(status_code=403,headers={'Cache-Control':'no-store'})
            keys=req.headers.getlist('x-skyski-mcsm-gateway')
            if req.method!='GET' or not mcsm_key or req.headers.getlist('host')!=[mcsm_host] or len(keys)!=1 or not hmac.compare_digest(keys[0].encode(),mcsm_key.encode()):return denied
            return await call_next(req)
        keys=req.headers.getlist('x-skyski-proxy-key');hosts=req.headers.getlist('host')
        if len(keys)!=1 or len(hosts)!=1 or len(req.headers.getlist('x-skyski-client'))>1 or not hmac.compare_digest(keys[0].encode(),store.proxy_key.encode()):return Response(status_code=403)
        host=hosts[0]
        if host!=store.host and not store.valid_service(host):return Response(status_code=403)
        service_path=req.url.path in ('/_skyski/start','/_skyski/callback','/internal/check')
        if (host==store.host)==service_path:return Response(status_code=404)
        if req.method not in ('GET','HEAD') and not (host==store.host and req.method=='POST' and req.url.path=='/oidc/token') and (req.headers.getlist('origin')!=['https://'+host] or req.headers.getlist('x-skyski-request')!=['1']):return Response(status_code=403)
        resp=await call_next(req)
        resp.headers.update({'Cache-Control':'no-store','Referrer-Policy':'no-referrer','X-Content-Type-Options':'nosniff','X-Frame-Options':'DENY','Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"})
        return resp
    app.mount('/static',StaticFiles(directory=ROOT/'static'),name='static')
    def user(c,req,admin=False):
        u=store.principal(c,req.cookies.get(CENTRAL,''))
        if not u:raise HTTPException(401,'请登录并完成二步验证')
        if admin and u['role']!='admin':raise HTTPException(403,'需要管理员权限')
        return u
    @app.get('/')
    def home():return FileResponse(ROOT/'static'/'index.html')
    @app.post('/api/login')
    def login(v:Login,req:Request):
        now=time.time();ip=req.headers.get('x-skyski-client','unknown')[:80];raw=token();status=401;message='用户名或密码错误';next_device=None;context=device_context(req)
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE');store.cleanup(c,now)
            a=store.limit(c,'ip:'+ip,40,now);b=a and store.limit(c,'login:'+v.name.lower(),8,now)
            if not a or not b:status=429;message='尝试次数过多，请五分钟后重试'
            else:
                u=c.execute('SELECT * FROM users WHERE name=? AND active=1',(v.name,)).fetchone();saved=u['password'] if u else store.dummy
                ok=hmac.compare_digest(password_hash(v.password,saved.split(':')[0]),saved)
                if u and ok:
                    old=req.cookies.get(CENTRAL,'')
                    if old:c.execute('DELETE FROM sessions WHERE id=?',(digest(old),))
                    c.execute('DELETE FROM challenges WHERE uid=?',(u['id'],))
                    device=req.cookies.get(TRUSTED,'')
                    trusted=c.execute('SELECT context FROM trusted_devices WHERE id=? AND uid=? AND expires=0',(digest(device),u['id'])).fetchone() if device else None
                    if trusted and context and hmac.compare_digest(trusted['context'],context):
                        # No server-side expiry; rotate the credential and refresh browser retention.
                        next_device=token()
                        c.execute('UPDATE trusted_devices SET id=? WHERE id=?',(digest(next_device),digest(device)))
                        c.execute('INSERT INTO sessions(id,uid,expires) VALUES(?,?,?)',(digest(raw),u['id'],now+SESSION_TTL))
                        store.audit(c,u['id'],'login_trusted_device')
                        c.execute('DELETE FROM rate_limits WHERE key=?',('login:'+u['name'].lower(),))
                    else:
                        if trusted:
                            c.execute('DELETE FROM trusted_devices WHERE id=?',(digest(device),));store.audit(c,u['id'],'device_context_changed')
                        c.execute('INSERT INTO challenges(id,uid,expires) VALUES(?,?,?)',(digest(raw),u['id'],now+CHALLENGE_TTL))
                    status=200
                else:store.audit(c,u['id'] if u else None,'login_failed')
        if status!=200:raise HTTPException(status,message)
        if next_device:
            resp=JSONResponse({'requires_totp':False});clear(resp,CHALLENGE);cookie(resp,CENTRAL,raw,None);cookie(resp,TRUSTED,next_device,TRUST_COOKIE_TTL);return resp
        resp=JSONResponse({'requires_totp':True});clear(resp,CENTRAL);cookie(resp,CHALLENGE,raw,CHALLENGE_TTL);return resp
    @app.post('/api/verify')
    def verify(v:Factor,req:Request):
        now=time.time();raw=req.cookies.get(CHALLENGE,'');session=token();success=False;blocked=False;device_token=None;context=device_context(req)
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE');store.cleanup(c,now)
            u=c.execute('SELECT u.*,q.attempts FROM challenges q JOIN users u ON u.id=q.uid WHERE q.id=? AND u.active=1',(digest(raw),)).fetchone()
            if u and u['attempts']<5:
                if not store.limit(c,'factor:'+str(u['id']),8,now):blocked=True
                else:
                    step=verify_totp(store.fernet.decrypt(u['secret']).decode(),v.code.strip(),u['last_step'],now)
                    if step is not None:c.execute('UPDATE users SET last_step=? WHERE id=?',(step,u['id']));success=True
                    elif re.fullmatch(r'[0-9a-fA-F]{4}(?:-[0-9a-fA-F]{4}){3}',v.code.strip()):success=c.execute('DELETE FROM recovery WHERE uid=? AND digest=?',(u['id'],digest(v.code.strip().lower()))).rowcount==1
                    if success:
                        # Only a fresh TOTP, not a recovery code, can enroll a trusted browser.
                        if v.remember and step is not None and context:
                            device_token=token()
                            old_device=req.cookies.get(TRUSTED,'')
                            if old_device:c.execute('DELETE FROM trusted_devices WHERE id=?',(digest(old_device),))
                            c.execute('INSERT INTO trusted_devices(id,uid,expires,context) VALUES(?,?,0,?)',(digest(device_token),u['id'],context))
                            store.audit(c,u['id'],'trust_device')
                        c.execute('DELETE FROM challenges WHERE uid=?',(u['id'],));c.execute('INSERT INTO sessions(id,uid,expires) VALUES(?,?,?)',(digest(session),u['id'],now+SESSION_TTL));store.audit(c,u['id'],'login_mfa');c.execute('DELETE FROM rate_limits WHERE key IN (?,?)',('login:'+u['name'].lower(),'factor:'+str(u['id'])))
                    else:c.execute('UPDATE challenges SET attempts=attempts+1 WHERE id=?',(digest(raw),));store.audit(c,u['id'],'factor_failed')
        if not success:raise HTTPException(429 if blocked else 401,'验证码错误、过期或已使用，请重新登录或稍后重试')
        resp=JSONResponse({'ok':True,'device_trusted':bool(device_token)});clear(resp,CHALLENGE);cookie(resp,CENTRAL,session,None)
        if device_token:cookie(resp,TRUSTED,device_token,TRUST_COOKIE_TTL)
        return resp
    @app.get('/api/device')
    def device_status(req:Request):
        raw=req.cookies.get(TRUSTED,'');context=device_context(req)
        with store.db() as c:
            row=c.execute('SELECT d.context FROM trusted_devices d JOIN users u ON u.id=d.uid WHERE d.id=? AND d.expires=0 AND u.active=1',(digest(raw),)).fetchone() if raw else None
        return {'trusted':bool(row and context and hmac.compare_digest(row['context'],context)),'remembered':bool(row)}
    @app.post('/api/device/forget')
    def forget_device(req:Request):
        raw=req.cookies.get(TRUSTED,'')
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if raw:
                row=c.execute('SELECT uid FROM trusted_devices WHERE id=?',(digest(raw),)).fetchone()
                if row:
                    c.execute('DELETE FROM trusted_devices WHERE id=?',(digest(raw),));store.audit(c,row['uid'],'forget_device')
        resp=JSONResponse({'ok':True});clear(resp,TRUSTED);return resp
    @app.get('/api/me')
    def me(req:Request):
        with store.db() as c:
            u=user(c,req);rows=c.execute('SELECT * FROM services WHERE active=1 ORDER BY sort_order,title').fetchall()
            return {'name':u['name'],'role':u['role'],'services':[dict(s) for s in rows if store.allowed(c,u['id'],s['host'])]}
    @app.post('/api/logout')
    def logout(req:Request):
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE');u=store.principal(c,req.cookies.get(CENTRAL,''))
            if u:c.execute('DELETE FROM sessions WHERE id=?',(u['sid'],));store.audit(c,u['id'],'logout')
            c.execute('DELETE FROM challenges WHERE id=?',(digest(req.cookies.get(CHALLENGE,'')),))
        resp=JSONResponse({'ok':True});clear(resp,CENTRAL);clear(resp,CHALLENGE);return resp
    @app.get('/_skyski/start')
    def start(req:Request):
        host=req.headers['host'];raw=token();now=time.time()
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE');store.cleanup(c,now)
            if not c.execute('SELECT 1 FROM services WHERE host=? AND active=1',(host,)).fetchone():raise HTTPException(403,'服务未启用')
            if not store.limit(c,'entry:'+req.headers.get('x-skyski-client','unknown')[:80],120,now):raise HTTPException(429,'请求过多，请稍后再试')
            # Replace only this browser's earlier pending flow.
            c.execute('DELETE FROM states WHERE id=?',(digest(req.cookies.get(STATE,'')),));c.execute('INSERT INTO states VALUES(?,?,?)',(digest(raw),host,now+STATE_TTL))
        resp=RedirectResponse('https://'+store.host+'/enter?'+urlencode({'state':raw}),303);cookie(resp,STATE,raw,STATE_TTL);return resp
    @app.get('/enter')
    def enter(req:Request,state:str=''):
        if len(state)!=43:raise HTTPException(400,'登录链接无效')
        now=time.time();raw=token()
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE');store.cleanup(c,now)
            row=c.execute('SELECT host FROM states WHERE id=? AND expires>?',(digest(state),now)).fetchone()
            if not row:raise HTTPException(400,'登录链接已过期，请重新打开服务')
            u=store.principal(c,req.cookies.get(CENTRAL,''))
            if not u:return FileResponse(ROOT/'static'/'index.html')
            if not store.allowed(c,u['id'],row['host']):raise HTTPException(403,'没有访问该服务的权限')
            c.execute('DELETE FROM tickets WHERE state=?',(digest(state),));c.execute('INSERT INTO tickets VALUES(?,?,?,?,?)',(digest(raw),digest(state),u['sid'],row['host'],now+GRANT_TTL))
        return RedirectResponse('https://'+row['host']+'/_skyski/callback?'+urlencode({'code':raw}),303)
    @app.get('/_skyski/callback')
    def callback(req:Request,code:str=''):
        host=req.headers['host'];state=req.cookies.get(STATE,'');now=time.time();raw=token()
        if len(code)!=43 or len(state)!=43:raise HTTPException(400,'授权无效，请重新打开服务')
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE');store.cleanup(c,now)
            row=c.execute('''SELECT t.sid,s.uid,s.expires FROM tickets t JOIN sessions s ON s.id=t.sid JOIN states st ON st.id=t.state WHERE t.id=? AND t.state=? AND t.host=? AND st.host=? AND t.expires>? AND s.expires>? AND st.expires>?''',(digest(code),digest(state),host,host,now,now,now)).fetchone()
            if not row or not store.allowed(c,row['uid'],host):raise HTTPException(403,'授权无效或权限已撤销')
            c.execute('DELETE FROM states WHERE id=?',(digest(state),));c.execute('DELETE FROM service_sessions WHERE id=?',(digest(req.cookies.get(SERVICE,'')),));c.execute('INSERT INTO service_sessions VALUES(?,?,?,?)',(digest(raw),row['sid'],host,row['expires']));store.audit(c,row['uid'],'service_access',host)
        resp=RedirectResponse('https://'+host+'/',303);clear(resp,STATE);cookie(resp,SERVICE,raw,None);return resp
    @app.get('/internal/check')
    def check(req:Request):
        host=req.headers['host'];raw=req.cookies.get(SERVICE,'');now=time.time()
        with store.db() as c:
            row=c.execute('SELECT s.uid, i.subject, v.sid FROM service_sessions v JOIN sessions s ON s.id=v.sid JOIN users u ON u.id=s.uid JOIN user_subjects i ON i.uid=u.id WHERE v.id=? AND v.host=? AND v.expires>? AND s.expires>? AND u.active=1',(digest(raw),host,now,now)).fetchone()
            if not row:return Response(status_code=401)
            if not store.allowed(c,row['uid'],host):return Response(status_code=403)
        epoch=mcsm_epoch(host,row['sid'])
        headers={'X-Skyski-Subject':row['subject'],'X-Skyski-Session':epoch}
        if mcsm_key and host==mcsm_host:headers['X-Skyski-Mcsm-Lease']=mcsm_lease(host,digest(raw),row['subject'],epoch)
        return Response(status_code=204,headers=headers)
    @app.post('/internal/email/revocation-state')
    def email_revocation_state(v:EmailRevocationQuery):
        if len(set(v.subjects))!=len(v.subjects) or any(not re.fullmatch(r'[A-Za-z0-9_-]{43}',s) for s in v.subjects):
            raise HTTPException(400,'Invalid subject list')
        states=[]
        with store.db() as c:
            c.execute('BEGIN')
            for subject in v.subjects:
                row=c.execute("""SELECT u.id,u.active,e.generation FROM user_subjects i
                    JOIN users u ON u.id=i.uid LEFT JOIN email_revocation_epochs e ON e.uid=u.id
                    WHERE i.subject=?""",(subject,)).fetchone()
                if row is None:
                    states.append({'subject':subject,'generation':None,'active':False,'allowed':False})
                    continue
                generation=row['generation']
                if type(generation) is not int or generation<0:
                    raise HTTPException(503,'Revocation state unavailable')
                states.append({'subject':subject,'generation':generation,'active':bool(row['active']),
                               'allowed':store.allowed(c,row['id'],email_host)})
        return {'states':states}
    @app.get('/internal/mcsm/revalidate')
    def mcsm_revalidate(req:Request):
        # No browser cookies, no identity discovery, no session creation or refresh.
        # Re-read current session, account and service ACL on every request.
        deny=Response(status_code=403,headers={'Cache-Control':'no-store'})
        lease=req.headers.get('x-skyski-mcsm-lease','');subject=req.headers.get('x-skyski-subject','');epoch=req.headers.get('x-skyski-session','')
        if not re.fullmatch(r'[a-f0-9]{64}\.[a-f0-9]{64}',lease) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',subject) or not re.fullmatch(r'[a-f0-9]{64}',epoch):return deny
        service_id=lease.split('.',1)[0];now=time.time()
        if not hmac.compare_digest(lease,mcsm_lease(mcsm_host,service_id,subject,epoch)):return deny
        with store.db() as db:
            row=db.execute('SELECT s.uid, i.subject, v.sid FROM service_sessions v JOIN sessions s ON s.id=v.sid JOIN users u ON u.id=s.uid JOIN user_subjects i ON i.uid=u.id WHERE v.id=? AND v.host=? AND v.expires>? AND s.expires>? AND u.active=1',(service_id,mcsm_host,now,now)).fetchone()
            if not row or not hmac.compare_digest(row['subject'],subject) or not hmac.compare_digest(mcsm_epoch(mcsm_host,row['sid']),epoch) or not store.allowed(db,row['uid'],mcsm_host):return deny
        return Response(status_code=204,headers={'Cache-Control':'no-store'})
    def owner_reauth(req,password):
        # Commit failed attempts independently of the eventual mutation transaction.
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE');u=user(c,req,True);row=c.execute('SELECT password FROM users WHERE id=?',(u['id'],)).fetchone()
            allowed=store.limit(c,'owner_reauth:'+str(u['id']),20,time.time())
            valid=allowed and hmac.compare_digest(password_hash(password,row['password'].split(':')[0]),row['password'])
        if not allowed:raise HTTPException(429,'操作过于频繁，请五分钟后重试')
        if not valid:raise HTTPException(403,'管理员密码错误')
        return row['password']
    def confirmed_owner(c,req,expected):
        u=user(c,req,True)
        if c.execute('SELECT password FROM users WHERE id=?',(u['id'],)).fetchone()[0]!=expected:raise HTTPException(403,'管理员身份已变化，请重新登录')
        return u
    @app.post('/api/admin/users/create')
    def create_user(v:UserCreate,req:Request):
        expected=owner_reauth(req,v.owner_password)
        if not NAME.fullmatch(v.name):raise HTTPException(400,'用户名须为2至40个英文字母、数字、点、下划线或短横线')
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE');u=confirmed_owner(c,req,expected)
            if c.execute('SELECT 1 FROM users WHERE name=?',(v.name,)).fetchone():raise HTTPException(409,'账号名称已被使用或保留')
            secret,codes=store.provision(v.name,v.password,connection=c,actor=u['id'])
        return {'ok':True,'secret':secret,'recovery_codes':codes}
    @app.post('/api/admin/users/{uid}/action')
    def user_action(uid:int,v:UserAction,req:Request):
        expected=owner_reauth(req,v.owner_password)
        if v.action not in ('enable','disable','delete','revoke'):raise HTTPException(400,'无效操作')
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE');u=confirmed_owner(c,req,expected)
            target=c.execute('SELECT id,name,role,active FROM users WHERE id=? AND id NOT IN (SELECT uid FROM retired_users)',(uid,)).fetchone()
            if not target:raise HTTPException(404,'账户不存在')
            if target['role']!='member':raise HTTPException(403,'不得修改唯一管理员账户')
            store.revoke(c,uid)
            if v.action=='delete':
                c.execute('DELETE FROM grants WHERE uid=?',(uid,));c.execute('DELETE FROM recovery WHERE uid=?',(uid,))
                c.execute('UPDATE users SET active=0,password=?,secret=?,last_step=-1 WHERE id=?',(password_hash(token()),store.fernet.encrypt(token().encode()),uid))
                c.execute('INSERT INTO retired_users VALUES(?,?)',(uid,time.time()))
            elif v.action in ('enable','disable'):c.execute('UPDATE users SET active=? WHERE id=?',(int(v.action=='enable'),uid))
            store.audit(c,u['id'],'user_'+v.action,target['name'])
        return {'ok':True}
    @app.get('/api/admin/catalog')
    def catalog(req:Request):
        with store.db() as c:
            user(c,req,True);return {'services':[dict(r) for r in c.execute('SELECT * FROM services ORDER BY sort_order,title')],'users':[dict(r) for r in c.execute('SELECT u.id,u.name,u.role,u.active,i.subject FROM users u JOIN user_subjects i ON i.uid=u.id WHERE u.id NOT IN (SELECT uid FROM retired_users) ORDER BY u.name')],'grants':[dict(r) for r in c.execute('SELECT uid,host FROM grants')],'audit':[dict(r) for r in c.execute('SELECT a.ts,u.name,a.action,a.detail FROM audit a LEFT JOIN users u ON u.id=a.uid ORDER BY a.id DESC LIMIT 100')]}
    @app.post('/api/admin/services/create')
    @app.post('/api/admin/services')
    def edit(v:ServiceEdit,req:Request):
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE');u=user(c,req,True)
            if not store.valid_service(v.host):raise HTTPException(400,'仅支持已规划的单层管理子域名')
            if not v.title.strip():raise HTTPException(400,'服务名称不能为空')
            if req.url.path.endswith('/create') and c.execute('SELECT 1 FROM services WHERE host=?',(v.host,)).fetchone():raise HTTPException(409,'服务已存在，请使用编辑按钮')
            c.execute('INSERT INTO services VALUES(?,?,?,?,?) ON CONFLICT(host) DO UPDATE SET title=excluded.title,description=excluded.description,active=excluded.active,sort_order=excluded.sort_order',(v.host,v.title.strip(),v.description.strip(),int(v.active),v.order))
            if not v.active:c.execute('DELETE FROM service_sessions WHERE host=?',(v.host,));c.execute('DELETE FROM states WHERE host=?',(v.host,))
            store.audit(c,u['id'],'service_edit',v.host)
        return {'ok':True}
    @app.post('/api/admin/services/{host}/delete')
    def delete_service(host:str,req:Request):
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE');u=user(c,req,True)
            if not c.execute('SELECT 1 FROM services WHERE host=?',(host,)).fetchone():raise HTTPException(404,'服务不存在')
            # Revoke all authorizations and pending tickets before removing the catalog entry.
            for table in ('tickets','states','service_sessions','grants'):
                c.execute('DELETE FROM '+table+' WHERE host=?',(host,))
            c.execute('DELETE FROM services WHERE host=?',(host,))
            store.audit(c,u['id'],'service_delete',host)
        return {'ok':True}
    @app.post('/api/admin/access/{uid}/{host}')
    def access(uid:int,host:str,v:AccessEdit,req:Request):
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE');u=user(c,req,True);target=c.execute('SELECT role FROM users WHERE id=? AND id NOT IN (SELECT uid FROM retired_users)',(uid,)).fetchone()
            if not target or target['role']!='member' or not c.execute('SELECT 1 FROM services WHERE host=?',(host,)).fetchone():raise HTTPException(400,'账户或服务无效')
            if v.allowed:c.execute('INSERT OR IGNORE INTO grants VALUES(?,?)',(uid,host))
            else:c.execute('DELETE FROM grants WHERE uid=? AND host=?',(uid,host));c.execute('DELETE FROM service_sessions WHERE host=? AND sid IN (SELECT id FROM sessions WHERE uid=?)',(host,uid))
            store.audit(c,u['id'],'grant' if v.allowed else 'revoke',str(uid)+' '+host)
        return {'ok':True}
    from oidc_provider import mount as mount_oidc
    mount_oidc(app,store,ROOT,CENTRAL)
    return app

def from_env():return Store(os.getenv('CONSOLE_DATA_DIR','data'),os.getenv('CONSOLE_DOMAIN','suite.example'),os.environ.get('CONSOLE_PROXY_KEY',''))
def app_factory():return create_app(from_env())
def main():
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest='cmd',required=True)
    sub.add_parser('generate-proxy-key');sub.add_parser('init');new=sub.add_parser('user-add');new.add_argument('name');new.add_argument('--admin',action='store_true');reset=sub.add_parser('user-reset');reset.add_argument('name');state=sub.add_parser('user-state');state.add_argument('name');state.add_argument('state',choices=['enable','disable']);revoke=sub.add_parser('user-revoke');revoke.add_argument('name')
    args=p.parse_args()
    if args.cmd=='generate-proxy-key':print(token());return
    s=from_env()
    if args.cmd=='init':print('Initialized:',s.path);return
    if args.cmd in ('user-add','user-reset'):
        pwd=getpass.getpass('Password (12+ characters): ')
        if pwd!=getpass.getpass('Confirm password: '):raise SystemExit('Passwords differ')
        secret,codes=s.provision(args.name,pwd,'admin' if getattr(args,'admin',False) else 'member',args.cmd=='user-reset');print('Authenticator: TOTP, SHA1, 6 digits, 30 seconds.\nAccount:',args.name,'\nSecret:',secret,'\nSingle-use recovery codes:');print('\n'.join(codes));print('Store offline; clear terminal scrollback.');return
    with s.db() as c:
        c.execute('BEGIN IMMEDIATE');u=c.execute('SELECT * FROM users WHERE name=? AND id NOT IN (SELECT uid FROM retired_users)',(args.name,)).fetchone()
        if not u:raise SystemExit('No such account')
        if args.cmd=='user-state':
            if args.state=='disable' and u['role']=='admin' and u['active'] and c.execute("SELECT count(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]<=1:raise SystemExit('Cannot disable the last active admin')
            c.execute('UPDATE users SET active=? WHERE id=?',(args.state=='enable',u['id']))
        s.revoke(c,u['id']);s.audit(c,u['id'],args.cmd)
    print('Done; existing sessions revoked.')
if __name__=='__main__':main()
