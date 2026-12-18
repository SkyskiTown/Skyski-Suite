"""Real offline Console installation followed by the verified MCSManager installer."""
import argparse
import base64
import getpass
import hashlib
import hmac
import importlib.util
import json
import secrets
import struct
import sys
import time
from pathlib import Path
from unittest.mock import patch

root=Path(sys.argv[1]).resolve()
cert=Path(sys.argv[2]).resolve()
mcsm=Path(sys.argv[3]).resolve()
bundle=Path(sys.argv[4]).resolve()
nginx=Path("/etc/nginx/conf.d/skyski-console.conf")
def module(name,file):
    spec=importlib.util.spec_from_file_location(name,file)
    obj=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(obj)
    return obj
c=module("console_installer",root/"deploy-console.py")
m=module("mcsm_installer",mcsm/"dockerfile/deploy-skyski.py")
password=secrets.token_urlsafe(24)
enrollment={}
used_step=None

def totp():
    global used_step
    # A second use of a TOTP step must be rejected, so wait for the next step.
    if used_step is not None:
        deadline=time.monotonic()+35
        while int(time.time())//30<=used_step:
            assert time.monotonic()<deadline
            time.sleep(.2)
    step=int(time.time())//30
    key=enrollment["secret"]
    raw=base64.b32decode(key+"="*((8-len(key)%8)%8))
    mac=hmac.new(raw,struct.pack(">Q",step),hashlib.sha1).digest()
    offset=mac[-1]&15
    used_step=step
    return str((int.from_bytes(mac[offset:offset+4],"big")&0x7fffffff)%1000000).zfill(6)
def remember(record,path):
    # CI must not expose TOTP enrollment material or recovery codes.
    enrollment.update(record)
    assert path.stat().st_mode & 0o777==0o600
args=argparse.Namespace(domain="skyski.test",cert=str(cert),cert_key=str(cert.with_name("server.key")),
                        nginx_config=str(nginx),bundle=str(root),ca_cert=str(cert))
source,image_id=c.verify_bundle(root)
with patch("builtins.input",side_effect=["YES","owner"]),patch.object(c,"show_enrollment",side_effect=remember),patch.object(getpass,"getpass",side_effect=lambda p:password if "密码" in p else totp()):
    recovery=c.deploy(args,root)
assert c.run(["docker","image","inspect","--format","{{.Id}}",c.IMAGE]).stdout.strip()==image_id
assert c.compose(root,"exec","-T","console","id","-u").stdout.strip()=="10001"
original_env=(root/".env").read_bytes()
original_nginx=nginx.read_bytes()
try:c.deploy(args,root)
except c.InstallError as e:assert "已有配置" in str(e)
else:raise AssertionError("Repeat Console installation must refuse")
assert (root/".env").read_bytes()==original_env and nginx.read_bytes()==original_nginx
# Login using a new authenticator step, preserve session and immutable identity across recreation.
api=c.Api("https://console.skyski.test",str(cert))
assert api.request("/api/login",dict(name="owner",password=password))["requires_totp"]
api.request("/api/verify",dict(code=totp(),remember=False))
before=api.request("/api/admin/catalog")["users"][0]["subject"]
c.compose(root,"up","-d","--force-recreate","--no-deps","--no-build","--pull","never")
c.wait_until(lambda:api.request("/api/me")["role"]=="admin","session not preserved")
assert api.request("/api/admin/catalog")["users"][0]["subject"]==before
api.request("/api/logout",{})
print("PASS exact imported Console image, native TOTP, private data, duplicate refusal and identity/session persistence")
# Continue from the actual installed Console, not a pre-seeded database or manually written config.
margs=argparse.Namespace(console_dir=str(root),services="deploy/services.local.json",
                         nginx_config=str(nginx),host="mcsm.skyski.test",
                         bundle=str(bundle),ca_cert=str(cert))
with patch("builtins.input",side_effect=["YES","owner"]),patch.object(getpass,"getpass",side_effect=lambda p:password if "密码" in p else totp()):
    m.deploy(margs)
assert m.docker("inspect","--format","{{.State.Health.Status}}",m.NAME).stdout.strip()=="healthy"
assert m.docker("inspect","--format","{{.HostConfig.NetworkMode}}",m.NAME).stdout.strip()=="host"
assert json.loads((root/"deploy/services.local.json").read_text())=={"mcsm.skyski.test":"127.0.0.1:23333"}
print("PASS complete Console one-command install followed by actual MCSManager one-command install and SSO")
# Only fixture recovery material is removed, after the test; production installer never deletes it.
recovery.unlink()
recovery.parent.rmdir()
