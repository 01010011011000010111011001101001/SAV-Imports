"""Portable, user-selected local resource locations. No game assets are shipped."""
from pathlib import Path
import json, os, struct, threading, hashlib
from portable_runtime import resource_root, data_root

FIELDS={
    "game_folder":("Normal game folder","Your authorized matching local GTA 1.0.2.1 installation; only read for setup.","dir",""),
    "donor_models":("Stock donor GLB folder","Folder of your legally obtained, extracted stock vehicle GLBs (GTA build 1.0.2.1).","dir",""),
    "phoenix_reference":("Phoenix encoding references","Folder containing locally extracted phoenix.zft, phoenix_hi.zft and phoenix_mid.zft.","dir",""),
    "carrier":("Standalone ZDR carrier","A compatible locally obtained standalone RSC8 0x1fb1 drawable.","file","Native drawable (*.zdr)"),
    "stock_meta":("Stock archetype data","Your locally extracted am_electronics raw resource or .ztyp.","file","Archetype data (*);;ZTYPE (*.ztyp)"),
    "meta_tools":("Metadata tools","Local folder containing compatible map_types.py and rhash.py tools.","dir",""),
    "catalogue_template":("Alternative catalogue (optional)","Optional compatible local ZTYPE template; normally use stock archetype data.","file","Archetype (*.ztyp)"),
    "vise_zip":("VISE runtime bundle","Optional local VISE runtime ZIP. A pinned compatible repair version may be bundled.","file","ZIP archive (*.zip)"),
    "forge":("Vehicle Forge tools","Bundled open-source compiler where available; otherwise select compatible local tools.","dir",""),
}
SETTINGS=data_root()/"state"/"local-resources.json"
_SETTINGS_LOCK=threading.Lock()
_DONOR_INDEX_LOCK=threading.Lock()
_DONOR_INDEX={}

def _read():
    try:
        payload=json.loads(SETTINGS.read_text(encoding="utf8"))
        return payload.get("paths",{}) if payload.get("schema")==1 else {}
    except (OSError,ValueError,AttributeError):return {}

def _pinned_resource(path,digest):
    try:
        path=Path(path).resolve(strict=True)
        if not path.is_file() or not path.is_relative_to(resource_root()):return None
        with path.open('rb') as f:
            return path if hashlib.file_digest(f,'sha256').hexdigest()==digest else None
    except (OSError,ValueError):return None

def _forge_compiler_ready(p):
    p=Path(p)
    return (p/'compiler'/'reference_fragment.py').is_file() and (p/'studio'/'viewport.py').is_file()

def _forge_encoder_ready(p):
    for base in (resource_root()/'vendor'/'vehicle-forge',Path(p)):
        try:
            base=base.resolve(strict=True)
            exe=(base/'tools'/'vehicle-texture-dictionary.exe').resolve(strict=True)
            if exe.is_relative_to(base) and exe.is_file():return True
        except (OSError,ValueError):pass
    return False

def get_path(key):
    if key not in FIELDS:raise KeyError(key)
    value=_read().get(key)
    if isinstance(value,str) and value:
        p=Path(value)
        if p.is_absolute() and p.exists() and (key!="forge" or (_forge_compiler_ready(p) and _forge_encoder_ready(p))):return p
    if key=="forge":
        p=resource_root()/"vendor"/"vehicle-forge"
        if _forge_compiler_ready(p) and _forge_encoder_ready(p):return p
    if key=="meta_tools":
        p=resource_root()/"vendor"/"meta-tools"
        if (_pinned_resource(p/'map_types.py','3996bd5fdad1212fde100c4e67aa2e638d89cbf0d2a4a61b8b6c5cfd48a8037c') and
            _pinned_resource(p/'rhash.py','794dbbe88302ad779edd73cbaf3873dddcd08c4d9da881b540a32c8d64a131ec')):return p
    if key=='stock_meta':
        return _pinned_resource(resource_root()/'native-resources'/'am_electronics','526138731e9a0b957205a81d0009cf285dbbeaa093d238bb3b25009bb1e38cdb')
    if key=='vise_zip':
        from sav_vise_repair import ARCHIVE_NAME,ARCHIVE_SHA256
        return _pinned_resource(resource_root()/'vise-repair'/ARCHIVE_NAME,ARCHIVE_SHA256)
    return None

def _glb_json(path):
    with path.open("rb") as stream:
        tag,v,size=struct.unpack("<4sII",stream.read(12));n,t=struct.unpack("<I4s",stream.read(8))
        if tag!=b"glTF" or v!=2 or t!=b"JSON" or n>64_000_000 or size!=path.stat().st_size:raise ValueError("Invalid GLB header")
        return json.loads(stream.read(n))

