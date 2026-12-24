"""Validated committed modular wheel components, retaining original source data."""
from __future__ import annotations
from pathlib import Path
from copy import deepcopy
import hashlib,os,re,shutil,json,tempfile
import numpy as np

KINDS={"wheel","rim","tire"}
PANEL_KINDS={"spoiler","bonnet","custom","seat"}
COMMITTED_KINDS=KINDS|PANEL_KINDS|{"steering"}
# Public v1.0 disables new replacement steering wheels; legacy recipes remain readable.
STEERING_REPLACEMENT_ENABLED=False
CORNERS=("lf","rf","lr","rr")
MAX_ASSET_BYTES=128*1024**2
MAX_RECORDS=16
SPIN_KINDS={"custom","spoiler","bonnet"}
SPIN_AXES={"x":[1.,0.,0.],"y":[0.,1.,0.],"z":[0.,0.,1.]}

def normalize_spin(value,category):
    """Strict persisted animation settings. Missing/disabled is static and legacy-safe."""
    if value is None:return None
    if not isinstance(value,dict):raise ValueError("Invalid rotation settings.")
    mode=value.get("mode")
    if mode=="disabled":return None
    if category not in SPIN_KINDS or mode not in ("continuous","wheel"):
        raise ValueError("Independent rotation is supported for accessories, not replacement wheels or seats.")
    axis=value.get("axis");direction=value.get("direction")
    if axis not in SPIN_AXES or type(direction) is not int or direction not in (-1,1):
        raise ValueError("Invalid rotation axis or direction.")
    pivot=np.asarray(value.get("pivot_offset"),float)
    if pivot.shape!=(3,) or not np.isfinite(pivot).all() or np.max(np.abs(pivot))>10:
        raise ValueError("Invalid rotation pivot offset.")
    result={"mode":mode,"axis":axis,"direction":direction,"pivot_offset":pivot.tolist()}
    if mode=="continuous":
        rpm=float(value.get("rpm",0))
        if not np.isfinite(rpm) or not 0<rpm<=600:raise ValueError("Rotation speed must be greater than 0 and at most 600 RPM.")
        result["rpm"]=rpm
    else:
        wheel=value.get("wheel");ratio=float(value.get("ratio",0))
        if wheel not in CORNERS or not np.isfinite(ratio) or not 0<ratio<=20:
            raise ValueError("Select a wheel and a positive ratio no greater than 20.")
        result.update(wheel=wheel,ratio=ratio)
    return result

def spin_geometry(matrix,points,setting):
    """Vehicle-frame pivot about placed bounds centre and unit axis."""
    m=np.asarray(matrix,float);pts=np.asarray(points,float)
    center=(pts.min(0)+pts.max(0))*.5
    pivot=m[:3,:3]@center+m[:3,3]+np.asarray(setting["pivot_offset"],float)
    return pivot,np.array(SPIN_AXES[setting["axis"]],float)

def spin_preview_matrix(matrix,points,setting,degrees):
    m=np.asarray(matrix,float).copy()
    if setting is None:return m
    pivot,axis=spin_geometry(m,points,setting)
    x,y,z=axis;a=np.deg2rad(float(degrees)*setting["direction"]);c,s=np.cos(a),np.sin(a);t=1-c
    r=np.array([[t*x*x+c,t*x*y-s*z,t*x*z+s*y],[t*x*y+s*z,t*y*y+c,t*y*z-s*x],[t*x*z-s*y,t*y*z+s*x,t*z*z+c]])
    m[:3,:3]=r@m[:3,:3];m[:3,3]=pivot+r@(m[:3,3]-pivot)
    return m


def sha(path):
    with Path(path).open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def face_hash(ids):
    return hashlib.sha256(np.asarray(ids,dtype="<u8").tobytes()).hexdigest()

def committed(records):
    return [r for r in records or [] if r.get("category") in COMMITTED_KINDS and r.get("preview_only") is False]

def portable_records(records):
    return [{k:deepcopy(v) for k,v in r.items() if k not in ("asset_path","asset_origin_path")} for r in committed(records)]

def _part_path(path,expected):
    p=Path(path).resolve(strict=True)
    if not p.is_file() or p.suffix.lower()!=".glb" or p.stat().st_size>MAX_ASSET_BYTES or sha(p)!=expected:
        raise ValueError("Committed add-on file is missing, changed, or oversized.")
    return p

def resolve_asset(record):
    try:return _part_path(record.get("asset_path",""),record["asset_sha256"])
    except (OSError,ValueError):
        if not record.get("asset_origin_path"):raise
        return _part_path(record["asset_origin_path"],record["asset_sha256"])

def _project_addon_directory(project_path):
    """Derive the sidecar location only from the selected project filename."""
    project=Path(project_path)
    parent=project.parent.resolve(strict=True)
    directory=parent/(project.name+".assets")
    if directory.exists() or directory.is_symlink():
        if directory.is_symlink() or not directory.is_dir() or directory.resolve(strict=True)!=directory:
            raise ValueError("The project's add-on folder must be a regular folder beside its JSON file.")
    return directory


def _project_records(records):
    if not isinstance(records,list) or len(records)>MAX_RECORDS:
        raise ValueError("Invalid saved project add-on list.")
    return [validate_record(deepcopy(row)) for row in records]


