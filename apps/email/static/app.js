'use strict';
const $=id=>document.getElementById(id), E=(tag,text='',cls='')=>{const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e};
let me=null,mode='open',selected=null,accounts={},busy=false,activeEditor=null,viewEpoch=0,listEpoch=0,mailIds=[];
const layout=window.inboxLayout;
const mailModes=['open','mine','done','archived','all'];
const inboxFilters=[['all','全部邮件'],['open','待处理'],['mine','我的任务'],['review','待审核'],['done','已处理'],['archived','归档']];
const inboxModes=inboxFilters.map(([k])=>k);
function updateNavigation(k){layout?.active(inboxModes.includes(k)?'open':k);const filters=$('inbox-filters');filters.hidden=!inboxModes.includes(k);for(const b of filters.querySelectorAll('button')){const yes=b.dataset.filter===k;b.classList.toggle('active',yes);b.setAttribute('aria-pressed',String(yes))}}
const statusLabel=s=>({open:'待处理',done:'已处理',archived:'已归档'})[s]||s;
function filePanel(d){if(layout)return layout.fileRoot();let e=E('section');d.append(e);return e}
function backButton(){return button('‹ 返回列表',()=>layout?.list(true))}
function readLayout(key){layout?.read(key)}
function listCount(n){if(layout)$('listcount').textContent='共 '+n+(mailModes.includes(mode)?' 封':' 项')}
function emptyReading(){let box=E('div','','empty-reading');box.append(E('h2','请选择邮件'),E('p','从左侧列表选择一封邮件，开始阅读或处理。'));return box}
function sourceTag(p){return E('span',pn(p),'tag '+p)}
const states={open:'待处理 / 收件箱',mine:'我的任务',drafts:'草稿箱',review:'待审核',out:'发件记录',done:'已处理',archived:'已归档（本地）',all:'全部邮件',audit:'操作记录',users:'用户管理',im:'即时通信',policy:'AI 分类规则',rules:'邮件自动处理规则'};
const actNames={template_create:"创建邮件模板",template_edit:"修改邮件模板",template_disable:"停用邮件模板",template_select:"选用邮件模板",browser_upload_start:'开始浏览器分片上传',browser_upload_cancel:'取消浏览器上传',preview_cache_clear:'清理预览缓存',attachment_preview:'预览收件附件',draft_attachment_preview:'预览草稿附件',outgoing_attachment_preview:'预览发件附件',outlook_remote_draft:'创建 Outlook 远端草稿',outlook_upload_resume:'继续 Outlook 附件上传',send_upload_paused:'附件上传暂停',draft_attachment_forward:'继承原邮件附件',draft_attachment_add:'添加发件附件',draft_attachment_remove:'移除发件附件',draft_attachment_download:'下载草稿附件',outgoing_attachment_download:'下载发件附件',ai_policy_edit:'修改 AI 分类规则',rule_create:'创建规则',rule_edit:'修改规则',rule_delete:'删除规则',rule_apply:'自动执行规则',draft_create:'创建草稿',draft_edit:'保存修改',draft_submit:'提交审核',draft_approve:'审核通过',draft_reject:'审核退回',draft_withdraw:'撤回审核',draft_adopt:'接管草稿',draft_dispatch:'提交发件',draft_discard:'废弃草稿',ai_request:'请求AI分析',ai_start:'AI开始分析',ai_classify:'AI分类',ai_error:'AI分析失败',receive:'接收',merge:'去重合并',view:'查看',claim:'领取',assign:'分配',note:'内部留言',done:'完成',archive:'本地归档',trash:'旧版移至垃圾箱',legacy_trash_archive:'旧版垃圾箱迁入归档',restore:'恢复待处理',release:'释放',send_start:'开始发送',send_accepted:'邮箱接受发件请求',send_unknown:'发件结果待核实',send_resolve:'主管核实发件',attachment_download:'下载附件',login:'登录',logout:'退出',im_grant:'即时通信授权',im_revoke:'即时通信撤权',user_create:'创建用户',user_disable:'停用账户',user_enable:'启用账户',user_password_reset:'重置密码',password_change:'修改密码',totp_enable:'启用二步验证',totp_disable:'关闭二步验证',totp_recovery_refresh:'更新恢复码',account_authorize:'邮箱授权'};
const pn=p=>p==='gmail'?'Gmail':'Outlook';const dt=t=>t?new Date(t*1000).toLocaleString():'未知时间';const manager=()=>me.role!=='agent';
async function api(path,method='GET',body,signal){let r=await fetch('/api'+path,{method,signal,headers:{'Content-Type':'application/json','X-Inbox-Request':'1'},body:body===undefined?undefined:JSON.stringify(body)});if(!r.ok){let j=await r.json().catch(()=>({}));let e=Error(typeof j.detail==='string'?j.detail:'请求失败 '+r.status);e.status=r.status;throw e}return r.json()}
function notice(s){$('notice').textContent=s;setTimeout(()=>{if($('notice').textContent===s)$('notice').textContent=''},6500)}
function button(t,f,cls=''){let b=E('button',t,cls);b.type='button';b.onclick=async()=>{try{await f()}catch(e){notice(e.message)}};return b}
function field(root,label,value='',tag='input'){let l=E('label',label),el=E(tag);el.value=value;l.append(el);root.append(l);return el}
// Header fields wrap visually, while their stored values remain single-line.
function singleLineHeader(value){return String(value??'').replace(/\r\n|[\r\n]/g,' ')}
function fitHeaderField(el){if(!el.style||!el.isConnected)return;el.style.height='auto';el.style.height=(el.scrollHeight+el.offsetHeight-el.clientHeight)+'px'}
// Native field-sizing follows value, wrapping and font changes without touching text.
 // Older browsers use a measured fallback scoped to the current editor/dialog.
function mountBodySizing(el){
 el.className='mail-body-field';
 if(!el.style||!el.isConnected)return {fit(){},close(){}};
 if(typeof CSS!=='undefined'&&CSS.supports('field-sizing','content'))return {fit(){},close(){}};
 el.style.fieldSizing='fixed';
 let observer=null,closed=false,lastWidth=0,lastFont='',lastValue=null;
 function fit(){
   if(closed||!el.isConnected||!el.clientWidth)return;
   const width=el.clientWidth,font=getComputedStyle(el).font;
   if(width===lastWidth&&font===lastFont&&el.value===lastValue)return;
   lastWidth=width;lastFont=font;lastValue=el.value;
   fitHeaderField(el);
 }
 el.addEventListener('input',fit);
 if(typeof ResizeObserver!=='undefined'){
   observer=new ResizeObserver(fit);
   observer.observe(el.parentElement);
 }
 window.addEventListener('resize',fit);
 document.fonts?.ready.then(()=>{lastFont='';fit()});
 fit();
 return {fit,close(){closed=true;observer?.disconnect();el.removeEventListener('input',fit);window.removeEventListener('resize',fit)}};
}
function headerField(root,label,value,limit){let el=field(root,label,singleLineHeader(value),'textarea');el.className='mail-header-field';el.rows=1;el.wrap='soft';el.maxLength=limit;el.setAttribute('aria-label',label);el.addEventListener('keydown',e=>{if(e.key==='Enter'&&!e.isComposing)e.preventDefault()});return el}
function normalizeHeaderField(el){const value=singleLineHeader(el.value);if(value!==el.value){const pos=el.selectionStart;el.value=value;if(typeof pos==='number')el.setSelectionRange(pos,pos)}fitHeaderField(el)}

