"""Reference-matched room PBR maps, actual CC0 photographed Poly Haven textures.

Independent Paint asset library; source JPEGs and developer provenance remain
in assets/polyhaven. No runtime downloads or game dependencies.

room_maps(key) returns a dict with:
  diffuse, normal, arm -- encoded image bytes (diffuse sRGB; GL tangent-space
      normal and AO/Roughness/Metallic are linear RGB).
  mime_types -- dict identifying image MIME types for glTF bufferViews.
  base_color_factor -- LINEAR RGBA multiplier for glTF. Do not gamma-convert.
  roughness_factor, metallic_factor -- glTF scalars to multiply ARM G/B.
  normal_scale -- tangent-space detail amplitude.
  tile_meters -- (U,V) world metre extent for one texture repeat.
  asset, source -- identifiers and original download page.
Return None for unsupported materials.

Use repeat wrapping, linear mipmapped filtering, and physically scaled UVs.
room_uv(positions,normals,key,origin) provides a contiguous axis-planar mapping
using the measured source tile sizes. Pass the floor/room centre as origin to
keep the pattern attached to room geometry when its global center changes.
The car and separate workshop equipment do not use these room materials.
"""
from functools import lru_cache
from pathlib import Path
import hashlib,json,io
from PIL import Image
import numpy as np

SOURCE=Path(__file__).resolve().parent/"assets"/"polyhaven"

# Shader factors are linear. The wall photo is warm and bright; the darker,
# cool industrial coating retains its tiny detail without orange concrete.
# Concrete floor keeps the source photographed diffusion and normal detail.
# Only the lower walking floor ARM roughness is remapped to a satin finish.
# Steel is painted dielectric, hence texture ARM blue channel remains low.
# Silver/unpainted fasteners should keep their own MATS metal shader.
_SETTINGS={
    "wall":("concrete_wall_009",(1.805,1.805),[.27,.31,.39,1.],.90,1.,.50,False),
    # Calibrate all 3 genuine source photos to the same measured linear
    # slate mean (.096, .099, .102), avoiding a checkerboard of color tiles.
    "wall_worn":("concrete_wall_004",(2.,2.),[.529,.578,.811,1.],.90,1.,.40,False),
    "wall_pitted":("concrete_wall_008",(2.7,2.7),[.362,.417,.634,1.],.90,1.,.36,False),
    "wall_scuffed":("scuffed_cement",(1.6,1.6),[.642,.659,.682,1.],.90,1.,.32,True),
    "floor_slab":("concrete_floor_worn_001",(3.,3.),[.76,.82,.91,1.],1.,0.,.66,False),
    "steel":("blue_metal_plate",(2.5,2.5),[1.,1.,1.,1.],1.,1.,.38,True),
    # Carbon-pigmented frame portions are a darker version of the painted
    # sheet. Corrugation and fasteners themselves are real separate geometry.
    "blacksteel":("blue_metal_plate",(2.5,2.5),[.42,.48,.53,1.],1.,1.,.28,True),
}
WALL_MATERIALS=("wall","wall_worn","wall_pitted","wall_scuffed")
PRESERVE_UV_MATERIALS=WALL_MATERIALS+("warehouse_wall",)
ALIASES={"concrete":"floor_slab","roof":"blacksteel"}

@lru_cache(maxsize=1)
def _provenance():
    return json.loads((SOURCE/"garage-room-provenance.json").read_text(encoding="utf-8"))

def _verified_bytes(record):
    path=(SOURCE/record["path"]).resolve()
    if not path.is_relative_to(SOURCE.resolve()):
        raise ValueError("Invalid room texture path: "+str(path))
    buf=path.read_bytes()
    if hashlib.sha256(buf).hexdigest()!=record["sha256"]:
        raise ValueError("Room texture checksum mismatch: "+path.name)
    return buf

# Preview-only material response correction. Source PBR files, their exact
# diffuse/normal channels and layout stay untouched. The linear ARM roughness
# channel is remapped to satin industrial finish while retaining measured
# per-texel contrast; AO and metal channel bytes are unchanged. glTF's scalar
# factor cannot raise roughness above 1.0, so a derivative is necessary.
_SATIN={"floor_slab":(.60,.30,0.),"warehouse_wall":(.62,.30,.18),"steel":(.48,.45,.82),"blacksteel":(.59,.36,.82)}

def _satin_arm(data,key):
    low,gain,metal=_SATIN[key]
    im=Image.open(io.BytesIO(data)).convert("RGB");a=np.array(im)
    a[:,:,1]=np.clip(np.rint(low*255.+gain*a[:,:,1]),0,255).astype(np.uint8)
    out=io.BytesIO();Image.fromarray(a).save(out,format="PNG")
    return out.getvalue(),metal

