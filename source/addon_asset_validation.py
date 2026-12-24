"""Validate user-selected, self-contained static glTF binary add-on parts."""
from pathlib import Path
from collections import Counter
import io
import json
import math
import re
import os
import stat
import struct

import numpy as np
from PIL import Image

MAX_FILE=256*1024*1024
MAX_JSON=24*1024*1024
MAX_TRIANGLES=2_000_000
MAX_VERTICES=3_000_000
MAX_IMAGE_PIXELS=32_000_000
MAX_IMAGE_PIXELS_TOTAL=210_000_000
DTYPES={5120:"i1",5121:"u1",5122:"<i2",5123:"<u2",5125:"<u4",5126:"<f4"}
ARITY={"SCALAR":1,"VEC2":2,"VEC3":3,"VEC4":4}
KINDS={"steering","spoiler","wheel","rim","tyre","seat","body"}
TEXTURE_SLOTS={"baseColorTexture","metallicRoughnessTexture","normalTexture","occlusionTexture","emissiveTexture"}
SUPPORTED_REQUIRED={"KHR_materials_unlit","KHR_texture_transform"}
IMAGE_MODES={"image/png":"PNG","image/jpeg":"JPEG"}


class Invalid(Exception):
    def __init__(self,key,message):
        self.key=key
        super().__init__(message)


def demand(value,key,message):
    if not value:raise Invalid(key,message)


def integer(value):
    return type(value) is int


def pick(seq,idx,key,label):
    demand(integer(idx) and 0<=idx<len(seq),key,f"Invalid {label} index.")
    return seq[idx]


def triples(node,key,default,n):
    a=np.asarray(node.get(key,default),dtype=float)
    demand(a.shape==(n,) and np.isfinite(a).all(),"geometry",f"Invalid node {key} transform.")
    return a


def transform(node):
    if "matrix" in node:
        demand(not any(x in node for x in ("translation","rotation","scale")),"geometry","Node defines both matrix and TRS transforms.")
        m=triples(node,"matrix",np.eye(4).flatten(),16).reshape(4,4).T
        demand(np.allclose(m[3],(0,0,0,1),atol=1e-7),"geometry","Node matrix is not an affine transform.")
        return m
    x,y,z,w=triples(node,"rotation",[0,0,0,1],4)
    norm=x*x+y*y+z*z+w*w
    demand(abs(norm-1)<.01,"geometry","Node rotation quaternion is not normalized.")
    r=np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],
                [2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],
                [2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])
    m=np.eye(4)
    m[:3,:3]=r*triples(node,"scale",[1,1,1],3)
    m[:3,3]=triples(node,"translation",[0,0,0],3)
    return m