def _local_labels(folder):
    # Existing user-selected SAVLauncher exports can supply their own stock
    # catalogue. We never distribute their catalogue/paths or pretend to know
    # classes when the local producer did not provide them.
    candidates=(folder/"donor-catalogue.json",folder.parent/"donor-catalogue.json",folder.parent/"catalog-sources"/"kerosene-vehicles.json")
    for path in candidates:
        if not path.is_file():continue
        try:
            data=json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(data,dict):
                return {str(r[0]).lower():(str(r[1]),str(r[2])) for r in data.get("rows",[]) if len(r)>=4 and r[3]=="Model"}
            if isinstance(data,list):
                return {str(e["id"]).lower():(str(e["name"]),str(e["class"])) for e in data}
        except (OSError,ValueError,TypeError,KeyError):continue
    try:
        rows=json.loads((resource_root()/"starter-donors.json").read_text(encoding="utf8"))
        return {str(e["id"]).lower():(str(e["name"]),str(e["class"])) for e in rows}
    except (OSError,ValueError,KeyError,TypeError):return {}

def donor_seat_count(nodes):
    """Count native occupant positions, never seat meshes, movers or belts."""
    import re
    names={str(n).lower() for n in nodes}
    return sum(bool(re.fullmatch(r"seat_(?:dside|pside)_(?:f|r[0-9]*)",n)) or n=="seat_buddy" for n in names)

def donor_matches_filter(entry,group):
    if group==-1:return True
    if group==0:return entry["doors"]==0
    if group==-3:return entry["seats"] not in (1,2,4)
    return entry["seats"]==group

def donor_entries(folder=None):
    folder=Path(folder) if folder is not None else get_path("donor_models")
    if folder is None:return []
    required={"chassis","steeringwheel","seat_dside_f","wheel_lf","wheel_rf","wheel_lr","wheel_rr"}
    try:verified=set(json.loads((resource_root()/"verified-donors.json").read_text(encoding="utf8")))
    except (OSError,ValueError):verified=set()
    try:verified=verified.intersection({str(e["id"]) for e in json.loads((resource_root()/"starter-donors.json").read_text(encoding="utf8"))})
    except (OSError,ValueError,KeyError,TypeError):pass
    labels=_local_labels(folder);out=[]
    for p in sorted(folder.glob("*.glb")):
        id=p.stem.lower()
        if not id.replace("_","").isalnum() or (verified and id not in verified):continue
        try:
            stat=p.stat();cache_key=(str(p.resolve()),stat.st_size,stat.st_mtime_ns)
            with _DONOR_INDEX_LOCK:cached=_DONOR_INDEX.get(cache_key,"missing")
            if cached=="missing":
                d=_glb_json(p);nodes={x.get("name","").lower() for x in d.get("nodes",[])}
                doors=(2 if {"door_dside_f","door_pside_f"}<=nodes else 0)+(2 if {"door_dside_r","door_pside_r"}<=nodes else 0)
                cached=(doors,donor_seat_count(nodes)) if required<=nodes and d.get("meshes") and not any(n.startswith("wheel_lm") or n.startswith("wheel_rm") for n in nodes) and (doors or verified) else None
                with _DONOR_INDEX_LOCK:
                    if len(_DONOR_INDEX)>1000:_DONOR_INDEX.clear()
                    _DONOR_INDEX[cache_key]=cached
            if cached is None:continue
            name,category=labels.get(id,(id,"Local stock / unclassified"))
            out.append({"id":id,"name":name,"class":category,"doors":cached[0],"seats":cached[1],"path":str(p.resolve())})
        except (OSError,ValueError,TypeError,struct.error,KeyError):continue
    return sorted(out,key=lambda e:(e["class"],e["doors"],e["name"].casefold()))

def detect_selected_root(root):
    """Only inspect explicitly selected root and well-known direct children."""
    root=Path(root).resolve()
    # Reuse verified resources exposed by the selected root; no executable
    # or metadata tool is run while merely looking for available inputs.
    try:
        from portable_native import discover_prepared_native
        for key,candidate in discover_prepared_native(root).items():
            if get_path(key) is None:set_path(key,candidate)
    except (ImportError,OSError,ValueError,KeyError):pass
    for candidate in (root,root/"VehicleModels",root/"SAVLauncher"/"VehicleModels",root/"donors",root/"stock-donors"):
        if candidate.is_dir() and donor_entries(candidate):
            set_path("donor_models",candidate);return candidate
    return None

def verify_game_folder(folder):
    p=Path(folder).resolve(strict=True)
    title=p/"game_scarlett_master.exe"
    if not p.is_dir() or not title.is_file() or any(not (p/n).is_file() for n in ("levels.rpf","packs.rpf","data.rpf")):
        raise ValueError("Choose the installed GTA game folder with the title and matching archives.")
    from vehicle_runtime.compatibility import TITLE
    with title.open("rb") as stream:
        if hashlib.file_digest(stream,"sha256").hexdigest()!=TITLE:raise ValueError("This is not the verified supported GTA build 1.0.2.1.")
    return p

