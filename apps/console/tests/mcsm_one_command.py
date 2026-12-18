"""Disposable Linux runner end-to-end deployment of the actual imported single-container image."""
import argparse
import getpass
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch

root=Path(sys.argv[1]).resolve()
source=Path(sys.argv[2]).resolve()
bundle=Path(sys.argv[3]).resolve()
cert=Path(sys.argv[4]).resolve()
nginx=Path("/etc/nginx/conf.d/skyski-console.conf")
spec=importlib.util.spec_from_file_location("installer",source/"dockerfile/deploy-skyski.py")
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
envfile=root/".env"
services=root/"deploy/services.local.json"
# Isolated test-only account, keys and recovery codes. Never print them.
import secrets
password=secrets.token_urlsafe(24)
proxy=secrets.token_hex(32)
existing_client=secrets.token_hex(32)
existing={"halo":{"host":"halo.skyski.test","redirect_uri":"https://halo.skyski.test/login/oauth2/code/sso",
                  "secret":existing_client,"require_pkce":False,"halo_profile":True}}
envfile.write_text("CONSOLE_DOMAIN=skyski.test\nCONSOLE_PROXY_KEY="+proxy+"\nCONSOLE_DATA_DIR=/data\nCONSOLE_OIDC_CLIENTS='"+json.dumps(existing)+"'\n")
envfile.chmod(0o600)
services.write_text(json.dumps({"halo.skyski.test":"127.0.0.1:18080"}))
m.compose(root,"build",timeout=900)
m.compose(root,"up","-d")
fixture=m.compose(root,"exec","-T","console","python","-c",
    "import json,sys;from console import from_env; p=json.load(sys.stdin);s=from_env();secret,codes=s.provision('owner',p['password'],'admin');print(json.dumps({'secret':secret,'codes':codes}))",
    data=json.dumps({"password":password}))
identity=json.loads(fixture.stdout)
env=json.loads(m.compose(root,"exec","-T","console","python","-c","import os,json;print(json.dumps(dict(os.environ)))").stdout)
config=m.render(root,json.loads(services.read_text()),env,str(cert),str(cert.with_name("server.key")))
m.private_write(nginx,config)
m.run(["nginx","-t"])
m.run(["systemctl","restart","nginx"])
origin="https://console.skyski.test"
def login(code):
    api=m.Api(origin,True,str(cert))
    assert api.request("/api/login",{"name":"owner","password":password})["requires_totp"]
    api.request("/api/verify",{"code":code,"remember":False})
    assert api.request("/api/me")["role"]=="admin"
    return api
# Validate existing authorized service and OIDC client are preserved.
api=login(identity["codes"][0])
api.request("/api/admin/services/create",dict(host="halo.skyski.test",title="Existing service",active=True,order=10))
api.request("/api/logout",{})
# Use actual fresh TOTP, not a recovery code, for installation.
import time,base64,hmac,hashlib,struct
def totp():
    step=int(time.time())//30
    k=identity["secret"];raw=base64.b32decode(k+"="*((8-len(k)%8)%8))
    h=hmac.new(raw,struct.pack(">Q",step),hashlib.sha1).digest()
    offset=h[-1]&15
    return str((int.from_bytes(h[offset:offset+4],"big")&0x7fffffff)%1000000).zfill(6)
args=argparse.Namespace(console_dir=str(root),services=str(services),nginx_config=str(nginx),
                        host="mcsm.skyski.test",bundle=str(bundle),ca_cert=str(cert))
with patch("builtins.input",side_effect=["YES","owner"]),patch.object(getpass,"getpass",side_effect=lambda p:password if "密码" in p else totp()):
    m.deploy(args)
assert m.docker("inspect","--format","{{.HostConfig.NetworkMode}}",m.NAME).stdout.strip()=="host"
assert m.docker("inspect","--format","{{.State.Health.Status}}",m.NAME).stdout.strip()=="healthy"
m.docker("exec",m.NAME,"sh","-c","! command -v java")
assert json.loads(services.read_text())=={"halo.skyski.test":"127.0.0.1:18080","mcsm.skyski.test":"127.0.0.1:23333"}
newenv=json.loads(m.compose(root,"exec","-T","console","python","-c","import os,json;print(json.dumps(dict(os.environ)))").stdout)
assert json.loads(newenv["CONSOLE_OIDC_CLIENTS"])["halo"]==existing["halo"]
api=login(identity["codes"][1])
catalog=api.request("/api/admin/catalog")
assert any(s["host"]=="halo.skyski.test" and s["title"]=="Existing service" for s in catalog["services"])
assert any(s["host"]=="mcsm.skyski.test" for s in catalog["services"])
M="https://mcsm.skyski.test"
with api.opener.open(M+"/_skyski/start",timeout=20) as r:assert r.geturl()==M+"/"
with api.opener.open(M+"/api/auth/sso/authorize",timeout=30) as r:assert r.status==200
from urllib.request import Request
with api.opener.open(Request(M+"/api/auth/",headers={"X-Requested-With":"XMLHttpRequest"}),timeout=20) as r:
    auth=json.load(r)
assert auth["status"]==200 and auth["data"]["userName"]=="admin"
api.request("/api/logout",{})
# Re-running must refuse the existing volume and container before any changes.
old=envfile.read_bytes()
try:m.deploy(args)
except m.DeployError as e:assert "现有 MCSManager" in str(e)
else:raise AssertionError("Repeat deployment must refuse")
assert envfile.read_bytes()==old
print("PASS actual one-command install, Console SSO, existing service/client preservation and duplicate refusal")
