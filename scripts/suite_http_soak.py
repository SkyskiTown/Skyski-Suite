"""Bounded local-only HTTP concurrency and soak test of one actual Suite service.

All data and credentials are synthetic; never accepts a target URL. Runs a real
server on an ephemeral loopback port, with no configured provider transports.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import socket
import sqlite3
import statistics
import sys
import tempfile
import threading
import time

import httpx

ROOT = Path(__file__).resolve().parents[1]
PW = "synthetic-soak-password-12345"
PROXY = "synthetic-soak-proxy-key-01234567890123456789"


@contextmanager
def asgi_server(app):
    import uvicorn
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False,
                                           timeout_graceful_shutdown=10))
    thread = threading.Thread(target=server.run,kwargs={"sockets":[listener]},daemon=True)
    thread.start()
    try:
        deadline=time.monotonic()+20
        while not server.started:
            if not thread.is_alive() or time.monotonic()>deadline:
                raise RuntimeError("Isolated ASGI application did not start")
            time.sleep(.05)
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit=True
        thread.join(25)
        listener.close()
        assert not thread.is_alive(), "Isolated server failed to shut down"


def client(url,headers=None):
    return httpx.Client(base_url=url,headers=headers,timeout=15,trust_env=False,
                        follow_redirects=False)


@contextmanager
def target(component,tmp):
    sys.path.insert(0,str(ROOT/"apps"/component))
    if component=="console":
        from console import Store,create_app,CHALLENGE,CENTRAL
        store=Store(tmp,"suite.example",PROXY)
        _,codes=store.provision("soak-member",PW)
        headers={"Host":"console.suite.example","Origin":"https://console.suite.example",
                 "X-Skyski-Proxy-Key":PROXY,"X-Skyski-Client":"192.0.2.10","X-Skyski-Request":"1"}
        with asgi_server(create_app(store)) as url:
            with client(url,headers) as c:
                r=c.post("/api/login",json={"name":"soak-member","password":PW})
                assert r.status_code==200,r.status_code
                r=c.post("/api/verify",json={"code":codes[0]},headers={"Cookie":CHALLENGE+"="+r.cookies.get(CHALLENGE)})
                assert r.status_code==200,r.status_code
                sid=r.cookies.get(CENTRAL)
            auth={"Cookie":CENTRAL+"="+sid}
            def call(c,i):
                if i%3==0:
                    r=c.get("/api/me",headers={"Cookie":""});assert r.status_code==401
                elif i%3==1:
                    r=c.get("/api/admin/catalog",headers=auth);assert r.status_code==403
                else:
                    r=c.get("/api/me",headers=auth);assert r.status_code==200 and r.json()["name"]=="soak-member"
            yield url,headers,call,tmp/"console.db"
    elif component=="email":
        # Isolate all state and disable optional transports before importing app.
        os.environ.update(DATA_DIR=str(tmp),PUBLIC_URL="http://localhost:8080",
                          INBOX_MFA_MODE="local",AI_MODE="off",WEB_PUSH_ENABLED="false",
                          BRIDGE_IM_ENABLED="false",GMAIL_CLIENT_ID="",GMAIL_CLIENT_SECRET="",
                          OUTLOOK_CLIENT_ID="",OUTLOOK_CLIENT_SECRET="")
        import app as email
        email.init()
        with email.db() as db:email.add_user(db,"soak-member",PW,"agent")
        headers={"X-Inbox-Request":"1"}
        with asgi_server(email.app) as url:
            with client(url,headers) as c:
                r=c.post("/api/login",json={"name":"soak-member","password":PW})
                assert r.status_code==200 and r.json()["ok"] is True
                sid=r.cookies.get("sid")
            auth={"Cookie":"sid="+sid}
            def call(c,i):
                if i%3==0:
                    r=c.get("/api/me",headers={"Cookie":""});assert r.status_code==401
                elif i%3==1:
                    r=c.get("/api/admin/users",headers=auth);assert r.status_code==403
                else:
                    r=c.get("/api/me",headers=auth);assert r.status_code==200 and r.json()["name"]=="soak-member"
            yield url,headers,call,tmp/"inbox.db"
    else:
        from bridge_api import API,server
        from bridge_core import Bridge,Endpoint
        bridge=Bridge(tmp/"bridge.db")
        ep=Endpoint("escargot","synthetic@example.invalid")
        bridge.register(ep,"test-room",True)
        bridge.grant("email:1",ep,True)
        gateway="b"*48
        httpd=server(API(bridge,"a"*48,gateway),0)
        thread=threading.Thread(target=httpd.serve_forever,daemon=True)
        thread.start()
        try:
            def call(c,i):
                if i%3==0:
                    r=c.post("/v1/im/contacts",json={"actor":"email:1"},headers={"Authorization":"Bearer wrong"})
                    assert r.status_code==401
                elif i%3==1:
                    r=c.post("/v1/im/history",json={"actor":"email:2","platform":ep.platform,"address":ep.address})
                    assert r.status_code==403
                else:
                    r=c.post("/v1/im/contacts",json={"actor":"email:1"})
                    assert r.status_code==200 and r.json()["contacts"]==[{"platform":ep.platform,"address":ep.address}]
            yield f"http://127.0.0.1:{httpd.server_port}",{"Authorization":"Bearer "+gateway},call,tmp/"bridge.db"
        finally:
            httpd.shutdown()
            thread.join(10)
            httpd.server_close()
            assert not thread.is_alive()


def exercise(url,headers,call,seconds):
    stop=threading.Event()
    def worker(index,n=None,deadline=None,pause=0):
        timings=[]
        try:
            with client(url,headers) as c:
                i=0
                while not stop.is_set() and (i<n if n is not None else time.monotonic()<deadline):
                    before=time.monotonic()
                    call(c,index+i)
                    timings.append(time.monotonic()-before)
                    i+=1
                    if pause:stop.wait(pause)
            return timings
        except BaseException:
            stop.set()
            raise

    def summarize(label,results,started):
        assert results and all(t>=0 for t in results)
        ordered=sorted(results)
        p95=ordered[max(0,int(len(ordered)*.95+.999)-1)]
        print(json.dumps({"phase":label,"requests":len(results),"elapsed_s":round(time.monotonic()-started,2),
                          "p50_ms":round(statistics.median(results)*1000,2),"p95_ms":round(p95*1000,2),
                          "max_ms":round(max(results)*1000,2),"unexpected_responses":0}),flush=True)
    started=time.monotonic()
    with ThreadPoolExecutor(max_workers=32) as pool:
        results=[x for row in pool.map(lambda i:worker(i,n=16),range(32)) for x in row]
    assert len(results)==512, len(results)
    summarize("32-worker burst",results,started)
    started=time.monotonic()
    deadline=started+seconds
    with ThreadPoolExecutor(max_workers=8) as pool:
        results=[x for row in pool.map(lambda i:worker(i,deadline=deadline,pause=.1),range(8)) for x in row]
    assert time.monotonic()-started>=seconds and len(results)>=8
    summarize("8-worker soak",results,started)


def main():
    p=argparse.ArgumentParser()
    p.add_argument("component",choices=("console","email","bridge"))
    p.add_argument("--seconds",type=int,default=180)
    args=p.parse_args()
    if not 5<=args.seconds<=600:p.error("duration must be 5–600 seconds")
    with tempfile.TemporaryDirectory(prefix="suite-loopback-soak-") as tmp:
        with target(args.component,Path(tmp)) as (url,headers,call,db):
            exercise(url,headers,call,args.seconds)
            with sqlite3.connect(db) as conn:
                assert conn.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
        print(f"PASS {args.component}: database integrity and server shutdown",flush=True)


if __name__=="__main__":
    main()