def shape_hint(kind,dim,points):
    if kind=="body":return None,None,"Custom body attachment: position, rotation and scale are manual. No automatic mount or fit is inferred."
    width,height,length=dim
    biggest=max(dim); smallest=min(dim)
    if not biggest:return None,None,"Empty or collapsed bounds."
    if kind in {"wheel","rim","tyre","steering"}:
        thin=int(np.argmin(dim)); diameters=np.delete(dim,thin); high=max(diameters);lo=min(diameters)
        frame=["X","Y","Z"]
        if smallest<.001*high or not (.60<lo/high<=1 and smallest/high<.78):
            return None,None,"Object is not clearly a single circular assembly. Check for combined parts, a column, or display geometry."
        # Test boundary occupancy rather than accepting a flat square by bounds.
        axes=[k for k in range(3) if k!=thin]
        xy=points[:,axes];x0=(xy.min(0)+xy.max(0))/2
        q=(xy-x0)/diameters;rad=np.linalg.norm(q,axis=1)
        theta=np.arctan2(q[:,1],q[:,0])
        sectors=(np.floor((theta+np.pi)*8/(2*np.pi)).astype(int)%8)
        band=(rad>.36)&(rad<.59)
        evidence=np.bincount(sectors[band],minlength=8)
        outside=float(np.mean(rad>.63))
        if (evidence>=2).sum()<6 or outside>.13:
            return None,None,"Circular rim or tyre shape is uncertain. Inspect the highlighted geometry and fit manually."
        bounds={"wheel":(.45,.98,.65),"rim":(.28,.80,.49),"tyre":(.45,.99,.65),"steering":(.24,.50,.35)}[kind]
        target_axis=2 if kind=="steering" else 0
        orient=f"Rim plane normal is approximately {frame[thin]}; face direction is unverified."
        issue=None if thin==target_axis else f"{frame[thin]} is the likely rim normal; expected {frame[target_axis]} for this part. Confirm rotation in preview."
        nominal=high
    elif kind=="spoiler":
        cross=int(np.argmax(dim)); nominal=max(dim);bounds=(.75,2.2,1.50)
        if sorted(dim)[1]>.65*nominal or min(dim)<.006*nominal:
            return None,None,"Wing/deck shape is uncertain; confirm this is a single complete spoiler."
        core=points[:,cross]; mid=(core.min()+core.max())*.5
        if not np.any(np.abs(core-mid)<.12*nominal):
            return None,None,"The middle of the cross-car span has no geometry; this may be separate mounts or end plates, not a complete spoiler."
        orient=f"Longest axis is {'XYZ'[cross]}; leading edge and mounting feet are unverified."
        issue=None if cross==0 else "Longest axis is not X. Confirm the spoiler's across-car orientation in preview."
    else:
        bounds=(.29,.85,.50);nominal=width;orient=None;issue=None
        if not (.8<height/max(width,1e-10)<2.8 and .55<length/max(width,1e-10)<2.4):
            return None,None,"Seat proportions are uncertain. Check up/forward orientation and verify contact in preview."
    low,maxv,target=bounds
    if low<=nominal<=maxv:return None,orient,issue
    factor=target/nominal
    if not .001<=factor<=1000:
        return None,orient,"Scale is extreme. Use an explicit manual factor and verify dimensions."
    choices=[x for x in (.001,.01,.1,10.,100.,1000.) if low<=nominal*x<=maxv]
    factor=choices[0] if len(choices)==1 else factor
    message=f"Size unlike a typical {kind}; suggested {factor:.4g}x for preview only. Confirm against donor."
    if issue:message+=" "+issue
    return float(factor),orient,message


