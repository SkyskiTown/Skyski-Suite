import os,tempfile,sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
TMP=tempfile.TemporaryDirectory();os.environ['DATA_DIR']=TMP.name
import app as a
from mailcore import parse,compose
from fastapi.testclient import TestClient
from email.message import EmailMessage
from email.utils import formatdate
import pytest

def raw(mid='<m1@sample.org>',body='hello',att=None,stamp=1700000000,sender='source@example.org'):
    m=EmailMessage();m['From']=sender;m['To']='target@example.org';m['Subject']='Test';m['Date']=formatdate(stamp);m['Message-ID']=mid;m.set_content(body)
    if att is not None:m.add_attachment(att,maintype='application',subtype='octet-stream',filename='data.bin')
    return m.as_bytes()
H={'X-Inbox-Request':'1'}
@pytest.fixture(scope='module')
def clients():
    a.init()
    with a.db() as c:
        for name,role in [('admin','admin'),('alice','agent'),('bob','agent')]:a.add_user(c,name,'pass-test-12345',role)
    with TestClient(a.app) as x:
        y=TestClient(a.app);z=TestClient(a.app)
        for cli,name in [(x,'admin'),(y,'alice'),(z,'bob')]:assert cli.post('/api/login',json={'name':name,'password':'pass-test-12345'},headers=H).status_code==200
        yield x,y,z

def test_parse_and_compose():
    p=parse(raw(att=b'one'));assert p['sender']=='source@example.org' and p['attachments'][0][2]==b'one'
    out,mid=compose('a@example.org','b@example.org','Re: Test','reply',p);assert b'In-Reply-To: <m1@sample.org>' in out and mid

def test_dedup():
    a.init()
    first=a.ingest('gmail','g1',raw());assert a.ingest('gmail','g1',raw())==first
    assert a.ingest('outlook','o1',raw())==first
    assert a.ingest('outlook','o2',raw(body='changed'))!=first
    second=a.ingest('gmail','g2',raw(mid='<m2@sample.org>',body='another',att=b'A'))
    assert a.ingest('outlook','o3',raw(mid='<m3@sample.org>',body='another',att=b'A',stamp=1700000010))==second
    assert a.ingest('outlook','o4',raw(mid='<m4@sample.org>',body='another',att=b'B'))!=second
    assert a.ingest('outlook','o5',raw(mid='<m5@sample.org>',body='another',att=b'A',stamp=1700010000))!=second
    assert a.ingest('gmail','g3',raw(mid='<m6@sample.org>',body='another',att=b'A'))!=second

def test_auth_audit_and_claim(clients):
    admin,alice,bob=clients;mid=a.ingest('gmail','gclaim',raw(mid='<claim@sample.org>',body='claim'))
    assert TestClient(a.app).get('/api/messages').status_code==401
    assert alice.post(f'/api/messages/{mid}/seen',json={}).status_code==403
    assert alice.post(f'/api/messages/{mid}/seen',json={},headers=H).status_code==200
    assert next(m for m in alice.get('/api/messages').json() if m['id']==mid)['seen']==1
    assert next(m for m in bob.get('/api/messages').json() if m['id']==mid)['seen']==0
    assert alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H).status_code==200
    assert bob.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H).status_code==409
    assert bob.post(f'/api/messages/{mid}/action',json={'action':'assign','target':2},headers=H).status_code==403
    assert bob.get('/api/audit').status_code==403
    assert any(r['actor']=='alice' and r['action']=='claim' for r in admin.get('/api/audit').json())

def test_send_idempotent_and_default(clients,monkeypatch):
    admin,alice,bob=clients;calls=[];monkeypatch.setenv('REQUIRE_REVIEW','false')
    class Fake:
        def send(self,raw):calls.append(raw)
    monkeypatch.setattr(a,'client',lambda p:(Fake(),p+'@example.org'))
    mid=a.ingest('gmail','gsend',raw(mid='<send@sample.org>',body='send'))
    alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H)
    payload={'request_id':'unique-request-000001','message_id':mid,'recipient':'source@example.org','subject':'Re: Test','body':'reply'}
    assert bob.post('/api/send',json=payload,headers=H).status_code==409
    r=alice.post('/api/send',json=payload,headers=H);assert r.status_code==200 and r.json()['status']=='accepted'
    assert alice.post('/api/send',json=payload,headers=H).json()['id']==r.json()['id'] and len(calls)==1
    assert b'From: gmail@example.org' in calls[0]
    assert alice.post('/api/send',json={**payload,'request_id':'unique-request-000002','provider':'outlook'},headers=H).status_code==409
    assert alice.post('/api/send',json={**payload,'request_id':'unique-request-000003','provider':'outlook','message_id':None},headers=H).json()['status']=='accepted'
    assert b'From: outlook@example.org' in calls[-1]

def test_unknown_no_auto_retry(clients,monkeypatch):
    admin,alice,bob=clients;calls=[];monkeypatch.setenv('REQUIRE_REVIEW','false')
    class Bad:
        def send(self,raw):calls.append(1);raise TimeoutError()
    monkeypatch.setattr(a,'client',lambda p:(Bad(),p+'@example.org'))
    mid=a.ingest('outlook','ounknown',raw(mid='<unknown@sample.org>',body='unknown'))
    alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H)
    payload={'request_id':'unique-request-000004','message_id':mid,'recipient':'source@example.org','subject':'Re: Test','body':'reply','provider':'outlook'}
    r=alice.post('/api/send',json=payload,headers=H).json();assert r['status']=='unknown'
    assert alice.post('/api/send',json=payload,headers=H).json()['status']=='unknown' and len(calls)==1
    assert alice.post('/api/send',json={**payload,'request_id':'unique-request-000005','provider':'gmail'},headers=H).status_code==409
    assert alice.post(f"/api/outgoing/{r['id']}/resolve",json={'result':'confirmed_not_sent'},headers=H).status_code==403
    assert admin.post(f"/api/outgoing/{r['id']}/resolve",json={'result':'confirmed_not_sent'},headers=H).status_code==200

def test_attachment(clients):
    _,alice,_=clients;mid=a.ingest('gmail','gattach',raw(mid='<attach@sample.org>',att=b'file'))
    assert alice.get(f'/api/messages/{mid}/attachment/0').content==b'file'
    assert alice.get(f'/api/messages/{mid}/attachment/1').status_code==404

def test_draft_workflow(clients,monkeypatch):
    admin,alice,bob=clients;calls=[]
    class Fake:
        def send(self,raw):calls.append(raw)
    monkeypatch.setattr(a,'client',lambda p:(Fake(),p+'@example.org'))
    monkeypatch.setenv('REQUIRE_REVIEW','true')
    mid=a.ingest('gmail','draft-review',raw(mid='<draft@sample.org>',body='draft review'))
    assert alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H).status_code==200
    content={'message_id':mid,'recipient':'source@example.org','subject':'Re: Test','body':'first draft','reply':True}
    assert bob.post('/api/drafts',json=content,headers=H).status_code==409
    did=alice.post('/api/drafts',json=content,headers=H).json()['id'];path=f'/api/drafts/{did}'
    def act(cli,action,revision=1,note=''):return cli.post(path+'/action',json={'action':action,'revision':revision,'note':note},headers=H)
    def edit(cli,revision,**changes):return cli.put(path,json={**content,**changes,'revision':revision},headers=H)
    def send(cli,revision):return cli.post(path+'/send',json={'revision':revision},headers=H)
    assert alice.post('/api/send',json={**content,'request_id':'bypass-review-123456'},headers=H).status_code==403
    assert send(alice,1).status_code==409
    assert act(alice,'submit').status_code==200
    assert edit(alice,1,body='blocked').status_code==409
    assert act(alice,'approve').status_code==403 and act(bob,'approve').status_code==403
    assert act(admin,'reject',note='').status_code==400
    assert act(admin,'reject',note='Please revise').status_code==200
    assert edit(alice,1,body='second draft').json()['revision']==2
    assert act(alice,'submit',2).status_code==200
    assert act(admin,'approve',1).status_code==409
    assert act(admin,'approve',2).status_code==200
    assert edit(alice,2,body='third draft',provider='outlook').json()['revision']==3
    assert send(alice,2).status_code==409 and send(alice,3).status_code==409
    assert act(alice,'submit',3).status_code==200 and act(admin,'approve',3).status_code==200
    assert send(bob,3).status_code==403
    # Forged send payload cannot alter an approved draft.
    assert alice.post('/api/send',json={**content,'provider':'outlook','body':'tampered','request_id':'tampered-1234567890','draft_id':did,'draft_revision':3},headers=H).status_code==409
    result=send(alice,3).json();assert result['status']=='accepted'
    assert send(alice,3).json()['id']==result['id'] and len(calls)==1
    assert b'From: outlook@example.org' in calls[0] and b'third draft' in calls[0]
    d=alice.get(path).json();assert [v['revision'] for v in d['versions']]==[3,2,1]
    assert any(e['actor']=='admin' and e['action']=='draft_approve' for e in d['events'])

