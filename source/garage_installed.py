"""Read-only installed-vehicle preview inventory for the SAV Imports garage.

A preview is never inferred from a model name, donor or original source.
It must have the exact installed package fit identity, and its SHA-256
prefix must match the native stream asset identifiers derived when the
fitted GLB was compiled. New packages retain an archived, full-hash
checked GLB inside the package. A valid install with no proven preview
still occupies a bay as an explicitly missing-preview entry.
"""
from pathlib import Path
from functools import lru_cache
import hashlib
import json
import os
import re
import shutil
import stat
import struct
from runner_install import discover,read_receipt,under,RUNNER

ROOT=Path(__file__).resolve().parent
EXPORTS=ROOT/"exports"
ID_RE=re.compile(r"sav-[0-9a-f]{12}")
PROP_RE=re.compile(r"sav_([0-9a-f]{12})_[a-z0-9_]+")
SHA_RE=re.compile(r"[0-9a-f]{64}")
MAX_INVENTORY_CARS=32
MAX_DISPLAY_BAYS=16
MESH_ID_BASE=400000
MESH_ID_STRIDE=10000

def _regular(path,root=None):
    """Existing ordinary file, with no symlink/junction path escape."""
    path=Path(path)
    # The runner/package root is an explicitly trusted selection.
    if root is not None:
        root=Path(root).resolve(strict=True)
        resolved=path.resolve(strict=True)
        if root not in resolved.parents:
            raise ValueError("Path escaped trusted root")
        for item in [path,*path.parents]:
            if item==root:break
            if item.exists() and (item.is_symlink() or getattr(item.stat(),"st_file_attributes",0)&stat.FILE_ATTRIBUTE_REPARSE_POINT):
                raise ValueError("Symlink or junction in installed preview")
        path=resolved
    if not path.is_file() or path.is_symlink():
        raise ValueError("Missing or non-regular file")
    return path

def _read_json(path,root):
    path=_regular(path,root)
    if path.stat().st_size>4*1024*1024:
        raise ValueError("Manifest exceeds size limit")
    data=json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data,dict):
        raise ValueError("Expected a manifest object")
    return data

@lru_cache(maxsize=256)
def _sha_cached(path,size,mtime_ns,ctime_ns):
    with Path(path).open("rb") as file:
        digest=hashlib.file_digest(file,"sha256").hexdigest()
    return digest

def file_sha(path):
    path=Path(path)
    st=path.stat()
    digest=_sha_cached(str(path.resolve()),st.st_size,st.st_mtime_ns,st.st_ctime_ns)
    now=path.stat()
    if (st.st_size,st.st_mtime_ns,st.st_ctime_ns)!=(now.st_size,now.st_mtime_ns,now.st_ctime_ns):
        raise ValueError("File changed while checking preview")
    return digest

def fit_identity(fit):
    return "sav-"+hashlib.sha256(json.dumps(fit,sort_keys=True).encode()).hexdigest()[:12]

def _prefix(names):
    names=list(names)
    parsed=[PROP_RE.fullmatch(name) for name in names]
    if not names or not all(parsed) or len(names)!=len(set(names)):
        raise ValueError("Invalid native prop identity")
    prefixes={m.group(1) for m in parsed}
    if len(prefixes)!=1:
        raise ValueError("Native props do not share a fitted geometry identity")
    return prefixes.pop()

def _verify_glb(path,root,prefix,full_sha=None):
    path=_regular(path,root)
    with path.open("rb") as f:
        header=f.read(20)
    if len(header)!=20:
        raise ValueError("Fitted preview GLB header is truncated")
    magic,version,length,json_length,chunk_type=struct.unpack("<4sIIII",header)
    if magic!=b"glTF" or version!=2 or length!=path.stat().st_size or chunk_type!=0x4E4F534A or not 0<json_length<=length-20:
        raise ValueError("Fitted preview is not a complete GLB v2")
    digest=file_sha(path)
    if not digest.startswith(prefix) or (full_sha is not None and digest!=full_sha):
        raise ValueError("Fitted preview checksum does not match installed geometry")
    return path,digest

