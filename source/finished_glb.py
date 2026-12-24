"""SAV finished GLB 2.0 round-trip. Standard glTF extras, no executable container.

The visible scene and all original accessor indices stay intact. Additional
unreferenced bufferViews contain the original fitted JSON chunk (for exact
byte-for-byte reconstruction), the editable pre-fit GLB, original import
GLB if distinct, and the fit manifest/project recipe. All bytes are hashed.
Extraction is into a fresh caller-owned session directory only.
"""
from __future__ import annotations
from copy import deepcopy
import hashlib,json,math,os,struct,tempfile
from pathlib import Path

KEY="SAV_imports_finished"
LIMIT=1024**3;MAX_SOURCE=512*1024**2;MAX_JSON=32*1024**2
MAX_FIT=4*1024**2;MAX_PROJECT=64*1024**2;MAX_ADDON=128*1024**2
CHUNK=1024**2
class FinishedError(ValueError):pass

def _json(raw):
    from finished_catalog import _json as strict
    return strict(raw)

def _bytes(value):
    return json.dumps(value,ensure_ascii=True,allow_nan=False,sort_keys=True,separators=(",",":")).encode("utf-8")

def _pad(n):return (-n)%4
def _sha(raw):return hashlib.sha256(raw).hexdigest()
def sha_file(path):
    with Path(path).open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()
def _int(x,lo,hi):
    if type(x) is not int or not lo<=x<=hi:raise FinishedError("Invalid finished GLB extent")
    return x

def _header(path,limit):
    path=Path(path);size=path.stat().st_size
    if size>limit:raise FinishedError("GLB exceeds the finished model size limit")
    with path.open("rb") as f:
        header=f.read(20)
        if len(header)!=20:raise FinishedError("Truncated GLB header")
        magic,v,length,jlen,jtag=struct.unpack("<4s4I",header)
        if magic!=b"glTF" or v!=2 or length!=size or jtag!=0x4e4f534a or not 0<jlen<=MAX_JSON or jlen%4:
            raise FinishedError("Expected standard GLB 2.0")
        raw=f.read(jlen);doc=_json(raw)
        if not isinstance(doc,dict):raise FinishedError("Invalid GLB JSON")
        bh=f.read(8)
        if len(bh)!=8:raise FinishedError("Expected embedded GLB binary chunk")
        blen,btag=struct.unpack("<2I",bh);start=f.tell()
        if btag!=0x004e4942 or blen%4 or start+blen!=size:raise FinishedError("Invalid GLB binary extent")
    buffers=doc.get("buffers")
    if not isinstance(buffers,list) or len(buffers)!=1 or not isinstance(buffers[0],dict) or "uri" in buffers[0] or type(buffers[0].get("byteLength")) is not int or not 0<=blen-buffers[0]["byteLength"]<=3:
        raise FinishedError("Only self-contained GLBs can be embedded")
    images=doc.get("images",[])
    if not isinstance(images,list) or len(images)>512:raise FinishedError("Invalid embedded image table")
    for image in images:
        if not isinstance(image,dict):raise FinishedError("Invalid image")
        if "uri" in image and not isinstance(image["uri"],str):raise FinishedError("Invalid image URI")
        if "uri" in image and not image["uri"].startswith("data:image/"):raise FinishedError("External images are not supported in Finished GLB")
    views=doc.get("bufferViews")
    if not isinstance(views,list) or len(views)>200000:raise FinishedError("Invalid GLB buffer views")
    for view in views:
        if not isinstance(view,dict) or view.get("buffer")!=0:raise FinishedError("Invalid GLB buffer view")
        offset=_int(view.get("byteOffset",0),0,blen);n=_int(view.get("byteLength"),0,blen)
        if offset+n>buffers[0]["byteLength"]:raise FinishedError("Buffer view outside embedded buffer")
    return doc,raw,start,blen

