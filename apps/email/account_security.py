"""Account lifecycle, TOTP (RFC 6238) and account-scoped persistent notifications."""
import asyncio, base64, hashlib, hmac, json, re, secrets, struct, threading, time
from urllib.parse import quote, urlencode
from fastapi import Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
import instant_messaging as im
import login_throttle

def schema(c):
    login_throttle.schema(c)
    cols={r[1] for r in c.execute('PRAGMA table_info(users)')}
    for name,kind in [('must_change_password','INTEGER NOT NULL DEFAULT 0'),('totp_secret','BLOB'),('totp_last','INTEGER NOT NULL DEFAULT -1'),('totp_pending','BLOB'),('totp_pending_until','REAL NOT NULL DEFAULT 0')]:
        if name not in cols:c.execute('ALTER TABLE users ADD COLUMN '+name+' '+kind)
    c.executescript("""
CREATE TABLE IF NOT EXISTS login_challenges(token TEXT PRIMARY KEY,user_id INTEGER NOT NULL REFERENCES users(id),expires REAL NOT NULL,attempts INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS recovery_codes(user_id INTEGER NOT NULL REFERENCES users(id),digest TEXT NOT NULL,PRIMARY KEY(user_id,digest));
CREATE TABLE IF NOT EXISTS notifications(id INTEGER PRIMARY KEY AUTOINCREMENT,user_id INTEGER NOT NULL REFERENCES users(id),ts REAL NOT NULL,kind TEXT NOT NULL,message_id INTEGER,draft_id INTEGER,seen INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS notifications_user ON notifications(user_id,id);
CREATE INDEX IF NOT EXISTS notifications_unread ON notifications(user_id,seen);
CREATE INDEX IF NOT EXISTS audit_action_id ON audit(action,id);
""")
    c.execute('DELETE FROM login_challenges WHERE expires<?',(time.time(),))
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def totp(secret,counter):
    key=base64.b32decode(secret+'='*((-len(secret))%8))
    value=hmac.new(key,struct.pack('>Q',counter),hashlib.sha1).digest()
    i=value[-1]&15
    return '%06d'%((int.from_bytes(value[i:i+4],'big')&0x7fffffff)%1000000)
def totp_step():return int(time.time())//30
def matching_step(secret,code,last=-1):
    if not re.fullmatch(r'[0-9]{6}',code):return None
    step=totp_step()
    for n in (step,step-1,step+1):
        if n>last and n>=0 and hmac.compare_digest(totp(secret,n),code):return n
    return None
def verify_second(c,a,u,code,allow_recovery=True):
    code=code.strip()
    if not u['totp_secret']:return False
    key=a.FERNET.decrypt(u['totp_secret']).decode('ascii')
    step=matching_step(key,code,u['totp_last'])
    if step is not None:
        c.execute('UPDATE users SET totp_last=? WHERE id=?',(step,u['id']))
        return True
    if allow_recovery and re.fullmatch(r'[0-9a-fA-F]{4}(?:-[0-9a-fA-F]{4}){3}',code):
        return c.execute('DELETE FROM recovery_codes WHERE user_id=? AND digest=?',(u['id'],digest(code.lower()))).rowcount==1
    return False
def new_codes(c,uid):
    codes=['-'.join(secrets.token_hex(2) for _ in range(4)) for _ in range(8)]
    c.execute('DELETE FROM recovery_codes WHERE user_id=?',(uid,))
    c.executemany('INSERT INTO recovery_codes VALUES(?,?)',[(uid,digest(code)) for code in codes])
    return codes
def issue_session(c,a,u,resp,subject=None):
    now=time.time();token=secrets.token_urlsafe(32)
    c.execute('DELETE FROM sessions WHERE expires<?',(now,))
    c.execute('INSERT INTO sessions VALUES(?,?,?)',(digest(token),u['id'],now+43200))
    if subject is not None:c.execute('INSERT INTO sso_sessions VALUES(?,?)',(digest(token),subject))
    a.audit(c,u,None,'login')
    resp.set_cookie('sid',token,httponly=True,secure=a.SECURE,samesite='lax',max_age=None if subject is not None else 43200)
    return {'ok':True,'must_change_password':subject is None and bool(u['must_change_password'])}
