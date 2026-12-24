"""Repair only the 1.0.2.1 VISE runtime files from the proven official 0.9.0 bundle."""
import configparser
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import time
import zipfile

RELEASE="0.9.0"
ARCHIVE_NAME="VISE-Runner-Bundle-0.9.0-windows-x64.zip"
ARCHIVE_SHA256="267dc614118ade7307a99246eaee01c975920d6eba5134f08eb2efddff7bce6d"
ARCHIVE_PREFIX=ARCHIVE_NAME[:-4]+"/"
RELEASE_URL=f"https://github.com/letilav0/VISE/releases/download/v{RELEASE}/{ARCHIVE_NAME}"
SOURCE_URL=f"https://github.com/letilav0/VISE/tree/v{RELEASE}"
FILES={
 "ViceHook.dll":(593408,"c29b8243e7467cc4879dd30d3532521a21094838e7a2130dc32440816290b2d4"),
 "vise_core.dll":(3453440,"04d12e4d1d73b2ac91419835f56573bc11949b76bffab71738745c8ab8aacc3c"),
 "xinput1_4.dll":(147456,"5d413b7a489c162140555534951ed3c1959bf840bb6c35de3ae3737add4ab6fc"),
 "vise.ini":(80,"d34fc16617716667ad6a98ce9858e7e39a249b39bcdd1394eab8ea4542873960"),
 "plugins/vise-luau.asi":(1921536,"47591dd2796026fee52da1cc729b0e54170f37a4eb1ed58662182e66b72fa7e8"),
 "plugins/vise-vfs.asi":(568320,"f2d7e5485376b89066727081e691b1aad7849f755da88a6bc7c6f0902af715eb"),
 "profiles/1.0.2.1.json":(16974,"4716aff968e8541f5920d983673c901961a6a1db96353110e928ff70d6bdfa22"),
 "profiles/natives.1.0.2.1.json":(910645,"2ae5631f14f1c71ba3309ec6371226841128af288c10c6068c3819b2e24e15fd"),
}
# Only create when absent. Explicitly permits loose stream mods, not base archives.
VFS_CONFIG=(chr(10).join(("[vfs]", "enabled = true", "allow_rpf_overrides = false",
    "enable_stream_overrides = true","stream_dir = mods/stream","log_first_hits = true",""))).encode("ascii")
VFS_DOCUMENTATION=f"{SOURCE_URL}/plugins/vise-vfs/README.md"

class RepairError(ValueError):pass

def _hash(b):return hashlib.sha256(b).hexdigest()

def _ordinary(p,directory=False):
    try:s=p.lstat()
    except FileNotFoundError:return False
    if stat.S_ISLNK(s.st_mode) or getattr(s,"st_file_attributes",0)&0x400:
        raise RepairError("Symlink or junction in the selected runner; choose its actual folder.")
    if not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode)):
        raise RepairError("Unexpected type in the selected runner: "+p.name)
    return True

def _parents(p):
    for q in reversed((p,*p.parents)):_ordinary(q,True)

def _root(exe):
    p=Path(exe).absolute()
    if str(p).startswith(("//",chr(92)*2)) or ".." in p.parts:
        raise RepairError("Select a local, ordinary Windows runner.")
    _parents(p.parent)
    if not _ordinary(p):raise RepairError("Select an existing runner executable.")
    from runner_install import check_root
    selected=check_root(p)
    if selected!=p.parent.resolve():raise RepairError("Runner location changed.")
    if any((selected/name).exists() for name in ("game_scarlett_master.exe","game_scarlett.exe","packs.rpf","levels.rpf")):
        raise RepairError("Selected runner shares its directory with base game files. Choose a separate runner folder.")
    return selected

def _bundle_path():
    from portable_runtime import resource_root
    return resource_root()/"vise-repair"/ARCHIVE_NAME

def _official_payload(bundle):
    bundle=Path(bundle)
    _parents(bundle.parent)
    if not _ordinary(bundle) or not 1<=bundle.stat().st_size<=32*1024**2:
        raise RepairError("Verified VISE repair archive is not included in this build.")
    with bundle.open("rb") as stream:
        if hashlib.file_digest(stream,"sha256").hexdigest()!=ARCHIVE_SHA256:
            raise RepairError("Bundled VISE archive did not match the published checksum.")
        stream.seek(0)
        with zipfile.ZipFile(stream) as z:
            payload={}
            for rel,(size,digest) in FILES.items():
                n=ARCHIVE_PREFIX+rel
                matches=[v for v in z.infolist() if v.filename==n]
                if len(matches)!=1 or matches[0].file_size!=size:
                    raise RepairError("Unexpected file inventory in verified archive.")
                b=z.read(matches[0])
                if _hash(b)!=digest:raise RepairError("Verified VISE file checksum differs: "+rel)
                payload[rel]=b
            payload["vise-vfs.ini"]=VFS_CONFIG
            # Preserve the matched upstream bundle's notices; no optional plugins
            # or installer scripts are copied or run.
            for name in ("VISE.txt","Luau.txt","vicehook.txt","Kerosene.txt"):
                b=z.read(ARCHIVE_PREFIX+"licenses/"+name)
                if b"MIT License" not in b or len(b)>8192:
                    raise RepairError("Upstream license notice missing.")
                payload["SAVImports/VISE-Licenses/"+name]=b
    return payload