def _transfer(src,offset,count,target):
    digest=hashlib.sha256()
    with Path(src).open("rb") as f:
        f.seek(offset)
        while count:
            part=f.read(min(CHUNK,count))
            if not part:raise FinishedError("Unexpected end of embedded data")
            target.write(part);digest.update(part);count-=len(part)
    return digest.hexdigest()

def _read_range(src,offset,n,limit):
    if n>limit:raise FinishedError("Embedded metadata too large")
    with Path(src).open("rb") as f:
        f.seek(offset);data=f.read(n)
    if len(data)!=n:raise FinishedError("Truncated embedded metadata")
    return data

def is_finished(path):
    """Discriminate normal models without requiring their buffers or textures.
    A malformed branded GLB is never silently re-imported as original geometry.
    """
    path=Path(path)
    if path.suffix.lower()!=".glb":return False
    with path.open("rb") as f:
        h=f.read(20)
        if len(h)!=20:return False
        magic,v,length,n,tag=struct.unpack("<4s4I",h)
        if magic!=b"glTF" or v!=2 or tag!=0x4e4f534a or not 0<n<=MAX_JSON:return False
        raw=f.read(n)
    try:doc=_json(raw)
    except ValueError:
        if KEY.encode() in raw:raise FinishedError("Malformed SAV Finished GLB metadata")
        return False
    extras=doc.get("extras") if isinstance(doc,dict) else None
    return isinstance(extras,dict) and KEY in extras

def _recipe(fit,project,source_sha,source_name):
    """Portable project uses the exact pre-fit, prepared source (no re-fitting
    or implicit re-scaling). Never preserve donor/user paths or runtime tools.
    """
    if not isinstance(fit,dict) or not isinstance(project,dict) or project.get("schema")!=1 or fit.get("source_sha256")!=source_sha:
        raise FinishedError("Editable source does not match the exported fit")
    recipe=deepcopy(project)
    opts=recipe.get("fit")
    if not isinstance(opts,dict) or not isinstance(opts.get("donor"),dict):
        raise FinishedError("A complete editable donor fit is required")
    mode=fit.get("alignment_mode")
    if mode not in ("full","exterior") or recipe.get("alignment_mode")!=mode or opts.get("alignment_mode")!=mode or opts["donor"].get("id")!=fit.get("donor") or opts.get("scale")!=fit.get("scale") or opts.get("offset")!=fit.get("offset") or opts.get("imported_yaw_degrees")!=fit.get("yaw_degrees"):
        raise FinishedError("Project fit does not match the fitted geometry. Re-export the current fit.")
    if recipe.get("movable",{})!=fit.get("review",{}) or recipe.get("motions",{})!=fit.get("motions",{}):
        raise FinishedError("Project part decisions differ from the fitted export. Re-export the current fit.")
    if opts.get("paint")!=fit.get("paint"):
        raise FinishedError("Project paint differs from the fitted export. Re-export the current fit.")
    # Exported validated regions are definitive; raw UI lists may include
    # migration-only field naming from older projects.
    recipe["light_regions"]=deepcopy(fit.get("light_regions",[]))
    from addon_commit import portable_records,validate_record,MAX_RECORDS
    addons=portable_records(recipe.get("addon_placements",[]))
    if len(addons)>MAX_RECORDS or addons!=fit.get("addon_placements",[]):raise FinishedError("Committed wheel choices differ from the exported fit.")
    for item in addons:validate_record(item)
    if addons:recipe["addon_placements"]=addons
    else:recipe.pop("addon_placements",None)
    # Only the keys the Studio actually reads. Ignore starter paths, custom
    # executable options, install destinations and other extraneous metadata.
    recipe={k:deepcopy(recipe[k]) for k in ("schema","alignment_mode","movable","motions","face_overrides","manual_doors","light_regions","fit","automatic_unit_correction","addon_placements") if k in recipe}
    recipe["source"]="editable-source.glb"
    recipe["source_sha256"]=source_sha
    from finished_catalog import _name
    recipe["source_name"]=_name(source_name)
    recipe["fit"]["source"]="editable-source.glb"
    recipe["fit"]["donor"]={"id":fit["donor"]}
    for key in ("movable","motions","face_overrides","manual_doors"):
        if not isinstance(recipe.get(key,{}),dict):raise FinishedError("Invalid editable review decisions")
    fmt=deepcopy(fit);fmt["source"]="editable-source.glb"
    return fmt,recipe