def _copy_project_asset(source,destination,digest):
    """Keep a single exact copy per SHA, with no partially written final asset."""
    source=_part_path(source,digest)
    if destination.exists() or destination.is_symlink():
        if destination.is_symlink():raise ValueError("Saved add-on file cannot be a symlink.")
        _part_path(destination,digest)
        return
    fd,temp_name=tempfile.mkstemp(prefix=".sav-addon-",suffix=".glb",dir=destination.parent)
    temporary=Path(temp_name)
    try:
        with os.fdopen(fd,"wb") as out,source.open("rb") as inp:
            shutil.copyfileobj(inp,out,1024*1024)
        _part_path(temporary,digest)
        # Another save might have finished since the initial existence check.
        if destination.exists() or destination.is_symlink():
            if destination.is_symlink():raise ValueError("Saved add-on file cannot be a symlink.")
            _part_path(destination,digest)
        else:
            os.replace(temporary,destination)
        _part_path(destination,digest)
    finally:
        temporary.unlink(missing_ok=True)


def save_project_document(project_path, data):
    """Save editable JSON + content-addressed assets. No session path is serialized.

    The JSON remains small and compatible with the schema-1 model/fit metadata.
    Keep its sibling .assets folder when moving the project to another system.
    """
    project=Path(project_path)
    recipe=deepcopy(data)
    records=_project_records(recipe.get("addon_placements",[]))
    if records:
        directory=_project_addon_directory(project)
        directory.mkdir(exist_ok=True)
        for row in records:
            digest=row["asset_sha256"]
            _copy_project_asset(resolve_asset(row),directory/(digest+".glb"),digest)
        recipe["addon_placements"]=portable_records(records)
    else:recipe.pop("addon_placements",None)
    payload=json.dumps(recipe,indent=2).encode("utf8")
    if len(payload)>64*1024**2:raise ValueError("Project JSON is too large.")
    fd,temp_name=tempfile.mkstemp(prefix=".sav-project-",suffix=".json",dir=project.parent)
    temporary=Path(temp_name)
    try:
        with os.fdopen(fd,"wb") as out:out.write(payload)
        os.replace(temporary,project)
    finally:
        temporary.unlink(missing_ok=True)
    return project


def restore_project_addons(project_path, records, locate=None):
    """Resolve the exact saved GLBs, including legacy records referencing a dead session.

    Prefer the project sidecar, then extant old paths (also used by fitted-GLB
    extraction), then a known local catalogue asset of the exact same digest.
    A missing or changed asset never becomes a guessed replacement.
    """
    rows=_project_records(records)
    if not rows:return []
    directory=_project_addon_directory(project_path)
    catalogue=None
    recovered={}
    for row in rows:
        digest=row["asset_sha256"]
        if digest not in recovered:
            choices=[directory/(digest+".glb")]
            choices.extend(Path(row[key]) for key in ("asset_path","asset_origin_path") if isinstance(row.get(key),str) and row[key])
            found=None
            for choice in choices:
                try:
                    if choice.parent==directory and (choice.is_symlink() or choice.resolve(strict=True).parent!=directory):
                        continue
                    found=_part_path(choice,digest)
                    break
                except (OSError,ValueError):continue
            if found is None:
                if catalogue is None:
                    from addon_parts_ui import local_catalogue
                    catalogue=local_catalogue()
                for entry in catalogue:
                    if entry.get("sha256")!=digest:continue
                    try:found=_part_path(entry["path"],digest);break
                    except (OSError,ValueError):continue
            if found is None and locate is not None:
                candidate=locate(deepcopy(row))
                if candidate:
                    try:found=_part_path(candidate,digest)
                    except (OSError,ValueError):pass
            if found is None:
                raise ValueError("Saved add-on '"+row["name"]+"' is missing or changed. Locate the exact original GLB (SHA-256 "+digest+") to restore the project; no attachments were discarded.")
            recovered[digest]=found
        row["asset_path"]=str(recovered[digest])
        row["asset_origin_path"]=str(recovered[digest])
    return rows


def validate_record(r):
    if not isinstance(r,dict) or r.get("category") not in COMMITTED_KINDS or r.get("preview_only") is not False:
        raise ValueError("Invalid committed add-on.")
    for key in ("asset_sha256","source_sha256"):
        if not isinstance(r.get(key),str) or not re.fullmatch(r"[0-9a-f]{64}",r[key]):raise ValueError("Invalid add-on integrity hash.")
    if not isinstance(r.get("name"),str) or not 0<len(r["name"])<=128:raise ValueError("Invalid add-on name.")
    normalize_spin(r.get("spin"),r["category"])
    m=np.asarray(r.get("matrix"),float)
    if m.shape!=(4,4) or not np.isfinite(m).all() or not np.allclose(m[3],[0,0,0,1]) or abs(np.linalg.det(m[:3,:3]))<1e-15 or np.max(abs(m))>1e7:raise ValueError("Invalid committed add-on matrix.")
    if r["category"]=="steering":
        delta=np.asarray(r.get("donor_delta"),float)
        if delta.shape!=(4,4) or not np.isfinite(delta).all() or not np.allclose(delta[3],[0,0,0,1]) or abs(np.linalg.det(delta[:3,:3]))<1e-12:
            raise ValueError("Invalid donor-guided steering adjustment.")
        return r
    if r["category"] in PANEL_KINDS:
        if not isinstance(r.get("mount_group"),str) or not r["mount_group"]:raise ValueError("Invalid add-on mount.")
        if r["category"]=="seat" and r["mount_group"]!="body":raise ValueError("Added seat must be fixed to the body.")
        if r["category"]=="custom":
            role=r.get("mount_role","body" if r["mount_group"]=="body" else None)
            if role not in ("body","door","bonnet","boot","hatch","wheel") or (role=="body")!=(r["mount_group"]=="body"):raise ValueError("Invalid verified custom mount role.")
            if role=="wheel" and r.get("mount_corner") not in CORNERS:raise ValueError("Invalid verified custom wheel corner.")
        return r
    if r.get("corner") not in CORNERS or r.get("binding_slot")!="wheel_"+r["corner"]:raise ValueError("Invalid wheel binding slot.")
    if not isinstance(r.get("faces_sha256"),str) or not re.fullmatch(r"[0-9a-f]{64}",r["faces_sha256"]):raise ValueError("Invalid add-on face hash.")
    if type(r.get("face_count")) is not int or not 0<r["face_count"]<=5_000_000:raise ValueError("Invalid add-on face count.")
    if not isinstance(r.get("target_group"),str):raise ValueError("Invalid wheel group.")
    for key in ("target_pivot","target_dimensions","target_visual_center"):
        a=np.asarray(r.get(key),float)
        if a.shape!=(3,) or not np.isfinite(a).all() or np.max(abs(a))>1e4:raise ValueError("Invalid committed wheel target.")
    if min(r["target_dimensions"])<=0:raise ValueError("Invalid wheel dimensions.")
    return r

