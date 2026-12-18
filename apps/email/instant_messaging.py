"""Optional internal MSN bridge integration. Existing Email roles remain unchanged."""
import os
import http.client
import json
from urllib.parse import urlsplit
import re
import time
from typing import Literal
import requests
from fastapi import Depends,HTTPException,Request
from pydantic import BaseModel,Field,ConfigDict,StrictBool,StrictInt

Platform=Literal["selfhost","escargot","crosstalk","telegram"]
class Contact(BaseModel):
    model_config=ConfigDict(extra="forbid")
    platform:Platform
    address:str=Field(min_length=1,max_length=256)

class Send(Contact):
    body:str=Field(min_length=1,max_length=4000)

class History(Contact):
    limit:StrictInt=Field(default=50,ge=1,le=100)

class Grant(Contact):
    user_id:StrictInt=Field(gt=0)
    allowed:StrictBool
    expected_revision:StrictInt=Field(ge=0,le=9007199254740991)

class Empty(BaseModel):
    model_config=ConfigDict(extra="forbid")

def enabled():
    return os.environ.get("BRIDGE_IM_ENABLED","false").lower()=="true"

def configuration(owner=False):
    if not enabled():
        raise HTTPException(404,"未启用即时通信")
    token=os.getenv("BRIDGE_IM_ADMIN_KEY" if owner else "BRIDGE_IM_GATEWAY_KEY","")
    other=os.getenv("BRIDGE_IM_GATEWAY_KEY" if owner else "BRIDGE_IM_ADMIN_KEY","")
    port=os.getenv("BRIDGE_IM_PORT","8765")
    if not re.fullmatch(r"[A-Za-z0-9_-]{32,256}",token) or token==other or token==os.getenv("SKYSKI_EMAIL_GATEWAY_KEY") or not re.fullmatch(r"[0-9]{1,5}",port) or not 1<=int(port)<=65535:
        raise HTTPException(503,"即时通信配置不可用")
    return "http://127.0.0.1:"+port,token

def call(path,body,*,owner=False):
    base,token=configuration(owner)
    try:
        with requests.Session() as session:
            session.trust_env=False
            # No proxies, redirects or retry of ambiguous sends.
            with session.post(base+path,json=body,headers={"Authorization":"Bearer "+token},
                              timeout=(3,10),allow_redirects=False,stream=True) as response:
                status=response.status_code
                if status in (400,403,409):
                    raise HTTPException(status,"即时通信请求被拒绝")
                if status not in (200,201,202):
                    raise HTTPException(503,"即时通信服务不可用")
                chunks=[]
                size=0
                for chunk in response.iter_content(16384):
                    size+=len(chunk)
                    if size>8*1024*1024:
                        raise HTTPException(503,"即时通信响应过大")
                    chunks.append(chunk)
                import json
                data=json.loads(b"".join(chunks).decode("utf-8"))
                if not isinstance(data,dict):
                    raise ValueError()
                return data
    except (requests.RequestException,ValueError):
        raise HTTPException(503,"即时通信服务不可用；发送结果未知时请先查询历史记录，勿直接重发") from None

def identity(user):
    # Only the existing authenticated Email session determines this ID.
    return "email:"+str(user["id"])

def schema(c):
    c.execute("""CREATE TABLE IF NOT EXISTS im_revocations (
        user_id INTEGER PRIMARY KEY REFERENCES users(id),
        next_attempt REAL NOT NULL DEFAULT 0
    )""")
    # A database that has opted in cannot silently fall back to an older SSO
    # setup if a deployment loses its environment or switches authentication mode.
    c.execute("""CREATE TABLE IF NOT EXISTS im_console_enforcement (
        id INTEGER PRIMARY KEY CHECK(id=1)
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS im_console_observations (
        user_id INTEGER PRIMARY KEY REFERENCES users(id),
        subject TEXT NOT NULL,
        generation INTEGER,
        eligible INTEGER NOT NULL CHECK(eligible IN (0,1))
    )""")
    # Upgrade safety: older disabled accounts may still hold bridge grants.
    c.execute("INSERT OR IGNORE INTO im_revocations(user_id) SELECT id FROM users WHERE active=0")

def queue_revocation(c,uid):
    c.execute("""INSERT INTO im_revocations(user_id,next_attempt) VALUES (?,0)
        ON CONFLICT(user_id) DO UPDATE SET next_attempt=0""",(uid,))