def create(fitted,fit_manifest,project,prepared_source,destination,*,original_source=None,source_name=None):
    fitted,prepared_source,destination=map(Path,(fitted,prepared_source,destination))
    if destination.exists():raise FinishedError("Choose a new filename; existing files are not overwritten")
    if destination.suffix.lower()!=".glb":raise FinishedError("Finished vehicle filename must end with .glb")
    fit=_json(Path(fit_manifest).read_bytes())
    from finished_catalog import validate_pair
    validate_pair(fitted,Path(fit_manifest))
    visible,fit_json,bin_start,bin_len=_header(fitted,MAX_SOURCE)
    if isinstance(visible.get("extras"),dict) and KEY in visible["extras"]:raise FinishedError("This vehicle is already a finished GLB")
    _header(prepared_source,MAX_SOURCE)
    if is_finished(prepared_source):raise FinishedError("Cannot use an already-fitted container as the original source")
    source_sha=sha_file(prepared_source)
    # Preserve original raw import separately if automatic normalization (or
    # another supported self-contained source transformation) was performed.
    original=Path(original_source) if original_source else prepared_source
    _header(original,MAX_SOURCE);original_sha=sha_file(original)
    clean_fit,clean_recipe=_recipe(fit,project,source_sha,source_name or original.stem)
    fit_bytes,project_bytes=_bytes(clean_fit),_bytes(clean_recipe)
    if len(fit_bytes)>MAX_FIT or len(project_bytes)>MAX_PROJECT:raise FinishedError("Embedded metadata exceeds allowed size")
    if visible.get("extras") is not None and not isinstance(visible["extras"],dict):
        raise FinishedError("Original GLB extras are not an object")
    doc=deepcopy(visible);extras=doc.setdefault("extras",{})
    if extras is None:extras={};doc["extras"]=extras
    pos=bin_len;pieces=[];meta={}
    def append(key,blob=None,path=None,hash_=None):
        nonlocal pos
        n=len(blob) if blob is not None else path.stat().st_size
        if n<1:raise FinishedError("Empty embedded payload")
        sha=_sha(blob) if blob is not None else hash_
        idx=len(doc["bufferViews"]);doc["bufferViews"].append({"buffer":0,"byteOffset":pos,"byteLength":n})
        meta[key]={"view":idx,"bytes":n,"sha256":sha}
        pieces.append((blob,path,n,sha));pos+=n+_pad(n)
    append("fitted_json",fit_json);append("fit_manifest",fit_bytes);append("project",project_bytes)
    append("editable_source",path=prepared_source,hash_=source_sha)
    if original_sha!=source_sha:append("original_source",path=original,hash_=original_sha)
    from addon_commit import committed,resolve_asset
    addon_paths={}
    for item in committed(project.get("addon_placements",[])):
        digest=item["asset_sha256"];asset=resolve_asset(item)
        _header(asset,MAX_ADDON)
        if is_finished(asset):raise FinishedError("Nested finished vehicle is not an add-on source")
        addon_paths[digest]=asset
    for digest,asset in sorted(addon_paths.items()):append("addon_"+digest,path=asset,hash_=digest)
    extras[KEY]={"schema":1,"fitted_bytes":fitted.stat().st_size,"fitted_sha256":sha_file(fitted),"fitted_bin_bytes":bin_len,"payloads":meta}
    doc["buffers"][0]["byteLength"]=pos
    outer_json=_bytes(doc);outer_json+=b" "*_pad(len(outer_json));total=12+8+len(outer_json)+8+pos
    if total>LIMIT or len(outer_json)>MAX_JSON:raise FinishedError("Finished GLB exceeds 1 GiB; simplify the model or use separate files")
    with tempfile.TemporaryDirectory(prefix=".sav-finished-",dir=destination.parent) as tmp:
        pending=Path(tmp)/"finished.glb"
        with pending.open("xb") as out:
            out.write(struct.pack("<4s4I",b"glTF",2,total,len(outer_json),0x4e4f534a));out.write(outer_json)
            out.write(struct.pack("<2I",pos,0x004e4942))
            _transfer(fitted,bin_start,bin_len,out)
            for blob,path,n,expected in pieces:
                if blob is not None:out.write(blob)
                elif _transfer(path,0,n,out)!=expected:raise FinishedError("Source changed while embedding")
                out.write(b"\0"*_pad(n))
        inspect(pending,verify=True)
        if destination.exists():raise FinishedError("Destination already exists")
        if os.name=="nt":os.rename(pending,destination) # Windows rename fails on existing file.
        else:os.link(pending,destination)
    return destination