def _find_exact_fit(fit,names,exports_root):
    """Recover an existing complete fitted GLB only with two exact matches."""
    root=Path(exports_root).resolve()
    prefix=_prefix(names)
    if not root.is_dir():
        return None,None,"Fitted exports folder unavailable"
    matches=[]
    for folder in sorted(root.glob("fitted-*"),key=lambda x:str(x).casefold()):
        if not folder.is_dir() or folder.is_symlink():continue
        try:
            candidate=_read_json(folder/"fit-manifest.json",root)
            if candidate!=fit:continue
            path,digest=_verify_glb(folder/"fitted.glb",root,prefix)
            matches.append((path,digest))
        except (OSError,ValueError,KeyError,TypeError):
            continue
    if not matches:return None,None,"No exact fitted GLB matching installed geometry"
    # A prefix collision is improbable, but reject ambiguous distinct bytes.
    if len({digest for _,digest in matches})!=1:
        return None,None,"Multiple distinct fitted GLBs match an abbreviated geometry identity"
    path,digest=matches[0]
    return path,digest,"Verified exact fitted export"

def retain_package_preview(package,fit,part_names,exports_root=None):
    """Package-builder step: archive immutable preview in the new package.

    No live runner is touched. The app's export flow passes an existing
    fitted GLB and manifests; exact hash/fit checking prevents copying
    a stale, similarly named or different-paint vehicle. Legacy/CLI builds
    without a recoverable fit remain usable and declare preview unavailable.
    """
    package=Path(package).resolve(strict=True)
    root=Path(exports_root or package.parent).resolve()
    src,digest,reason=_find_exact_fit(fit,part_names,root)
    if src is None:return {"status":"unavailable","reason":reason}
    p=package/"preview"/"fitted.glb"
    p.parent.mkdir(exist_ok=True)
    if p.exists():
        # Never overwrite a retained archive in place. A repeated request
        # may only reuse an exact already-verified immutable copy.
        _,check=_verify_glb(p,package,_prefix(part_names),digest)
        return {"status":"verified","path":"preview/fitted.glb","sha256":check,"fit_id":fit_identity(fit)}
    # Copy rather than symlink so deleting/replacing the working fit does
    # not change the preview retained for this generated package.
    tmp=p.with_suffix(".tmp")
    if tmp.exists():raise ValueError("Unexpected preview staging file")
    try:
        shutil.copyfile(src,tmp)
        _,check=_verify_glb(tmp,package,_prefix(part_names),digest)
        os.replace(tmp,p)
    except BaseException:
        if tmp.is_file():tmp.unlink()
        raise
    return {"status":"verified","path":"preview/fitted.glb","sha256":check,"fit_id":fit_identity(fit)}

def _package_preview(meta,receipt_id,prop_names,exports_root):
    root=Path(exports_root).resolve()
    path=None
    try:
        raw=meta.get("package")
        if not isinstance(raw,str) or not raw:
            return None,None,"Installed package location was not saved"
        package=Path(raw).resolve(strict=True)
        if root not in package.parents or package.is_symlink() or not package.is_dir():
            return None,None,"Installed package is outside the trusted exports directory"
        # Both metadata identity and actual package script must agree.
        script=_regular(package/"scripts"/(receipt_id+".luau"),package)
        siblings=list((package/"scripts").glob("*.luau"))
        if len(siblings)!=1 or siblings[0].stem!=receipt_id:
            return None,None,"Package script identity differs from receipt"
        manifest=_read_json(package/"binding-manifest.json",package)
        fit=manifest["source_fit"]
        if not isinstance(fit,dict) or fit_identity(fit)!=receipt_id:
            return None,None,"Binding manifest fit identity differs from receipt"
        names=[part["name"] for part in manifest["parts"]]
        if set(names)!=set(prop_names) or len(names)!=len(prop_names):
            return None,None,"Binding manifest native prop inventory differs from receipt"
        if manifest.get("donor")!=meta.get("donor") and meta.get("donor"):
            return None,None,"Donor differs from installed receipt metadata"
        prefix=_prefix(names)
        preview=manifest.get("preview")
        if isinstance(preview,dict) and preview.get("status")=="verified":
            digest=preview.get("sha256")
            if preview.get("path")!="preview/fitted.glb" or preview.get("fit_id")!=receipt_id or not isinstance(digest,str) or not SHA_RE.fullmatch(digest):
                return None,None,"Retained preview metadata is invalid"
            # An existing immutable preview with bad bytes is not silently
            # replaced by another file. Explicitly mark it unavailable.
            try:
                path,digest=_verify_glb(package/"preview"/"fitted.glb",package,prefix,digest)
                return path,digest,"Verified retained package preview"
            except (OSError,ValueError):
                return None,None,"Retained preview missing or checksum mismatch"
        # Older package format. Search exclusively for exact manifest equality
        # and the native geometry-hash prefix, not source filename or paint.
        return _find_exact_fit(fit,names,root)
    except (OSError,ValueError,KeyError,TypeError):
        return None,None,"Installed package or preview manifest unavailable"

