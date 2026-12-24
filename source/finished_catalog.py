"""Explicit, data-only downloads for the SAV Imports Finished Cars collection.

This module never contacts a server unless a caller explicitly invokes a network
function. Collection data is independent of the portable application's session.
It contains only self-contained fitted GLBs, fit manifests, and thumbnails.
"""
from __future__ import annotations
import hashlib, io, json, math, os, re, shutil, stat, struct, sys, tempfile
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

OWNER = "01010011011000010111011001101001"
PROGRAM_RELEASES = f"https://github.com/{OWNER}/SAV-Imports/releases"
VEHICLE_RELEASES = f"https://github.com/{OWNER}/SAV-Imports-Vehicles/releases"
CATALOG_URL = f"https://raw.githubusercontent.com/{OWNER}/SAV-Imports-Vehicles/main/catalog.json"
RAW_PREFIX = f"/{OWNER}/SAV-Imports-Vehicles/main/"
RELEASE_PREFIX = f"/{OWNER}/SAV-Imports-Vehicles/releases/download/"
REDIRECT_HOSTS = {"release-assets.githubusercontent.com", "objects.githubusercontent.com", "github-releases.githubusercontent.com"}
ID_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,47}", re.ASCII)
VER_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,47}", re.ASCII)
SHA_RE = re.compile(r"[0-9a-f]{64}", re.ASCII)
SAFE_PATH = re.compile(r"[A-Za-z0-9._/-]+", re.ASCII)
WINDOWS_RESERVED = {"con","prn","aux","nul", *("com"+str(x) for x in range(1,10)), *("lpt"+str(x) for x in range(1,10))}
NAMES = {"fitted":"fitted.glb","project":"fit-manifest.json","thumbnail":"thumbnail.image"}
LIMITS = {"fitted":1024*1024*1024,"project":4*1024*1024,"thumbnail":1024*1024}
CATALOG_LIMIT=2*1024*1024
MAX_ENTRIES=256
MAX_BATCH_BYTES=8*1024**3
MAX_GLTF_JSON=32*1024**2
MAX_TRIANGLES=5_000_000
WHEELS={"wheel_lf","wheel_rf","wheel_lr","wheel_rr"}

class CatalogError(ValueError): pass

def _token(value, pattern):
    if not isinstance(value,str) or not pattern.fullmatch(value) or value.endswith(".") or value.split(".")[0] in WINDOWS_RESERVED:
        raise CatalogError("Invalid collection identifier or version.")
    return value

def _name(value):
    if not isinstance(value,str) or not 1<=len(value)<=96 or not value.strip() or any(ord(c)<32 or ord(c)==127 or c in "\u202e\u2066\u2067\u2068\u2069" for c in value):
        raise CatalogError("Invalid vehicle display name.")
    return value

def _integer(value, low, high):
    if type(value) is not int or not low<=value<=high:
        raise CatalogError("Invalid or oversized collection file/count.")
    return value

def _url(url, *, redirect=False, catalog=False):
    if not isinstance(url,str) or not url.isascii() or len(url)>8192 or any(c.isspace() for c in url):
        raise CatalogError("Invalid collection URL.")
    p=urlsplit(url)
    try: port=p.port
    except ValueError as exc: raise CatalogError("Invalid collection URL port.") from exc
    if p.scheme!="https" or p.username is not None or p.password is not None or port is not None or p.fragment:
        raise CatalogError("Collection downloads require trusted HTTPS URLs.")
    host=p.hostname
    if catalog:
        if url!=CATALOG_URL:raise CatalogError("Unexpected catalog redirect.")
        return url
    if redirect and host in REDIRECT_HOSTS and p.path.startswith("/") and p.query:
        return url
    if host=="raw.githubusercontent.com" and p.path.startswith(RAW_PREFIX):
        suffix=p.path[len(RAW_PREFIX):]
    elif host=="github.com" and p.path.startswith(RELEASE_PREFIX):
        suffix=p.path[len(RELEASE_PREFIX):]
    else:raise CatalogError("Collection URLs must belong to the official vehicle repository.")
    if p.query or not suffix or not SAFE_PATH.fullmatch(suffix) or any(x in ("",".","..") for x in suffix.split("/")):
        raise CatalogError("Unsafe collection asset path.")
    return url

