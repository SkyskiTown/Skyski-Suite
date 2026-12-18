"""Opt-in confidential-client OIDC authorization-code prototype.
No dynamic registration, refresh tokens, password grants, implicit flow or email claims.
Requires real relying-party compatibility tests and security review before production.
"""
import base64, hashlib, hmac, json, os, re, time
from urllib.parse import parse_qsl, urlencode, urlsplit
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from fastapi import Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response

def b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode('ascii')

def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()

def token():
    import secrets
    return secrets.token_urlsafe(32)

def equal(a,b):
    return hmac.compare_digest(a.encode(),b.encode())

def config(store):
    raw=os.getenv('CONSOLE_OIDC_CLIENTS','')
    if not raw:return {}
    clients=json.loads(raw)
    if not isinstance(clients,dict) or not clients:raise ValueError('OIDC clients must be a nonempty object')
    for cid,v in clients.items():
        if not isinstance(v,dict) or not re.fullmatch(r'[A-Za-z0-9_-]{2,80}',cid):raise ValueError('Invalid OIDC client')
        host=v.get('host','');uri=v.get('redirect_uri','');secret=v.get('secret','')
        if not isinstance(host,str) or not store.valid_service(host):raise ValueError('Invalid OIDC service host')
        if not isinstance(secret,str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',secret) or secret==store.proxy_key:raise ValueError('Use separate random OIDC client secret')
        if not isinstance(uri,str) or len(uri)>1024:raise ValueError('Invalid OIDC callback')
        u=urlsplit(uri)
        if u.scheme!='https' or u.netloc!=host or not u.path.startswith('/') or u.query or u.fragment or any(x in uri for x in ('\\','\r','\n',' ')):raise ValueError('OIDC callback must be exact HTTPS service URL')
        if not isinstance(v.get('halo_profile',False),bool):raise ValueError('Invalid Halo profile setting')
        if not isinstance(v.get('require_pkce',True),bool):raise ValueError('Invalid PKCE setting')
    if len({v['secret'] for v in clients.values()})!=len(clients):raise ValueError('OIDC clients require distinct secrets')
    return clients

def mount(app,store,root,central_cookie):
    clients=config(store)
    if not clients:return
    issuer='https://'+store.host
    keypath=store.path/'oidc-signing.pem'
    if not keypath.exists():
        key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        fd=os.open(keypath,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,'wb') as f:f.write(key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    key=serialization.load_pem_private_key(keypath.read_bytes(),password=None)
    if not isinstance(key,rsa.RSAPrivateKey) or key.key_size<2048:raise ValueError('Invalid OIDC signing key')
    numbers=key.public_key().public_numbers()
    def integer(n):return b64(n.to_bytes((n.bit_length()+7)//8,'big'))
    jwk={'kty':'RSA','use':'sig','alg':'RS256','n':integer(numbers.n),'e':integer(numbers.e)}
    jwk['kid']=b64(hashlib.sha256(json.dumps({k:jwk[k] for k in ('e','kty','n')},sort_keys=True,separators=(',',':')).encode()).digest())
    with store.db() as c:
        c.executescript("""
CREATE TABLE IF NOT EXISTS oidc_codes(id TEXT PRIMARY KEY,sid TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,client TEXT NOT NULL,uri TEXT NOT NULL,scope TEXT NOT NULL,nonce TEXT NOT NULL,challenge TEXT NOT NULL,expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS oidc_tokens(id TEXT PRIMARY KEY,sid TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,client TEXT NOT NULL,scope TEXT NOT NULL,expires REAL NOT NULL);
""")
    def error(code,status=400):
        return JSONResponse({'error':code},status_code=status)
    def params(pairs):
        out={}
        for k,v in pairs:
            if k in out or len(k)>80 or len(v)>4096:raise ValueError('invalid or repeated parameter')
            out[k]=v
        return out
    def claims(c,sid,client):
        row=c.execute('SELECT u.id,u.name,i.subject,s.expires FROM sessions s JOIN users u ON u.id=s.uid JOIN user_subjects i ON i.uid=u.id WHERE s.id=? AND s.expires>? AND u.active=1',(sid,time.time())).fetchone()
        if not row or not store.allowed(c,row['id'],client['host']):return None
        return row
    def clean(c,now):
        c.execute('DELETE FROM oidc_codes WHERE expires<=?',(now,))
        c.execute('DELETE FROM oidc_tokens WHERE expires<=?',(now,))
    @app.get('/.well-known/openid-configuration')
    def discovery():
        return {'issuer':issuer,'authorization_endpoint':issuer+'/oidc/authorize','token_endpoint':issuer+'/oidc/token','userinfo_endpoint':issuer+'/oidc/userinfo','jwks_uri':issuer+'/oidc/jwks','response_types_supported':['code'],'response_modes_supported':['query'],'grant_types_supported':['authorization_code'],'subject_types_supported':['public'],'id_token_signing_alg_values_supported':['RS256'],'scopes_supported':['openid','profile'],'claims_supported':['iss','sub','aud','exp','iat','nonce','preferred_username','name','login'],'token_endpoint_auth_methods_supported':['client_secret_basic','client_secret_post'],'code_challenge_methods_supported':['S256']}
    @app.get('/oidc/jwks')
    def jwks():return {'keys':[jwk]}
    @app.get('/oidc/authorize')
    def authorize(req:Request):
        try:p=params(req.query_params.multi_items())
        except ValueError:return error('invalid_request')
        client=clients.get(p.get('client_id',''))
        if not client or p.get('redirect_uri')!=client['redirect_uri']:return error('invalid_request')
        state=p.get('state','');scope=p.get('scope','').split();challenge=p.get('code_challenge','');nonce=p.get('nonce','')
        def redirect(**values):
            if state:values['state']=state
            return RedirectResponse(client['redirect_uri']+'?'+urlencode(values),303)
        if not state or len(state)>1024:return error('invalid_request')
        if p.get('response_type')!='code':return redirect(error='unsupported_response_type')
        if not scope or 'openid' not in scope or set(scope)-{'openid','profile'}:return redirect(error='invalid_scope')
        if p.get('response_mode','query')!='query' or p.get('prompt','') not in ('','none') or 'max_age' in p:return redirect(error='invalid_request')
        if (challenge and (p.get('code_challenge_method')!='S256' or not re.fullmatch(r'[A-Za-z0-9_-]{43}',challenge))) or (not challenge and (client.get('require_pkce',True) or 'code_challenge_method' in p)):return redirect(error='invalid_request')
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE');now=time.time();clean(c,now)
            u=store.principal(c,req.cookies.get(central_cookie,''))
            if not u:
                if p.get('prompt')=='none':return redirect(error='login_required')
                return FileResponse(root/'static'/'index.html')
            if not store.allowed(c,u['id'],client['host']):return redirect(error='access_denied')
            if not store.limit(c,'oidc:'+str(u['id'])+':'+p['client_id'],60,now):return error('temporarily_unavailable',429)
            raw=token();c.execute('INSERT INTO oidc_codes VALUES(?,?,?,?,?,?,?,?)',(digest(raw),u['sid'],p['client_id'],client['redirect_uri'],' '.join(sorted(set(scope))),nonce,challenge,min(now+60,u['expires'])))
        return redirect(code=raw)
    @app.post('/oidc/token')
    async def exchange(req:Request):
        if req.headers.get('origin') or req.headers.get('content-type','').split(';')[0].strip().lower()!='application/x-www-form-urlencoded':return error('invalid_request')
        raw=await req.body()
        if len(raw)>16384:return error('invalid_request')
        try:
            p=params(parse_qsl(raw.decode('utf-8'),keep_blank_values=True,strict_parsing=True,max_num_fields=20))
            auth=req.headers.get('authorization','')
            if auth:
                if not auth.startswith('Basic ') or 'client_secret' in p:return error('invalid_client',401)
                from urllib.parse import unquote_plus
                cid,secret=map(unquote_plus,base64.b64decode(auth[6:],validate=True).decode().split(':',1))
                if 'client_id' in p and p['client_id']!=cid:return error('invalid_client',401)
            else:cid,secret=p.get('client_id',''),p.get('client_secret','')
        except (ValueError,UnicodeError):return error('invalid_request')
        client=clients.get(cid)
        if not client or not equal(secret,client['secret']):return error('invalid_client',401)
        if p.get('grant_type')!='authorization_code':return error('unsupported_grant_type')
        if p.get('redirect_uri')!=client['redirect_uri']:return error('invalid_grant')
        with store.db() as c:
            c.execute('BEGIN IMMEDIATE');now=time.time();clean(c,now)
            row=c.execute('SELECT * FROM oidc_codes WHERE id=? AND client=? AND uri=? AND expires>?',(digest(p.get('code','')),cid,client['redirect_uri'],now)).fetchone()
            if not row:return error('invalid_grant')
            verifier=p.get('code_verifier','')
            if row['challenge'] and (not re.fullmatch(r'[A-Za-z0-9._~-]{43,128}',verifier) or not equal(b64(hashlib.sha256(verifier.encode()).digest()),row['challenge'])):return error('invalid_grant')
            if not row['challenge'] and verifier:return error('invalid_grant')
            u=claims(c,row['sid'],client)
            if not u:return error('invalid_grant')
            c.execute('DELETE FROM oidc_codes WHERE id=?',(row['id'],))
            access=token();expiry=int(min(now+120,u['expires']))
            if expiry<=int(now):return error('invalid_grant')
            c.execute('INSERT INTO oidc_tokens VALUES(?,?,?,?,?)',(digest(access),row['sid'],cid,row['scope'],expiry))
            body={'iss':issuer,'sub':u['subject'],'aud':cid,'iat':int(now),'exp':expiry}
            if row['nonce']:body['nonce']=row['nonce']
            if 'profile' in row['scope'].split():
                body.update(name=u['name'],preferred_username=u['name'])
                if client.get('halo_profile',False):body['login']=u['subject']
            header={'alg':'RS256','kid':jwk['kid'],'typ':'JWT'}
            signing='.'.join(b64(json.dumps(x,separators=(',',':')).encode()) for x in (header,body))
            jwt=signing+'.'+b64(key.sign(signing.encode(),padding.PKCS1v15(),hashes.SHA256()))
        return {'access_token':access,'token_type':'Bearer','expires_in':expiry-int(now),'scope':row['scope'],'id_token':jwt}
    @app.get('/oidc/userinfo')
    def userinfo(req:Request):
        auth=req.headers.get('authorization','')
        if not auth.startswith('Bearer ') or len(auth)>256:return error('invalid_token',401)
        with store.db() as c:
            row=c.execute('SELECT * FROM oidc_tokens WHERE id=? AND expires>?',(digest(auth[7:]),time.time())).fetchone()
            client=clients.get(row['client']) if row else None
            u=claims(c,row['sid'],client) if client else None
            if not u:return error('invalid_token',401)
            data={'sub':u['subject']}
            if 'profile' in row['scope'].split():
                data.update(name=u['name'],preferred_username=u['name'])
                if client.get('halo_profile',False):data['login']=u['subject']
            return data