def _receipt(root,receipt_id):
    """Validate the active installed files. Archives/backups never qualify."""
    root=Path(root).resolve(strict=True)
    receipt_path=under(root,f"SAVImports/receipts/{receipt_id}.txt")
    receipt_path=_regular(receipt_path,root)
    if receipt_path.stat().st_size>1024*1024:
        raise ValueError("Receipt exceeds size limit")
    lines=receipt_path.read_text(encoding="utf-8").splitlines()
    path,owned=read_receipt(root,receipt_id)
    if not owned or len(lines)!=len(owned) or len(owned)>512:
        raise ValueError("Empty, duplicate or oversized receipt")
    script_rel=f"scripts/{receipt_id}.luau"
    if script_rel not in owned:raise ValueError("Receipt has no vehicle script")
    props=[Path(rel).stem for rel in owned if rel.endswith(".zdr")]
    _prefix(props)
    # Current receipts split shared catalogue metadata out of the owned-file
    # list; older receipts include a standalone catalogue. Require one route.
    if not any(rel.endswith(".ztyp") for rel in owned):
        data=_read_json(receipt_path.with_suffix(".registration.json"),root)
        if set(data.get("names",[]))!=set(props):
            raise ValueError("Registration inventory differs from receipt")
        catalogue=data.get("catalogue")
        if not isinstance(catalogue,str) or Path(catalogue).name.lower()!="am_electronics.ztyp":
            raise ValueError("Invalid shared catalogue reference")
        _regular(under(root,catalogue),root)
    from runner_install import installed_preview_rel
    preview_rel=installed_preview_rel(receipt_id)
    for rel,digest in owned.items():
        if rel==preview_rel:continue # optional presentation corruption must not hide a valid install
        file=_regular(under(root,rel),root)
        if file_sha(file)!=digest:
            raise ValueError("Installed file differs from receipt")
    # Metadata may be absent for an older install, but never invent a preview.
    try:
        meta=_read_json(receipt_path.with_suffix(".json"),root)
    except (OSError,ValueError):
        meta={}
    if meta.get("id",receipt_id)!=receipt_id:
        meta={}
    # If uninstalled concurrently during scanning, don't show this bay.
    if not path.is_file():raise ValueError("Receipt was removed")
    return props,meta,owned.get(preview_rel)

def _runner_preview(root,receipt_id,prop_names,digest):
    from runner_install import installed_preview_rel
    try:
        rel=installed_preview_rel(receipt_id)
        path,verified=_verify_glb(under(root,rel),root,_prefix(prop_names),digest)
        return path,verified,"Verified installed runner preview"
    except (OSError,ValueError,TypeError):
        return None,None,"Installed preview missing or checksum mismatch"

def _runners(runners):
    if runners is None:runners=discover()
    elif isinstance(runners,(str,Path)):runners=[runners]
    accepted={}
    for exe in runners:
        try:
            exe=Path(exe).resolve(strict=True)
            if not exe.is_file() or not re.fullmatch(RUNNER,exe.name,re.I) or re.search("launcher|setup|installer|uninstall",exe.name,re.I):
                continue
            key=str(exe.parent).casefold()
            priority=(exe.name.lower()!="vodka.exe",str(exe).casefold())
            if key not in accepted or priority<accepted[key][0]:accepted[key]=(priority,exe)
        except (OSError,ValueError,TypeError):continue
    return [exe for _,exe in sorted(accepted.values(),key=lambda x:x[0])]

