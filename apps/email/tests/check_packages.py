"""Ensure both distribution archives include their current shared source and guides."""
from pathlib import Path
import zipfile, re, subprocess
root=Path(__file__).resolve().parents[1]
for platform in ('Windows','Linux-Docker'):
    path=root/'packages'/f'Skyski-Shared-Email-v0.9.7-{platform}.zip'
    with zipfile.ZipFile(path) as z:
        names=set(z.namelist())
        assert z.testzip() is None
        assert not any(n.startswith('tests/fixtures/console/') for n in names)
        assert 'tests/console_email_live.py' not in names
        assert '.env' not in names and not any(n.startswith('data/') for n in names)
        for n in ('app.py','account_security.py','web_push.py','workflow.py','recipient_addresses.py','static/app.js','static/notification-worker.js','static/preferences.js','static/style.css','static/index.html','static/skyski.png','README-Requirements.md','README-Appearance.md','README-Security.md'):
            assert z.read(n)==(root/n).read_bytes(), n
        if platform=='Windows':
            assert {'Install.cmd','Start.cmd','Stop.cmd','Status.cmd','Configure.cmd','windows_deploy.py'}<=names
            assert 'Dockerfile' not in names
        else:
            assert {'Dockerfile','compose.yaml','.dockerignore'}<=names
            assert not any(n.endswith('.cmd') for n in names)
        for n in names:
            if n.endswith('.md'):
                for rel in re.findall(r'!\[[^]]*\]\(([^)]+)\)',z.read(n).decode()):
                    import posixpath
                    assert posixpath.normpath(posixpath.join(posixpath.dirname(n),rel)) in names,(n,rel)
    print('PASS: package structure and shared source',platform)