def room_maps(key):
    key=ALIASES.get(key,key)
    # Cheap misses and alias spellings must not evict reusable photo maps.
    if key!="warehouse_wall" and key not in _SETTINGS:return None
    return _room_maps_cached(key)

@lru_cache(maxsize=8)
def _room_maps_cached(key):
    if key=="warehouse_wall":
        from garage_warehouse_wall import ROOT
        meta=json.loads((ROOT/"source-provenance.json").read_text(encoding="utf-8"));derived=json.loads((ROOT/"cropped-wall-provenance.json").read_text(encoding="utf-8"))
        names={"diffuse":"T_Metal_CompositePanel_White_A_alb.png","normal":"T_Metal_CompositePanel_White_A_nor.png","arm":"T_Metal_CompositePanel_White_A_orm.png"};maps={}
        for kind,name in names.items():
            rec=next(v for k,v in meta["files"].items() if Path(k).name==name);path=ROOT/"Textures"/name;buf=path.read_bytes()
            if hashlib.sha256(buf).hexdigest()!=rec["sha256"]:raise ValueError("Warehouse original map checksum mismatch: "+name)
            maps[kind]=buf
        maps["arm"],metal=_satin_arm(maps["arm"],key)
        return {**maps,"mime_types":{k:"image/png" for k in maps},"base_color_factor":[1.,1.,1.,1.],"roughness_factor":1.,"metallic_factor":metal,"normal_scale":1.,"tile_meters":(1.13,1.22),"asset":"modular_warehouse_a12_h10m_straight_a01","source":meta["source"],"license":"CC-BY-4.0","attribution":derived["attribution"]}
    if key not in _SETTINGS:return None
    asset,scale,base,rough,metal,normal_strength,derivative=_SETTINGS[key]
    meta=_provenance()["assets"][asset]
    diffuse_record=meta["derivatives"]["charcoal_diffuse"] if derivative else meta["maps"]["Diffuse"]
    arm=_verified_bytes(meta["maps"]["arm"]);arm_mime="image/jpeg"
    if key in _SATIN:arm,metal=_satin_arm(arm,key);arm_mime="image/png"
    return {
        "diffuse":_verified_bytes(diffuse_record),
        "normal":_verified_bytes(meta["maps"]["nor_gl"]),
        "arm":arm,
        "mime_types":{"diffuse":"image/png" if derivative else "image/jpeg","normal":"image/jpeg","arm":arm_mime},
        "base_color_factor":list(base),"roughness_factor":rough,
        "metallic_factor":metal,"normal_scale":normal_strength,
        "tile_meters":tuple(scale),"asset":asset,"source":meta["source"],
        "license":"CC0-1.0"
    }

def room_uv(positions,normals,key,origin=(0.,0.,0.)):
    maps=room_maps(key)
    if maps is None:raise KeyError(key)
    p=np.asarray(positions,dtype=np.float32)-np.asarray(origin,dtype=np.float32)
    n=np.asarray(normals,dtype=np.float32)
    if p.ndim!=2 or p.shape[1]!=3 or n.shape!=p.shape:
        raise ValueError("room_uv expects matching Nx3 positions and normals")
    uv=np.empty((len(p),2),dtype=np.float32)
    # Y-up floor/roof uses XZ, X-aligned wall uses ZY, Z-aligned wall uses XY.
    # For each pair, both opposite walls retain the same printed pattern
    # orientation. Tangent basis should be derived from position + UV derivatives.
    axis=np.abs(n).argmax(axis=1)
    tile_u,tile_v=maps["tile_meters"]
    for a,(u_axis,v_axis) in enumerate(((2,1),(0,2),(0,1))):
        mask=axis==a
        uv[mask,0]=p[mask,u_axis]/tile_u
        uv[mask,1]=p[mask,v_axis]/tile_v
    return uv


def wall_panel_style(side,span,row,column):
    """Stable physical panel casting variation; no frame or global-position seed.

    Mostly scuffed cement without seam lines, occasional worn concrete
    (004/008) and a few formwork cast panels (009). UV origins vary per slab so
    stains and pits don't march in lockstep down the room. Physical texel
    density differs by at most 11%; no cartoon angle randomization.
    """
    data=hashlib.blake2s(f"{side}:{span:.3f}:{row}:{column}".encode(),digest_size=8).digest()
    key="wall" if data[0]<28 else ("wall_pitted" if data[0]<76 else ("wall_worn" if data[0]<112 else "wall_scuffed"))
    offset=np.array([int.from_bytes(data[1:3],"little")/65536.,int.from_bytes(data[3:5],"little")/65536.],dtype=np.float32)
    scale=.89+.22*data[5]/255.
    return key,offset,scale

def wall_panel_uv(positions,normals,key,centre,offset,scale):
    # World orientation and exact same transform for position/normal/ARM maps;
    # a fixed crop on each slab, rather than discontinuities inside the slab.
    return room_uv(positions,normals,key,centre)*scale+offset