_LEGACY_DELUXO_RECEIPT = "Deluxo-Install-1.0.txt"
_LEGACY_DELUXO_SCRIPT = "scripts/sav_deluxo_v59_coquette_comparison.luau"
_LEGACY_DELUXO_ADDON = "mods/stream/Sav-Deluxo-V59-Coquette/addon/"
_LEGACY_DELUXO_CATALOGUE = "mods/stream/addon/Sav-Deluxo-V59-Coquette/am_electronics.ztyp"
_LEGACY_DELUXO_ASSETS = (
    "sav_v59_fixed_body_and_engine_bay_1", "sav_v59_gullwing_l_finish",
    "sav_v59_gullwing_r_finish", "sav_v59_hood_finish",
    "sav_v59_wheel_lf_1", "sav_v59_wheel_lr_1",
    "sav_v59_wheel_rf_1", "sav_v59_wheel_rr_1",
)


def _legacy_deluxo(exe,root,bay):
    """Verify the separate V59 installer, not a guessed native asset match.

    Its receipt predates SAV Imports and contains exact installed checksums.
    Shared catalogue bytes can legitimately change after installation, so
    require the active core archetype records instead of its obsolete hash.
    Read only; the portable editor never writes to this legacy installation.
    """
    receipt=_regular(root/_LEGACY_DELUXO_RECEIPT,root)
    if not 0<receipt.stat().st_size<=256*1024:
        raise ValueError("Invalid Deluxo installer receipt")
    records={}
    for line in receipt.read_text(encoding="utf-8-sig").splitlines():
        name,sep,digest=line.partition("|")
        name=name.replace(chr(92),"/").casefold()
        if not sep or name in records or not SHA_RE.fullmatch(digest.lower()):
            raise ValueError("Invalid Deluxo installer receipt row")
        records[name]=digest.lower()
    needed=(_LEGACY_DELUXO_SCRIPT,)+tuple(
        _LEGACY_DELUXO_ADDON+asset+".zdr" for asset in _LEGACY_DELUXO_ASSETS)
    for name in needed:
        path=_regular(root/name if name==_LEGACY_DELUXO_SCRIPT else
                      root/_LEGACY_DELUXO_ADDON/Path(name).name,root)
        if records.get(name.casefold())!=file_sha(path):
            raise ValueError("Deluxo installation differs from its receipt")
    if _LEGACY_DELUXO_CATALOGUE.casefold() not in records:
        raise ValueError("Deluxo catalogue is missing from the installer receipt")
    script=_regular(root/_LEGACY_DELUXO_SCRIPT,root)
    if script.stat().st_size>2*1024*1024:
        raise ValueError("Deluxo runtime script is oversized")
    source=script.read_text(encoding="utf-8-sig")
    ids={}
    for identifier,name in re.findall(r'\{id="0x([0-9A-Fa-f]{16})",role="[^"]*",name="([a-z0-9_]+)"',source):
        if name in _LEGACY_DELUXO_ASSETS:
            value=bytes.fromhex(identifier)[::-1]
            if name in ids and ids[name]!=value:
                raise ValueError("Conflicting Deluxo asset identifiers")
            ids[name]=value
    if set(ids)!=set(_LEGACY_DELUXO_ASSETS):
        raise ValueError("Missing Deluxo runtime placement records")
    catalogue=_regular(root/_LEGACY_DELUXO_CATALOGUE,root)
    if not 16<catalogue.stat().st_size<=16*1024*1024:
        raise ValueError("Deluxo catalogue is oversized")
    data=catalogue.read_bytes()
    if data[:4]!=b"RSC8":
        raise ValueError("Invalid Deluxo registration catalogue")
    for key in ids.values():
        pos=data.find(key)
        while pos>=0 and (pos%8 or data[pos+24:pos+32]!=key):
            pos=data.find(key,pos+1)
        if pos<0:
            raise ValueError("Deluxo core archetype missing from installed catalogue")
    # An installed collection of ZDRs is not an exact fitted GLB. Do not
    # guess the model, paint, transform or textures from a donor/source name.
    return dict(bay=bay,id="legacy-deluxo-v59",name="Deluxo",donor="coquette",
                runner=exe,runner_root=root,preview_path=None,preview_sha256=None,
                missing_preview=True,legacy=True,read_only=True,
                status="Installed (legacy Deluxo); exact 3D preview unavailable")


