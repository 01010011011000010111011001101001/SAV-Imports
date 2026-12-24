"""Poly Haven CC0 workshop assets assembled for the SAV Imports paint preview.

Each source glTF scene is evaluated in its original metre-scale coordinate
system, including node hierarchy, static rest-pose skinning and all primitive
material/UV assignments. Only preview copies of large images are limited to
1K to coexist with the vehicle and environment within the renderer's texture
budget. Original downloaded files, hashes and license manifest are untouched.
"""
from pathlib import Path
from functools import lru_cache
from collections import defaultdict
from dataclasses import dataclass
import io
import json
import copy
import math
import hashlib
import numpy as np
from PIL import Image

ASSETS=Path(__file__).resolve().parent/"assets"/"polyhaven"
GALLERY=Path(__file__).resolve().parent/"assets"/"gallery_selected"
# Explicit selected source registry; keep original asset packages in gallery
# rather than duplicating them in the Poly Haven library. Only authored,
# attributed normalized preview meshes may be loaded.
_GALLERY_PATHS={
    "ndotlight_pliers":"partner-ndotlight/pliers/simready_usd",
    "palatial_D00035":"partner-palatialsim/D00035/simready_usd",
    "palatial_D00048":"partner-palatialsim/D00048/simready_usd",

    'bit_extension_ee0663b6':"physicl-bits/bit_extension_ee0663b6",
    'bit_extension_bb34fd9f':"physicl-bits/bit_extension_bb34fd9f",
    'bit_extension_20923c3f':"physicl-bits/bit_extension_20923c3f",

    'wheelAssembly_tire_a01':"batch02-automotive/wheelAssembly_tire_a01",
    'wheelAssembly_tire_c01':"batch02-automotive/wheelAssembly_tire_c01",
    'wheelAssembly_tire_d01':"batch02-automotive/wheelAssembly_tire_d01",

    'bodyPart_spoiler_c01':"batch02-automotive/bodyPart_spoiler_c01",
    'bodyPart_tailLight_a01':"batch02-automotive/bodyPart_tailLight_a01",
    'wheelAssembly_wheel_rim_d01':"batch02-automotive/wheelAssembly_wheel_rim_d01",
    'drivetrain_axle_shaft_a01':"batch02-automotive/drivetrain_axle_shaft_a01",

    'warehouse_fireAlarm_wallSwitch_a01':'warehouse_fireAlarm_wallSwitch_a01',
    'equipment_airCompressor_b01':'equipment_airCompressor_b01',
    'equipment_machine_vise_c01':'equipment_machine_vise_c01',
    'equipment_rolling_tool_cabinet_heavyDuty_b01':'equipment_rolling_tool_cabinet_heavyDuty_b01',
    'furniture_workbench_standard_d01':'furniture_workbench_standard_d01',
    'pallet_assembly_yellow_a06':'pallet_assembly_yellow_a06',
    'rack_long_empty_a01':'rack_long_empty_a01',
    'rack_composition_l08':'rack_composition_l08',
    'serviceTool_brake_lathe_a01':'serviceTool_brake_lathe_a01',
    'testingTool_multimeter_a01':'testingTool_multimeter_a01',
    'misc_sticker_yellow_a12':'misc_sticker_yellow_a12',
    'misc_sticker_yellow_a09':'misc_sticker_yellow_a09',
    'misc_sticker_yellow_a06':'misc_sticker_yellow_a06',
    'misc_sticker_yellow_a01':'misc_sticker_yellow_a01',
    'handTool_air_ratchet_a01':'batch-02-tools/handTool_air_ratchet_a01',
    'handTool_air_ratchet_b01':'batch-02-tools/handTool_air_ratchet_b01',
    'handTool_hammer_rubberMallet_b01':'batch-02-tools/handTool_hammer_rubberMallet_b01',
    'handTool_hammer_softFace_a01':'batch-02-tools/handTool_hammer_softFace_a01',
    'handTool_hexDriver_tHandle_a01':'batch-02-tools/handTool_hexDriver_tHandle_a01',
    'handTool_hexKey_lShape_assembled_a01':'batch-02-tools/handTool_hexKey_lShape_assembled_a01',
    'handTool_pliers_combination_a01':'batch-02-tools/handTool_pliers_combination_a01',
    'handTool_pliers_groove_joint_a01':'batch-02-tools/handTool_pliers_groove_joint_a01',
    'handTool_pliers_long_nose_a01':'batch-02-tools/handTool_pliers_long_nose_a01',
    'handTool_pliers_long_nose_curved_a01':'batch-02-tools/handTool_pliers_long_nose_curved_a01',
    'handTool_torque_wrench_a01':'batch-02-tools/handTool_torque_wrench_a01',
    'handTool_torque_wrench_b01':'batch-02-tools/handTool_torque_wrench_b01',
    'handTool_wrench_3_8in_b01':'batch-02-tools/handTool_wrench_3_8in_b01',
    'handTool_wrench_5_8in_b01':'batch-02-tools/handTool_wrench_5_8in_b01',
    'handTool_wrench_7_16in_b01':'batch-02-tools/handTool_wrench_7_16in_b01',
    'handTool_wrench_dogBone_a01':'batch-02-tools/handTool_wrench_dogBone_a01',
    'handTool_wrench_pliers_a01':'batch-02-tools/handTool_wrench_pliers_a01',
    'handTool_wrench_spud_a01':'batch-02-tools/handTool_wrench_spud_a01',
    'handTool_wrench_tap_a01':'batch-02-tools/handTool_wrench_tap_a01',
    'handTool_wrench_torque_a01':'batch-02-tools/handTool_wrench_torque_a01',
    'powerTool_drill_b01':'batch-02-tools/powerTool_drill_b01',
    'powerTool_grinder_a01':'batch-02-tools/powerTool_grinder_a01',
    'powerTool_heatGun_cordless_a01':'batch-02-tools/powerTool_heatGun_cordless_a01',
    'powerTool_impact_wrench_a01':'batch-02-tools/powerTool_impact_wrench_a01',
    'bodyPart_headlight_c01':'batch02-automotive/bodyPart_headlight_c01',
    'consumable_bearing_ball_d01':'batch02-automotive/consumable_bearing_ball_d01',
    'consumable_belt_timing_a01':'batch02-automotive/consumable_belt_timing_a01',
    'drivetrain_clutch_plate_a01':'batch02-automotive/drivetrain_clutch_plate_a01',
    'engine_gasket_head_b01':'batch02-automotive/engine_gasket_head_b01',
    'engineComponent_cylinder_piston_b01':'batch02-automotive/engineComponent_cylinder_piston_b01',

    "steeringSystem_steering_wheel_f01":"steeringSystem_steering_wheel_f01",
    "brakeSystem_brakes_assembly_a01":"brakeSystem_brakes_assembly_a01",
    "drivetrain_front_axle_differential_a01":"drivetrain_front_axle_differential_a01",
    "serviceTool_sprayGun_gravityFeed_a01":"serviceTool_sprayGun_gravityFeed_a01",
    "handTruck_convertible_steel_red_a01":"handTruck_convertible_steel_red_a01",
    "equipment_airDryer_a01":"equipment_airDryer_a01",
    "equipment_utility_cart_e01":"equipment_utility_cart_e01",
    "palletJack_lowProfile_a01":"palletJack_lowProfile_a01",
    "cart_luggage_platform_a01":"cart_luggage_platform_a01",
    "pallet_assembly_transparent_a03":"pallet_assembly_transparent_a03",
    "forgecad_bench_vise":"partner-forgecad/bench_vise/simready_usd",
    "forgecad_wrench_set":"partner-forgecad/combination_wrench_set/simready_usd",
    "forgecad_bar_clamp":"partner-forgecad/bar_clamp/simready_usd",
}

_DTYPES={5120:np.dtype("i1"),5121:np.dtype("u1"),5122:np.dtype("<i2"),5123:np.dtype("<u2"),5125:np.dtype("<u4"),5126:np.dtype("<f4")}
_WIDTH={"SCALAR":1,"VEC2":2,"VEC3":3,"VEC4":4,"MAT4":16}

