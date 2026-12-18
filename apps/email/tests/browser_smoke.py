"""Optional real Chromium smoke test. Requires playwright and Chromium, not production dependencies."""
import os, sys, tempfile, socket, subprocess, time, urllib.request
from pathlib import Path
from playwright.sync_api import sync_playwright, expect
ROOT=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as data, socket.socket() as sock:
    sock.bind(('127.0.0.1',0));port=sock.getsockname()[1];sock.close()
    base=f'http://localhost:{port}';env={**os.environ,'DATA_DIR':data,'PUBLIC_URL':base,'AI_MODE':'off'}
    subprocess.run([sys.executable,'-c',"import app; app.init(); c=app.db(); d=c.__enter__(); app.add_user(d,'admin','browser-test-password','admin'); c.__exit__(None,None,None)"],cwd=ROOT,env=env,check=True)
    srv=subprocess.Popen([sys.executable,'-m','uvicorn','app:app','--host','127.0.0.1','--port',str(port)],cwd=ROOT,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        for _ in range(100):
            try:urllib.request.urlopen(base,timeout=1).close();break
            except Exception:time.sleep(.1)
        else:raise RuntimeError('server failed')
        with sync_playwright() as p:
            browser=p.chromium.launch(executable_path=os.environ.get('CHROMIUM_PATH','/usr/bin/chromium'),args=['--no-sandbox','--no-proxy-server']);page=browser.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
            page.goto(base);page.locator('#username').fill('admin');page.locator('#password').fill('browser-test-password');page.get_by_role('button',name='登录',exact=True).click();expect(page.locator('#compose')).to_be_visible()
            page.locator('.account-menu summary').click();page.get_by_role('button',name='AI 分类规则',exact=True).click();expect(page.get_by_role('heading',name='自定义 AI 分类规则')).to_be_visible();page.get_by_role('button',name='添加分类',exact=True).click();page.get_by_label('分类代码',exact=True).last.fill('invoice');page.get_by_label('显示名称',exact=True).last.fill('发票');page.get_by_label('分类判断说明',exact=True).last.fill('发票与报销');page.get_by_role('button',name='保存分类规则').click();expect(page.locator('#notice')).to_contain_text('分类规则已保存')
            page.locator('.account-menu summary').click();page.get_by_role('button',name='邮件自动处理规则',exact=True).click();expect(page.get_by_role('heading',name='新建邮件处理规则')).to_be_visible();page.get_by_label('规则名称').fill('发票标签');page.get_by_label('匹配文字').fill('发票');page.get_by_label('添加标签（留空表示不添加）').fill('财务');page.get_by_role('button',name='保存规则',exact=True).click();expect(page.locator('#notice')).to_contain_text('规则已保存')
            page.locator('#compose').click();expect(page.get_by_role('heading',name='新建邮件')).to_be_visible();page.get_by_label('收件人',exact=True).fill('test@example.org');page.get_by_label('主题',exact=True).fill('浏览器自动保存');page.get_by_label('正文',exact=True).fill('初次内容');expect(page.locator('#detail [role=status]')).to_contain_text('已保存 · 版本 1',timeout=10000)
            page.get_by_label('正文',exact=True).fill('第二次内容');expect(page.locator('#detail [role=status]')).to_contain_text('已保存 · 版本 2',timeout=10000)
            # Immediately navigate after typing; the navigation waits for the latest save.
            page.get_by_label('正文',exact=True).fill('切换前的最新内容');page.get_by_role('button',name='草稿箱',exact=True).click();page.get_by_role('button',name='浏览器自动保存',exact=False).click();expect(page.locator('#detail pre').first).to_have_text('切换前的最新内容');expect(page.locator('#detail')).to_contain_text('版本 3')
            page.get_by_role('button',name='编辑',exact=True).click()
            file={'name':'resume.bin','mimeType':'application/octet-stream','buffer':b'A'*(512*1024)+b'B'*100}
            def interrupt(route):
                if 'offset=524288' in route.request.url:route.abort()
                else:route.continue_()
            page.route('**/uploads/*/chunk?*',interrupt)
            page.get_by_label('添加附件（可选择多个文件）').set_input_files(file)
            expect(page.get_by_role('heading',name='未完成附件上传')).to_be_visible(timeout=12000)
            expect(page.locator('#detail')).to_contain_text('99%')
            page.unroute('**/uploads/*/chunk?*',interrupt)
            page.reload();expect(page.locator('#compose')).to_be_visible();page.get_by_role('button',name='草稿箱',exact=True).click();page.get_by_role('button',name='浏览器自动保存',exact=False).click();page.get_by_role('button',name='编辑',exact=True).click()
            expect(page.get_by_role('heading',name='未完成附件上传')).to_be_visible();page.get_by_label('选择原始文件 resume.bin').set_input_files(file)
            expect(page.locator('#detail [role=status]')).to_contain_text('附件已保存',timeout=15000)
            page.get_by_role('button',name='查看 / 管理附件',exact=True).click();expect(page.get_by_role('link',name='resume.bin',exact=True)).to_be_visible()
            page.get_by_label('正文',exact=True).fill('提交前内容');page.get_by_role('button',name='保存并提交审核',exact=True).click();expect(page.locator('#detail')).to_contain_text('待审核');expect(page.locator('#detail pre').first).to_have_text('提交前内容')
            # Mock only IM HTTP responses; existing Email login and other workspace features stay real.
            # The production Bridge/Email permission contract is independently exercised by their joint CI.
            expect(page.get_by_role('button',name='即时通信',exact=True)).to_have_count(0)
            sent=[];grants=[];grant_attempts=[]
            snapshot={'revision':7,'legacy':True}
            peer={'platform':'escargot','address':'peer@example.invalid'}
            def im_response(route):
                import json
                path=route.request.url.split('/api/im/',1)[1]
                status=200
                if path=='status':result={'enabled':True}
                elif path=='contacts':result={'contacts':[peer]}
                elif path=='history':result={'incoming':[{'id':1,'nickname':'Peer','body':'<script>test</script>','created_at':'2026-01-01 00:00:00'}],'outgoing':[{'job':7,'body':x['body'],'status':'pending','created_at':'2026-01-01 00:00:01'} for x in sent]}
                elif path=='send':
                    sent.append(route.request.post_data_json);result={'job':7,'status':'pending'};status=202
                elif path=='admin/users':result={'users':[{'id':1,'name':'admin','active':1}]}
                elif path=='admin/contacts':
                    result={'contacts':[dict(peer,enabled=True)]}
                    if not snapshot['legacy']:result['revision']=snapshot['revision']
                elif path=='admin/grant':
                    payload=route.request.post_data_json
                    grant_attempts.append(payload)
                    revision=payload.get('expected_revision')
                    if type(revision) is not int or not 0<=revision<=9007199254740991:
                        status=422;result={'detail':'Invalid revision'}
                    elif revision!=snapshot['revision']:
                        status=409;result={'detail':'Stale grant revision'}
                    else:
                        grants.append(payload);snapshot['revision']+=1;result={'updated':True}
                else:raise AssertionError(path)
                route.fulfill(status=status,content_type='application/json',body=json.dumps(result))
            page.route('**/api/im/**',im_response)
            page.reload()
            page.get_by_role('button',name='即时通信',exact=True).click()
            page.get_by_role('button',name='Escargot · peer@example.invalid',exact=True).click()
            expect(page.locator('#im-history')).to_contain_text('<script>test</script>')
            assert page.locator('#im-history script').count()==0
            page.get_by_label('即时消息',exact=True).fill('测试即时消息')
            page.get_by_role('button',name='发送消息',exact=True).click()
            expect(page.locator('#im-history')).to_contain_text('排队中')
            assert sent==[dict(peer,body='测试即时消息')]
            page.get_by_role('button',name='‹ 返回列表',exact=True).click()
            page.get_by_role('button',name='管理即时通信权限',exact=True).click()
            expect(page.get_by_role('heading',name='管理即时通信权限',exact=True)).to_be_visible()
            # Old responses must fail closed; never render an actionable form.
            expect(page.locator('.im-admin')).to_contain_text('即时通信授权版本不可用')
            expect(page.get_by_role('button',name='保存即时通信权限',exact=True)).to_have_count(0)
            assert grant_attempts==[]
            snapshot['legacy']=False
            page.get_by_role('button',name='‹ 返回列表',exact=True).click()
            page.get_by_role('button',name='管理即时通信权限',exact=True).click()
            expect(page.locator('#im-grant-user')).to_be_visible()
            expect(page.get_by_role('combobox',name='Email 用户',exact=True)).to_have_count(1)
            expect(page.get_by_role('combobox',name='即时通信联系人',exact=True)).to_have_count(1)
            expect(page.get_by_role('combobox',name='权限操作',exact=True)).to_have_count(1)
            expect(page.locator('#im-grant-user option[value="1"]')).to_have_count(1)
            page.get_by_label('Email 用户',exact=True).select_option('1')
            page.get_by_label('即时通信联系人',exact=True).select_option('0')
            save=page.get_by_role('button',name='保存即时通信权限',exact=True)
            refresh=page.get_by_role('button',name='刷新授权页面',exact=True)
            save.click()
            expect(page.locator('.im-admin [role=status]')).to_contain_text('授权已保存')
            assert grants==[dict(peer,user_id=1,allowed=True,expected_revision=7)]
            expect(save).to_be_disabled()
            expect(refresh).to_be_enabled()
            refresh.click()
            expect(page.get_by_label('Email 用户',exact=True)).to_have_value('')
            page.get_by_label('Email 用户',exact=True).select_option('1')
            page.get_by_label('即时通信联系人',exact=True).select_option('0')
            page.get_by_label('权限操作',exact=True).select_option('revoke')
            # Another owner action changes the revision after this form opens.
            snapshot['revision']+=1
            with page.expect_response(lambda r:r.url.endswith('/api/im/admin/grant') and r.request.method=='POST') as rejected:
                save.click()
            assert rejected.value.status==409
            expect(page.locator('.im-admin [role=status]')).to_contain_text('授权状态已变化')
            expect(save).to_be_disabled()
            expect(refresh).to_be_enabled()
            assert grant_attempts==[dict(peer,user_id=1,allowed=True,expected_revision=7),
                                   dict(peer,user_id=1,allowed=False,expected_revision=8)]
            assert len(grants)==1
            refresh.click()
            expect(page.get_by_label('Email 用户',exact=True)).to_have_value('')
            page.get_by_label('Email 用户',exact=True).select_option('1')
            page.get_by_label('即时通信联系人',exact=True).select_option('0')
            page.get_by_label('权限操作',exact=True).select_option('revoke')
            save.click()
            expect(page.locator('.im-admin [role=status]')).to_contain_text('权限已撤销')
            expect(save).to_be_disabled()
            assert grants==[dict(peer,user_id=1,allowed=True,expected_revision=7),
                            dict(peer,user_id=1,allowed=False,expected_revision=9)]
            assert grant_attempts==[grants[0],dict(peer,user_id=1,allowed=False,expected_revision=8),grants[1]]
            assert not errors,errors
            browser.close();print('Chromium: policy editor, rule editor, debounced autosave, navigation flush, submit flush and browser upload resume and IM send/grant/revoke passed')
    finally:srv.terminate();srv.wait(timeout=10)
