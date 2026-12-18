"""Restricted stationery data, rendered to MIME HTML with inline images."""
import base64, io, json, re, html
from PIL import Image
from fastapi import HTTPException

DEFAULT={'background':'#eef3f8','paper':'#ffffff','color':'#26364b','accent':'#285b83','font':'sans-serif','size':16,'header':'','footer':'','background_image':'','header_image':''}

def normalize(value):
    if not value:return ''
    try:
        if not isinstance(value,str) or len(value)>550000:raise ValueError()
        obj=json.loads(value)
        if not isinstance(obj,dict) or set(obj)-set(DEFAULT):raise ValueError()
        d={**DEFAULT,**obj}
        for k in ('background','paper','color','accent'):
            if not isinstance(d[k],str) or not re.fullmatch(r'#[0-9a-fA-F]{6}',d[k]):raise ValueError()
        if d['font'] not in ('sans-serif','serif','monospace') or type(d['size']) is not int or not 12<=d['size']<=28:raise ValueError()
        for k in ('header','footer'):
            if not isinstance(d[k],str) or len(d[k])>240:raise ValueError()
        for k in ('background_image','header_image'):
            if d[k]:image_data(d[k])
        return json.dumps(d,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    except Exception as e:raise HTTPException(400,'信纸格式无效；图片仅支持 180 KB 内的 PNG / JPEG，且最大 1600×1600') from e

def image_data(s):
    m=re.fullmatch(r'data:image/(png|jpeg);base64,([A-Za-z0-9+/=]+)',s)
    if not m:raise ValueError()
    b=base64.b64decode(m[2],validate=True)
    if len(b)>180*1024:raise ValueError()
    with Image.open(io.BytesIO(b)) as img:
        if img.format!=m[1].upper() or max(img.size)>1600 or getattr(img,'n_frames',1)!=1:raise ValueError()
        img.verify()
    return m[1],b

def render(body,value):
    d=json.loads(normalize(value)); esc=html.escape
    imgs=[]
    for k in ('background_image','header_image'):
        if d[k]:
            kind,b=image_data(d[k]); cid=k+'@skyski.local';imgs.append((kind,b,cid))
    bg='';headerimg=''
    if d['background_image']:bg=' background="cid:background_image@skyski.local" style="background-image:url(cid:background_image@skyski.local);background-position:center top;background-repeat:repeat;"'
    if d['header_image']:headerimg='<img src="cid:header_image@skyski.local" alt="" width="520" style="display:block;width:100%;max-width:520px;height:auto;margin-bottom:18px;">'
    content=esc(body).replace('\n','<br>')
    return (f'<html><body><table role="presentation" width="100%" cellspacing="0" cellpadding="24" bgcolor="{d["background"]}"{bg}><tr><td align="center"><table role="presentation" width="100%" cellspacing="0" cellpadding="28" style="max-width:600px;" bgcolor="{d["paper"]}"><tr><td style="font-family:{d["font"]};font-size:{d["size"]}px;line-height:1.7;color:{d["color"]};">{headerimg}<div style="font-size:22px;font-weight:bold;color:{d["accent"]};border-bottom:2px solid {d["accent"]};padding-bottom:12px;margin-bottom:20px;">{esc(d["header"])}</div>{content}<div style="font-size:12px;border-top:1px solid {d["accent"]};margin-top:24px;padding-top:12px;color:{d["accent"]};">{esc(d["footer"])}</div></td></tr></table></td></tr></table></body></html>',imgs)

def copy_rich_body(msg,skeleton):
    part=msg.get_body(preferencelist=('html',))
    if part and part.get_content_type()=='text/html':
        skeleton.add_alternative(part.get_content(),subtype='html')
        target=skeleton.get_payload()[-1]
        for p in msg.walk():
            if p.get('Content-ID') and p.get_content_maintype()=='image' and p.get_content_disposition()=='inline':
                target.add_related(p.get_payload(decode=True),maintype='image',subtype=p.get_content_subtype(),cid=str(p['Content-ID']))