def _local(parent,uri):
    path=(parent/uri).resolve()
    if not path.is_relative_to(parent.resolve()) or not path.is_file():
        raise ValueError("Missing/out-of-package source resource: "+str(uri))
    return path

def _access(doc,buffers,n):
    a=doc["accessors"][n]
    bv=doc["bufferViews"][a["bufferView"]]
    dt=_DTYPES[a["componentType"]]
    width=_WIDTH[a["type"]]
    size=width*dt.itemsize
    stride=bv.get("byteStride",size)
    offset=bv.get("byteOffset",0)+a.get("byteOffset",0)
    if "sparse" in a or stride<size or a["count"]<1:
        raise ValueError("Unsupported source accessor")
    if a.get("byteOffset",0)+(a["count"]-1)*stride+size>bv["byteLength"]:
        raise ValueError("Source accessor out of bufferView")
    arr=np.ndarray((a["count"],width),dt,buffers[bv["buffer"]],offset,strides=(stride,dt.itemsize)).copy()
    if a.get("normalized",False) and dt.kind in ("i","u"):
        iv=np.iinfo(dt);arr=arr.astype(np.float32)/iv.max
        if dt.kind=="i":arr=np.maximum(arr,-1.)
    return arr

def _unit(a):
    return a/np.maximum(np.linalg.norm(a,axis=-1,keepdims=True),1e-12)

def _rot(q):
    x,y,z,w=np.asarray(q,dtype=float)
    x,y,z,w=_unit(np.array([x,y,z,w]))
    return np.array([[1-2*y*y-2*z*z,2*x*y-2*z*w,2*x*z+2*y*w],
                     [2*x*y+2*z*w,1-2*x*x-2*z*z,2*y*z-2*x*w],
                     [2*x*z-2*y*w,2*y*z+2*x*w,1-2*x*x-2*y*y]],float)

def _affine(node):
    if "matrix" in node:return np.array(node["matrix"],float).reshape(4,4).T
    m=np.eye(4)
    m[:3,:3]=_rot(node.get("rotation",[0,0,0,1]))@np.diag(node.get("scale",[1,1,1]))
    m[:3,3]=node.get("translation",[0,0,0])
    return m

def _rotation(axis,degrees):
    a=math.radians(degrees);c=math.cos(a);s=math.sin(a)
    if axis=="x":return np.array([[1.,0.,0.],[0.,c,-s],[0.,s,c]])
    if axis=="y":return np.array([[c,0.,s],[0.,1.,0.],[-s,0.,c]])
    if axis=="z":return np.array([[c,-s,0.],[s,c,0.],[0.,0.,1.]])
    raise ValueError(axis)

@dataclass
class Primitive:
    mat: int
    xyz: np.ndarray
    normal: np.ndarray
    index: np.ndarray
    attrs: dict

@dataclass
class Asset:
    name: str
    path: Path
    doc: dict
    prims: tuple

@lru_cache(maxsize=80)
def source_asset(name):
    if name=="worn_metal_tyre_rack":
        from garage_tyre_rack import rebuild
        return rebuild(source_asset("worn_metal_rack"))
    folder=ASSETS/name
    if not folder.is_dir() and name in _GALLERY_PATHS:
        folder=(GALLERY/_GALLERY_PATHS[name]).resolve()
        if not folder.is_relative_to(GALLERY.resolve()):raise ValueError("Gallery path escapes selected library")
    choices=list(folder.glob("*.gltf"))
    if len(choices)!=1:raise ValueError("Expected one verified source model: "+name)
    path=choices[0];d=json.loads(path.read_text(encoding="utf-8-sig"))
    buffers=tuple(_local(folder,b["uri"]).read_bytes() for b in d["buffers"])
    worlds={}
    active=[]
    def visit(i,parent,ancestors):
        if i in ancestors:raise ValueError("Cycle in asset scene")
        if i in worlds:raise ValueError("Multiple parents in asset scene")
        n=d["nodes"][i];m=parent@_affine(n)
        worlds[i]=m
        if "mesh" in n:active.append(i)
        for j in n.get("children",[]):visit(j,m,ancestors|{i})
    for i in d["scenes"][d.get("scene",0)]["nodes"]:visit(i,np.eye(4),set())
    out=[]
    for node_id in active:
        n=d["nodes"][node_id];m=worlds[node_id]
        skin=None
        if "skin" in n:
            skin_doc=d["skins"][n["skin"]];joints=skin_doc["joints"]
            bind=np.stack([np.eye(4)]*len(joints)) if "inverseBindMatrices" not in skin_doc else _access(d,buffers,skin_doc["inverseBindMatrices"]).reshape(-1,4,4).transpose(0,2,1)
            skin=np.stack([worlds[j]@b for j,b in zip(joints,bind)])
        for p in d["meshes"][n["mesh"]]["primitives"]:
            if p.get("mode",4)!=4:raise ValueError("Only triangle source geometry accepted")
            a=p["attributes"];v=_access(d,buffers,a["POSITION"]).astype(float)
            ix=_access(d,buffers,p["indices"]).ravel().astype(np.uint32) if "indices" in p else np.arange(len(v),dtype=np.uint32)
            if not len(ix) or len(ix)%3 or int(ix.max())>=len(v):
                raise ValueError("Invalid source triangle indices: "+name)
            normal=_access(d,buffers,a["NORMAL"]).astype(float) if "NORMAL" in a else np.zeros_like(v)
            if skin is None:
                v=v@m[:3,:3].T+m[:3,3]
                normal=normal@np.linalg.inv(m[:3,:3])
                if np.linalg.det(m[:3,:3])<0:ix=ix.reshape(-1,3)[:,[0,2,1]].reshape(-1)
            else:
                # Static source pose (before any animation). Each weighted world
                # joint matrix includes that joint's original inverse bind.
                joint=_access(d,buffers,a["JOINTS_0"]).astype(np.int64)
                weight=_access(d,buffers,a["WEIGHTS_0"]).astype(float)
                weight/=np.maximum(weight.sum(axis=1,keepdims=True),1e-12)
                if int(joint.max())>=len(skin):raise ValueError("Invalid source joint index")
                posed=np.zeros_like(v);posed_n=np.zeros_like(v)
                for col in range(joint.shape[1]):
                    for ji in np.unique(joint[:,col]):
                        good=(joint[:,col]==ji)&(weight[:,col]>0)
                        if not np.any(good):continue
                        jm=skin[ji];factor=weight[good,col,None]
                        posed[good]+=factor*(v[good]@jm[:3,:3].T+jm[:3,3])
                        posed_n[good]+=factor*(normal[good]@np.linalg.inv(jm[:3,:3]))
                v,normal=posed,posed_n
            if "NORMAL" not in a:
                face=v[ix.reshape(-1,3)]
                fn=np.cross(face[:,1]-face[:,0],face[:,2]-face[:,0])
                for col in ix.reshape(-1,3).T:np.add.at(normal,col,fn)
            # Normals are transformed with inverse transpose; original UV/color
            # streams are copied, not generated or projected.
            normal=_unit(normal)
            attrs={}
            for key,attr in a.items():
                if key.startswith(("TEXCOORD_","COLOR_")):
                    attrs[key]=_access(d,buffers,attr).astype("<f4")
                elif key=="TANGENT" and skin is None:
                    t=_access(d,buffers,attr).astype("<f4")
                    t[:,:3]=_unit(t[:,:3]@m[:3,:3].T)
                    t[:,3]*=np.sign(np.linalg.det(m[:3,:3]))
                    attrs[key]=t
            v=v.astype("<f4");normal=normal.astype("<f4")
            if not np.isfinite(v).all() or not np.isfinite(normal).all():raise ValueError("Nonfinite posed source")
            out.append(Primitive(p.get("material",-1),v,normal,ix,attrs))
    if not out:raise ValueError("No source meshes: "+name)
    return Asset(name,path,d,tuple(out))

@lru_cache(maxsize=250)
def _image(path,limit):
    data=Path(path).read_bytes()
    with Image.open(io.BytesIO(data)) as im:
        original=im.size
        if max(original)<=limit:
            return data,{"JPEG":"image/jpeg","PNG":"image/png"}[im.format],original,original
        # Texture filtering uses the original source pixels. PNG on filtered
        # preview maps avoids introducing an additional lossy JPEG pass.
        im.load();im.thumbnail((limit,limit),Image.Resampling.LANCZOS)
        out=io.BytesIO();im.save(out,format="PNG",compress_level=3)
        return out.getvalue(),"image/png",original,im.size