def validate_addon_glb(path,kind):
    """Return JSON-friendly pass/warn/fail results. Never mutates the input path."""
    checks=[]
    r=dict(status="fail",ready=False,summary="",checks=checks,triangles=0,dimensions=None,
           materials=0,texture_count=0,suggested_scale=None,orientation=None,complete_wheel=None)
    def add(key,status,message):
        checks.append(dict(id=key,status=status,message=message))
    stage="format"
    try:
        kind={"steering wheel":"steering","tire":"tyre","custom body attachment":"body","attachment":"body"}.get(str(kind).lower(),str(kind).lower())
        demand(kind in KINDS,"type","Select a supported add-on category.")
        s=str(path); p=Path(path)
        demand(not s.startswith(("//",chr(92)*2)) and "://" not in s and p.suffix.lower()==".glb",
               "format","Choose a local .glb file, not a URL, UNC share, or device.")
        p=p.resolve(strict=True)
        demand(not str(p).startswith(("//",chr(92)*2)) and ":" not in os.path.splitdrive(str(p))[1],
               "format","Resolved path must remain a regular local GLB, not a network share, device, or alternate stream.")
        demand(stat.S_ISREG(p.stat().st_mode),"format","Choose a regular local file.")
        with p.open("rb") as h:
            info=os.fstat(h.fileno())
            demand(stat.S_ISREG(info.st_mode),"format","Choose a regular local file.")
            demand(28<=info.st_size<=MAX_FILE,"format","GLB is empty or exceeds the 256 MiB preview limit.")
            magic,vers,total,n,t=struct.unpack("<4sIIII",h.read(20))
            demand((magic,vers,total,t)==(b"glTF",2,info.st_size,0x4e4f534a) and 0<n<=MAX_JSON and n%4==0 and n+28<=total,
                   "format","Invalid GLB 2 header or JSON chunk.")
            def reject(s):raise Invalid("format","GLB JSON contains a non-finite number.")
            d=json.loads(h.read(n),parse_constant=reject)
            bn,tag=struct.unpack("<I4s",h.read(8))
            demand(tag==b"BIN\x00" and bn%4==0 and total==28+n+bn,"format","Invalid or missing embedded BIN chunk.")
            b=h.read(bn)
            demand(len(b)==bn and h.read(1)==b"","format","GLB changed or ended while reading.")
        demand(isinstance(d,dict) and d.get("asset",{}).get("version")=="2.0","format","GLB asset version is not glTF 2.0.")
        extra=set(d.get("extensionsRequired",[]))-SUPPORTED_REQUIRED
        demand(not extra,"format","This importer does not support required extension(s): "+", ".join(sorted(extra)))
        add("format","pass","Valid glTF 2.0 binary container.")
        stage="resources"
        buffers=d.get("buffers",[]);views=d.get("bufferViews",[])
        demand(len(buffers)==1 and "uri" not in buffers[0],"resources","External or data-URI buffers are not accepted. Re-export a self-contained GLB.")
        size=buffers[0].get("byteLength")
        demand(integer(size) and size>0 and 0<=len(b)-size<=3,"resources","BIN length does not match declared buffer size.")
        for view in views:
            o=view.get("byteOffset",0);n=view.get("byteLength");stride=view.get("byteStride",0)
            demand(view.get("buffer")==0 and integer(o) and integer(n) and integer(stride) and o>=0 and n>0 and o+n<=size and (stride==0 or 4<=stride<=252 and stride%4==0),
                   "resources","Embedded buffer view is out of bounds or has an invalid stride.")
        images=d.get("images",[]);textures=d.get("textures",[]);materials=d.get("materials",[]);samplers=d.get("samplers",[])
        px=0
        for im in images:
            demand("uri" not in im,"resources","External and data-URI images are not accepted. Embed them when exporting GLB.")
            v=pick(views,im.get("bufferView"),"resources","image buffer view")
            o=v.get("byteOffset",0)
            mime=im.get("mimeType")
            demand(mime in IMAGE_MODES,"resources","Only embedded PNG and JPEG images are supported.")
            with Image.open(io.BytesIO(memoryview(b)[o:o+v["byteLength"]])) as image:
                pcount=image.width*image.height; px+=pcount
                demand(image.format==IMAGE_MODES[mime] and pcount<=MAX_IMAGE_PIXELS and px<=MAX_IMAGE_PIXELS_TOTAL,
                       "resources","Unexpected image type or texture dimensions exceed the preview limit.")
                image.verify()
        for tex in textures:
            pick(images,tex.get("source"),"resources","texture image")
            if "sampler" in tex:pick(samplers,tex["sampler"],"resources","texture sampler")
        r.update(materials=len(materials),texture_count=len(images))
        add("resources","warn" if px>64_000_000 else "pass",
            f"{len(images)} embedded images, {px/1e6:.0f} MP total; consider downsizing textures before fitting."
            if px>64_000_000 else f"Self-contained BIN; {len(images)} embedded image(s) verified.")
        stage="materials"
        used_uvs=[]
        known_extras=set()
        for mat in materials:
            refs=set()
            for x in (mat,mat.get("pbrMetallicRoughness",{})):
                for key,v in x.items():
                    if key in TEXTURE_SLOTS:
                        pick(textures,v.get("index"),"materials","material texture")
                        tx=v.get("extensions",{}).get("KHR_texture_transform",{})
                        setno=tx.get("texCoord",v.get("texCoord",0))
                        demand(integer(setno) and 0<=setno<=1,"materials","Material requests an unsupported UV set.")
                        refs.add(setno)
                        triples(tx,"offset",[0,0],2);triples(tx,"scale",[1,1],2)
                        angle=float(tx.get("rotation",0));demand(math.isfinite(angle),"materials","Texture rotation must be finite.")
                for key,n in (("baseColorFactor",4),("emissiveFactor",3)):
                    if key in x:
                        fact=triples(x,key,[1]*n,n)
                        demand(np.all((fact>=0)&(fact<=1)),"materials","Material colour factors must be between 0 and 1.")
                for key in ("metallicFactor","roughnessFactor","alphaCutoff"):
                    if key in x:
                        factor=float(x[key]);demand(math.isfinite(factor) and 0<=factor<=1,"materials","Material factor must be between 0 and 1.")
            used_uvs.append(refs)
            known_extras.update(mat.get("extensions",{}))
        outside=known_extras-{"KHR_materials_unlit"}
        add("materials","warn" if outside else "pass",
            "Optional material extensions may render differently: "+", ".join(sorted(outside)) if outside else f"{len(materials)} materials and all referenced texture slots checked.")
        stage="geometry"
        accessors=d.get("accessors",[])
        def acc(idx,arity,components):
            a=pick(accessors,idx,"geometry","accessor")
            n=a.get("count");component=a.get("componentType")
            demand(a.get("type")==arity and component in components and integer(n) and 0<n<=MAX_TRIANGLES*3 and "sparse" not in a,"geometry","Unsupported or excessive geometry accessor, or sparse data.")
            view=pick(views,a.get("bufferView"),"geometry","accessor buffer view")
            dtype=np.dtype(DTYPES[component]);item=dtype.itemsize;num=ARITY[arity];stride=view.get("byteStride",item*num)
            offset=a.get("byteOffset",0);start=offset+view.get("byteOffset",0)
            demand(integer(offset) and offset>=0 and start%item==0 and stride>=item*num and stride%item==0 and offset+(n-1)*stride+item*num<=view["byteLength"],
                   "geometry","Geometry accessor reads outside its buffer view.")
            return np.ndarray((n,num),dtype,b,start,strides=(stride,item)),a
        nodes=d.get("nodes",[]);meshes=d.get("meshes",[]);scenes=d.get("scenes",[])
        demand(len(nodes)<=20000,"geometry","Model has too many nodes for interactive preview.")
        scene=pick(scenes,d.get("scene",0),"geometry","scene")
        stack=[(idx,np.eye(4),0) for idx in scene.get("nodes",[])]
        seen=set();points=[];wheel_bounds={};lo=np.full(3,np.inf);hi=np.full(3,-np.inf);tris=verts=degenerate=prims=0;extensions=Counter()
        while stack:
            i,parent,depth=stack.pop();node=pick(nodes,i,"geometry","node")
            demand(i not in seen and depth<=128,"geometry","Scene graph contains a cycle, shared node, or excessive nesting.")
            seen.add(i);world=parent@transform(node)
            demand(np.isfinite(world).all(),"geometry","World transform is not finite.")
            stack.extend((j,world,depth+1) for j in node.get("children",[]))
            demand("skin" not in node,"geometry","Skinned geometry is not supported for rigid add-on parts.")
            if "mesh" not in node:continue
            mesh=pick(meshes,node["mesh"],"geometry","mesh")
            for prim in mesh.get("primitives",[]):
                demand(prim.get("mode",4)==4 and "targets" not in prim and not any(x in prim.get("extensions",{}) for x in ("KHR_draco_mesh_compression","EXT_meshopt_compression")),"geometry","Use uncompressed static triangle meshes without morph targets.")
                attrs=prim.get("attributes",{})
                positions,_=acc(attrs.get("POSITION"),"VEC3",{5126})
                demand(np.isfinite(positions).all(),"geometry","Model contains non-finite vertex coordinates.")
                if "indices" in prim:
                    idx,ia=acc(prim["indices"],"SCALAR",{5121,5123,5125});idx=idx.ravel()
                    demand(not ia.get("normalized") and idx.max()<len(positions),"geometry","Triangle index is outside its position array or incorrectly normalized.")
                else:idx=np.arange(len(positions),dtype=np.uint32)
                demand(len(idx)>=3 and len(idx)%3==0,"geometry","Triangle indices are incomplete.")
                tris+=len(idx)//3;verts+=len(positions);prims+=1
                demand(tris<=MAX_TRIANGLES and verts<=MAX_VERTICES and prims<=10000,"geometry","Part exceeds the 2M triangle, 3M vertex, or draw-part budget for preview.")
                for optional,arity,components in (("NORMAL","VEC3",{5126}),("TANGENT","VEC4",{5126}),("TEXCOORD_0","VEC2",{5121,5123,5126}),("TEXCOORD_1","VEC2",{5121,5123,5126})):
                    if optional in attrs:
                        coords,meta=acc(attrs[optional],arity,components)
                        demand(len(coords)==len(positions) and np.isfinite(coords).all() and (coords.dtype.kind=="f" or meta.get("normalized")),"geometry",f"Invalid {optional} vertex data.")
                if "material" in prim:
                    refs=pick(used_uvs,prim["material"],"materials","primitive material")
                    demand(all(f"TEXCOORD_{j}" in attrs for j in refs),"materials","Textured primitive is missing a required UV set.")
                    if 1 in refs:extensions["UV set 1"]+=1
                wp=positions@world[:3,:3].T+world[:3,3]
                demand(np.isfinite(wp).all(),"geometry","Transformed vertex positions are not finite.")
                used=wp[np.unique(idx)]
                if kind=="wheel":
                    mi=prim.get("material")
                    mat_name=materials[mi].get("name","") if mi is not None else ""
                    names=" ".join((mat_name,node.get("name",""),mesh.get("name",""))).lower()
                    names=re.sub(r"[^a-z0-9]+"," ",names)
                    tyre=bool(re.search(r"\b(?:tires?|tyres?|pneu[0-9]*|tread|sidewall|rubber|pzeo)\b",names))
                    rim=bool(re.search(r"\b(?:rims?[0-9]*|jante[0-9]*|spokes?|wheel face|alloy barrel)\b",names))
                    # A whole-assembly brand name mentioning both roles is not two parts.
                    if tyre!=rim:
                        role="tyre" if tyre else "rim"
                        a,c=used.min(0),used.max(0)
                        if role in wheel_bounds:
                            old_a,old_c=wheel_bounds[role];a=np.minimum(a,old_a);c=np.maximum(c,old_c)
                        wheel_bounds[role]=(a,c)
                lo=np.minimum(lo,used.min(0));hi=np.maximum(hi,used.max(0))
                points.append(used[::max(1,len(used)//3000)])
                for batch in np.array_split(idx.reshape(-1,3),max(1,(len(idx)//3+49999)//50000)):
                    tri=wp[batch]; u=tri[:,1]-tri[:,0];v=tri[:,2]-tri[:,0]
                    q=np.cross(u,v);den=np.linalg.norm(u,axis=1)*np.linalg.norm(v,axis=1)
                    degenerate+=int(np.sum(np.linalg.norm(q,axis=1)<=den*1e-10))
        demand(tris>0 and tris>degenerate and np.isfinite(hi-lo).all(),"geometry","No finite, non-degenerate triangle surface in the default scene.")
        r.update(triangles=tris,dimensions=(hi-lo).tolist())
        add("geometry","warn" if degenerate else "pass",f"{tris:,} triangles across {prims:,} draw parts."+ (f" {degenerate:,} degenerate triangles; inspect the source." if degenerate else ""))
        add("detail","warn" if tris>=120000 else "pass",
            f"{tris:,} triangles: heavy for a single attachment; consider an optimized copy." if tris>=120000 else f"{tris:,} triangles within the preview detail budget.")
        if extensions:add("uv","warn","A second UV set is used; preview and export support may differ.")
        else:add("uv","pass","Referenced UV sets exist and match the vertex count.")
        stage="fit"
        sample=np.vstack(points);sample=sample[::max(1,len(sample)//50000)]
        scale,orient,note=shape_hint(kind,hi-lo,sample)
        r.update(suggested_scale=scale,orientation=orient)
        add("fit","warn" if note else "pass",note or "Basic part proportions look plausible. Fit against the donor and confirm direction in preview.")
        if kind=="wheel":
            verified=False
            if "tyre" in wheel_bounds and "rim" in wheel_bounds:
                a,b=wheel_bounds["tyre"]; c,d2=wheel_bounds["rim"]
                tw=b-a; rw=d2-c; axis=int(np.argmin(tw))
                tr=np.delete(tw,axis); rr=np.delete(rw,axis)
                tc=(a+b)/2; rc=(c+d2)/2
                if tr.min()>0:
                    ratio=rr/tr
                    verified=bool(.78<tr.min()/tr.max() and tw[axis]<.75*tr.max()
                                  and np.all((.45<ratio)&(ratio<1.05))
                                  and np.linalg.norm(np.delete(tc-rc,axis))<.12*tr.max())
            r["complete_wheel"]=True if verified else None
            add("complete-wheel","pass" if verified else "warn",
                "Separate concentric rim and tyre geometry detected. They will be fitted as one assembly."
                if verified else "A complete matched rim + tyre set cannot be verified automatically. A standalone rim or tyre is not a complete wheel; visually confirm both before attaching.")
        if d.get("animations"):add("motion","warn","Source animations are not carried over; the attachment is treated as static geometry.")
        r["status"]="warn" if any(c["status"]=="warn" for c in checks) else "pass"
        r["ready"]=True
        r["summary"]="Ready for preview with warnings." if r["status"]=="warn" else "Passed structural checks. Donor fit has not been verified."
    except Invalid as e:
        add(e.key,"fail",str(e));r["summary"]=str(e)
    except (OSError,ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError,RecursionError,SyntaxError,Image.DecompressionBombError,struct.error) as e:
        msg=f"Could not validate {stage}: "+str(e)[:160]
        add(stage,"fail",msg);r["summary"]=msg
    return r