def enumerate_installed(runners=None,max_cars=8,exports_root=None):
    """Return deterministic installed inventory entries, never fakes.

    Default 8 entries; explicit larger max_cars is bounded to 32.

    runners: single chosen runner executable, iterable of runner executable
    paths, or None for discovered runner installations.
    Each entry is a dict: bay (0-31), id, name, donor, runner (Path),
    runner_root (Path), preview_path (Path or None), preview_sha256,
    missing_preview (bool), status. Verified installs missing a preview
    retain a bay and explicit status; invalid or uninstalled ones vanish.
    """
    cap=max(0,min(MAX_INVENTORY_CARS,int(max_cars)))
    exports_root=Path(exports_root or EXPORTS).resolve()
    out=[]
    if cap==0:return out
    for exe in _runners(runners):
        try:
            root=exe.parent.resolve(strict=True)
            folder=under(root,"SAVImports/receipts")
            # Legacy installers may not have any SAV Imports receipts.
            paths=sorted(folder.glob("sav-*.txt"),key=lambda p:p.name.casefold()) if folder.is_dir() else []
        except (OSError,ValueError):continue
        for p in paths:
            receipt_id=p.stem
            if not ID_RE.fullmatch(receipt_id):continue
            try:
                props,meta,owned_preview=_receipt(root,receipt_id)
                # Discard runner metadata that points to a different root.
                declared=meta.get("runner")
                if declared and Path(declared).resolve().parent!=root:meta={}
                if owned_preview is not None:
                    path,digest,reason=_runner_preview(root,receipt_id,props,owned_preview)
                else:
                    path,digest,reason=_package_preview(meta,receipt_id,props,exports_root)
                if not p.is_file():continue
                name=meta.get("name")
                if not isinstance(name,str) or not name.strip():name=receipt_id
                donor=meta.get("donor")
                if not isinstance(donor,str):donor=""
                out.append(dict(bay=len(out),id=receipt_id,name=name,donor=donor,
                                runner=exe,runner_root=root,preview_path=path,
                                preview_sha256=digest,missing_preview=path is None,
                                status=reason))
                if len(out)>=cap:return out
            except (OSError,ValueError,KeyError,TypeError):
                continue
        try:
            out.append(_legacy_deluxo(exe,root,len(out)))
            if len(out)>=cap:return out
        except (OSError,ValueError,KeyError,TypeError):
            pass
    return out

if __name__=="__main__":
    for row in enumerate_installed():
        print(row["bay"],row["name"],row["runner"].name,row["status"],row["preview_path"])


STUDIO_SCALE=.678
# Some approved, very low fitted imports (the Bugatti included) have a
# small original undertray dipping just below the tyre plane. Preserve
# the tyre fit and report that existing overhang; never alter car geometry.
MAX_ORIGINAL_UNDERTRAY_INTRUSION=.035

def _decode_preview(path):
    # Only imported lazily for offline preview geometry; inventory itself
    # has no Qt/GPU dependency and cannot change the runner.
    import sys
    from sav_imports import FORGE
    for sub in ("compiler","studio"):
        directory=str(FORGE/sub)
        if directory not in sys.path:sys.path.insert(0,directory)
    from glb_geometry import read_geometry_source
    from viewport import scene
    import numpy as np
    source,binary=read_geometry_source(Path(path))
    frame=[];keys=[]
    preview,_=scene(source,binary,{},0,frame=frame,keys=keys)
    if len(frame)!=2 or len(keys)!=len(preview) or len(preview.source)!=len(preview):
        raise ValueError("Missing fitted geometry provenance")
    lo,hi=np.asarray(frame,dtype=float)
    center=(lo+hi)*.5
    unscale=float(np.max(hi-lo))/3.1 # exact inverse of viewport.scene normalization
    if not np.isfinite(unscale) or unscale<=0:
        raise ValueError("Invalid fitted model dimensions")
    geometry=[]
    wheel_lows={}
    overall_lows=[];overall_highs=[]
    for (mesh,mat,v,n,ix),(attrs,matrix),key in zip(preview,preview.source,keys):
        # scene() has already applied the node transform (including wheel hub
        # translation) and recorded original vertex-attribute provenance.
        real=np.asarray(v,dtype=float)*unscale+center
        normals=np.asarray(n,dtype=float)
        ix=np.asarray(ix,dtype="u4")
        if not np.isfinite(real).all() or not np.isfinite(normals).all():
            raise ValueError("Nonfinite fitted vertex")
        used=real[np.unique(ix)]
        low,high=used.min(0),used.max(0)
        overall_lows.append(low);overall_highs.append(high)
        node=source["nodes"][key[0]].get("name","") if key is not None else ""
        wheel=re.match(r"^(wheel_(?:lf|lr|rf|rr))(?:$|__)",node.lower())
        if wheel:
            label=wheel.group(1)
            wheel_lows[label]=min(wheel_lows.get(label,float("inf")),float(low[1]))
        geometry.append((mat,real,normals,ix,attrs,np.asarray(matrix,dtype=float)))
    if set(wheel_lows)!={"wheel_lf","wheel_lr","wheel_rf","wheel_rr"}:
        raise ValueError("Verified fitted wheel contact geometry is incomplete")
    return source,binary,geometry,np.min(overall_lows,axis=0),np.max(overall_highs,axis=0),min(wheel_lows.values())

