#!/usr/bin/env python3
"""Fresh standard Compose deployment of Skyski Console, with verified HTTPS and MFA."""
import argparse
import getpass
import hashlib
import http.cookiejar
import json
import os
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT=Path(__file__).resolve().parent
IMAGE="skyskitown/skyski-console:docker"
ARCHIVE="skyski-console-linux-amd64-docker.tar.gz"
BUNDLE_FILES=(ARCHIVE,"CONSOLE-SOURCE.txt","CONSOLE-IMAGE-ID.txt")
MANIFEST="CONSOLE-SHA256SUMS.txt"

class InstallError(Exception):
    pass

def require(ok,message):
    if not ok:raise InstallError(message)

def run(args,*,cwd=None,data=None,allow=False,timeout=300):
    r=subprocess.run(args,cwd=cwd,input=data,text=True,stdout=subprocess.PIPE,
                     stderr=subprocess.PIPE,timeout=timeout)
    if r.returncode and not allow:
        raise InstallError("命令失败: "+" ".join(args[:2])+"。请检查本机服务、权限或配置。")
    return r

def compose(root,*args,**kw):
    return run(["docker","compose",*args],cwd=root,**kw)

def create_private(path,content):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"w") as f:
        f.write(content);f.flush();os.fsync(f.fileno())

def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for part in iter(lambda:f.read(1024*1024),b""):h.update(part)
    return h.hexdigest()

def verify_bundle(root):
    expected={}
    require((root/MANIFEST).is_file(),"缺少镜像校验文件。")
    for line in (root/MANIFEST).read_text().splitlines():
        m=re.fullmatch(r"([a-f0-9]{64}) [ *]([A-Za-z0-9_.-]+)",line)
        require(m and m[2] not in expected,"校验文件格式异常。")
        expected[m[2]]=m[1]
    require(set(expected)==set(BUNDLE_FILES),"镜像校验文件列表错误。")
    for name,value in expected.items():
        require((root/name).is_file() and digest(root/name)==value,"文件校验失败: "+name)
    source=(root/"CONSOLE-SOURCE.txt").read_text().strip()
    image_id=(root/"CONSOLE-IMAGE-ID.txt").read_text().strip()
    require(re.fullmatch(r"[a-f0-9]{40}",source) and re.fullmatch(r"sha256:[a-f0-9]{64}",image_id),
            "镜像来源或 ID 格式错误。")
    return source,image_id

def domain_host(domain):
    label=r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    require(re.fullmatch(label+r"(?:\."+label+r")+",domain) and len(domain)<=245,
            "请输入基础域名, 例如 suite.example。")
    require(not domain.startswith("console."),"请输入基础域名, 不含 console. 前缀。")
    return "console."+domain

def available_port(port):
    with socket.socket() as s:
        try:s.bind(("127.0.0.1",port))
        except OSError:raise InstallError("内部端口已被占用: "+str(port)) from None

def validate_cert(cert,key,host):
    for p in (cert,key):
        require(re.fullmatch(r"/[A-Za-z0-9_./-]+",str(p)) and p.is_file(),
                "证书或私钥路径错误。")
    result=run(["openssl","x509","-in",str(cert),"-noout","-checkhost",host])
    require("does match certificate" in result.stdout,"HTTPS 证书未覆盖 Console 域名。")
    expires=run(["openssl","x509","-in",str(cert),"-noout","-checkend","86400"],allow=True)
    require(expires.returncode==0,"HTTPS 证书已过期或剩余有效期不足 24 小时, 请先续期。")
    pub=run(["openssl","x509","-in",str(cert),"-pubkey","-noout"]).stdout
    private_pub=run(["openssl","pkey","-in",str(key),"-pubout"],data="").stdout
    require(pub.strip()==private_pub.strip(),"证书与私钥不匹配。")

