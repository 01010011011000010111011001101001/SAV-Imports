"""Conservative binary, static triangle FBX importer; never opens external assets."""
from collections import namedtuple
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import struct
import tempfile
import zlib

import numpy as np
from PIL import Image

Node=namedtuple("Node","name args children")
MAX_FILE=128*1024**2
MAX_ARRAY=96*1024**2
MAX_ALL_ARRAYS=240*1024**2
MAX_POLYS=600_000
MAX_NODES=15000
MAX_PIXELS=210_000_000
SIGNATURE=b"Kaydara FBX Binary  "+bytes((0,26,0))
KINDS={"LimbNode","Root","Camera","Light","Skeleton"}
MAPS={"DiffuseColor","NormalMap","ShininessExponent","ReflectionFactor"}
WHEEL_ALIASES={
 "fl wheel":"lf","fr wheel":"rf","bl wheel":"lr","br wheel":"rr","rl wheel":"lr","rr wheel":"rr",
 "front left wheel":"lf","front right wheel":"rf","rear left wheel":"lr","rear right wheel":"rr",
 "wheel front left":"lf","wheel front right":"rf","wheel rear left":"lr","wheel rear right":"rr",
 "wheel lf":"lf","wheel rf":"rf","wheel lr":"lr","wheel rr":"rr",
}
WHEEL_NAMES={"lf":"wheel_front_left","rf":"wheel_front_right","lr":"wheel_rear_left","rr":"wheel_rear_right"}

class FbxImportError(ValueError):pass

def demand(flag,message):
    if not flag:raise FbxImportError(message)

def _parse(b):
    demand(40<=len(b)<=MAX_FILE and b[:23]==SIGNATURE,"Only supported binary FBX files are accepted (not ASCII).")
    version=struct.unpack_from("<I",b,23)[0]
    demand(7400<=version<=7700,"Unsupported binary FBX version; use FBX 7.4–7.7 or export GLB.")
    fmt=struct.Struct("<QQQB" if version>=7500 else "<IIIB")
    totals=[0,0]
    def nodes(pos,stop,depth=0):
        demand(depth<=40,"FBX nesting exceeds preview limit.")
        out=[]
        while pos+fmt.size<=stop:
            end,n,prop_len,k=fmt.unpack_from(b,pos);pos+=fmt.size
            if not end:
                demand(n==prop_len==k==0,"Invalid FBX null record.")
                return out
            totals[0]+=1
            demand(totals[0]<=MAX_NODES and 0<k<=255 and n<=2048 and pos+k<=end<=stop and pos+k+prop_len<=end,"Invalid or oversized FBX node record.")
            name=b[pos:pos+k].decode("ascii");pos+=k;pstop=pos+prop_len;args=[]
            def need(count):
                demand(0<=count<=pstop-pos,"Truncated FBX property.")
            for _ in range(n):
                need(1);tag=chr(b[pos]);pos+=1
                scalar={"C":"B","Y":"h","I":"i","L":"q","F":"f","D":"d"}.get(tag)
                if scalar:
                    q=struct.Struct("<"+scalar);need(q.size)
                    args.append(q.unpack_from(b,pos)[0]);pos+=q.size
                elif tag in "SR":
                    need(4);l=struct.unpack_from("<I",b,pos)[0];pos+=4
                    need(l);demand(l<=(8*1024**2 if tag=="S" else MAX_ARRAY),"Oversized FBX blob/string.")
                    data=b[pos:pos+l];pos+=l
                    args.append(data.decode("utf8","replace") if tag=="S" else data)
                elif tag in "bcilfd":
                    need(12);count,encoding,size=struct.unpack_from("<III",b,pos);pos+=12
                    dt=np.dtype(dict(b="u1",c="i1",i="<i4",l="<i8",f="<f4",d="<f8")[tag]);expected=count*dt.itemsize
                    totals[1]+=expected
                    demand(expected<=MAX_ARRAY and totals[1]<=MAX_ALL_ARRAYS,"FBX decoded arrays exceed preview budget.")
                    need(size);data=b[pos:pos+size];pos+=size
                    if encoding:
                        demand(encoding==1,"Unsupported FBX array compression.")
                        obj=zlib.decompressobj();data=obj.decompress(data,expected+1)
                        demand(obj.eof and not obj.unused_data and not obj.unconsumed_tail,"Invalid FBX compressed array.")
                    demand(len(data)==expected,"FBX array length does not match its declaration.")
                    args.append(np.frombuffer(data,dtype=dt))
                else:raise FbxImportError("Unrecognized FBX property type.")
            demand(pos==pstop,"FBX property block length mismatch.")
            out.append(Node(name,args,nodes(pos,end,depth+1)));pos=end
        demand(pos==stop,"Truncated FBX node sequence.")
        return out
    result=nodes(27,len(b))
    return result,version

