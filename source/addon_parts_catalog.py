"""Opt-in, versioned add-on part downloads beside the portable executable.

This provider installs validated data only; it does not publish, execute, or read
a repository URL from user-provided metadata. No network activity on import.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from addon_asset_validation import KINDS, validate_addon_glb
from addon_commit import STEERING_REPLACEMENT_ENABLED
from finished_catalog import (
    OWNER, ID_RE, VER_RE, SHA_RE, REDIRECT_HOSTS,
    CatalogError, _json, _token, _name, collection_root,
)

CATALOG_URL=f"https://raw.githubusercontent.com/{OWNER}/SAV-Imports-Vehicles/main/parts/catalog.json"
RAW_PREFIX=f"/{OWNER}/SAV-Imports-Vehicles/main/parts/"
RELEASE_PREFIX=f"/{OWNER}/SAV-Imports-Vehicles/releases/download/"
MANIFEST_LIMIT=2*1024*1024
MAX_ENTRIES=256
LIMITS={"asset":128*1024*1024,"thumbnail":1024*1024}
EXTENSIONS={"asset":(".glb",),"thumbnail":(".jpg",".jpeg",".png")}
PATH=re.compile(r"[A-Za-z0-9._/-]+",re.ASCII)


def parts_root():
    return collection_root()/"Parts"


def _url(url, *, kind=None, catalog=False, redirect=False, from_release=False):
    if catalog:
        if url!=CATALOG_URL:raise CatalogError("Unexpected parts catalog URL or redirect.")
        return url
    if not isinstance(url,str) or len(url)>8192 or not url.isascii() or any(c.isspace() or ord(c)<32 for c in url):
        raise CatalogError("Invalid parts download URL.")
    loc=urlsplit(url)
    try: port=loc.port
    except ValueError as e:raise CatalogError("Invalid parts download port.") from e
    if loc.scheme!="https" or loc.username is not None or loc.password is not None or port is not None or loc.fragment:
        raise CatalogError("Parts downloads require approved HTTPS URLs.")
    host=loc.hostname
    if redirect and from_release and host in REDIRECT_HOSTS and loc.path.startswith("/") and loc.query:
        # Signed GitHub delivery URL is allowed only as redirect from this
        # repository's approved release path, never supplied by the manifest.
        return url
    if host=="raw.githubusercontent.com" and loc.path.startswith(RAW_PREFIX):
        suffix=loc.path[len(RAW_PREFIX):]
    elif host=="github.com" and loc.path.startswith(RELEASE_PREFIX):
        suffix=loc.path[len(RELEASE_PREFIX):]
        if len(suffix.split("/"))!=2:raise CatalogError("Invalid GitHub release asset path.")
    else:
        raise CatalogError("Parts files must belong to the official parts repository.")
    if (loc.query or not PATH.fullmatch(suffix) or
        any(part in ("",".","..") for part in suffix.split("/"))):
        raise CatalogError("Unsafe parts download path.")
    if kind and not suffix.lower().endswith(EXTENSIONS[kind]):
        raise CatalogError("Wrong parts asset extension.")
    return url


def _meta_text(value,max_chars):
    if not isinstance(value,str) or not 1<=len(value)<=max_chars or not value.strip() or any(ord(c)<32 or 127<=ord(c)<160 or c in "‮⁦⁧⁨⁩" for c in value):
        raise CatalogError("Invalid attribution text.")
    return value


def _entry(row):
    if not isinstance(row,dict):raise CatalogError("Invalid parts entry.")
    identifier=_token(row.get("id"),ID_RE); version=_token(row.get("version"),VER_RE)
    label=_name(row.get("label",row.get("name")))
    kind=row.get("kind",row.get("type"))
    if not isinstance(kind,str) or kind not in KINDS:raise CatalogError("Unsupported part kind.")
    files=row.get("files")
    if not isinstance(files,dict) or set(files) not in ({"asset"},{"asset","thumbnail"}):
        raise CatalogError("Each part requires a GLB and may include a thumbnail.")
    clean={}
    for key,spec in files.items():
        if not isinstance(spec,dict):raise CatalogError("Invalid parts file descriptor.")
        url=_url(spec.get("url"),kind=key); digest=spec.get("sha256");size=spec.get("bytes")
        if not isinstance(digest,str) or not SHA_RE.fullmatch(digest) or type(size) is not int or not 1<=size<=LIMITS[key]:
            raise CatalogError("Invalid parts file size or SHA-256.")
        clean[key]={"url":url,"sha256":digest,"bytes":size}
    provenance=row.get("provenance")
    if not isinstance(provenance,dict):raise CatalogError("Published parts need provenance and license metadata.")
    attribution={key:_meta_text(provenance.get(key),limit) for key,limit in (("author",160),("license",180),("source",512))}
    for key in ("title","modifications","license_url"):
        if key in provenance:attribution[key]=_meta_text(provenance[key],512)
    if not attribution["source"].startswith("https://"):
        raise CatalogError("Published parts need an HTTPS attribution source.")
    result={"id":identifier,"version":version,"label":label,"kind":kind,"files":clean,"provenance":attribution}
    if "complete_wheel" in row:
        flag=row["complete_wheel"]
        if type(flag) is not bool or kind!="wheel":raise CatalogError("Complete wheel metadata is only allowed as a Boolean on wheel entries.")
        result["complete_wheel"]=flag
    if "complete_spoiler" in row:
        flag=row["complete_spoiler"]
        if type(flag) is not bool or kind!="spoiler":raise CatalogError("Complete spoiler metadata is only allowed as a Boolean on spoiler entries.")
        result["complete_spoiler"]=flag
    return result


def parse_catalog(raw):
    if len(raw)>MANIFEST_LIMIT:raise CatalogError("Parts catalog is too large.")
    data=_json(raw)
    if not isinstance(data,dict) or type(data.get("schema")) is not int or data["schema"]!=1 or not isinstance(data.get("parts"),list) or len(data["parts"])>MAX_ENTRIES:
        raise CatalogError("Unsupported parts catalog schema.")
    result=[];seen=set()
    for item in data["parts"]:
        if isinstance(item,dict) and item.get("kind",item.get("type"))=="steering" and not STEERING_REPLACEMENT_ENABLED:continue
        row=_entry(item);key=(row["id"],row["version"])
        if key in seen:raise CatalogError("Duplicate part version.")
        seen.add(key);result.append(row)
    return result


class _Redirect(HTTPRedirectHandler):
    max_redirections=3
    max_repeats=1
    def __init__(self,kind,catalog,from_release):
        self.kind=kind;self.catalog=catalog;self.from_release=from_release
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        _url(newurl,kind=self.kind,catalog=self.catalog,redirect=True,from_release=self.from_release)
        return super().redirect_request(req,fp,code,msg,headers,newurl)


def _network(url,limit,sink,*,kind=None,catalog=False,exact=None,digest=None):
    _url(url,kind=kind,catalog=catalog)
    from_release=urlsplit(url).hostname=="github.com"
    try:
        opener=build_opener(_Redirect(kind,catalog,from_release))
        with opener.open(Request(url,headers={"User-Agent":"SAV-Imports-Parts/1","Accept-Encoding":"identity"}),timeout=20) as response:
            _url(response.geturl(),kind=kind,catalog=catalog,redirect=True,from_release=from_release)
            if response.headers.get("Content-Encoding","identity").lower()!="identity":raise CatalogError("Unexpected HTTP content encoding.")
            content_length=response.headers.get("Content-Length")
            if content_length is not None:
                try: length=int(content_length)
                except ValueError as e:raise CatalogError("Invalid remote content length.") from e
                if not 0<=length<=limit or exact is not None and exact!=length:
                    raise CatalogError("Remote file size does not match the parts catalog.")
            total=0; sha=hashlib.sha256()
            while True:
                chunk=response.read(min(65536,limit-total+1))
                if not chunk:break
                total+=len(chunk)
                if total>limit:raise CatalogError("Oversized parts download.")
                sha.update(chunk);sink.write(chunk)
            if exact is not None and total!=exact:raise CatalogError("Incomplete parts download.")
            if digest is not None and sha.hexdigest()!=digest:raise CatalogError("Part hash does not match the catalog.")
    except HTTPError as e:
        if catalog and e.code in (401,403,404):raise CatalogError("Parts catalog is unavailable or not public yet. Your local parts remain available.") from e
        raise CatalogError(f"Parts download returned HTTP {e.code}.") from e
    except (OSError,URLError,TimeoutError) as e:
        raise CatalogError("Could not reach the parts repository. Your local parts remain available.") from e


def fetch_catalog():
    """Explicit network action; nothing is installed here."""
    out=io.BytesIO(); _network(CATALOG_URL,MANIFEST_LIMIT,out,catalog=True)
    return parse_catalog(out.getvalue())


def _download(files,key,sink):
    spec=files[key]
    _network(spec["url"],min(spec["bytes"],LIMITS[key]),sink,kind=key,exact=spec["bytes"],digest=spec["sha256"])


def _thumbnail(raw):
    from PIL import Image
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in ("PNG","JPEG") or getattr(image,"is_animated",False) or not 0<image.width<=1024 or not 0<image.height<=1024:
                raise CatalogError("Part thumbnail is not a supported small static PNG/JPEG.")
            image.verify()
    except (OSError,ValueError,SyntaxError,Image.DecompressionBombError) as e:
        if isinstance(e,CatalogError):raise
        raise CatalogError("Invalid parts thumbnail.") from e
    return raw


def fetch_thumbnail(row):
    """Explicit remote thumbnail fetch; display the verified original bytes."""
    row=_entry(row)
    if row["kind"]=="steering" and not STEERING_REPLACEMENT_ENABLED:return None
    if "thumbnail" not in row["files"]:return None
    buf=io.BytesIO();_download(row["files"],"thumbnail",buf)
    return _thumbnail(buf.getvalue())


def _safe(p, *, directory=True, missing=False):
    try: st=p.lstat()
    except FileNotFoundError:
        if missing:return False
        raise
    if stat.S_ISLNK(st.st_mode) or getattr(st,"st_file_attributes",0)&0x400:
        raise CatalogError("Symlinks and junctions are not allowed in part storage.")
    if not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode)):
        raise CatalogError("Unexpected file or directory in part storage.")
    return True


def _base(root,create=False):
    p=Path(root) if root is not None else parts_root()
    p=p.absolute()
    if not p.is_absolute() or str(p).startswith(("//",chr(92)*2)) or ".." in p.parts:
        raise CatalogError("Part storage must be a local directory.")
    for q in reversed((p,*p.parents)):
        if not _safe(q,missing=True) and create:
            q.mkdir(exist_ok=True)
            _safe(q)
    return p


def _match(p,spec):
    _safe(p,directory=False)
    if p.stat().st_size!=spec["bytes"]:raise CatalogError("Part file size differs from its receipt.")
    with p.open("rb") as f:
        sha=hashlib.file_digest(f,"sha256").hexdigest()
    if sha!=spec["sha256"]:raise CatalogError("Part file hash differs from its receipt.")


def _local(base,package,row,validation=None):
    rowid,version=row["id"],row["version"]
    front=package.relative_to(base).as_posix()
    result={"id":rowid+"--"+version,"part_id":rowid,"version":version,"label":row["label"],"kind":row["kind"],
            "path":front+"/part.glb","sha256":row["files"]["asset"]["sha256"],"provenance":row["provenance"],
            "status":"local-ready","availability":"downloaded","variants":[]}
    if row.get("kind")=="wheel" and row.get("complete_wheel") is True:result["complete_wheel"]=True
    if row.get("kind")=="spoiler" and row.get("complete_spoiler") is True:result["complete_spoiler"]=True
    if "thumbnail" in row["files"]:
        result.update(thumbnail=front+"/"+_image_name(row),thumbnail_sha256=row["files"]["thumbnail"]["sha256"])
    if isinstance(validation,dict):
        result.update(triangles=validation.get("triangles"),fit_note=validation.get("summary",""),validation=validation)
    return result


def _image_name(row):
    return "thumbnail.png" if urlsplit(row["files"]["thumbnail"]["url"]).path.lower().endswith(".png") else "thumbnail.jpg"


def _read_package(base,folder):
    _safe(folder.parent);_safe(folder)
    receipt=folder/"receipt.json";_safe(receipt,directory=False)
    if receipt.stat().st_size>128*1024:raise CatalogError("Part receipt is too large.")
    data=_json(receipt.read_bytes())
    if not isinstance(data,dict) or data.get("schema")!=1:raise CatalogError("Invalid part receipt.")
    row=_entry(data.get("part"))
    if (row["id"],row["version"])!=(folder.parent.name,folder.name):
        raise CatalogError("Part receipt does not match storage path.")
    _match(folder/"part.glb",row["files"]["asset"])
    if "thumbnail" in row["files"]:_match(folder/_image_name(row),row["files"]["thumbnail"])
    return row,_local(base,folder,row,data.get("validation"))


def list_installed(root=None):
    """Read only verified downloaded rows; the curated and user rows are separate."""
    try:
        base=_base(root);remote=base/"downloads"
        if not _safe(remote,missing=True):return []
    except (CatalogError,OSError):return []
    got=[];checked=0
    for identifier in sorted(remote.iterdir()):
        try:_token(identifier.name,ID_RE);_safe(identifier)
        except (CatalogError,OSError):continue
        for version in sorted(identifier.iterdir()):
            if checked>=MAX_ENTRIES*4:return got
            checked+=1
            try:
                _token(version.name,VER_RE)
                _,local=_read_package(base,version)
            except (CatalogError,OSError):continue
            if local.get("kind")!="steering" or STEERING_REPLACEMENT_ENABLED:got.append(local)
    return got


def install_part(row,root=None):
    """Explicit download, verify, validate, and atomically add a new version."""
    row=_entry(row)
    if row["kind"]=="steering" and not STEERING_REPLACEMENT_ENABLED:raise CatalogError("New steering wheel replacements are temporarily unavailable in this release.")
    base=_base(root,create=True)
    remote=base/"downloads"; identifier=remote/row["id"]; target=identifier/row["version"]
    for path in (remote,identifier):
        if not _safe(path,missing=True):path.mkdir(exist_ok=True)
        _safe(path)
    if _safe(target,missing=True):
        old,local=_read_package(base,target)
        if old!=row:raise CatalogError("That version is already stored with different data. Existing files were preserved.")
        return local
    tmp=Path(tempfile.mkdtemp(prefix=".part-tmp-",dir=identifier))
    try:
        part=tmp/"part.glb"
        with part.open("xb") as f:_download(row["files"],"asset",f)
        validation=validate_addon_glb(part,row["kind"])
        if not validation["ready"]:raise CatalogError("Downloaded part failed validation: "+validation["summary"])
        if "thumbnail" in row["files"]:
            image=tmp/_image_name(row)
            with image.open("xb") as f:_download(row["files"],"thumbnail",f)
            _thumbnail(image.read_bytes())
        (tmp/"receipt.json").write_text(json.dumps({"schema":1,"part":row,"validation":validation},ensure_ascii=True)+chr(10),encoding="utf-8")
        try:
            tmp.rename(target)
        except OSError:
            if _safe(target,missing=True):
                old,local=_read_package(base,target)
                if old==row:return local
                raise CatalogError("Another version already occupies this path; nothing was overwritten.")
            raise
        return _local(base,target,row,validation)
    finally:
        if tmp.exists():shutil.rmtree(tmp)