let authMode=null,imEnabled=false,imContact=null,imHistoryEpoch=0;
async function boot(){authMode=await api('/auth-mode');try{me=await api('/me')}catch(e){me=null;if(authMode.mode==='sso'&&e.status===401){try{await api('/sso','POST',{});me=await api('/me')}catch(err){notice(err.message)}}} $('login').hidden=!!me;$('workspace').hidden=!me;$('logout').hidden=!me;const roleName=me?({admin:'管理员',supervisor:'主管',agent:'处理人员'}[me.role]||me.role):'';$('who').textContent=me?(me.name===roleName?me.name:me.name+' · '+roleName):'';layout?.loggedIn(!!me&&!me.must_change_password);window.SkyskiUI?.setUser(me?.id??null);stopEvents();$('verifyform').hidden=true;$('loginform').hidden=!!me||authMode.mode==='sso';$('sso-note').hidden=authMode.mode!=='sso'||!!me;$('logout').textContent=authMode.mode==='sso'?'返回管理中心':'退出';$('forced-password').hidden=!me?.must_change_password;if(!me)return;if(me.must_change_password){$('login').hidden=false;$('workspace').hidden=true;return}let nav=$('nav');nav.replaceChildren();imEnabled=!!(await api('/im/status').catch(()=>({enabled:false}))).enabled;if(mode==='im'&&!imEnabled)mode='open';for(let k of ['open','drafts','out',...(imEnabled?['im']:[]),'audit','users']){if((k==='audit'&&!manager())||(k==='users'&&me.role!=='admin'))continue;let v=({open:'收件箱',out:'已发送'})[k]||states[k];let b=button(v,()=>switchTo(k==='open'?(inboxModes.includes(mode)?mode:'open'):k));layout?.decorateNav(b,k,v);nav.append(b)}let filters=$('inbox-filters');filters.replaceChildren();for(let [k,label] of inboxFilters){let b=button(label,()=>switchTo(k));b.dataset.filter=k;filters.append(b)}$('advanced-settings').hidden=me.role!=='admin';$('automation-links').replaceChildren();if(me.role==='admin'){for(let [k,label] of [['policy','AI 分类规则'],['rules','邮件自动处理规则']]){$('automation-links').append(button(label,async()=>{await switchTo(k);if(mode===k)document.querySelector('.account-menu').open=false}))}}updateNavigation(mode);await loadAccounts();await loadList();startEvents();const link=new URLSearchParams(location.search),mid=Number(link.get('mail')),uid=Number(link.get('account'));if(mid>0&&uid===me.id){history.replaceState(null,'',location.pathname);await openNotifiedMail(mid)}}
async function loadAccounts(){accounts=await api('/accounts');let a=$('accounts');a.replaceChildren();for(let p of ['gmail','outlook']){let v=accounts[p];a.append(E('strong',pn(p)+(p==='gmail'?'（默认）':'')),E('div',v.address||'未连接','muted'),E('div',({ok:'同步正常',error:'同步异常',not_connected:'未同步'}[v.state]||v.state)+(v.error?' · '+v.error:''),'muted'));if(me.role==='admin'&&v.configured){let l=E('a',v.address?'重新授权':'连接邮箱');l.href='/oauth/'+p+'/start';a.append(l)}}}
async function switchTo(k){
 if(!await leaveEditor())return;++viewEpoch;mode=k;selected=null;imContact=null;++imHistoryEpoch;layout?.reset();updateNavigation(k);$('detail').replaceChildren(emptyReading());if(layout)delete $('detail').dataset.view;await loadList();if(mode!==k)return;if(k==='policy')await showPolicy();if(k==='rules')await showRuleForm();
}
async function loadList(){
 if(!me)return;const k=mode,ticket=++listEpoch,valid=()=>ticket===listEpoch&&mode===k;const l=$('list');$('viewtitle').textContent=inboxModes.includes(k)?'统一收件箱':states[k];updateNavigation(k);
 if(k==='im'){await loadIMList(l,valid);return}
 if(k==='policy'){l.replaceChildren(E('p','仅管理员可修改。新任务使用最新分类规则；历史结果保持原分类名称。','muted list-empty'));if(layout)$('listcount').textContent='';return}
 if(k==='rules'){let rows=await api('/rules');if(!valid())return;l.replaceChildren(button('新建处理规则',()=>showRuleForm(),'primary'));for(let r of rows)l.append(button((r.enabled?'启用':'停用')+' · '+r.order+' · '+r.name+' · '+(r.phase==='ai'?'AI 分析后':'收件时'),()=>showRuleForm(r),'mailrow'));listCount(rows.length);return}
 if(k==='drafts'||k==='review'){let rows=await api('/drafts');if(!valid())return;rows=rows.filter(x=>k==='review'?x.state==='pending':x.state!=='discarded');l.replaceChildren();for(let x of rows)l.append(button((x.subject||'（无主题）')+' · '+draftState(x)+' · '+(x.owner_name||'待领取')+(x.origin==='ai'?' · AI':''),()=>showDraft(x.id),'mailrow'));listCount(rows.length);return}
 if(k==='out'){let rows=await api('/outgoing');if(!valid())return;l.replaceChildren();for(let o of rows)l.append(button(o.subject+' · '+pn(o.provider)+' · '+o.status,()=>showOut(o),'mailrow'));listCount(rows.length);return}
 if(k==='audit'){let rows=await api('/audit');if(!valid())return;l.replaceChildren(...rows.map(log));listCount(rows.length);return}
 if(k==='users'){let rows=await api('/admin/users');if(!valid())return;l.replaceChildren();if(me.mfa_mode!=='sso')l.append(button('新建用户',()=>showUsers(true),'primary'));else l.append(E('p','登录账户由 Console 统一管理。','muted'));for(const u of rows)l.append(button(u.name+' · '+roleText(u.role)+' · '+(u.active?'启用':'停用'),()=>showAccount(u),'mailrow'));listCount(rows.length);if(!$('detail').querySelector('.user-management')){showUsers();layout?.list(true)}return}
 let rows=await api('/messages?status='+k+'&q='+encodeURIComponent($('search').value));if(!valid())return;mailIds=rows.map(m=>m.id);l.replaceChildren();listCount(rows.length);
 for(let m of rows){let b=button('',()=>showMail(m.id,true),'mailrow'+(m.seen?'':' unread')+(selected===m.id?' selected':''));b.setAttribute('aria-label',m.subject||'（无主题）');if(selected===m.id)b.setAttribute('aria-current','true');
  let meta=E('div','','mail-meta');meta.append(E('span',m.sender),E('span',m.stamp?new Date(m.stamp*1000).toLocaleDateString():'未知时间'));let tags=E('div','','mail-badges');for(let p of (m.providers||'').split(',').filter(Boolean))tags.append(sourceTag(p));if(m.copies>1)tags.append(E('span','合并 '+m.copies+' 份','tag'));if(m.status)tags.append(E('span',statusLabel(m.status),'tag '+(m.status==='done'?'done':'status')));tags.append(E('span',m.owner_name||'未领取','owner'));b.append(E('strong',m.subject||'（无主题）'),meta,tags);if(m.tags||m.rule_priority)b.append(E('span',[m.tags,m.rule_priority?'优先级 '+priorityLabel(m.rule_priority):''].filter(Boolean).join(' · '),'muted'));l.append(b)}
 if(!rows.length)l.append(E('p','暂无邮件','muted list-empty'));
}
function log(r){return E('div',dt(r.ts)+' · '+r.actor+' · '+(actNames[r.action]||r.action)+(r.message_id?' #'+r.message_id:'')+(r.detail?' · '+r.detail:''),'audit')}
async function showMail(id,mark=false){
 if(!await leaveEditor())return;const epoch=++viewEpoch;selected=id;const current=()=>selected===id&&viewEpoch===epoch;
 let [m,users]=await Promise.all([api('/messages/'+id),api('/users')]);if(!current())return;let d=$('detail');readLayout('mail:'+id);if(mark)layout?.list(false);
 const owner=users.find(u=>u.id===m.owner)?.name||m.owner||'未领取';
 let a=E('div','','read-toolbar');a.append(backButton());let change=async(action,extra={})=>{await api('/messages/'+id+'/action','POST',{action,...extra});await loadList();if(current())await showMail(id)};
 if(m.status==='open'&&!m.owner)a.append(button('领取',()=>change('claim')));
 if(m.owner===me.id&&m.status==='open')a.append(button('回复',()=>editor(m,true),'primary'),button('转发',()=>editor(m,false)),button('释放',()=>change('release')));
 if(!m.owner||m.owner===me.id||manager()){if(m.status==='open')a.append(button('完成',()=>change('done')));if(m.status!=='archived')a.append(button('归档',()=>change('archive')));if(m.status!=='open')a.append(button(m.status==='archived'?'取消归档':'恢复待处理',()=>change('restore')))}
 if(manager()){let sel=E('select');sel.setAttribute('aria-label','分配负责人');let z=E('option','未分配');z.value='';sel.append(z);for(let u of users){let opt=E('option',u.name);opt.value=u.id;sel.append(opt)}sel.value=m.owner||'';a.append(sel,button('分配',()=>change('assign',{target:sel.value?Number(sel.value):null})))}
 a.append(E('span','','spacer'));let pos=mailIds.indexOf(id);if(pos>=0){a.append(E('span',`${pos+1} / ${mailIds.length}`,'muted'));const prevId=mailIds[pos-1],nextId=mailIds[pos+1];let prev=button('‹',()=>showMail(prevId,true)),next=button('›',()=>showMail(nextId,true));prev.title='上一封';next.title='下一封';prev.setAttribute('aria-label','上一封');next.setAttribute('aria-label','下一封');prev.disabled=pos===0;next.disabled=pos===mailIds.length-1;a.append(prev,next)}
 let meta=E('div','','message-meta'),sender=E('div');sender.append(E('strong',m.sender),E('p','回复地址：'+(m.reply_to||m.sender),'muted'));meta.append(E('span',(m.sender||'?').trim().charAt(0).toUpperCase(),'avatar'),sender,E('span',dt(m.stamp),'stamp'));
 let tags=E('div','','message-tags');for(let p of [...new Set(m.sources.map(s=>s.provider))])tags.append(sourceTag(p));for(let t of m.tags||[])tags.append(E('span',t,'tag'));if(m.rule_priority)tags.append(E('span','优先级：'+priorityLabel(m.rule_priority),'tag'));tags.append(E('span',statusLabel(m.status),'tag '+(m.status==='done'?'done':'status')),E('span','负责人：'+owner,'muted'));
 d.replaceChildren(a,E('h2',m.subject||'（无主题）','mail-title'),meta,tags,E('pre',m.body||'（无正文）','message-body'));
 let files=filePanel(d);attachmentList(files,m.attachments.map((x,i)=>({...x,i})),f=>'/api/messages/'+id+'/attachment/'+f.i);
 await showAssistance(d,m,epoch);if(!current())return;let notes=E('details','','notes-panel');notes.append(E('summary','内部留言与处理记录'));let n=field(notes,'内部留言','','textarea');notes.append(button('添加留言',()=>change('note',{note:n.value})),E('h3','处理记录'),...m.audit.map(log));d.append(notes);if(mark)await loadList();
}
const draftLabels={editing:'编辑中',pending:'待审核',approved:'已通过',rejected:'已退回',discarded:'已废弃',dispatched:'已提交发件'};
function draftState(d){return (draftLabels[d.state]||d.state)+(d.send_status?' · '+d.send_status:'')}
const aiStates={none:'未分析',queued:'排队中',running:'分析中',done:'已分析',error:'分析失败'};
async function showAssistance(root,m,epoch=viewEpoch){let [cfg,j,rows]=await Promise.all([api('/workflow'),api('/messages/'+m.id+'/ai'),api('/drafts?message_id='+m.id)]);if(selected!==m.id||epoch!==viewEpoch)return;let block=E('section','','assist-section');block.append(E('h3','AI 辅助处理'),E('p',aiStates[j.state]||j.state,'muted'));if(j.state==='done'){block.append(E('p','类别：'+(j.category_label||j.category)+' · 优先级：'+({low:'低',normal:'普通',high:'高'}[j.priority]||j.priority)),E('pre',j.summary))}if(j.error)block.append(E('p',j.error));if(cfg.ai_ready&&m.status==='open'&&(m.owner===me.id||manager())&&['none','error'].includes(j.state))block.append(button('AI 分析并生成建议',async()=>{if(!confirm('邮件发件人、主题及部分正文将传至配置的 AI 服务。继续？'))return;await api('/messages/'+m.id+'/ai','POST',{});await showMail(m.id)}));block.append(button('刷新 AI 状态',()=>showMail(m.id)));if(!cfg.ai_ready)block.append(E('p','AI 未启用或尚未配置','muted'));block.append(E('h3','关联草稿'));for(let x of rows)block.append(button((x.subject||'（无主题）')+' · '+draftState(x)+(x.origin==='ai'?' · AI':''),()=>showDraft(x.id)));root.append(block)}
async function editor(m=null,reply=false){if(!await leaveEditor())return;if(['users','rules','policy'].includes(mode)){mode='drafts';await loadList()}let provider='gmail';if(m&&!reply){let total=m.attachments.reduce((n,f)=>n+f.size,0);if(m.attachments.length>20||total>attachmentLimit('outlook'))throw Error('原附件超过系统容量或数量限制，无法完整转发；请下载并另行处理。');if(total>attachmentLimit('gmail')){if(!confirm('原附件超过 Gmail 上限，改用 Outlook 转发？'))return;provider='outlook'}}++viewEpoch;selected=null;renderDraftEditor({message_id:m?.id||null,provider,recipient:reply?m.reply_to:'',subject:m?(reply?(m.subject.toLowerCase().startsWith('re:')?'':'Re: '):'Fwd: ')+m.subject:'',body:m&&!reply?'\n\n---------- 转发邮件 ----------\n发件人：'+m.sender+'\n主题：'+m.subject+'\n\n'+m.body:'',reply})}
function newKey(){return Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,'0')).join('')}
async function leaveEditor(){
 let ed=activeEditor;if(!ed)return true;if(ed.submitting||ed.leaving)return false;
 ed.leaving=true;
 // Freeze the departing editor while its last save finishes. Without this, the
 // user can type into a form that is about to disappear or click Compose too early.
 const detail=$('detail'),attachments=$('attachment-content'),compose=$('compose');
 const wasInert=detail.inert,filesInert=attachments?.inert,composeDisabled=compose?.disabled;
 detail.inert=true;if(attachments)attachments.inert=true;if(compose)compose.disabled=true;
 try{await ed.flush();ed.close();return true}
 catch(e){notice(e.message);if(confirm('草稿尚未保存。确定放弃未保存的修改并离开？')){ed.close();return true}return false}
 finally{detail.inert=!!wasInert;if(attachments)attachments.inert=!!filesInert;if(compose)compose.disabled=!!composeDisabled;ed.leaving=false}
}
window.addEventListener('beforeunload',e=>{if((activeEditor?.dirty()||activeEditor?.submitting)){e.preventDefault();e.returnValue=''}});
const attachmentLimit=p=>p==='outlook'?25*1024*1024:20*1024*1024;
function fileSize(n){return n<1024?n+' B':n<1024*1024?(n/1024).toFixed(1)+' KiB':(n/1024/1024).toFixed(2)+' MiB'}
function attachmentList(root,files,url,remove=null){
  if(layout&&root===layout.fileRoot())layout.count(files.length);
  root.replaceChildren(E('p','附件（'+files.length+' 个，共 '+fileSize(files.reduce((s,f)=>s+f.size,0))+'）'));
  for(const f of files){let row=E('div','','attachmentrow'),link=E('a',f.name);link.href=url(f);row.append(link,E('span',' · '+fileSize(f.size),'muted'));row.append(button('在线预览',()=>showPreview(f.name,url(f))));if(layout&&root===layout.fileRoot()){let dl=E('a','下载','attachment-download');dl.href=url(f);dl.setAttribute('aria-label','下载 '+f.name);row.append(dl)}if(remove)row.append(button('移除',()=>remove(f)));root.append(row)}
}
async function showPreview(name,url){
  const dlg=E('dialog','','previewdialog'),head=E('div','','toolbar'),body=E('div'),nav=E('div','','toolbar');let page=1,loading=false;
  const close=button('关闭',()=>dlg.close()),download=E('a','下载原文件');download.href=url;head.append(E('strong',name),download,close);dlg.append(head,nav,body);document.body.append(dlg);dlg.addEventListener('close',()=>dlg.remove(),{once:true});dlg.showModal();
  async function load(n){if(loading)return;loading=true;body.replaceChildren(E('p','正在生成预览…'));nav.replaceChildren();try{const r=await fetch(url+'?preview_page='+n);const j=await r.json();if(!r.ok)throw Error(typeof j.detail==='string'?j.detail:'无法预览');page=n;if(j.kind==='image'){let img=E('img');img.src='data:image/png;base64,'+j.image;img.alt=name+' 第 '+page+' 页';body.replaceChildren(img);if(j.office_layout)body.prepend(E('p','LibreOffice 版式预览，字体及分页可能与 Microsoft Office 有差异，审核时请核对原文件。','muted'))}else{body.replaceChildren(E('pre',j.text));if(j.simplified)body.prepend(E('p','Office 简化文本预览，不保留原版式、图片和公式计算结果；请下载原文件核对。','muted'));if(j.truncated)body.append(E('p','仅显示前 256 KiB，请下载完整文件。','muted'))}if(j.cached)body.append(E('p','已使用服务器预览缓存','muted'));if(j.pages>1){let prev=button('上一页',()=>load(page-1)),next=button('下一页',()=>load(page+1));prev.disabled=page<=1;next.disabled=page>=j.pages;nav.append(prev,E('span','第 '+page+' / '+j.pages+' 页'+(j.total_pages>j.pages?'（仅预览前 100 页）':'')),next)}}catch(e){body.replaceChildren(E('p',e.message),E('p','仍可下载原文件。','muted'))}finally{loading=false}}
  await load(1);
}
// Confirmed-byte throughput, not socket throughput. Never count historical resumed bytes.
const uploadClock=()=>performance.now();
class UploadRate {
  constructor(){this.reset()}
  reset(){this.points=[];this.lastAdvance=null;this.key=null;this.total=null}
  sample(bytes,total,active,key='',now=uploadClock()){
    if(!active||!Number.isFinite(bytes)||!Number.isFinite(total)||bytes<0||total<=0||bytes>=total){this.reset();return null}
    let last=this.points.at(-1);
    if(this.key!==key||this.total!==total||!last||bytes<last.bytes||now<last.time){this.reset();this.key=key;this.total=total;this.points=[{bytes,time:now}];return {state:'estimating'}}
    if(bytes>last.bytes){this.points.push({bytes,time:now});this.lastAdvance=now}
    while(this.points.length>2&&this.points[1].time<=now-8000)this.points.shift();
    if(this.points.length>128)this.points.splice(1,this.points.length-128);
    if(now-(this.lastAdvance??this.points[0].time)>=5000)return {state:'stalled'};
    let first=this.points[0],elapsed=(now-first.time)/1000,delta=bytes-first.bytes;
    if(delta<=0||elapsed<0.2)return {state:'estimating'};
    let speed=delta/elapsed,eta=Math.ceil((total-bytes)/speed);
    return {state:'measured',speed,eta};
  }
}
function durationLabel(seconds){if(!Number.isFinite(seconds)||seconds<0)return '—';let n=Math.ceil(seconds);if(n<60)return n+' 秒';if(n<3600)return Math.floor(n/60)+' 分 '+n%60+' 秒';if(n<86400)return Math.floor(n/3600)+' 小时 '+Math.floor(n%3600/60)+' 分';return '超过 24 小时'}
function rateLabel(rate){if(!rate)return '实时速度：— · 预计剩余：—';if(rate.state==='stalled')return '实时速度：— · 预计剩余：—（暂未收到新分片确认）';if(rate.state!=='measured')return '实时速度：计算中… · 预计剩余：计算中…';return '实时速度：'+(rate.speed<1?'<1 B':fileSize(rate.speed>=1024?rate.speed:Math.round(rate.speed)))+'/s · 预计剩余：约 '+durationLabel(rate.eta)}
// Only server-confirmed byte offsets count toward progress. Retries repeat identical requests.
async function retryUpload(fn,onRetry=()=>{}){let last;for(let i=0;i<3;i++){try{return await fn()}catch(e){last=e;if(e.status&&e.status<500&&e.status!==429)throw e;if(i<2){onRetry();await new Promise(r=>setTimeout(r,500*(i+1)))}}}throw last}
async function uploadFile(did,revision,file,onProgress=()=>{},resume=null){
  if(!crypto.subtle)throw Error('附件续传需要 HTTPS 或 localhost 安全访问地址');
  let rate=new UploadRate(),job={name:file.name,received:0,size:file.size},phase='hash',timer=null;
  function report(){onProgress({...job,phase,rate:rate.sample(job.received,job.size,phase==='upload',job.id||'')})}
  report();
  try{
    let sha256=Array.from(new Uint8Array(await crypto.subtle.digest('SHA-256',await file.arrayBuffer())),x=>x.toString(16).padStart(2,'0')).join('');
    let base='/drafts/'+did+'/uploads';
    if(resume&&(resume.sha256!==sha256||resume.size!==file.size||resume.name!==file.name.normalize('NFC')))throw Error('请选择原始文件：文件名、大小及 SHA-256 必须一致');
    job=resume?await api(base+'/'+resume.id):await retryUpload(()=>api(base,'POST',{revision,name:file.name,size:file.size,sha256}));
    let path=base+'/'+job.id;
    phase='upload';report();timer=setInterval(report,1000);
    while(job.received<file.size){
      let offset=job.received,end=Math.min(offset+job.chunk_size,file.size),part=file.slice(offset,end);
      let next=await retryUpload(async()=>{let r=await fetch('/api'+path+'/chunk?offset='+offset,{method:'PUT',headers:{'Content-Type':'application/octet-stream','X-Inbox-Request':'1'},body:part});let j=await r.json().catch(()=>({}));if(!r.ok)throw Object.assign(Error(typeof j.detail==='string'?j.detail:'分片上传失败 '+r.status),{status:r.status});return j},()=>{phase='retry';report()});
      if(next.received<end||next.received>file.size)throw Error('服务器上传位置异常，请重新打开草稿');job=next;phase='upload';report();
    }
    clearInterval(timer);timer=null;phase='verify';report();
    let result=await retryUpload(()=>api(path+'/finish','POST',{revision}));phase='done';report();return result;
  }catch(e){phase='paused';report();throw e}finally{if(timer!==null)clearInterval(timer)}
}
function progressView(root,label,received,total,phase,rate=null){
  let msg=E('p',label,'muted'),bar=E('progress');bar.max=100;bar.setAttribute('aria-label',label);root.replaceChildren(msg,bar);
  if(received!=null&&total!=null){let pct=total===0?100:Math.min(100,Math.floor(received/total*100));bar.value=pct;msg.textContent=label+' · '+fileSize(received)+' / '+fileSize(total)+' ('+pct+'%)';}
  if(phase)root.append(E('p',phase,'muted'));
  if(rate||received!=null&&total!=null&&received<total)root.append(E('p',rateLabel(rate),'muted upload-rate'));
}
function renderOutgoingProgress(root,v,meter=null){
  let text=({preparing:'正在建立发件任务',new:'准备 Outlook 草稿',create:'创建 Outlook 草稿',upload:'上传 Outlook 附件（服务端已确认）',final:'附件上传完成，正在提交发件',cleanup:'清理旧远端草稿',accepted:'邮箱已接受发件请求',unmeasured:'正在提交邮件（接口不提供字节进度）'})[v.phase]||'发件进度';
  if(v.status==='upload_paused')text='上传暂停，可继续或重新上传';if(v.status==='unknown')text='发件结果待核实，禁止自动重发';if(v.status==='failed_confirmed')text='已确认未发送';
  let rate=meter?.sample(v.uploaded_bytes,v.total_bytes,v.phase==='upload'&&v.status==='sending',v.transfer_id||'')??null;
  progressView(root,text,v.uploaded_bytes,v.total_bytes,v.phase==='final'?'100% 仅表示附件上传完成，不代表邮件已送达。':'',rate);
}
function watchProgress(path,root,stopWhenDone=false){
  let stopped=false,timer=null,pending=false,last=null,lastAt=0,controller=null;const meter=new UploadRate();
  function stop(){stopped=true;if(timer!==null)clearInterval(timer);controller?.abort()}
  async function poll(){if(stopped||!root.isConnected){stop();return}if(pending){if(last&&uploadClock()-lastAt>=5000){meter.reset();progressView(root,'进度暂时无法获取，正在等待服务器…',last.uploaded_bytes,last.total_bytes,'速度及剩余时间暂不可用');}return}pending=true;controller=new AbortController();let timeout=setTimeout(()=>controller?.abort(),8000);
    try{let v=await api(path,'GET',undefined,controller.signal);if(stopped||!root.isConnected){stop();return}last=v;lastAt=uploadClock();renderOutgoingProgress(root,v,meter);if(stopWhenDone&&!['sending','preparing'].includes(v.status))stop()}
    catch(e){if(stopped||!root.isConnected){stop();return}meter.reset();progressView(root,'进度暂时无法获取，正在重新连接…',last?.uploaded_bytes,last?.total_bytes,'速度及剩余时间暂不可用')}
    finally{clearTimeout(timeout);pending=false;controller=null}
  }
  progressView(root,'正在获取发件进度…',null,null,'');timer=setInterval(poll,1000);poll();return stop;
}
const stationeryDefault={background:'#eef3f8',paper:'#ffffff',color:'#26364b',accent:'#285b83',font:'sans-serif',size:16,header:'',footer:'',background_image:'',header_image:''};
function decodeStationery(value){try{return {...stationeryDefault,...JSON.parse(value||'{}')}}catch{return {...stationeryDefault}}}
function stationeryPreview(text,value){if(!value)return E('pre',text,'template-preview');const s=decodeStationery(value),outer=E('div','','stationery-preview'),paper=E('div','','stationery-paper');outer.style.backgroundColor=s.background;if(/^data:image\/(png|jpeg);base64,[A-Za-z0-9+/=]+$/.test(s.background_image))outer.style.backgroundImage='url("'+s.background_image+'")';paper.style.backgroundColor=s.paper;paper.style.color=s.color;paper.style.fontFamily=s.font;paper.style.fontSize=s.size+'px';if(/^data:image\/(png|jpeg);base64,[A-Za-z0-9+/=]+$/.test(s.header_image)){let im=E('img');im.src=s.header_image;im.alt='页眉图片';paper.append(im)}let head=E('div',s.header,'stationery-letter-head'),foot=E('div',s.footer,'stationery-letter-foot');head.style.color=foot.style.color=s.accent;head.style.borderColor=foot.style.borderColor=s.accent;paper.append(head,E('div',text,'stationery-letter-body'),foot);outer.append(paper);return outer}
function stationeryDesigner(root,body,initial,onChange){let config=decodeStationery(initial),enabled=!!initial;const box=E('section','','stationery-designer'),toggle=checkField(box,'使用 HTML 邮件信纸',enabled),settings=E('div','','stationery-settings'),preview=E('div','','stationery-live'),controls=E('div','','stationery-controls');box.append(settings);settings.append(controls,preview);root.append(box);function value(){return enabled?JSON.stringify(config):''}function draw(){settings.hidden=!enabled;preview.replaceChildren(E('h4','邮件实时预览'),stationeryPreview(body.value,value()),E('p','背景图在部分客户端可能被隐藏，背景颜色将作为备用。','muted'));}function update(){draw();onChange?.(value())}toggle.onchange=()=>{enabled=toggle.checked;update()};for(let [key,label] of [['background','信纸背景颜色'],['paper','正文背景颜色'],['accent','强调颜色'],['color','文字颜色']]){let el=field(controls,label,config[key]);el.type='color';el.oninput=()=>{config[key]=el.value;update()}}let font=selectField(controls,'字体',[['sans-serif','无衬线'],['serif','衬线'],['monospace','等宽']],config.font),size=field(controls,'字号',config.size);size.type='number';size.min=12;size.max=28;font.onchange=()=>{config.font=font.value;update()};size.onchange=()=>{config.size=Math.max(12,Math.min(28,Number(size.value)||16));size.value=config.size;update()};for(let [k,label] of [['header','页眉文字'],['footer','页脚 / 签名']]){let f=field(controls,label,config[k]);f.maxLength=240;f.oninput=()=>{config[k]=f.value;update()}}for(let [k,label] of [['background_image','背景图片'],['header_image','页眉 / 插图']]){let line=E('div','','stationery-image-field'),f=field(line,label);f.type='file';f.accept='image/png,image/jpeg';let msg=E('span',config[k]?'已选择图片':'未选择图片','muted');line.append(msg,button('移除',()=>{config[k]='';f.value='';msg.textContent='未选择图片';update()}));controls.append(line);f.onchange=()=>{let file=f.files?.[0];if(!file)return;if(file.size>180*1024||!['image/png','image/jpeg'].includes(file.type)){notice('请选择 180 KB 内的 PNG 或 JPEG 图片');f.value='';return}let reader=new FileReader();reader.onload=()=>{let im=new Image();im.onload=()=>{if(Math.max(im.width,im.height)>1600){notice('图片最大 1600×1600');return}config[k]=reader.result;msg.textContent=file.name;update()};im.onerror=()=>notice('图片无法读取');im.src=reader.result};reader.readAsDataURL(file)}}body.addEventListener('input',draw);draw();return {value,draw}}

