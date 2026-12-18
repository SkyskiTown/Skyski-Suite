"""Build separate platform archives from the tracked source; no secrets or live data."""
from pathlib import Path
import subprocess, zipfile, hashlib
root=Path(__file__).resolve().parents[1]
paths=subprocess.check_output(["git","ls-files","-z"],cwd=root).decode().split("\0")
out=root/"packages";out.mkdir(exist_ok=True)
for platform in ("Windows","Linux-Docker"):
    archive=out/f"Skyski-Shared-Email-v0.9.7-{platform}.zip"
    with zipfile.ZipFile(archive,"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
        for name in sorted(filter(None,paths)):
            if name.startswith(("packages/",".github/","scripts/","tests/fixtures/console/")):continue
            if name=="tests/console_email_live.py":continue
            if platform=="Windows" and name in {"Dockerfile","compose.yaml",".dockerignore"}:continue
            if platform=="Linux-Docker" and (name.endswith(".cmd") or name in {"windows_deploy.py","tests/test_windows_deploy.py","TEST-Windows.txt"}):continue
            z.write(root/name,name)
    with zipfile.ZipFile(archive) as z: assert z.testzip() is None
    print(archive.name,hashlib.sha256(archive.read_bytes()).hexdigest())