def preflight(root,domain,cert,key,nginx_file):
    require(os.geteuid()==0,"请在 Debian 服务器使用 sudo python3 deploy-console.py。")
    require(sys.platform=="linux" and os.uname().machine=="x86_64","目前支持 Linux x86-64。")
    for exe in ("docker","nginx","systemctl","openssl"):
        require(shutil.which(exe),"缺少依赖: "+exe+"。请先安装并启动所需服务。")
    for path in ("compose.yaml","Dockerfile","console.py","oidc_provider.py","input_guard.py","deploy/render_nginx.py"):
        require((root/path).is_file(),"缺少部署文件: "+path)
    for p in (root/".env",root/"deploy/services.local.json",nginx_file):
        require(not os.path.lexists(p),"检测到已有配置, 不覆盖: "+str(p))
    require(nginx_file.parent.is_dir() and nginx_file.suffix==".conf","Nginx 配置目录不存在或文件名不正确。")
    run(["docker","info"])
    run(["docker","compose","version"])
    run(["systemctl","is-active","nginx"])
    available_port(8090)
    host=domain_host(domain)
    validate_cert(cert,key,host)
    result=run(["nginx","-T"])
    require("conflicting server name" not in result.stderr,"现有 Nginx 存在域名冲突。")
    require(not re.search(r"(?<![A-Za-z0-9_.-])"+re.escape(host)+r"(?![A-Za-z0-9_.-])",result.stdout),
            "Nginx 已包含该 Console 域名, 请勿重复部署。")
    require("$skyski_connection_upgrade" not in result.stdout and "$skyski_app_cookie" not in result.stdout,
            "Nginx 已有 Skyski 代理配置, 不自动覆盖。")
    # A fresh installation must have no old Compose resources using the service.
    ids=run(["docker","ps","-aq","--filter","label=com.docker.compose.service=console"]).stdout.strip()
    require(not ids,"检测到现有 Console 容器, 此脚本只支持首次部署。")
    return host

def wait_until(fn,message,seconds=75):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        try:
            if fn():return
        except (OSError,ValueError,InstallError):pass
        time.sleep(1)
    raise InstallError(message)