async function openTemplates(ctx){
  const {x,sub,body,ed,schedule,getStationery,setStationery}=ctx;
  if(activeEditor!==ed||ed.submitting||ed.leaving)return;
  if(document.querySelector('.template-dialog'))return;
  const dlg=E('dialog','','template-dialog'),head=E('div','','template-head'),main=E('div','','template-grid'),left=E('div','','template-list'),right=E('div','','template-content');
  let templateSizing=null;const clearTemplateSizing=()=>{templateSizing?.close();templateSizing=null};
  const close=button('关闭',()=>dlg.close());head.append(E('h2','邮件模板'),close);main.append(left,right);dlg.append(head,main);document.body.append(dlg);dlg.addEventListener('close',()=>{clearTemplateSizing();dlg.remove()},{once:true});dlg.showModal();
  let rows=[],chosen=null,scope='all',query='',all=false,writing=false;
  const kind=x.reply?'reply':'new',kindName=k=>({both:'新建与回复',new:'新建邮件',reply:'回复邮件'})[k],scopeName=t=>t.scope==='shared'?'共享':'个人';
  const toolbar=E('div','','template-list-toolbar'),search=E('input');search.placeholder='搜索模板';search.setAttribute('aria-label','搜索模板');const select=E('select');select.setAttribute('aria-label','模板范围');for(let [v,n] of [['all','全部模板'],['shared','共享模板'],['personal','个人模板']]){let o=E('option',n);o.value=v;select.append(o)}
  const toggle=checkField(toolbar,'显示其他用途模板',false);toolbar.prepend(search,select);const list=E('div','','template-items');left.append(button('＋ 新建模板',()=>form(null),'primary'),button('将当前邮件另存为模板',()=>form(null,true)),toolbar,list);
  search.oninput=()=>{query=search.value.trim().toLowerCase();draw()};select.onchange=()=>{scope=select.value;draw()};toggle.onchange=()=>{all=toggle.checked;draw()};
  function filtered(){return rows.filter(t=>(all||t.kind==='both'||t.kind===kind)&&(scope==='all'||t.scope===scope)&&[t.name,t.subject,t.body].some(v=>v.toLowerCase().includes(query)))}
  function draw(){list.replaceChildren();let found=filtered();for(let t of found){let b=button('',()=>show(t),'template-item'+(chosen===t.id?' active':''));b.append(E('strong',t.name),E('span',scopeName(t)+' · '+kindName(t.kind),'muted'));list.append(b)}if(!found.length)list.append(E('p','暂无符合条件的模板。','muted'));}
  async function load(id=null){rows=await api('/templates');if(!dlg.open)return;let t=rows.find(t=>t.id===id)||filtered()[0];if(t)show(t);else{clearTemplateSizing();chosen=null;draw();right.replaceChildren(E('h3','选择或创建模板'),E('p','模板可以反复用于邮件，不会自动发送。','muted'))}}
  function show(t){clearTemplateSizing();chosen=t.id;draw();right.replaceChildren(E('h3',t.name),E('p',scopeName(t)+'模板 · '+kindName(t.kind)+' · V'+t.revision,'muted'),E('h4','邮件主题'),E('p',t.subject||'（不设置主题）'),E('h4','邮件正文'),stationeryPreview(t.body,t.stationery));
    let actions=E('div','','template-actions'),apply=button('插入到邮件',async()=>{if(writing||activeEditor!==ed||ed.submitting||ed.leaving)return;writing=true;try{const r=await api('/templates/'+t.id+'/select','POST',{revision:t.revision});if(activeEditor!==ed||!dlg.open||ed.submitting||ed.leaving)return;if(r.kind!=='both'&&r.kind!==kind)throw Error('该模板不适用于当前邮件');const old=body.value,at=body.selectionStart??old.length;const sep=at>0&&!old.slice(0,at).endsWith('\n')?'\n\n':'';const tail=at<old.length&&!old.slice(at).startsWith('\n')?'\n\n':'';let next=old.slice(0,at)+sep+r.body+tail+old.slice(at);if(next.length>200000)throw Error('插入后正文超过 200000 字符');if(r.stationery&&getStationery()&&getStationery()!==r.stationery&&!confirm("将当前信纸替换为此模板的信纸？正文不会被覆盖。"))return;body.value=next;if(r.stationery)setStationery(r.stationery);if(!x.message_id&&!sub.value.trim()&&r.subject)sub.value=r.subject;schedule();dlg.close();body.focus();body.setSelectionRange(at+sep.length+r.body.length,at+sep.length+r.body.length);notice('模板已插入，请核对内容后提交审核')}finally{writing=false}},'primary');apply.disabled=t.kind!=='both'&&t.kind!==kind;actions.append(apply);if(t.editable){actions.append(button('编辑模板',()=>form(t)),button('停用模板',async()=>{if(!confirm('停用这个模板？已使用的邮件内容不受影响。'))return;await api('/templates/'+t.id+'/disable','POST',{revision:t.revision});await load()}))}right.append(E('p',x.message_id?'回复或转发时保留原主题；模板插入正文，不覆盖原内容。':'仅在新邮件主题为空时填入模板主题；不会修改收件人、邮箱或附件。','muted'),actions)}
  function form(t,fromMail=false){clearTemplateSizing();chosen=t?.id??null;draw();right.replaceChildren(E('h3',t?'编辑模板':'新建模板'),E('p','模板内容独立保存，不会修改当前邮件。','muted'));let name=field(right,'模板名称',t?.name||''),kindEl=selectField(right,'适用范围',[['both','新建与回复'],['new','新建邮件'],['reply','回复邮件']],t?.kind||kind),scopeEl=selectField(right,'共享范围',me.role==='admin'?[['personal','仅自己'],['shared','所有用户']]:[['personal','仅自己']],t?.scope||'personal'),subject=headerField(right,'邮件主题（可留空）',t?.subject??(fromMail&&!x.message_id?sub.value:''),998),content=field(right,'模板正文',t?.body??(fromMail?body.value:''),'textarea');scopeEl.disabled=!!t;name.maxLength=80;subject.maxLength=998;subject.addEventListener('input',()=>normalizeHeaderField(subject));fitHeaderField(subject);content.maxLength=12000;content.rows=5;templateSizing=mountBodySizing(content);const design=stationeryDesigner(right,content,t?.stationery??(fromMail?getStationery():""));right.append(E('p','保存前请移除不应重复使用的个人信息、验证码及客户资料。','muted'));let actions=E('div','','template-actions'),save=button('保存模板',async()=>{if(writing)return;writing=true;save.disabled=true;try{let data={name:name.value.trim(),scope:scopeEl.value,kind:kindEl.value,subject:subject.value,body:content.value,stationery:design.value()};if(!data.name||!data.body.trim())throw Error('请填写模板名称和正文');if(t)data.revision=t.revision;let r=await api(t?'/templates/'+t.id:'/templates',t?'PUT':'POST',data);await load(r.id);notice('模板已保存')}finally{writing=false;save.disabled=false}},'primary');actions.append(save,button('取消',()=>load(t?.id)));right.append(actions)}
  try{await load()}catch(e){right.replaceChildren(E('p',e.message));throw e}
}
function renderDraftEditor(x){
  let d=$('detail');if(layout){readLayout('editor:'+(x.id||'new:'+viewEpoch));d.replaceChildren(backButton(),E('h2',x.id?'编辑草稿 #'+x.id:x.reply&&x.message_id?'回复邮件':x.message_id?'转发邮件':'新建邮件'))}else d.replaceChildren(E('h2',x.id?'编辑草稿 #'+x.id:x.reply&&x.message_id?'回复邮件':x.message_id?'转发邮件':'新建邮件'));
  let p=field(d,'发件邮箱','','select');for(let k of ['gmail','outlook']){let o=E('option',pn(k)+(k==='gmail'?'（默认）':'')+(accounts[k]?.address?' · '+accounts[k].address:' · 未授权'));o.value=k;p.append(o)}p.value=x.provider;
  let to=headerField(d,'收件人',x.recipient,1000),sub=headerField(d,'主题',x.subject,998),body=field(d,'正文',x.body,'textarea');
  const bodySizing=mountBodySizing(body);
  const recipients=window.SkyskiUI?.mountRecipients(to);const resizeHeaders=()=>{if(!recipients)fitHeaderField(to);fitHeaderField(sub)};resizeHeaders();let headerObserver=null,lastHeaderWidth=null;if(typeof ResizeObserver!=='undefined'){headerObserver=new ResizeObserver(()=>{const width=sub.clientWidth;if(width!==lastHeaderWidth){lastHeaderWidth=width;resizeHeaders()}});headerObserver.observe(sub)};
  const status=E('p','尚未修改 · 输入后自动保存','muted');status.setAttribute('role','status');d.append(status);
  let attachments=x.attachments||[];let attachmentArea=layout?layout.fileRoot():E('section'),fileInput=field(d,'添加附件（可选择多个文件）');fileInput.type='file';fileInput.multiple=true;const pendingArea=E('section'),uploadProgress=E('section');if(!layout)d.append(attachmentArea);d.append(pendingArea,uploadProgress);if(layout)d.append(button('查看 / 管理附件',()=>layout.attachments(true)));
  let letter=x.stationery||"";const letterPreview=E("div","","compose-stationery");if(body.parentElement)body.parentElement.after(letterPreview);else d.append(letterPreview);function setStationery(v){letter=v;letterPreview.replaceChildren();if(v)letterPreview.append(E("h3","邮件信纸预览"),stationeryPreview(body.value,v),button("移除信纸",()=>{if(ed.submitting||ed.leaving)return;setStationery("");schedule()}))}
  const fields=[p,to,sub,body];const payload=()=>({message_id:x.message_id,provider:p.value,recipient:singleLineHeader(to.value),subject:singleLineHeader(sub.value),body:body.value,reply:!!x.reply,stationery:letter});
  let saved=JSON.stringify(payload()),timer=null,pending=null,inflight=null,closed=false;
  const dirty=()=>!!pending||JSON.stringify(payload())!==saved;
  function schedule(){bodySizing.fit();if(!recipients)normalizeHeaderField(to);normalizeHeaderField(sub);clearTimeout(timer);status.textContent='有未保存的修改…';timer=setTimeout(()=>flush().catch(()=>{}),800)}
  async function persist(){
    while(dirty()){
      if(closed)return;
      if(!pending)pending={id:x.id,revision:x.revision,data:payload(),key:newKey()};
      let q=pending;status.textContent='正在保存…';
      try{
        let r=q.id?await api('/drafts/'+q.id,'PUT',{...q.data,revision:q.revision,client_key:q.key}):await api('/drafts','POST',{...q.data,client_key:q.key});
        x.id=q.id||r.id;x.revision=r.revision;if(!q.id&&r.attachments){attachments=r.attachments;x.attachments=attachments}saved=JSON.stringify(q.data);pending=null;redraw();
        status.textContent='已保存 · 版本 '+x.revision+' · '+new Date().toLocaleTimeString();
        if(mode==='drafts')loadList().catch(()=>{});
      }catch(e){status.textContent=(e.status===409?'保存冲突，未覆盖服务器版本。请复制未保存内容后重新打开。':'保存失败，内容仍在编辑器内，可重试。')+' '+e.message;throw e}
    }
  }
  async function flush(force=false){clearTimeout(timer);while(inflight)await inflight;if(closed)return;if(force&&!x.id&&!dirty())pending={id:null,revision:null,data:payload(),key:newKey()};if(!dirty()){status.textContent=x.id?'已保存 · 版本 '+x.revision:'尚未修改';return}inflight=persist();try{await inflight}finally{inflight=null}}
  const ed={dirty,flush,submitting:false,leaving:false,close(){closed=true;bodySizing.close();recipients?.close();headerObserver?.disconnect();clearTimeout(timer);if(activeEditor===ed)activeEditor=null}};activeEditor=ed;setStationery(letter);
  function providerChange(){if(attachments.reduce((n,f)=>n+f.size,0)>attachmentLimit(p.value)){p.value=JSON.parse(saved).provider;notice('附件超过所选邮箱限制，请先移除部分附件');return}schedule()}
  for(let f of fields){f.addEventListener('input',f===p?providerChange:f===body?()=>{setStationery(letter);schedule()}:schedule);f.addEventListener('change',f===p?providerChange:schedule)}
  function redraw(){attachmentList(attachmentArea,attachments,f=>'/api/drafts/'+x.id+'/versions/'+x.revision+'/attachments/'+f.id,async f=>{if(!confirm('移除附件 '+f.name+'？历史版本仍保留。'))return;await mutate(async()=>{let r=await api('/drafts/'+x.id+'/attachments/'+f.id+'/remove','POST',{revision:x.revision});updateAttachments(r)})})}
  function reportUpload(v){progressView(uploadProgress,v.name,v.received,v.size,({hash:'正在计算文件 SHA-256',upload:'正在上传分片',verify:'服务器正在校验并保存附件',done:'上传完成',retry:'连接异常，正在重试相同分片',paused:'上传暂停或校验失败，请核实后继续'})[v.phase],v.rate);}
  async function refreshUploads(){if(!x.id||closed)return;let rows=await api('/drafts/'+x.id+'/uploads');if(closed)return;pendingArea.replaceChildren();if(!rows.length)return;pendingArea.append(E('h3','未完成附件上传'),E('p','上传记录保留 24 小时；刷新或重新登录后，请重新选择原始文件继续。','muted'));
    for(let job of rows){let section=E('div','','ruleblock');pendingArea.append(section);let prog=E('div');section.append(prog);progressView(prog,job.name,job.received,job.size,'等待继续上传');let choose=E('input');choose.type='file';choose.setAttribute('aria-label','选择原始文件 '+job.name);section.append(choose);choose.addEventListener('change',async()=>{let f=choose.files?.[0];if(!f)return;try{await mutate(async()=>updateAttachments(await uploadFile(x.id,x.revision,f,reportUpload,job)))}catch(e){notice(e.message)}finally{await refreshUploads().catch(()=>{})}});if(job.received===job.size)section.append(button('校验并保存',async()=>{await mutate(async()=>updateAttachments(await retryUpload(()=>api('/drafts/'+x.id+'/uploads/'+job.id+'/finish','POST',{revision:x.revision}))));await refreshUploads()}));section.append(button('取消上传',async()=>{await mutate(()=>api('/drafts/'+x.id+'/uploads/'+job.id+'/cancel','POST',{}));await refreshUploads()}));}
  }
  function updateAttachments(r){x.revision=r.revision;attachments=r.attachments;x.attachments=attachments;redraw();status.textContent='附件已保存 · 版本 '+x.revision;}
  async function mutate(fn){if(ed.submitting||ed.leaving)return;ed.submitting=true;fields.forEach(f=>f.disabled=true);fileInput.disabled=true;saveBtn.disabled=true;submitBtn.disabled=true;try{await flush(true);await fn();if(pendingArea.children.length)await refreshUploads();if(mode==='drafts')await loadList()}catch(e){status.textContent='附件操作失败或结果待确认。若网络中断，请重新打开草稿核实后再试。';throw e}finally{ed.submitting=false;fields.forEach(f=>f.disabled=false);fileInput.disabled=false;saveBtn.disabled=false;submitBtn.disabled=false}}
  fileInput.addEventListener('change',async()=>{let files=Array.from(fileInput.files||[]);fileInput.value='';if(!files.length)return;if(files.length+attachments.length>20||files.reduce((n,f)=>n+f.size,attachments.reduce((n,f)=>n+f.size,0))>attachmentLimit(p.value)){notice('超过附件数量或当前邮箱大小限制');return}try{await mutate(async()=>{for(let f of files){status.textContent='正在上传 '+f.name+'…';updateAttachments(await uploadFile(x.id,x.revision,f,reportUpload))}})}catch(e){notice(e.message);await refreshUploads().catch(()=>{})}});

  const saveBtn=button('立即保存',async()=>{if(ed.submitting||ed.leaving)return;await flush(true);notice('草稿已保存')},'primary');
  const submitBtn=button('保存并提交审核',async()=>{if(ed.submitting||ed.leaving)return;if(recipients&&!recipients.check())return;ed.submitting=true;fields.forEach(f=>f.disabled=true);fileInput.disabled=true;saveBtn.disabled=true;submitBtn.disabled=true;try{await flush(true);await api('/drafts/'+x.id+'/action','POST',{action:'submit',revision:x.revision});ed.close();await showDraft(x.id);await loadList()}finally{ed.submitting=false;fields.forEach(f=>f.disabled=false);fileInput.disabled=false;saveBtn.disabled=false;submitBtn.disabled=false}});
  if(layout){const tools=E('div','','template-tools');tools.append(button('邮件模板 ▾',()=>{if(!ed.submitting&&!ed.leaving)return openTemplates({x,sub,body,ed,schedule,getStationery:()=>letter,setStationery})}),E('span','选择常用模板，或将当前内容保存为模板','muted'));body.parentElement.before(tools)}
  redraw();if(x.id)refreshUploads().catch(e=>notice(e.message));if(!x.id&&x.message_id&&!x.reply){ed.flush(true).catch(e=>notice(e.message))}d.append(E('p','附件限制：Gmail 合计 20 MiB，Outlook 合计 25 MiB，最多 20 个文件。上传完成后自动保存，修改附件将撤销原审核。','muted'));
  d.append(E('p','停止输入约 0.8 秒后自动保存；修改已审核内容需要重新审核。自动保存不会自动提交或发送。','muted'),saveBtn,submitBtn);
}
async function showDraft(id){if(!await leaveEditor())return;selected=null;const epoch=++viewEpoch;let x=await api('/drafts/'+id),d=$('detail'),owner=x.owner===me.id;if(epoch!==viewEpoch)return;readLayout('draft:'+id);d.replaceChildren(backButton(),E('h2',x.subject||'（无主题）'),E('p',draftState(x)+' · 版本 '+x.revision+' · '+(x.origin==='ai'?'AI 创建':'人工创建')),E('p',pn(x.provider)+' → '+x.recipient),stationeryPreview(x.body,x.stationery));let att=filePanel(d);attachmentList(att,x.attachments||[],f=>'/api/drafts/'+id+'/versions/'+x.revision+'/attachments/'+f.id);if(x.review_note)d.append(E('p','审核意见：'+x.review_note));if(x.message_id)d.append(button('查看原邮件',()=>showMail(x.message_id)));let a=E('div','','actions');d.append(a);let action=async(act,note='')=>{await api('/drafts/'+id+'/action','POST',{revision:x.revision,action:act,note});await showDraft(id);await loadList()};if(owner&&['editing','rejected','approved'].includes(x.state))a.append(button('编辑',()=>renderDraftEditor(x)));if(owner&&['editing','rejected'].includes(x.state))a.append(button('提交审核',()=>action('submit'),'primary'));if(owner&&['pending','approved'].includes(x.state))a.append(button('撤回审核',()=>action('withdraw')));if(!owner&&x.message_id&&['editing','rejected','pending','approved'].includes(x.state))a.append(button('接管草稿（需先领取邮件）',()=>action('adopt')));if(manager()&&!owner&&x.state==='pending'){let note=field(d,'审核意见','','textarea');d.append(button('审核通过',()=>action('approve',note.value),'primary'),button('退回修改',()=>action('reject',note.value)))}if(owner&&x.state==='approved')a.append(button('发送审核通过的版本',async()=>{if(busy||!confirm('确认使用 '+pn(x.provider)+' 发送给 '+x.recipient+'？'))return;busy=true;let progress=E('section');d.append(progress);let stop=watchProgress('/drafts/'+id+'/upload-progress',progress);try{let r=await api('/drafts/'+id+'/send','POST',{revision:x.revision});notice('发件状态：'+r.status);await showDraft(id);await loadList()}finally{stop();busy=false}},'primary'));if((owner||manager())&&['editing','pending','approved','rejected'].includes(x.state))a.append(button('废弃草稿',()=>{if(confirm('确认废弃？历史记录仍会保留。'))return action('discard')}));d.append(E('h3','审核及操作记录'));for(let e of x.events)d.append(log(e));d.append(E('h3','历史版本'));for(let v of x.versions){let t=E('details');t.append(E('summary','版本 '+v.revision+' · '+v.actor+' · '+dt(v.ts)),E('p',pn(v.provider)+' → '+v.recipient+' · '+v.subject),stationeryPreview(v.body,v.stationery));let files=E('section');t.append(files);attachmentList(files,v.attachments||[],f=>'/api/drafts/'+id+'/versions/'+v.revision+'/attachments/'+f.id);d.append(t)}}
async function showOut(o){if(!await leaveEditor())return;++viewEpoch;selected=null;readLayout('out:'+o.id);let d=$('detail');d.replaceChildren(backButton(),E('h2',o.subject),E('p',o.actor+' · '+pn(o.provider)+' · '+o.recipient+' · '+dt(o.ts)),E('p','状态：'+o.status+' '+(o.error||'')),E('p','Message-ID: '+o.mid,'muted'),E('p',o.remote_draft_id?'Outlook 远端记录编号：'+o.remote_draft_id:'','muted'),stationeryPreview(o.body,o.stationery));let files=filePanel(d);attachmentList(files,o.attachments||[],f=>'/api/outgoing/'+o.id+'/attachments/'+f.id);let progress=E('section');d.append(progress);if(o.upload_progress)renderOutgoingProgress(progress,o.upload_progress);if(o.status==='sending')watchProgress('/outgoing/'+o.id+'/upload-progress',progress,true);if(o.status==='upload_paused'&&o.user_id===me.id){let resume=async restart=>{if(busy||!confirm(restart?'确认删除未发送的远端草稿并重新上传？':'继续上传并在全部完成后发送原审核版本？'))return;busy=true;let stop=watchProgress('/outgoing/'+o.id+'/upload-progress',progress);try{let r=await api('/outgoing/'+o.id+'/resume','POST',{restart});notice('发件状态：'+r.status);await switchTo('out')}finally{stop();busy=false}};d.append(button('继续上传',()=>resume(false),'primary'),button('重新开始上传',()=>resume(true)))}if(manager()){let resolve=async result=>{if(!confirm('请先核实邮箱发件记录。确认执行？'))return;await api('/outgoing/'+o.id+'/resolve','POST',{result});await switchTo('out')};if(o.status==='unknown')d.append(button('确认已发出',()=>resolve('confirmed_sent')),button('确认未发出',()=>resolve('confirmed_not_sent')));if(o.status==='accepted'&&o.message_id)d.append(button('允许后续回复',()=>resolve('allow_followup')))}}
const roleText=r=>({admin:'管理员',supervisor:'主管',agent:'处理人员'})[r]||r;
function passwordField(root,label,autocomplete='current-password'){const el=field(root,label);el.type='password';el.autocomplete=autocomplete;el.maxLength=256;return el}
function resetFields(...fields){for(const el of fields)el.value=''}
function checkedPassword(p,confirmation){if(p.value.length<12)throw Error('新密码至少12字符');if(p.value!==confirmation.value)throw Error('两次密码输入不一致');return p.value}
function showUsers(force=false){
 const d=$('detail');if(!force&&d.querySelector('.user-management'))return;
 readLayout('users:new');const panel=E('section','','user-management');
 d.replaceChildren(backButton(),panel);if(me.mfa_mode==='sso'){panel.append(E('h2','用户管理'),E('p','登录账户由 Console 统一管理；邮件中心保留业务角色及历史记录。'),button('清理附件预览缓存',async()=>{if(confirm('清理服务器上的预览缓存？原始附件不会被删除。')){await api('/preview-cache/clear','POST',{});notice('预览缓存已清理')}}));return}panel.append(E('h2','创建用户'));
 const n=field(panel,'用户名'),p=passwordField(panel,'密码（至少12字符）','new-password'),role=selectField(panel,'角色',[['agent','处理人员'],['supervisor','主管']],'agent');
 panel.append(button('创建',async()=>{await api('/users','POST',{name:n.value,password:p.value,role:role.value});resetFields(n,p);notice('已创建');await loadList()},'primary'),
 button('清理附件预览缓存',async()=>{if(confirm('清理服务器上的预览缓存？原始附件不会被删除。')){await api('/preview-cache/clear','POST',{});notice('预览缓存已清理')}}));
}
function showAccount(u){
 const d=$('detail');readLayout('users:'+u.id);
 const panel=E('section','','user-management');d.replaceChildren(backButton(),panel);
 panel.append(E('h2',u.name),E('p',roleText(u.role)+' · '+(u.active?'启用':'停用')+' · '+(u.mfa_mode==='sso'?'由 Skyski Console 单点登录':u.mfa_mode==='console'?'二步验证由 Skyski Console 管理':u.totp_enabled?'已启用二步验证':'未启用二步验证')),E('p',u.must_change_password?'下次登录必须修改临时密码。':'原邮件、草稿、操作记录及历史负责人均保留。','muted'));
 if(u.mfa_mode==='sso'){panel.append(E('p','登录、密码及二步验证由 Skyski Console 管理。'));return}
 if(u.id===me.id){panel.append(E('p',u.mfa_mode==='console'?'自己的账户请通过“账户安全”修改密码。二步验证由 Console 管理。':'自己的账户请通过“账户安全”修改密码或管理二步验证。'),button('账户安全',()=>openSecurity()));return}
 const reauth=passwordField(panel,'管理员当前密码');
 const state=button(u.active?'停用账户':'重新启用账户',async()=>{
   if(!reauth.value)throw Error('请输入管理员当前密码');
   if(!confirm(u.active?'确认停用？此账户的全部登录会话将失效；邮件及草稿保留。':'确认重新启用此账户？'))return;
   state.disabled=true;
   try{await api('/admin/users/'+u.id+'/state','POST',{active:!u.active,current_password:reauth.value});notice(u.active?'账户已停用':'账户已启用');const rows=await api('/admin/users');await loadList();showAccount(rows.find(x=>x.id===u.id))}finally{reauth.value='';state.disabled=false}
 });
 panel.append(state,E('p','停用后不能登录，也不能被分配新任务。管理员可重新分配原有待处理邮件；正在进行且已被服务端接收的操作可能完成。','muted'),E('hr'),E('h3','重置密码'));
 const p=passwordField(panel,'新临时密码','new-password'),q=passwordField(panel,'再次输入临时密码','new-password');
 const reset=button('重置密码',async()=>{
   const value=checkedPassword(p,q);if(!reauth.value)throw Error('请输入管理员当前密码');
   if(!confirm(u.mfa_mode==='console'?'确认重置？已有邮件会话将失效，下次登录须修改临时密码。Console 二步验证不受影响。':'确认重置？已有会话将失效，用户下次登录须修改临时密码，原二步验证保持启用。'))return;
   reset.disabled=true;try{await api('/admin/users/'+u.id+'/password','POST',{current_password:reauth.value,new_password:value});notice('密码已重置，请通过安全渠道告知用户临时密码');const rows=await api('/admin/users');await loadList();showAccount(rows.find(x=>x.id===u.id))}finally{resetFields(reauth,p,q);reset.disabled=false}
 },'primary');
 panel.append(reset);
}
function secureDialog(title){
 if(document.querySelector('dialog[open]'))throw Error('请先关闭当前窗口');
 const d=E('dialog','','appearance-dialog security-dialog');d.setAttribute('aria-label',title);document.body.append(d);
 d.addEventListener('close',()=>{d.replaceChildren();d.remove()},{once:true});d.showModal();return d;
}
function showCodes(d,codes){
 d.replaceChildren(E('h2','一次性恢复码'),E('p','请将这些恢复码保存至安全位置。每个只能使用一次；关闭窗口后不会再次显示。不要通过邮件或聊天发送。'));
 const list=E('pre',codes.join('\n'),'recovery-codes');d.append(list,button('我已安全保存',()=>d.close(),'primary'));
}
async function openSecurity(){
 if(!me||me.must_change_password)return;
 const state=await api('/me');const d=secureDialog('账户安全');
 if(state.mfa_mode==='sso'){d.append(E('h2','账户安全'),E('p','登录密码及二步验证由 Skyski Console 统一管理。'),button('返回管理中心',()=>location.assign(authMode.console_url)),button('关闭',()=>d.close()));return}d.append(E('h2','账户安全'),E('h3','修改密码'));
 const current=passwordField(d,'当前密码'),next=passwordField(d,'新密码','new-password'),again=passwordField(d,'确认新密码','new-password');
 const change=button('修改密码',async()=>{const value=checkedPassword(next,again);change.disabled=true;try{await api('/security/password','POST',{current_password:current.value,new_password:value});location.reload()}finally{resetFields(current,next,again);change.disabled=false}},'primary');d.append(change,E('hr'));if(state.mfa_mode==='console'){d.append(E('h3','二步验证'),E('p','由 Skyski Console 统一管理。邮件中心只要求自身账号和密码，无须重复输入动态验证码。'),button('关闭',()=>d.close()));return}d.append(E('h3','二步验证（TOTP）'),E('p',state.totp_enabled?'已启用。登录时需使用动态验证码或一次性恢复码。':'未启用。使用身份验证器应用生成六位动态验证码，额外保护账户。'));
 const auth=passwordField(d,'二步验证操作所需当前密码'),area=E('section','','factor-panel');d.append(area);
 if(!state.totp_enabled){
   const begin=button('开始设置二步验证',async()=>{
     if(!auth.value)throw Error('请输入当前密码');begin.disabled=true;
     try{
       const result=await api('/security/totp/start','POST',{current_password:auth.value});
       area.replaceChildren(E('p','在身份验证器应用内添加账户，选择手动输入密钥，类型为基于时间，6位、30秒、SHA-1。请勿分享密钥。'),E('pre',result.secret,'recovery-codes'));
       const code=field(area,'身份验证器六位验证码');code.inputMode='numeric';code.autocomplete='one-time-code';code.maxLength=6;
       const enable=button('确认启用',async()=>{enable.disabled=true;try{const r=await api('/security/totp/confirm','POST',{current_password:auth.value,code:code.value});resetFields(auth,code);showCodes(d,r.recovery_codes);notice('二步验证已启用')}finally{enable.disabled=false}},'primary');
       area.append(enable);
     }finally{begin.disabled=false}
   },'primary');area.append(begin);
 }else{
   const code=field(area,'动态验证码或恢复码');code.autocomplete='one-time-code';code.maxLength=32;
   area.append(button('重新生成恢复码',async()=>{if(!confirm('重新生成后旧恢复码全部失效，确认继续？'))return;const r=await api('/security/totp/recovery','POST',{current_password:auth.value,code:code.value});resetFields(auth,code);showCodes(d,r.recovery_codes)}),button('关闭二步验证',async()=>{if(!confirm('确认关闭二步验证？已有登录会话将全部失效。'))return;await api('/security/totp/disable','POST',{current_password:auth.value,code:code.value});location.reload()}));
 }
 d.append(button('关闭',()=>d.close()));
}
// Browser-native mail notifications, not an in-page notification center.
let events=null,lastEvent=null,loginChallenge=null,endingSession=false;
let mailCursor=null,mailQueue=Promise.resolve(),workerRegistration=null,sessionGeneration=0;
function stopEvents(){events?.close();events=null;lastEvent=null;mailCursor=null;sessionGeneration++}
function endSession(){if(endingSession)return;endingSession=true;stopEvents();if(activeEditor?.dirty())alert('登录会话已经失效。尚未保存的邮件内容无法继续提交，请重新登录。');location.reload()}
function browserNoticeAvailable(){return window.isSecureContext&&typeof Notification!=='undefined'}
function refreshNotificationSetting(){
 const b=$('browser-notification-settings');
 if(!browserNoticeAvailable()){b.textContent='浏览器通知（需 HTTPS 或支持的浏览器）';return}
 b.textContent=Notification.permission==='granted'?'浏览器通知：已允许':Notification.permission==='denied'?'浏览器通知：已阻止':'启用浏览器通知';
}
async function notificationWorker(){
 if(!('serviceWorker' in navigator))return null;
 if(!workerRegistration)workerRegistration=navigator.serviceWorker.register('/notification-worker.js',{scope:'/'}).then(()=>navigator.serviceWorker.ready).catch(()=>{workerRegistration=null;return null});
 return workerRegistration;
}
async function requestBrowserNotifications(){
 if(!browserNoticeAvailable()){notice('浏览器通知需要 HTTPS（本机 localhost 除外）及浏览器支持');return}
 if(Notification.permission==='denied'){notice('请在浏览器地址栏的网站权限中允许通知');return}
 const permission=Notification.permission==='granted'?'granted':await Notification.requestPermission();
 refreshNotificationSetting();
 if(permission==='granted'){
   // No synthetic "test mail": only newly arrived real server-side messages generate notifications.
   notificationWorker().catch(()=>{});
   notice('已允许浏览器通知，新邮件到达后将自动提醒');
 }else notice('尚未允许通知，可随时在浏览器网站权限中修改');
}
function cursorKey(uid){return 'skyski-native-mail-cursor:'+uid}
function savedCursor(uid){try{const v=localStorage.getItem(cursorKey(uid));return v!==null&&/^\d+$/.test(v)?Number(v):null}catch{return null}}
function rememberCursor(uid,n){mailCursor=n;try{localStorage.setItem(cursorKey(uid),String(n))}catch{}}
async function displayMailNotification(item,uid,generation){
 if(!me||me.id!==uid||generation!==sessionGeneration||!browserNoticeAvailable()||Notification.permission!=='granted')return false;
 const options={body:'收到一封新邮件，点击查看。',icon:'/static/skyski.png',tag:'skyski-mail-'+uid+'-'+item.message_id,data:{uid,mid:item.message_id}};
 const reg=await notificationWorker();
 if(!me||me.id!==uid||generation!==sessionGeneration||Notification.permission!=='granted')return false;
 if(reg?.active){
   // A missing acknowledgment does not mean the notification was not shown.
   // Retry through the worker's deduplication path, not a second native API.
   try{return await workerNotice(reg,item,uid)===true}catch{return false}
 }
 try{
   const n=new Notification('Skyski 协作邮件中心',options);
   n.onclick=()=>{window.focus();if(me?.id===uid)openNotifiedMail(item.message_id).catch(e=>notice(e.message));n.close()};
   return true;
 }catch{return false}
}
async function openNotifiedMail(mid){
 if(!Number.isSafeInteger(mid)||mid<=0||!me||me.must_change_password)return;
 if(!await leaveEditor())return;
 await switchTo('all');if(mode==='all')await showMail(mid,true);
}
function processMailEvents(data){
 const uid=me?.id,generation=sessionGeneration,latest=data.mail_latest;
 if(!uid||!Number.isSafeInteger(latest))return;
 mailQueue=mailQueue.catch(()=>{}).then(async()=>{
   if(!me||me.id!==uid||generation!==sessionGeneration)return;
   const run=async()=>{
     if(!me||me.id!==uid||generation!==sessionGeneration)return;
     const stored=savedCursor(uid);
     // Initial login establishes a baseline, never floods the desktop with historical mail.
     if(mailCursor===null||latest<mailCursor){rememberCursor(uid,latest);return}
     const current=Math.max(mailCursor,stored===null||stored>latest?0:stored);
     if(!browserNoticeAvailable()||Notification.permission!=='granted'){rememberCursor(uid,latest);return}
     let cursor=current;
     while(cursor<latest){
       const result=await api('/notifications/new-mail?after='+cursor+'&through='+latest);
       if(!me||me.id!==uid||generation!==sessionGeneration)return;
       if(!result.items.length){rememberCursor(uid,latest);return}
       for(const item of result.items){
         if(!await displayMailNotification(item,uid,generation))return;
         if(generation!==sessionGeneration)return;
         cursor=item.id;rememberCursor(uid,cursor);
       }
     }
   };
   // One tab per account delivers each notification when the browser supports Web Locks.
   if(navigator.locks?.request)await navigator.locks.request('skyski-native-mail-'+uid,run);else await run();
 }).catch(()=>{});
}
function handleEvent(data){
 const previous=lastEvent;lastEvent=data;refreshNotificationSetting();processMailEvents(data);
 if(previous&&data.revision!==previous.revision&&!['users','rules','policy'].includes(mode))loadList().catch(()=>{});
}
// Site permissions can be changed outside the application without a server event.
function observeNotificationPermission(){
 if(!browserNoticeAvailable()||!navigator.permissions?.query)return;
 navigator.permissions.query({name:'notifications'}).then(status=>{
   status.addEventListener('change',refreshNotificationSetting);
   refreshNotificationSetting();
 }).catch(()=>{});
}
if(typeof navigator!=='undefined'&&typeof document.querySelector==='function'){
 observeNotificationPermission();
 window.addEventListener('focus',refreshNotificationSetting);
 document.querySelector('.account-menu')?.addEventListener('toggle',refreshNotificationSetting);
}