class _Redirect(HTTPRedirectHandler):
    def __init__(self,catalog): self.catalog=catalog
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        _url(newurl,redirect=True,catalog=self.catalog)
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def _network(url, limit, sink, *, exact=None, digest=None, catalog=False):
    _url(url,catalog=catalog)
    try:
        with build_opener(_Redirect(catalog)).open(Request(url,headers={"User-Agent":"SAV-Imports-Collection/1","Accept-Encoding":"identity"}),timeout=20) as response:
            _url(response.geturl(),redirect=True,catalog=catalog)
            if response.headers.get("Content-Encoding","identity").lower()!="identity":
                raise CatalogError("Unexpected HTTP content encoding.")
            length=response.headers.get("Content-Length")
            if length is not None:
                declared=int(length)
                if not 0<=declared<=limit or exact is not None and declared!=exact:
                    raise CatalogError("Remote file size does not match the catalog.")
            total=0; sha=hashlib.sha256()
            while True:
                part=response.read(min(64*1024,limit-total+1))
                if not part:break
                total+=len(part)
                if total>limit:raise CatalogError("Remote file exceeds its size limit.")
                sha.update(part);sink.write(part)
            if exact is not None and exact!=total:raise CatalogError("Incomplete or oversized download.")
            if digest is not None and sha.hexdigest()!=digest:raise CatalogError("Downloaded file hash does not match the catalog.")
    except HTTPError as exc:
        if catalog and exc.code in (401,403,404):
            raise CatalogError("Vehicle catalog is not public or available yet. Your saved cars remain available offline.") from exc
        raise CatalogError(f"Collection download returned HTTP {exc.code}.") from exc
    except (URLError,OSError,TimeoutError) as exc:
        raise CatalogError("Could not reach the vehicle collection. Your saved cars remain available offline.") from exc

def _json(raw):
    try:
        def strict_pairs(pairs):
            d={}
            for k,v in pairs:
                if k in d:raise CatalogError("Duplicate JSON property.")
                d[k]=v
            return d
        def bad_constant(value):raise CatalogError("Non-finite JSON number.")
        return json.loads(raw,object_pairs_hook=strict_pairs,parse_constant=bad_constant)
    except (UnicodeError,ValueError,RecursionError) as exc:
        if isinstance(exc,CatalogError):raise
        raise CatalogError("Malformed collection JSON.") from exc

def _entry(row):
    if not isinstance(row,dict):raise CatalogError("Invalid collection entry.")
    files=row.get("files")
    if not isinstance(files,dict) or set(files) not in (set(NAMES),{"fitted","thumbnail"}):raise CatalogError("Each version needs a finished GLB and thumbnail, or the legacy fitted GLB, fit manifest and thumbnail.")
    clean={}
    ext={"fitted":(".glb",),"project":(".json",),"thumbnail":(".png",".jpg",".jpeg",".webp")}
    for key in NAMES:
        if key not in files:continue
        spec=files[key]
        if not isinstance(spec,dict):raise CatalogError("Invalid collection file descriptor.")
        url=_url(spec.get("url"))
        if not urlsplit(url).path.lower().endswith(ext[key]):raise CatalogError("Wrong collection asset extension.")
        digest=spec.get("sha256")
        if not isinstance(digest,str) or not SHA_RE.fullmatch(digest):raise CatalogError("Missing SHA-256 in collection catalog.")
        clean[key]={"url":url,"sha256":digest,"bytes":_integer(spec.get("bytes"),1,LIMITS[key])}
    return {"id":_token(row.get("id"),ID_RE),"version":_token(row.get("version"),VER_RE),"name":_name(row.get("name")),"files":clean}