def login(a,name,password,resp):
    if a.MFA_MODE=='sso':raise HTTPException(403,'请通过 Skyski Console 登录')
    # Read a credential snapshot, then release the database before the
    # expensive password hash. Invalid credentials need no writer lock.
    with a.db() as c:
        snapshot=c.execute('SELECT id,password FROM users WHERE name=? AND active=1',(name,)).fetchone()
    salt=snapshot['password'].split(':')[0] if snapshot else '0'*32
    valid=hmac.compare_digest(a.pw(password,salt),snapshot['password'] if snapshot else 'invalid')
    if not valid or snapshot is None:raise HTTPException(401,'用户名或密码错误')
    with a.db() as c:
        # Re-read the account under the same write lock used by disable/reset.
        # A changed password or inactive account must never receive a session.
        c.execute('BEGIN IMMEDIATE')
        u=c.execute('SELECT * FROM users WHERE id=? AND name=? AND active=1',(snapshot['id'],name)).fetchone()
        if u is None or not hmac.compare_digest(u['password'],snapshot['password']):
            raise HTTPException(401,'用户名或密码错误')
        if a.MFA_MODE=='local' and u['totp_secret']:
            token=secrets.token_urlsafe(32);now=time.time()
            c.execute('DELETE FROM login_challenges WHERE expires<? OR user_id=?',(now,u['id']))
            c.execute('INSERT INTO login_challenges(token,user_id,expires) VALUES(?,?,?)',(digest(token),u['id'],now+300))
            return {'ok':False,'requires_totp':True,'challenge':token}
        return issue_session(c,a,u,resp)
def revoke(c,uid):
    c.execute('DELETE FROM push_subscriptions WHERE user_id=?',(uid,))
    c.execute('DELETE FROM sessions WHERE user_id=?',(uid,))
    c.execute('DELETE FROM login_challenges WHERE user_id=?',(uid,))
    c.execute('DELETE FROM oauth WHERE user_id=?',(uid,))
    c.execute('UPDATE users SET totp_pending=NULL,totp_pending_until=0 WHERE id=?',(uid,))
def current(c,uid):
    u=c.execute('SELECT * FROM users WHERE id=? AND active=1',(uid,)).fetchone()
    if not u:raise HTTPException(401,'账户已停用')
    return u
ATTEMPTS={};LOCK=threading.Lock()
def limited(key):
    with LOCK:
        now=time.monotonic()
        for k,v in list(ATTEMPTS.items()):
            if not v or now-v[-1]>300:ATTEMPTS.pop(k,None)
        entries=ATTEMPTS.setdefault(key,[])
        entries[:]=[t for t in entries if now-t<300]
        if len(entries)>=10:raise HTTPException(429,'尝试次数过多，请五分钟后重试')
        entries.append(now)
def reauth(c,a,uid,password,admin=False,expected=None):
    u=current(c,uid)
    if (admin and u['role']!='admin') or (expected is not None and u['password']!=expected):raise HTTPException(403,'身份已改变，请重新登录')
    if not hmac.compare_digest(a.pw(password,u['password'].split(':')[0]),u['password']):raise HTTPException(403,'当前密码错误')
    return u
def validate_password(p,old=None):
    if len(p)<12 or len(p)>256:raise HTTPException(400,'密码长度须为12至256字符')
    if old is not None and p==old:raise HTTPException(400,'新密码不能与当前密码相同')
class Verify(BaseModel):
    challenge:str=Field(min_length=32,max_length=128)
    code:str=Field(max_length=32)
class Password(BaseModel):
    current_password:str=Field(max_length=256)
    new_password:str=Field(max_length=256)
class Reauth(BaseModel):
    current_password:str=Field(max_length=256)
class Factor(Reauth):
    code:str=Field(max_length=32)
class State(Reauth):
    active:bool
class Reset(Reauth):
    new_password:str=Field(max_length=256)
class Read(BaseModel):
    ids:list[int]=Field(default_factory=list,max_length=200)
    through:int|None=Field(default=None,ge=0)