def test_review_no_self_approval_and_reassign(clients):
    admin,alice,bob=clients
    d=admin.post('/api/drafts',json={'recipient':'x@example.org','subject':'Hi','body':'Hello'},headers=H).json()['id'];path=f'/api/drafts/{d}/action'
    assert admin.post(path,json={'action':'submit','revision':1},headers=H).status_code==200
    assert admin.post(path,json={'action':'approve','revision':1},headers=H).status_code==403
    mid=a.ingest('gmail','draft-reassign',raw(mid='<reassign@sample.org>',body='draft reassign'))
    alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H)
    did=alice.post('/api/drafts',json={'message_id':mid,'recipient':'x@example.org','body':'draft'},headers=H).json()['id'];path=f'/api/drafts/{did}/action'
    alice.post(path,json={'action':'submit','revision':1},headers=H)
    bobid=bob.get('/api/me').json()['id'];admin.post(f'/api/messages/{mid}/action',json={'action':'assign','target':bobid},headers=H)
    assert admin.post(path,json={'action':'approve','revision':1},headers=H).status_code==409
    assert bob.post(path,json={'action':'adopt','revision':1},headers=H).status_code==200
    d=bob.get(f'/api/drafts/{did}').json();assert d['owner']==bobid and d['state']=='editing' and d['revision']==2

def test_ai_auto_dedup_and_human_adoption(clients,monkeypatch):
    import workflow as w
    admin,alice,bob=clients;calls=[]
    monkeypatch.setenv('AI_MODE','auto');monkeypatch.setenv('AI_BASE_URL','http://127.0.0.1:11434/v1');monkeypatch.setenv('AI_MODEL','test-model')
    def fake(m):calls.append(m['id']);return {'category':'document','priority':'high','summary':'文件咨询','reply_needed':True,'draft':'Thank you. We will check.'}
    monkeypatch.setattr(w,'generate',fake)
    m=raw(mid='<ai-test@sample.org>',body='AI test unique');mid=a.ingest('outlook','ai1',m);assert a.ingest('gmail','ai2',m)==mid
    assert w.run_one(a) and calls==[mid] and not w.run_one(a)
    assert alice.get(f'/api/messages/{mid}/ai').json()['category']=='document'
    rows=alice.get(f'/api/drafts?message_id={mid}').json();assert len(rows)==1 and rows[0]['origin']=='ai' and rows[0]['owner'] is None and rows[0]['provider']=='gmail'
    did=rows[0]['id'];path=f'/api/drafts/{did}/action'
    assert alice.post(path,json={'action':'adopt','revision':1},headers=H).status_code==409
    alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H)
    assert alice.post(path,json={'action':'adopt','revision':1},headers=H).status_code==200
    assert alice.post(path,json={'action':'submit','revision':2},headers=H).status_code==200
    assert admin.post(path,json={'action':'approve','revision':2},headers=H).status_code==200
    assert any(x['actor']=='AI' and x['action']=='draft_create' for x in admin.get('/api/audit').json())
    with a.db() as c:assert not c.execute('SELECT 1 FROM outgoing WHERE message_id=?',(mid,)).fetchone()

def test_ai_manual_error_retry_and_existing_draft(clients,monkeypatch):
    import workflow as w
    admin,alice,bob=clients
    mid=a.ingest('gmail','ai-manual',raw(mid='<ai-manual@sample.org>',body='manual AI unique'))
    path=f'/api/messages/{mid}/ai';monkeypatch.setenv('AI_MODE','off');assert admin.post(path,json={},headers=H).status_code==409
    monkeypatch.setenv('AI_MODE','manual');monkeypatch.setenv('AI_BASE_URL','http://127.0.0.1:11434/v1');monkeypatch.setenv('AI_MODEL','test-model')
    assert bob.post(path,json={},headers=H).status_code==403
    assert alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H).status_code==200
    assert alice.post('/api/drafts',json={'message_id':mid,'body':'human draft'},headers=H).status_code==200
    assert alice.post(path,json={},headers=H).json()['state']=='queued'
    monkeypatch.setattr(w,'generate',lambda m:{'draft':'invalid'})
    assert w.run_one(a) and alice.get(path).json()['state']=='error'
    monkeypatch.setattr(w,'generate',lambda m:{'category':'other','priority':'normal','summary':'summary','reply_needed':True,'draft':'new text'})
    assert alice.post(path,json={},headers=H).json()['state']=='queued';assert w.run_one(a)
    rows=alice.get(f'/api/drafts?message_id={mid}').json();assert len(rows)==1 and rows[0]['body']=='human draft'

def test_ai_http_payload_and_validation(monkeypatch):
    import workflow as w
    monkeypatch.setenv('AI_MODE','manual');monkeypatch.setenv('AI_BASE_URL','https://api.openai.com/v1');monkeypatch.setenv('AI_MODEL','test-model');monkeypatch.setenv('AI_API_KEY','test-key')
    class FakeResponse:
        status_code=200
        def json(self):return {'choices':[{'message':{'content':'{"category":"other","priority":"normal","summary":"summary","reply_needed":false,"draft":""}'}}]}
    def post(url,**kw):
        assert url=='https://api.openai.com/v1/chat/completions' and kw['allow_redirects'] is False
        assert kw['headers']['Authorization']=='Bearer test-key' and kw['json']['store'] is False
        import json
        data=json.loads(kw['json']['messages'][1]['content']);assert len(data['body'])==16000 and data['truncated'] and 'attachments' not in data
        assert 'tools' not in kw['json'];return FakeResponse()
    monkeypatch.setattr(w.requests,'post',post)
    assert w.generate({'sender':'x@example.org','subject':'x','body':'x'*17000})['reply_needed'] is False

def test_draft_unknown_and_restart_schema(clients,monkeypatch):
    admin,alice,bob=clients;calls=[]
    class Bad:
        def send(self,raw):calls.append(raw);raise TimeoutError()
    monkeypatch.setattr(a,'client',lambda p:(Bad(),p+'@example.org'))
    did=alice.post('/api/drafts',json={'recipient':'x@example.org','subject':'Unknown','body':'Check status'},headers=H).json()['id'];path=f'/api/drafts/{did}'
    for cli,act in [(alice,'submit'),(admin,'approve')]:assert cli.post(path+'/action',json={'action':act,'revision':1},headers=H).status_code==200
    r=alice.post(path+'/send',json={'revision':1},headers=H).json();assert r['status']=='unknown'
    a.init(recover=True)
    assert alice.get(path).json()['send_status']=='unknown'
    assert alice.post(path+'/send',json={'revision':1},headers=H).json()['id']==r['id'] and len(calls)==1
    assert admin.post(f"/api/outgoing/{r['id']}/resolve",json={'result':'confirmed_not_sent'},headers=H).status_code==200
    assert alice.get(path).json()['send_status']=='failed_confirmed'

def test_old_schema_upgrade(tmp_path,monkeypatch):
    import sqlite3
    dbpath=tmp_path/'inbox.db';c=sqlite3.connect(dbpath)
    c.execute('CREATE TABLE users(id INTEGER PRIMARY KEY,name TEXT UNIQUE NOT NULL,password TEXT NOT NULL,role TEXT NOT NULL,active INTEGER DEFAULT 1)')
    c.execute("INSERT INTO users(name,password,role) VALUES('old-user','old-hash','admin')");c.commit();c.close()
    monkeypatch.setattr(a,'DATA',tmp_path);a.init();a.init()
    with a.db() as c:
        assert c.execute('SELECT name,password FROM users').fetchone()[:]==('old-user','old-hash')
        for t in ('drafts','draft_versions','ai_jobs','workflow_events'):assert c.execute(f'SELECT count(*) FROM {t}').fetchone()[0]==0

# v0.3.0: rules, custom taxonomy and idempotent autosave

def rule_payload(name,body,effects,**kw):
    return dict(name=name,conditions=[dict(field='body',op='contains',value=body)],effects=effects,**kw)