def custom_mount_target(studio,mount):
    """Resolve actual explicitly reviewed motion ownership; no guessed groups."""
    if mount=="body":return {"name":"body","role":"body"}
    g=getattr(studio,"review_motion_groups",{}).get(mount)
    role=g.get("role") if g else None
    if role not in ("door","bonnet","boot","hatch","wheel") or getattr(studio,"decisions",{}).get(mount) is not True:
        raise ValueError("Confirm the actual moving part in Review before mounting a custom attachment.")
    target={"name":mount,"role":role}
    if role=="wheel":
        from addon_parts_ui import wheel_targets
        candidates=[(corner,t) for corner,t in wheel_targets(studio).items() if t["name"]==mount and len(t["full_faces"])]
        if len(candidates)!=1:raise ValueError("Custom wheel mount has no verified measured hub.")
        target["corner"]=candidates[0][0]
    return target

def snapshot(studio,record,folder):
    """Commit an explicit, revalidated choice; retain a hashed session copy."""
    from addon_parts_ui import wheel_targets,read_asset
    kind=record.get("category")
    if kind=="steering" and not STEERING_REPLACEMENT_ENABLED:raise ValueError("New steering wheel replacements are temporarily unavailable in this release.")
    if kind not in COMMITTED_KINDS:return []
    source=Path(studio.current);source_hash=sha(source);path=Path(record["asset_path"]).resolve(strict=True)
    asset=read_asset(path,kind);asset_hash=sha(path)
    if record.get("asset_sha256_expected") and record["asset_sha256_expected"]!=asset_hash:raise ValueError("Checked add-on changed before applying it.")
    root=Path(folder);root.mkdir(exist_ok=True,parents=True);dest=root/(asset_hash+".glb")
    if not dest.exists():
        with dest.open("xb") as out,path.open("rb") as inp:shutil.copyfileobj(inp,out,1024*1024)
    _part_path(dest,asset_hash)
    if kind=="steering":
        fit=getattr(studio,"fit_dialog",None)
        if fit is None or not fit.ready or Path(fit.source)!=source:raise ValueError("Choose and fit a donor first.")
        # Existing source wheel must be explicitly reviewed before replacement.
        existing=next((g for g in studio.review_motion_groups.values() if g.get("role")=="steering"),None)
        if existing is not None and studio.decisions.get(existing["name"]) is not True:
            raise ValueError("Confirm the existing source steering wheel before replacing it.")
        solution=steering_solution(fit,asset.points)
        if solution.get("status")!="suggested":raise ValueError(solution.get("reason","Donor steering grip not verified."))
        current=np.asarray(record["matrix"],float)
        delta=source_to_fit(fit)@current@np.linalg.inv(solution["fitted_matrix"])
        r={"category":"steering","asset_path":str(dest),"asset_origin_path":str(path),"asset_sha256":asset_hash,
           "source_sha256":source_hash,"name":path.stem[:128],"matrix":record["matrix"],"donor_delta":delta.tolist(),"preview_only":False}
        return [validate_record(r)]
    if kind in PANEL_KINDS:
        mount=record.get("mount_group","body")
        if kind=="seat" and mount!="body":raise ValueError("Added seat must be fixed to the body.")
        if kind=="custom":
            if record.get("asset_sha256_expected")!=asset_hash:raise ValueError("Validate the custom GLB before attachment.")
            selected_mount=custom_mount_target(studio,mount)
        elif mount!="body":
            group=studio.review_motion_groups.get(mount,{})
            roles=("bonnet",) if kind=="bonnet" else ("boot","hatch")
            if group.get("role") not in roles or studio.decisions.get(mount) is not True:
                raise ValueError("Confirm the actual moving panel before attaching an add-on to it.")
        r={"category":kind,"asset_path":str(dest),"asset_origin_path":str(path),"asset_sha256":asset_hash,
           "source_sha256":source_hash,"name":path.stem[:128],"matrix":record.get("matrix"),
           "mount_group":mount,"preview_only":False}
        spin=normalize_spin(record.get("spin"),kind)
        if spin is not None:r["spin"]=spin
        if kind=="custom":
            r["mount_role"]=selected_mount["role"]
            if r["mount_role"]=="wheel":r["mount_corner"]=selected_mount["corner"]
        return [validate_record(r)]
    targets=wheel_targets(studio);out=[]
    for corner,m in record.get("matrices",{}).items():
        t=targets.get(corner);target=record.get("targets",{}).get(corner)
        if t is None or target is None or target.get("target_group")!=t["name"]:raise ValueError("Wheel group changed. Review before committing.")
        ids=t[{"wheel":"full_faces","rim":"rim_faces","tire":"rubber_faces"}[kind]]
        if not len(ids) or not set(ids).issubset(set(record.get("concealed_faces",[]))):raise ValueError("Original replacement face selection changed.")
        r={"category":kind,"corner":corner,"asset_path":str(dest),"asset_origin_path":str(path),"asset_sha256":asset_hash,
           "source_sha256":source_hash,"name":path.stem[:128],"matrix":m,
           "target_group":t["name"],"binding_slot":"wheel_"+corner,
           "target_pivot":target["target_pivot"],"target_dimensions":target["target_dimensions"],
           "target_visual_center":target["target_visual_center"],"face_count":len(ids),"faces_sha256":face_hash(ids),"preview_only":False}
        validate_record(r);out.append(r)
    if not out:raise ValueError("No verified wheel targets selected.")
    return out