# No raw mail, user secrets, or audit details are exposed in notifications.
KINDS={'receive':'新邮件','assign':'任务分配','note':'内部留言','draft_submit':'草稿待审核','draft_approve':'草稿审核通过','draft_reject':'草稿退回','send_unknown':'发件结果待核实','send_upload_paused':'附件上传暂停','send_accepted':'邮箱已接受发件请求'}
CHANGES=set(KINDS)|{'merge','claim','release','done','archive','restore','draft_create','draft_edit','draft_withdraw','draft_discard','draft_adopt','draft_dispatch','send_resolve','rule_apply','ai_classify','ai_error'}
def notify(c,u,mid,action,detail):
    if action not in KINDS:return
    actor=u['id'] if u else None
    draft=None;targets=set()
    if action=='receive':
        targets.update(r[0] for r in c.execute('SELECT id FROM users WHERE active=1'))
    elif action in ('assign','note'):
        row=c.execute('SELECT owner FROM messages WHERE id=?',(mid,)).fetchone()
        if row and row[0] is not None:targets.add(row[0])
    elif action.startswith('draft_'):
        match=re.match(r'草稿 #(\d+)',detail)
        if match:
            draft=int(match.group(1))
            row=c.execute('SELECT owner FROM drafts WHERE id=?',(draft,)).fetchone()
            if action=='draft_submit':
                targets.update(r[0] for r in c.execute("SELECT id FROM users WHERE active=1 AND role IN ('admin','supervisor')"))
            elif row and row[0] is not None:targets.add(row[0])
    elif action.startswith('send_') and actor is not None:
        targets.add(actor)
    if not action.startswith('send_'):targets.discard(actor)
    for uid in targets:
        c.execute('INSERT INTO notifications(user_id,ts,kind,message_id,draft_id) SELECT id,?,?,?,? FROM users WHERE id=? AND active=1',(time.time(),action,mid,draft,uid))
def notification_snapshot(c,uid):
    latest,unread=c.execute('SELECT coalesce(max(id),0),coalesce(sum(seen=0),0) FROM notifications WHERE user_id=?',(uid,)).fetchone()
    marks=tuple(sorted(CHANGES));qs=','.join('?' for _ in marks)
    rev=c.execute('SELECT coalesce(max(id),0) FROM audit WHERE action IN ('+qs+')',marks).fetchone()[0]
    mail_latest=c.execute("SELECT coalesce(max(id),0) FROM notifications WHERE user_id=? AND kind='receive'",(uid,)).fetchone()[0]
    return {'latest':latest,'unread':unread,'revision':rev,'mail_latest':mail_latest}