def save_installable(fitted,fit_manifest,project,prepared_source,*,original_source=None,source_name=None,nickname=None,root=None):
    """Save a verified editable/installable copy only on explicit export.
    
    Paths are contained in the portable collection; existing different files
    are never overwritten. Equivalent verified content is reused.
    """
    import re,unicodedata
    from finished_catalog import collection_root,_safe_folder,_no_link
    fitted,prepared_source=map(Path,(fitted,prepared_source))
    original=Path(original_source or prepared_source)
    name=unicodedata.normalize("NFKC",str(nickname or source_name or original.stem))
    name=re.sub(r'[^\w .-]+','-',name,flags=re.UNICODE).strip(" .-")[:48].rstrip(" .")
    if not name or name.split(".")[0].upper() in {"CON","PRN","AUX","NUL",*(f"COM{i}" for i in range(1,10)),*(f"LPT{i}" for i in range(1,10))}:name="Vehicle"
    base=Path(root) if root is not None else collection_root()
    # The EXE parent/session root already exists. Reject reparse points at every
    # newly traversed collection layer before writing a destination.
    _safe_folder(base,create=True)
    parent=_safe_folder(base/"Fitted GLBs Installable",create=True)
    fitted_sha=sha_file(fitted);source_sha=sha_file(prepared_source);original_sha=sha_file(original)
    clean_fit,clean_recipe=_recipe(_json(Path(fit_manifest).read_bytes()),project,source_sha,source_name or original.stem)
    for number in range(1,10000):
        stem=name+(" - "+str(number) if number>1 else "")+" - Fitted Installable"
        folder=parent/stem
        try:_safe_folder(folder,create=True)
        except (ValueError,OSError):continue
        destination=folder/(stem+".glb")
        if destination.exists() or destination.is_symlink():
            try:
                _no_link(destination)
                prior=inspect(destination,verify=True)
                payload=prior["data"]
                if (prior["meta"]["fitted_sha256"]==fitted_sha and payload["editable_source"][2]==source_sha
                    and payload.get("original_source",payload["editable_source"])[2]==original_sha
                    and prior["fit"]==clean_fit and prior["project"]==clean_recipe):
                    return destination
            except (ValueError,OSError):pass
            continue
        try:
            create(fitted,fit_manifest,project,prepared_source,destination,original_source=original,source_name=source_name)
        except FileExistsError:continue
        except FinishedError:
            if destination.exists():continue
            raise
        # create verifies the staged file before atomic rename. Verify the
        # final named destination as well, before reporting it usable.
        inspect(destination,verify=True)
        return destination
    raise FinishedError("Too many existing fitted versions for this name.")


