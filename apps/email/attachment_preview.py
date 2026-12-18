"""Bounded local previews. Never return executable source as HTML or inline PDF."""
import base64, io, json, subprocess, sys, threading, warnings, os, shutil, tempfile
from pathlib import Path
from fastapi import HTTPException

MAX_BYTES=25*1024*1024
MAX_TEXT=256*1024
MAX_PAGES=100
SLOTS=threading.BoundedSemaphore(2)
IMAGE_EXT={'.png','.jpg','.jpeg','.gif','.webp','.bmp','.tiff','.tif'}
OFFICE_EXT={'.docx','.xlsx','.pptx'}
TEXT_EXT={'.txt','.csv','.tsv','.log','.json','.xml','.md','.html','.htm','.svg','.ini','.yaml','.yml','.py','.js','.css'}

def render(name,data,page):
    import preview_cache as cache
    if len(data)>MAX_BYTES:raise HTTPException(413,'附件过大，无法在线预览，请下载')
    if not 1<=page<=MAX_PAGES:raise HTTPException(400,'预览页码超出范围')
    ext=Path(name).suffix.lower();k=cache.key(ext,data,page);hit=cache.get(k)
    if hit is not None:return {**hit,'cached':True}
    result=render_uncached(name,data,page)
    cache.put(k,result);return {**result,'cached':False}

def render_uncached(name,data,page):
    if len(data)>MAX_BYTES:raise HTTPException(413,'附件过大，无法在线预览，请下载')
    if not 1<=page<=MAX_PAGES:raise HTTPException(400,'预览页码超出范围')
    ext=Path(name).suffix.lower()
    if ext in TEXT_EXT:
        if page!=1:raise HTTPException(404,'没有此页')
        block=data[:MAX_TEXT]
        enc='utf-16' if block.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig'
        try:text=block.decode(enc)
        except UnicodeError:
            try:text=block.decode('gb18030')
            except UnicodeError:text=block.decode('utf-8','replace')
        return {'kind':'text','text':text,'truncated':len(data)>MAX_TEXT,'pages':1}
    if ext not in IMAGE_EXT|OFFICE_EXT|{'.pdf'}:raise HTTPException(415,'此文件格式暂不支持在线预览，请下载')
    if not SLOTS.acquire(blocking=False):raise HTTPException(503,'预览繁忙，请稍后再试')
    try:
        # Process boundary protects the web worker against parser crashes and timeouts.
        # Not a full OS sandbox; keep parser libraries patched.
        result=subprocess.run([sys.executable,'-I',str(Path(__file__).resolve()),ext,str(page)],input=data,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=55 if ext in OFFICE_EXT else 18,env={k:v for k,v in os.environ.items() if k in ('PATH','SYSTEMROOT','WINDIR','TEMP','TMP','LANG','LD_LIBRARY_PATH','OFFICE_LAYOUT_ENABLED','SOFFICE_PATH','PROGRAMFILES','PROGRAMFILES(X86)')})
        if result.returncode!=0 or len(result.stdout)>16*1024*1024:raise HTTPException(422,'附件无法安全渲染，可能损坏、加密或超出预览限制')
        return json.loads(result.stdout)
    except (subprocess.TimeoutExpired, OSError,ValueError):raise HTTPException(422,'附件预览失败，请下载') from None
    finally:SLOTS.release()