def test_rules_permissions_order_dedup_and_search(clients):
    admin,alice,bob=clients;aid=alice.get('/api/me').json()['id'];bid=bob.get('/api/me').json()['id']
    v=rule_payload('自动分配','v030-rule-marker',{'tag':'规则测试标签','assign_to':aid,'priority':'high'},order=1)
    assert alice.post('/api/rules',json=v,headers=H).status_code==403
    assert bob.get('/api/rules').status_code==403
    r=admin.post('/api/rules',json=v,headers=H);assert r.status_code==200,r.text
    v2=rule_payload('不可覆盖','v030-rule-marker',{'assign_to':bid,'priority':'low','tag':'第二标签'},order=2,stop=True)
    r2=admin.post('/api/rules',json=v2,headers=H).json()
    r3=admin.post('/api/rules',json=rule_payload('不应执行','v030-rule-marker',{'tag':'错误标签'},order=3),headers=H).json()
    m=raw(mid='<v030-rule@sample.org>',body='V030-RULE-MARKER');mid=a.ingest('outlook','v030-rule-o',m);assert a.ingest('gmail','v030-rule-g',m)==mid
    d=alice.get(f'/api/messages/{mid}').json();assert d['owner']==aid and d['rule_priority']=='high' and set(d['tags'])=={'规则测试标签','第二标签'}
    assert len([e for e in d['audit'] if e['action']=='rule_apply'])==2
    assert any(x['id']==mid for x in alice.get('/api/messages',params={'q':'规则测试标签'}).json())
    assert admin.put('/api/rules/'+str(r2['id']),json={**v2,'revision':1,'enabled':False},headers=H).status_code==200
    assert admin.put('/api/rules/'+str(r2['id']),json={**v2,'revision':1},headers=H).status_code==409
    assert admin.post('/api/rules/'+str(r3['id'])+'/delete',json={'revision':1},headers=H).status_code==200
    assert a.ingest('outlook','v030-rule-o',m)==mid
    with a.db() as c:assert c.execute('SELECT count(*) FROM rule_runs WHERE message_id=?',(mid,)).fetchone()[0]==2

def test_rules_archive_safe_and_validation(clients):
    admin,alice,bob=clients
    v=rule_payload('本地归档','v030-archive-marker',{'archive':True},order=1)
    assert admin.post('/api/rules',json=v,headers=H).status_code==200
    mid=a.ingest('gmail','v030-archive',raw(mid='<v030-archive@sample.org>',body='v030-archive-marker'))
    assert alice.get(f'/api/messages/{mid}').json()['status']=='archived'
    assert alice.get(f'/api/messages/{mid}').json()['sources'][0]['provider']=='gmail'
    bad={**v,'conditions':[{'field':'category','op':'equals','value':'other'}]}
    assert admin.post('/api/rules',json=bad,headers=H).status_code==400
    assert admin.post('/api/rules',json={**v,'effects':{'assign_to':999999}},headers=H).status_code==400
    assert admin.post('/api/rules',json={**v,'effects':{}},headers=H).status_code==400
    assert admin.post('/api/rules',json={**v,'effects':{'archive':True,'assign_to':alice.get('/api/me').json()['id']}},headers=H).status_code==400

def test_custom_ai_policy_and_post_rules(clients,monkeypatch):
    import workflow as w
    admin,alice,bob=clients;aid=alice.get('/api/me').json()['id']
    assert alice.get('/api/ai-policy').status_code==403
    old=admin.get('/api/ai-policy').json();custom={'key':'invoice','label':'发票','description':'发票及报销凭证'}
    v={'revision':old['revision'],'categories':old['categories']+[custom]}
    assert admin.put('/api/ai-policy',json={**v,'categories':[custom]},headers=H).status_code==400
    assert admin.put('/api/ai-policy',json=v,headers=H).status_code==200
    assert admin.put('/api/ai-policy',json=v,headers=H).status_code==409
    rule=dict(name='发票分类',phase='ai',conditions=[dict(field='category',op='equals',value='invoice')],effects={'tag':'财务','assign_to':aid})
    assert admin.post('/api/rules',json=rule,headers=H).status_code==200
    monkeypatch.setenv('AI_MODE','auto');monkeypatch.setenv('AI_BASE_URL','http://127.0.0.1:11434/v1');monkeypatch.setenv('AI_MODEL','test')
    def fake(m):
        assert custom in m['_categories'];return {'category':'invoice','priority':'normal','summary':'发票','reply_needed':True,'draft':'待确认'}
    monkeypatch.setattr(w,'generate',fake)
    m=raw(mid='<v030-ai@sample.org>',body='v030 ai invoice');mid=a.ingest('gmail','v030-ai-g',m);assert a.ingest('outlook','v030-ai-o',m)==mid
    assert w.run_one(a) and not w.run_one(a)
    d=alice.get(f'/api/messages/{mid}').json();assert d['owner']==aid and '财务' in d['tags']
    result=alice.get(f'/api/messages/{mid}/ai').json();assert result['category_label']=='发票' and result['policy_revision']==old['revision']+1
    assert admin.put('/api/ai-policy',json={'revision':result['policy_revision'],'categories':old['categories']},headers=H).status_code==200
    assert alice.get(f'/api/messages/{mid}/ai').json()['category_label']=='发票'
    rows=alice.get(f'/api/drafts?message_id={mid}').json();assert len(rows)==1 and rows[0]['state']=='editing'
    with a.db() as c:assert not c.execute('SELECT 1 FROM outgoing WHERE message_id=?',(mid,)).fetchone()
    with pytest.raises(ValueError):w.validate_ai({'category':'invoice','priority':'normal','summary':'x','reply_needed':False,'draft':''},old['categories'])

def test_autosave_idempotency_conflict_and_approval(clients):
    admin,alice,bob=clients
    v={'recipient':'x@example.org','subject':'Autosave v030','body':'First','client_key':'create-key-030-0001'}
    r=alice.post('/api/drafts',json=v,headers=H);assert r.status_code==200;did=r.json()['id'];path=f'/api/drafts/{did}'
    assert alice.post('/api/drafts',json=v,headers=H).json()['id']==did
    assert alice.post('/api/drafts',json={**v,'body':'different'},headers=H).status_code==409
    edit={**v,'body':'Second','revision':1,'client_key':'edit-key-030-0001'}
    assert alice.put(path,json=edit,headers=H).json()['revision']==2
    assert alice.put(path,json=edit,headers=H).json()['revision']==2
    assert alice.put(path,json={**edit,'body':'different'},headers=H).status_code==409
    assert alice.put(path,json={**edit,'client_key':'edit-key-030-0002'},headers=H).status_code==409
    assert bob.put(path,json={**edit,'revision':2,'client_key':'edit-key-030-0003'},headers=H).status_code==409
    assert alice.put(path,json={**edit,'revision':2,'client_key':'edit-key-030-0004'},headers=H).json()['revision']==2
    assert alice.post(path+'/action',json={'action':'submit','revision':2},headers=H).status_code==200
    assert alice.put(path,json={**edit,'revision':2,'client_key':'edit-key-030-0005'},headers=H).status_code==409
    assert admin.post(path+'/action',json={'action':'approve','revision':2},headers=H).status_code==200
    assert alice.put(path,json={**edit,'revision':2,'body':'Third','client_key':'edit-key-030-0006'},headers=H).json()['revision']==3
    d=alice.get(path).json();assert d['state']=='editing' and d['reviewer'] is None and len(d['versions'])==3 and d['body']=='Third'
    assert alice.post(path+'/send',json={'revision':3},headers=H).status_code==409

def test_v020_rules_upgrade_preserves_data(clients):
    admin,alice,bob=clients
    d=alice.post('/api/drafts',json={'subject':'Upgrade preserved','body':'old draft'},headers=H).json()['id']
    with a.db() as c:
        before=dict(c.execute('SELECT * FROM drafts WHERE id=?',(d,)).fetchone())
        # Simulate the v0.2 schema by removing only v0.3 additions in this temporary test DB.
        for t in ('draft_edit_keys','draft_create_keys','rule_runs','message_tags','message_priority','ai_policy_used','ai_policy','mail_rules'):
            c.execute('DROP TABLE '+t)
    a.init();a.init()
    with a.db() as c:
        assert dict(c.execute('SELECT * FROM drafts WHERE id=?',(d,)).fetchone())==before
        assert c.execute('SELECT count(*) FROM draft_versions WHERE draft_id=?',(d,)).fetchone()[0]==1
        assert c.execute('SELECT count(*) FROM mail_rules').fetchone()[0]==0