def console_enforced(c):
    configured=bool(os.getenv("SKYSKI_EMAIL_REVOCATION_KEY") or os.getenv("SKYSKI_CONSOLE_REVOCATION_PORT"))
    current=c.execute("SELECT 1 FROM im_console_enforcement WHERE id=1").fetchone()
    if configured and current is None:
        c.execute("INSERT INTO im_console_enforcement VALUES(1)")
        # No trustworthy historical baseline on first activation. Revoke
        # every existing Email actor, including unbound accounts and owner.
        c.execute("INSERT OR IGNORE INTO im_revocations(user_id) SELECT id FROM users")
    return configured or current is not None

def console_configuration(ctx):
    key=os.getenv("SKYSKI_EMAIL_REVOCATION_KEY","")
    port=os.getenv("SKYSKI_CONSOLE_REVOCATION_PORT","")
    unrelated=(os.getenv("SKYSKI_EMAIL_GATEWAY_KEY",""),
               os.getenv("BRIDGE_IM_GATEWAY_KEY",""),os.getenv("BRIDGE_IM_ADMIN_KEY",""))
    host=urlsplit(ctx.PUBLIC).hostname or ""
    if (ctx.MFA_MODE!="sso" or not re.fullmatch(r"email\.[a-z0-9.-]+",host)
        or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}",key) or key in unrelated
        or not re.fullmatch(r"[0-9]{1,5}",port) or not 1<=int(port)<=65535):
        raise HTTPException(503,"Console 即时通信撤权同步配置不可用")
    return host,int(port),key

def console_states(ctx,subjects):
    """Strict bounded machine-to-machine request. No public URL, proxy or redirect."""
    host,port,key=console_configuration(ctx)
    conn=http.client.HTTPConnection("127.0.0.1",port,timeout=3)
    def unique(pairs):
        obj={}
        for k,v in pairs:
            if k in obj:
                raise ValueError("Duplicate JSON field")
            obj[k]=v
        return obj
    try:
        conn.request("POST","/internal/email/revocation-state",
                     body=json.dumps({"subjects":subjects},separators=(",",":")).encode("utf-8"),
                     headers={"Host":host,"Content-Type":"application/json",
                              "X-Skyski-Email-Revocation-Key":key})
        with conn.getresponse() as response:
            if response.status!=200:
                raise ValueError("Unexpected response status")
            data=response.read(65537)
            if len(data)>65536:
                raise ValueError("Oversize response")
        obj=json.loads(data.decode("utf-8"),object_pairs_hook=unique)
        if not isinstance(obj,dict) or set(obj)!={"states"} or not isinstance(obj["states"],list):
            raise ValueError("Invalid state response")
        if len(obj["states"])!=len(subjects):
            raise ValueError("Incomplete state response")
        states={}
        for state,subject in zip(obj["states"],subjects):
            if (not isinstance(state,dict) or set(state)!={"subject","generation","active","allowed"}
                or state["subject"]!=subject or type(state["active"]) is not bool
                or type(state["allowed"]) is not bool):
                raise ValueError("Invalid state")
            generation=state["generation"]
            if generation is None:
                if state["active"] or state["allowed"]:
                    raise ValueError("Unknown identity marked eligible")
            elif type(generation) is not int or not 0<=generation<=9223372036854775807:
                raise ValueError("Invalid generation")
            if state["allowed"] and not state["active"]:
                raise ValueError("Inactive identity marked eligible")
            states[subject]=(generation,bool(state["active"] and state["allowed"]))
        return states
    except (OSError,http.client.HTTPException,ValueError):
        raise HTTPException(503,"Console 即时通信撤权同步服务不可用") from None
    finally:
        conn.close()

def sync_console(ctx,c,uids):
    """Called only under BEGIN IMMEDIATE; persist observations with the revoke queue.
    Returns None for legacy deployments, otherwise current per-user eligibility.
    Even a denied request must commit its discovered revocations before returning.
    """
    if not console_enforced(c):
        return None
    bindings={uid:subject for subject,uid in ctx.SSO_BINDINGS.items()} if ctx.MFA_MODE=="sso" else {}
    users={}
    for uid in dict.fromkeys(uids):
        row=c.execute("SELECT active FROM users WHERE id=?",(uid,)).fetchone()
        if row is None:
            continue
        subject=bindings.get(uid,"")
        old=c.execute("SELECT subject,generation,eligible FROM im_console_observations WHERE user_id=?",(uid,)).fetchone()
        if old is None or old["subject"]!=subject:
            # Persist mapping changes even when Console is currently unreachable.
            queue_revocation(c,uid)
            c.execute("""INSERT INTO im_console_observations VALUES(?,?,NULL,0)
                ON CONFLICT(user_id) DO UPDATE SET subject=excluded.subject,generation=NULL,eligible=0""",
                (uid,subject))
            old=(subject,None,0)
        users[uid]=(subject,bool(row["active"]),tuple(old))
    subjects=list(dict.fromkeys(subject for subject,_,_ in users.values() if subject))
    try:
        # Validate configuration even for unbound users, and on downgrade.
        console_configuration(ctx)
        states=console_states(ctx,subjects) if subjects else {}
    except HTTPException:
        c.commit()
        raise
    eligible={}
    for uid,(subject,active,old) in users.items():
        generation,allowed=states.get(subject,(None,False))
        allowed=active and allowed
        value=(subject,generation,int(allowed))
        # A disable/enable between polls still changes the monotonic generation.
        # A lower generation (e.g. Console backup restore) also revokes.
        if value!=old:
            queue_revocation(c,uid)
            c.execute("UPDATE im_console_observations SET generation=?,eligible=? WHERE user_id=?",
                      (generation,int(allowed),uid))
        eligible[uid]=allowed
    return eligible