class Api:
    def __init__(self,origin,ca=None):
        self.origin=origin
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),
            urllib.request.HTTPSHandler(context=ssl.create_default_context(cafile=ca)),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    def request(self,path,body=None):
        req=urllib.request.Request(self.origin+path,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type":"application/json","Origin":self.origin,"X-Skyski-Request":"1"})
        try:
            with self.opener.open(req,timeout=15) as r:return json.load(r)
        except urllib.error.HTTPError as e:
            raise InstallError("Console 请求失败: "+path+" (HTTP "+str(e.code)+")") from None
    def ready(self):
        with self.opener.open(self.origin+"/",timeout=10) as r:
            return r.status==200 and b"html" in r.read().lower()

def show_enrollment(record,path):
    print("\n请在身份验证器中手动添加以下账户 (TOTP / SHA1 / 6 位 / 30 秒):")
    print("账户: "+record["name"])
    print("身份验证器密钥: "+record["secret"])
    print("一次性恢复码:")
    for code in record["codes"]:print(code)
    print("仅本人保存, 不截图或分享。私密本地恢复文件: "+str(path))

def load_or_build(root,bundle):
    if bundle:
        source,image_id=verify_bundle(bundle)
        current=run(["docker","image","inspect","--format","{{.Id}}",IMAGE],allow=True)
        require(current.returncode!=0 or current.stdout.strip()==image_id,"同名 Console 镜像不同, 不覆盖。")
        run(["docker","load","-i",str(bundle/ARCHIVE)],timeout=900)
        actual=run(["docker","image","inspect","--format","{{.Id}}",IMAGE]).stdout.strip()
        require(actual==image_id,"导入镜像标识不匹配。")
        revision=run(["docker","image","inspect","--format",'{{index .Config.Labels "org.opencontainers.image.revision"}}',IMAGE]).stdout.strip()
        require(revision==source,"镜像源码标识不匹配。")
    else:
        require(run(["docker","image","inspect",IMAGE],allow=True).returncode!=0,
                "检测到同名镜像; 请使用经过校验的离线发行包, 不自动覆盖。")
        compose(root,"build",timeout=1200)

def deploy(args,root=ROOT):
    root=Path(root).resolve()
    domain=(args.domain or input("基础域名 [suite.example]: ").strip() or "suite.example")
    host=domain_host(domain)
    cert=Path(args.cert or input("HTTPS 证书路径 [/etc/letsencrypt/live/"+domain+"/fullchain.pem]: ").strip()
              or "/etc/letsencrypt/live/"+domain+"/fullchain.pem").absolute()
    key=Path(args.cert_key or input("HTTPS 私钥路径 [/etc/letsencrypt/live/"+domain+"/privkey.pem]: ").strip()
             or "/etc/letsencrypt/live/"+domain+"/privkey.pem").absolute()
    nginx_file=Path(args.nginx_config).absolute()
    preflight(root,domain,cert,key,nginx_file)
    ca=str(Path(args.ca_cert).resolve()) if args.ca_cert else None
    if ca:ssl.create_default_context(cafile=ca)
    print("请确认 "+host+" 的 DNS 已指向本机, HTTPS 已准备好。")
    require(input("确认全新部署且已备份现有服务? 输入 YES: ").strip()=="YES","已取消。")
    name=input("Console 唯一管理员用户名 [admin]: ").strip() or "admin"
    require(re.fullmatch(r"[A-Za-z0-9_.-]{2,40}",name),"管理员用户名必须为 2-40 位 ASCII 字符。")
    password=getpass.getpass("设置管理员密码 (至少 12 位): ")
    require(12<=len(password)<=256 and password==getpass.getpass("再次输入密码: "),
            "密码长度不合适或两次输入不同。")
    bundle=Path(args.bundle).resolve() if args.bundle else (root if (root/ARCHIVE).exists() else None)
    if bundle:verify_bundle(bundle)
    proxy=secrets.token_hex(32)
    envfile=root/".env"
    servicefile=root/"deploy/services.local.json"
    created_env=created_services=created_nginx=started=volume_ready=False
    recovery_path=None
    try:
        create_private(envfile,"CONSOLE_DOMAIN="+domain+"\nCONSOLE_PROXY_KEY="+proxy+"\nCONSOLE_DATA_DIR=/data\n")
        created_env=True
        config=json.loads(compose(root,"config","--format","json").stdout)
        volume=config["volumes"]["console-data"]["name"]
        require(run(["docker","volume","inspect",volume],allow=True).returncode!=0,
                "已有 Console 数据卷, 拒绝初始化或覆盖。")
        require(not compose(root,"ps","-aq").stdout.strip(),"已有同一 Compose 项目, 拒绝覆盖。")
        load_or_build(root,bundle)
        create_private(servicefile,"{}\n");created_services=True
        # Use the native Store provision method in the same non-root image.
        code="""import json,sys,os
from console import from_env
p=json.load(sys.stdin)
s=from_env()
assert os.getuid()!=0
with s.db() as c:
    if c.execute('SELECT COUNT(*) FROM users').fetchone()[0]:raise RuntimeError('Existing users')
secret,codes=s.provision(p['name'],p['password'],'admin')
print(json.dumps({'name':p['name'],'secret':secret,'codes':codes}))
"""
        volume_ready=True
        fixture=compose(root,"run","--rm","-T","--no-deps","--pull","never","console","python","-c",code,
                        data=json.dumps(dict(name=name,password=password)),timeout=180)
        enrollment=json.loads(fixture.stdout)
        # Keep recovery material out of the repository and container environment.
        recovery_dir=Path(tempfile.mkdtemp(prefix="skyski-console-enrollment-",dir="/root"))
        recovery_path=recovery_dir/"recovery.json"
        create_private(recovery_path,json.dumps(enrollment,indent=2)+"\n")
        started=True
        compose(root,"up","-d","--no-build","--pull","never")
        generator="""import json,sys,os
p=json.load(sys.stdin)
ns={'__name__':'skyski_render','__file__':'/app/deploy/render_nginx.py'}
exec(compile(p['source'],ns['__file__'],'exec'),ns)
print(ns['render'](os.environ['CONSOLE_DOMAIN'],os.environ['CONSOLE_PROXY_KEY'],p['cert'],p['key'],{}),end='')
"""
        candidate=compose(root,"exec","-T","console","python","-c",generator,
            data=json.dumps(dict(source=(root/"deploy/render_nginx.py").read_text(),cert=str(cert),key=str(key)))).stdout
        create_private(nginx_file,candidate);created_nginx=True
        tested=run(["nginx","-t"])
        require("conflicting server name" not in tested.stderr,"Nginx 域名冲突。")
        loaded=run(["nginx","-T"])
        require("# configuration file "+str(nginx_file)+":" in loaded.stdout,"Nginx 未包含新配置文件。")
        run(["systemctl","reload","nginx"])
        api=Api("https://"+host,ca)
        wait_until(api.ready,"Console HTTPS 页面未就绪; 检查 DNS、证书及 Nginx。")
        # A direct request without the proxy must fail, even on loopback.
        try:
            urllib.request.build_opener(urllib.request.ProxyHandler({})).open("http://127.0.0.1:8090/",timeout=5)
        except urllib.error.HTTPError as e:
            require(e.code==403,"直接访问内部端口未正确拒绝。");e.close()
        else:raise InstallError("直接访问内部端口未被拒绝。")
        show_enrollment(enrollment,recovery_path)
        login=api.request("/api/login",dict(name=name,password=password));del password
        require(login.get("requires_totp") is True,"管理员登录未要求二步验证。")
        code=getpass.getpass("请在身份验证器输入当前 6 位动态验证码, 完成安装验收: ")
        require(re.fullmatch(r"\d{6}",code),"请输入 6 位动态验证码。")
        api.request("/api/verify",dict(code=code,remember=False))
        principal=api.request("/api/me")
        require(principal.get("name")==name and principal.get("role")=="admin","管理员登录验证失败。")
        api.request("/api/logout",{})
        print("PASS Console 实际 HTTPS、强制二步验证及管理员登录。")
        print("部署完成: https://"+host)
        print("Console 项目目录: "+str(root)+" (MCSManager 安装器需要填写此目录)")
        print("请妥善保存恢复资料, 确认已安全备份后再清理本地恢复文件。")
        return recovery_path
    except BaseException:
        print("部署未完成, 尝试恢复本次新建的配置。",file=sys.stderr)
        errors=[]
        def rollback(label,fn):
            try:fn()
            except BaseException:errors.append(label)
        if created_nginx:
            rollback("Nginx",lambda:(nginx_file.unlink(),run(["nginx","-t"]),run(["systemctl","reload","nginx"])))
        if started:
            rollback("Console 容器",lambda:compose(root,"down"))
        # A successfully created database must retain matching encryption/proxy material.
        if volume_ready:
            print("保留新数据卷、.env 及恢复资料以便人工检查, 不自动删除。",file=sys.stderr)
            if recovery_path:print("恢复资料: "+str(recovery_path),file=sys.stderr)
        else:
            if created_env:rollback(".env",lambda:envfile.unlink())
            if created_services:rollback("服务文件",lambda:servicefile.unlink())
        if errors:print("需人工处理: "+", ".join(errors),file=sys.stderr)
        raise

def main():
    p=argparse.ArgumentParser(description="Skyski Console 交互式 Docker 一键部署")
    p.add_argument("--domain",help="基础域名, 如 suite.example")
    p.add_argument("--cert",help="已有 HTTPS 证书 PEM 路径")
    p.add_argument("--cert-key",help="已有 HTTPS 证书私钥路径")
    p.add_argument("--nginx-config",default="/etc/nginx/conf.d/skyski-console.conf")
    p.add_argument("--bundle",help="已校验的离线镜像包所在目录; 默认查找项目根目录")
    p.add_argument("--ca-cert",help="私有 PKI 的可信 CA PEM; 不关闭 TLS 校验")
    try:deploy(p.parse_args())
    except (InstallError,OSError,ValueError,KeyError,subprocess.SubprocessError,KeyboardInterrupt) as e:
        print("部署停止: "+(str(e) if isinstance(e,InstallError) else type(e).__name__),file=sys.stderr)
        return 1
    return 0
if __name__=="__main__":sys.exit(main())