def test_outgoing_attachment_review_history_and_send(clients,monkeypatch):
    admin,alice,bob=clients;calls=[];monkeypatch.setenv('REQUIRE_REVIEW','true')
    class Fake:
        def __init__(self,p):self.p=p
        def send(self,raw):calls.append((self.p,raw))
    monkeypatch.setattr(a,'client',lambda p:(Fake(p),p+'@example.org'))
    content={'recipient':'dest@example.org','subject':'带附件','body':'正文','reply':False}
    did=alice.post('/api/drafts',json=content,headers=H).json()['id'];path=f'/api/drafts/{did}'
    def upload(cli,rev,name,data):return cli.post(path+'/attachments',params={'revision':rev,'name':name},content=data,headers=H)
    assert upload(bob,1,'other.txt',b'bad').status_code==403
    assert upload(alice,1,'../bad.txt',b'bad').status_code==400
    r=upload(alice,1,'资料.pdf',b'PDF content');assert r.status_code==200,r.text
    file=r.json()['attachments'][0];fid=file['id'];assert r.json()['revision']==2
    assert upload(alice,1,'stale.txt',b'x').status_code==409
    assert alice.put(path,json={**content,'body':'修改','revision':2},headers=H).json()['revision']==3
    assert alice.get(path).json()['attachments']==[file]
    assert alice.post(path+'/action',json={'action':'submit','revision':3},headers=H).status_code==200
    assert upload(alice,3,'blocked.txt',b'bad').status_code==403
    assert admin.get(path+f'/versions/3/attachments/{fid}').content==b'PDF content'
    assert admin.post(path+'/action',json={'action':'approve','revision':3},headers=H).status_code==200
    r=upload(alice,3,'second.bin',b'\x00\xff');assert r.status_code==200
    fid2=r.json()['attachments'][1]['id'];assert r.json()['revision']==4
    assert alice.get(path).json()['state']=='editing'
    assert alice.post(path+'/send',json={'revision':3},headers=H).status_code==409
    assert alice.post(path+'/send',json={'revision':4},headers=H).status_code==409
    r=alice.post(path+f'/attachments/{fid}/remove',json={'revision':4},headers=H);assert r.json()['revision']==5
    assert alice.get(path+f'/versions/5/attachments/{fid}').status_code==404
    assert alice.get(path+f'/versions/2/attachments/{fid}').content==b'PDF content'
    assert alice.post(path+'/action',json={'action':'submit','revision':5},headers=H).status_code==200
    assert admin.post(path+'/action',json={'action':'approve','revision':5},headers=H).status_code==200
    r=alice.post(path+'/send',json={'revision':5},headers=H);assert r.status_code==200,r.text;oid=r.json()['id']
    assert alice.post(path+'/send',json={'revision':5},headers=H).json()['id']==oid
    assert len(calls)==1 and calls[0][0]=='gmail'
    assert parse(calls[0][1])['attachments']==[('second.bin','application/octet-stream',b'\x00\xff')]
    assert alice.get(f'/api/outgoing/{oid}/attachments/{fid2}').content==b'\x00\xff'
    assert alice.get(f'/api/outgoing/{oid}/attachments/{fid}').status_code==404
    assert TestClient(a.app).get(path+f'/versions/2/attachments/{fid}').status_code==401
    events=alice.get(path).json()['events'];assert any(e['actor']=='alice' and e['action']=='draft_attachment_remove' for e in events)


def test_outlook_attachment_limits_and_integrity(clients,monkeypatch):
    # Exercise the same limit checks using a small fixture limit.
    monkeypatch.setitem(a.of.LIMITS,"outlook",2*1024*1024)
    admin,alice,_=clients;calls=[]
    class Fake:
        def send(self,raw):calls.append(raw)
    monkeypatch.setattr(a,'client',lambda p:(Fake(),p+'@example.org'))
    content={'provider':'gmail','recipient':'dest@example.org','subject':'file only','body':'','reply':False}
    did=alice.post('/api/drafts',json=content,headers=H).json()['id'];path=f'/api/drafts/{did}'
    data=b'x'*(2*1024*1024+1)
    r=alice.post(path+'/attachments',params={'revision':1,'name':'big.bin'},content=data,headers=H);assert r.status_code==200
    f=r.json()['attachments'][0]
    assert alice.put(path,json={**content,'provider':'outlook','revision':2},headers=H).status_code==413
    assert alice.post(path+f'/attachments/{f["id"]}/remove',json={'revision':2},headers=H).status_code==200
    assert alice.put(path,json={**content,'provider':'outlook','revision':3},headers=H).json()['revision']==4
    assert alice.post(path+'/attachments',params={'revision':4,'name':'big.bin'},content=data,headers=H).status_code==413
    r=alice.post(path+'/attachments',params={'revision':4,'name':'中文 文件.txt'},content=b'hello',headers=H);assert r.status_code==200
    f=r.json()['attachments'][0];assert alice.post(path+'/action',json={'action':'submit','revision':5},headers=H).status_code==200
    assert admin.post(path+'/action',json={'action':'approve','revision':5},headers=H).status_code==200
    with a.db() as c:c.execute('UPDATE draft_files SET data=? WHERE id=?',(b'corrupt',f['id']))
    assert alice.post(path+'/send',json={'revision':5},headers=H).status_code==409 and not calls
    with a.db() as c:c.execute('UPDATE draft_files SET data=? WHERE id=?',(b'hello',f['id']))
    assert alice.post(path+'/send',json={'revision':5},headers=H).json()['status']=='accepted'
    assert parse(calls[0])['attachments']==[('中文 文件.txt','text/plain',b'hello')]
    assert b'From: outlook@example.org' in calls[0]


def test_attachment_provider_wire_format(monkeypatch):
    from mailcore import Client
    import base64
    raw_bytes,_=compose('a@example.org','b@example.org','test','body',attachments=[('中文.pdf','application/pdf',b'PDF'),('x.bin','application/octet-stream',b'\x00\xff')])
    calls=[]
    class Result:
        def json(self):return {'id':'sent'}
    def call(self,method,path,**kwargs):calls.append((self.p,method,path,kwargs));return Result()
    monkeypatch.setattr(Client,'call',call)
    for provider in ('gmail','outlook'):Client(provider,{},lambda _:None).send(raw_bytes)
    assert calls[0][2]=='/messages/send' and base64.urlsafe_b64decode(calls[0][3]['json']['raw'])==raw_bytes
    assert calls[1][2]=='/sendMail' and base64.b64decode(calls[1][3]['data'])==raw_bytes
    assert calls[1][3]['headers']['Content-Type']=='text/plain'
    assert [x[0] for x in parse(raw_bytes)['attachments']]==['中文.pdf','x.bin']


def test_attachment_schema_upgrade(clients):
    _,alice,_=clients
    did=alice.post('/api/drafts',json={'subject':'legacy draft'},headers=H).json()['id']
    # Model a legacy database by dropping only newly introduced tables in a separate copy.
    import sqlite3
    import outgoing_files as of
    with a.db() as source, sqlite3.connect(':memory:') as copy:
        copy.row_factory=sqlite3.Row;source.backup(copy)
        for t in ('outgoing_files','draft_version_files','draft_files'):copy.execute('DROP TABLE '+t)
        of.schema(copy)
        assert copy.execute('SELECT subject FROM drafts WHERE id=?',(did,)).fetchone()[0]=='legacy draft'
        assert of.metadata(copy,did,1)==[]
        assert copy.execute('PRAGMA foreign_key_check').fetchall()==[]


def test_large_outlook_wire_and_order(monkeypatch):
    from mailcore import Client
    import outlook_upload as up, base64
    data=b'a'*(up.CHUNK+777);raw_bytes,mid=compose('a@example.org','b@example.org','大附件','body',parse(raw()),[('小.txt','text/plain',b'hello'),('大.bin','application/octet-stream',data)])
    calls=[];ranges=[];remote=[]
    class R:
        def __init__(self,j=None,status=200,headers=None):self.j=j;self.status_code=status;self.headers=headers or {}
        def json(self):return self.j
    url="https://outlook.office.com/api/v2.0/Users('u')/Messages('m')/AttachmentSessions('s')?authtoken=secret"
    def call(self,method,path,**kw):
        calls.append((method,path,kw));return R({'id':'draft/id'} if path=='/messages' else {'uploadUrl':url,'nextExpectedRanges':['0']} if path.endswith('createUploadSession') else {})
    def put(u,chunk,start,total):
        assert u==url and total==len(data) and chunk==data[start:start+len(chunk)];ranges.append((start,len(chunk)))
        return R({'nextExpectedRanges':[str(start+len(chunk))]}) if start+len(chunk)<total else R(status=201,headers={'Location':'https://outlook.office.com/attachment'})
    monkeypatch.setattr(Client,'call',call);monkeypatch.setattr(up,'put_range',put)
    c=Client('outlook',{},lambda _:None);c.on_remote_draft=remote.append;assert c.send(raw_bytes)=='draft/id'
    assert remote==['draft/id'] and ranges==[(0,up.CHUNK),(up.CHUNK,777)]
    assert [x[1] for x in calls]==['/messages','/messages/draft%2Fid/attachments','/messages/draft%2Fid/attachments/createUploadSession','/messages/draft%2Fid/send']
    skeleton=base64.b64decode(calls[0][2]['data']);assert not parse(skeleton)['attachments'] and b'In-Reply-To: <m1@sample.org>' in skeleton
    assert parse(skeleton)['mid']==mid and calls[1][2]['json']['contentBytes']=='aGVsbG8='