def scan_console(ctx):
    # Batch under the same lock as request-side sync to prevent a delayed poll
    # from writing an older observation over a more recent request result.
    with ctx.db() as c:
        c.execute("BEGIN IMMEDIATE")
        if not console_enforced(c):
            return
        users=[row[0] for row in c.execute("SELECT id FROM users ORDER BY id")]
    for offset in range(0,len(users),128):
        if ctx.STOP.is_set():
            return
        try:
            with ctx.db() as c:
                c.execute("BEGIN IMMEDIATE")
                sync_console(ctx,c,users[offset:offset+128])
        except HTTPException:
            # No cached allow decisions on requests; retry the poll next cycle.
            continue

def require_console(ctx,c,uids):
    eligibility=sync_console(ctx,c,uids)
    if eligibility is not None and any(not eligibility.get(uid,False) for uid in uids):
        c.commit()
        raise HTTPException(403,"Console 即时通信访问权限已撤销或未绑定")

def reconcile_one(ctx,uid=None):
    """Replay only the idempotent revoke operation, never a send or grant."""
    if not enabled():
        return False
    with ctx.db() as c:
        c.execute("BEGIN IMMEDIATE")
        if uid is None:
            row=c.execute("SELECT user_id FROM im_revocations WHERE next_attempt<=? ORDER BY next_attempt,user_id LIMIT 1",(time.time(),)).fetchone()
        else:
            row=c.execute("SELECT user_id FROM im_revocations WHERE user_id=?",(uid,)).fetchone()
        if row is None:
            return False
        target=row["user_id"]
        try:
            result=call("/v1/admin/revoke-actor",{"actor":"email:"+str(target)},owner=True)
            if any(type(result.get(k)) is not int or result[k]<0 for k in ("revoked","cancelled")):
                raise HTTPException(503,"Invalid revocation response")
        except HTTPException:
            c.execute("UPDATE im_revocations SET next_attempt=? WHERE user_id=?",(time.time()+30,target))
        else:
            c.execute("DELETE FROM im_revocations WHERE user_id=?",(target,))
            ctx.audit(c,None,None,"im_revoke_all","email:"+str(target))
        return True

def revocation_worker(ctx):
    while not ctx.STOP.is_set():
        try:
            scan_console(ctx)
        except Exception:
            # Keep processing already durable revocations even if polling fails.
            pass
        try:
            reconcile_one(ctx)
        except Exception:
            # Database/transport errors must not kill the recovery worker.
            # The transaction rolls back; pending work is retained.
            pass
        ctx.STOP.wait(5)

def require_current(ctx,c,req,u,owner=False):
    # Recheck session and account under the same write lock as grant/deactivation.
    row=c.execute("""SELECT u.active,u.role FROM users u JOIN sessions s ON s.user_id=u.id
        WHERE u.id=? AND u.active=1 AND s.token=? AND s.expires>?""",
        (u["id"],ctx.digest(req.cookies.get("sid","")),time.time())).fetchone()
    if row is None:
        raise HTTPException(401,"请登录")
    # Match the existing app.user SSO identity check under the transaction,
    # not only the preliminary dependency check made outside the write lock.
    binding=c.execute("SELECT subject FROM sso_sessions WHERE token=?",
        (ctx.digest(req.cookies.get("sid","")),)).fetchone()
    if ctx.MFA_MODE=="sso":
        if (binding is None or binding[0]!=req.state.sso_subject or req.state.sso_uid!=u["id"]
            or ctx.SSO_BINDINGS.get(binding[0])!=u["id"]):
            raise HTTPException(401,"会话身份已变化")
    elif binding is not None:
        raise HTTPException(401,"会话身份已变化")
    if owner and row["role"]!="admin":
        raise HTTPException(403,"需要管理员权限")

