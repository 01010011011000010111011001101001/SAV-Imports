
'''Exact authorized prepared-cache restore; never accesses a game installation.'''
import hashlib,os,re,shutil,sqlite3,stat,sys,tempfile,zipfile
from pathlib import Path,PurePosixPath
from contextlib import closing
from portable_runtime import data_root,resource_root
PIN='05cb958d9775a50dd146627ce0e9002c66cb01c85905710436d8219b25b281b2'
SIZE=2987171840
MAX_ITEM=512*1024**2
class CacheMismatchError(ValueError):pass
def cache_path():
    from finished_catalog import collection_root
    return collection_root()/'SAV Imports Donors.cache'
ZIP_PIN='738f829fb78c5c34d2a3f389ce2761de6762ff7df1fda8258e6f8bdd149d1f99'
ZIP_SIZE=981503025
ZIP_NAME='SAV Imports Donors.zip'
CACHE_NAME='SAV Imports Donors.cache'

def bundled_cache_path():
    target=cache_path()
    aliases=(ZIP_NAME,'SAV.Imports.Donors.zip')
    candidates=[target,*(target.parent/name for name in aliases)]
    if getattr(sys,'frozen',False):
        candidates.extend(Path(sys.executable).resolve().parent/name for name in aliases)
    return next((p for p in candidates if p.is_file()),None)

def _expand_zip(archive,report):
    st=_ordinary(archive)
    if st.st_size!=ZIP_SIZE:raise CacheMismatchError("ZIP size does not match the verified donor release.")
    with archive.open('rb') as source:
        if hashlib.file_digest(source,'sha256').hexdigest()!=ZIP_PIN:
            raise CacheMismatchError("ZIP fingerprint does not match the verified donor release.")
        source.seek(0)
        target=cache_path()
        if target.exists():return _verify(target,report)
        target.parent.mkdir(parents=True,exist_ok=True)
        d=target.parent.lstat()
        if target.parent.is_symlink() or getattr(d,'st_file_attributes',0)&0x400 or not stat.S_ISDIR(d.st_mode):
            raise CacheMismatchError("Companion folder cannot be a link or junction.")
        if shutil.disk_usage(target.parent).free<SIZE+64*1024**2:raise CacheMismatchError("Not enough space to unpack the verified donor cache.")
        name=None
        try:
            with zipfile.ZipFile(source) as z:
                rows=z.infolist()
                if len(rows)!=1 or rows[0].filename!=CACHE_NAME or rows[0].file_size!=SIZE or rows[0].flag_bits&1:
                    raise CacheMismatchError("Unexpected donor archive contents.")
                h=hashlib.sha256();n=0
                with z.open(rows[0]) as compressed,tempfile.NamedTemporaryFile(dir=target.parent,prefix='.sav-donors-',suffix='.tmp',delete=False) as out:
                    name=Path(out.name)
                    while chunk:=compressed.read(8*1024**2):
                        n+=len(chunk)
                        if n>SIZE:raise CacheMismatchError("Donor ZIP exceeded the declared size.")
                        h.update(chunk);out.write(chunk);report(n,SIZE,'Unpacking verified donor cache')
                    out.flush();os.fsync(out.fileno())
                if n!=SIZE or h.hexdigest()!=PIN:raise CacheMismatchError("Unpacked donor cache fingerprint failed.")
            with closing(sqlite3.connect(name.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)) as db:
                if db.execute('PRAGMA integrity_check').fetchall()!=[('ok',)]:
                    raise CacheMismatchError("Unpacked donor database failed SQLite integrity.")
                members={str(row[0]) for row in db.execute("SELECT name FROM artifacts")}
                if len(members)!=132 or sum(bool(re.fullmatch(r'donors/[a-z0-9_]+[.]glb',p)) for p in members)!=129 or {p for p in members if p.startswith('references/')}!={'references/phoenix.zft','references/phoenix_hi.zft','references/phoenix_mid.zft'}:
                    raise CacheMismatchError("Donor database entry list did not match the verified release.")
            after=_ordinary(archive)
            if (st.st_mtime_ns,st.st_size)!=(after.st_mtime_ns,after.st_size):
                raise CacheMismatchError("Selected donor ZIP changed during unpacking.")
            if not target.exists():
                # Windows rename never replaces an existing cache.
                os.rename(name,target)
            else:
                _verify(target,report)
            return target
        except (zipfile.BadZipFile,sqlite3.Error) as error:
            raise CacheMismatchError("Donor ZIP failed its integrity checks.") from error
        finally:
            if name is not None:name.unlink(missing_ok=True)