def test_outlook_large_failure_never_repeats_final_send(monkeypatch):
    from mailcore import Client,ProviderError
    import outlook_upload as up
    raw_bytes,_=compose('a@example.org','b@example.org','big','body',attachments=[('a.bin','application/octet-stream',b'x'*(up.CHUNK+5))]);calls=[];mode=['upload']
    class R:
        status_code=201;headers={'Location':'ok'}
        def __init__(self,j=None):self.j=j
        def json(self):return self.j
    def call(self,method,path,**kw):
        calls.append((method,path))
        if path=='/messages':return R({'id':'d'})
        if path.endswith('createUploadSession'):return R({'uploadUrl':"https://outlook.office.com/api/AttachmentSessions('s')?token=abc",'nextExpectedRanges':['0']})
        if path.endswith('/send'):raise TimeoutError('uncertain')
        return R()
    def put(url,chunk,start,total):
        if mode[0]=='upload':raise TimeoutError('secret URL')
        r=R({'nextExpectedRanges':[str(start+len(chunk))]});r.status_code=200 if start+len(chunk)<total else 201;return r
    monkeypatch.setattr(Client,'call',call);monkeypatch.setattr(up,'put_range',put)
    c=Client('outlook',{},lambda _:None)
    with pytest.raises(ProviderError) as e:c.send(raw_bytes)
    assert 'secret URL' not in str(e.value) and ('DELETE','/messages/d') in calls and not any(p.endswith('/send') for _,p in calls)
    calls.clear();mode[0]='send'
    with pytest.raises(ProviderError):c.send(raw_bytes)
    assert calls.count(('POST','/messages/d/send'))==1 and not any(m=='DELETE' for m,p in calls)
    for url in ['http://outlook.office.com/api/AttachmentSessions(a)?q=x','https://outlook.office.com.evil.test/api/AttachmentSessions(a)?q=x','https://user@outlook.office.com/api/AttachmentSessions(a)?q=x']:
        with pytest.raises(ValueError):up.upload_url(url)


def test_preview_render_and_bounds():
    import attachment_preview as p,io,base64
    from PIL import Image
    from fastapi import HTTPException
    text=p.render('bad.html',b'<script>alert(1)</script>',1);assert text['kind']=='text' and text['text']=='<script>alert(1)</script>'
    assert p.render('a.txt',b'a'*(p.MAX_TEXT+1),1)['truncated']
    img=Image.new('RGB',(80,60),'blue');buf=io.BytesIO();img.save(buf,format='PNG');r=p.render('a.png',buf.getvalue(),1);assert r['kind']=='image' and base64.b64decode(r['image']).startswith(b'\x89PNG')
    pdf=io.BytesIO();img.save(pdf,format='PDF',save_all=True,append_images=[img]);r=p.render('a.pdf',pdf.getvalue(),2);assert r['pages']==2 and r['kind']=='image'
    for name,data,page,status in [('a.zip',b'bad',1,415),('a.pdf',b'bad',1,422),('a.txt',b'a',101,400),('a.png',b'<svg/>',1,422)]:
        with pytest.raises(HTTPException) as e:p.render(name,data,page)
        assert e.value.status_code==status


def test_preview_authenticated_draft_history_and_incoming(clients):
    admin,alice,_=clients
    msg=EmailMessage();msg['From']='from@example.org';msg['To']='dest@example.org';msg['Subject']='preview';msg['Message-ID']='<preview@sample.org>';msg.set_content('body');msg.add_attachment(b'hello',maintype='text',subtype='plain',filename='hello.txt');mid=a.ingest('gmail','preview-new',msg.as_bytes())
    url=f'/api/messages/{mid}/attachment/0?preview_page=1';assert TestClient(a.app).get(url).status_code==401
    assert alice.get(url).json()['text']=='hello';assert any(r['actor']=='alice' and r['action']=='attachment_preview' for r in admin.get('/api/audit').json())
    content={'provider':'outlook','recipient':'dest@example.org','subject':'preview','body':'body','reply':False};did=alice.post('/api/drafts',json=content,headers=H).json()['id'];path=f'/api/drafts/{did}'
    f=alice.post(path+'/attachments',params={'revision':1,'name':'a.txt'},content=b'secret text',headers=H).json()['attachments'][0]
    url=path+f'/versions/2/attachments/{f["id"]}?preview_page=1';assert admin.get(url).json()['text']=='secret text';assert TestClient(a.app).get(url).status_code==401
    assert admin.get(path+f'/versions/1/attachments/{f["id"]}?preview_page=1').status_code==404
    assert alice.post(path+f'/attachments/{f["id"]}/remove',json={'revision':2},headers=H).status_code==200
    assert admin.get(url).json()['text']=='secret text'
    with a.db() as c:c.execute('UPDATE draft_files SET data=? WHERE id=?',(b'changed',f['id']))
    assert admin.get(url).status_code==409


def test_outlook_raised_limit_and_remote_id_migration(clients,monkeypatch):
    admin,alice,_=clients
    assert a.of.LIMITS['outlook']==25*1024*1024
    from mailcore import Client
    import outlook_upload as up
    calls=[]
    def send_large(client,raw,on_draft):
        assert len(parse(raw)['attachments'][0][2])>3*1024*1024;on_draft('remote-id');calls.append(1);return 'remote-id'
    monkeypatch.setattr(up,'send_large',send_large);monkeypatch.setattr(a,'client',lambda p:(Client(p,{},lambda _:None),'outlook@example.org'))
    did=alice.post('/api/drafts',json={'provider':'outlook','recipient':'dest@example.org','subject':'large','body':'body','reply':False},headers=H).json()['id'];path=f'/api/drafts/{did}'
    r=alice.post(path+'/attachments',params={'revision':1,'name':'big.bin'},content=b'x'*(3*1024*1024+1),headers=H);assert r.status_code==200
    assert alice.post(path+'/action',json={'action':'submit','revision':2},headers=H).status_code==200
    assert admin.post(path+'/action',json={'action':'approve','revision':2},headers=H).status_code==200
    sent=alice.post(path+'/send',json={'revision':2},headers=H).json();assert sent['status']=='accepted'
    assert alice.post(path+'/send',json={'revision':2},headers=H).json()['id']==sent['id'] and len(calls)==1
    assert next(o for o in alice.get('/api/outgoing').json() if o['id']==sent['id'])['remote_draft_id']=='remote-id'


def test_office_preview_simplified_and_untrusted_xml():
    import attachment_preview as p,zipfile,io
    from fastapi import HTTPException
    def pack(name,data):
        b=io.BytesIO()
        with zipfile.ZipFile(b,'w') as z:z.writestr(name,data)
        return b.getvalue()
    doc=pack('word/document.xml','<w:document xmlns:w="urn:w"><w:p><w:r><w:t>测试文字</w:t></w:r></w:p></w:document>')
    assert p.render('test.docx',doc,1)['text']=='测试文字'
    x=pack('xl/worksheets/sheet1.xml','<worksheet><row><c r="A1" t="inlineStr"><is><t>cell</t></is></c></row></worksheet>')
    assert 'A1: cell' in p.render('a.xlsx',x,1)['text']
    ppt=pack('ppt/slides/slide1.xml','<slide><p><t>slide text</t></p></slide>')
    assert 'slide text' in p.render('a.pptx',ppt,1)['text']
    bad=pack('word/document.xml','<!DOCTYPE a [<!ENTITY x SYSTEM "file:///etc/passwd">]><a>&x;</a>')
    with pytest.raises(HTTPException) as e:p.render('a.docx',bad,1)
    assert e.value.status_code==422