def inspect(path,*,verify=True):
    path=Path(path);doc,_,start,length=_header(path,LIMIT)
    meta=doc.get("extras",{}).get(KEY)
    if not isinstance(meta,dict) or type(meta.get("schema")) is not int or meta["schema"]!=1:
        raise FinishedError("Unsupported SAV Finished GLB format")
    payloads=meta.get("payloads")
    keys=("fitted_json","fit_manifest","project","editable_source")
    import re
    if not isinstance(payloads,dict) or not set(keys)<=set(payloads):raise FinishedError("Missing finished GLB payloads")
    addon_keys=sorted(k for k in payloads if isinstance(k,str) and re.fullmatch(r"addon_[0-9a-f]{64}",k))
    if len(addon_keys)>16 or set(payloads)-set(keys)-{"original_source"}-set(addon_keys):
        raise FinishedError("Unexpected finished GLB payloads")
    limits={"fitted_json":MAX_JSON,"fit_manifest":MAX_FIT,"project":MAX_PROJECT,"editable_source":MAX_SOURCE,"original_source":MAX_SOURCE,**{k:MAX_ADDON for k in addon_keys}}
    base=_int(meta.get("fitted_bin_bytes"),1,length)
    if base%4:raise FinishedError("Misaligned fitted data")
    expected=_int(meta.get("fitted_bytes"),1,MAX_SOURCE)
    import re
    hash_re=re.compile(r"[0-9a-f]{64}")
    if not isinstance(meta.get("fitted_sha256"),str) or not hash_re.fullmatch(meta["fitted_sha256"]):raise FinishedError("Invalid fitted hash")
    views=doc["bufferViews"];nbase=len(views)-len(payloads)
    if nbase<0:raise FinishedError("Missing payload views")
    pos=base;found={}
    ordered=keys+(("original_source",) if "original_source" in payloads else ())+tuple(addon_keys)
    for i,key in enumerate(ordered):
        desc=payloads[key]
        if not isinstance(desc,dict) or set(desc)!={"view","bytes","sha256"} or desc["view"]!=nbase+i or type(desc["view"]) is not int or not isinstance(desc["sha256"],str) or not hash_re.fullmatch(desc["sha256"]):
            raise FinishedError("Invalid finished payload descriptor")
        n=_int(desc["bytes"],1,limits[key]);view=views[nbase+i]
        if view!={"buffer":0,"byteOffset":pos,"byteLength":n} or pos+n>length:raise FinishedError("Overlapping or missing finished data")
        found[key]=(start+pos,n,desc["sha256"]);pos+=n+_pad(n)
    if pos!=length or doc["buffers"][0]["byteLength"]!=length:raise FinishedError("Unexpected trailing finished payload")
    jpos,jlen,jsha=found["fitted_json"];fit_json=_read_range(path,jpos,jlen,MAX_JSON)
    if _sha(fit_json)!=jsha or jlen%4 or expected!=12+8+jlen+8+base:raise FinishedError("Invalid original fitted JSON")
    original=_json(fit_json)
    if not isinstance(original,dict) or len(original.get("bufferViews",[]))!=nbase or not 0<=base-original["buffers"][0]["byteLength"]<=3:
        raise FinishedError("Invalid original fitted data")
    # Normal viewers see exactly the original fitted scene. Every extra byte
    # is outside its original views and unused by geometry/material accessors.
    original_doc=deepcopy(doc);original_doc["bufferViews"]=original_doc["bufferViews"][:nbase];original_doc["buffers"][0]["byteLength"]=original["buffers"][0]["byteLength"]
    original_doc["extras"].pop(KEY)
    if not original_doc["extras"] and "extras" not in original:original_doc.pop("extras")
    if original_doc!=original:raise FinishedError("Visible fitted scene was unexpectedly changed")
    for v in original["bufferViews"]:
        if v.get("byteOffset",0)+v["byteLength"]>original["buffers"][0]["byteLength"]:raise FinishedError("Original fitted view points into embedded payload")
    parsed={}
    for key in ("fit_manifest","project"):
        off,n,sha=found[key];raw=_read_range(path,off,n,limits[key])
        if _sha(raw)!=sha:raise FinishedError("Finished metadata hash mismatch")
        parsed[key]=_json(raw)
    source_sha=found["editable_source"][2]
    # Validation is repeated against reconstructed data during extraction.
    expect_fit,expect_recipe=_recipe(parsed["fit_manifest"],parsed["project"],source_sha,parsed["project"].get("source_name","vehicle"))
    if expect_fit!=parsed["fit_manifest"] or expect_recipe!=parsed["project"]:
        raise FinishedError("Non-portable or mismatched embedded recipe")
    expected_addons={"addon_"+r["asset_sha256"] for r in expect_recipe.get("addon_placements",[])}
    if expected_addons!=set(addon_keys) or any(found[k][2]!=k[6:] for k in addon_keys):
        raise FinishedError("Missing or mismatched editable add-on source payloads")
    if verify:
        class Discard:
            def write(self,_):pass
        digest=hashlib.sha256()
        prefix=struct.pack("<4s4I",b"glTF",2,expected,jlen,0x4e4f534a)+fit_json+struct.pack("<2I",base,0x004e4942)
        digest.update(prefix)
        class Hash:
            def write(self,data):digest.update(data)
        _transfer(path,start,base,Hash())
        if digest.hexdigest()!=meta["fitted_sha256"]:raise FinishedError("Visible fitted data hash mismatch")
        for key in ("editable_source","original_source",*addon_keys):
            if key not in found:continue
            off,n,sha=found[key]
            if _transfer(path,off,n,Discard())!=sha:raise FinishedError("Embedded source hash mismatch")
    return {"path":path,"meta":meta,"data":found,"fit":parsed["fit_manifest"],"project":parsed["project"],"bin_start":start,"fit_json":fit_json}

