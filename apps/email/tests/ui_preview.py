"""Render and exercise the actual frontend using synthetic responses. No live mailbox or HTTP server."""
from pathlib import Path
import base64, json, sys
from playwright.sync_api import sync_playwright, expect
ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT/'static'
OUT = Path(sys.argv[1]) if len(sys.argv)>1 else ROOT/'ui-preview'
OUT.mkdir(parents=True,exist_ok=True)
html=(STATIC/'index.html').read_text()
logo='data:image/png;base64,'+base64.b64encode((STATIC/'skyski.png').read_bytes()).decode()
html=html.replace('/static/skyski.png',logo).replace('<link rel="stylesheet" href="/static/style.css?v=0.9.7">','<style>'+ (STATIC/'style.css').read_text()+'</style>')
html=html.replace('<script src="/static/layout.js?v=0.9.4" defer></script><script src="/static/preferences.js?v=0.9.7" defer></script><script src="/static/app.js?v=0.9.7" defer></script>','')
mock=r'''
const demoSubjects=['项目资料及进度更新','账户信息变更申请','服务反馈与建议','发票与报销咨询','文件提交确认','补充资料说明','合同附件更新通知','系统维护通知'];
const demoPeople=['李明 <liming@example.com>','王丽 <wangli@example.com>','陈强 <chenqiang@example.com>','李娜 <lina@example.com>','张伟 <zhangwei@example.com>','刘洋 <liuyang@example.com>','周敏 <zhoumin@example.com>','系统通知 <notice@example.com>'];
const demoRows=demoSubjects.map((subject,i)=>({id:i+1,subject,sender:demoPeople[i],stamp:1796091960-i*5400,providers:i%3===0?'gmail,outlook':i%3===1?'outlook':'gmail',copies:i%3===0?2:1,status:i===5?'done':i>=6?'archived':'open',seen:i>=4,owner:i===0?1:i===3?2:null,owner_name:i===0?'管理员':i===3?'王丽':null,tags:i===0?'项目管理':'',rule_priority:i===3?'high':null}));
const demoBody=`各位同事：\n\n以下是本项目的最新资料及进度更新，请查收确认：\n\n• 项目资料包（包含需求文档、设计稿及方案说明）\n• 本周进度汇报（含任务完成情况与风险说明）\n• 下一阶段的工作计划\n\n如有问题或需要进一步讨论，请在本邮件下回复，我们将在今天的项目例会上统一沟通。\n\n谢谢！\n\n李明\n产品部`;
const demoFiles=[{name:'项目需求文档.docx',size:8598323},{name:'项目方案说明.pdf',size:12897485},{name:'本周进度汇报.xlsx',size:4508877}];
const demoUsers=[{id:1,name:'管理员',role:'admin'},{id:2,name:'王丽',role:'supervisor'}];
const demoDraft={id:12,subject:'Re: 项目资料及进度更新',body:'您好，已收到项目资料，谢谢。',state:'editing',revision:2,provider:'gmail',recipient:'liming@example.com',owner:1,owner_name:'管理员',origin:'human',message_id:1,events:[],versions:[],attachments:[{id:9,name:'回复说明.txt',size:48}]};
window.fetch=async (url,opts={})=>{const path=String(url).replace(/^\/api/,'');let value;
 if(path==='/me')value=demoUsers[0];
 else if(path==='/accounts')value={gmail:{address:'team@example.com',state:'ok',configured:true},outlook:{address:'team@outlook.example',state:'ok',configured:true}};
 else if(path==='/users')value=demoUsers;
 else if(path.startsWith('/messages?')){const params=new URLSearchParams(path.split('?')[1]),q=params.get('q')||'',status=params.get('status');value=demoRows.filter(m=>(m.subject+' '+m.sender).includes(q)&&(status==='all'||(status==='mine'?m.owner===1&&m.status==='open':m.status===status)))}
 else if(/^\/messages\/\d+\/action$/.test(path)){const row=demoRows[Number(path.split('/')[2])-1],act=JSON.parse(opts.body).action;if(act==='archive')row.status='archived';else if(act==='restore')row.status='open';else return new Response('{}',{status:400});value={ok:true}}
 else if(/^\/messages\/\d+$/.test(path)){const row=demoRows[Number(path.split('/').at(-1))-1];if(!row)return new Response('{}',{status:404});row.seen=true;value={...row,owner:row.owner,reply_to:row.sender.match(/<(.+)>/)[1],body:row.id===1?demoBody:'您好，\n\n请查收相关信息，谢谢。',sources:row.providers.split(',').map(provider=>({provider})),tags:row.id===1?['项目管理']:[],attachments:row.id===1?demoFiles:[],audit:[{ts:row.stamp,actor:'系统',action:'receive',detail:'Gmail'},{ts:row.stamp+10,actor:'管理员',action:'view'}]}}
 else if(path==='/workflow')value={ai_ready:true};
 else if(/^\/messages\/\d+\/ai$/.test(path))value={state:'done',category:'project',category_label:'项目管理',priority:'normal',summary:'发件人提交了项目资料、进度汇报和下一阶段计划，希望团队确认并在例会上沟通。'};
 else if(path.startsWith('/drafts?'))value=path.endsWith('=1')?[demoDraft]:[];
 else if(path==='/drafts')value=[demoDraft,{...demoDraft,id:13,state:'pending',subject:'待审核：项目资料',owner:2,owner_name:'王丽'}];
 else if(path==='/drafts/12')value=demoDraft;
 else if(path==='/drafts/12/uploads')value=[];
 else if(path.includes('preview_page='))value={kind:'text',text:'模拟预览内容（非真实附件）',pages:1,cached:true};
 else if(path==='/rules')value=[];
 else if(path==='/ai-policy')value={revision:1,categories:[{key:'other',label:'其他',description:'其他邮件'}]};
 else return new Response(JSON.stringify({detail:'模拟接口未实现：'+path}),{status:404,headers:{'Content-Type':'application/json'}});
 return new Response(JSON.stringify(value),{status:200,headers:{'Content-Type':'application/json'}})
};
'''
html=html.replace('</body>', '<script>'+mock+'</script><script>'+(STATIC/'layout.js').read_text()+'</script><script>'+(STATIC/'preferences.js').read_text()+'</script><script>'+(STATIC/'app.js').read_text()+'</script></body>')
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path='/usr/bin/chromium',args=['--no-sandbox'])
    page=browser.new_page(viewport={'width':1440,'height':900},device_scale_factor=1,locale='zh-CN',timezone_id='Asia/Shanghai')
    errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    page.set_content(html);expect(page.locator('#list .mailrow')).to_have_count(5)
    expect(page.locator('#listpane')).to_be_visible();expect(page.locator('#attachment-pane')).to_be_hidden()
    page.screenshot(path=str(OUT/'Skyski-inbox.png'))
    assert page.locator('#nav button').count()==5
    assert page.locator('#inbox-filters button').all_text_contents()==['全部邮件','待处理','我的任务','待审核','已处理','归档']
    for label,count in [('全部邮件',8),('我的任务',1),('待审核',1),('已处理',1),('归档',2),('待处理',5)]:
        page.locator('#inbox-filters').get_by_role('button',name=label,exact=True).click()
        expect(page.locator('#list .mailrow')).to_have_count(count)
        expect(page.locator('#nav button[data-mode=open]')).to_have_attribute('aria-current','page')
        expect(page.locator('#inbox-filters').get_by_role('button',name=label,exact=True)).to_have_attribute('aria-pressed','true')
    page.locator('#inbox-filters').get_by_role('button',name='全部邮件',exact=True).click();expect(page.locator('#list .mailrow')).to_have_count(8)
    page.screenshot(path=str(OUT/'Skyski-inbox-all.png'))
    page.locator('#inbox-filters').get_by_role('button',name='待处理',exact=True).click();expect(page.locator('#list .mailrow')).to_have_count(5)
    page.get_by_role('button',name='项目资料及进度更新',exact=True).click()
    expect(page.locator('.message-body')).to_contain_text('下一阶段的工作计划');expect(page.locator('#listpane')).to_be_hidden();expect(page.locator('#attachment-pane')).to_be_hidden();expect(page.locator('#attachment-count')).to_have_text('3');expect(page.locator('.assist-section')).to_be_visible()
    expect(page.get_by_role('button',name='移至垃圾箱',exact=True)).to_have_count(0)
    expect(page.get_by_role('button',name='归档',exact=True)).to_be_visible()
    page.screenshot(path=str(OUT/'Skyski-reading.png'))
    page.get_by_role('button',name='归档',exact=True).click();expect(page.get_by_role('button',name='取消归档',exact=True)).to_be_visible()
    page.get_by_role('button',name='取消归档',exact=True).click();expect(page.get_by_role('button',name='归档',exact=True)).to_be_visible()
    page.locator('#attachment-toggle').click();expect(page.locator('#attachment-pane')).to_be_visible();expect(page.locator('.message-body')).to_be_visible();expect(page.get_by_role('link',name='项目需求文档.docx',exact=True)).to_be_visible()
    page.screenshot(path=str(OUT/'Skyski-attachments.png'))
    page.get_by_role('button',name='在线预览').first.click();expect(page.locator('dialog')).to_contain_text('模拟预览内容');page.get_by_role('button',name='关闭',exact=True).click()
    page.locator('#list-toggle').click();expect(page.locator('#listpane')).to_be_visible();expect(page.locator('#attachment-pane')).to_be_visible();expect(page.locator('.message-body')).to_be_visible()
    page.get_by_role('button',name='账户信息变更申请',exact=True).click();expect(page.locator('.mail-title')).to_have_text('账户信息变更申请');expect(page.locator('#listpane')).to_be_hidden();expect(page.locator('#attachment-pane')).to_be_hidden();expect(page.locator('#attachment-count')).to_have_text('0')
    page.locator('#search').fill('项目资料');page.locator('#searchform button').click();expect(page.locator('#listpane')).to_be_visible();expect(page.locator('#list .mailrow')).to_have_count(1)
    page.get_by_role('button',name='草稿箱',exact=True).click();page.get_by_role('button',name='Re: 项目资料及进度更新',exact=False).click();expect(page.locator('#detail')).to_contain_text('已收到项目资料');expect(page.locator('#attachment-count')).to_have_text('1');expect(page.locator('#attachment-pane')).to_be_hidden();page.get_by_role('button',name='编辑',exact=True).click();expect(page.get_by_label('正文',exact=True)).to_have_value('您好，已收到项目资料，谢谢。');page.get_by_role('button',name='查看 / 管理附件').click();expect(page.get_by_role('link',name='回复说明.txt',exact=True)).to_be_visible()
    page.locator('.account-menu summary').click();page.get_by_role('button',name='AI 分类规则',exact=True).click();expect(page.get_by_role('heading',name='自定义 AI 分类规则')).to_be_visible();expect(page.locator('#attachment-count')).to_have_text('0')
    page.locator('.account-menu summary').click();page.get_by_role('button',name='邮件自动处理规则',exact=True).click();expect(page.get_by_role('heading',name='新建邮件处理规则')).to_be_visible()
    assert not errors,errors
    mobile=browser.new_page(viewport={'width':390,'height':844},device_scale_factor=1,locale='zh-CN',timezone_id='Asia/Shanghai');mobile.set_content(html);expect(mobile.locator('#list .mailrow')).to_have_count(5);mobile.get_by_role('button',name='项目资料及进度更新',exact=True).click();expect(mobile.locator('.message-body')).to_be_visible();expect(mobile.locator('#listpane')).to_be_hidden();mobile.locator('#attachment-toggle').click();expect(mobile.locator('#attachment-pane')).to_be_visible();mobile.locator('#attachment-toggle').click();mobile.locator('#list-toggle').click();expect(mobile.locator('#listpane')).to_be_visible();expect(mobile.locator('.reading-column')).to_be_hidden();browser.close()
print('Chromium actual frontend with mocked fetch: initial layout, reading, independent toggles, attachment count/preview, next selection, search, draft/editor, inbox filters, nested settings and mobile layout passed.')