def office_text(ext,page,data):
    import zipfile,re
    from defusedxml import ElementTree as ET
    if page!=1:raise ValueError('page')
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names=z.namelist()
        if len(names)>5000 or len(set(names))!=len(names):raise ValueError('archive entries')
        used=0
        def xml(name):
            nonlocal used
            i=z.getinfo(name);used+=i.file_size
            if i.file_size>4*1024*1024 or used>12*1024*1024:raise ValueError('expanded size')
            return ET.fromstring(z.read(i))
        def local(e):return e.tag.rsplit('}',1)[-1]
        def texts(e,tag='t'):return ''.join(x.text or '' for x in e.iter() if local(x)==tag)
        def ordered(pattern):return sorted((n for n in names if re.fullmatch(pattern,n)),key=lambda n:int(re.search(r'(\d+)\.xml$',n)[1]))[:30]
        lines=[]
        if ext=='.docx':
            root=xml('word/document.xml');lines=[texts(p) for p in root.iter() if local(p)=='p']
        elif ext=='.pptx':
            for i,n in enumerate(ordered(r'ppt/slides/slide\d+\.xml'),1):
                lines.append('幻灯片 '+str(i));lines.extend(texts(p) for p in xml(n).iter() if local(p)=='p')
        else:
            ss=[]
            if 'xl/sharedStrings.xml' in names:ss=[texts(v) for v in xml('xl/sharedStrings.xml') if local(v)=='si']
            for n in ordered(r'xl/worksheets/sheet\d+\.xml'):
                lines.append(n)
                for row in (x for x in xml(n).iter() if local(x)=='row'):
                    vals=[]
                    for c in row:
                        if local(c)!='c':continue
                        v=next((x.text or '' for x in c if local(x)=='v'),'');t=c.get('t')
                        if t=='s' and v.isdigit() and int(v)<len(ss):v=ss[int(v)]
                        elif t=='inlineStr':v=texts(c)
                        vals.append(c.get('r','')+': '+v)
                    lines.append('  |  '.join(vals))
                    if len(lines)>5000:break
                if len(lines)>5000:break
        txt='\n'.join(lines);b=txt.encode('utf-8');return {'kind':'text','text':b[:MAX_TEXT].decode('utf-8','ignore'),'truncated':len(b)>MAX_TEXT or len(lines)>5000,'pages':1,'simplified':True}

def office_layout(ext,page,data):
    # Explicit opt-in: external documents are untrusted and LO is not an OS sandbox.
    if os.getenv('OFFICE_LAYOUT_ENABLED','false').lower()!='true':return None
    exe=os.getenv('SOFFICE_PATH') or shutil.which('libreoffice') or shutil.which('soffice')
    if not exe and os.name=='nt':
        exe=next((str(p) for p in [Path(os.environ.get('PROGRAMFILES',r'C:\Program Files'))/'LibreOffice/program/soffice.com',Path(os.environ.get('PROGRAMFILES(X86)',r'C:\Program Files (x86)'))/'LibreOffice/program/soffice.com'] if p.is_file()),None)
    if not exe:return None
    import zipfile
    from defusedxml import ElementTree as ET
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        entries=z.infolist();names=[x.filename for x in entries]
        if len(entries)>5000 or len(set(names))!=len(names) or sum(x.file_size for x in entries)>100*1024*1024:raise ValueError('unsafe package')
        if '[Content_Types].xml' not in names:return None
        for f in entries:
            n=f.filename.lower()
            if any(p in ('..','') for p in n.rstrip('/').split('/')) or '\\' in n or ':' in n or f.flag_bits&1:raise ValueError('unsafe entry')
            if any(x in n for x in ('vbaproject','/embeddings/','/activex/','/externallinks/','/macros/','/connections.xml','/querytables/')):raise ValueError('active content')
            if n.endswith(('.xml','.rels')):
                if f.file_size>12*1024*1024:raise ValueError('xml size')
                root=ET.fromstring(z.read(f))
                for e in root.iter():
                    tag=e.tag.rsplit('}',1)[-1].lower()
                    if str(e.get('TargetMode','')).lower()=='external' or tag in ('dde','ddelink','oleobject','externalreference','externaldata','altchunk','attachedtemplate'):
                        raise ValueError('external or active content')
                    if tag in ('instrtext','fldsimple') and any(x in ((e.text or '')+' '+str(e.attrib)).upper() for x in ('DDE','INCLUDETEXT','INCLUDEPICTURE','LINK ','DATABASE','HTTP:','HTTPS:','FILE:')):raise ValueError('external field')
                    if tag=='f' and e.text and any(x in e.text.upper() for x in ('WEBSERVICE','HYPERLINK','RTD(','DDE','[','HTTP:','HTTPS:','FILE:','|')):raise ValueError('external formula')
    with tempfile.TemporaryDirectory(prefix='inbox-office-') as tmp:
        root=Path(tmp);profile=root/'profile';user=profile/'user';user.mkdir(parents=True)
        (user/'registrymodifications.xcu').write_text('<?xml version="1.0" encoding="UTF-8"?><oor:items xmlns:oor="http://openoffice.org/2001/registry"><item oor:path="/org.openoffice.Office.Common/Security/Scripting"><prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop></item><item oor:path="/org.openoffice.Office.Calc/Content/Update"><prop oor:name="Link" oor:op="fuse"><value>0</value></prop></item></oor:items>',encoding='utf-8')
        source=root/('source'+ext);source.write_bytes(data)
        target=root/'source.pdf'
        filters={'.docx':'writer_pdf_Export','.xlsx':'calc_pdf_Export','.pptx':'impress_pdf_Export'}
        opts=json.dumps({'PageRange':{'type':'string','value':'1-100'}},separators=(',',':'))
        result=subprocess.run([exe,'-env:UserInstallation='+profile.as_uri(),'--headless','--nologo','--nodefault','--norestore','--convert-to','pdf:'+filters[ext]+':'+opts,'--outdir',str(root),str(source)],cwd=tmp,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=35,env={**os.environ,'HOME':tmp,'TMPDIR':tmp,'TEMP':tmp,'TMP':tmp})
        if result.returncode or not target.is_file() or target.stat().st_size>64*1024*1024:raise ValueError('conversion failed')
        result=worker('.pdf',page,target.read_bytes());result['office_layout']=True;return result