class _Append:
    def __init__(self,doc,blob,parts,texture_limit,*,display_quality="original"):
        self.display_quality=display_quality
        self.doc=doc;self.binary=bytearray(blob);self.parts=parts
        self.groups=defaultdict(set);self.assets={}
        self.material_slots={}
        self.texture_limit=texture_limit
        self.images={};self.samplers={};self.textures={}
        self.nextid=270001
        # Prevent collision if caller intentionally includes another preview batch.
        if parts:self.nextid=max(self.nextid,max(int(p[0]) for p in parts)+1)
        if len(parts)!=len(parts.source):raise ValueError("Preview part/attribute mismatch")

    def view(self,payload):
        self.binary.extend(b"\0"*((-len(self.binary))%4))
        off=len(self.binary);self.binary.extend(payload)
        views=self.doc.setdefault("bufferViews",[])
        i=len(views);views.append({"buffer":0,"byteOffset":off,"byteLength":len(payload)})
        return i

    def accessor(self,array):
        a=np.asarray(array,dtype="<f4");dims={1:"SCALAR",2:"VEC2",3:"VEC3",4:"VEC4"}
        if a.ndim!=2 or a.shape[1] not in dims:raise ValueError("Bad vertex stream")
        va=self.view(a.tobytes())
        attrs=self.doc.setdefault("accessors",[])
        i=len(attrs);attrs.append({"bufferView":va,"componentType":5126,"count":len(a),"type":dims[a.shape[1]]})
        return i

    def source_image(self,asset,idx):
        im=asset.doc["images"][idx];p=_local(asset.path.parent,im["uri"])
        key=str(p)
        if key not in self.images:
            data,mime,original,dims=_image(key,self.texture_limit)
            dst=self.doc.setdefault("images",[])
            slot=len(dst);dst.append({"name":asset.name+" "+p.stem,"mimeType":mime,"bufferView":self.view(data),"extras":{"source":str(p.name),"sourceSize":list(original),"previewSize":list(dims)}})
            self.images[key]=slot
        return self.images[key]

    def source_sampler(self,asset,idx):
        s=asset.doc["samplers"][idx];k=json.dumps(s,sort_keys=True)
        if k not in self.samplers:
            dst=self.doc.setdefault("samplers",[])
            self.samplers[k]=len(dst);dst.append(copy.deepcopy(s))
        return self.samplers[k]

    def source_texture(self,asset,idx):
        t=asset.doc["textures"][idx]
        source=self.source_image(asset,t["source"])
        sampler=self.source_sampler(asset,t["sampler"]) if "sampler" in t else None
        k=(source,sampler)
        if k not in self.textures:
            dst=self.doc.setdefault("textures",[])
            i=len(dst);new={"source":source}
            if sampler is not None:new["sampler"]=sampler
            dst.append(new);self.textures[k]=i
        return self.textures[k]

    def material(self,asset,idx):
        if idx<0:return -1
        key=(asset.name,idx)
        if key not in self.material_slots:
            m=copy.deepcopy(asset.doc["materials"][idx])
            provenance=asset.doc.get("asset",{}).get("extras",{})
            origin=provenance.get("origin","Poly Haven")
            m["name"]=origin+" / "+asset.name+" / "+m.get("name","material")
            m.setdefault("extras",{})["assetSource"]=provenance.get("assetSource","https://polyhaven.com/a/"+asset.name)
            m["extras"]["license"]=provenance.get("license","CC0-1.0")
            if provenance.get("attribution"):m["extras"]["attribution"]=provenance["attribution"]
            material_extensions=list(m.get("extensions",{}).values())
            for container in (m,m.get("pbrMetallicRoughness",{}),*material_extensions):
                for field,ref in container.items():
                    if field.endswith("Texture") and isinstance(ref,dict) and "index" in ref:
                        ref["index"]=self.source_texture(asset,ref["index"])
            dst=self.doc.setdefault("materials",[])
            self.material_slots[key]=len(dst);dst.append(m)
        return self.material_slots[key]

    def asset_source(self,name):
        if self.display_quality=="original":return source_asset(name)
        from garage_display_lod import display_source_asset
        return display_source_asset(name,self.display_quality)

    def prepared(self,name):
        if name not in self.assets:
            asset=self.asset_source(name);p=[]
            for prim in asset.prims:
                attrs={k:self.accessor(a) for k,a in prim.attrs.items()}
                p.append((prim,self.material(asset,prim.mat),attrs))
            self.assets[name]=(asset,p)
        return self.assets[name]

    def instance(self,name,group,position,scale=1.,rot=None,ground=None,uv_roll=0):
        asset=self.asset_source(name)
        rot=np.eye(3) if rot is None else np.asarray(rot,float)
        matrix=rot*scale
        # Entire source scene, not each primitive, is anchored by the same
        # rotated AABB. The same matrix applies to every node component.
        pos=[p.xyz@matrix.T for p in asset.prims]
        low=np.min([v.min(axis=0) for v in pos],0)
        high=np.max([v.max(axis=0) for v in pos],0)
        anchor=(low+high)*.5
        anchor[1]=low[1] if ground is None else ground*scale
        delta=np.asarray(position,float)-anchor
        # Use the approved main/annex layout to keep main positions exact,
        # but never append assets crossing the closed annex partition.
        clip_x=getattr(self,"main_clip_x",None)
        if clip_x is not None and low[0]+delta[0]<clip_x:return low+delta,high+delta
        asset,prims=self.prepared(name)
        mid=self.nextid;self.nextid+=1
        self.groups[group].add(mid)
        for (prim,slot,attrs),v in zip(prims,pos):
            xyz=(v+delta).astype("<f4")
            normal=_unit(prim.normal@rot.T).astype("<f4")
            ix=prim.index
            if np.linalg.det(rot)<0:ix=ix.reshape(-1,3)[:,[0,2,1]].reshape(-1)
            self.parts.append((mid,slot,xyz,normal,ix))
            self.parts.source.append((attrs,rot))
        return low+delta,high+delta

    def finish(self):
        self.doc["buffers"][0]["byteLength"]=len(self.binary)
        return bytes(self.binary),dict(self.groups)