def install(a):
    app=a.app
    def require_local_mfa():
        if a.MFA_MODE!='local':raise HTTPException(403,'二步验证由 Skyski Console 统一管理')
    @app.post('/api/login/verify')
    def verify(v:Verify,resp:Response):
        require_local_mfa()
        result=None
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT * FROM login_challenges WHERE token=?',(digest(v.challenge),)).fetchone()
            if not row or row['expires']<=time.time() or row['attempts']>=5:
                raise HTTPException(401,'验证请求已失效，请重新登录')
            u=current(c,row['user_id'])
            if not login_throttle.allow(c, [('factor', u['id'])]):
                raise HTTPException(429,'请稍后再试')
            if verify_second(c,a,u,v.code):
                c.execute('DELETE FROM login_challenges WHERE user_id=?',(u['id'],))
                result=issue_session(c,a,u,resp)
            else:
                # Commit failed attempts before returning the error.
                c.execute('UPDATE login_challenges SET attempts=attempts+1 WHERE token=?',(row['token'],))
        if result is None:raise HTTPException(401,'验证码错误、过期或已经使用')
        return result
    @app.get('/api/admin/users')
    def admin_users(u=Depends(a.admin)):
        with a.db() as c:return [{**dict(r),'totp_enabled':a.MFA_MODE=='local' and bool(r['totp_enabled']),'mfa_mode':a.MFA_MODE} for r in c.execute('SELECT id,name,role,active,must_change_password,totp_secret IS NOT NULL AS totp_enabled FROM users ORDER BY name')]
    @app.post('/api/admin/users/{uid}/state')
    def change_state(uid:int,v:State,u=Depends(a.admin)):
        limited(('reauth',u['id']))
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE')
            reauth(c,a,u['id'],v.current_password,True,u['password'])
            if uid==u['id']:raise HTTPException(400,'不能停用自己的账户')
            target=c.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
            if not target:raise HTTPException(404,'账户不存在')
            if not v.active and target['role']=='admin' and c.execute("SELECT count(*) FROM users WHERE role='admin' AND active=1").fetchone()[0]<=1:
                raise HTTPException(409,'至少保留一个启用的管理员')
            if bool(target['active'])!=v.active:
                c.execute('UPDATE users SET active=? WHERE id=?',(int(v.active),uid))
                revoke(c,uid)
                if not v.active: im.queue_revocation(c,uid)
                a.audit(c,u,None,'user_enable' if v.active else 'user_disable',target['name'])
        if not v.active and im.enabled():
            im.reconcile_one(a,uid)
        return {'ok':True}
    @app.post('/api/admin/users/{uid}/password')
    def reset_password(uid:int,v:Reset,u=Depends(a.admin)):
        limited(('reauth',u['id']));validate_password(v.new_password)
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');reauth(c,a,u['id'],v.current_password,True,u['password'])
            if uid==u['id']:raise HTTPException(400,'请在账户安全中修改自己的密码')
            target=c.execute('SELECT * FROM users WHERE id=?',(uid,)).fetchone()
            if not target:raise HTTPException(404,'账户不存在')
            if hmac.compare_digest(a.pw(v.new_password,target['password'].split(':')[0]),target['password']):raise HTTPException(400,'临时密码不能与旧密码相同')
            c.execute('UPDATE users SET password=?,must_change_password=1 WHERE id=?',(a.pw(v.new_password),uid))
            revoke(c,uid);a.audit(c,u,None,'user_password_reset',target['name'])
        return {'ok':True}
    @app.post('/api/security/password')
    def password(v:Password,resp:Response,u=Depends(a.user)):
        limited(('reauth',u['id']));validate_password(v.new_password,v.current_password)
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');reauth(c,a,u['id'],v.current_password,expected=u['password'])
            c.execute('UPDATE users SET password=?,must_change_password=0 WHERE id=?',(a.pw(v.new_password),u['id']))
            revoke(c,u['id']);a.audit(c,u,None,'password_change')
        resp.delete_cookie('sid');return {'ok':True}
    @app.post('/api/security/totp/start')
    def begin(v:Reauth,u=Depends(a.user)):
        require_local_mfa()
        limited(('reauth',u['id']))
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');row=reauth(c,a,u['id'],v.current_password,expected=u['password'])
            if row['totp_secret']:raise HTTPException(409,'二步验证已启用')
            secret=base64.b32encode(secrets.token_bytes(20)).decode('ascii').rstrip('=')
            c.execute('UPDATE users SET totp_pending=?,totp_pending_until=? WHERE id=?',(a.FERNET.encrypt(secret.encode()),time.time()+600,u['id']))
        uri='otpauth://totp/'+quote('Skyski:'+u['name'],safe='')+'?'+urlencode({'secret':secret,'issuer':'Skyski','algorithm':'SHA1','digits':6,'period':30})
        return {'secret':secret,'uri':uri}
    @app.post('/api/security/totp/confirm')
    def confirm(v:Factor,req:Request,u=Depends(a.user)):
        require_local_mfa()
        limited(('reauth',u['id']))
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');row=reauth(c,a,u['id'],v.current_password,expected=u['password'])
            if row['totp_secret'] or not row['totp_pending'] or row['totp_pending_until']<=time.time():raise HTTPException(409,'设置已失效，请重新开始')
            step=matching_step(a.FERNET.decrypt(row['totp_pending']).decode('ascii'),v.code.strip())
            if step is None:raise HTTPException(400,'动态验证码错误')
            c.execute('UPDATE users SET totp_secret=totp_pending,totp_pending=NULL,totp_pending_until=0,totp_last=? WHERE id=?',(step,u['id']))
            codes=new_codes(c,u['id'])
            c.execute('DELETE FROM push_subscriptions WHERE user_id=? AND session_id<>?',(u['id'],digest(req.cookies.get('sid',''))))
            c.execute('DELETE FROM sessions WHERE user_id=? AND token<>?',(u['id'],digest(req.cookies.get('sid',''))))
            c.execute('DELETE FROM login_challenges WHERE user_id=?',(u['id'],))
            a.audit(c,u,None,'totp_enable')
        return {'recovery_codes':codes}
    @app.post('/api/security/totp/disable')
    def disable(v:Factor,resp:Response,u=Depends(a.user)):
        require_local_mfa()
        limited(('reauth',u['id']))
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');row=reauth(c,a,u['id'],v.current_password,expected=u['password'])
            if not verify_second(c,a,row,v.code):raise HTTPException(403,'需要有效的动态验证码或恢复码')
            c.execute('UPDATE users SET totp_secret=NULL,totp_last=-1 WHERE id=?',(u['id'],))
            c.execute('DELETE FROM recovery_codes WHERE user_id=?',(u['id'],))
            revoke(c,u['id']);a.audit(c,u,None,'totp_disable')
        resp.delete_cookie('sid');return {'ok':True}
    @app.post('/api/security/totp/recovery')
    def recovery(v:Factor,u=Depends(a.user)):
        require_local_mfa()
        limited(('reauth',u['id']))
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');row=reauth(c,a,u['id'],v.current_password,expected=u['password'])
            if not verify_second(c,a,row,v.code):raise HTTPException(403,'需要有效的动态验证码或恢复码')
            codes=new_codes(c,u['id']);a.audit(c,u,None,'totp_recovery_refresh')
        return {'recovery_codes':codes}
    @app.get('/api/notifications/state')
    def native_state(u=Depends(a.user)):
        with a.db() as c:return notification_snapshot(c,u['id'])
    @app.get('/api/notifications/new-mail')
    def new_mail(after:int=0,through:int=0,u=Depends(a.user)):
        if after<0 or through<after:raise HTTPException(400,'无效通知游标')
        with a.db() as c:return {'items':[dict(r) for r in c.execute("SELECT id,message_id FROM notifications WHERE user_id=? AND kind='receive' AND id>? AND id<=? ORDER BY id LIMIT 100",(u['id'],after,through))]}
    @app.get('/api/notifications')
    def notifications(u=Depends(a.user)):
        with a.db() as c:
            return {**notification_snapshot(c,u['id']),'items':[dict(r) for r in c.execute('SELECT id,ts,kind,message_id,draft_id,seen FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 100',(u['id'],))]}
    @app.post('/api/notifications/read')
    def mark(v:Read,u=Depends(a.user)):
        with a.db() as c:
            if v.ids:
                c.executemany('UPDATE notifications SET seen=1 WHERE user_id=? AND id=?',[(u['id'],n) for n in v.ids])
            if v.through is not None:c.execute('UPDATE notifications SET seen=1 WHERE user_id=? AND id<=?',(u['id'],v.through))
            return notification_snapshot(c,u['id'])
    @app.get('/api/events')
    async def events(req:Request,u=Depends(a.user)):
        uid=u['id'];token=digest(req.cookies.get('sid',''))
        def snapshot():
            with a.db() as c:
                valid=c.execute('SELECT 1 FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.user_id=? AND s.expires>? AND u.active=1 AND u.must_change_password=0',(token,uid,time.time())).fetchone()
                return notification_snapshot(c,uid) if valid else None
        async def stream():
            previous=None;heartbeat=0
            while not a.STOP.is_set() and not await req.is_disconnected():
                data=await asyncio.to_thread(snapshot)
                if data is None:
                    yield 'event: session-ended\ndata: {}\n\n';return
                if data!=previous:
                    previous=data;yield 'event: change\ndata: '+json.dumps(data,separators=(',',':'))+'\n\n'
                elif heartbeat%10==0:yield ': keepalive\n\n'
                heartbeat+=1;await asyncio.sleep(1.5)
        return StreamingResponse(stream(),media_type='text/event-stream',headers={'Cache-Control':'no-store','X-Accel-Buffering':'no'})