def parse_catalog(raw):
    if len(raw)>CATALOG_LIMIT:raise CatalogError("Vehicle catalog is too large.")
    doc=_json(raw)
    if not isinstance(doc,dict) or type(doc.get("schema")) is not int or doc["schema"]!=1 or not isinstance(doc.get("cars"),list) or len(doc["cars"])>MAX_ENTRIES:
        raise CatalogError("Unsupported vehicle catalog schema.")
    rows=[];seen=set()
    for item in doc["cars"]:
        row=_entry(item);key=row["id"],row["version"]
        if key in seen:raise CatalogError("Duplicate vehicle version in catalog.")
        seen.add(key);rows.append(row)
    return rows

def fetch_catalog():
    sink=io.BytesIO();_network(CATALOG_URL,CATALOG_LIMIT,sink,catalog=True)
    return parse_catalog(sink.getvalue())

def _download(spec,sink,key):
    limit=min(LIMITS[key],spec["bytes"])
    _network(spec["url"],limit,sink,exact=spec["bytes"],digest=spec["sha256"])

def _thumb(raw):
    # Decode using the bundled Pillow parser; only bounded raster thumbnails.
    from PIL import Image
    try:
        with Image.open(io.BytesIO(raw)) as im:
            if im.format not in ("PNG","JPEG","WEBP") or getattr(im,"is_animated",False) or not 0<im.width<=1600 or not 0<im.height<=1600 or im.width*im.height>1_500_000:
                raise CatalogError("Thumbnail is not a supported small static raster.")
            im.thumbnail((480,280));out=io.BytesIO();im.convert("RGB").save(out,"PNG")
            return out.getvalue()
    except (OSError,ValueError) as exc:
        if isinstance(exc,CatalogError):raise
        raise CatalogError("Invalid vehicle thumbnail.") from exc

def fetch_thumbnail(row):
    row=_entry(row);sink=io.BytesIO();_download(row["files"]["thumbnail"],sink,"thumbnail")
    return _thumb(sink.getvalue())

def collection_root():
    """Return, but never create, the human-readable portable collection path."""
    # The onefile extraction directory and working directory are not the EXE
    # location. Source/dev runs are isolated inside the existing temp session.
    # No AppData fallback or automatic migration of old collection files.
    if getattr(sys,"frozen",False):
        return Path(sys.executable).resolve().parent/"SAV Imports Vehicles"
    from portable_runtime import data_root
    return data_root()/"SAV Imports Vehicles"

def _no_link(p):
    st=p.lstat()
    if p.is_symlink() or getattr(st,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400):
        raise CatalogError("Symlink or junction in collection storage.")
    return st

def _safe_folder(p,create=False):
    p=Path(p)
    if create:
        p.mkdir(parents=True,exist_ok=True)
    _no_link(p)
    if not p.is_dir():raise CatalogError("Collection folder is not a directory.")
    return p

def _check_file(path,spec):
    st=_no_link(path)
    if not stat.S_ISREG(st.st_mode) or st.st_size!=spec["bytes"]:raise CatalogError("Saved vehicle file size is wrong.")
    with path.open("rb") as f:
        sha=hashlib.file_digest(f,"sha256").hexdigest()
    if sha!=spec["sha256"]:raise CatalogError("Saved vehicle file hash is wrong.")

def _vector(value,n=3,limit=100):
    if not isinstance(value,list) or len(value)!=n or any(type(x) not in (float,int) or not math.isfinite(x) or abs(x)>limit for x in value):
        raise CatalogError("Invalid fitted vector.")

def validate_required_groups(groups):
    """Separate absent geometry from the safety limit; never invent wheel meshes."""
    if not isinstance(groups,dict):
        raise CatalogError("Fit manifest is missing its fitted geometry groups.")
    labels={"body":"body","wheel_lf":"front-left wheel","wheel_rf":"front-right wheel",
            "wheel_lr":"rear-left wheel","wheel_rr":"rear-right wheel"}
    missing=[label for key,label in labels.items() if type(groups.get(key)) is not int or groups[key]<=0]
    if missing:
        raise CatalogError("No exported geometry for "+", ".join(missing)+
            ". Return to Review and correct the missing wheel/body selection, then Fit and export again.")
    if len(groups)>64:
        raise CatalogError(f"Fit has {len(groups)} exported geometry groups; the supported maximum is 64. "
            "Review moving parts and mark unnecessary candidates fixed before exporting again.")


