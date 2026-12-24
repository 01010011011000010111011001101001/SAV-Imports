"""Normalize supported stored standalone native ZDR meshes to editable GLB.

This reads an explicitly selected loose file, not a game/pack archive.  Rigid
geometry channels are reconstructed according to the existing Forge writer's
verified layouts.  Native shaders and texture pixels are not translated.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import struct
import tempfile

import numpy as np

MAX_INPUT=128*1024**2
MAX_OUTPUT=128*1024**2
MAX_TRIANGLES=600000
MAX_VERTICES=900000
MAX_SECTIONS=4096
VERSION=0x1fb1
AXES=((2,1,0),(2,0,1),(0,1,2))
VIRTUAL=0x50000000
PHYSICAL=0x60000000

class ZdrImportError(ValueError):pass

def _require(flag,msg):
    if not flag:raise ZdrImportError(msg)

def _end(b,o,n,label):
    _require(0<=o<=len(b) and 0<=n<=len(b)-o,"Invalid native "+label+" range.")
    return o+n

def _uint(b,o,fmt,label):
    _end(b,o,struct.calcsize(fmt),label)
    return struct.unpack_from(fmt,b,o)[0]

def _file(source):
    s=str(source);p=Path(source)
    _require(not s.startswith(("//",chr(92)*2)) and "://" not in s and p.suffix.lower()==".zdr",
             "Select a local standalone .zdr drawable, not a .zft or archive.")
    p=p.resolve(strict=True)
    _require(not str(p).startswith(("//",chr(92)*2)) and ":" not in os.path.splitdrive(str(p))[1] and stat.S_ISREG(p.stat().st_mode),
             "ZDR must resolve to a regular local file.")
    with p.open("rb") as h:
        size=os.fstat(h.fileno()).st_size
        _require(16<size<=MAX_INPUT,"ZDR exceeds the 128 MiB source limit or is truncated.")
        header=h.read(16);magic,version,hv,hp=struct.unpack("<4sIII",header)
        vn,pn=hv&~15,hp&~15
        _require(magic==b"RSC8" and version==VERSION,"Only a standalone stored RSC8 0x1fb1 ZDR is supported here.")
        _require(vn>=192 and pn>=128 and 16+vn+pn==size,
                 "Compressed, protected, dependent or truncated ZDR layout; only complete stored loose drawables are supported.")
        v=h.read(vn);pbytes=h.read(pn)
        _require(len(v)==vn and len(pbytes)==pn and not h.read(1),"Input file changed while reading.")
    digest=hashlib.sha256();digest.update(header);digest.update(v);digest.update(pbytes)
    return p,v,pbytes,hv,hp,digest.hexdigest()

def _axes(points):
    xyz=np.ascontiguousarray(points[:,[0,2,1]],dtype=np.float32);xyz[:,2]*=-1
    return xyz

def _unit(n):
    length=np.linalg.norm(n,axis=1)
    good=length>1e-8;out=np.zeros_like(n,dtype=np.float32)
    out[good]=n[good]/length[good,None]
    return out,good

def _native_normal(words):
    x=(words&1023).astype(np.float32)/511.5-1
    y=((words>>10)&1023).astype(np.float32)/511.5-1
    z=1-abs(x)-abs(y);flip=z<0
    nx=np.copysign(1-abs(y),x);ny=np.copysign(1-abs(x),y)
    x[flip]=nx[flip]; y[flip]=ny[flip]
    return _unit(_axes(np.column_stack((x,y,z))))[0]

def _geometric_normals(vertices,faces):
    normals=np.zeros_like(vertices)
    for group in np.array_split(faces,max(1,(len(faces)+49999)//50000)):
        a,b,c=vertices[group].transpose(1,0,2);w=np.cross(b-a,c-a)
        for idx in group.T:np.add.at(normals,idx,w)
    n,good=_unit(normals)
    n[~good]=(0,1,0)
    return n

def _mesh(f,record,remaining_vertices,remaining_triangles):
    section=record["section"];v,p=f.v,f.p;g=section[0]-VIRTUAL
    vb=f.ptr(g+8);decl=f.ptr(vb+64);holder=f.ptr(g+64);ib=f.ptr(holder)
    po=_uint(v,vb+24,"<Q","vertex pointer")-PHYSICAL
    io=_uint(v,ib+24,"<Q","index pointer")-PHYSICAL
    pl=4*_uint(v,vb+8,"<I","vertex stream length")
    il=4*_uint(v,ib+8,"<I","index stream length")
    _end(p,po,pl,"vertices");_end(p,io,il,"indices");_end(v,decl,320,"vertex declaration")
    _require(pl>=128 and il>=12,"Unsupported short geometry buffer.")
    nv=_uint(v,decl+312,"<Q","vertex count")>>10
    _require(0<nv<=remaining_vertices,"Native drawable exceeds the vertex budget.")
    words=struct.unpack_from("<20I",p,po);offsets=struct.unpack_from("<52I",v,decl)
    widths=v[decl+208:decl+260]
    def channel(slot,expected,required=False):
        head=words[slot];off=(head>>8)*2;fmt=head&255
        ids=[x for x in range(52) if widths[x] and off==offsets[x]]
        if not ids and not required:return None
        _require(len(ids)==1 and fmt in expected and widths[ids[0]]==expected[fmt],
                 f"Unsupported native channel {slot} (format 0x{fmt:02x}).")
        width=expected[fmt]
        _require(off>=128 and off+nv*width<=pl,"Native channel crosses its geometry buffer.")
        return fmt,po+off,width
    # Position encoding is shared with Studio's standalone drawable preview.
    pos_format=words[0]&255
    _require(pos_format==0x42,f"Unrecognized packed native position format 0x{pos_format:02x}.")
    _,off,_=channel(0,{pos_format:8},True)
    lower=np.asarray(struct.unpack_from("<3f",p,po+96))
    axis=_uint(p,po+108,"<I","position axis")
    step=np.asarray(struct.unpack_from("<3f",p,po+112))
    _require(axis<len(AXES) and np.isfinite(lower).all() and np.isfinite(step).all() and min(step)>0,
             "Invalid quantized position bounds.")
    j,k=np.frombuffer(p,dtype="<u4",count=nv*2,offset=off).reshape(-1,2).T
    vals=np.stack((j>>8,((k&65535)<<8)|(j&255),k>>16),axis=1)
    xyz=np.empty((nv,3),dtype=np.float32);xyz[:,AXES[axis]]=lower+step*vals
    vertices=_axes(xyz)
    _require(np.isfinite(vertices).all() and np.max(abs(vertices))<1e7,"Invalid decoded position values.")
    ng,nf,ne=struct.unpack_from("<III",p,io);ng&=0x7fffffff
    _require(0<ng<=nf<=remaining_triangles and nf==record["faces"],"Native meshlet count exceeds bounds.")
    tb=io+12+16*ng;mb=tb+nf*4
    _require(tb<=mb<=io+il and ne*2<=io+il-mb,"Native index table crosses its geometry buffer.")
    packs=[];written=0
    for n in range(ng):
        flags,vs,ts=struct.unpack_from("<IHH",p,io+12+n*16)
        vertices_count=(flags&127)+1;triangles_count=((flags>>7)&127)+1
        _require(vs+vertices_count<=ne and ts+triangles_count<=nf and written+triangles_count<=nf,
                 "Invalid local meshlet span.")
        ids=np.frombuffer(p,dtype="<u2",count=vertices_count,offset=mb+vs*2)
        words_i=np.frombuffer(p,dtype="<u4",count=triangles_count,offset=tb+ts*4)
        local=np.stack((words_i&127,(words_i>>7)&127,(words_i>>14)&127),axis=1)
        _require(local.max()<vertices_count and ids.max()<nv,"Native triangle index is out of range.")
        packs.append(ids[local]);written+=triangles_count
    _require(written==nf,"Native index triangle count does not match its declaration.")
    faces=np.concatenate(packs).astype("<u4")
    native_norm=channel(2,{0x21:4})
    reconstructed=native_norm is None
    if native_norm:
        _,off,_=native_norm
        normals=_native_normal(np.frombuffer(p,dtype="<u4",count=nv,offset=off))
    else:normals=_geometric_normals(vertices,faces)
    result={"POSITION":vertices,"NORMAL":normals}
    tangent=channel(11,{0x27:4})
    if tangent:
        _,off,_=tangent
        bits=np.frombuffer(p,dtype="<u4",count=nv,offset=off)
        sign=np.where((bits>>30)==3,-1.,1.).astype(np.float32)
        vec=np.stack((bits&1023,(bits>>10)&1023,(bits>>20)&1023),axis=1).astype(np.float32)/511.5-1
        t,ok=_unit(_axes(vec))
        if ok.all():result["TANGENT"]=np.column_stack((t,sign))
    for rank,slot in enumerate((3,4,14,15)):
        stream=channel(slot,{0x28:4,0x42:8})
        if stream:
            fmt,off,_=stream
            uv=np.frombuffer(p,dtype="<i2" if fmt==0x28 else "<f4",count=nv*2,offset=off).reshape(-1,2)
            uv=uv.astype(np.float32)/8192 if fmt==0x28 else np.array(uv,dtype=np.float32)
            _require(np.isfinite(uv).all(),"Native UV values are not finite.")
            result[f"TEXCOORD_{rank}"]=uv
    return result,faces.reshape(-1),reconstructed

def _audit_slots(f,slots):
    """Record observable native sampler IDs; never follow unowned/shared texture data."""
    from sav_imports import drawable_material_inventory
    try:
        _,_,owned,bindings=drawable_material_inventory(f)
    except (ValueError,IndexError,struct.error):
        # Some otherwise supported static drawables don't carry a dictionary.
        return {},None
    used={}
    outside=0
    for index in slots:
        refs=[]
        for k,ptr in bindings[index].items():
            if ptr:
                if ptr in owned:refs.append({"sampler_hash":f"{k:08x}","owned_texture_hash":f"{owned[ptr]:08x}"})
                else:outside+=1
        used[index]=refs
    return used,outside

def _export(source_info):
    src,v,p,hv,hp,source_hash=source_info
    from sav_imports import Drawable
    f=Drawable(v,p,hv,hp)
    root=f.draw;lv=f.ptr(root+80)
    m=f.ptr(f.ptr(lv));n=_uint(f.v,m+16,"<H","section count")
    masters=_uint(f.v,f.group+24,"<H","material count")
    _require(0<n<=MAX_SECTIONS and 0<masters<=MAX_SECTIONS,"Invalid detail section/material count.")
    rows=list(f.records())
    _require(len(rows)==n,"Native section inventory does not match geometry.")
    slot_ids=sorted({row["section"][1] for row in rows});lookup={value:i for i,value in enumerate(slot_ids)}
    refs,outside=_audit_slots(f,slot_ids)
    warnings=["Native materials and texture appearance are not transferred. This is a geometry-only GLB with preserved slot IDs and gray preview materials.",
              "Only geometry physically contained in this drawable is present; no separate vehicles, bones, animations, or movable parts are inferred."]
    if outside:
        warnings.append(f"{outside} native sampler binding(s) are externally shared; their textures are not read or followed.")
    if outside is None:
        warnings.append("Native texture dictionary could not be verified; no texture data was used.")
    doc={"asset":{"version":"2.0","generator":"SAV Imports native ZDR geometry preview","extras":
                  {"source_sha256":source_hash,"native_resource":"stored RSC8 0x1fb1","preview_only_materials":True}},
         "scene":0,"scenes":[{"nodes":[]}],"nodes":[],"materials":[],"meshes":[],"accessors":[],"bufferViews":[]}
    for slot in slot_ids:
        doc["materials"].append({"name":f"Native material slot {slot}",
          "pbrMetallicRoughness":{"baseColorFactor":[.45,.45,.48,1.],"metallicFactor":0.,"roughnessFactor":.72},
          "extras":{"native_material_slot":slot,"owned_texture_bindings":refs.get(slot,[]),"native_texture_appearance":False}})
    blob=bytearray()
    def add(values,dtype,typ,target):
        arr=np.ascontiguousarray(values,dtype=dtype)
        _require(len(blob)+arr.nbytes+4<=MAX_OUTPUT,"Normalized GLB exceeds supported output size.")
        blob.extend(bytes(-len(blob)%4));offset=len(blob);blob.extend(arr.tobytes())
        index=len(doc["accessors"]);view=len(doc["bufferViews"])
        doc["bufferViews"].append({"buffer":0,"byteOffset":offset,"byteLength":arr.nbytes,"target":target})
        acc={"bufferView":view,"componentType":5126 if dtype=="<f4" else 5125,"count":len(arr),"type":typ}
        if typ=="VEC3" and target==34962:
            acc.update(min=arr.min(0).tolist(),max=arr.max(0).tolist())
        doc["accessors"].append(acc)
        return index
    nt=nv=0;uncertain_normals=0;uv_channels=set();mins=np.full(3,np.inf);maxs=np.full(3,-np.inf)
    bone_labels=set()
    for i,row in enumerate(rows):
        channels,indices,reconstructed=_mesh(f,row,MAX_VERTICES-nv,MAX_TRIANGLES-nt)
        nt+=len(indices)//3;nv+=len(channels["POSITION"]);uncertain_normals+=int(reconstructed)
        mins=np.minimum(mins,channels["POSITION"].min(0));maxs=np.maximum(maxs,channels["POSITION"].max(0))
        attrs={}
        for key,arr in channels.items():
            attrs[key]=add(arr,"<f4","VEC"+str(arr.shape[1]),34962)
            if key.startswith("TEXCOORD"):uv_channels.add(key)
        prim={"attributes":attrs,"indices":add(indices,"<u4","SCALAR",34963),"material":lookup[row["section"][1]],"mode":4}
        mesh=len(doc["meshes"]);doc["meshes"].append({"name":f"Native section {i+1}","primitives":[prim]})
        bone=re.sub(r"[^a-zA-Z0-9_.-]","_",str(row["bone"]))[:100]
        bone_labels.add(bone)
        doc["scenes"][0]["nodes"].append(len(doc["nodes"]))
        doc["nodes"].append({"mesh":mesh,"name":bone or f"native_section_{i+1}","extras":{"native_rigid_binding":bone}})
    if uncertain_normals:warnings.append(f"Native normals unavailable on {uncertain_normals} section(s); geometric normals were reconstructed.")
    _require(np.isfinite(maxs-mins).all() and float(max(maxs-mins))>0,"Native drawable has no finite geometry.")
    if not uv_channels:warnings.append("No supported authored UV channels were verified.")
    doc["buffers"]=[{"byteLength":len(blob)}]
    j=json.dumps(doc,separators=(",",":"),allow_nan=False).encode("utf-8");j+=b" "*(-len(j)%4)
    blob.extend(bytes(-len(blob)%4));size=28+len(j)+len(blob)
    _require(size<=MAX_OUTPUT,"Normalized GLB exceeds supported output size.")
    result={"status":"warn","source_sha256":source_hash,"warnings":warnings,"triangles":nt,"vertices":nv,
      "materials":len(slot_ids),"textures_preserved":False,"materials_preserved":False,"native_slots_preserved":True,
      "requires_preview_confirmation":True,"dimensions":(maxs-mins).tolist(),"uv_channels":sorted(uv_channels),
      "native_binding_labels":sorted(bone_labels)}
    return struct.pack("<4sIIII",b"glTF",2,size,len(j),0x4e4f534a)+j+struct.pack("<I4s",len(blob),b"BIN"+bytes(1))+blob,result

def _prepare(source_info,path):
    target=Path(path)
    _require(target.suffix.lower()==".glb" and not target.exists() and not target.is_symlink(),
             "Choose a new .glb in the current SAV Imports session; existing files are not overwritten.")
    binary,metadata=_export(source_info)
    target.parent.mkdir(parents=True,exist_ok=True)
    fd,name=tempfile.mkstemp(prefix=".native-drawable-",dir=target.parent)
    tmp=Path(name)
    try:
        with os.fdopen(fd,"wb") as f:f.write(binary)
        if os.name=="nt":os.rename(tmp,target)
        else:os.link(tmp,target)
    finally:tmp.unlink(missing_ok=True)
    return dict(metadata,path=target,glb_path=target)

def prepare_zdr_import(source,output_glb):
    try:return _prepare(_file(source),output_glb)
    except ZdrImportError:raise
    except (ValueError,IndexError,KeyError,OverflowError,struct.error) as e:
        raise ZdrImportError("Unsupported standalone native drawable: "+str(e)[:180]) from e

def normalize_zdr(source,destination_dir):
    """Write a unique GLB under the caller's session output directory."""
    try:
        opened=_file(source)
        folder=Path(destination_dir);filename="native-drawable-"+opened[5][:16]+".glb"
        candidate=folder/filename
        if candidate.exists():candidate=folder/("native-drawable-"+opened[5][:16]+"-"+os.urandom(4).hex()+".glb")
        return _prepare(opened,candidate)
    except ZdrImportError:raise
    except (ValueError,IndexError,KeyError,OverflowError,struct.error) as e:
        raise ZdrImportError("Unsupported standalone native drawable: "+str(e)[:180]) from e