def _kids(n,key):return [c for c in n.children if c.name==key]
def _child(n,key):
    found=_kids(n,key);demand(len(found)==1,"Missing or ambiguous FBX "+key+" node.")
    return found[0]
def _value(n,key):return _child(n,key).args[0]
def _props(n):return {p.args[0]:p.args[4:] for h in _kids(n,"Properties70") for p in _kids(h,"P")}
def _name(n):
    value=n.args[1].split(chr(0),1)[0].strip()
    value=re.split(r"[\/]",value)[-1]
    return "".join(c for c in value if ord(c)>=32)[:120] or n.name

def _axis_settings(n):
    p=_props(n)
    up,sgn=int(p.get("UpAxis",[1])[0]),int(p.get("UpAxisSign",[1])[0])
    coord_sign=int(p.get("CoordAxisSign",[1])[0])
    demand((up,sgn) in {(1,1),(2,1)} and coord_sign==1,
           "Unsupported source axes; re-export as right-handed Y-up or Z-up GLB.")
    base=np.eye(3) if up==1 else np.array([[1,0,0],[0,0,1],[0,-1,0.]])
    cm=float(p.get("UnitScaleFactor",[1.])[0])
    demand(math.isfinite(cm) and .0001<=cm<=10000.,"Invalid FBX units.")
    return base,cm/100.

def _transform(n):
    p=_props(n)
    for k in ("PreRotation","PostRotation","RotationPivot","RotationOffset","ScalingPivot","ScalingOffset",
              "GeometricTranslation","GeometricRotation"):
        demand(k not in p or p[k]==[0,0,0],"FBX pivots and pre/post/geometric transforms are unsupported; bake transforms first.")
    demand(p.get("GeometricScaling",[1,1,1])==[1,1,1] and p.get("RotationOrder",[0])==[0] and p.get("InheritType",[1]) in ([0],[1]),
           "Unsupported FBX inheritance, scaling mode, or rotation order.")
    t,r,s=[np.asarray(p.get(k,val),dtype=float) for k,val in (("Lcl Translation",[0,0,0]),("Lcl Rotation",[0,0,0]),("Lcl Scaling",[1,1,1]))]
    demand(all(x.shape==(3,) and np.isfinite(x).all() for x in (t,r,s)) and min(s)>0,
           "Unsupported mirrored, zero, or invalid FBX node transform.")
    x,y,z=np.deg2rad(r)
    a,b=np.cos(x),np.sin(x);rx=np.array([[1,0,0],[0,a,-b],[0,b,a]])
    a,b=np.cos(y),np.sin(y);ry=np.array([[a,0,b],[0,1,0],[-b,0,a]])
    a,b=np.cos(z),np.sin(z);rz=np.array([[a,-b,0],[b,a,0],[0,0,1]])
    out=np.eye(4);out[:3,:3]=(rz@ry@rx)*s;out[:3,3]=t
    return out

def _wheel_label(label):return WHEEL_ALIASES.get(" ".join(re.findall("[a-z]+",label.lower())))