def _ref(index,size,offset,label):
    if type(index) is not int or not 0<=index<size:
        raise ValueError("Invalid preview "+label+" reference")
    return index+offset

def _remap_texture_info(value,key,offset,count):
    """Offset glTF textureInfo references, preserving all material values."""
    if isinstance(value,dict):
        if key.lower().endswith("texture") and "index" in value:
            value["index"]=_ref(value["index"],count,offset,"texture")
        for k,v in value.items():
            if k!="extras" and k!="index":
                _remap_texture_info(v,k,offset,count)
    elif isinstance(value,list):
        for v in value:_remap_texture_info(v,key,offset,count)

def _merge_payload(doc,source,binary_offset,binary_size):
    """Stage a self-contained GLB resource merge without mutating the scene."""
    from copy import deepcopy
    groups=("bufferViews","accessors","samplers","images","textures","materials","meshes")
    counts={k:len(source.get(k,[])) for k in groups}
    offsets={k:len(doc.get(k,[])) for k in groups}
    pending={k:deepcopy(source.get(k,[])) for k in groups}
    def ref(idx,k):return _ref(idx,counts[k],offsets[k],k)
    for bv in pending["bufferViews"]:
        start=bv.get("byteOffset",0);length=bv.get("byteLength")
        if bv.get("buffer",0)!=0 or not isinstance(start,int) or not isinstance(length,int) or not 0<=start<=start+length<=binary_size:
            raise ValueError("Preview buffer view escapes its fitted GLB")
        if "EXT_meshopt_compression" in bv.get("extensions",{}):
            raise ValueError("Compressed preview requires unsupported resource relocation")
        bv["buffer"]=0;bv["byteOffset"]=start+binary_offset
    for a in pending["accessors"]:
        if "bufferView" in a:a["bufferView"]=ref(a["bufferView"],"bufferViews")
        if "sparse" in a:
            for component in ("indices","values"):
                a["sparse"][component]["bufferView"]=ref(a["sparse"][component]["bufferView"],"bufferViews")
    for image in pending["images"]:
        if "bufferView" in image:image["bufferView"]=ref(image["bufferView"],"bufferViews")
        elif not isinstance(image.get("uri"),str) or not image["uri"].startswith("data:"):
            raise ValueError("Fitted preview has an external or missing texture")
    for texture in pending["textures"]:
        if "sampler" in texture:texture["sampler"]=ref(texture["sampler"],"samplers")
        if "source" in texture:texture["source"]=ref(texture["source"],"images")
        for extension in texture.get("extensions",{}).values():
            if isinstance(extension,dict) and "source" in extension:
                extension["source"]=ref(extension["source"],"images")
    for material in pending["materials"]:
        _remap_texture_info(material,"",offsets["textures"],counts["textures"])
    # Keep mesh descriptions for automotive.plan's material classification
    # only; no original nodes/scenes are merged or made editable/pickable.
    for mesh in pending["meshes"]:
        mesh["name"]="Installed preview "+mesh.get("name","mesh")
        for primitive in mesh.get("primitives",[]):
            if "KHR_draco_mesh_compression" in primitive.get("extensions",{}):
                raise ValueError("Compressed preview requires unsupported resource relocation")
            primitive["attributes"]={key:ref(idx,"accessors") for key,idx in primitive["attributes"].items()}
            if "indices" in primitive:primitive["indices"]=ref(primitive["indices"],"accessors")
            if "material" in primitive:primitive["material"]=ref(primitive["material"],"materials")
            if "targets" in primitive:
                primitive["targets"]=[{key:ref(idx,"accessors") for key,idx in target.items()} for target in primitive["targets"]]
            variants=primitive.get("extensions",{}).get("KHR_materials_variants")
            if isinstance(variants,dict):
                # Variant definitions are scene-wide, and not needed for the
                # already fitted material assignment. Remove only descriptor.
                primitive["extensions"].pop("KHR_materials_variants",None)
    return pending,offsets,counts