def test_forward_inherits_immutable_attachments(clients,monkeypatch):
    admin,alice,bob=clients
    mid=a.ingest('gmail','forward-v060',raw(mid='<forward-v060@sample.org>',att=b'original bytes'))
    assert alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H).status_code==200
    content={'message_id':mid,'provider':'gmail','recipient':'dest@example.org','subject':'Fwd: Test','body':'forward','reply':False,'client_key':'forward-key-v060-001'}
    assert bob.post('/api/drafts',json=content,headers=H).status_code==409
    created=alice.post('/api/drafts',json=content,headers=H).json();did=created['id'];f=created['attachments'][0]
    assert created['revision']==1 and f['name']=='data.bin' and len(created['attachments'])==1
    assert alice.post('/api/drafts',json=content,headers=H).json()==created
    path=f'/api/drafts/{did}';assert alice.get(path+f'/versions/1/attachments/{f["id"]}').content==b'original bytes'
    assert alice.post(path+'/action',json={'action':'submit','revision':1},headers=H).status_code==200
    assert admin.post(path+'/action',json={'action':'approve','revision':1},headers=H).status_code==200
    assert alice.post(path+f'/attachments/{f["id"]}/remove',json={'revision':1},headers=H).status_code==200
    assert alice.post(path+'/send',json={'revision':2},headers=H).status_code==409
    assert alice.get(path+f'/versions/1/attachments/{f["id"]}').content==b'original bytes'
    assert not alice.post('/api/drafts',json={**content,'reply':True,'client_key':'reply-key-v060-0001'},headers=H).json()['attachments']
    assert any(r['action']=='draft_attachment_forward' and r['actor']=='alice' for r in admin.get('/api/audit').json())
    # A new forward has the original attachment and passes it to the sending provider.
    created2=alice.post('/api/drafts',json={**content,'client_key':'forward-key-v060-002'},headers=H).json();path2=f'/api/drafts/{created2["id"]}'
    for cli,act in [(alice,'submit'),(admin,'approve')]:assert cli.post(path2+'/action',json={'action':act,'revision':1},headers=H).status_code==200
    class Fake:
        def send(self,mime):assert parse(mime)['attachments'][0][2]==b'original bytes'
    monkeypatch.setattr(a,'client',lambda p:(Fake(),'gmail@example.org'))
    assert alice.post(path2+'/send',json={'revision':1},headers=H).json()['status']=='accepted'



def test_forward_limit_atomic(clients,monkeypatch):
    admin,alice,bob=clients
    mid=a.ingest('gmail','forward-limit-060',raw(mid='<forward-limit-060@sample.org>',att=b'1234'))
    assert alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H).status_code==200
    monkeypatch.setitem(a.of.LIMITS,'gmail',3)
    r=alice.post('/api/drafts',json={'message_id':mid,'reply':False,'provider':'gmail','body':'forward'},headers=H)
    assert r.status_code==413 and alice.get(f'/api/drafts?message_id={mid}').json()==[]


def test_resume_across_restart_and_final_timeout(clients,monkeypatch):
    import outlook_upload as up, resume_upload as ru
    from mailcore import Client
    admin,alice,bob=clients;calls=[];ranges=[];mode=['pause'];data=b'x'*(up.CHUNK+19)
    class R:
        def __init__(self,j=None,status=200,headers=None):self.j=j;self.status_code=status;self.headers=headers or {}
        def json(self):return self.j
    url="https://outlook.office.com/api/AttachmentSessions('s')?token=private"
    def call(self,method,path,**kw):
        calls.append((method,path))
        if path=='/messages':return R({'id':'resume-draft'})
        if path.endswith('createUploadSession'):return R({'uploadUrl':url,'nextExpectedRanges':['0']})
        if method=='GET' and path=='/messages/resume-draft':return R({'isDraft':True})
        if method=='GET' and path.endswith('/attachments'):return R({'value':[]})
        if path.endswith('/send') and mode[0]=='final_timeout':raise TimeoutError('secret')
        return R()
    def put(u,chunk,start,total):
        assert chunk==data[start:start+len(chunk)];ranges.append(start)
        if start==up.CHUNK and mode[0]=='pause':raise TimeoutError('secret')
        return R({'nextExpectedRanges':[str(start+len(chunk))]}) if start+len(chunk)<total else R(status=201,headers={'Location':'ok'})
    monkeypatch.setattr(Client,'call',call);monkeypatch.setattr(up,'put_range',put);monkeypatch.setattr(ru,'query_session',lambda _:R({'nextExpectedRanges':[str(up.CHUNK)]}));monkeypatch.setattr(a,'client',lambda p:(Client(p,{},lambda _:None),'outlook@example.org'))
    did=alice.post('/api/drafts',json={'provider':'outlook','recipient':'dest@example.org','subject':'resume','body':'body','reply':False},headers=H).json()['id'];path=f'/api/drafts/{did}'
    assert alice.post(path+'/attachments',params={'revision':1,'name':'large.bin'},content=data,headers=H).status_code==200
    for cli,act in [(alice,'submit'),(admin,'approve')]:assert cli.post(path+'/action',json={'action':act,'revision':2},headers=H).status_code==200
    sent=alice.post(path+'/send',json={'revision':2},headers=H).json();oid=sent['id'];assert sent['status']=='upload_paused' and not any(p.endswith('/send') for _,p in calls)
    row=next(o for o in alice.get('/api/outgoing').json() if o['id']==oid);assert row['upload_progress']['completed_files']==0 and row['upload_progress']['confirmed_bytes']==up.CHUNK and row['upload_progress']['uploaded_bytes']==up.CHUNK and 'private' not in str(row)
    attempt=row['upload_progress']['transfer_id'];assert isinstance(attempt,str) and len(attempt)==32
    with a.db() as c:
        job=c.execute('SELECT * FROM outlook_upload_jobs WHERE oid=?',(oid,)).fetchone();assert b'private' not in job['checkpoint'];c.execute("UPDATE outgoing SET status='sending' WHERE id=?",(oid,))
    a.init(recover=True)
    resume=f'/api/outgoing/{oid}/resume';assert bob.post(resume,json={},headers=H).status_code==403
    mode[0]='final_timeout';r=alice.post(resume,json={},headers=H).json();assert r['status']=='unknown'
    assert alice.get(f'/api/outgoing/{oid}/upload-progress').json()['transfer_id']!=attempt
    assert ranges==[0,up.CHUNK,up.CHUNK] and calls.count(('POST','/messages'))==1 and calls.count(('POST','/messages/resume-draft/send'))==1
    a.init(recover=True);assert alice.post(resume,json={},headers=H).status_code==409
    assert calls.count(('POST','/messages/resume-draft/send'))==1


def test_office_real_layout(monkeypatch):
    import attachment_preview as p,io,shutil
    if not shutil.which('libreoffice'):pytest.skip('LibreOffice unavailable')
    from docx import Document
    from openpyxl import Workbook
    from pptx import Presentation
    from pptx.util import Inches
    monkeypatch.setenv('OFFICE_LAYOUT_ENABLED','true');monkeypatch.delenv('SOFFICE_PATH',raising=False)
    d=Document();d.add_heading('Layout preview',0);d.add_paragraph('First page');d.add_page_break();d.add_paragraph('Second page')
    w=Workbook();w.active['A1']='Layout preview';w.active['B2']=42
    s=Presentation();slide=s.slides.add_slide(s.slide_layouts[6]);slide.shapes.add_textbox(Inches(1),Inches(1),Inches(4),Inches(1)).text='Layout preview'
    for ext,obj,page in [('docx',d,2),('xlsx',w,1),('pptx',s,1)]:
        b=io.BytesIO();obj.save(b);r=p.render('real.'+ext,b.getvalue(),page);assert r['kind']=='image' and r['office_layout'] is True and r['pages']>=page


def test_browser_upload_resume_idempotent_and_review(clients):
    import browser_upload as bu,hashlib
    admin,alice,bob=clients
    did=alice.post('/api/drafts',json={'provider':'outlook','recipient':'dest@example.org','subject':'browser resume','body':'body','reply':False},headers=H).json()['id'];path=f'/api/drafts/{did}';base=path+'/uploads'
    data=b'A'*bu.CHUNK+b'B'*97;payload={'revision':1,'name':'中文.bin','size':len(data),'sha256':hashlib.sha256(data).hexdigest()}
    r=alice.post(base,json=payload,headers=H);assert r.status_code==200;job=r.json();url=base+'/'+job['id'];assert alice.post(base,json=payload,headers=H).json()['id']==job['id']
    assert bob.get(url).status_code==403 and TestClient(a.app).get(url).status_code==401
    assert alice.post(path+'/action',json={'revision':1,'action':'submit'},headers=H).status_code==409
    assert alice.put(url+'/chunk?offset=1',content=data[:bu.CHUNK],headers=H).status_code==409
    assert alice.put(url+'/chunk?offset=0',content=data[:bu.CHUNK+1],headers=H).status_code==413
    first=alice.put(url+'/chunk?offset=0',content=data[:bu.CHUNK],headers=H);assert first.json()['received']==bu.CHUNK
    assert alice.put(url+'/chunk?offset=0',content=data[:bu.CHUNK],headers=H).json()['received']==bu.CHUNK
    assert alice.put(url+'/chunk?offset=0',content=b'Z'*bu.CHUNK,headers=H).status_code==409
    a.init(recover=True)
    assert alice.get(base).json()[0]['received']==bu.CHUNK
    assert alice.post(url+'/finish',json={'revision':1},headers=H).status_code==409
    assert alice.put(url+f'/chunk?offset={bu.CHUNK}',content=data[bu.CHUNK:],headers=H).json()['received']==len(data)
    result=alice.post(url+'/finish',json={'revision':1},headers=H).json();assert result['revision']==2 and len(result['attachments'])==1
    assert alice.post(url+'/finish',json={'revision':1},headers=H).json()==result
    assert alice.get(base).json()==[]
    f=result['attachments'][0];assert alice.get(path+f'/versions/2/attachments/{f["id"]}').content==data
    assert alice.post(path+'/action',json={'revision':2,'action':'submit'},headers=H).status_code==200
    assert admin.post(path+'/action',json={'revision':2,'action':'approve'},headers=H).status_code==200