def worker(ext,page,data):
    if ext in OFFICE_EXT:
        result=office_layout(ext,page,data)
        return result if result is not None else office_text(ext,page,data)
    from PIL import Image
    Image.MAX_IMAGE_PIXELS=20_000_000
    warnings.simplefilter('error',Image.DecompressionBombWarning)
    if ext=='.pdf':
        import pypdfium2 as pdfium
        doc=pdfium.PdfDocument(data)
        pages=len(doc)
        if not 1<=page<=min(pages,MAX_PAGES):raise ValueError('page')
        p=doc[page-1];w,h=p.get_size()
        if not 0<w<100000 or not 0<h<100000:raise ValueError('size')
        bmp=p.render(scale=min(2,1600/max(w,h)))
        image=bmp.to_pil().copy();bmp.close();p.close();doc.close()
    else:
        if page!=1:raise ValueError('page')
        pages=1
        with Image.open(io.BytesIO(data),formats=['PNG','JPEG','GIF','WEBP','BMP','TIFF']) as src:
            if src.width*src.height>20_000_000:raise ValueError('size')
            src.thumbnail((1600,1600));image=src.convert('RGBA' if 'A' in src.getbands() else 'RGB')
    out=io.BytesIO();image.save(out,format='PNG');image.close()
    return {'kind':'image','image':base64.b64encode(out.getvalue()).decode('ascii'),'pages':min(pages,MAX_PAGES),'total_pages':pages}

if __name__=='__main__':
    # Linux per-process resource limits; Windows relies on byte/pixel bounds and parent timeout.
    try:
        import resource
        limit=(2048 if sys.argv[1] in OFFICE_EXT else 768)*1024*1024
        resource.setrlimit(resource.RLIMIT_AS,(limit,limit))
        cpu=40 if sys.argv[1] in OFFICE_EXT else 15
        resource.setrlimit(resource.RLIMIT_CPU,(cpu,cpu))
    except ImportError:pass
    print(json.dumps(worker(sys.argv[1],int(sys.argv[2]),sys.stdin.buffer.read(MAX_BYTES+1))))
