'use strict';
// Layout state is independent from draft saving, mail actions and provider APIs.
window.inboxLayout=(()=>{
  const el=id=>document.getElementById(id), workspace=el('workspace');
  const icons={open:'M3 8h18v12H3z M3 8l3-4h12l3 4 M3 13h5l2 3h4l2-3h5',mine:'M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M4 21v-2a6 6 0 0 1 6-6h4a6 6 0 0 1 6 6v2',done:'M4 12l5 5L20 6 M20 13v7H4V4h10',archived:'M3 4h18v5H3z M5 9v11h14V9 M9 13h6',all:'M4 4h16v16H4z M4 9h16 M4 14h16',drafts:'M4 3h11l5 5v13H4z M14 3v6h6 M8 16l5-5 2 2-5 5H8z',review:'M8 4H4v17h16V4h-4 M8 3h8v4H8z M8 13l3 3 5-6',out:'M3 11l18-8-7 18-3-8z M11 13l10-10',audit:'M3 12a9 9 0 1 0 3-7 M3 4v6h6 M12 7v6l4 2',users:'M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z M2 21v-2a6 6 0 0 1 6-6h2a6 6 0 0 1 6 6v2 M17 4a4 4 0 0 1 0 7 M17 14a5 5 0 0 1 5 5v2',policy:'M12 2l2.5 7.5L22 12l-7.5 2.5L12 22l-2.5-7.5L2 12l7.5-2.5z',im:'M3 4h18v13H9l-6 4z M7 9h10 M7 13h7',rules:'M3 6h18 M3 12h18 M3 18h18 M8 3v6 M16 9v6 M10 15v6'};
  const labels={open:'收件箱',mine:'我的任务',done:'已处理',archived:'归档',all:'全部邮件',drafts:'草稿箱',review:'待审核',out:'已发送',audit:'操作记录',users:'用户管理',policy:'AI 分类',rules:'处理规则',im:'即时通信'};
  let key=null;
  function list(open){workspace.dataset.list=open?'open':'closed';el('listpane').hidden=!open;const b=el('list-toggle');b.setAttribute('aria-expanded',String(open));b.setAttribute('aria-label',open?'折叠邮件列表':'展开邮件列表');b.title=b.getAttribute('aria-label');b.textContent=open?'‹‹':'››'}
  function attachments(open){workspace.dataset.attachments=open?'open':'closed';el('attachment-pane').hidden=!open;const b=el('attachment-toggle');b.setAttribute('aria-expanded',String(open));b.setAttribute('aria-label',open?'折叠附件栏':'展开附件栏');b.title=b.getAttribute('aria-label');el('attachment-chevron').textContent=open?'›':'‹'}
  function clearFiles(){el('attachment-content').replaceChildren();const p=document.createElement('p');p.className='muted';p.textContent='暂无附件';el('attachment-content').append(p);el('attachment-count').textContent='0'}
  function reset(){key=null;list(true);attachments(false);clearFiles()}
  function read(next){if(next!==key){key=next;list(false);attachments(false);clearFiles()}el('detail').scrollTop=0}
  function fileRoot(){return el('attachment-content')}
  function count(n){el('attachment-count').textContent=String(n)}
  function decorateNav(b,k,name){b.dataset.mode=k;b.title=name;b.setAttribute('aria-label',name);const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true');const p=document.createElementNS('http://www.w3.org/2000/svg','path');p.setAttribute('d',icons[k]);svg.append(p);const label=document.createElement('span');label.textContent=labels[k]||name;b.replaceChildren(svg,label)}
  function active(k){for(const b of el('nav').querySelectorAll('button')){const yes=b.dataset.mode===k;b.classList.toggle('active',yes);if(yes)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current')}}
  function loggedIn(yes){el('searchform').hidden=!yes;el('userarea').hidden=!yes;if(yes)reset()}
  el('list-toggle').onclick=()=>list(workspace.dataset.list!=='open');el('attachment-toggle').onclick=()=>attachments(workspace.dataset.attachments!=='open');
  return {reset,read,list,attachments,fileRoot,count,decorateNav,active,loggedIn};
})();