def _read(root,rel,limit):
    p=root/rel
    _parents(p.parent)
    if not _ordinary(p):return None
    if p.stat().st_size>limit:return Ellipsis
    with p.open("rb") as f:b=f.read(limit+1)
    return b if len(b)<=limit else Ellipsis

def _compatible_config(b,basename):
    if not isinstance(b,bytes) or not b:return False
    try:
        cfg=configparser.ConfigParser(interpolation=None)
        cfg.read_string(b.decode("utf-8-sig"))
        if basename=="vise.ini":return cfg.has_section("vise")
        v=cfg["vfs"]
        return (v.getboolean("enabled",fallback=False) and
                v.getboolean("enable_stream_overrides",fallback=False) and
                not v.getboolean("allow_rpf_overrides",fallback=True) and
                v.get("stream_dir","").replace(chr(92),"/").casefold()=="mods/stream")
    except (KeyError,ValueError,UnicodeError,configparser.Error):return False

def _report(exe,root,payload=None):
    details=[];plan=[];blocked=[];unverified=[];snap={}
    if _read(root,"plugins/vise-vfs.ini",65536) is not None:
        blocked.append("Duplicate plugins/vise-vfs.ini; choose a compatible runner without conflicting VFS settings.")
    for rel in (*FILES,"vise-vfs.ini"):
        maxsize=65536 if rel.endswith(".ini") else max(16*1024**2,FILES[rel][0])
        b=_read(root,rel,maxsize)
        if b is Ellipsis:
            blocked.append(rel+": unexpectedly large; preserved.")
            snap[rel]="oversized";continue
        snap[rel]=None if b is None else _hash(b)
        if b is None:
            plan.append(dict(file=rel,action="install",before=None));continue
        if rel.endswith(".ini"):
            if not _compatible_config(b,rel):
                blocked.append(rel+": existing config is unreadable or incompatible; preserved.")
            continue
        if len(b)==FILES[rel][0] and _hash(b)==FILES[rel][1]:
            continue
        # Replacement is limited to a nonempty, long enough exact prefix of
        # the official bytes. Never guess from filename or damage alone.
        if payload is not None and 64<=len(b)<len(payload[rel]) and payload[rel].startswith(b):
            plan.append(dict(file=rel,action="repair truncated",before=_hash(b)));continue
        if payload is None and 64<=len(b)<FILES[rel][0]:
            unverified.append(rel);continue
        if not b:
            blocked.append(rel+": empty existing file cannot be attributed to the official release; preserved.")
        else:
            structurally_valid=True
            if rel.endswith((".dll",".asi")):
                pos=int.from_bytes(b[60:64],"little")
                structurally_valid=len(b)>=64 and b[:2]==b"MZ" and 64<=pos<=len(b)-6 and b[pos:pos+6]==b"PE"+bytes((0,0,0x64,0x86))
            elif rel.endswith(".json"):
                try:structurally_valid=isinstance(json.loads(b),dict)
                except (UnicodeError,ValueError,RecursionError):structurally_valid=False
            if structurally_valid:unverified.append(rel)
            else:blocked.append(rel+": unrecognized damaged file; preserved.")
    if unverified and payload is not None and plan:
        blocked.extend(rel+": different or unrecognized file; preserved to avoid mixing runtime versions." for rel in unverified)
    if blocked:
        status="unsupported";details=blocked
    elif plan:
        status="broken" if any(x["action"]!="install" for x in plan) else "missing"
        details=[x["file"]+": "+x["action"] for x in plan]
    else:
        status="healthy";details=["Existing runtime is complete."] if unverified else ["Verified VISE runtime is complete."]
    return dict(status=status,details=details,repair_available=(payload is not None and status in ("missing","broken")),
                plan=plan if not blocked else [],runner=str(exe),release=RELEASE,snapshot=snap,
                recognized=not unverified and not blocked)