def validate_pair(glb,manifest):
    """Validate data structure before calling the existing native compiler.
    Native workers independently verify the full part geometry and donor rig.
    """
    if not glb.is_file() or glb.stat().st_size>LIMITS["fitted"] or not manifest.is_file() or manifest.stat().st_size>LIMITS["project"]:
        raise CatalogError("Fitted pair exceeds size limits.")
    with glb.open("rb") as f:
        header=f.read(20)
        if len(header)!=20:raise CatalogError("Truncated GLB.")
        magic,version,total,jlen,jtype=struct.unpack("<4s4I",header)
        if magic!=b"glTF" or version!=2 or total!=glb.stat().st_size or jtype!=0x4E4F534A or not 0<jlen<=MAX_GLTF_JSON or jlen%4:
            raise CatalogError("Expected fitted GLB 2.0 with embedded data.")
        doc=_json(f.read(jlen));chunk=f.read(8)
        if len(chunk)!=8:raise CatalogError("GLB has no embedded geometry.")
        dlen,dtype=struct.unpack("<2I",chunk)
        if dtype!=0x004E4942 or dlen%4 or f.tell()+dlen!=total:raise CatalogError("Invalid embedded geometry extent.")
    if not isinstance(doc,dict) or any(k in doc for k in ("animations","skins","cameras")):
        raise CatalogError("Collection files must be fitted static parts.")
    buffers=doc.get("buffers")
    if not isinstance(buffers,list) or len(buffers)!=1 or "uri" in buffers[0] or type(buffers[0].get("byteLength")) is not int or not 0<=dlen-buffers[0]["byteLength"]<=3:
        raise CatalogError("External GLB buffers are not allowed.")
    images=doc.get("images",[])
    if not isinstance(images,list) or len(images)>512 or any(not isinstance(im,dict) or "uri" in im or type(im.get("bufferView")) is not int for im in images):
        raise CatalogError("External GLB images are not allowed.")
    fit=_json(manifest.read_bytes())
    if not isinstance(fit,dict) or fit.get("alignment_mode") not in ("full","exterior") or fit.get("yaw_degrees") not in (0,180):
        raise CatalogError("Expected the matching SAV fit manifest, not an editable project JSON.")
    _token(fit.get("donor"),re.compile(r"[a-z0-9][a-z0-9_-]{0,47}",re.ASCII))
    if type(fit.get("scale")) not in (int,float) or not math.isfinite(fit["scale"]) or not .001<=fit["scale"]<=100:
        raise CatalogError("Invalid fitted scale.")
    _vector(fit.get("offset"))
    hubs=fit.get("wheel_hubs")
    if not isinstance(hubs,list) or len(hubs)!=4:raise CatalogError("Four verified wheel hubs are required.")
    for hub in hubs:_vector(hub)
    from wheel_camber import validate_binding
    try:validate_binding(fit)
    except (ValueError,TypeError) as exc:raise CatalogError(str(exc)) from exc
    groups=fit.get("groups")
    validate_required_groups(groups)
    tri=_integer(fit.get("export_triangles"),1,MAX_TRIANGLES)
    if sum(_integer(x,1,MAX_TRIANGLES) for x in groups.values())!=tri:
        raise CatalogError("Fit triangle counts are inconsistent.")
    records=fit.get("reviewed_geometry")
    if not isinstance(records,list) or not 1<=len(records)<=512:
        raise CatalogError("Reviewed geometry is required; original source paths are not followed.")
    for g in records:
        if not isinstance(g,dict) or not isinstance(g.get("role"),str) or not isinstance(g.get("name"),str):
            raise CatalogError("Invalid reviewed geometry.")
        for key in ("lo","hi"):_vector(g.get(key),limit=10000)
        for key in ("shell_lo","shell_hi","steering_axis","steering_reference","steering_rotation_pivot"):
            if key in g:_vector(g[key],limit=10000)
    nodes=doc.get("nodes")
    if not isinstance(nodes,list) or len(nodes)!=len(groups):raise CatalogError("GLB part count differs from the fit manifest.")
    meshes=doc.get("meshes")
    if not isinstance(meshes,list) or len(meshes)!=len(nodes):raise CatalogError("Unexpected fitted mesh count.")
    accessors=doc.get("accessors")
    views=doc.get("bufferViews")
    if not isinstance(accessors,list) or not isinstance(views,list) or len(accessors)>100000 or len(views)>100000:
        raise CatalogError("Invalid geometry tables.")
    for v in views:
        if not isinstance(v,dict) or v.get("buffer")!=0 or type(v.get("byteOffset",0)) is not int or type(v.get("byteLength")) is not int or v.get("byteOffset",0)<0 or v["byteLength"]<0 or v.get("byteOffset",0)+v["byteLength"]>dlen:
            raise CatalogError("Invalid geometry buffer extent.")
    found=set();meshids=set()
    for node in nodes:
        if not isinstance(node,dict) or any(k in node for k in ("matrix","rotation","scale","children","skin","camera")):
            raise CatalogError("Fitted parts may contain translation only.")
        name=node.get("name");mid=node.get("mesh")
        if not isinstance(name,str) or not re.fullmatch(r"(?:body|wheel_(?:lf|rf|lr|rr)|light_(?:head|tail|brake)_(?:fixed|bonnet|boot)|reviewed_[0-9]+_[a-z0-9_]+)",name) or name in found or name not in groups:
            raise CatalogError("Unexpected fitted part name.")
        if type(mid) is not int or not 0<=mid<len(meshes) or mid in meshids:raise CatalogError("Invalid fitted mesh index.")
        found.add(name);meshids.add(mid)
        if "translation" in node:_vector(node["translation"])
        prims=meshes[mid].get("primitives")
        if not isinstance(prims,list) or not prims:raise CatalogError("Fitted part contains no geometry.")
        n=0
        for pr in prims:
            if pr.get("mode",4)!=4 or type(pr.get("indices")) is not int or not 0<=pr["indices"]<len(accessors):
                raise CatalogError("Expected indexed triangle meshes.")
            count=_integer(accessors[pr["indices"]].get("count"),3,MAX_TRIANGLES*3)
            if count%3:raise CatalogError("Invalid triangle index count.")
            n+=count//3
        if n!=groups[name]:raise CatalogError("Fitted GLB triangle counts do not match the manifest.")
    if found!=set(groups):raise CatalogError("Missing fitted GLB parts.")
    return fit

