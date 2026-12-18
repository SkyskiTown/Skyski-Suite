"""Server-side bounded, expiring cache of successful preview results only."""
import hashlib,json,sqlite3,time,threading,os
from pathlib import Path
from contextlib import contextmanager
MAX_SIZE=128*1024*1024
TTL=7*86400
VERSION='preview-v070-1'
LOCK=threading.RLock()
ROOT=None

def configure(root):
    global ROOT
    ROOT=Path(root)/'preview-cache.sqlite3'

@contextmanager
def db():
    with LOCK:
        c=sqlite3.connect(ROOT,timeout=5)
        try:
            c.execute('PRAGMA secure_delete=ON')
            c.execute('CREATE TABLE IF NOT EXISTS previews(key TEXT PRIMARY KEY,value BLOB NOT NULL,size INTEGER NOT NULL,created REAL NOT NULL,accessed REAL NOT NULL)')
            yield c;c.commit()
        finally:c.close()

def key(ext,data,page):
    cfg=(VERSION,ext,page,os.getenv('OFFICE_LAYOUT_ENABLED','false').lower(),os.getenv('SOFFICE_PATH',''))
    return hashlib.sha256(json.dumps(cfg).encode()+b'\0'+hashlib.sha256(data).digest()).hexdigest()

def prune(c):
    c.execute('DELETE FROM previews WHERE created<=?',(time.time()-TTL,))
    total=c.execute('SELECT COALESCE(sum(size),0) FROM previews').fetchone()[0]
    if total>MAX_SIZE:
        for k,n in c.execute('SELECT key,size FROM previews ORDER BY accessed,key').fetchall():
            c.execute('DELETE FROM previews WHERE key=?',(k,));total-=n
            if total<=MAX_SIZE:break

def get(k):
    if ROOT is None:return None
    try:
        with db() as c:
            prune(c);r=c.execute('SELECT value FROM previews WHERE key=?',(k,)).fetchone()
            if r:
                c.execute('UPDATE previews SET accessed=? WHERE key=?',(time.time(),k));return json.loads(r[0])
    except (sqlite3.Error,OSError,ValueError):return None

def put(k,v):
    if ROOT is None:return
    data=json.dumps(v,ensure_ascii=False,separators=(',',':')).encode()
    if len(data)>MAX_SIZE:return
    try:
        with db() as c:
            now=time.time();c.execute('INSERT OR REPLACE INTO previews VALUES(?,?,?,?,?)',(k,data,len(data),now,now));prune(c)
    except (sqlite3.Error,OSError):pass

def cleanup():
    if ROOT is None:return
    try:
        with db() as c:prune(c)
    except (sqlite3.Error,OSError):pass

def clear():
    if ROOT is None:return
    with db() as c:c.execute('DELETE FROM previews')