def assess(exe):
    """Read-only preflight. Healthy existing runners are left untouched."""
    try:
        exe=Path(exe).absolute(); root=_root(exe)
        first=_report(exe,root)
        if first["status"]=="unsupported":return first
        if first["status"]=="healthy" and first["recognized"]:return first
        try:files=_official_payload(_bundle_path())
        except (RepairError,OSError,KeyError,zipfile.BadZipFile) as e:
            if first["status"]=="healthy":return first
            return dict(first,details=[*first["details"],str(e)])
        result=_report(exe,root,files)
        # A complete non-matching install may be a newer compatible release.
        # Do not offer to downgrade it automatically; app may use its usual
        # non-mutating compatibility policy rather than guessing its ABI.
        if first["status"]=="healthy" and not result["plan"] and not first["plan"]:
            return first
        return result
    except (RepairError,OSError,ValueError,TimeoutError,subprocess.SubprocessError) as e:
        return dict(status="unsupported",details=[str(e)],repair_available=False,plan=[],release=RELEASE)

def _mkdir(p):
    if not _ordinary(p,True):
        _mkdir(p.parent)
        p.mkdir(exist_ok=True)
        _ordinary(p,True)

def _write(p,data,replace=False):
    _mkdir(p.parent)
    fd,n=tempfile.mkstemp(prefix=".sav-vise-",dir=p.parent)
    tmp=Path(n)
    try:
        with os.fdopen(fd,"wb") as f:
            f.write(data);f.flush();os.fsync(f.fileno())
        if replace:os.replace(tmp,p)
        elif os.name=="nt":os.rename(tmp,p)  # Windows refuses to overwrite an existing path
        else:os.link(tmp,p)  # atomically fails if the destination appeared
    finally:
        tmp.unlink(missing_ok=True)

def _backup_root(root):
    location=root/"SAVImports"/"VISE-Repair"
    _mkdir(location)
    return Path(tempfile.mkdtemp(prefix="repair-"+time.strftime("%Y%m%d-")+"-",dir=location))

def apply_verified(exe,assessment,*,confirmed=False):
    """Apply the same approved plan via the verified bundle, never updating unknowns."""
    if confirmed is not True or not isinstance(assessment,dict) or assessment.get("repair_available") is not True:
        raise RepairError("No confirmed verified repair plan.")
    exe=Path(exe).absolute(); root=_root(exe)
    payload=_official_payload(_bundle_path())
    actual=_report(exe,root,payload)
    if not actual["repair_available"] or any(actual.get(k)!=assessment.get(k) for k in ("runner","plan","snapshot","release")):
        raise RepairError("Runner contents changed since review. Check again before repair.")
    backup=_backup_root(root)
    changed=[];review=[]
    try:
        for move in actual["plan"]:
            rel=move["file"];target=root/rel
            old=_read(root,rel,16*1024**2); before=None if old is None else _hash(old) if old is not Ellipsis else "oversized"
            if before!=move["before"]:raise RepairError(rel+" changed before repair.")
            if old is not None:_write(backup/"previous"/rel,old)
            _write(target,payload[rel],replace=old is not None)
            changed.append((target,payload[rel],old))
            review.append(dict(move,sha256=_hash(payload[rel])))
        for rel,data in payload.items():
            if not rel.startswith("SAVImports/VISE-Licenses/"):continue
            old=_read(root,rel,8192)
            if old is None:
                target=root/rel;_write(target,data);changed.append((target,data,None))
            elif old!=data:
                # Keep unusual existing notice; retain the original official
                # notice alongside this transaction's receipt instead.
                _write(backup/"licenses"/Path(rel).name,data)
        final=_report(exe,root,payload)
        if final["status"]!="healthy" or not final["recognized"]:
            raise RepairError("After repair the pinned runtime could not be verified.")
        receipt={"release":RELEASE,"official_archive_sha256":ARCHIVE_SHA256,"official_archive_url":RELEASE_URL,
                 "files":review,"no_game_files_changed":True}
        _write(backup/"receipt.json",(json.dumps(receipt,indent=2)+chr(10)).encode("utf-8"))
    except BaseException as error:
        problem=[]
        for target,data,old in reversed(changed):
            try:
                if not _ordinary(target) or hashlib.sha256(target.read_bytes()).digest()!=hashlib.sha256(data).digest():
                    problem.append(str(target.relative_to(root)));continue
                if old is None:target.unlink()
                else:_write(target,old,replace=True)
            except (RepairError,OSError):
                problem.append(str(target.relative_to(root)))
        if problem:
            raise RepairError("Could not roll back all changes. Recheck: "+", ".join(problem)+"; recovery: "+str(backup)) from error
        raise
    return dict(status="healthy",details=["Verified VISE runtime ready."],changed=review,
                backup=str(backup),release=RELEASE)