def _version_folder(root,row,create=False):
    root=_safe_folder(root,create)
    parent=_safe_folder(root/row["id"],create)
    return parent/row["version"]

def verify_saved(folder,row,*,deep=False):
    folder=_safe_folder(folder);row=_entry(row)
    for key in row["files"]:_check_file(folder/NAMES[key],row["files"][key])
    if deep:
        if "project" in row["files"]:validate_pair(folder/NAMES["fitted"],folder/NAMES["project"])
        else:
            from finished_glb import inspect
            inspect(folder/NAMES["fitted"],verify=True)
    return folder

def local_catalog(root=None):
    root=Path(root or collection_root())
    if not root.exists():return []
    _safe_folder(root)
    rows=[]
    for parent in sorted(root.iterdir())[:MAX_ENTRIES]:
        try:_token(parent.name,ID_RE);_safe_folder(parent)
        except (OSError,ValueError):continue
        for folder in sorted(parent.iterdir())[:MAX_ENTRIES]:
            try:
                _token(folder.name,VER_RE);_safe_folder(folder)
                p=folder/"entry.json";st=_no_link(p)
                if not stat.S_ISREG(st.st_mode) or st.st_size>16384:continue
                row=_entry(_json(p.read_bytes()))
                if (row["id"],row["version"])!=(parent.name,folder.name):continue
                # Avoid spending minutes hashing all GLBs merely to browse;
                # hash and structurally validate before staging/building.
                for key in row["files"]:
                    st=_no_link(folder/NAMES[key])
                    if not stat.S_ISREG(st.st_mode) or st.st_size!=row["files"][key]["bytes"]:raise CatalogError("Incomplete saved version.")
                rows.append((row,folder))
                if len(rows)>=MAX_ENTRIES:return rows
            except (OSError,ValueError,TypeError):continue
    return rows

