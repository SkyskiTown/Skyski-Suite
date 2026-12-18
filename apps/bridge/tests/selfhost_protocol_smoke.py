"""Single-session loopback protocol fixture, NOT a deployable MSN server.

Uses real TCP, SSL certificate verification, and production Bridge worker.
Only reserved DNS names are redirected to loopback ephemeral test ports.
"""
import contextlib
import http.server
import json
import socket
import ssl
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from bridge_core import Bridge, Endpoint
from bridge_runtime import make_msn
from delivery import Delivery
from msnp_wire import encode, read_text, text_payload
from msnp_transport import WireConnection
from runtime_config import load
from test_selfhost_config import DOMAIN, ACCOUNT, PEER, ENV, profile

TICKET = "t=fixture-ticket"
CHALLENGE = "lc=1033,id=507,rn=fixtureNonce,tpf=0123456789abcdef"
BODY = "私有服务器消息"
REPLY = "fixture response"

def expect(conn, cmd, args):
    frame = conn.receive()
    assert (frame.command,frame.args)==(cmd,tuple(args)), (cmd,frame.command,frame.args)
    return frame

def listener():
    s = socket.socket(socket.AF_INET,socket.SOCK_STREAM)
    s.bind(("127.0.0.1",0))
    s.listen(1)
    s.settimeout(15)
    return s

def ns_session(sock, version, sb_port):
    peer,_=sock.accept()
    with WireConnection(peer,timeout=10) as c:
        expect(c,"VER",("1",version,"CVR0"))
        c.send(encode("VER",1,version))
        frame=c.receive()
        assert frame.command=="CVR" and frame.args[0]=="2" and frame.args[-1]==ACCOUNT
        c.send(encode("CVR",2,"1","1","1","https://fixture.invalid","https://fixture.invalid"))
        expect(c,"USR",("3","TWN","I",ACCOUNT))
        c.send(encode("USR",3,"TWN","S",CHALLENGE))
        expect(c,"USR",("4","TWN","S",TICKET))
        c.send(encode("USR",4,"OK",ACCOUNT,"Bot"))
        expect(c,"SYN",("5","0"))
        c.send(encode("SYN",5,1,1,0)+encode("LST",PEER,"Peer",3))
        expect(c,"CHG",("6","NLN","0"))
        c.send(encode("CHG",6,"NLN",0)+encode("ILN",6,"NLN",PEER,"Peer",0))
        expect(c,"XFR",("7","SB"))
        c.send(encode("XFR",7,"SB","sb."+DOMAIN+":"+str(sb_port),"CKI","session-fixture"))

def sb_session(sock):
    peer,_=sock.accept()
    with WireConnection(peer,timeout=10) as c:
        expect(c,"USR",("1",ACCOUNT,"session-fixture"))
        c.send(encode("USR",1,"OK",ACCOUNT,"Bot"))
        expect(c,"CAL",("2",PEER))
        c.send(encode("CAL",2,"RINGING",123)+encode("JOI",PEER,"Peer"))
        frame=c.receive()
        assert frame.command=="MSG" and frame.args[:2]==("3","A")
        assert read_text(frame)==BODY
        c.send(encode("ACK",3)+encode("MSG",PEER,"Peer",payload=text_payload(REPLY)))

def smoke(root, version):
    root.mkdir()
    cert,key=root/"cert.pem",root/"key.pem"
    subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes",
        "-days","1","-subj","/CN=login."+DOMAIN,"-addext","subjectAltName=DNS:login."+DOMAIN,
        "-keyout",str(key),"-out",str(cert)],check=True,capture_output=True)
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(cert,key)
    trusted=ssl.create_default_context(cafile=str(cert))
    auth_requests=[]
    class Auth(http.server.BaseHTTPRequestHandler):
        def log_message(self,*args): pass
        def do_GET(self):
            auth_requests.append((self.path,self.headers.get("Authorization")))
            self.send_response(200)
            self.send_header("Authentication-Info","Passport1.4 da-status=success,from-PP='"+TICKET+"'")
            self.end_headers()
    with contextlib.ExitStack() as stack:
        ns=stack.enter_context(listener())
        sb=stack.enter_context(listener())
        auth=stack.enter_context(http.server.HTTPServer(("127.0.0.1",0),Auth))
        auth.socket=tls.wrap_socket(auth.socket,server_side=True)
        auth.timeout=12
        resolver=socket.getaddrinfo
        ns_port,sb_port=(1863,1863) if version=="MSNP8" else (1864,1865)
        mapping={("ns."+DOMAIN,ns_port):ns.getsockname()[1],
                 ("sb."+DOMAIN,sb_port):sb.getsockname()[1],
                 ("login."+DOMAIN,443):auth.server_port}
        def local_resolve(host,port,*args,**kwargs):
            if (host,port) not in mapping:
                raise AssertionError("Unexpected external DNS attempt")
            return resolver("127.0.0.1",mapping[(host,port)],*args,**kwargs)
        # Trust only the ephemeral test certificate; hostname checking remains on.
        stack.enter_context(patch("socket.getaddrinfo",side_effect=local_resolve))
        stack.enter_context(patch("passport_twn.ssl.create_default_context",return_value=trusted))
        pool=stack.enter_context(ThreadPoolExecutor(max_workers=3))
        futures=[pool.submit(auth.handle_request),pool.submit(ns_session,ns,version,sb_port),pool.submit(sb_session,sb)]
        cfg=root/"config.json"
        cfg.write_text(json.dumps({"selfhost":dict(profile(),version=version,notification_ports=[ns_port],
            notification_address="ns."+DOMAIN+":"+str(ns_port),switchboard_ports=[sb_port])}),encoding="utf-8")
        p=load(cfg,ENV).msn[0]
        bridge=Bridge(root/"bridge.db")
        target=Endpoint("selfhost",PEER)
        bridge.register(target,"fixture",True)
        bridge.grant("email:1",target,True)
        job=bridge.send_as("email:1",target,BODY)
        worker=make_msn(bridge,Delivery(bridge),p)
        try:
            worker.start()
            for _ in range(4): worker.on_notification(worker.ns.receive())
            assert worker.roster.state=="online"
            worker.pump_outbound()
            worker.on_notification(worker.ns.receive())
            conn,_=worker.sessions[PEER]
            for _ in range(3): worker.on_session(PEER,conn.receive())
            worker.pump_outbound()
            for _ in range(2): worker.on_session(PEER,conn.receive())
            with bridge.transaction() as db:
                assert db.execute("SELECT status FROM outbox WHERE id=?",(job,)).fetchone()[0]=="sent"
                assert db.execute("SELECT body FROM inbox WHERE platform='selfhost'").fetchone()[0]==REPLY
            for f in futures: f.result(timeout=15)
            assert len(auth_requests)==1
            path,header=auth_requests[0]
            assert path=="/login2.srf" and header.startswith("Passport1.4 ")
            assert "sign-in=bot%40example.invalid" in header and "pwd=fixture-password" in header
        finally:
            worker.close()

if __name__=="__main__":
    with tempfile.TemporaryDirectory() as tmp:
        for version in ("MSNP8","MSNP9"):
            smoke(Path(tmp)/version,version)
            print(version+": verified HTTPS ticket, actual TCP login, roster, send ACK and inbound message")