def _ordinary(p):
    st=p.lstat()
    if p.is_symlink() or getattr(st,'st_file_attributes',0)&0x400 or not stat.S_ISREG(st.st_mode):raise CacheMismatchError('Selected prepared cache is not an ordinary local file.')
    return st
def _verify(p,report):
    before=_ordinary(p)
    if before.st_size!=SIZE:raise CacheMismatchError('Cache does not match the verified prepared data set. Choose its matching .cache or your authorized exported donor GLB folder.')
    h=hashlib.sha256();n=0
    with p.open('rb') as f:
        while b:=f.read(8*1024**2):
            h.update(b);n+=len(b);report(n,SIZE,'Verifying prepared cache bytes')
    after=_ordinary(p)
    if h.hexdigest()!=PIN or (before.st_mtime_ns,before.st_size)!=(after.st_mtime_ns,after.st_size):
        raise CacheMismatchError('Prepared cache content verification failed.')
    return p
_READY=None
def restore_prepared(path,report=lambda *a:None):
    global _READY
    p=Path(path).absolute()
    if _READY is not None and p==_READY[0] and _READY[1].is_dir() and _READY[2].is_dir():return _READY[1:]
    if p.suffix.lower()=='.zip':
        p=_expand_zip(p,report)
        if _READY is not None and p==_READY[0] and _READY[1].is_dir() and _READY[2].is_dir():return _READY[1:]
    p=_verify(p,report)
    root=Path(tempfile.mkdtemp(prefix='approved-donors-',dir=data_root()))
    models=root/'donors';refs=root/'references';models.mkdir();refs.mkdir()
    conn=sqlite3.connect(p.resolve().as_uri()+'?mode=ro&immutable=1',uri=True)
    try:
        conn.execute('PRAGMA query_only=ON')
        db=conn.execute('SELECT id,name,size,sha FROM artifacts ORDER BY name').fetchall()
        if len(db)!=132:raise CacheMismatchError('Unexpected approved cache content list.')
        ready=set();references=set()
        total=sum(x[2] for x in db);done=0
        for identifier,label,size,sha in db:
            rel=PurePosixPath(label)
            if len(rel.parts)!=2 or rel.as_posix()!=label or not 0<size<=MAX_ITEM or not re.fullmatch('[0-9a-f]{64}',sha):
                raise CacheMismatchError('Unapproved prepared cache path or size.')
            category,filename=rel.parts
            if category=='donors' and re.fullmatch('[a-z0-9_]+[.]glb',filename):
                dst=models/filename;ready.add(filename)
            elif category=='references' and filename in ('phoenix.zft','phoenix_hi.zft','phoenix_mid.zft'):
                dst=refs/filename;references.add(filename)
            else:raise CacheMismatchError('Prepared data contains an unexpected entry.')
            h=hashlib.sha256();n=0
            with conn.blobopen('artifacts','body',identifier,readonly=True) as src,dst.open('xb') as f:
                while b:=src.read(4*1024**2):
                    n+=len(b)
                    if n>size:raise CacheMismatchError('Oversized prepared data entry.')
                    f.write(b);h.update(b);done+=len(b);report(done,total,'Opening verified prepared donor geometry')
            if n!=size or h.hexdigest()!=sha:
                raise CacheMismatchError('Prepared data entry failed integrity check.')
        if len(ready)!=129 or len(references)!=3:
            raise CacheMismatchError('Approved prepared cache inventory changed.')
    finally:conn.close()
    _READY=(p,models,refs,len(ready));return _READY[1:]