def local_thumbnail(folder,row):
    p=folder/NAMES["thumbnail"];_check_file(p,row["files"]["thumbnail"])
    return _thumb(p.read_bytes())

def import_vehicle(row,root=None,*,download=_download):
    row=_entry(row);root=Path(root or collection_root());dest=_version_folder(root,row,True)
    if dest.exists():
        # Different bytes under an already imported version are forbidden.
        _safe_folder(dest)
        info=dest/"entry.json";st=_no_link(info)
        if not stat.S_ISREG(st.st_mode) or st.st_size>16384:raise CatalogError("Invalid saved vehicle metadata.")
        stored=_entry(_json(info.read_bytes()))
        if stored!=row:raise CatalogError("That saved vehicle version has different catalog metadata. Publish a new version instead.")
        return verify_saved(dest,row,deep=True)
    with tempfile.TemporaryDirectory(prefix=".incoming-",dir=dest.parent) as tmp:
        folder=Path(tmp)/"version";folder.mkdir()
        for key in row["files"]:
            p=folder/NAMES[key]
            with p.open("xb") as file:download(row["files"][key],file,key)
            _check_file(p,row["files"][key])
        if "project" in row["files"]:validate_pair(folder/NAMES["fitted"],folder/NAMES["project"])
        else:
            from finished_glb import inspect
            inspect(folder/NAMES["fitted"],verify=True)
        _thumb((folder/NAMES["thumbnail"]).read_bytes())
        (folder/"entry.json").write_text(json.dumps(row,indent=2),encoding="utf-8")
        if dest.exists():raise CatalogError("This version was imported by another process; retry.")
        os.rename(folder,dest)
    return dest

def import_selected(rows,root=None,*,download=_download):
    rows=[_entry(row) for row in rows]
    if not rows or len(rows)>MAX_ENTRIES or len({(r["id"],r["version"]) for r in rows})!=len(rows):
        raise CatalogError("Choose one or more distinct vehicle versions.")
    if sum(spec["bytes"] for row in rows for spec in row["files"].values())>MAX_BATCH_BYTES:
        raise CatalogError("Choose a smaller batch (8 GiB maximum per import).")
    results=[]
    for row in rows:
        try:results.append((row,import_vehicle(row,root,download=download),None))
        except Exception as exc:results.append((row,None,str(exc)))
    return results

def stage_for_build(row,folder,exports):
    """Copy the exact downloaded fit into a normal, isolated build session."""
    row=_entry(row);verify_saved(folder,row,deep=True)
    exports=Path(exports);exports.mkdir(parents=True,exist_ok=True)
    if "project" not in row["files"]:
        from finished_glb import extract
        result=extract(folder/NAMES["fitted"],exports)
        fit=result["fit"];fit["source"]=f"catalog://{row['id']}/{row['version']}"
        result["fit_manifest"].write_text(json.dumps(fit,indent=2),encoding="utf-8")
        return result["fitted"],fit
    staging=Path(tempfile.mkdtemp(prefix="fitted-collection-",dir=exports))
    shutil.copyfile(folder/NAMES["fitted"],staging/"fitted.glb")
    # It is safe to rewrite only the provenance path: the native worker
    # consumes reviewed_geometry and does not reopen the original mesh.
    shutil.copyfile(folder/NAMES["project"],staging/"verified-manifest.json")
    _check_file(staging/"verified-manifest.json",row["files"]["project"])
    fit=validate_pair(staging/"fitted.glb",staging/"verified-manifest.json")
    _check_file(staging/"fitted.glb",row["files"]["fitted"])
    fit["source"]=f"catalog://{row['id']}/{row['version']}"
    (staging/"fit-manifest.json").write_text(json.dumps(fit,indent=2),encoding="utf-8")
    return staging/"fitted.glb",fit