// Background Web Push is independent of ordinary in-page notifications.
let pushRegistered=false;
function pushSupported(){return browserNoticeAvailable()&&'serviceWorker' in navigator&&'PushManager' in window}
function refreshPushSetting(){
 const b=$('background-push-settings');if(!b)return;
 b.textContent=pushRegistered?'关闭后台推送':'启用后台推送';
 b.disabled=!pushSupported();
 if(!pushSupported())b.title='需要支持 Web Push 的 HTTPS 浏览器；iOS 请先添加到主屏幕';
}
async function refreshPushStatus(){
 const uid=me?.id,g=sessionGeneration;pushRegistered=false;refreshPushSetting();
 if(!uid||!pushSupported()||Notification.permission!=='granted')return;
 try{
   const reg=await notificationWorker(),sub=await reg?.pushManager.getSubscription();
   if(sub){const status=await api('/push/status','POST',{endpoint:sub.endpoint});if(me?.id===uid&&g===sessionGeneration)pushRegistered=status.registered}
 }catch{}
 refreshPushSetting();
}
function applicationKey(key){
 const raw=atob(key.replace(/-/g,'+').replace(/_/g,'/')+'='.repeat((4-key.length%4)%4));
 return Uint8Array.from(raw,c=>c.charCodeAt(0))
}
async function toggleBackgroundPush(){
 if(!me||!pushSupported())throw Error('当前浏览器不支持后台推送，请使用 HTTPS 或已安装的主屏幕应用');
 const b=$('background-push-settings');b.disabled=true;
 try{
   if(pushRegistered){
     const reg=await notificationWorker(),sub=await reg?.pushManager.getSubscription();
     if(sub){await api('/push/unsubscribe','POST',{endpoint:sub.endpoint});await sub.unsubscribe()}
     pushRegistered=false;notice('后台推送已关闭；普通网页通知保持原设置');return;
   }
   // Request permission directly from the user gesture (required by Safari).
   const permission=Notification.permission==='granted'?'granted':await Notification.requestPermission();
   refreshNotificationSetting();
   if(permission!=='granted')throw Error('请先允许浏览器通知');
   const config=await api('/push/config');
   if(!config.enabled)throw Error('服务器尚未配置 Web Push；普通网页通知仍可使用');
   const reg=await notificationWorker();if(!reg)throw Error('后台服务无法启动');
   const key=applicationKey(config.public_key);
   let sub=await reg.pushManager.getSubscription();
   if(sub&&sub.options.applicationServerKey){
     const old=new Uint8Array(sub.options.applicationServerKey);
     if(old.length!==key.length||old.some((x,i)=>x!==key[i])){await sub.unsubscribe();sub=null}
   }
   if(!sub)sub=await reg.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:key});
   const data=sub.toJSON();
   try{await api('/push/subscribe','POST',{endpoint:data.endpoint,keys:data.keys})}
   catch(e){if(e.status===409){await sub.unsubscribe();throw Error('旧订阅已解除，请再次点击启用后台推送')}throw e}
   pushRegistered=true;notice('后台推送已启用，关闭邮件网页后仍可收到通知（取决于浏览器及网络）');
 }finally{refreshPushSetting()}
}
function workerNotice(reg,item,uid){
 const worker=reg.active;
 if(!worker||typeof MessageChannel==='undefined')return Promise.resolve(false);
 return new Promise(resolve=>{
   const channel=new MessageChannel();const timer=setTimeout(()=>{channel.port1.close();resolve(false)},10000);
   channel.port1.onmessage=e=>{clearTimeout(timer);channel.port1.close();resolve(e.data?.ok===true)};
   try{worker.postMessage({kind:'mail-notice',uid,mid:item.message_id},[channel.port2])}
   catch{clearTimeout(timer);channel.port1.close();resolve(false)}
 });
}