def detect_game_folder(nearby=None):
    # Only already-known, explicitly configured local Vehicle Forge profile
    # and optional selected nearby path. Never scan entire disks for games.
    candidates=[]
    if nearby is not None:
        p=Path(nearby)
        candidates.extend((p if p.is_dir() else p.parent,))
    base=Path(os.environ.get("LOCALAPPDATA",str(Path.home()/"AppData"/"Local")))/"VehicleForge"
    try:
        profile_file=base/"GameData"/"profiles-v1.json"
        if profile_file.is_file() and profile_file.stat().st_size<=1024*1024:
            data=json.loads(profile_file.read_text(encoding="utf8"));row=data.get("profiles",{}).get(data.get("active"),{})
            if row.get("build")=="1.0.2.1":
                if row.get("directory"):candidates.append(Path(row["directory"]))
                if row.get("title"):candidates.append(Path(row["title"]).parent)
    except (OSError,ValueError,TypeError):pass
    valid=[]
    for candidate in dict.fromkeys(candidates):
        try:
            p=verify_game_folder(candidate)
            if p not in valid:valid.append(p)
        except (OSError,ValueError):continue
    return valid[0] if len(valid)==1 else None

def validate_path(key,path):
    p=Path(path).expanduser().resolve(strict=True)
    label,_,kind,_=FIELDS[key]
    if (kind=="dir" and not p.is_dir()) or (kind=="file" and not p.is_file()):raise ValueError("Select a valid "+label.lower()+".")
    if key=="game_folder":
        p=verify_game_folder(p)
    elif key=="donor_models":
        if (p/"VehicleModels").is_dir():p=p/"VehicleModels"
        if not donor_entries(p):raise ValueError("No supported four-wheel stock GLBs found. Choose the folder containing the extracted vehicle GLBs, not the game archive.")
    elif key=="forge":
        if not _forge_compiler_ready(p):raise ValueError("Select the root of a compatible Vehicle Forge checkout.")
        if not _forge_encoder_ready(p):raise ValueError("Texture encoder missing from Vehicle Forge tools. Use the complete compatible toolchain or updated SAV Imports release.")
    elif key=="phoenix_reference":
        for name in ("phoenix.zft","phoenix_hi.zft","phoenix_mid.zft"):
            f=p/name
            if not f.is_file():raise ValueError("Missing local Phoenix reference: "+name)
            with f.open("rb") as stream:header=stream.read(16)
            if len(header)!=16 or struct.unpack_from("<4sI",header)!=(b"RSC8",0x1f62):raise ValueError("Incompatible Phoenix resource: "+name)
    elif key=="carrier":
        with p.open("rb") as stream:header=stream.read(16)
        if len(header)!=16 or struct.unpack_from("<4sI",header)!=(b"RSC8",0x1fb1):raise ValueError("Expected a standalone RSC8 0x1fb1 drawable.")
    elif key=="meta_tools":
        if not all((p/n).is_file() for n in ("map_types.py","rhash.py")):raise ValueError("Missing map_types.py or rhash.py in selected metadata tools folder.")
    elif key=="vise_zip":
        import zipfile
        required={"ViceHook.dll","vise_core.dll","xinput1_4.dll","vise.ini","vise-vfs.ini","plugins/vise-luau.asi","plugins/vise-vfs.asi","profiles/1.0.2.1.json","profiles/natives.1.0.2.1.json"}
        from sav_vise_repair import _official_payload
        _official_payload(p) # accepts and verifies the official prefixed archive
    elif key in ("stock_meta","catalogue_template") and p.stat().st_size<128:raise ValueError("Archetype resource is empty or truncated.")
    return p

def require_path(key):
    p=get_path(key)
    if p is None:raise ValueError(FIELDS[key][0]+" is not configured. Open Local resources and choose your compatible local files.")
    return p

def set_path(key,path):
    value=None if path is None else str(validate_path(key,path))
    with _SETTINGS_LOCK:
        paths=_read()
        if value is None:paths.pop(key,None)
        else:paths[key]=value
        SETTINGS.parent.mkdir(parents=True,exist_ok=True);tmp=SETTINGS.with_suffix(".tmp")
        tmp.write_text(json.dumps({"schema":1,"paths":paths},indent=2),encoding="utf8");os.replace(tmp,SETTINGS)
    return get_path(key)

def resource_status():
    result={}
    for key in FIELDS:
        path=get_path(key);result[key]={"path":str(path) if path else None,"present":bool(path) or key=='carrier'}
        if key=='carrier' and path is None:result[key]['automatic']='built-in verified drawable header' 
    return result