def append_photoprops(doc,blob,parts,cx,cz,floor,hx,hz,texture_limit=1024,audit=None,annex=False,lift_count=4,*,main_only=False,checkpoint=None,display_quality="optimized",checkpoint_stride=12,texture_feed=None):
    """Append independent authentic workshop props with an asymmetric layout.

    One purposeful tyre rack, one green rolling diagnostic cart and a different
    worn timber/metal service bench; not cloned adjacent furniture. Each small
    prop is grounded on its real shelf/worktop or on the physical floor.
    All geometry and original Poly Haven material/UV data are retained.
    The optional audit list receives final world-space AABBs and support IDs.
    """
    if min(hx,hz)<2.8:raise ValueError("Photo prop layout requires full garage dimensions")
    app=_Append(doc,blob,parts,int(texture_limit),display_quality=display_quality)
    if main_only:app.main_clip_x=cx-hx+.038
    records=[];clearance_records=[];used_main=set();used_expansion=set();red_top_relocate=[];density_surfaces={};volume_obstacles={}
    S=.82   # vehicle normalized in host preview: preserve source model ratios
    yaw={"back":180,"front":0,"left":90,"right":-90}
    def point(side,u,d,y):
        if side=="back":return (cx+u,floor+y,cz+hz-d)
        if side=="front":return (cx+u,floor+y,cz-hz+d)
        if side=="left":return (cx-hx+d,floor+y,cz+u)
        return (cx+hx-d,floor+y,cz+u)
    def props(name,side,u,d,y=0.,factor=1.,angle=0.,tip=0.,ground=None,support="floor",spin=0.,local_rot=None):
        r=_rotation("y",yaw[side]+angle)@_rotation("x",tip)@_rotation("y",spin)
        if local_rot is not None:r=r@local_rot
        if name=="engineComponent_cylinder_piston_b01" and support=="cabinet_top_0":
            # The exact existing piston stays at its accepted worktop spot;
            # rotate 90 degrees about horizontal local X and re-seat its
            # transformed AABB on the actual cabinet top (not its old pivot).
            old=app.asset_source(name);vv=np.concatenate([q.xyz@(r*S*factor).T for q in old.prims]);ext=np.ptp(vv,axis=0);c=np.array(point(side,u,d,y));c[1]+=ext[1]*.5
            clearance_records.append({"support":support,"low":c-ext*.5,"high":c+ext*.5})
            r=r@_rotation("x",90)
        if name=="rusted_wheel_rim_02" and support=="tyre_rack_shelf_2":
            # Keep the exact selected prior rim's planned footprint as a
            # clearance reservation for surrounding parts, but render only the
            # user's genuine selected disc assembly in the same spot. Its
            # reverse face shows caliper detail, distinct from the first.
            old=app.asset_source(name);vv=np.concatenate([q.xyz@(r*S*factor).T for q in old.prims]);ext=np.ptp(vv,axis=0);c=np.array(point(side,u,d,y));c[1]+=ext[1]*.5
            clearance_records.append({"support":support,"low":c-ext*.5,"high":c+ext*.5})
            name="brakeSystem_brakes_assembly_a01";factor=.90;r=_rotation("y",yaw[side]+90.)
        bounds=app.instance(name,side,point(side,u,d,y),S*factor,r,ground=ground)
        record={"name":name,"side":side,"support":support,"low":bounds[0].tolist(),"high":bounds[1].tolist()}
        records.append(record)
        if len(records)%max(1,checkpoint_stride)==0:
            if texture_feed is not None:texture_feed(doc,app.binary)
            if checkpoint is not None:checkpoint(len(records))
        if audit is not None:audit.append(record)
        return bounds

    def fill_surface(side,rect,y,support,candidates,seed,maxheight=.46,max_items=None,repeat_across=False,cluster=False,pad=.013,register=True):
        """Place varied actual shapes on measured shelf/bench surface, no overlaps.
        Ordered candidate models are never duplicated within the same surface;
        deterministic RNG picks plausible irregular gaps and preserves paint swaps.
        """
        rng=np.random.default_rng(seed);xmin,xmax,zmin,zmax=rect
        if register:density_surfaces.setdefault(support,(side,rect,y,maxheight))
        used={r['name'] for r in records if r['support']==support}
        primary=not support.startswith("new_");added=0
        for option in candidates:
            if max_items is not None and added>=max_items:break
            name,factor,tip=option[:3];angle_bias=option[3] if len(option)>3 else 0.
            if name in used or (not repeat_across and ((primary and name in used_main) or (not primary and name in used_expansion))):continue
            try:asset=app.asset_source(name)
            except (OSError,ValueError):continue
            angle=float(rng.uniform(-23,23))+angle_bias
            if len(option)>4:angle=float(option[4])
            rot=_rotation('y',yaw[side]+angle)@_rotation('x',tip)
            xyz=np.concatenate([p.xyz@(rot*S*factor).T for p in asset.prims]);ext=np.ptp(xyz,axis=0);hx0,hz0=ext[0]*.5,ext[2]*.5
            if ext[1]>maxheight or xmin+hx0>xmax-hx0 or zmin+hz0>zmax-hz0:continue
            # Sparse stratified candidates plus a little nonuniform variation.
            spots=[]
            if cluster:
                # A pair of deterministic tool piles, then independent loose
                # points. This is deliberately not a uniform grid or stamp.
                current=[r for r in records if r['support']==support]
                if current:
                    anchors=[(np.array(r['low'])+np.array(r['high']))*.5 for r in current]
                    centers=[anchors[int(rng.integers(0,len(anchors)))] for _ in range(2)]
                else:centers=[np.array([rng.uniform(xmin,xmax),0,rng.uniform(zmin,zmax)]) for _ in range(2)]
                for c in centers:
                    for _ in range(36):
                        x=float(np.clip(rng.normal(c[0],max(.04,(xmax-xmin)*.16)),xmin+hx0,xmax-hx0));z=float(np.clip(rng.normal(c[2],max(.035,(zmax-zmin)*.16)),zmin+hz0,zmax-hz0));spots.append((x,z))
            spots.extend((float(rng.uniform(xmin+hx0,xmax-hx0)),float(rng.uniform(zmin+hz0,zmax-hz0))) for _ in range(65))
            for x,z in spots:
                lo=np.array([x-hx0,floor+y,z-hz0]);hi=np.array([x+hx0,floor+y+ext[1],z+hz0]);hit=False
                if support in volume_obstacles:
                    ll,hh=volume_obstacles[support]
                    if np.any(np.all((ll<hi+.006)&(hh>lo-.006),axis=1)):continue
                for r in (*records,*clearance_records):
                    if r['support']!=support:continue
                    a=np.array(r['low']);b=np.array(r['high'])
                    if min(hi[0]+pad,b[0])-max(lo[0]-pad,a[0])>0 and min(hi[2]+pad,b[2])-max(lo[2]-pad,a[2])>0:hit=True;break
                if hit:continue
                if side=='back':u0=x-cx;d0=cz+hz-z
                elif side=='front':u0=x-cx;d0=z-cz+hz
                elif side=='left':u0=z-cz;d0=x-cx+hx
                else:u0=z-cz;d0=cx+hx-x
                props(name,side,u0,d0,y,factor=factor,angle=angle,tip=tip,support=support);used.add(name)
                if primary:used_main.add(name)
                else:used_expansion.add(name)
                added+=1
                break

    def support_rect(bounds,margin=.025):
        a,b=bounds;return (a[0]+margin,b[0]-margin,a[2]+margin,b[2]-margin)

    # BACK WALL: varied purpose-built service zones, visually unequal spacing.
    # Real worn wooden/metal mesh-door sideboard forms a plausible drill-press
    # service bench. Its upper tabletop is exactly source y=.8301.
    u=-hx*.71;d=.49
    bench=props("WoodenTable_03","back",u,d)
    tray=bench[1][1]-floor+.003
    # Heavy drill press: actual .599m depth is scaled uniformly to fit the
    # measured .5753m tabletop; the base rests precisely on the surface.
    props("drill_press_01","back",u-.20,d-.015,tray,factor=.86,angle=0,support="service_bench")
    props("Drill_01","back",u+.23,d-.065,tray+.001,angle=-21,support="service_bench")
    props("small_oil_can_01","back",u+.43,d-.09,tray+.001,factor=.78,angle=12,support="service_bench")
    props("forgecad_wrench_set","back",u+.24,d+.105,tray+.004,factor=.96,angle=7,support="service_bench")
    used_main.add("forgecad_wrench_set")
    fill_surface("back",support_rect(bench,.035),tray+.002,"service_bench",[("handTool_wrench_dogBone_a01",1.,0),("handTool_pliers_combination_a01",1.,0),("handTool_hexKey_lShape_assembled_a01",1.,0),("serviceTool_sprayGun_gravityFeed_a01",.82,90),("flathead_screwdriver",.95,90),("measuring_tape_01",1.,0),("rusted_hacksaw",.80,90),("can_rusted",.75,0),("crowbar_01",.75,90)],733,.36)

    # Only one genuine worn tyre rack, holding upright tyres on its lower two
    # real shelf surfaces (.43 and .92m). A loose tyre lies flat on the
    # third shelf, while the highest shelf stays conspicuously empty.
    u=-hx*.35;d=.58;k=1.34
    tyre_rack=props("worn_metal_tyre_rack","back",u,d,factor=k)
    from garage_tyre_rack import tyre_floor
    # Match the user's selected stock organization: one identical tread family
    # in the bottom row, a clearly different tread family above. Independently
    # roll each tyre around its true axle, preserving the stable material/maps.
    # The third selected tyre is normalized but reserved for future bays.
    patterns=(("c01",)*5,("d01",)*5)
    diameters={"a01":.6938676,"c01":.6076418,"d01":.6727003}
    rng_tyre=np.random.default_rng(8134)
    for tier in range(2):
        yy=(.43+.49*tier)*S*k+.004
        for i,v in enumerate(patterns[tier]):
            du=(i-2)*.183;diam=.463+float(rng_tyre.uniform(-.009,.006))
            yaw_jitter=float(rng_tyre.uniform(-.55,.55));rolled=float(rng_tyre.uniform(0,360));axis="z" if v=="a01" else "x"
            seated_y=tyre_floor(tier,diam,S*k)
            props("wheelAssembly_tire_"+v,"back",u+du+(tier*.006),d+(.009 if tier else -.008),seated_y,
                  factor=diam/(S*diameters[v]),angle=(90 if v=="a01" else 0)+yaw_jitter,local_rot=_rotation(axis,rolled),
                  support="tyre_rack_shelf_"+str(tier))
    # One genuine unmounted alloy rim, upright with its spoke face toward
    # the room. Preserve the old loose tyre's collision reservation
    # for the adjacent approved brake assembly / upright rim / drill so their
    # deterministic placements do not shift when the replacement is smaller.
    props("wheelAssembly_wheel_rim_d01","back",u+.13,d-.025,1.41*S*k+.004,
          factor=1.,angle=-90,local_rot=_rotation("x",73),support="tyre_rack_shelf_2")
    old_asset=app.asset_source("old_tyre");oldrot=_rotation("y",180+24)@_rotation("x",90)
    verts=np.concatenate([q.xyz@(oldrot*S*.97).T for q in old_asset.prims]);ext=np.ptp(verts,axis=0)
    center=np.array([cx+u+.13,floor+1.41*S*k+.004+ext[1]*.5,cz+hz-d+.025]);clearance_records.append({"support":"tyre_rack_shelf_2","low":center-ext*.5,"high":center+ext*.5})
    fill_surface("back",support_rect(tyre_rack,.06),1.41*S*k+.004,"tyre_rack_shelf_2",[("brakeSystem_brakes_assembly_a01",.90,0,-90),("rusted_wheel_rim_02",.92,0),("plastic_crate_02",.88,0),("vintage_hand_drill",.85,0)],735,.48)
    fill_surface("back",support_rect(tyre_rack,.06),1.9*S*k+.003,"tyre_rack_shelf_3",[("bodyPart_headlight_c01",.94,0),("rusted_wheel_rim_01",1.,90),("metal_jerrycan",.86,0),("plastic_bottle_gallon",1.,0)],738,.65)

    # A different narrow five-tier steel-frame/wood shelf, authentic Poly Haven
    # source, instead of another tyre rack. Empty shelves are deliberate.
    u=-hx*.06;d=.49;k=1.12
    shelves=props("steel_frame_shelves_02","back",u,d,factor=k)
    # Source shelf top y values measured from original horizontal triangles.
    y0=(.133+.0011)*S*k+.004
    y1=(.639+.0011)*S*k+.004
    y2=(1.146+.0011)*S*k+.004
    props("plastic_jerrycan","back",u+.065,d-.012,y0,
          factor=.87,angle=7,support="wood_shelf_0")
    props("cleaner_tin_01","back",u-.14,d-.06,y1,
          factor=1.12,angle=-9,support="wood_shelf_1")
    props("combination_wrench","back",u+.08,d+.015,y1,
          factor=.88,angle=-24,support="wood_shelf_1")
    props("pliers","back",u-.08,d+.07,y2,
          factor=.96,angle=-38,tip=90,support="wood_shelf_2")
    rect=support_rect(shelves,.045)
    fill_surface("back",rect,y0,"wood_shelf_0",[("simready_coolant",1.,0,-90),("multi_cleaner_5_litre",.85,0),("drain_cleaner",1.,0),("plastic_bottle_gallon",.92,0)],801,.44)
    fill_surface("back",rect,y1,"wood_shelf_1",[("simready_brake_fluid",.98,0),("bleach_bottle",1.,0),("all_purpose_cleaner",.95,0),("multi_cleaner_bottle",.95,0),("cross_pein_hammer",.9,90)],802,.44)
    fill_surface("back",rect,y2,"wood_shelf_2",[("consumable_bearing_ball_d01",1.,0),("handTool_wrench_7_16in_b01",1.,0),("spray_paint_bottles",1.,0),("tevy_c_clamp",.88,0)],803,.44)
    fill_surface("back",rect,(1.652+.0011)*S*k+.004,"wood_shelf_3",[("simready_air_filter",1.,0),("metal_jerrycan_green",.85,0),("vintage_hand_drill",.82,0),("cross_pein_hammer",.95,90),("plastic_bottle_gallon",1.,0)],804,.40)
    fill_surface("back",rect,(2.131+.0011)*S*k+.004,"wood_shelf_4",[("plastic_container",.52,0),("cardboard_box_01",.64,0),("plastic_crate_02",.90,0),("multi_cleaner_5_litre",1.,0)],805,.57)

    # Long compressor silhouette breaks up the vertical shelving and gives
    # the right half its own service function; one industrial drum and crate
    # are tucked nearby rather than repeating carts. Clear space between bays.
    if annex:
        # Latest approved front-wall layout: old compressor and ladder removed.
        # New compressor occupies the former small red chest footprint; the
        # selected prefilled rack fills the vacated front-wall section.
        props("equipment_airCompressor_b01","front",-hx-7.70,.53,factor=.94,angle=0)
        props("rack_composition_l08","front",-hx-5.525,.58,factor=.95,angle=0)
        # New selected utility cart in the measured side gap between rack and
        # black cabinet, oriented lengthwise, never behind the parking lifts.
        props("equipment_utility_cart_e01","front",-hx-3.95,.58,factor=1.,angle=90)
        # Actual red and black cabinet worktops from garage_workstation, not imagined shelf geometry.
        for j,(x,width) in enumerate(((-hx-3.,1.18),(-hx-9.25,1.32))):
            rect=(cx+x-width*.5+.045,cx+x+width*.5-.045,cz-hz+.43-.218,cz-hz+.43+.218)
            candidates=([("handTool_air_ratchet_a01",1.,0),("handTool_hammer_softFace_a01",1.,0),("engineComponent_cylinder_piston_b01",1.,0),("consumable_bearing_ball_d01",1.,0),("handTool_wrench_3_8in_b01",1.,0),("testingTool_multimeter_a01",1.,0)] if j==0 else [("drivetrain_clutch_plate_a01",1.,0),("consumable_belt_timing_a01",1.,0),("engine_gasket_head_b01",1.,0),("handTool_torque_wrench_b01",1.,0),("handTool_pliers_long_nose_curved_a01",1.,0),("powerTool_drill_b01",.85,0),("handTool_wrench_5_8in_b01",1.,0)])
            if j==1:
                # Upper red cabinet: move the previous small red floor chest
                # onto the right-hand mat, leaving a measured left work strip.
                chest=props("metal_tool_chest","front",x+.33,.43,1.107,factor=.98,angle=0,support="cabinet_top_1")
                rect=(rect[0],chest[0][0]-.016,rect[2],rect[3])
                # Fit the largest components first. The gasket is reserved for
                # a nearby open monitor-workstation lower shelf if needed.
                candidates=[("drivetrain_clutch_plate_a01",1.,0,0,0),("consumable_belt_timing_a01",1.,0,0,0),("handTool_torque_wrench_b01",1.,0,0,0),("handTool_pliers_long_nose_curved_a01",1.,0),("powerTool_drill_b01",.85,0),("handTool_wrench_5_8in_b01",1.,0),("engine_gasket_head_b01",1.,0,0,0)]
            fill_surface("front",rect,1.107,"cabinet_top_"+str(j),candidates,1039+j*197,.40)
            if j==1:
                current={a['name'] for a in records if a['support']=="cabinet_top_1"}
                red_top_relocate.extend(c for c in candidates if c[0] not in current)
        # Cabinet drawer faces x-centred, physical front-z=.2855 beyond cabinet centre.
        # Notes have real paper folds/shape. Anchor paper rear to actual painted drawer.
        for name,x,y,angle,tip in [("misc_sticker_yellow_a12",-hx-3.25,.409,0,90),("misc_sticker_yellow_a09",-hx-2.91,.278,0,90),("misc_sticker_yellow_a06",-hx-9.49,.426,0,90),("misc_sticker_yellow_a01",-hx-9.03,.560,-90,0)]:
            note=app.asset_source(name);spin=-90 if tip else 0;rot=_rotation('y',angle)@_rotation('x',tip)@_rotation('y',spin)
            points=np.concatenate([p.xyz@rot.T for p in note.prims]);paper_depth=np.ptp(points[:,2])*S
            props(name,"front",x,.43+.2855+.00015+paper_depth*.5,y,factor=1.,angle=angle,tip=tip,support="cabinet_stickers",spin=spin)
        from garage_annex import width
        props("Barrel_02","front",-hx-width(lift_count)+.90,.49,factor=1.10,angle=-16)
        props("plastic_crate_01","back",hx*.81,.57,factor=1.02,angle=-12)
    else:
        props("old_military_compressor","back",hx*.255,.58,factor=.88,angle=90)
        props("Barrel_02","back",hx*.55,.49,factor=1.10,angle=-16)
        props("plastic_crate_01","back",hx*.74,.57,factor=1.02,angle=-12)

    # LEFT WALL: separate welding bay, a folding wooden stepladder, mechanic's
    # red metal chest and a loosely stored spare tyre. No cloned rolling cart.
    if annex:
        # Existing left wall items relocated to the new outer front perimeter.
        props("portable_welding_cart","front",-hx-1.64,.58,factor=.95,angle=-9)
        props("old_tyre","front",-hx-10.80,.59,factor=.97,angle=-28,tip=90)
        props("handTruck_convertible_steel_red_a01","front",-hx-11.80,.44,factor=.90,angle=-12)
    else:
        props("portable_welding_cart","left",-hz*.70,.58,factor=.95,angle=-9)
        props("wooden_ladder_02","left",-hz*.27,.62,factor=.94,angle=12)
        props("metal_tool_chest","left",hz*.145,.53,factor=.98,angle=-11)
        props("old_tyre","left",hz*.58,.59,factor=.97,angle=-28,tip=90)

    # RIGHT WALL: preserve the exact green diagnostic toolcart base at z =
    # cz - hz*.26, so the separately authored monitors remain centered over it.
    # One genuine cart only. Its tray height was measured from source mesh.
    u=-hz*.26;d=.54
    cart=props("tool_cart_clean_green","right",u,d)
    tray=(.862+.003560)*S
    props("metal_toolbox","right",u-.16,d-.02,tray+.003,factor=1.,support="diagnostic_cart")
    props("forgecad_bench_vise","right",u+.28,d+.15,tray+.008,factor=.94,angle=8,support="diagnostic_cart")
    props("screwdrivers_02","right",u+.08,d-.05,tray+.005,factor=.90,angle=12,support="diagnostic_cart")
    props("ratchet_wrench","right",u+.33,d-.12,tray+.006,factor=1.,angle=-29,tip=90,support="diagnostic_cart")
    used_main.add("forgecad_bench_vise")
    fill_surface("right",support_rect(cart,.055),tray+.006,"diagnostic_cart",[("simready_engine_oil",.96,0,-90),("handTool_wrench_spud_a01",1.,0),("handTool_air_ratchet_b01",1.,0),("tevy_wash_bottle",.92,0),("lubricant_spray",1.02,0),("wooden_hammer_01",.83,90),("garden_gloves_01",.83,0),("tevy_angle_grinder",.78,0),("cross_pein_hammer",.85,90),("tevy_c_clamp",.85,0)],908,.34)
    # Measured lower tray surface at source y=.1949 plus base offset .00356.
    # Heavier real differential and steering on lower shelf; distinct clamp and
    # spray gun have safe independent actual AABB placements.
    lower_y=(.1949+.003560)*S+.005
    fill_surface("right",support_rect(cart,.065),lower_y,"diagnostic_cart_lower",[("steeringSystem_steering_wheel_f01",1.,0),("drivetrain_front_axle_differential_a01",1.,0),("forgecad_bar_clamp",.92,0),("serviceTool_sprayGun_gravityFeed_a01",.82,90)],911,.49)
    # Hand tools rest upright beside the wall, not in the vehicle path.
    # User removed the rusty leaning bolt cutters; reserve asset stays available.
    props("tire_pump","right",hz*.64,.40,angle=11)
    
    # Fire extinguisher beside (not inside) the front vehicle doorway. Leave
    # the remaining entire front floor clear for approaching the turntable.
    props("korean_fire_extinguisher_01","front",hx*.13,.285,factor=.92,angle=-8)
    # Surface-mount fire switch ahead of wall plane; no fake painted icon.
    props("warehouse_fireAlarm_wallSwitch_a01","front",hx*.13+.24,.036+.054*S/2,1.22,angle=-90,support="wall_anchors")
    # Revisit measured surfaces only after all approved base placements are
    # established, so additions cannot rearrange existing objects. Keep the
    # Tevy monitor/laptop workstations untouched. Small items fill gaps, not
    # a uniform grid, and do not interfere with primary work areas.
    sr=support_rect(shelves,.045)
    fill_surface("back",sr,(2.131+.0011)*S*1.12+.004,"wood_shelf_4",[("bodyPart_tailLight_a01",.85,0,0,0),("handTool_pliers_long_nose_a01",1.,0),("plastic_container",.52,0),("simready_turbocharger",.94,0),("handTool_wrench_dogBone_a01",1.,0)],17771,.57,max_items=3)
    fill_surface("back",sr,(.639+.0011)*S*1.12+.004,"wood_shelf_1",[("handTool_wrench_torque_a01",1.,0),("handTool_pliers_groove_joint_a01",1.,0),("tevy_wash_bottle",.85,0),("metal_jerrycan_green",.86,0)],17773,.42,max_items=2)
    fill_surface("back",sr,(1.652+.0011)*S*1.12+.004,"wood_shelf_3",[("handTool_wrench_pliers_a01",1.,0),("handTool_torque_wrench_a01",.87,0),("handTool_wrench_tap_a01",.92,0),("handTool_pliers_long_nose_curved_a01",1.,0)],17774,.40,max_items=2)
    fill_surface("back",support_rect(tyre_rack,.06),1.9*S*1.34+.003,"tyre_rack_shelf_3",[("wheelAssembly_wheel_rim_d01",.90,0),("drivetrain_axle_shaft_a01",.96,0),("handTool_wrench_dogBone_a01",1.,0),("handTool_pliers_groove_joint_a01",1.,0)],17775,.56,max_items=2)
    if annex:
        # Two existing rolling cabinets; keep notes on drawer faces and leave
        # front edges free. Unused genuine mechanical parts fit among tools.
        for j,(x,width) in enumerate(((-hx-3.,1.18),(-hx-9.25,1.32))):
            rect=(cx+x-width*.5+.045,cx+x+width*.5-.045,cz-hz+.43-.218,cz-hz+.43+.218)
            candidates=([("drivetrain_axle_shaft_a01",1.,0),("handTool_pliers_groove_joint_a01",1.,0),("handTool_wrench_torque_a01",1.,0),("handTool_wrench_tap_a01",1.,0),("handTool_wrench_dogBone_a01",1.,0),("handTool_pliers_long_nose_a01",1.,0)] if j==0 else [("simready_brake_rotor",.95,0),("handTool_wrench_7_16in_b01",1.,0),("handTool_wrench_tap_a01",1.,0),("handTool_pliers_groove_joint_a01",1.,0),("handTool_wrench_dogBone_a01",1.,0),("handTool_torque_wrench_a01",1.,0)])
            fill_surface("front",rect,1.107,"cabinet_top_"+str(j),candidates,17779+j*17,.28,max_items=3)
    # Both cart trays are already heavily populated; use low-profile items
    # only in true remaining gaps, below the OLED stack and existing vise.
    fill_surface("right",support_rect(cart,.055),(.862+.003560)*S+.006,"diagnostic_cart",[("handTool_wrench_pliers_a01",1.,0),("handTool_wrench_tap_a01",.88,0),("handTool_pliers_long_nose_a01",1.,0),("handTool_wrench_7_16in_b01",1.,0)],17792,.16,max_items=2)
    fill_surface("right",support_rect(cart,.065),lower_y,"diagnostic_cart_lower",[("drivetrain_axle_shaft_a01",.76,0,0,0),("handTool_wrench_dogBone_a01",1.,0),("handTool_pliers_groove_joint_a01",1.,0),("handTool_wrench_torque_a01",1.,0),("handTool_wrench_tap_a01",.88,0),("handTool_air_ratchet_a01",1.,0)],17793,.27,max_items=2)
    # Real small selected Physicl chrome bit extensions fit a tight gap in
    # the cart tray where full-sized components could not clear the vise.
    # Preserve worktop geometry and every established tool placement.
    fill_surface("right",support_rect(cart,.055),(.862+.003560)*S+.006,"diagnostic_cart",[("bit_extension_ee0663b6",1.,0),("bit_extension_bb34fd9f",1.,0)],17796,.06,max_items=2)
    fill_surface("right",support_rect(cart,.065),lower_y,"diagnostic_cart_lower",[("bit_extension_20923c3f",1.,0)],17797,.06,max_items=1)
    if annex:
        from garage_annex import width
        # Actual Tevy source anchor and authored horizontal surfaces measured
        # in garage_workstation._mesh; lower board y=.2049405 and side cabinet
        # y=1.0160829. Transform their corners using the station's exact pose.
        anchor=np.array([.0335000157,0.,.081181854]);station_scale=.82
        def station_rect(pos,rot,x0,x1,z0,z1,margin=.035):
            corners=np.array([[x0,0,z0],[x0,0,z1],[x1,0,z0],[x1,0,z1]])
            q=(corners-anchor)*station_scale@rot.T+pos;lo=q.min(0);hi=q.max(0)
            return (lo[0]+margin,hi[0]-margin,lo[2]+margin,hi[2]-margin)
        for j,(side,pos,angle) in enumerate((("right",np.array([cx+2.89,floor,cz+.97]),-90),("left",np.array([cx-hx-width(lift_count)+.76,floor,cz-1.95]),90))):
            rot=_rotation('y',angle);lowrect=station_rect(pos,rot,-1.358075,.517941,-.312945,.312911,.055);siderect=station_rect(pos,rot,.723055,1.39704,-.126949,.326929,.035)
            low_y=.20494053*station_scale+.003;side_y=1.0160829*station_scale+.003
            if j==0:
                side_items=[("ndotlight_pliers",1.,0),("handTool_hexDriver_tHandle_a01",.93,0),("palatial_D00035",1.,0)]
                low_items=red_top_relocate+[("simready_turbocharger",1.,0),("powerTool_impact_wrench_a01",1.,90),("powerTool_heatGun_cordless_a01",1.,90),("handTool_wrench_pliers_a01",1.,0),("palatial_D00048",1.,0)]
            else:
                side_items=[("handTool_hammer_rubberMallet_b01",1.,0),("handTool_wrench_pliers_a01",1.,0),("palatial_D00035",1.,0),("ndotlight_pliers",1.,0)]
                low_items=red_top_relocate+[("powerTool_grinder_a01",1.,0),("powerTool_heatGun_cordless_a01",1.,90),("palatial_D00048",1.,0),("handTool_hexDriver_tHandle_a01",.93,0),("cardboard_box_01",.70,0),("simready_brake_rotor",1.,0)]
            fill_surface(side,siderect,side_y,"station_side_"+str(j),side_items,25117+j*11,.31,max_items=3)
            fill_surface(side,lowrect,low_y,"station_lower_"+str(j),low_items,25118+j*17,.37,max_items=7)
            # Main monitor worktop is populated only after consulting exactly
            # the same source-obstacle geometry and selected display band
            # bounds used by the real LCD/laptop appender.
            try:
                from garage_lg_diagnostics import _bench_geometry,_bench_plan
                base,orig_lo,orig_hi=_bench_geometry();monitor,laptop,other=_bench_plan();chosen=[monitor,laptop] if j==0 else [other]
                src_lo=np.concatenate([orig_lo,*[c[2][1] for c in chosen]]);src_hi=np.concatenate([orig_hi,*[c[2][2] for c in chosen]])
                aa=src_lo*station_scale@rot.T+pos;bb=src_hi*station_scale@rot.T+pos
                desktop="station_desktop_"+str(j);volume_obstacles[desktop]=(np.minimum(aa,bb),np.maximum(aa,bb))
                toprect=station_rect(pos,rot,-1.415919,.575962,-.370966,.370933,.035)
                density_surfaces[desktop]=(side,toprect,base*station_scale+.003,.12)
            except (FileNotFoundError,ValueError,KeyError):
                # An older install without the LG asset bundle keeps desks clear.
                pass
    if annex:
        # Keep every rear lift strip empty. The additional service zones below
        # live at the front only; no loose rims, jugs, racks or crates behind.
        from garage_annex import lift_placements
        for section,(x,_,_,_) in enumerate(lift_placements(cx,cz,floor,hx,lift_count)):
            if section<4:continue
            # Newly expanded front service zones vary by section, stable across
            # swatches and later expansion. The original four bays stay as built.
            u=x-cx; rng=np.random.default_rng(91997+section*2039)
            pair_rng=np.random.default_rng(915713+((section-4)//2)*3981)
            brown=(section%2)==int(pair_rng.integers(0,2))
            if brown:
                units=props("WoodenTable_03","front",u,.52,factor=.98,angle=float(rng.uniform(-5,5)),support="floor")
                top_y=units[1][1]-floor+.003
                # New wooden worktops have distinct task-specific inventory:
                # one mechanical assembly station; later one service/finishing.
                if section%4==1:
                    varied_bench_candidates=[("handTool_hammer_softFace_a01",1.,0),("handTool_wrench_spud_a01",1.,0),("handTool_wrench_3_8in_b01",1.,0),("handTool_wrench_5_8in_b01",1.,0),("handTool_hexKey_lShape_assembled_a01",.92,0),("measuring_tape_01",.93,0),("garden_gloves_01",.9,0),("small_oil_can_01",.9,0)]
                else:
                    varied_bench_candidates=[("powerTool_grinder_a01",.85,0),("handTool_torque_wrench_b01",1.,0),("handTool_wrench_tap_a01",1.,0),("rusted_hacksaw",.94,90),("can_rusted",.92,0),("tevy_c_clamp",.9,0),("multi_cleaner_5_litre",.86,0),("wooden_hammer_01",.9,90),("crowbar_01",.8,90)]
                fill_surface("front",support_rect(units,.035),top_y,"new_bench_"+str(section),varied_bench_candidates,9561+section,.44)
                additions=([( "handTool_hammer_rubberMallet_b01",.90,0),("engine_gasket_head_b01",1.,0),("garden_gloves_01",.85,0),("vintage_hand_drill",.82,90)] if section%4==1 else [("simready_brake_rotor",.96,0),("powerTool_heatGun_cordless_a01",.90,0),("forgecad_wrench_set",.96,0),("metal_toolbox",.82,0)])
                fill_surface("front",support_rect(units,.035),top_y,"new_bench_"+str(section),additions,17966+section,.36,max_items=3)
            else:
                n=int(rng.integers(0,6));name=("equipment_airDryer_a01","equipment_utility_cart_e01","steel_frame_shelves_02","palletJack_lowProfile_a01","equipment_rolling_tool_cabinet_heavyDuty_b01","furniture_workbench_standard_d01")[n]
                # Source furniture's long axis is Z; turn it side-on toward aisle.
                if name in ("equipment_rolling_tool_cabinet_heavyDuty_b01","furniture_workbench_standard_d01"):
                    unit_k=.87;angle=-90.
                    units=props(name,"front",u,.58,factor=unit_k,angle=angle)
                    height=1.099 if name=="equipment_rolling_tool_cabinet_heavyDuty_b01" else .870
                    rect=support_rect(units,.065)
                    # Dedicated task zones rather than identical random sets.
                    if section%4==0:
                        selected_tools=[("handTool_air_ratchet_a01",1.,0),("handTool_pliers_groove_joint_a01",1.,0),("handTool_pliers_long_nose_a01",1.,0),("handTool_pliers_long_nose_curved_a01",1.,0),("handTool_wrench_dogBone_a01",1.,0),("handTool_wrench_7_16in_b01",1.,0),("testingTool_multimeter_a01",.93,0)]
                    else:
                        selected_tools=[("powerTool_drill_b01",1.,0),("powerTool_impact_wrench_a01",.94,0),("engineComponent_cylinder_piston_b01",1.,0),("consumable_bearing_ball_d01",1.,0),("handTool_hexDriver_tHandle_a01",.90,0),("consumable_belt_timing_a01",.95,0),("flathead_screwdriver",.95,90),("handTool_pliers_combination_a01",1.,0)]
                    fill_surface("front",rect,height*S*unit_k+.003,"new_selected_bench_"+str(section),selected_tools,11061+section,.40)
                    additions=([("drivetrain_axle_shaft_a01",1.,0),("powerTool_heatGun_cordless_a01",.90,0),("handTool_air_ratchet_b01",1.,0),("cross_pein_hammer",.85,90)] if section%4==0 else [("consumable_belt_timing_a01",1.,0),("tevy_angle_grinder",.85,0),("handTool_hammer_rubberMallet_b01",.88,0),("forgecad_bar_clamp",.84,0)])
                    fill_surface("front",rect,height*S*unit_k+.003,"new_selected_bench_"+str(section),additions,18151+section,.36,max_items=3)
                    if name=="furniture_workbench_standard_d01":
                        # Exact horizontal visual-triangle planes measured from
                        # source shelves (.108 and .485m) and real usable bounds.
                        # Boxes and loose car parts sit wholly on these boards.
                        shelf_rect=(cx+u-.38,cx+u+.38,cz-hz+.58-.17,cz-hz+.58+.17)
                        for level,cands,clearance in [(0.108,[("cardboard_box_01",.78,0),("vintage_hand_drill",.85,90),("plastic_container",.61,0),("bodyPart_headlight_c01",.84,0,0,0)],.25),(0.485,[("drivetrain_axle_shaft_a01",.93,0,0,0),("consumable_belt_timing_a01",.96,0,0,0),("simready_brake_rotor",.92,0,0,0),("forgecad_bar_clamp",.84,0)],.17)]:
                            fill_surface("front",shelf_rect,level*S*unit_k+.003,"new_workbench_lower_"+str(section)+"_"+str(level),cands,19343+int(level*100),clearance,max_items=3)
                        fill_surface("front",shelf_rect,.108*S*unit_k+.003,"new_workbench_lower_"+str(section)+"_0.108",[("cardboard_box_01",.62,0,0,0),("metal_toolbox",.72,0,0,0)],19421,.25,max_items=2)
                        fill_surface("front",shelf_rect,.485*S*unit_k+.003,"new_workbench_lower_"+str(section)+"_0.485",[("cleaner_tin_01",.92,0),("small_oil_can_01",.74,0)],19422,.17,max_items=2)
                else:
                    angle=float(rng.uniform(-5,5))+(90. if name=="palletJack_lowProfile_a01" else 0.)
                    units=props(name,"front",u,.58,factor=.87,angle=angle)
                if name=="tool_cart":
                    top_y=(.862+.003560)*S*.87+.003
                    fill_surface("front",support_rect(units,.045),top_y,"new_cart_"+str(section),[("spray_paint_bottles",1.,0),("multi_cleaner_bottle",1.,0),("tevy_c_clamp",.9,90),("flathead_screwdriver",.9,90)],9562+section,.34)
                elif name=="steel_frame_shelves_02":
                    for tab,h in enumerate((.133,.639,1.146,1.652,2.131)):
                        choices=[("multi_cleaner_5_litre",.85,0),("plastic_bottle_gallon",.89,0),("can_rusted",.85,0),("all_purpose_cleaner",.92,0),("lubricant_spray",.95,0),("drain_cleaner",.9,0),("spray_paint_bottles",.9,0),("tevy_wash_bottle",.9,0),("bleach_bottle",.90,0),("multi_cleaner_bottle",.92,0)]
                        rng.shuffle(choices)
                        fill_surface("front",support_rect(units,.035),(h+.0011)*S*.87+.004,"new_shelf_"+str(section)+"_"+str(tab),choices[:3],9651+section*7+tab,.33)
            # A single distinct support accessory closer to main room, not in
            # the walkway; source crate/jug vary and preserve the far-end drum.
            small=("plastic_jerrycan","metal_jerrycan_green","plastic_crate_02","metal_jerrycan")[section%4]
            props(small,"front",u+.99,.50,factor=.86,angle=float(rng.uniform(-17,17)))
    # Final density pass: all physically measured workshop surfaces, including
    # new front bays. Do not alter any established placements or vehicles.
    # Small real tools and fasteners repeat only across different surfaces;
    # seeded order and cluster centres vary per surface. High-poly large props
    # are not duplicated indiscriminately.
    compact=[("bit_extension_ee0663b6",1.,0),("bit_extension_bb34fd9f",1.,0),("bit_extension_20923c3f",1.,0),("consumable_bearing_ball_d01",1.,0),("handTool_wrench_3_8in_b01",1.,0),("handTool_wrench_5_8in_b01",1.,0),("handTool_wrench_7_16in_b01",1.,0),("ndotlight_pliers",1.,0),("handTool_pliers_groove_joint_a01",1.,0),("handTool_pliers_long_nose_a01",1.,0),("handTool_pliers_long_nose_curved_a01",1.,0),("handTool_pliers_combination_a01",1.,0),("handTool_wrench_dogBone_a01",1.,0),("handTool_wrench_torque_a01",1.,0),("handTool_air_ratchet_a01",1.,0),("handTool_air_ratchet_b01",1.,0),("handTool_torque_wrench_b01",1.,0),("handTool_wrench_pliers_a01",1.,0),("handTool_hammer_softFace_a01",1.,0),("handTool_hexKey_lShape_assembled_a01",1.,0),("handTool_torque_wrench_a01",1.,0),("flathead_screwdriver",.95,90),("combination_wrench",1.,0),("ratchet_wrench",1.,90),("measuring_tape_01",.93,0),("tevy_c_clamp",.9,0),("garden_gloves_01",.9,0)]
    supplies=[("small_oil_can_01",.9,0),("cleaner_tin_01",1.,0),("palatial_D00035",1.,0),("palatial_D00048",1.,0),("tevy_wash_bottle",.94,0),("lubricant_spray",.95,0),("plastic_bottle_gallon",.88,0),("simready_brake_fluid",.95,0),("simready_engine_oil",.95,0,-90),("can_rusted",.85,0),("multi_cleaner_bottle",.92,0)]
    components=[("engineComponent_cylinder_piston_b01",1.,90),("engine_gasket_head_b01",.95,0),("consumable_belt_timing_a01",.96,0),("simready_brake_rotor",.94,0),("simready_air_filter",1.,0),("drivetrain_axle_shaft_a01",.93,0),("drivetrain_clutch_plate_a01",.95,0)]
    for support,(side,rect,y,maxh) in density_surfaces.items():
        xmin,xmax,zmin,zmax=rect;area=(xmax-xmin)*(zmax-zmin);existing=sum(r['support']==support for r in records)
        is_shelf=('shelf' in support or 'lower' in support)
        if support.startswith('station_desktop'):target=18;limit=.12
        elif support.startswith('station_side'):target=12;limit=.22
        elif support.startswith('station_lower'):target=14;limit=.27
        elif support.startswith('diagnostic_cart'):target=17 if support=='diagnostic_cart' else 11;limit=.13 if support=='diagnostic_cart' else .22
        elif is_shelf:target=8 if area<.25 else 11;limit=min(maxh,.24)
        else:target=18 if area>.30 else 13;limit=min(maxh,.22)
        if existing>=target:continue
        seed=int.from_bytes(hashlib.blake2s(support.encode(),digest_size=4).digest(),'little');rng=np.random.default_rng(seed)
        opts=list(compact);rng.shuffle(opts);ss=list(supplies);rng.shuffle(ss);cc=list(components);rng.shuffle(cc)
        if is_shelf:pool=cc[:3]+ss[:5]+opts
        else:pool=[("handTool_torque_wrench_a01",1.,0)]+cc[:2]+ss[:2]+opts
        fill_surface(side,rect,y,support,pool,seed,limit,max_items=target-existing,repeat_across=True,cluster=True,pad=.006,register=False)
    return app.finish()
