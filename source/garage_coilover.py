"""Authentic NVIDIA SimReady coilovers placed directly on the showroom floor.

Asset derived from the NVIDIA CC BY 4.0 authored suspension_shock_absorber_b01
visual mesh; every source triangle and material assignment is preserved.
The static 3D props require no USD parser, no runtime downloads, no game files,
and no rack or fixture. See assets/coilover/ATTRIBUTION.txt and source-license.json.
"""
from pathlib import Path
from functools import lru_cache
from math import sin,cos,radians
import hashlib,json,sys
import numpy as np

ROOT=Path(__file__).resolve().parent
ASSET_DIR=ROOT/"assets"/"coilover"
ASSET=ASSET_DIR/"nvidia-coilover-preview.glb"
GROUP="coilovers"
SOURCE="https://huggingface.co/datasets/nvidia/simready-assets/tree/main/suspension_shock_absorber_b01"
DEFAULT_LENGTH=.65

def _yaw(yaw):
    a=radians(yaw);s,c=sin(a),cos(a)
    return np.array([[c,0,s],[0,1,0],[-s,0,c]],dtype=float)
def _roll(roll):
    a=radians(roll);s,c=sin(a),cos(a)
    return np.array([[c,-s,0],[s,c,0],[0,0,1]],dtype=float)

@lru_cache(maxsize=1)
def _source():
    from sav_imports import FORGE
    for sub in ("compiler","studio"):
        directory=str(FORGE/sub)
        if directory not in sys.path:sys.path.insert(0,directory)
    from glb_geometry import read_geometry_source
    from viewport import scene
    proof=json.loads((ASSET_DIR/"source-license.json").read_text(encoding="utf-8"))
    digest=hashlib.sha256(ASSET.read_bytes()).hexdigest()
    if digest!=proof["glb_sha256"] or proof["license_id"]!="CC-BY-4.0":
        raise ValueError("Authentic NVIDIA coilover asset checksum/license mismatch")
    source,blob=read_geometry_source(ASSET)
    # Preserve explicit attribution in every merged material, so the showroom's
    # resource manifest carries license and modification detail along with the mesh.
    credit=(f"{proof['name']} by {proof['creator']}; source: {proof['source']}; "
            f"licensed under {proof['license_id']}: {proof['license']}; "
            f"modifications: {proof['modifications']}")
    for material in source.get("materials",[]):
        material.setdefault("extras",{})["attribution"]=credit
    frame=[];parts,extent=scene(source,blob,{},0,frame=frame)
    low,high=np.asarray(frame,dtype=float)
    center=(low+high)*.5
    inv=float(np.max(extent))/3.1
    geometry=[]
    for (mesh,mat,v,n,ix),(attrs,matx) in zip(parts,parts.source):
        # Undo only the viewport's generic normalization; the converted
        # mesh geometry and exact authored material/UV data stay unchanged.
        p=np.asarray(v,dtype=np.float64)*inv+center
        geometry.append((mat,p,np.asarray(n,dtype=float),np.asarray(ix,dtype="u4"),attrs,np.asarray(matx,dtype=float)))
    triangles=sum(len(g[3])//3 for g in geometry)
    if triangles!=proof["triangle_count"] or triangles!=172320:
        raise ValueError("Coilover visual topology count mismatch")
    return source,blob,geometry,low,high,proof

def append_coilovers(doc,blob,parts,cx,cz,floor,placements=None,audit=None):
    """Place two genuine textured coilovers on the garage floor, no stand.

    Default footprint near the original back-wall strut display:
      x=cx+2.58, cx+2.86, z=cz+2.85
    The parts lie on their sides along Z, with small differing yaw/roll
    angles and the physical bottom aligned to floor+0.0008 (z-fighting guard).
    Each source coilover is uniformly sized to 0.65 preview metres.
    Returns (blob, {GROUP: mesh_id_set}); audit optionally gets fit bounds.
    """
    from garage_installed import _merge_payload
    if len(doc.get("buffers",[]))!=1 or not hasattr(parts,"source") or len(parts)!=len(parts.source):
        raise ValueError("Expected showroom preview buffer/part alignment")
    source,source_blob,geometry,low,high,proof=_source()
    if placements is None:
        placements=[{"x":cx+2.58,"z":cz+2.85,"yaw":-5.5,"roll":13.0},
                    {"x":cx+2.86,"z":cz+2.85,"yaw":7.0,"roll":-22.0}]
    placements=list(placements)
    binary=bytearray(blob)
    if doc["buffers"][0].get("byteLength")!=len(binary):
        raise ValueError("Showroom coilover append buffer mismatch")
    aligned=(len(binary)+3)&~3
    pending,offsets,counts=_merge_payload(doc,source,aligned,len(source_blob))
    source_length=float(high[2]-low[2])
    if source_length<=0 or source_length<max(high[0]-low[0],high[1]-low[1]):
        raise ValueError("Authentic coilover long-axis alignment invalid")
    objects=[];uv_sources=[];ids=set();bounds=[]
    nextid=max(290001,max((int(p[0]) for p in parts),default=290000)+1)
    for i,location in enumerate(placements):
        x=float(location["x"]);z=float(location["z"])
        requested=float(location.get("length",DEFAULT_LENGTH))
        if not np.isfinite([x,z,floor,requested]).all() or not .1<=requested<=1.2:
            raise ValueError("Invalid physical coilover placement")
        scale=requested/source_length
        rot=_yaw(float(location.get("yaw",0.)))@_roll(float(location.get("roll",0.)))
        projected=[p@rot.T*scale for _,p,_,_,_,_ in geometry]
        lo=np.min([p.min(0) for p in projected],axis=0)
        hi=np.max([p.max(0) for p in projected],axis=0)
        delta=np.array([x,float(floor)+.0008,z])-np.array([(lo[0]+hi[0])*.5,lo[1],(lo[2]+hi[2])*.5])
        mid=nextid+i;ids.add(mid)
        for (mat,p,n,ix,attrs,matx),xyz in zip(geometry,projected):
            pos=(xyz+delta).astype("<f4");nor=(n@rot.T).astype("<f4")
            # The source is the already-fitted visual asset. Every authored
            # attribute points to the relocated immutable embedded buffer.
            assert 0<=mat<counts["materials"]
            slot=mat+offsets["materials"]
            remapped={k:v+offsets["accessors"] for k,v in attrs.items()}
            assert all(0<=v<counts["accessors"]+offsets["accessors"] for v in remapped.values())
            objects.append((mid,slot,pos,nor,ix))
            uv_sources.append((remapped,rot@matx))
        bounds.append((lo+delta,hi+delta))
    # Stage resources once; both coilovers share the exact same texture
    # slots and source buffers, so no duplicate PBR image memory.
    binary.extend(b"\0"*(aligned-len(binary)));binary.extend(source_blob)
    for key,values in pending.items():doc.setdefault(key,[]).extend(values)
    ext=doc.setdefault("extensionsUsed",[])
    for name in source.get("extensionsUsed",[]):
        if name not in ext:ext.append(name)
    parts.extend(objects);parts.source.extend(uv_sources)
    doc["buffers"][0]["byteLength"]=len(binary)
    if audit is not None:
        audit.append({"name":GROUP,"owner":"preview","asset":SOURCE,"license":"CC-BY-4.0",
                      "source_sha256":proof["glb_sha256"],"triangles":proof["triangle_count"]*len(placements),
                      "placements":[{"min":a.tolist(),"max":b.tolist()} for a,b in bounds],
                      "contact_gap_m":.0008,"scale_m":DEFAULT_LENGTH})
    return bytes(binary),{GROUP:ids}


