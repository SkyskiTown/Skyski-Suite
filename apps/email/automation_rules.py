"""Admin-defined classification and deterministic, transactional mail rules."""
import json, re, time
from typing import Literal
from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field, ConfigDict

DEFAULT_CATEGORIES=[{'key':k,'label':l,'description':d} for k,l,d in [
 ('inquiry','咨询','一般问题及咨询'),('order','订单','订单、购买及交付'),('document','文件','文件、申请及审核'),('feedback','反馈','投诉、建议及反馈'),('notification','通知','系统通知及公告'),('other','其他','不符合其他分类的邮件')]]
class Strict(BaseModel): model_config=ConfigDict(extra='forbid')
class Category(Strict):
    key:str=Field(pattern=r'^[a-z][a-z0-9_]{0,39}$');label:str=Field(min_length=1,max_length=60);description:str=Field(min_length=1,max_length=600)
class Policy(Strict):
    revision:int=Field(ge=0);categories:list[Category]=Field(min_length=1,max_length=40)
class Condition(Strict):
    field:Literal['sender','subject','body','category','ai_priority'];op:Literal['contains','equals','not_contains'];value:str=Field(min_length=1,max_length=500)
class Effects(Strict):
    tag:str=Field(default='',max_length=60);priority:Literal['','low','normal','high']='';assign_to:int|None=None;archive:bool=False
class Rule(Strict):
    name:str=Field(min_length=1,max_length=100);enabled:bool=True;phase:Literal['incoming','ai']='incoming';order:int=Field(default=100,ge=0,le=100000);match:Literal['all','any']='all';conditions:list[Condition]=Field(min_length=1,max_length=20);effects:Effects;stop:bool=False
class RuleEdit(Rule): revision:int=Field(ge=1)
class Revision(Strict): revision:int=Field(ge=1)

def schema(c):
    c.executescript('''
CREATE TABLE IF NOT EXISTS ai_policy(id INTEGER PRIMARY KEY CHECK(id=1),revision INTEGER NOT NULL,categories TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ai_policy_used(message_id INTEGER PRIMARY KEY REFERENCES messages(id),revision INTEGER,categories TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mail_rules(id INTEGER PRIMARY KEY,revision INTEGER NOT NULL,config TEXT NOT NULL,deleted INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS rule_runs(message_id INTEGER REFERENCES messages(id),rule_id INTEGER REFERENCES mail_rules(id),revision INTEGER,ts REAL,detail TEXT,PRIMARY KEY(message_id,rule_id));
CREATE TABLE IF NOT EXISTS message_tags(message_id INTEGER REFERENCES messages(id),tag TEXT,PRIMARY KEY(message_id,tag));
CREATE TABLE IF NOT EXISTS message_priority(message_id INTEGER PRIMARY KEY REFERENCES messages(id),priority TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS draft_edit_keys(user_id INTEGER REFERENCES users(id),draft_id INTEGER REFERENCES drafts(id),client_key TEXT,result_revision INTEGER NOT NULL,fingerprint TEXT NOT NULL,PRIMARY KEY(user_id,draft_id,client_key));
CREATE TABLE IF NOT EXISTS draft_create_keys(user_id INTEGER REFERENCES users(id),client_key TEXT,draft_id INTEGER REFERENCES drafts(id),fingerprint TEXT NOT NULL,PRIMARY KEY(user_id,client_key));
''')

def policy(c):
    r=c.execute('SELECT revision,categories FROM ai_policy WHERE id=1').fetchone()
    return {'revision':r['revision'],'categories':json.loads(r['categories'])} if r else {'revision':0,'categories':DEFAULT_CATEGORIES}

def dump(x):return json.dumps(x,ensure_ascii=False,sort_keys=True)
def rules(c):
    return sorted([{'id':r['id'],'revision':r['revision'],**json.loads(r['config'])} for r in c.execute('SELECT * FROM mail_rules WHERE deleted=0')],key=lambda r:(r['order'],r['id']))

def validate_rule(c,v):
    if not v.name.strip() or any(not x.value.strip() for x in v.conditions):raise HTTPException(400,'规则名称与条件不得为空')
    if v.phase=='incoming' and any(x.field in ('category','ai_priority') for x in v.conditions):raise HTTPException(400,'AI 分类条件仅适用于 AI 分析后')
    e=v.effects
    if not (e.tag.strip() or e.priority or e.assign_to is not None or e.archive):raise HTTPException(400,'至少选择一项操作')
    if e.archive and e.assign_to is not None:raise HTTPException(400,'不能同时归档与分配')
    if e.assign_to is not None and not c.execute('SELECT 1 FROM users WHERE id=? AND active=1',(e.assign_to,)).fetchone():raise HTTPException(400,'负责人不存在或已停用')

def match_rule(r,values):
    results=[]
    for x in r['conditions']:
        a=str(values.get(x['field']) or '').casefold();b=x['value'].strip().casefold()
        results.append(a==b if x['op']=='equals' else b not in a if x['op']=='not_contains' else b in a)
    return all(results) if r['match']=='all' else any(results)

