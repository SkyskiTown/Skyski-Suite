'use strict';
(function(){
function validAddress(value){
  if(typeof value!=="string"||value.length>254)return false;
  const parts=value.split("@");if(parts.length!==2)return false;
  const [local,domain]=parts;
  return local.length<=64&&/^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*$/.test(local)&&domain.length<=253&&domain.includes(".")&&domain.split(".").every(p=>/^[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?$/.test(p))&&/^(?:[A-Za-z]{2,63}|xn--[A-Za-z0-9-]{1,59})$/i.test(domain.split(".").at(-1));
}
function cleanAddress(s){return s.endsWith(".")&&validAddress(s.slice(0,-1))?s.slice(0,-1):s}
function splitAddresses(s){return String(s||"").split(/[\s,，、;；。]+/u).filter(Boolean).map(cleanAddress)}
function resolveTheme(p,deviceDark,now){
  if(p.mode==="system")return deviceDark?"dark":"light";
  if(p.mode!=="schedule")return p.mode==="dark"?"dark":"light";
  const m=s=>Number(s.slice(0,2))*60+Number(s.slice(3)),a=m(p.darkAt),b=m(p.lightAt),n=now.getHours()*60+now.getMinutes();
  return a===b?"light":(a<b?n>=a&&n<b:n>=a||n<b)?"dark":"light";
}

function mountRecipients(source){
  const label=source.parentElement,group=document.createElement('div'),entry=document.createElement('input'),chips=document.createElement('div'),hint=document.createElement('p');
  group.className='recipient-box';chips.className='recipient-chips';hint.className='recipient-hint muted';
  entry.type='text';entry.id='recipient-entry';entry.autocomplete='off';entry.spellcheck=false;entry.setAttribute('aria-label','收件人');entry.setAttribute('aria-describedby','recipient-hint');entry.placeholder='输入邮箱地址';hint.id='recipient-hint';hint.setAttribute('aria-live','polite');
  source.hidden=true;source.tabIndex=-1;source.removeAttribute('aria-label');source.setAttribute('aria-hidden','true');label.htmlFor=entry.id;label.classList.add('recipient-label');
  group.append(chips,entry);label.after(group,hint);
  let tokens=splitAddresses(source.value),composing=false;
  const separator=/[\s,，、;；。]/u;
  function joined(items=tokens,raw=entry.value){return [...items,...splitAddresses(raw)].join(', ')}
  function sync(){source.value=joined();source.dispatchEvent(new Event('input',{bubbles:true}));}
  function refreshHint(error=''){
    const bad=tokens.filter(x=>!validAddress(x)).length;
    hint.textContent=error||(bad?bad+' 个地址格式无效，请点击红色地址修改。':'空格、顿号、逗号、分号、中文句号或回车确认；点击色块可修改。');
    hint.classList.toggle('recipient-error',!!error||bad>0);
    entry.setAttribute('aria-invalid',String(bad>0));
    const remaining=Math.max(0,1000-tokens.join(', ').length-(tokens.length?2:0));
    entry.maxLength=remaining;
    entry.placeholder=tokens.length?'继续输入邮箱地址':'输入邮箱地址';
  }
  function editable(){return !source.disabled}
  function draw(){
    chips.replaceChildren();
    for(const [i,address] of tokens.entries()){
      const item=document.createElement('span'),edit=document.createElement('button'),remove=document.createElement('button'),ok=validAddress(address);
      item.className='recipient-chip '+(ok?'valid':'invalid');item.title=ok?'地址格式有效（未验证是否存在）':'地址格式无效';
      edit.type=remove.type='button';edit.className='recipient-edit';remove.className='recipient-remove';edit.textContent=address;remove.textContent='×';
      edit.setAttribute('aria-label',(ok?'编辑有效地址 ':'编辑无效地址 ')+address);remove.setAttribute('aria-label','移除收件人 '+address);
      edit.disabled=remove.disabled=source.disabled;
      // Preserve any unfinished input before editing an existing chip.
      edit.addEventListener('click',()=>{if(!editable())return;if(!commit())return;const a=tokens.splice(i,1)[0];if(a===undefined)return;entry.value=a;draw();sync();entry.focus();entry.select()});
      remove.addEventListener('click',()=>{if(!editable())return;tokens.splice(i,1);draw();sync();entry.focus()});
      item.append(edit,remove);chips.append(item);
    }
    refreshHint();
  }
  function commit(){
    const next=[...tokens,...splitAddresses(entry.value)];
    if(next.join(', ').length>1000){refreshHint('收件人总长度不能超过 1000 字符，请缩短后重试。');return false;}
    if(!entry.value)return true;
    tokens=next;entry.value='';draw();sync();return true;
  }
  function onInput(){
    if(composing||!editable())return;
    const value=entry.value;
    if(separator.test(value)){
      const parts=value.split(/[\s,，、;；。]+/u),tail=parts.pop()||'',next=[...tokens,...parts.filter(Boolean).map(cleanAddress)];
      if(joined(next,tail).length>1000){refreshHint('收件人总长度不能超过 1000 字符。');return;}
      tokens=next;entry.value=tail;draw();
    }
    sync();
  }
  entry.addEventListener('compositionstart',()=>composing=true);
  entry.addEventListener('compositionend',()=>{composing=false;onInput()});
  entry.addEventListener('input',onInput);
  entry.addEventListener('keydown',e=>{
    if(!editable()||composing||e.isComposing)return;
    if(e.key==='Enter'||(e.key.length===1&&separator.test(e.key))){e.preventDefault();commit();}
    if(e.key==='Backspace'&&!entry.value&&tokens.length){e.preventDefault();entry.value=tokens.pop();draw();sync();}
  });
  entry.addEventListener('paste',e=>{
    if(!editable())return;
    const pasted=e.clipboardData?.getData('text');if(pasted===undefined)return;
    e.preventDefault();
    const raw=entry.value.slice(0,entry.selectionStart)+pasted+entry.value.slice(entry.selectionEnd);
    const next=[...tokens,...splitAddresses(raw)];
    if(next.join(', ').length>1000){refreshHint('粘贴内容超出收件人长度上限，未改变已有地址。');return;}
    tokens=next;entry.value='';draw();sync();
  });
  entry.addEventListener('blur',e=>{if(!composing&&!group.contains(e.relatedTarget))commit()});
  group.addEventListener('click',e=>{if(e.target===group&&editable())entry.focus()});
  const observer=new MutationObserver(()=>{entry.disabled=source.disabled;group.classList.toggle('disabled',source.disabled);for(const b of chips.querySelectorAll('button'))b.disabled=source.disabled});
  observer.observe(source,{attributes:true,attributeFilter:['disabled']});
  // Commit pending text before validating, while allowing invalid drafts to persist.
  function check(){if(!commit())return false;if(!tokens.length||tokens.some(x=>!validAddress(x))){refreshHint(tokens.length?'请修正所有无效收件人后再提交审核。':'请至少填写一个有效收件人。');entry.focus();return false;}return true;}
  draw();source.value=joined();return {check,close:()=>observer.disconnect()};
}

const defaults={
 light:{header:'#fafbfc',sidebar:'#f5f7f9',list:'#f7f9fb',paper:'#f6f8fa',field:'#edf1f5',text:'#18263b',accent:'#1765e8'},
 dark:{header:'#252e39',sidebar:'#1d2630',list:'#202a35',paper:'#1a232d',field:'#141c25',text:'#e6edf5',accent:'#2563c7'}
};
const fresh=()=>({mode:'light',darkAt:'20:00',lightAt:'07:00',font:14,density:'normal',palettes:{light:null,dark:null}});
const isColor=x=>typeof x==='string'&&/^#[0-9a-f]{6}$/i.test(x);
function luminance(c){const [r,g,b]=[1,3,5].map(i=>parseInt(c.slice(i,i+2),16)/255).map(v=>v<=.04045?v/12.92:Math.pow((v+.055)/1.055,2.4));return .2126*r+.7152*g+.0722*b}
function contrast(a,b){const x=luminance(a),y=luminance(b);return (Math.max(x,y)+.05)/(Math.min(x,y)+.05)}
function mixColor(a,b,t){return '#'+[1,3,5].map(i=>Math.round(parseInt(a.slice(i,i+2),16)*(1-t)+parseInt(b.slice(i,i+2),16)*t).toString(16).padStart(2,'0')).join('')}
function readableMix(base,tint,text,amount){
 for(let t=amount;t>=.005;t/=2){const c=mixColor(base,tint,t);if(contrast(text,c)>=4.5)return c}
 return base;
}
function buttonColors(p){
 const bg=readableMix(p.field,p.text,p.text,.10),hover=readableMix(p.field,p.text,p.text,.18);
 const active=readableMix(p.list,p.accent,p.text,.46);
 return {bg,hover,active,'active-hover':readableMix(active,p.text,p.text,.10),
  border:mixColor(p.field,p.text,.42),focus:p.text,
  'primary-hover':mixColor(p.accent,'#000000',.16),
  'disabled-text':readableMix(p.text,p.field,p.field,.32)};
}
function checkPalette(v){return v&&Object.keys(defaults.light).every(k=>isColor(v[k]))&&['header','sidebar','list','paper','field'].every(k=>contrast(v.text,v[k])>=4.5)&&contrast('#ffffff',v.accent)>=4.5}
const isTime=s=>typeof s==='string'&&/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(s);
function normalize(p){
 const d=fresh();if(!p||typeof p!=='object')return d;
 if(['light','dark','system','schedule'].includes(p.mode))d.mode=p.mode;
 if(isTime(p.darkAt)&&isTime(p.lightAt)&&p.darkAt!==p.lightAt){d.darkAt=p.darkAt;d.lightAt=p.lightAt;}
 if([12,14,16,18].includes(p.font))d.font=p.font;
 if(['normal','compact'].includes(p.density))d.density=p.density;
 for(const k of ['light','dark'])if(checkPalette(p.palettes?.[k]))d.palettes[k]={...p.palettes[k]};
 return d;
}
let account=null,prefs=fresh(),preview=null,dialog=null;
const media=window.matchMedia('(prefers-color-scheme: dark)');
const root=document.documentElement;
function apply(p=preview||prefs){
 const scheme=resolveTheme(p,media.matches,new Date()),palette=p.palettes[scheme]||defaults[scheme];
 root.dataset.skyskiTheme=scheme;root.dataset.skyskiCustom=String(!!p.palettes[scheme]);root.dataset.skyskiDensity=p.density;root.style.colorScheme=scheme;root.style.setProperty('--ui-font',p.font+'px');
 for(const k of Object.keys(defaults.light))root.style.setProperty('--ui-'+k,palette[k]);
 for(const [k,v] of Object.entries(buttonColors(palette)))root.style.setProperty('--ui-button-'+k,v);
}
function setUser(id){
 if(account===id)return;
 if(dialog?.open)dialog.close();
 account=id;preview=null;prefs=fresh();
 if(id!==null)try{prefs=normalize(JSON.parse(localStorage.getItem('skyski.appearance.v1:'+id)||'null'))}catch{}
 apply();
}
function showAppearance(){
 if(account===null||dialog?.open)return;
 const dialogAccount=account,saved=normalize(prefs);let draft=normalize(prefs),target=resolveTheme(draft,media.matches,new Date());
 dialog=document.createElement('dialog');dialog.className='appearance-dialog';dialog.setAttribute('aria-label','外观设置');
 const make=(tag,text='',cls='')=>{const e=document.createElement(tag);e.textContent=text;if(cls)e.className=cls;return e};
 const title=make('h2','外观设置'),desc=make('p','仅影响当前账户在此浏览器中的显示，不改变邮件信纸、附件及发件内容。','muted'),form=make('div','','appearance-form'),error=make('p','','recipient-error'),actions=make('div','','actions');error.setAttribute('aria-live','polite');
 const field=(name,el,parent=form)=>{const l=make('label',name);el.setAttribute('aria-label',name);l.append(el);parent.append(l);return el};
 const select=(name,items,val,parent=form)=>{const el=make('select');for(const [v,n] of items){const o=make('option',n);o.value=v;el.append(o)}el.value=val;return field(name,el,parent)};
 const btn=(name,fn,cls='')=>{const b=make('button',name,cls);b.type='button';b.onclick=fn;return b};
 const mode=select('显示模式',[['light','浅色'],['dark','暗黑'],['system','跟随设备'],['schedule','定时切换']],draft.mode);
 const times=make('div','','appearance-times');form.append(times);
 const time=(name,v)=>{const el=make('input');el.type='time';el.value=v;return field(name,el,times)};
 const darkAt=time('进入暗黑模式',draft.darkAt),lightAt=time('进入浅色模式',draft.lightAt);
 const font=select('界面字号',[[12,'小'],[14,'标准'],[16,'大'],[18,'特大']],draft.font),density=select('显示密度',[['normal','标准'],['compact','紧凑']],draft.density);
 form.append(make('h3','自定义颜色'));
 const pick=select('编辑配色方案',[['light','浅色方案'],['dark','暗黑方案']],target),colors=make('div','','appearance-colors');form.append(colors);
 const labels={header:'顶栏',sidebar:'左侧导航',list:'邮件列表及附件栏',paper:'正文区域',field:'输入框及内部栏目',text:'文字',accent:'主要操作按钮'};
 const inputs={};for(const [k,n] of Object.entries(labels)){const el=make('input');el.type='color';inputs[k]=field(n,el,colors)}
 function loadColors(){const p=draft.palettes[target]||defaults[target];for(const k in inputs)inputs[k].value=p[k]}
 function readOptions(){draft.mode=mode.value;draft.darkAt=darkAt.value;draft.lightAt=lightAt.value;draft.font=Number(font.value);draft.density=density.value;times.hidden=draft.mode!=='schedule'}
 function valid(){if(draft.mode==='schedule'&&(!isTime(draft.darkAt)||!isTime(draft.lightAt)||draft.darkAt===draft.lightAt)){error.textContent='两个切换时间必须有效且不同。';return false;}for(const k of ['light','dark'])if(draft.palettes[k]&&!checkPalette(draft.palettes[k])){error.textContent='文字与背景或白字与强调色的对比度不足，请调整至至少 4.5:1。';return false;}error.textContent='';return true}
 function update(){readOptions();if(valid()){preview=draft;apply()}}
 for(const el of [darkAt,lightAt,font,density])el.addEventListener('change',update);
 mode.addEventListener('change',()=>{readOptions();if(valid()){target=resolveTheme(draft,media.matches,new Date());pick.value=target;loadColors()}update()});
 pick.addEventListener('change',()=>{target=pick.value;loadColors()});
 for(const el of Object.values(inputs))el.addEventListener('input',()=>{draft.palettes[target]=Object.fromEntries(Object.entries(inputs).map(([k,v])=>[k,v.value]));update()});
 form.append(btn('恢复当前方案默认配色',()=>{draft.palettes[target]=null;loadColors();update()}));
 let accepted=false;
 actions.append(btn('保存设置',()=>{readOptions();if(!valid())return;prefs=normalize(draft);preview=null;let persisted=true;try{localStorage.setItem('skyski.appearance.v1:'+account,JSON.stringify(prefs))}catch{persisted=false}accepted=true;apply();dialog.close();if(!persisted)window.alert('浏览器禁止保存设置，本次会话仍生效。')},'primary'),btn('取消',()=>dialog.close()),btn('全部恢复默认',()=>{draft=fresh();mode.value=draft.mode;darkAt.value=draft.darkAt;lightAt.value=draft.lightAt;font.value=draft.font;density.value=draft.density;loadColors();update()}));
 dialog.append(title,desc,form,error,actions);document.body.append(dialog);dialog.addEventListener('close',()=>{if(!accepted&&account===dialogAccount)prefs=saved;preview=null;apply();dialog.remove();dialog=null},{once:true});loadColors();update();dialog.showModal();
}
media.addEventListener('change',()=>apply());setInterval(()=>apply(),15000);document.addEventListener('visibilitychange',()=>apply());apply();

window.SkyskiUI={mountRecipients,setUser,showAppearance};document.getElementById('appearance-settings')?.addEventListener('click',showAppearance);
})();