def append_installed_cars(doc,blob,parts,entries,slots,*,progress=None):
    """Append verified fitted vehicles into absolute garage lift spaces.

    slots (up to sixteen renderer bays) use dict keys x,z,y (wheel contact deck), width,
    length,height (clear space), orientation (0 or 180 degrees about Y).
    Each car is centered at nominal .678 studio scale, with fitted wheel
    min-Y at deck y. Oversized cars are uniformly scaled down only in this
    preview, keeping the original immutable GLB, fitted game size and colors.

    Returns (combined_blob_bytes, mesh_ids, statuses), where mesh_ids is a
    set of static display mesh IDs above 300000. statuses has one record per
    slot including explicit empty/missing/oversized/parked results.
    Only this preview document and parts collection are modified, no files.
    Optional progress reports one completed check per physical bay.
    """
    import numpy as np
    if len(doc.get("buffers",[]))!=1 or not hasattr(parts,"source"):
        raise ValueError("Append needs the studio's single-buffer document and Parts container")
    slots=list(slots)[:MAX_DISPLAY_BAYS]
    # Inventory may deliberately expose a larger future capacity. Select only
    # eligible numbered display bays after sorting; input iteration order never
    # changes which actual slots render.
    entries=sorted((row for row in entries if type(row.get("bay")) is int and 0<=row["bay"]<len(slots)),key=lambda row:row["bay"])
    binary=bytearray(blob)
    if doc["buffers"][0].get("byteLength")!=len(binary):
        raise ValueError("Preview buffer length does not match the assembled room")
    ids=set()
    existing={p[0] for p in parts}
    statuses=[dict(bay=i,id=None,name=None,visible=False,status="Empty") for i in range(len(slots))]
    from garage_progress import Progress
    reporter=Progress(progress)
    # sorted() is stable; retain the old first-entry behavior for duplicates.
    first={}
    for entry in entries:first.setdefault(entry["bay"],entry)
    for bay in range(len(slots)):
        e=first.get(bay)
        reporter.emit(bay,len(slots),f"Checking installed display bay {bay+1} of {len(slots)}")
        if e is None:continue
        row=dict(bay=bay,id=e.get("id"),name=e.get("name"),visible=False,status="Preview unavailable")
        statuses[bay]=row
        if e.get("missing_preview") or e.get("preview_path") is None:
            row["status"]=e.get("status","No verified fitted preview");continue
        try:
            path=Path(e["preview_path"])
            digest=e.get("preview_sha256")
            if not isinstance(digest,str) or not SHA_RE.fullmatch(digest) or file_sha(path)!=digest:
                raise ValueError("Verified preview bytes changed")
            slot=slots[bay]
            sx,sy,sz=(float(slot[k]) for k in ("x","y","z"))
            width,length,height=(float(slot[k]) for k in ("width","length","height"))
            orientation=int(slot.get("orientation",0))
            if not np.isfinite([sx,sy,sz,width,length,height]).all() or min(width,length,height)<=0 or orientation not in (0,180):
                raise ValueError("Invalid physical lift slot")
            source,source_blob,geometry,lo,hi,tyre_min=_decode_preview(path)
            real_extent=hi-lo
            real_height=hi[1]-tyre_min
            dimensions=np.array([real_extent[0],real_extent[2],real_height],dtype=float)
            if not np.isfinite(dimensions).all() or np.min(dimensions)<=1e-8:
                raise ValueError("Malformed fitted vehicle clearance dimensions")
            # Actual installed GLB and game fit stay immutable. Use one
            # isotropic display factor, never enlarge the nominal model and
            # leave 2% clearance when oversized rather than touching the lift.
            ratios=np.array([width,length,height],dtype=float)/(dimensions*STUDIO_SCALE)
            fit_ratio=min(1.,float(np.min(ratios)))
            visual_scale=STUDIO_SCALE*(fit_ratio*.98 if fit_ratio<1. else 1.)
            if not np.isfinite(visual_scale) or visual_scale<=1e-8:
                raise ValueError("Invalid visual lift fit scale")
            ext=real_extent*visual_scale
            car_height=real_height*visual_scale
            undertray=max(0.,(tyre_min-lo[1])*visual_scale)
            row["size"]=[float(ext[0]),float(car_height),float(ext[2])]
            row["source_undertray_intrusion"]=float(undertray)
            row["scale"]=float(visual_scale)
            row["scale_ratio"]=float(visual_scale/STUDIO_SCALE)
            if undertray>MAX_ORIGINAL_UNDERTRAY_INTRUSION:
                row["status"]="Source body extends too far below tyre contact; not displayed";continue
            rotation=np.diag([-1.,1.,-1.]) if orientation==180 else np.eye(3)
            center=(lo+hi)*.5
            anchor=np.array([center[0],tyre_min,center[2]])
            target=np.array([sx,sy,sz])
            aligned=(len(binary)+3)&~3
            pending,offsets,counts=_merge_payload(doc,source,aligned,len(source_blob))
            newparts=[];sources=[];newids=[]
            if len(geometry)>=MESH_ID_STRIDE:
                raise ValueError("Too many individual preview draw sections")
            # Reserve a separate deterministic block per bay. If another
            # static scene component already uses any IDs in this block,
            # jump an entire display-block cycle, never collide with another
            # bay's preferred range, and keep all IDs above the edit range.
            base=MESH_ID_BASE+bay*MESH_ID_STRIDE
            all_used=existing|ids
            while any(base+i in all_used for i in range(len(geometry))):
                base+=MAX_DISPLAY_BAYS*MESH_ID_STRIDE
                if base+MESH_ID_STRIDE>=2**31:
                    raise ValueError("No available static preview mesh ID block")
            for i,(mat,v,n,ix,attrs,matrix) in enumerate(geometry):
                mid=base+i
                v=((v-anchor)@rotation.T*visual_scale+target).astype("f")
                n=(n@rotation.T).astype("f")
                mat=int(mat)
                remapped_mat=_ref(mat,counts["materials"],offsets["materials"],"material") if mat>=0 else -1
                remapped_attrs={key:_ref(idx,counts["accessors"],offsets["accessors"],"attribute") for key,idx in attrs.items()}
                newparts.append((mid,remapped_mat,v,n,ix))
                sources.append((remapped_attrs,rotation@matrix))
                newids.append(mid)
            # No scene mutation before all geometry and references validate.
            binary.extend(b"\0"*(aligned-len(binary)));binary.extend(source_blob)
            for k,values in pending.items():doc.setdefault(k,[]).extend(values)
            used=doc.setdefault("extensionsUsed",[])
            for extension in source.get("extensionsUsed",[]):
                if extension not in used:used.append(extension)
            parts.extend(newparts);parts.source.extend(sources);ids.update(newids)
            row.update(visible=True,status=("Parked; exact fitted materials and nominal scale" if visual_scale==STUDIO_SCALE else
                       f"Parked; exact fitted materials, preview scale {visual_scale:.4f} ({visual_scale/STUDIO_SCALE:.0%} of nominal)"),
                       mesh_ids=newids,contact_y=sy,scale=float(visual_scale),scale_ratio=float(visual_scale/STUDIO_SCALE),material_offset=offsets["materials"],material_count=counts["materials"])
            if undertray>1e-4:
                row["status"]+=" (original undertray below tyre plane)"
        except (OSError,ValueError,KeyError,TypeError,IndexError,ArithmeticError,MemoryError) as exc:
            row["status"]="Preview omitted: "+str(exc)
    doc["buffers"][0]["byteLength"]=len(binary)
    result=(bytes(binary),ids,statuses)
    reporter.emit(len(slots),len(slots),"Installed display bays checked")
    return result