def apply(c,a,mid,phase,ai=None):
    """In same transaction as ingest or AI completion; never send/delete/overwrite owners."""
    for r in rules(c):
        if not r['enabled'] or r['phase']!=phase:continue
        m=a.getmsg(c,mid)
        if m['status']!='open':break
        if c.execute('SELECT 1 FROM rule_runs WHERE message_id=? AND rule_id=?',(mid,r['id'])).fetchone():continue
        values=dict(m)
        if ai:values.update(category=ai['category'],ai_priority=ai['priority'])
        if not match_rule(r,values):continue
        e=r['effects'];changes=[]
        if e['tag'].strip():
            c.execute('INSERT OR IGNORE INTO message_tags VALUES(?,?)',(mid,e['tag'].strip()));changes.append('标签 '+e['tag'].strip())
        if e['priority']:
            cur=c.execute('INSERT OR IGNORE INTO message_priority VALUES(?,?)',(mid,e['priority']));changes.append('优先级 '+e['priority'] if cur.rowcount else '保留已有优先级')
        if e['assign_to'] is not None:
            cur=c.execute('UPDATE messages SET owner=? WHERE id=? AND owner IS NULL AND EXISTS(SELECT 1 FROM users WHERE id=? AND active=1)',(e['assign_to'],mid,e['assign_to']));changes.append('分配用户 #'+str(e['assign_to']) if cur.rowcount else '跳过分配（已有负责人或用户无效）')
        if e['archive']:
            cur=c.execute("UPDATE messages SET status='archived' WHERE id=? AND owner IS NULL AND NOT EXISTS(SELECT 1 FROM drafts WHERE message_id=?) AND NOT EXISTS(SELECT 1 FROM outgoing WHERE message_id=?)",(mid,mid,mid));changes.append('本地归档' if cur.rowcount else '跳过归档（存在负责人、草稿或发件记录）')
        detail=f"规则 #{r['id']} V{r['revision']} {r['name']}："+'；'.join(changes)
        c.execute('INSERT INTO rule_runs VALUES(?,?,?,?,?)',(mid,r['id'],r['revision'],time.time(),detail));a.audit(c,None,mid,'rule_apply',detail)
        if r['stop']:break

def install(a):
    app=a.app
    @app.get('/api/ai-policy')
    def get_policy(u=Depends(a.admin)):
        with a.db() as c:return policy(c)
    @app.put('/api/ai-policy')
    def put_policy(v:Policy,u=Depends(a.admin)):
        cats=[x.model_dump() for x in v.categories];keys=[x['key'] for x in cats]
        if len(set(keys))!=len(keys) or 'other' not in keys or any(not x['label'].strip() or not x['description'].strip() for x in cats):raise HTTPException(400,'分类代码须唯一，须保留 other，名称及说明不得为空')
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');old=policy(c)
            if old['revision']!=v.revision:raise HTTPException(409,'分类规则已被修改，请刷新')
            rev=v.revision+1;c.execute('INSERT INTO ai_policy VALUES(1,?,?) ON CONFLICT(id) DO UPDATE SET revision=excluded.revision,categories=excluded.categories',(rev,dump(cats)));a.audit(c,u,None,'ai_policy_edit',f'V{rev}: '+', '.join(keys));return {'revision':rev,'categories':cats}
    @app.get('/api/rules')
    def list_rules(u=Depends(a.admin)):
        with a.db() as c:return rules(c)
    @app.post('/api/rules')
    def create_rule(v:Rule,u=Depends(a.admin)):
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');validate_rule(c,v);rid=c.execute('INSERT INTO mail_rules(revision,config) VALUES(1,?)',(dump(v.model_dump()),)).lastrowid;a.audit(c,u,None,'rule_create',f'#{rid} {v.name}');return {'id':rid,'revision':1}
    @app.put('/api/rules/{rid}')
    def edit_rule(rid:int,v:RuleEdit,u=Depends(a.admin)):
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');validate_rule(c,v);cur=c.execute('UPDATE mail_rules SET revision=revision+1,config=? WHERE id=? AND revision=? AND deleted=0',(dump(v.model_dump(exclude={'revision'})),rid,v.revision))
            if not cur.rowcount:raise HTTPException(409,'规则已变更或删除，请刷新')
            a.audit(c,u,None,'rule_edit',f'#{rid} V{v.revision+1} {v.name}');return {'revision':v.revision+1}
    @app.post('/api/rules/{rid}/delete')
    def delete_rule(rid:int,v:Revision,u=Depends(a.admin)):
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');cur=c.execute('UPDATE mail_rules SET deleted=1,revision=revision+1 WHERE id=? AND revision=? AND deleted=0',(rid,v.revision))
            if not cur.rowcount:raise HTTPException(409,'规则已变更或删除，请刷新')
            a.audit(c,u,None,'rule_delete',f'#{rid}');return {'ok':True}