def merge(records,new):
    """One current choice per corner/component. Whole wheel supersedes both."""
    out=list(records)
    for r in new:
        if r["category"]=="custom":
            out=[old for old in out if not (old.get("category")=="custom" and old.get("asset_sha256")==r["asset_sha256"] and old.get("preview_only") is False)]
            out.append(r);continue
        if r["category"] in PANEL_KINDS or r["category"]=="steering":
            out=[old for old in out if not (old.get("category")==r["category"] and old.get("preview_only") is False)]
            out.append(r);continue
        out=[old for old in out if not (old.get("category") in KINDS and old.get("preview_only") is False and old.get("corner")==r["corner"] and ("wheel" in (old.get("category"),r["category"]) or old.get("category")==r["category"]))]
        out.append(r)
    if len(committed(out))>MAX_RECORDS:raise ValueError("Too many committed add-on records.")
    return out

def validated_for_fit(fit):
    """Repeat exact geometry ownership/hash checks at export, including yaw slots."""
    from addon_parts_ui import wheel_targets
    records=[r for r in committed(getattr(fit.studio,"_addon_placements",[])) if r["category"] in KINDS]
    if not records:return [],np.zeros(sum(len(p[-1])//3 for p in fit.source_parts),bool)
    if len(records)>MAX_RECORDS:raise ValueError("Too many committed wheel components.")
    targets=wheel_targets(fit.studio);owner=np.concatenate(fit.wheel_face_masks)
    hidden=np.zeros(len(owner),bool);source_hash=sha(fit.source);out=[]
    for r in records:
        validate_record(r)
        if r["source_sha256"]!=source_hash:raise ValueError("Source vehicle changed. Re-review committed add-ons.")
        t=targets.get(r["corner"])
        if t is None or r["target_group"]!=t["name"] or not np.allclose(t["hub"],r["target_pivot"],atol=1e-6):raise ValueError("Wheel target changed. Re-review add-on placement.")
        ids=t[{"wheel":"full_faces","rim":"rim_faces","tire":"rubber_faces"}[r["category"]]]
        if len(ids)!=r["face_count"] or face_hash(ids)!=r["faces_sha256"] or np.any(hidden[ids]):raise ValueError("Wheel replacement faces changed or overlap.")
        slots=np.unique(owner[ids])
        if len(slots)!=1 or not 0<=int(slots[0])<4:raise ValueError("Committed faces no longer belong to a single fitted wheel.")
        p=resolve_asset(r)
        hidden[ids]=True;out.append((r,int(slots[0]),p))
    return out,hidden

def validated_for_review(studio,records=None):
    from addon_parts_ui import wheel_targets
    records=committed(getattr(studio,"_addon_placements",[])) if records is None else committed(records)
    if not records:return []
    targets=wheel_targets(studio);source_hash=sha(studio.current);out=[]
    for r in records:
        validate_record(r)
        if r["category"]=="steering":
            if r["source_sha256"]!=source_hash:raise ValueError("Source changed.")
            existing=next((g for g in studio.review_motion_groups.values() if g.get("role")=="steering"),None)
            ids=np.empty(0,dtype=np.int64)
            if existing is not None and studio.decisions.get(existing["name"]) is True:
                idx=studio.review_original[4].index(existing["name"]);ids=np.flatnonzero(studio.face_owner==idx)
            p=resolve_asset(r);out.append((r,p,ids));continue
        if r["category"] in PANEL_KINDS:
            if r["source_sha256"]!=source_hash:raise ValueError("Source changed.")
            mount=r["mount_group"]
            roles=("bonnet",) if r["category"]=="bonnet" else ("boot","hatch")
            if r["category"]=="custom":
                selected=custom_mount_target(studio,mount)
                if selected["role"]!=r.get("mount_role","body") or selected.get("corner")!=r.get("mount_corner"):raise ValueError("Custom mount has changed; review it again.")
            elif mount!="body" and (studio.review_motion_groups.get(mount,{}).get("role") not in roles or studio.decisions.get(mount) is not True):raise ValueError("Add-on mount is no longer confirmed.")
            p=resolve_asset(r);out.append((r,p,np.empty(0,dtype=np.int64)));continue
        t=targets.get(r["corner"])
        if t is None or r["source_sha256"]!=source_hash or r["target_group"]!=t["name"]:raise ValueError("Wheel target changed.")
        ids=t[{"wheel":"full_faces","rim":"rim_faces","tire":"rubber_faces"}[r["category"]]]
        if len(ids)!=r["face_count"] or face_hash(ids)!=r["faces_sha256"]:raise ValueError("Wheel faces changed.")
        p=resolve_asset(r);out.append((r,p,ids))
    return out

def append_materials(doc,blob,source,raw):
    """Copy independent GLB materials/samplers/textures/images and remap references."""
    from fit_export import append_view
    image_base=len(doc.setdefault("images",[]));sampler_base=len(doc.setdefault("samplers",[]));texture_base=len(doc.setdefault("textures",[]));mat_base=len(doc.setdefault("materials",[]))
    for im in source.get("images",[]):
        item=deepcopy(im)
        if "uri" in item or "bufferView" not in item:raise ValueError("Add-on image must be embedded.")
        view=source["bufferViews"][item["bufferView"]]
        start=view.get("byteOffset",0);item["bufferView"]=append_view(doc,blob,raw[start:start+view["byteLength"]]);doc["images"].append(item)
    doc["samplers"].extend(deepcopy(source.get("samplers",[])))
    for tx in source.get("textures",[]):
        item=deepcopy(tx)
        if "source" in item:item["source"]+=image_base
        if "sampler" in item:item["sampler"]+=sampler_base
        for ext in item.get("extensions",{}).values():
            if isinstance(ext,dict) and "source" in ext:ext["source"]+=image_base
        doc["textures"].append(item)
    def rewrite(node):
        if not isinstance(node,dict):return
        for k,v in node.items():
            if isinstance(v,dict):
                if k.endswith("Texture") and "index" in v:v["index"]+=texture_base
                rewrite(v)
    for mat in source.get("materials",[]):
        m=deepcopy(mat);rewrite(m);doc["materials"].append(m)
    for extension in source.get("extensionsUsed",[]):
        if extension not in doc.setdefault("extensionsUsed",[]):doc["extensionsUsed"].append(extension)
    for extension in source.get("extensionsRequired",[]):
        if extension not in doc.setdefault("extensionsRequired",[]):doc["extensionsRequired"].append(extension)
    return mat_base

def read_world(path):
    from glb_geometry import read_geometry_source
    from viewport import scene
    source,raw=read_geometry_source(path);frame=[];keys=[]
    parts,_=scene(source,raw,{},0,frame=frame,keys=keys)
    lo,hi=np.asarray(frame);center=(lo+hi)*.5;factor=3.1/max(float(np.max(hi-lo)),1e-8)
    return source,raw,parts,keys,center,factor

def append_fitted_parts(fit,doc,blob,pieces,totals,records,rotation,hubs,wheel_transform,groups=None,spin_rows=None):
    """Bake into existing wheel_* nodes and subtract the original fitted hubs."""
    from fit_export import attr,array,normalize
    from wheel_camber import matrix as camber_matrix
    from group_export import append_indices
    from paint_choice import rim_finish_material,rim_material_candidate,rubber_finish_material,rubber_material_candidate
    cache={};count=0;slots=("wheel_lf","wheel_rf","wheel_lr","wheel_rr")
    for r,corner,path in records:
        key=r["asset_sha256"]
        if key not in cache:
            source,raw,parts,keys,center,factor=read_world(path)
            base=append_materials(doc,blob,source,raw)
            cache[key]=(source,raw,parts,keys,center,factor,base)
        source,raw,parts,keys,center,factor,base=cache[key]
        m=np.asarray(r["matrix"],float);linear=m[:3,:3]
        spin=normalize_spin(r.get("spin"),r["category"]);spin_slot=None
        if spin is not None:
            if spin_rows is None:raise ValueError("Rotation metadata cannot be discarded.")
            from addon_parts_ui import read_asset
            pivot,axis=spin_geometry(m,read_asset(path,r["category"]).points,spin)
            if isinstance(corner,int):
                sample=np.vstack([pivot,pivot+axis])*rotation
                points,_,_=wheel_transform(sample,np.tile(axis,(2,1)),corner,measure_radius=False)
                pivot=points[0];axis=points[1]-points[0];parent=slots[corner]
            else:
                pivot=pivot*rotation*fit.scale.value()+fit.get_values(fit.offset)
                axis=axis*rotation;parent=corner
            axis=axis/np.linalg.norm(axis)
            spin_slot="spin_"+str(len(spin_rows))
            spin_rows[spin_slot]={**spin,"pivot":pivot.tolist(),"fitted_axis":axis.tolist(),"parent_node":parent}
        for (mesh,mat,v,n,ix),(node,pi),(_,source_matrix) in zip(parts,keys,parts.source):
            orig=source["meshes"][source["nodes"][node]["mesh"]]["primitives"][pi]
            if orig.get("targets") or orig.get("extensions"):raise ValueError("Add-on requires static uncompressed triangle geometry.")
            used,remap=np.unique(ix,return_inverse=True)
            world=(v[used]/factor+center)@linear.T+m[:3,3]
            norm=normalize(n[used]@np.linalg.inv(linear))*rotation
            if isinstance(corner,int):
                positions,normals,wfactor=wheel_transform(world*rotation,norm,corner,measure_radius=False) if r["category"]=="custom" else wheel_transform(world*rotation,norm,corner);positions-=hubs[corner]
                output_slot=slots[corner]
                if spin_slot is not None:positions+=hubs[corner]
            else:
                positions=world*rotation*fit.scale.value()+fit.get_values(fit.offset);normals=norm;wfactor=np.ones(3)
                output_slot=corner
            if spin_slot is not None:output_slot=spin_slot
            attrs={"POSITION":attr(doc,blob,positions.astype("<f4"),"VEC3"),"NORMAL":attr(doc,blob,normals.astype("<f4"),"VEC3")}
            for semantic,index in orig["attributes"].items():
                if semantic in ("POSITION","NORMAL") or semantic.startswith(("JOINTS_","WEIGHTS_")):continue
                old=source["accessors"][index];data=array(source,raw,index)[used].copy()
                if semantic=="TANGENT":
                    tang=normalize((data[:,:3]@source_matrix.T@linear.T)*rotation*wfactor)
                    if isinstance(corner,int):tang=tang@camber_matrix(fit,corner).T
                    data[:,:3]=tang;data[:,3]*=np.sign(np.linalg.det(source_matrix)*np.linalg.det(linear))
                attrs[semantic]=attr(doc,blob,data,old["type"],old["componentType"],old.get("normalized",False))
            primitive={"attributes":attrs,"indices":append_indices(doc,blob,remap.astype("u4")),"mode":4}
            if mat>=0:
                slot=base+mat;surface=doc["materials"][slot]
                if rubber_material_candidate(surface):
                    slot=len(doc["materials"]);doc["materials"].append(rubber_finish_material(surface))
                elif rim_material_candidate(surface) and getattr(fit,"rim_finish","Original")!="Original":
                    slot=len(doc["materials"]);doc["materials"].append(rim_finish_material(surface,fit.rim_finish))
                primitive["material"]=slot
            else:
                slot=len(doc["materials"]);doc["materials"].append({"name":"SAV addon neutral","pbrMetallicRoughness":{"baseColorFactor":[.55,.55,.55,1.],"metallicFactor":0.,"roughnessFactor":.65}})
                primitive["material"]=slot
            pieces[output_slot].append(primitive);count+=len(ix)//3;totals[output_slot]+=len(ix)//3
    return count


def validated_panels(fit,groups):
    records=[r for r in committed(getattr(fit.studio,"_addon_placements",[])) if r["category"] in PANEL_KINDS]
    out=[]
    for r in records:
        validate_record(r)
        if r["source_sha256"]!=sha(fit.source):raise ValueError("Original source changed since add-on placement.")
        mount=r["mount_group"]
        if r["category"]=="custom":
            selected=custom_mount_target(fit.studio,mount)
            if selected["role"]!=r.get("mount_role","body") or selected.get("corner")!=r.get("mount_corner"):raise ValueError("Custom mount changed; review it again.")
            if selected["role"]=="wheel":
                from addon_parts_ui import wheel_targets
                t=wheel_targets(fit.studio)[selected["corner"]]
                owner=np.concatenate(fit.wheel_face_masks);slots=np.unique(owner[t["full_faces"]])
                if len(slots)!=1 or not 0<=int(slots[0])<4 or fit.source_wheels is None:raise ValueError("Custom wheel mount has no exact fitted slot.")
                slot=int(slots[0])
            elif selected["role"]=="body":slot="body"
            else:
                found=next(((i,g) for i,g in enumerate(groups) if g["name"]==mount and g["role"]==selected["role"]),None)
                if found is None:raise ValueError("Custom moving mount was not retained in fitted review geometry.")
                i,g=found;slot="reviewed_"+str(i)+"_"+re.sub(r"[^a-z0-9]+","_",g["name"].lower()).strip("_")
        elif mount=="body":slot="body"
        else:
            roles=("bonnet",) if r["category"]=="bonnet" else ("boot","hatch")
            found=next(((i,g) for i,g in enumerate(groups) if g["name"]==mount and g["role"] in roles),None)
            if found is None or fit.studio.decisions.get(mount) is not True:raise ValueError("Committed add-on's moving panel is no longer confirmed.")
            i,g=found;slot="reviewed_"+str(i)+"_"+re.sub(r"[^a-z0-9]+","_",g["name"].lower()).strip("_")
        out.append((r,slot,resolve_asset(r)))
    return out

def review_semantic_slot(studio,category,*,target_group=None,mount_group=None):
    """Resolve display-only ownership, never invent a moving target."""
    names=studio.review_original[4]
    groups=getattr(studio,"review_motion_groups",{})
    if category in KINDS:
        return names.index(target_group)+1 if target_group in names and groups.get(target_group,{}).get("role")=="wheel" else 0
    if category=="steering":
        group=next((n for n in names if groups.get(n,{}).get("role")=="steering" and studio.decisions.get(n) is True),None)
        return names.index(group)+1 if group in names else getattr(studio,"addon_role_mat",{}).get("steering",0)
    if mount_group in names and studio.decisions.get(mount_group) is True and groups.get(mount_group,{}).get("role") in ("body","door","wheel","bonnet","boot","hatch","steering","sliding-window candidate"):
        return names.index(mount_group)+1
    return 0

def review_preview(studio,parts,maps,records=None):
    """Display-only committed assembly for the Hub, without altering owner maps."""
    records=validated_for_review(studio,records)
    if not records:return parts,maps
    from viewport import Parts
    combined=Parts();out_maps=[]
    hide=np.unique(np.concatenate([ids for _,_,ids in records]))
    for part,ids in zip(parts,maps):
        mid,mat,v,n,ix=part
        keep=~np.isin(ids,hide)
        if keep.any():combined.append((mid,mat,v,n,ix.reshape(-1,3)[keep].ravel()));out_maps.append(ids[keep])
    cache={};center=np.asarray(studio.review_model_center);factor=float(studio.review_model_scale)
    names=studio.review_original[4];mesh_id=2_100_000
    for r,p,ids in records:
        key=r["asset_sha256"]
        if key not in cache:
            _,_,geometry,_,origin,scale=read_world(p);cache[key]=(geometry,origin,scale)
        geometry,origin,scale=cache[key];m=np.asarray(r["matrix"],float)
        material=review_semantic_slot(studio,r["category"],target_group=r.get("target_group"),mount_group=r.get("mount_group"))
        for _,_,v,n,ix in geometry:
            vertices=(((v/scale+origin)@m[:3,:3].T+m[:3,3])-center)*factor
            normals=n@np.linalg.inv(m[:3,:3]);normals/=np.maximum(np.linalg.norm(normals,axis=1,keepdims=True),1e-12)
            combined.append((mesh_id,material,vertices.astype("f"),normals.astype("f"),ix));mesh_id+=1
            out_maps.append(np.empty(0,dtype=np.int64))
    return combined,out_maps

def preview_key(fit):
    import json
    rows=portable_records(getattr(fit.studio,"_addon_placements",[]))
    return json.dumps(rows,sort_keys=True,separators=(",",":")) if rows else ""

def preview_fit_data(fit):
    """Cache verified add-on sources and original hide masks across Fit edits."""
    key=(preview_key(fit),fit.import_yaw,id(fit.wheel_face_masks),float(fit.scale.value()),tuple(fit.get_values(fit.offset)),str(fit.donor.currentData().get("id",""))) if any(r.get("category")=="steering" for r in getattr(fit.studio,"_addon_placements",[])) else (preview_key(fit),fit.import_yaw,id(fit.wheel_face_masks))
    cached=getattr(fit,"_addon_preview_cache",None)
    if cached is not None and cached[0]==key:return cached[1]
    wheels,hidden=validated_for_fit(fit)
    panels=validated_panels(fit,list(fit.studio.review_motion_groups.values())) if key[0] else []
    steering,steering_hide,_=validated_steering(fit,list(fit.studio.review_motion_groups.values())) if key[0] else ([],np.empty(0,dtype=np.int64),None)
    hidden[steering_hide]=True
    records=wheels+panels+steering;assets={}
    old_assets=getattr(fit,"_addon_geometry_cache",{})
    for r,corner,path in records:
        digest=r["asset_sha256"]
        if digest not in assets:assets[digest]=old_assets[digest] if digest in old_assets else read_world(path)
    fit._addon_geometry_cache=assets
    masks=np.split(hidden,np.cumsum([len(p[-1])//3 for p in fit.source_parts])[:-1])
    replaced_tires={corner for r,corner,_ in wheels if r["category"] in ("wheel","tire")}
    out=(masks,records,assets,replaced_tires);fit._addon_preview_cache=(key,out)
    return out

def append_preview(fit,parts,records,assets,offset,scale,widths,heights,tracks,longitudinal,wheel_scales,*,doc=None,blob=None):
    """Use the same placement and Fit transformations as export; real Paint materials."""
    from fit_export import attr,array
    from wheel_camber import tilt,matrix as camber_matrix
    yaw=np.array([-1.,1.,-1.]) if fit.import_yaw==180 else np.ones(3)
    matrices={};slots={};contacts=[];mesh_id=2_200_000
    for r,corner,path in records:
        digest=r["asset_sha256"];source,raw,geometry,keys,origin,normalization=assets[digest]
        m=np.asarray(r["matrix"],float);linear=m[:3,:3];wheel=isinstance(corner,int)
        factor=np.array([wheel_scales[corner]*widths[corner],wheel_scales[corner],wheel_scales[corner]]) if wheel else np.ones(3)
        if doc is not None and digest not in slots:slots[digest]=append_materials(doc,blob,source,raw)
        for j,((_,mat,v,n,ix),(attrs,source_matrix)) in enumerate(zip(geometry,geometry.source)):
            world=((v/normalization+origin)@linear.T+m[:3,3])*yaw
            pos=(world*scale+offset-fit.center)*fit.factor
            norm=(n@np.linalg.inv(linear))*yaw/factor;norm/=np.maximum(np.linalg.norm(norm,axis=1,keepdims=True),1e-12)
            if wheel:
                hub=(fit.source_wheels[corner]*scale+offset-fit.center)*fit.factor
                pos=hub+(pos-hub)*factor;pos,norm=tilt(fit,corner,pos,norm,hub);pos+=np.array([tracks[corner],heights[corner],longitudinal[corner]])*fit.factor
                if r["category"]!="custom":contacts.append(float(pos[ix,1].min()))
            if doc is not None:
                slot=slots[digest]+mat if mat>=0 else -1
                key=(digest,j)
                if key not in matrices:
                    remapped={}
                    for semantic,idx in attrs.items():
                        if semantic=="TANGENT" or semantic.startswith("TEXCOORD_") or semantic=="COLOR_0":
                            source_attr=source["accessors"][idx]
                            remapped[semantic]=attr(doc,blob,array(source,raw,idx),source_attr["type"],source_attr["componentType"],source_attr.get("normalized",False))
                    matrices[key]=remapped
                parts.source.append((matrices[key],(camber_matrix(fit,corner) if wheel else np.eye(3))@np.diag(factor)@np.diag(yaw)@linear@source_matrix))
            else:slot=0
            parts.append((mesh_id+100_000 if r["category"]=="steering" else mesh_id,slot,pos.astype("f"),norm.astype("f"),ix));mesh_id+=1
    return contacts

def source_to_fit(fit):
    matrix=np.eye(4);yaw=np.array([-1.,1.,-1.]) if fit.import_yaw==180 else np.ones(3)
    matrix[:3,:3]=np.diag(yaw*fit.scale.value());matrix[:3,3]=fit.get_values(fit.offset)
    return matrix

def steering_solution(fit,points):
    """Measure stock rim pose from donor skin weights, not a guessed centre."""
    from donor_fit import prepare_donor,donor_grip
    from studio import DonorFit
    from addon_placement import suggest_steering,_rim
    entry=fit.donor.currentData()
    if not entry or not entry.get("path"):return {"status":"deferred","reason":"Select a verified donor first.","matrix":None}
    path=Path(entry["path"])
    cache=getattr(fit,"_addon_donor_measurement",None)
    key=(str(path),path.stat().st_size,path.stat().st_mtime_ns)
    if cache is None or cache[0]!=key:
        doc,raw,_,keys,_,_=read_world(path)
        donor=prepare_donor(entry,DonorFit.world_parts);fit._addon_donor_measurement=(key,donor,doc,raw,keys)
        fit._addon_steering_solutions={}
    else:_,donor,doc,raw,keys=cache
    # Rim geometry and donor world pose do not change while Fit sliders move.
    # Cache the actual matching result, recompute only inverse source fit.
    point_key=(len(points),hashlib.sha256(np.ascontiguousarray(points,dtype="<f4").tobytes()).hexdigest())
    solutions=getattr(fit,"_addon_steering_solutions",{})
    if point_key in solutions:
        cached=solutions[point_key]
        return {**cached,"matrix":(np.linalg.inv(source_to_fit(fit))@cached["fitted_matrix"]).tolist()}
    result=suggest_steering(points,doc,raw,donor["parts"],keys)
    if result.get("status")!="suggested":return result
    _,_,masks=donor_grip(doc,raw,donor["parts"],keys)
    selected=[v[ix.reshape(-1,3)[mask]].reshape(-1,3) for (_,_,v,n,ix),mask in zip(donor["parts"],masks) if np.any(mask)]
    rim=_rim(np.concatenate(selected),False) if selected else None
    if rim is None:return {"status":"manual","reason":"Donor rim axis could not be verified.","matrix":None}
    fitted=np.asarray(result["matrix"],float);source=np.linalg.inv(source_to_fit(fit))@fitted
    output={**result,"matrix":source.tolist(),"fitted_matrix":fitted,"pivot":list(donor["anchors"]["steeringwheel"]),"axis":rim[1][:,2].tolist(),"donor":entry["id"]}
    solutions[point_key]=output;fit._addon_steering_solutions=solutions
    return output

def validated_steering(fit,groups):
    records=[r for r in committed(getattr(fit.studio,"_addon_placements",[])) if r["category"]=="steering"]
    if not records:return [],np.empty(0,dtype=np.int64),None
    if len(records)!=1:raise ValueError("Choose one steering wheel add-on.")
    r=records[0];validate_record(r)
    if r["source_sha256"]!=sha(fit.source):raise ValueError("Original source changed since steering placement.")
    path=resolve_asset(r)
    from addon_parts_ui import read_asset
    cache=getattr(fit,"_steering_addon_asset",None)
    if cache is None or cache[0]!=r["asset_sha256"]:
        asset=read_asset(path,"steering");fit._steering_addon_asset=(r["asset_sha256"],asset)
    else:asset=cache[1]
    result=steering_solution(fit,asset.points)
    if result.get("status")!="suggested":raise ValueError(result.get("reason","Donor steering rim is not verified."))
    fitted=np.asarray(r["donor_delta"],float)@result["fitted_matrix"]
    out=deepcopy(r);out["matrix"]=(np.linalg.inv(source_to_fit(fit))@fitted).tolist()
    existing=next(((i,g) for i,g in enumerate(groups) if g["role"]=="steering"),None)
    hidden=np.empty(0,dtype=np.int64)
    if existing is not None:
        i,g=existing
        if fit.studio.decisions.get(g["name"]) is not True:raise ValueError("Review the original steering group before replacing it.")
        names=fit.studio.review_original[4]
        if g["name"] not in names:raise ValueError("Original steering group changed.")
        hidden=np.flatnonzero(fit.studio.face_owner==names.index(g["name"]))
        if not len(hidden):raise ValueError("Original steering faces unavailable.")
        slot="reviewed_"+str(i)+"_"+re.sub(r"[^a-z0-9]+","_",g["name"].lower()).strip("_")
    else:slot="reviewed_999_steering_wheel_add_on"
    proof={"donor":result["donor"],"pivot":result["pivot"],"axis":result["axis"],"source_node":slot}
    return [(out,slot,path)],hidden,proof