def _convert(blob_in,digest):
    roots,version=_parse(blob_in)
    roots={n.name:n for n in roots}
    demand(all(x in roots for x in ("Objects","Connections","GlobalSettings")),"FBX is missing its scene or units.")
    base,metres=_axis_settings(roots["GlobalSettings"])
    obj={}
    for x in roots["Objects"].children:
        demand(len(x.args)>=3 and type(x.args[0]) is int and x.args[0] not in obj,"Invalid or duplicate FBX object.")
        demand(x.name in {"Geometry","Model","Material","Texture","Video"},
               "This FBX uses rigs, animation, or an unsupported object type; export static mesh GLB.")
        obj[x.args[0]]=x
    con=[x.args for x in roots["Connections"].children if x.name=="C"]
    demand(len(con)<=60000 and all(len(x) in (3,4) and x[0] in ("OO","OP") and x[1] in obj and (x[2] in obj or x[2]==0) for x in con),
           "Invalid FBX connection graph.")
    related={}
    texture_rel={}
    for tag,child,parent,*key in con:
        if tag=="OO":
            related.setdefault((parent,obj[child].name),{})[child]=True
        elif obj[child].name=="Texture" and parent in obj and obj[parent].name=="Material":
            demand(len(key)==1 and key[0] in MAPS,"Unsupported material texture mapping; export GLB with embedded PBR textures.")
            d=texture_rel.setdefault(parent,{})
            demand(key[0] not in d or d[key[0]]==child,"Multiple layers in an FBX texture slot are unsupported.")
            d[key[0]]=child
        else:
            raise FbxImportError("Unsupported FBX property connection.")
    def children(parent,kind):return list(related.get((parent,kind),{}))
    models={i:n for i,n in obj.items() if n.name=="Model"}
    parents={}
    for (parent,kind),kids in related.items():
        if kind!="Model":continue
        demand(parent==0 or parent in models,"Unsupported model hierarchy.")
        for i in kids:
            demand(i not in parents or parents[i]==parent,"FBX instances with multiple parents are unsupported.")
            parents[i]=parent
    worlds={}
    def world(i,seen=None):
        if i in worlds:return worlds[i]
        seen=set() if seen is None else seen
        demand(i in parents and i not in seen and len(seen)<32,"FBX scene is cyclic or has no explicit root.")
        seen.add(i); local=_transform(models[i]); par=parents[i]
        if par:
            pw=world(par,seen)
            s=np.linalg.norm(pw[:3,:3],axis=0)
            demand(np.ptp(s)<1e-6*max(s),"Nonuniform scaling inherited by a child needs a baked transform.")
            local=pw@local
        demand(np.isfinite(local).all(),"FBX transform overflow.")
        worlds[i]=local;return local

    temp=[];nb=0
    for i,n in models.items():
        demand(n.args[2] in ("Mesh","Null") and n.args[2] not in KINDS,"Only static FBX mesh and empty transform nodes are supported.")
        m=world(i);g=children(i,"Geometry")
        if not g:
            demand(n.args[2]=="Null","Missing geometry for FBX mesh.")
            continue
        demand(len(g)==1 and n.args[2]=="Mesh","Multiple FBX meshes per node are unsupported.")
        g=obj[g[0]];demand(g.args[2]=="Mesh","Non-mesh FBX geometry is unsupported.")
        xyz=_value(g,"Vertices").reshape(-1,3);pi=_value(g,"PolygonVertexIndex")
        demand(len(pi)%3==0 and len(pi)>0 and np.all(pi[2::3]<0) and np.all(pi[0::3]>=0) and np.all(pi[1::3]>=0),
               "Only triangulated FBX meshes are supported; triangulate before export.")
        nb+=len(pi)//3;demand(nb<=MAX_POLYS,"FBX triangle count exceeds 600,000.")
        cv=np.where(pi<0,-pi.astype(np.int64)-1,pi.astype(np.int64))
        demand(np.isfinite(xyz).all() and cv.min()>=0 and cv.max()<len(xyz),"Invalid FBX geometry index or coordinates.")
        pos=(xyz@m[:3,:3].T+m[:3,3])@base.T*metres
        demand(np.isfinite(pos).all() and np.max(abs(pos))<1e6,"FBX model coordinates exceed preview range.")
        norm=_child(g,"LayerElementNormal")
        demand(_value(norm,"MappingInformationType")=="ByPolygonVertex" and _value(norm,"ReferenceInformationType")=="Direct",
               "Unsupported FBX normal mapping; bake per-corner normals or export GLB.")
        normals=_value(norm,"Normals").reshape(-1,3)
        demand(len(normals)==len(pi) and np.isfinite(normals).all(),"Invalid authored FBX normals.")
        normals=normals@np.linalg.inv(m[:3,:3])@base.T
        lens=np.linalg.norm(normals,axis=1)
        demand(np.isfinite(lens).all() and lens.min()>1e-9,"Invalid transformed FBX normals.")
        normals/=lens[:,None]
        uv_layers=_kids(g,"LayerElementUV")
        demand(len(uv_layers)<=1,"Multiple FBX UV layers are unsupported in this importer.")
        uv_values=None;uv_idx=None
        if uv_layers:
            uv=uv_layers[0]
            demand(_value(uv,"MappingInformationType")=="ByPolygonVertex" and _value(uv,"ReferenceInformationType") in ("IndexToDirect","Direct"),
                   "Unsupported FBX UV mapping.")
            uv_values=_value(uv,"UV").reshape(-1,2).copy()
            uv_idx=_value(uv,"UVIndex") if _value(uv,"ReferenceInformationType")=="IndexToDirect" else np.arange(len(uv_values))
            demand(len(uv_idx)==len(pi) and uv_idx.min()>=0 and uv_idx.max()<len(uv_values) and np.isfinite(uv_values).all(),"Invalid authored FBX UVs.")
            uv_values[:,1]=1.-uv_values[:,1]
        matids=children(i,"Material")
        mat_layer=_kids(g,"LayerElementMaterial")
        demand(len(mat_layer)<=1,"Multiple FBX material layers are unsupported.")
        if mat_layer:
            lay=mat_layer[0];assign=_value(lay,"Materials")
            mode=_value(lay,"MappingInformationType")
            if mode=="AllSame":
                demand(len(assign)==1,"Invalid all-same FBX material table.")
                assign=np.full(len(pi)//3,assign[0],dtype=int)
            else:demand(mode=="ByPolygon","Unsupported FBX material assignment.")
            demand(matids and len(assign)==len(pi)//3 and assign.min()>=0 and assign.max()<len(matids),"FBX material index out of bounds.")
        else:
            demand(len(matids)<=1,"Ambiguous FBX material assignment.")
            assign=np.zeros(len(pi)//3,dtype=int)
        temp.append((_name(n),_name(g),pos,cv,normals,uv_values,uv_idx,matids,assign))
    demand(temp,"FBX contains no supported triangle meshes.")
    warnings=["Static binary FBX preview. Legacy Phong colors and maps were converted to glTF PBR; specular, transparency and light appearance can differ.",
              "Independent parts are preserved, but no hinges, animations or moving parts are inferred."]
    # Do not guess rotation from a model name or convert model dimensions by
    # heuristics. Use only four mutually consistent named wheel positions.
    named={}
    for name,_,pos,*_ in temp:
        corner=_wheel_label(name)
        if corner and corner not in named:named[corner]=(pos.min(0)+pos.max(0))/2
        elif corner:named[corner]=None
    axis=np.eye(3);offset=np.zeros(3);verified=False
    if set(named)==set(WHEEL_NAMES) and all(x is not None for x in named.values()):
        lf,rf,lr,rr=[named[k] for k in ("lf","rf","lr","rr")]
        span=(rf+rr-lf-lr)/2; front=(lf+rf-lr-rr)/2
        if np.linalg.norm(span)>0 and np.linalg.norm(front)>0:
            x=span/np.linalg.norm(span);z=-front/np.linalg.norm(front);y=np.array([0.,1.,0.])
            matrix=np.column_stack((x,y,z))
            if abs(x[1])<.05 and abs(z[1])<.05 and abs(x@z)<.05 and np.linalg.det(matrix)>.97:
                x[1]=0;x/=np.linalg.norm(x);z=np.cross(x,y)
                axis=np.stack((x,y,z));offset=-(lf+rf+lr+rr)/4@axis.T
                offset[1]=-min(float(t[2][:,1].min()) for t in temp)
                verified=True
    if not verified:warnings.append("No reliable four-wheel orientation evidence; source heading retained after up-axis conversion.")

    blob=bytearray()
    doc={"asset":{"version":"2.0","generator":"SAV Imports binary FBX static preview",
                  "extras":{"source_sha256":digest,"original_fbx_version":version,"car_axes_verified":verified}},
         "scene":0,"scenes":[{"nodes":[]}],"nodes":[],"meshes":[],"materials":[],"accessors":[],"bufferViews":[]}
    def append(data,target=None):
        demand(len(blob)+len(data)+4<MAX_FILE,"Converted GLB exceeds preview budget.")
        blob.extend(bytes(-len(blob)%4));i=len(doc["bufferViews"])
        q={"buffer":0,"byteOffset":len(blob),"byteLength":len(data)}
        if target:q["target"]=target
        doc["bufferViews"].append(q);blob.extend(data);return i
    def access(v,k):
        a=np.ascontiguousarray(v,dtype="<u4" if k=="index" else "<f4")
        i=len(doc["accessors"]);view=append(a.tobytes(),34963 if k=="index" else 34962)
        row={"bufferView":view,"componentType":5125 if k=="index" else 5126,"count":len(a),
             "type":"SCALAR" if k=="index" else "VEC"+str(a.shape[1])}
        if k=="POSITION":row.update(min=a.min(0).tolist(),max=a.max(0).tolist())
        doc["accessors"].append(row);return i
    px=0;images={}
    def embed(i,name,pixels):
        nonlocal px
        demand(isinstance(pixels,bytes) and 0<len(pixels)<=32*1024**2,"FBX texture is empty or too large.")
        with Image.open(io.BytesIO(pixels)) as image:
            mime={"PNG":"image/png","JPEG":"image/jpeg"}.get(image.format)
            count=image.width*image.height;px+=count
            demand(mime and count<=32_000_000 and px<=MAX_PIXELS and not getattr(image,"is_animated",False),"Unsupported embedded image type or texture budget.")
            size=image.size;image.verify()
        lst=doc.setdefault("images",[]);j=len(lst)
        lst.append({"name":name,"bufferView":append(pixels),"mimeType":mime})
        doc.setdefault("textures",[]).append({"name":name,"source":j})
        images[i]=(j,pixels,size,name)
        return j
    material_ids={};original_images=0;maps=0
    for i,n in obj.items():
        if n.name!="Video":continue
        parts=_kids(n,"Content")
        if not parts:continue
        demand(len(parts)==1 and len(parts[0].args)==1,"Unsupported FBX image blob.")
        embed(i,_name(n),parts[0].args[0]);original_images+=1
    for i,n in obj.items():
        if n.name!="Material":continue
        name=_name(n);p=_props(n)
        def value(k,default):return (p.get(k) or [default])[0]
        def unit(x):
            x=float(x);demand(math.isfinite(x),"Non-finite material value.")
            return float(np.clip(x,0,1))
        color=p.get("DiffuseColor",[.8,.8,.8])
        demand(len(color)==3,"Invalid FBX material diffuse color.")
        alpha=unit(value("Opacity",1.-unit(value("TransparencyFactor",0.))))
        shiny=float(value("ShininessExponent",25.))
        demand(math.isfinite(shiny),"Invalid FBX shininess.")
        rough=float(np.clip(math.sqrt(2/(max(0,shiny)+2)),.1,1.))
        pbr={"baseColorFactor":[*(unit(c) for c in color),alpha],"roughnessFactor":rough,
             "metallicFactor":unit(value("ReflectionFactor",0.))}
        mat={"name":name,"pbrMetallicRoughness":pbr,"extras":{"converted_phong":True}}
        channels={};names={}
        for key,child in texture_rel.get(i,{}).items():
            t=obj[child];keys=children(child,"Video")
            if not keys:
                media=_kids(t,"Media")
                keys=[i for i,n in obj.items() if n.name=="Video" and media and n.args[1]==media[0].args[0]]
            demand(len(keys)==1 and keys[0] in images,"FBX references an external or missing texture. Re-export with embedded JPEG/PNG images.")
            j,_,_,label=images[keys[0]];channels[key]=keys[0];names[key]=label;maps+=1
            if key=="DiffuseColor":pbr["baseColorTexture"]={"index":j};pbr["baseColorFactor"]=[1.,1.,1.,alpha]
            if key=="NormalMap":mat["normalTexture"]={"index":j}
        if "ShininessExponent" in channels or "ReflectionFactor" in channels:
            rg=images.get(channels.get("ShininessExponent"));mg=images.get(channels.get("ReflectionFactor"));size=(rg or mg)[2]
            demand(not rg or not mg or rg[2]==mg[2],"FBX roughness and metal maps have incompatible dimensions.")
            def grayscale(item,fallback):
                if not item:return Image.new("L",size,round(fallback*255))
                with Image.open(io.BytesIO(item[1])) as image:return image.convert("L")
            out=io.BytesIO()
            Image.merge("RGB",(Image.new("L",size,255),grayscale(rg,rough),grayscale(mg,pbr["metallicFactor"]))).save(out,"PNG",optimize=True)
            pbr.update(metallicRoughnessTexture={"index":embed(("mr",i),name+" - roughness + metallic",out.getvalue())},
                       metallicFactor=1.,roughnessFactor=1.)
        if "EmissiveColor" in p:
            demand(len(p["EmissiveColor"])==3,"Invalid FBX emissive color.")
            mat["emissiveFactor"]=[unit(c) for c in p["EmissiveColor"]]
        if alpha<.999:mat.update(alphaMode="BLEND",doubleSided=True)
        if names:mat["extras"]["original_map_names"]=names
        material_ids[i]=len(doc["materials"]);doc["materials"].append(mat)
    lo=np.full(3,np.inf);hi=np.full(3,-np.inf)
    for name,geometry,pos,cv,nrm,uv_values,uv_idx,matids,assign in temp:
        pos=pos@axis.T;nrm=nrm@axis.T
        lo=np.minimum(lo,pos.min(0));hi=np.maximum(hi,pos.max(0))
        primitives=[]
        for mi in np.unique(assign):
            face_ids=np.flatnonzero(assign==mi)
            loc=(face_ids[:,None]*3+np.arange(3)).reshape(-1)
            def build_key():
                cols=[("p","<u4"),("nx","<f4"),("ny","<f4"),("nz","<f4")]
                if uv_idx is not None:cols.append(("uv","<u4"))
                key=np.empty(len(loc),dtype=cols)
                key["p"]=cv[loc];key["nx"],key["ny"],key["nz"]=nrm[loc].T
                if uv_idx is not None:key["uv"]=uv_idx[loc]
                return key
            _,unique,remap=np.unique(build_key(),return_index=True,return_inverse=True)
            ids=loc[unique]
            att={"POSITION":access(pos[cv[ids]],"POSITION"),"NORMAL":access(nrm[ids],"NORMAL")}
            if uv_idx is not None:att["TEXCOORD_0"]=access(uv_values[uv_idx[ids]],"TEXCOORD")
            primitive={"attributes":att,"indices":access(remap.reshape(-1),"index"),"mode":4}
            if matids:
                mi=material_ids[matids[int(mi)]];mat=doc["materials"][mi]
                demand(uv_idx is not None or not mat["extras"].get("original_map_names"),"Textured FBX mesh has no supported UV set.")
                primitive["material"]=mi
            primitives.append(primitive)
        j=len(doc["nodes"]);doc["scenes"][0]["nodes"].append(j)
        doc["nodes"].append({"name":WHEEL_NAMES.get(_wheel_label(name),name),"mesh":len(doc["meshes"]),
                             "translation":offset.tolist(),"extras":{"source_node_name":name}})
        doc["meshes"].append({"name":name,"primitives":primitives,"extras":{"source_geometry_name":geometry}})
    doc["buffers"]=[{"byteLength":len(blob)}]
    j=json.dumps(doc,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode()
    j+=b" "*(-len(j)%4);blob.extend(bytes(-len(blob)%4));size=28+len(j)+len(blob)
    demand(size<=MAX_FILE,"Converted GLB exceeds preview budget.")
    out=struct.pack("<4sIIII",b"glTF",2,size,len(j),0x4e4f534a)+j+struct.pack("<I4s",len(blob),b"BIN"+bytes(1))+blob
    return out,dict(status="warn",source_sha256=digest,triangles=nb,materials=len(doc["materials"]),
        texture_count=original_images,mapped_texture_connections=maps,total_glb_images=len(images),textures_preserved=True,
        materials_preserved=False,dimensions=(hi-lo).tolist(),warnings=warnings,
        requires_preview_confirmation=True,verified_vehicle_axes=verified)

def _read(source):
    p=Path(source);raw=str(p)
    demand(p.suffix.lower()==".fbx" and not raw.startswith(("//",chr(92)*2)) and "://" not in raw,"Choose a local .fbx file.")
    p=p.resolve(strict=True)
    demand(not str(p).startswith(("//",chr(92)*2)) and ":" not in os.path.splitdrive(str(p))[1] and stat.S_ISREG(p.stat().st_mode),
           "FBX must resolve to a regular local file.")
    with p.open("rb") as stream:b=stream.read(MAX_FILE+1)
    demand(len(b)<=MAX_FILE,"Local FBX exceeds 128 MiB preview limit.")
    return b,hashlib.sha256(b).hexdigest()

def _output(b,sha,path):
    dest=Path(path)
    demand(dest.suffix.lower()==".glb" and not dest.exists() and not dest.is_symlink(),
           "Choose a new .glb in the session output folder; original files are not overwritten.")
    binary,result=_convert(b,sha)
    dest.parent.mkdir(parents=True,exist_ok=True)
    fd,tmp=tempfile.mkstemp(prefix=".fbx-glb-",dir=dest.parent);tmp=Path(tmp)
    try:
        with os.fdopen(fd,"wb") as stream:stream.write(binary)
        if os.name=="nt":os.rename(tmp,dest)
        else:os.link(tmp,dest)
    finally:tmp.unlink(missing_ok=True)
    return dict(result,path=dest,glb_path=dest)

_FAIL=(UnicodeError,ValueError,TypeError,KeyError,IndexError,struct.error,zlib.error,np.linalg.LinAlgError,Image.DecompressionBombError)

def prepare_fbx_import(source,output_glb):
    try:return _output(*_read(source),output_glb)
    except FbxImportError:raise
    except _FAIL as e:raise FbxImportError("Unsupported or damaged binary static FBX: "+str(e)[:180]) from e

def normalize_fbx(source,destination_dir):
    try:
        b,sha=_read(source); dest=Path(destination_dir)/("static-fbx-"+sha[:16]+".glb")
        if dest.exists():dest=dest.with_name(dest.stem+"-"+os.urandom(4).hex()+".glb")
        return _output(b,sha,dest)
    except FbxImportError:raise
    except _FAIL as e:raise FbxImportError("Unsupported or damaged binary static FBX: "+str(e)[:180]) from e