function startEvents(){
 stopEvents();refreshNotificationSetting();if(!me||me.must_change_password)return;
 if(window.isSecureContext&&'serviceWorker' in navigator)notificationWorker().catch(()=>{});
 refreshPushStatus().catch(()=>{});
 if(typeof EventSource==='undefined'){api('/notifications/state').then(handleEvent).catch(()=>{});return}
 events=new EventSource('/api/events');
 events.addEventListener('change',e=>handleEvent(JSON.parse(e.data)));
 events.addEventListener('session-ended',endSession);
 events.onerror=()=>{api('/me').catch(e=>{if(e.status===401)endSession()})};
}
$('loginform').onsubmit=async e=>{e.preventDefault();const submit=$('loginform').querySelector('button[type=submit]');submit.disabled=true;try{const r=await api('/login','POST',{name:$('username').value,password:$('password').value});$('password').value='';if(r.requires_totp){loginChallenge=r.challenge;$('loginform').hidden=true;$('verifyform').hidden=false;$('login-code').focus();return}await boot()}catch(e){notice(e.message)}finally{submit.disabled=false}};
$('verifyform').onsubmit=async e=>{e.preventDefault();const b=$('verifyform').querySelector('button[type=submit]');b.disabled=true;try{await api('/login/verify','POST',{challenge:loginChallenge,code:$('login-code').value});loginChallenge=null;$('login-code').value='';await boot()}catch(e){notice(e.message);$('login-code').value=''}finally{b.disabled=false}};
$('verify-cancel').onclick=()=>{loginChallenge=null;$('login-code').value='';$('verifyform').hidden=true;$('loginform').hidden=false;$('password').focus()};
$('forced-password').onsubmit=async e=>{e.preventDefault();try{const n=checkedPassword($('forced-new'),$('forced-confirm'));await api('/security/password','POST',{current_password:$('forced-current').value,new_password:n});location.reload()}catch(e){notice(e.message)}};
$('forced-cancel').onclick=async()=>{await api('/logout','POST',{});location.reload()};
$('security-settings').onclick=()=>openSecurity().catch(e=>notice(e.message));
$('browser-notification-settings').onclick=()=>requestBrowserNotifications().catch(e=>notice(e.message));$('background-push-settings').onclick=()=>toggleBackgroundPush().catch(e=>notice(e.message));if(window.isSecureContext&&'serviceWorker' in navigator)notificationWorker().catch(()=>{});if('serviceWorker' in navigator)navigator.serviceWorker.addEventListener('message',e=>{const d=e.data;if(d?.kind==='open-mail'&&me?.id===d.uid)openNotifiedMail(d.mid).catch(err=>notice(err.message))});$('logout').onclick=async()=>{try{if(!await leaveEditor())return;await api('/logout','POST',{});if(authMode.mode==='sso')location.assign(authMode.console_url);else location.reload()}catch(e){notice(e.message)}};$('compose').onclick=()=>editor().catch(e=>notice(e.message));$('refresh').onclick=()=>loadList().catch(e=>notice(e.message));$('sync').onclick=async()=>{try{await api('/sync','POST',{});notice('同步已启动，稍后自动更新')}catch(e){notice(e.message)}};$('searchform').onsubmit=async e=>{e.preventDefault();try{if(!mailModes.includes(mode))await switchTo('all');if(mailModes.includes(mode)){layout?.list(true);await loadList()}}catch(err){notice(err.message)}};setInterval(()=>{if(me&&!me.must_change_password){refreshNotificationSetting();loadAccounts().catch(e=>{if(e.status===401)endSession()});if(!events||events.readyState!==1)api('/notifications/state').then(handleEvent).catch(()=>{});else if(lastEvent)processMailEvents(lastEvent);if(!['users','rules','policy'].includes(mode))loadList().catch(()=>{})}},12000);boot().catch(e=>notice(e.message));