def test_browser_upload_bad_hash_cancel_expiry_and_approved_guard(clients,monkeypatch):
    import browser_upload as bu,hashlib,time
    admin,alice,bob=clients
    did=alice.post('/api/drafts',json={'provider':'gmail','recipient':'dest@example.org','subject':'guard','body':'body','reply':False},headers=H).json()['id'];path=f'/api/drafts/{did}';base=path+'/uploads'
    for cli,action in [(alice,'submit'),(admin,'approve')]:assert cli.post(path+'/action',json={'revision':1,'action':action},headers=H).status_code==200
    body={'revision':1,'name':'a.txt','size':3,'sha256':hashlib.sha256(b'abc').hexdigest()};job=alice.post(base,json=body,headers=H).json();url=base+'/'+job['id']
    class Fake:
        def send(self,raw):raise AssertionError('must not send')
    monkeypatch.setattr(a,'client',lambda p:(Fake(),'from@example.org'))
    assert alice.post(path+'/send',json={'revision':1},headers=H).status_code==409
    assert alice.put(url+'/chunk?offset=0',content=b'xyz',headers=H).status_code==200
    assert alice.post(url+'/finish',json={'revision':1},headers=H).status_code==409
    assert alice.get(path).json()['revision']==1
    assert bob.post(url+'/cancel',json={},headers=H).status_code==403
    assert alice.post(url+'/cancel',json={},headers=H).status_code==200
    assert alice.get(url).status_code==404
    job=alice.post(base,json=body,headers=H).json();url=base+'/'+job['id']
    assert alice.put(url+'/chunk?offset=0',content=b'abc',headers=H).status_code==200
    with a.db() as c:c.execute('UPDATE browser_uploads SET expires=? WHERE id=?',(time.time()-1,job['id']));bu.cleanup(c);assert c.execute('SELECT COUNT(*) FROM browser_chunks WHERE upload_id=?',(job['id'],)).fetchone()[0]==0
    assert alice.get(url).status_code==404
    job=alice.post(base,json=body,headers=H).json();url=base+'/'+job['id'];assert alice.put(url+'/chunk?offset=0',content=b'abc',headers=H).status_code==200
    assert alice.post(url+'/finish',json={'revision':1},headers=H).json()['revision']==2
    assert alice.get(path).json()['state']=='editing'


def test_preview_cache_hit_expiry_eviction_permissions(clients,monkeypatch,tmp_path):
    import preview_cache as pc,attachment_preview as p,time
    admin,alice,bob=clients
    monkeypatch.setattr(pc,'ROOT',tmp_path/'cache.db')
    calls=[];orig=p.render_uncached
    def render(*args):calls.append(1);return orig(*args)
    monkeypatch.setattr(p,'render_uncached',render)
    assert p.render('a.txt',b'cache test',1)['cached'] is False
    assert p.render('b.txt',b'cache test',1)['cached'] is True and len(calls)==1
    monkeypatch.setenv('OFFICE_LAYOUT_ENABLED','true');assert p.render('a.txt',b'cache test',1)['cached'] is False
    with pc.db() as c:c.execute('UPDATE previews SET created=?',(time.time()-pc.TTL-1,))
    assert p.render('a.txt',b'cache test',1)['cached'] is False and len(calls)==3
    monkeypatch.setattr(pc,'MAX_SIZE',40);pc.clear();pc.put('a',{'text':'a'*15});pc.put('b',{'text':'b'*15});assert pc.get('a') is None and pc.get('b') is not None
    assert alice.post('/api/preview-cache/clear',json={},headers=H).status_code==403
    assert admin.post('/api/preview-cache/clear',json={},headers=H).status_code==200 and pc.get('b') is None
    assert any(r['action']=='preview_cache_clear' for r in admin.get('/api/audit').json())


def test_progress_endpoint_confirmed_totals_and_no_secret(clients):
    import resume_upload as ru,time,json
    admin,alice,bob=clients
    with a.db() as c:
        uid=c.execute("SELECT id FROM users WHERE name='alice'").fetchone()[0]
        did=c.execute("INSERT INTO drafts(owner,provider,recipient,subject,body,reply,state,origin,revision,updated) VALUES(?,?,?,?,?,?,?,?,?,?)",(uid,'outlook','dest@example.org','progress','body',0,'editing','human',1,time.time())).lastrowid
        oid=c.execute("INSERT INTO outgoing(request_id,user_id,provider,recipient,subject,body,mid,status,ts) VALUES(?,?,?,?,?,?,?,?,?)",('progress-test-unique',uid,'outlook','dest@example.org','progress','body','<progress@sample.org>','sending',time.time())).lastrowid
        for i,n in enumerate([10,20]):
            fid=c.execute('INSERT INTO draft_files(draft_id,name,mime,sha256,size,data) VALUES(?,?,?,?,?,?)',(did,str(i),'application/octet-stream','x',n,b'x'*n)).lastrowid;c.execute('INSERT INTO outgoing_files VALUES(?,?)',(oid,fid))
        j=ru.initial();j.update(phase='upload',index=1,pos=5,url='SECRET');ru.create(c,a,oid,'example@example.org',b'raw');c.execute('UPDATE outlook_upload_jobs SET checkpoint=?,phase=? WHERE oid=?',(a.FERNET.encrypt(json.dumps(j).encode()),'upload',oid))
        c.execute('UPDATE drafts SET outgoing_id=? WHERE id=?',(oid,did))
    url=f'/api/outgoing/{oid}/upload-progress';assert TestClient(a.app).get(url).status_code==401
    r=alice.get(url).json();assert r['total_bytes']==30 and r['uploaded_bytes']==15 and r['confirmed_bytes']==5 and 'SECRET' not in str(r) and r['transfer_id']==j['transfer_id']
    assert alice.get(f'/api/drafts/{did}/upload-progress').json()==r
    # Legacy checkpoint without attempt metadata remains readable.
    j.pop('transfer_id');
    with a.db() as c:c.execute('UPDATE outlook_upload_jobs SET checkpoint=? WHERE oid=?',(a.FERNET.encrypt(json.dumps(j).encode()),oid))
    assert alice.get(url).json()['transfer_id'] is None
    with a.db() as c:c.execute('DELETE FROM outlook_upload_jobs WHERE oid=?',(oid,));c.execute("UPDATE outgoing SET status='accepted' WHERE id=?",(oid,))
    assert alice.get(url).json()['uploaded_bytes']==30


def test_archive_only_and_legacy_migration(clients):
    admin,alice,bob=clients
    mid=a.ingest('gmail','archive-only',raw(mid='<archive-only@sample.org>',att=b'preserve-me'))
    for cli in (admin,alice,bob):
        for act in ('trash','delete','purge'):
            assert cli.post(f'/api/messages/{mid}/action',json={'action':act},headers=H).status_code==400
        assert cli.delete(f'/api/messages/{mid}',headers=H).status_code in (404,405)
        assert cli.get('/api/messages?status=trash').status_code==400
    assert alice.post(f'/api/messages/{mid}/action',json={'action':'claim'},headers=H).status_code==200
    assert bob.post(f'/api/messages/{mid}/action',json={'action':'archive'},headers=H).status_code==403
    assert alice.post(f'/api/messages/{mid}/action',json={'action':'archive'},headers=H).status_code==200
    assert any(r['id']==mid for r in alice.get('/api/messages?status=archived').json())
    assert any(r['id']==mid for r in alice.get('/api/messages?status=all').json())
    assert not any(r['id']==mid for r in alice.get('/api/messages?status=open').json())
    assert alice.get(f'/api/messages/{mid}/attachment/0').content==b'preserve-me'
    assert alice.post(f'/api/messages/{mid}/action',json={'action':'restore'},headers=H).status_code==200
    assert alice.get(f'/api/messages/{mid}').json()['status']=='open'
    with a.db() as c:
        c.execute("UPDATE messages SET status='trash' WHERE id=?",(mid,))
        a.audit(c,None,mid,'trash','legacy history')
        source=c.execute('SELECT raw FROM sources WHERE message_id=?',(mid,)).fetchone()[0]
    a.init();a.init()
    d=alice.get(f'/api/messages/{mid}').json()
    assert d['status']=='archived' and d['owner']==alice.get('/api/me').json()['id']
    assert any(r['action']=='trash' for r in d['audit'])
    assert sum(r['action']=='legacy_trash_archive' for r in d['audit'])==1
    with a.db() as c:assert c.execute('SELECT raw FROM sources WHERE message_id=?',(mid,)).fetchone()[0]==source
    assert alice.get(f'/api/messages/{mid}/attachment/0').content==b'preserve-me'

