"""Capture all current application documentation images, preserving relative links."""
from pathlib import Path
import subprocess,sys,tempfile,shutil,re
root=Path(__file__).resolve().parents[1]
out=root/'docs/screenshots'
with tempfile.TemporaryDirectory() as temp:
    temp=Path(temp)
    log=[]
    for test,folder,prefix in [('docs_live.py','general',''),('templates_live.py','template','template-'),('stationery_live.py','stationery','stationery-'),('header_fields_live.py','header','header-'),('recipient_appearance_live.py','appearance',''),('account_security_live.py','security','')]:
        p=temp/folder;p.mkdir()
        r=subprocess.run([sys.executable,str(root/'tests'/test),str(p)],cwd=root,check=True,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        print(r.stdout,flush=True);log.append(test+'\n'+r.stdout)
        for f in p.glob('*.png'):
            if f.name!='demo-background.png':shutil.copyfile(f,out/(prefix+f.name))
    expected={'ai-policy','attachments','autosave','cached-preview','header-collapsed','header-expanded','inbox','login','office-preview','pending-review','reading','rules','stationery-01-stationery-template','stationery-02-stationery-designer','stationery-03-compose-stationery','stationery-04-reply-stationery','template-01-compose','template-02-select-template','template-03-template-applied','template-04-template-edit','template-05-reply-template','template-06-reply-applied','text-preview','upload-speed','recipient-chips','appearance-dark-settings','dark-compose','appearance-custom','mobile-compose','header-body-expanded','header-body-collapsed','account-security','user-management','browser-notifications'}
    generated={f.stem for f in out.glob('*.png')}
    assert generated==expected,(generated-expected,expected-generated)
    for name in ('inbox','reading','attachments'):shutil.copyfile(out/(name+'.png'),root/'docs'/('Skyski-'+name+'.png'))
    (root/'docs/theme-render-log.txt').write_text('All 34 current v0.9.7 screenshots; actual Chromium + FastAPI + SQLite, synthetic fixtures; no real mail.\n'+'\n'.join(log),encoding='utf-8')