def require_reconciled(c,uid):
    if c.execute("SELECT 1 FROM im_revocations WHERE user_id=?",(uid,)).fetchone():
        # Persist any Console generation/mapping change recorded by this request.
        c.commit()
        raise HTTPException(409,"即时通信撤权尚未同步，请稍后重试")

def user_call(ctx,req,u,path,payload):
    # Serialize with deactivation and revocation acknowledgement, including
    # requests authenticated just before an account was disabled.
    with ctx.db() as c:
        c.execute("BEGIN IMMEDIATE")
        require_current(ctx,c,req,u)
        require_console(ctx,c,[u["id"]])
        require_reconciled(c,u["id"])
        return call(path,dict(payload,actor=identity(u)))

def install(ctx):
    app=ctx.app
    @app.get("/api/im/status")
    def status(u=Depends(ctx.user)):
        return {"enabled":enabled()}

    @app.get("/api/im/contacts")
    def contacts(req:Request,u=Depends(ctx.user)):
        return user_call(ctx,req,u,"/v1/im/contacts",{})

    @app.post("/api/im/history")
    def history(v:History,req:Request,u=Depends(ctx.user)):
        return user_call(ctx,req,u,"/v1/im/history",v.model_dump())

    @app.post("/api/im/send",status_code=202)
    def send(v:Send,req:Request,u=Depends(ctx.user)):
        if not v.body.strip():
            raise HTTPException(400,"消息不能为空")
        return user_call(ctx,req,u,"/v1/im/send",v.model_dump())

    @app.get("/api/im/admin/contacts")
    def owner_contacts(req:Request,u=Depends(ctx.admin)):
        with ctx.db() as c:
            c.execute("BEGIN IMMEDIATE")
            require_current(ctx,c,req,u,owner=True)
            require_console(ctx,c,[u["id"]])
            require_reconciled(c,u["id"])
            snapshot=call("/v1/admin/grant-snapshot",{},owner=True)
        revision=snapshot.get("revision")
        if type(revision) is not int or not 0<=revision<=9007199254740991 or not isinstance(snapshot.get("contacts"),list):
            raise HTTPException(503,"即时通信授权版本不可用")
        return snapshot

    @app.get("/api/im/admin/users")
    def owner_users(req:Request,u=Depends(ctx.admin)):
        configuration(owner=True)
        with ctx.db() as c:
            c.execute("BEGIN IMMEDIATE")
            require_current(ctx,c,req,u,owner=True)
            require_console(ctx,c,[u["id"]])
            require_reconciled(c,u["id"])
            return {"users":[dict(r) for r in c.execute("""SELECT u.id,u.name,u.active,
                EXISTS(SELECT 1 FROM im_revocations r WHERE r.user_id=u.id) AS im_revocation_pending
                FROM users u ORDER BY u.name""")]}

    @app.post("/api/im/admin/grant")
    def grant(v:Grant,req:Request,u=Depends(ctx.admin)):
        with ctx.db() as c:
            c.execute("BEGIN IMMEDIATE")
            require_current(ctx,c,req,u,owner=True)
            row=c.execute("SELECT id,active FROM users WHERE id=?",(v.user_id,)).fetchone()
            if row is None or (v.allowed and not row["active"]):
                raise HTTPException(400,"用户不存在或已停用")
            # A grant must check BOTH the owner and target against current
            # Console state. Revoking remains possible for an inactive target.
            require_console(ctx,c,[u["id"],v.user_id] if v.allowed else [u["id"]])
            # Pending owner revocations are only relevant to the new enforced
            # mode; legacy local/SSO owner behaviour is preserved elsewhere.
            if console_enforced(c):
                require_reconciled(c,u["id"])
            if v.allowed:
                require_reconciled(c,v.user_id)
            payload=v.model_dump(exclude={"user_id"})
            payload["actor"]="email:"+str(v.user_id)
            # The browser's expected_revision is retained in payload.
            # The actor-specific version adds a second fence for the mutation.
            # Do not refresh the page revision or retry a conflicting request.
            version=call("/v1/admin/grant-version",{"actor":payload["actor"]},owner=True).get("version")
            if type(version) is not int or version<0:
                raise HTTPException(503,"即时通信授权版本不可用")
            payload["expected_version"]=version
            result=call("/v1/admin/grant",payload,owner=True)
            # Bridge maintains the grant audit; Email records the owner performing it.
            ctx.audit(c,u,None,"im_grant" if v.allowed else "im_revoke",payload["actor"])
            return result