def test_template_permissions_revision_and_audit(clients):
    admin,alice,bob=clients
    data=dict(name='收件确认',subject='收到资料',body='您好，已收到资料。',kind='reply',scope='personal')
    t=alice.post('/api/templates',json=data,headers=H).json();tid=t['id'];path=f'/api/templates/{tid}'
    assert t['editable'] and t['revision']==1
    assert not any(r['id']==tid for r in bob.get('/api/templates').json())
    assert bob.post(path+'/select',json={'revision':1},headers=H).status_code==404
    assert alice.post('/api/templates',json={**data,'scope':'shared'},headers=H).status_code==403
    shared=admin.post('/api/templates',json={**data,'scope':'shared'},headers=H).json();sp=f'/api/templates/{shared["id"]}'
    assert any(r['id']==shared['id'] and not r['editable'] for r in bob.get('/api/templates').json())
    assert bob.put(sp,json={**data,'scope':'shared','revision':1},headers=H).status_code==403
    assert bob.post(sp+'/disable',json={'revision':1},headers=H).status_code==403
    assert bob.post(sp+'/select',json={'revision':1},headers=H).json()['body']==data['body']
    assert alice.put(path,json={**data,'body':'新版本','revision':1},headers=H).json()['revision']==2
    assert alice.post(path+'/select',json={'revision':1},headers=H).status_code==409
    assert alice.post(path+'/disable',json={'revision':2},headers=H).status_code==200
    assert alice.post(path+'/select',json={'revision':3},headers=H).status_code==404
    assert any(r['actor']=='bob' and r['action']=='template_select' for r in admin.get('/api/audit').json())
    assert alice.post('/api/templates',json={**data,'subject':'bad\nheader'},headers=H).status_code==400

def test_stationery_mime_and_review(clients,monkeypatch):
    import stationery,json,io,base64
    from PIL import Image
    from email import policy
    from email.parser import BytesParser
    from outlook_upload import needs_upload
    admin,alice,bob=clients;sent=[]
    class Fake:
        def send(self,raw):sent.append(raw)
    monkeypatch.setattr(a,'client',lambda p:(Fake(),p+'@example.org'))
    monkeypatch.setenv('REQUIRE_REVIEW','true')
    img=io.BytesIO();Image.new('RGB',(30,30),'#bacede').save(img,format='PNG');pic=img.getvalue()
    design=json.dumps({'background_image':'data:image/png;base64,'+base64.b64encode(pic).decode(),'header':'Project <test>','footer':'Team'})
    config=dict(name='信纸测试',body='Hello <script>',scope='personal',stationery=design)
    t=alice.post('/api/templates',json=config,headers=H);assert t.status_code==200,t.text
    assert alice.post('/api/templates',json={**config,'stationery':json.dumps({'background_image':'https://example.com/image.png'})},headers=H).status_code==400
    assert alice.post('/api/templates',json={**config,'stationery':json.dumps({'color':'red; background:url(https://example.com)'})},headers=H).status_code==400
    content=dict(recipient='x@example.org',subject='Rich mail',body=config['body'],stationery=t.json()['stationery'])
    r=alice.post('/api/drafts',json=content,headers=H);assert r.status_code==200,r.text
    path='/api/drafts/'+str(r.json()['id'])
    def action(cli,act,rev):return cli.post(path+'/action',json={'action':act,'revision':rev},headers=H)
    assert action(alice,'submit',1).status_code==200
    assert action(admin,'approve',1).status_code==200
    changed=json.loads(content['stationery']);changed['accent']='#123456'
    r=alice.put(path,json={**content,'revision':1,'stationery':json.dumps(changed)},headers=H);assert r.json()['revision']==2,r.text
    assert alice.post(path+'/send',json={'revision':2},headers=H).status_code==409
    assert action(alice,'submit',2).status_code==200 and action(admin,'approve',2).status_code==200
    assert alice.post(path+'/send',json={'revision':2},headers=H).json()['status']=='accepted'
    msg=BytesParser(policy=policy.default).parsebytes(sent[0]);assert msg.get_body(('plain',)).get_content().strip()=='Hello <script>'
    body=msg.get_body(('html',)).get_content();assert '&lt;script&gt;' in body and 'cid:background_image@skyski.local' in body and '#123456' in body
    assert any(p.get('Content-ID')=='<background_image@skyski.local>' and p.get_payload(decode=True)==pic for p in msg.walk())
    skel=EmailMessage(policy=policy.SMTP);skel.set_content(msg.get_body(('plain',)).get_content());stationery.copy_rich_body(msg,skel)
    assert skel.get_body(('html',)).get_content().rstrip('\r\n')==body.rstrip('\r\n')
    assert any(p.get('Content-ID')=='<background_image@skyski.local>' and p.get_payload(decode=True)==pic for p in skel.walk())
    versions=alice.get(path).json()['versions'];assert json.loads(versions[0]['stationery'])['accent']=='#123456' and json.loads(versions[1]['stationery'])['accent']!='#123456'


def test_im_integration_identity_permissions_and_disabled(clients,monkeypatch):
    import instant_messaging as im
    admin,alice,bob=clients
    monkeypatch.setenv("BRIDGE_IM_ENABLED","false")
    assert alice.get("/api/im/status").json()=={"enabled":False}
    assert alice.get("/api/im/contacts").status_code==404
    assert TestClient(a.app).get("/api/im/status").status_code==401
    monkeypatch.setenv("BRIDGE_IM_ENABLED","true")
    monkeypatch.setenv("BRIDGE_IM_GATEWAY_KEY","g"*48)
    monkeypatch.setenv("BRIDGE_IM_ADMIN_KEY","a"*48)
    calls=[]
    def fake(path,body,owner=False):
        calls.append((path,body,owner))
        if path=="/v1/admin/grant-version":
            return {"version":3}
        if path=="/v1/admin/grant-snapshot":
            return {"contacts":[],"revision":7}
        return {"job":7,"status":"pending"} if path.endswith("/send") else {"contacts":[]}
    monkeypatch.setattr(im,"call",fake)
    uid=alice.get("/api/me").json()["id"]
    payload={"platform":"escargot","address":"peer@example.invalid","body":"hello"}
    assert alice.post("/api/im/send",json=payload).status_code==403
    assert alice.post("/api/im/send",json=dict(payload,actor="email:999"),headers=H).status_code==422
    assert not calls
    assert alice.post("/api/im/send",json=payload,headers=H).status_code==202
    assert calls[-1]==("/v1/im/send",dict(payload,actor="email:"+str(uid)),False)
    assert alice.get("/api/im/contacts").status_code==200
    assert calls[-1][1]=={"actor":"email:"+str(uid)}
    assert alice.get("/api/im/admin/contacts").status_code==403
    assert admin.get("/api/im/admin/contacts").json()=={"contacts":[],"revision":7}
    grant={"platform":"escargot","address":"peer@example.invalid","user_id":uid,"allowed":True}
    assert admin.post("/api/im/admin/grant",json=grant,headers=H).status_code==422
    for invalid in (None,True,-1,"7",9007199254740992):
        count=len(calls)
        assert admin.post("/api/im/admin/grant",json=dict(grant,expected_revision=invalid),headers=H).status_code==422
        assert len(calls)==count
    grant["expected_revision"]=7
    assert bob.post("/api/im/admin/grant",json=grant,headers=H).status_code==403
    assert alice.get("/api/im/admin/users").status_code==403
    assert admin.post("/api/im/admin/grant",json=grant,headers=H).status_code==200
    assert calls[-2]==("/v1/admin/grant-version",{"actor":"email:"+str(uid)},True)
    assert calls[-1]==("/v1/admin/grant",{"platform":"escargot","address":"peer@example.invalid","allowed":True,"actor":"email:"+str(uid),"expected_version":3,"expected_revision":7},True)
    assert admin.post("/api/im/admin/grant",json=dict(grant,user_id=999999),headers=H).status_code==400
    assert any(x["id"]==uid for x in admin.get("/api/im/admin/users").json()["users"])
    with a.db() as c:c.execute("UPDATE users SET active=0 WHERE id=?",(uid,))
    try:
        assert alice.get("/api/im/contacts").status_code==401
        assert admin.post("/api/im/admin/grant",json=grant,headers=H).status_code==400
    finally:
        with a.db() as c:c.execute("UPDATE users SET active=1 WHERE id=?",(uid,))
