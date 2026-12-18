import pytest
from fastapi import HTTPException
import instant_messaging as im

def test_configuration_default_and_distinct_keys(monkeypatch):
    monkeypatch.setenv("BRIDGE_IM_ENABLED","false")
    with pytest.raises(HTTPException) as e:
        im.configuration()
    assert e.value.status_code==404
    monkeypatch.setenv("BRIDGE_IM_ENABLED","true")
    monkeypatch.setenv("BRIDGE_IM_GATEWAY_KEY","x"*48)
    monkeypatch.setenv("BRIDGE_IM_ADMIN_KEY","x"*48)
    with pytest.raises(HTTPException) as e:
        im.configuration()
    assert e.value.status_code==503
    monkeypatch.setenv("BRIDGE_IM_ADMIN_KEY","a"*48)
    monkeypatch.setenv("BRIDGE_IM_PORT","8765")
    assert im.configuration()==("http://127.0.0.1:8765","x"*48)

def test_transport_does_not_follow_redirect_or_retry(monkeypatch):
    monkeypatch.setattr(im,"configuration",lambda owner=False:("http://127.0.0.1:8765","x"*48))
    calls=[]
    class Fake:
        trust_env=True
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def post(self,url,**kw):
            calls.append((url,kw,self.trust_env))
            return Response()
    class Response:
        status_code=302
        def __enter__(self):return self
        def __exit__(self,*args):pass
    monkeypatch.setattr(im.requests,"Session",Fake)
    with pytest.raises(HTTPException) as e:
        im.call("/v1/im/send",{"body":"test"})
    assert e.value.status_code==503
    assert len(calls)==1
    assert calls[0][1]["allow_redirects"] is False
    assert calls[0][2] is False

def test_selfhost_contract():
    from pydantic import ValidationError
    assert im.Send(platform="selfhost",address="peer@example.invalid",body="hello").model_dump()["platform"]=="selfhost"
    assert im.Grant(platform="selfhost",address="peer@example.invalid",user_id=1,allowed=True,expected_revision=0).platform=="selfhost"
    with pytest.raises(ValidationError):
        im.Contact(platform="unknown",address="peer@example.invalid")