def extract(path,exports):
    """Install path: restore exact fitted bytes + manifest; project path: only
    the original pre-fit mesh and recipe. Both remain in a temp session.
    """
    info=inspect(path,verify=True);exports=Path(exports);exports.mkdir(parents=True,exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix="fitted-finished-",dir=exports))
    fitted=folder/"fitted.glb";meta=info["meta"];j=info["fit_json"];base=meta["fitted_bin_bytes"]
    with fitted.open("xb") as out:
        out.write(struct.pack("<4s4I",b"glTF",2,meta["fitted_bytes"],len(j),0x4e4f534a));out.write(j)
        out.write(struct.pack("<2I",base,0x004e4942));_transfer(path,info["bin_start"],base,out)
    if sha_file(fitted)!=meta["fitted_sha256"]:raise FinishedError("Extracted fitted GLB is not exact")
    fit_file=folder/"fit-manifest.json";fit_file.write_bytes(_bytes(info["fit"]))
    from finished_catalog import validate_pair
    validate_pair(fitted,fit_file)
    prepared=folder/"editable-source.glb";original=None
    for key,target in (("editable_source",prepared),("original_source",folder/"original-source.glb")):
        if key not in info["data"]:continue
        off,n,sha=info["data"][key]
        with target.open("xb") as out:
            if _transfer(path,off,n,out)!=sha:raise FinishedError("Extracted source hash mismatch")
        _header(target,MAX_SOURCE)
        if is_finished(target):raise FinishedError("Nested finished GLB is not an editable source")
        if key=="original_source":original=target
    recipe=deepcopy(info["project"]);recipe["source"]=str(prepared);recipe["fit"]["source"]=str(prepared)
    extracted={}
    for item in recipe.get("addon_placements",[]):
        digest=item["asset_sha256"]
        if digest not in extracted:
            target=folder/("addon-"+digest+".glb");off,n,expected=info["data"]["addon_"+digest]
            with target.open("xb") as out:
                if _transfer(path,off,n,out)!=expected:raise FinishedError("Extracted add-on source hash mismatch")
            _header(target,MAX_ADDON)
            if is_finished(target):raise FinishedError("Nested finished vehicle cannot be an add-on source")
            extracted[digest]=target
        item["asset_path"]=str(extracted[digest])
    recipe_file=folder/"editable.sav-project.json";recipe_file.write_text(json.dumps(recipe,indent=2),encoding="utf-8")
    return {"folder":folder,"fitted":fitted,"fitted_sha256":meta["fitted_sha256"],"fit_manifest":fit_file,"fit":info["fit"],"project":recipe_file,"source":prepared,"original":original or prepared,"name":info["project"]["source_name"]}