function priorityLabel(v){return ({low:'低',normal:'普通',high:'高'})[v]||v}
function selectField(root,label,options,value){let el=field(root,label,'','select');for(let [k,n] of options){let o=E('option',n);o.value=k;el.append(o)}el.value=value;return el}
function checkField(root,label,value){let l=E('label',label,'checkfield'),el=E('input');el.type='checkbox';el.checked=!!value;l.prepend(el);root.append(l);return el}
async function showPolicy(){if(!await leaveEditor())return;let cfg=await api('/ai-policy'),d=$('detail');if(mode!=='policy')return;readLayout('policy');d.replaceChildren(backButton(),E('h2','自定义 AI 分类规则'),E('p','代码须为小写英文字母开头，可包含数字和下划线。分类说明仅用于 AI 分类；必须保留 other。','muted'));let area=E('div'),rows=[];d.append(area);function add(c={key:'',label:'',description:''}){let block=E('section','','ruleblock');area.append(block);let key=field(block,'分类代码',c.key),label=field(block,'显示名称',c.label),desc=field(block,'分类判断说明',c.description,'textarea');desc.rows=2;let row={key,label,desc};rows.push(row);block.append(button('移除此分类',()=>{rows=rows.filter(x=>x!==row);block.remove()}))}cfg.categories.forEach(add);d.append(button('添加分类',()=>add()),button('保存分类规则',async()=>{let r=await api('/ai-policy','PUT',{revision:cfg.revision,categories:rows.map(x=>({key:x.key.value.trim(),label:x.label.value.trim(),description:x.desc.value.trim()}))});cfg.revision=r.revision;notice('分类规则已保存 · V'+r.revision)},'primary'))}
async function showRuleForm(r=null){if(!await leaveEditor())return;let users=await api('/users'),d=$('detail');if(mode!=='rules')return;readLayout('rule:'+(r?.id||'new'));d.replaceChildren(backButton(),E('h2',r?'编辑规则 #'+r.id:'新建邮件处理规则'),E('p','规则按执行顺序从小到大运行。仅处理新导入的去重邮件或新完成的 AI 分析；不会自动发件或删除邮件。','muted'));let name=field(d,'规则名称',r?.name||''),enabled=checkField(d,'启用',r?.enabled??true),phase=selectField(d,'触发时机',[['incoming','收件时'],['ai','AI 分析后']],r?.phase||'incoming'),order=field(d,'执行顺序（数值越小越先执行）',r?.order??100);order.type='number';order.min=0;let match=selectField(d,'条件关系',[['all','全部满足'],['any','任意满足']],r?.match||'all'),area=E('div'),rows=[];d.append(area);function add(c={field:'subject',op:'contains',value:''}){let block=E('section','','ruleblock');area.append(block);let f=selectField(block,'匹配字段',[['sender','发件人'],['subject','主题'],['body','正文'],['category','AI 分类代码（仅 AI 分析后）'],['ai_priority','AI 优先级 low/normal/high（仅 AI 分析后）']],c.field),op=selectField(block,'判断方式',[['contains','包含'],['equals','等于'],['not_contains','不包含']],c.op),v=field(block,'匹配文字',c.value);let row={f,op,v};rows.push(row);block.append(button('移除条件',()=>{rows=rows.filter(x=>x!==row);block.remove()}))}(r?.conditions||[{field:'subject',op:'contains',value:''}]).forEach(add);d.append(button('添加条件',()=>add()),E('h3','匹配后的操作'));let tag=field(d,'添加标签（留空表示不添加）',r?.effects.tag||''),priority=selectField(d,'规则优先级',[['','不设置'],['high','高'],['normal','普通'],['low','低']],r?.effects.priority||''),assign=selectField(d,'分配负责人（不覆盖已有负责人）',[['','不分配'],...users.map(u=>[String(u.id),u.name])],String(r?.effects.assign_to??'')),archive=checkField(d,'本地归档（仅未分配且没有草稿或发件记录的邮件）',r?.effects.archive),stop=checkField(d,'匹配后停止本阶段后续规则',r?.stop);d.append(button('保存规则',async()=>{let v={name:name.value.trim(),enabled:enabled.checked,phase:phase.value,order:Number(order.value),match:match.value,conditions:rows.map(x=>({field:x.f.value,op:x.op.value,value:x.v.value.trim()})),effects:{tag:tag.value.trim(),priority:priority.value,assign_to:assign.value?Number(assign.value):null,archive:archive.checked},stop:stop.checked};let result=await api(r?'/rules/'+r.id:'/rules',r?'PUT':'POST',r?{...v,revision:r.revision}:v);notice('规则已保存');await loadList();await showRuleForm({id:r?.id||result.id,revision:result.revision,...v})},'primary'));if(r)d.append(button('删除规则',async()=>{if(!confirm('删除规则？历史执行记录仍保留。'))return;await api('/rules/'+r.id+'/delete','POST',{revision:r.revision});await loadList();await showRuleForm()}))}


