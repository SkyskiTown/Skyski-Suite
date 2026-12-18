"""Reusable plain-text email templates, independent from sending and review."""
import time
import stationery
from typing import Literal
from fastapi import Depends, HTTPException
from pydantic import BaseModel, Field


def schema(c):
    c.execute('''CREATE TABLE IF NOT EXISTS mail_templates (
      id INTEGER PRIMARY KEY, owner INTEGER NOT NULL REFERENCES users(id),
      scope TEXT NOT NULL CHECK(scope IN ('personal','shared')),
      kind TEXT NOT NULL CHECK(kind IN ('both','new','reply')),
      name TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL,
      revision INTEGER NOT NULL DEFAULT 1, active INTEGER NOT NULL DEFAULT 1,
      updated REAL NOT NULL)''')
    if "stationery" not in {r[1] for r in c.execute("PRAGMA table_info(mail_templates)")}:c.execute("ALTER TABLE mail_templates ADD COLUMN stationery TEXT NOT NULL DEFAULT ''")


class Template(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    scope: Literal['personal','shared'] = 'personal'
    kind: Literal['both','new','reply'] = 'both'
    subject: str = Field(default='', max_length=998)
    body: str = Field(min_length=1, max_length=12000)
    stationery: str = Field(default="",max_length=550000)


class Edit(Template):
    revision: int = Field(ge=1)


class Revision(BaseModel):
    revision: int = Field(ge=1)


def visible(c, tid, u):
    r=c.execute('SELECT * FROM mail_templates WHERE id=? AND active=1 AND (scope=\'shared\' OR owner=?)',(tid,u['id'])).fetchone()
    if not r: raise HTTPException(404,'模板不存在或无访问权限')
    return r


def editable(r,u):
    return (r['scope']=='personal' and r['owner']==u['id']) or (r['scope']=='shared' and u['role']=='admin')


def view(r,u):
    return {**dict(r),'editable':editable(r,u)}


def validate(v,u):
    v.stationery=stationery.normalize(v.stationery)
    if v.scope=='shared' and u['role']!='admin': raise HTTPException(403,'仅管理员可维护共享模板')
    if not v.name.strip() or not v.body.strip() or any(x in v.subject for x in '\r\n\0'):
        raise HTTPException(400,'模板名称及正文不能为空，主题不得含换行')


def check_edit(r,v,u):
    if not editable(r,u): raise HTTPException(403,'无修改权限')
    if r['revision']!=v.revision: raise HTTPException(409,'模板已被修改，请重新打开')


def install(a):
    app=a.app
    @app.get('/api/templates')
    def listing(u=Depends(a.user)):
        with a.db() as c:
            return [view(r,u) for r in c.execute("SELECT * FROM mail_templates WHERE active=1 AND (scope='shared' OR owner=?) ORDER BY scope DESC,name,id",(u['id'],))]
    @app.post('/api/templates')
    def create(v:Template,u=Depends(a.user)):
        validate(v,u)
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE')
            if c.execute('SELECT count(*) FROM mail_templates WHERE owner=? AND active=1',(u['id'],)).fetchone()[0]>=200:raise HTTPException(400,'模板数量已达 200 个')
            tid=c.execute('INSERT INTO mail_templates(owner,scope,kind,name,subject,body,updated,stationery) VALUES(?,?,?,?,?,?,?,?)',(u['id'],v.scope,v.kind,v.name.strip(),v.subject,v.body,time.time(),v.stationery)).lastrowid
            a.audit(c,u,None,'template_create',f'#{tid} {v.name.strip()}')
            return view(visible(c,tid,u),u)
    @app.put('/api/templates/{tid}')
    def edit(tid:int,v:Edit,u=Depends(a.user)):
        validate(v,u)
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');r=visible(c,tid,u);check_edit(r,v,u)
            # Do not turn someone else's shared template into a personal template.
            if v.scope!=r['scope']: raise HTTPException(400,'修改时不能切换共享范围；请另存为新模板')
            c.execute('UPDATE mail_templates SET kind=?,name=?,subject=?,body=?,stationery=?,revision=revision+1,updated=? WHERE id=?',(v.kind,v.name.strip(),v.subject,v.body,v.stationery,time.time(),tid))
            a.audit(c,u,None,'template_edit',f'#{tid} V{v.revision+1} {v.name.strip()}')
            return view(visible(c,tid,u),u)
    @app.post('/api/templates/{tid}/disable')
    def disable(tid:int,v:Revision,u=Depends(a.user)):
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');r=visible(c,tid,u);check_edit(r,v,u)
            c.execute('UPDATE mail_templates SET active=0,revision=revision+1,updated=? WHERE id=?',(time.time(),tid));a.audit(c,u,None,'template_disable',f'#{tid} {r["name"]}')
            return {'ok':True}
    @app.post('/api/templates/{tid}/select')
    def select(tid:int,v:Revision,u=Depends(a.user)):
        with a.db() as c:
            c.execute('BEGIN IMMEDIATE');r=visible(c,tid,u)
            if r['revision']!=v.revision:raise HTTPException(409,'模板已更新，请重新选择')
            a.audit(c,u,None,'template_select',f'#{tid} V{r["revision"]} {r["name"]}')
            return view(r,u)