// Instant messaging shares the existing authenticated workspace and theme.
const imPlatform=p=>({selfhost:'自建 MSN',escargot:'Escargot',crosstalk:'CrossTalk',telegram:'Telegram'})[p]||p;
const imStatus=s=>({pending:'排队中',sending:'发送中',sent:'已获投递确认',failed:'发送失败',unknown:'结果未知，请勿直接重发',cancelled:'已取消'})[s]||s;
const sameIM=(a,b)=>!!a&&!!b&&a.platform===b.platform&&a.address===b.address;
async function loadIMList(root,valid){
  let result;
  try{result=await api('/im/contacts')}catch(e){
    if(!valid())return;
    root.replaceChildren(E('p',e.message,'muted list-empty'));$('listcount').textContent='';
    if(e.status===401){endSession();return}
    if(e.status===403||e.status===404){imContact=null;++imHistoryEpoch;++viewEpoch;$('detail').replaceChildren(E('p','即时通信权限不可用。'))}
    else if(imContact){const status=$('im-feedback');if(status)status.textContent='暂时无法验证权限或刷新消息。'}
    if(me?.role==='admin')root.append(button('管理即时通信权限',()=>showIMAdmin(),'mailrow'));
    return;
  }
  if(!valid())return;
  const rows=result.contacts||[];
  root.replaceChildren();
  if(me.role==='admin')root.append(button('管理即时通信权限',()=>showIMAdmin(),'mailrow'));
  for(const item of rows){
    const b=button(imPlatform(item.platform)+' · '+item.address,()=>showIMContact(item),'mailrow');
    if(sameIM(imContact,item))b.setAttribute('aria-current','true');
    root.append(b);
  }
  listCount(rows.length);
  if(!rows.length)root.append(E('p','暂无已授权联系人，请联系所有者。','muted list-empty'));
  if(imContact){
    if(!rows.some(x=>sameIM(x,imContact))){
      imContact=null;++imHistoryEpoch;++viewEpoch;
      $('detail').replaceChildren(E('p','联系人授权已撤销或已停用。'));layout?.list(true);
    }else await refreshIMHistory(imContact);
  }else if(!$('detail').querySelector('.im-admin')){
    $('detail').replaceChildren(E('h2','即时通信'),E('p','从左侧选择联系人。消息由 MSN Bridge 转发。','muted'));
  }
}
async function refreshIMHistory(contact){
  const epoch=viewEpoch,ticket=++imHistoryEpoch,uid=me?.id;
  const current=()=>mode==='im'&&epoch===viewEpoch&&ticket===imHistoryEpoch&&me?.id===uid&&sameIM(imContact,contact);
  try{
    const history=await api('/im/history','POST',{...contact,limit:50});
    if(!current())return;
    const log=$('im-history');if(!log)return;
    const rows=[...(history.incoming||[]).map(x=>({...x,direction:'incoming'})),...(history.outgoing||[]).map(x=>({...x,direction:'outgoing'}))];
    rows.sort((a,b)=>String(a.created_at).localeCompare(String(b.created_at))||(a.id||a.job)-(b.id||b.job));
    const atEnd=log.scrollHeight-log.scrollTop-log.clientHeight<50;
    log.replaceChildren();
    for(const x of rows){
      const bubble=E('article','','im-message '+x.direction);
      bubble.append(E('div',x.direction==='incoming'?(x.nickname||contact.address):'我 · '+imStatus(x.status),'muted'),E('div',x.body,'im-text'),E('div',x.created_at+' UTC','muted'));
      log.append(bubble);
    }
    if(!rows.length)log.append(E('p','暂无消息记录。','muted'));
    if(atEnd)log.scrollTop=log.scrollHeight;
  }catch(e){
    if(!current())return;
    if(e.status===401){endSession();return}
    if(e.status===403||e.status===404){
      imContact=null;++viewEpoch;
      $('detail').replaceChildren(E('p','即时通信权限已失效。'));layout?.list(true);
    }else{const f=$('im-feedback');if(f)f.textContent='历史消息刷新失败：'+e.message}
  }
}
async function showIMContact(item){
  if(!await leaveEditor()||mode!=='im')return;
  const contact={platform:item.platform,address:item.address};
  imContact=contact;const epoch=++viewEpoch,uid=me.id;selected=null;
  const current=()=>mode==='im'&&viewEpoch===epoch&&me?.id===uid&&sameIM(imContact,contact);
  readLayout('im:'+contact.platform+':'+contact.address);
  const d=$('detail'),log=E('div','','im-history'),panel=E('section','','im-compose');
  log.id='im-history';log.setAttribute('aria-label','即时消息历史');log.setAttribute('role','log');
  const input=field(panel,'即时消息','','textarea');input.id='im-message';input.maxLength=4000;input.rows=3;
  const feedback=E('p','','muted');feedback.id='im-feedback';feedback.setAttribute('role','status');
  let sending=false;
  const send=button('发送消息',async()=>{
    if(!current()||sending||!input.value.trim())return;
    sending=true;send.disabled=true;input.disabled=true;
    try{
      await api('/im/send','POST',{...contact,body:input.value});
      if(!current())return;
      input.value='';feedback.textContent='已加入发送队列，尚未确认投递。';
      await refreshIMHistory(contact);
    }catch(e){
      if(!current())return;
      feedback.textContent=e.message+'；请先刷新记录确认结果，不要直接重发。';
      if(e.status===403||e.status===401)await refreshIMHistory(contact);
    }finally{sending=false;send.disabled=false;input.disabled=false}
  },'primary');
  panel.append(send,feedback);
  d.replaceChildren(backButton(),E('h2',imPlatform(contact.platform)+' · '+contact.address),button('刷新消息',()=>refreshIMHistory(contact)),log,panel);
  await refreshIMHistory(contact);
}
async function showIMAdmin(){
  if(!await leaveEditor()||mode!=='im'||me?.role!=='admin')return;
  imContact=null;++imHistoryEpoch;const epoch=++viewEpoch,uid=me.id;
  const current=()=>mode==='im'&&viewEpoch===epoch&&me?.id===uid&&me.role==='admin';
  readLayout('im:admin');
  const d=$('detail'),panel=E('section','','im-admin');
  d.replaceChildren(backButton(),panel);
  panel.append(E('h2','管理即时通信权限'),E('p','权限独立于邮件角色。授权对象及联系人必须已经存在。','muted'));
  let users,contacts;
  try{[users,contacts]=await Promise.all([api('/im/admin/users'),api('/im/admin/contacts')])}
  catch(e){if(current())panel.append(E('p',e.message,'muted'));return}
  if(!current())return;
  const revision=contacts.revision;
  if(!Number.isSafeInteger(revision)||revision<0||!Array.isArray(contacts.contacts)){
    panel.append(E('p','即时通信授权版本不可用，请检查 MSN Bridge 版本。','muted'));return;
  }
  const rows=contacts.contacts;
  const person=selectField(panel,'Email 用户',[['','请选择用户'],...(users.users||[]).map(u=>[String(u.id),u.name+(u.active?'':'（已停用）')])],'');
  const target=selectField(panel,'即时通信联系人',[['','请选择联系人'],...rows.map((x,i)=>[String(i),imPlatform(x.platform)+' · '+x.address+(x.enabled?'':'（未启用）')])],'');
  const operation=selectField(panel,'权限操作',[['grant','授权'],['revoke','撤权']],'grant');
  // Explicit names avoid option text being included in label-based lookups.
  for(const [control,id,label] of [[person,'im-grant-user','Email 用户'],[target,'im-grant-contact','即时通信联系人'],[operation,'im-grant-operation','权限操作']]){
    control.id=id;control.parentElement.htmlFor=id;control.setAttribute('aria-label',label);
  }
  const feedback=E('p','','muted');feedback.setAttribute('role','status');
  const refresh=button('刷新授权页面',()=>showIMAdmin());
  const save=button('保存即时通信权限',async()=>{
    if(!current()||!person.value||target.value===''){feedback.textContent='请选择用户和联系人。';return}
    const row=rows[Number(target.value)];if(!row)return;
    const allowed=operation.value==='grant';
    save.disabled=true;
    refresh.disabled=true;
    try{
      await api('/im/admin/grant','POST',{user_id:Number(person.value),platform:row.platform,address:row.address,allowed,expected_revision:revision});
      if(current()){feedback.textContent=(allowed?'即时通信授权已保存。':'即时通信权限已撤销。')+' 请刷新授权页面后再操作。';await loadList()}
    }catch(e){if(current())feedback.textContent=(e.status===409?'授权状态已变化，请核对当前状态。':e.message)+' 请刷新授权页面后再操作。'}
    finally{refresh.disabled=false}
  },'primary');
  // A submitted page is spent, even after an ambiguous transport failure.
  // Refresh is explicit; never replay a stale or uncertain authorization.
  panel.append(save,refresh,feedback);
}
