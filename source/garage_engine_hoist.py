"""Static, preview-only engine removal station, meters, Y-up, front +Z."""
from functools import lru_cache
from pathlib import Path
import copy, hashlib, io, json, math, struct, os
from collections import defaultdict
import numpy as np
from PIL import Image
from garage_photoprops import _access, _affine, _Append, _rotation, _unit
from garage_room_maps import room_maps, room_uv
from garage_scene import Workshop

ASSET=Path(__file__).resolve().parent/"assets"/"engine_hoist"/"v8.glb"
SOURCE="https://mint.gg/free-3d-models/v8-engine-block"
HARDWARE="https://www.harborfreight.com/2-ton-capacity-asme-pase-certified-foldable-shop-crane-58755.html"
GROUP="engine_hoist"
IGNITION=ASSET.with_name("ignition-v8.glb")
IGNITION_SOURCE="https://github.com/Berkay2002/ignition-lab"
LOCAL_RESERVATION=(1.25,1.98,1.80)
NVIDIA_V8=ASSET.with_name("nvidia-v8.glb")
NVIDIA_SOURCE="https://huggingface.co/datasets/nvidia/simready-assets/tree/main/engineAssembly_v8_engine_a01"
NVIDIA_SHA256="576864277c15f22a927b25cba5f822e58296b33490772965fb5e56de71b1e06e"
# Two real measured steel surfaces on the NVIDIA heads; removable lifting
# brackets meet their surfaces rather than inventing an original cast lift eye.
# (local mounting point, dogleg bend, lifting eye) in metres.
NVIDIA_MOUNTS=(
    ((-.2939976,1.03792539,.08174655),(-.360,1.089,.08174655),(-.355,1.230,.08174655)),
    ((.23334041,1.10097537,.50796747),(.357,1.150,.50796747),(.355,1.250,.50796747)),
)

@lru_cache(maxsize=1)
def _nvidia_engine():
    import sys
    from sav_imports import FORGE
    for sub in ("compiler","studio"):
        directory=str(FORGE/sub)
        if directory not in sys.path:sys.path.insert(0,directory)
    from glb_geometry import read_geometry_source
    from viewport import scene
    if hashlib.sha256(NVIDIA_V8.read_bytes()).hexdigest()!=NVIDIA_SHA256:
        raise ValueError("NVIDIA V8 visual asset checksum mismatch")
    doc,blob=read_geometry_source(NVIDIA_V8)
    frame=[];p,extent=scene(doc,blob,{},0,frame=frame)
    lo,hi=np.asarray(frame,dtype=float)
    R=_rotation("y",-90)
    factor=float(np.max(extent))/3.1
    centre=np.array([0.,.65+(hi[1]-lo[1])*.4,.30]) # sump bottom .65
    rows=[]
    for (_,mat,v,n,ix),(attrs,matx) in zip(p,p.source):
        xyz=(np.asarray(v,dtype=float)*factor)@R.T*.8+centre
        normal=_unit(np.asarray(n,dtype=float)@R.T)
        uv=_access(doc,(blob,),attrs["TEXCOORD_0"])
        rows.append((mat,xyz,normal,ix,uv))
    assert sum(len(row[3])//3 for row in rows)==958765
    assert len(doc["materials"])==20
    return doc,blob,rows

def _emit_nvidia(app,emit,source=None):
    from garage_installed import _merge_payload
    d,b,rows=_nvidia_engine() if source is None else source
    aligned=(len(app.binary)+3)&~3
    pending,offsets,counts=_merge_payload(app.doc,d,aligned,len(b))
    app.binary.extend(b"\0"*(aligned-len(app.binary)));app.binary.extend(b)
    for key,values in pending.items():app.doc.setdefault(key,[]).extend(values)
    for mat,xyz,n,ix,uv in rows:emit(mat+offsets["materials"],xyz,n,ix,uv)


@lru_cache(maxsize=1)
def _engine():
    raw=ASSET.read_bytes()
    magic,ver,size,n,kind=struct.unpack_from("<4sIIII",raw)
    if (magic,ver,size,kind)!=(b"glTF",2,len(raw),0x4E4F534A):
        raise ValueError("Invalid licensed engine GLB")
    d=json.loads(raw[20:20+n])
    buflen,typ=struct.unpack_from("<II",raw,20+n)
    if typ!=0x004E4942 or (28+n+buflen)!=len(raw):
        raise ValueError("Invalid engine GLB data")
    b=raw[28+n:]
    p=d["meshes"][0]["primitives"][0]
    a=p["attributes"]
    v=_access(d,(b,),a["POSITION"])
    norm=_access(d,(b,),a["NORMAL"])
    uv=_access(d,(b,),a["TEXCOORD_0"])
    faces=_access(d,(b,),p["indices"]).reshape(-1,3)
    # Remove the generated model's display plinth. The lowest source
    # band is the disc and pedestal; exclude faces that contain any of its vertices.
    faces=faces[np.min(v[faces,1],axis=1)>-.605]
    used,new=np.unique(faces,return_inverse=True)
    v=v[used].copy();v[:,1]-=v[:,1].min()
    v*=.45;v+=(0,.53,.30)
    return d,b,v,norm[used],uv[used],new.astype("u4")


@lru_cache(maxsize=1)
def _ignition():
    raw=IGNITION.read_bytes()
    magic,ver,size,n,kind=struct.unpack_from("<4sIIII",raw)
    if (magic,ver,size,kind)!=(b"glTF",2,len(raw),0x4E4F534A):
        raise ValueError("Invalid Ignition Lab GLB")
    d=json.loads(raw[20:20+n]);buf=raw[28+n:]
    baked=defaultdict(list); cache={}
    # Keep every visible assembly subsystem but omit geometry wholly enclosed
    # by the assembled parts. This is a static prop, not a cutaway.
    hidden=("Main bearing","Piston & rod","Camshaft","Cross-plane crankshaft",
            "Oil pickup & windage tray","Timing chain & sprockets","Valve gear")
    R=_rotation("y",180)
    def category(name,idx):
        if ("Serpentine belt" in name or ("Ignition coil" in name and idx in (2,9))):
            return "rubber"
        if "exhaust" in name.lower() or "Header flange" in name:
            return "headers"
        if idx in (3,11):return "oxide"
        if idx in (20,25):return "ceramic"
        if idx in (10,13,16,19,21,23):return "black"
        if idx in (2,6,7,24):return "rubber"
        if idx in (1,18,22):return "machined"
        if idx in (5,9):return "brackets"
        return "cast"
    for i in d["scenes"][d.get("scene",0)]["nodes"]:
        node=d["nodes"][i];name=node["name"]
        if name.startswith(hidden):continue
        m=_affine(node)
        for j,p in enumerate(d["meshes"][node["mesh"]]["primitives"]):
            key=(node["mesh"],j)
            if key not in cache:
                a=p["attributes"]
                cache[key]=(_access(d,(buf,),a["POSITION"]),_access(d,(buf,),a["NORMAL"]),_access(d,(buf,),p["indices"]).ravel())
            v,n,ix=cache[key]
            v=(v@m[:3,:3].T+m[:3,3])@R.T*1.16+np.array([0.,.876,.325])
            n=_unit((n@np.linalg.inv(m[:3,:3]))@R.T)
            if np.linalg.det(m[:3,:3])<0:
                ix=ix.reshape(-1,3)[:,[0,2,1]].reshape(-1)
            baked[category(name,p["material"])].append((v.astype("f4"),n.astype("f4"),ix.astype("u4")))
    out={}
    for group,batches in baked.items():
        offsets=np.cumsum([0]+[len(v) for v,n,i in batches[:-1]],dtype=np.uint32)
        out[group]=(np.vstack([x[0] for x in batches]),np.vstack([x[1] for x in batches]),
                    np.concatenate([x[2]+off for x,off in zip(batches,offsets)]))
    return out

def _emit_ignition(app,emit):
    maps=room_maps("steel")
    refs={}
    # Preserve the scanned micro-surface as a light normal perturbation, but
    # let each true mechanical part keep its own physically appropriate alloy.
    rms=Image.open(io.BytesIO(maps["arm"])).convert("RGB")
    rms.thumbnail((512,512),Image.Resampling.LANCZOS)
    gray=np.array(rms)
    # GL roughness channel: satin and diffuse, not mirror. Metallic channel
    # unity here so the scalar in each actual material controls the finish.
    pack=np.ones_like(gray)*255;pack[:,:,1]=np.maximum(gray[:,:,1],190)
    nor=Image.open(io.BytesIO(maps["normal"])).convert("RGB")
    nor.thumbnail((512,512),Image.Resampling.LANCZOS)
    for key,im in (("arm",Image.fromarray(pack)),("normal",nor)):
        bio=io.BytesIO();im.save(bio,format="PNG")
        imgs=app.doc.setdefault("images",[])
        imgs.append({"name":"Photo microtexture "+key,"mimeType":"image/png","bufferView":app.view(bio.getvalue())})
        textures=app.doc.setdefault("textures",[])
        refs[key]=len(textures);textures.append({"source":len(imgs)-1})
    values={
        "cast":("Matte blasted cast aluminum",(.52,.53,.51),.80,.53),
        "machined":("Satin machined aluminum",(.62,.61,.55),.61,.65),
        "black":("Textured black rocker covers",(.061,.061,.055),.85,.15),
        "brackets":("Grey steel brackets and fasteners",(.25,.26,.26),.64,.67),
        "headers":("Heat-grey stainless headers",(.36,.30,.24),.74,.57),
        "oxide":("Copper-brown fittings",(.46,.25,.11),.69,.62),
        "rubber":("Dull rubber, belt and coil bodies",(.029,.030,.027),.86,.0),
        "ceramic":("Satin off-white plug isolators",(.61,.58,.47),.46,.0),
    }
    for group,(v,n,ix) in _ignition().items():
        label,color,rough,met=values[group]
        idx=_material(app,label,color,rough,met)
        m=app.doc["materials"][idx]
        m["extras"]={"assetSource":IGNITION_SOURCE,"license":"MIT","textureSource":maps["source"],"textureLicense":"CC0-1.0"}
        if group in ("cast","black","headers","brackets","machined"):
            m["normalTexture"]={"index":refs["normal"],"scale":.13}
            m["pbrMetallicRoughness"]["metallicRoughnessTexture"]={"index":refs["arm"]}
        emit(idx,v,n,ix,room_uv(v,n,"steel")*18.)
def _frame(w,mat,p,q,thickness,width=None):
    p=np.asarray(p,float);q=np.asarray(q,float)
    dz=_unit(q-p)
    ref=np.array([1.,0,0]) if abs(dz[0])<.9 else np.array([0.,0,1.])
    dx=_unit(ref-dz*(ref@dz));dy=np.cross(dz,dx)
    R=np.stack([dx,dy,dz],axis=1)
    trans=w.transform
    w.transform=lambda v:trans((p+q)*.5+R@v)
    try:w.box(mat,(0,0,0),(width or thickness,thickness,float(np.linalg.norm(q-p))),True)
    finally:w.transform=trans

def _cyl(w,mat,p,q,r,sides=18):
    p=np.asarray(p,float);q=np.asarray(q,float)
    y=_unit(q-p)
    ref=np.array([1.,0,0]) if abs(y[0])<.9 else np.array([0.,0,1.])
    x=_unit(ref-y*(ref@y));z=np.cross(x,y);R=np.stack([x,y,z],axis=1)
    trans=w.transform
    w.transform=lambda v:trans(p+R@v)
    try:w.cylinder(mat,0,0,0,r,float(np.linalg.norm(q-p)),sides)
    finally:w.transform=trans

def _oval(w,mat,c,t,u,half_length,half_width,wire,segments=24,radial=8):
    c=np.asarray(c); t=_unit(np.asarray(t));u=_unit(np.asarray(u));k=np.cross(t,u)
    def pt(i,j):
        a=2*math.pi*i/segments
        b=2*math.pi*j/radial
        side=_unit(t*math.cos(a)/half_length+u*math.sin(a)/half_width)
        return c+t*half_length*math.cos(a)+u*half_width*math.sin(a)+wire*(side*math.cos(b)+k*math.sin(b))
    for i in range(segments):
        for j in range(radial):
            w.quad(mat,pt(i,j),pt(i,j+1),pt(i+1,j+1),pt(i+1,j))

def _chain(w,p,q,nominal=.034,wire=.0047):
    p=np.asarray(p);q=np.asarray(q);t=_unit(q-p)
    ref=np.array([1.,0,0]) if abs(t[0])<.8 else np.array([0.,0,1.])
    u=_unit(ref-t*(ref@t)); v=np.cross(t,u)
    count=max(2,round(float(np.linalg.norm(q-p))/nominal)+1)
    step=np.linalg.norm(q-p)/(count-1)
    for i,c in enumerate(np.linspace(p,q,count)):
        _oval(w,"chain",c,t,u if i%2==0 else v,.60*step,.015,wire,16,8)


def _chamfer(w,mat,c,size,bevel=.006):
    from garage_architecture import chamfer_box
    chamfer_box(w,mat,c,size,bevel)

def _aligned(w,p,q,fn):
    p=np.asarray(p,float);q=np.asarray(q,float);z=_unit(q-p)
    ref=np.array([1.,0,0]) if abs(z[0])<.9 else np.array([0.,1.,0])
    x=_unit(ref-z*(ref@z));y=np.cross(z,x);R=np.column_stack((x,y,z));trans=w.transform
    w.transform=lambda v:trans(p+R@v)
    try:fn(float(np.linalg.norm(q-p)))
    finally:w.transform=trans

def _plate(w,mat,points,depth,axis=0):
    pts=np.asarray(points,float);d=np.zeros(3);d[axis]=depth/2
    # Fan triangulate convex plates; separate edge faces and actual thickness.
    for k in range(1,len(pts)-1):
        w.quad(mat,pts[0]+d,pts[k]+d,pts[k+1]+d,pts[k+1]+d)
        w.quad(mat,pts[0]-d,pts[k+1]-d,pts[k]-d,pts[k]-d)
    for k in range(len(pts)):
        j=(k+1)%len(pts);w.quad(mat,pts[k]-d,pts[j]-d,pts[j]+d,pts[k]+d)

def _panel_holes(w,mat,x,y0,y1,z0,z1,holes,thickness):
    # Open circular bores are actual polygonal holes, not dark dots painted on.
    # Every interval covers a rectangular segment except its inner circular cut.
    # Rays include every rectangle corner so the perimeter has no gaps.
    holes=sorted((float(z),float(r)) for z,r in holes)
    edges=[z0]+[(a[0]+b[0])/2 for a,b in zip(holes,holes[1:])]+[z1]
    for (center,r),a,b in zip(holes,edges,edges[1:]):
        ang=list(np.linspace(0,2*np.pi,40,endpoint=False))
        ang+= [math.atan2(z-center,y)%(2*np.pi) for y in (y0,y1) for z in (a,b)]
        ang=sorted(set(ang));outer=[];inner=[]
        for theta in ang:
            dy,dz=math.cos(theta),math.sin(theta)
            t=min([v for v in ((y1/dy if dy>0 else y0/dy) if abs(dy)>1e-9 else np.inf,((b-center)/dz if dz>0 else (a-center)/dz) if abs(dz)>1e-9 else np.inf) if v>0])
            outer.append(np.array([x,dy*t,center+dz*t]));inner.append(np.array([x,r*dy,center+r*dz]))
        d=np.array([thickness,0,0])
        for k in range(len(ang)):
            j=(k+1)%len(ang)
            # front, rear, exposed bore side; internal edges at cell boundary omitted.
            w.quad(mat,outer[k],outer[j],inner[j],inner[k]);w.quad(mat,outer[k]+d,inner[k]+d,inner[j]+d,outer[j]+d)
            w.quad('pin',inner[k],inner[j],inner[j]+d,inner[k]+d)

def _tube(w,mat,p,q,width,height,wall=.007,holes=(),cap=False):
    """Rolled rectangular hollow section with rounded/chamfered outer corner,
    real open end and wall thickness. Optional circular hole rows in side skin."""
    def mesh(L):
        a=width/2;b=height/2;r=min(.008,a*.18,b*.18);ri=max(.001,r-wall*.65)
        def outline(A,B,R):
            v=[]
            for cx,cy,start in ((A-R,B-R,0),(-A+R,B-R,90),(-A+R,-B+R,180),(A-R,-B+R,270)):
                for d in np.linspace(start,start+90,5):v.append((cx+R*math.cos(math.radians(d)),cy+R*math.sin(math.radians(d))))
            return v
        outer=outline(a,b,r);inside=outline(a-wall,b-wall,ri)
        for i,(x,y) in enumerate(outer):
            j=(i+1)%len(outer);xx,yy=outer[j];u,v=inside[i];uu,vv=inside[j]
            # Flat outer/inner lateral faces with appropriate geometric bores.
            is_side=abs(x-xx)<1e-8 and abs(abs(x)-a)<1e-7
            if holes and is_side:
                t=(wall if x<0 else -wall);_panel_holes(w,mat,x,min(y,yy),max(y,yy),0,L,holes,t)
            else:
                w.quad(mat,(x,y,0),(xx,yy,0),(xx,yy,L),(x,y,L))
                w.quad(mat,(u,v,0),(u,v,L),(uu,vv,L),(uu,vv,0))
            for z in (0,L):w.quad(mat,(x,y,z),(u,v,z),(uu,vv,z),(xx,yy,z))
        if cap:
            _chamfer(w,mat,(0,0,L-.002),(width-.006,height-.006,.007),.002)
    _aligned(w,p,q,mesh)

def _frame_detail(w,mat,p,q,thickness,width=None):
    _aligned(w,p,q,lambda L:_chamfer(w,mat,(0.,0.,L*.5),(width or thickness,thickness,L),.006))

def _lock_pin(w,x,y,z,half=.065,r=.010,clip_side=1):
    _cyl(w,'pin',(x-half,y,z),(x+half,y,z),r,24)
    s=clip_side
    for sign in (-1,1):
        at=x+sign*half
        _cyl(w,'pin',(at-sign*.004,y,z),(at+sign*.002,y,z),r*1.6,18)
    _cyl(w,'pin',(x-half-.005,y,z),(x-half+.003,y,z),r*1.32,8)
    # Hairpin keeper with distinct straight leg and circular spring bend.
    c=np.array([x+s*(half+.010),y,z]);_oval(w,'pin',c,(0,0,1),(0,1,0),.018,.009,.0019,24,7)
    _cyl(w,'pin',c+(0,-.005,-.016),c+(0,-.005,.025),.0019,10)

def _weld(w,p,q,r=.0028):
    # Subtle fused bead rather than a larger structural block. Short overlapping
    # weld scallops provide a familiar weld texture, matching adjoining faces.
    p=np.asarray(p,float);q=np.asarray(q,float);L=np.linalg.norm(q-p)
    k=max(2,int(L/.009));pts=np.linspace(p,q,k+1)
    for a,b in zip(pts,pts[1:]):_cyl(w,'weld',a,b,r,7)

def _caster(w,x,z):
    # Round crowned tire tread with an actual sidewall lip, nylon hub and a
    # machined axle. y=.054, radius=.054 exactly contacts concrete at y=0.
    profile=[(-.033,.019),(-.033,.041),(-.031,.047),(-.026,.052),(-.018,.054),(.018,.054),(.026,.052),(.031,.047),(.033,.041),(.033,.019)]
    n=48
    def v(a,r,t):return (x+a,.054+r*math.cos(t),z+r*math.sin(t))
    for (a,r),(b,s) in zip(profile,profile[1:]):
        for k in range(n):
            t=2*math.pi*k/n;u=2*math.pi*(k+1)/n
            w.quad('rubber',v(a,r,t),v(a,r,u),v(b,s,u),v(b,s,t))
    _cyl(w,'dark',(x-.033,.054,z),(x+.033,.054,z),.026,32)
    for s in (-1,1):
        _cyl(w,'pin',(x+s*.032,.054,z),(x+s*.036,.054,z),.018,24)
        xx=x+s*.038
        _plate(w,'dark',[(xx,.042,z-.016),(xx,.045,z+.020),(xx,.068,z+.037),(xx,.100,z+.018),(xx,.111,z-.022),(xx,.090,z-.038),(xx,.054,z-.028)],.010,0)
    _lock_pin(w,x,.054,z,.049,.009)
    _chamfer(w,'dark',(x,.112,z),(.096,.018,.081),.006)
    _cyl(w,'pin',(x,.115,z),(x,.124,z),.033,32)
    _cyl(w,'dark',(x,.124,z),(x,.134,z),.026,32)
    for dx in (-.030,.030):
        for dz in (-.024,.024):_cyl(w,'pin',(x+dx,.123,z+dz),(x+dx,.134,z+dz),.005,6)

def _brace_gusset(w,x):
    s=1 if x>0 else -1
    # Rolled convex weld gusset forms the load path into the mast socket.
    for z in (-.700,-.620):
        pts=[(s*.08,.194,z),(s*.43,.194,z),(s*.37,.228,z),(s*.133,.53,z),(s*.08,.53,z)]
        _plate(w,'red',pts,.009,2)
        _weld(w,pts[0],pts[1]);_weld(w,pts[0],pts[-1])

def _hoist(modern=True,nvidia=False):
    w=Workshop();w.group=GROUP
    # Actual rectangular boxed-steel section, cast/bent mounting saddles, no
    # generic sharp blocks. Contact envelope matches previously reserved bay.
    _tube(w,'red',(-.55,.135,-.655),(.55,.135,-.655),.114,.111,.007,cap=True)
    for s in (-1,1):
        p=(s*.40,.159,-.66);q=(s*.49,.159,.785)
        _tube(w,'red',p,q,.105,.091,.007,cap=True)
        _chamfer(w,'red',(s*.405,.201,-.59),(.159,.055,.268),.009)
        for x in (s*.337,s*.473):
            pts=[(x,.115,-.705),(x,.115,-.466),(x,.190,-.427),(x,.239,-.466),(x,.239,-.678)]
            _plate(w,'red',pts,.009,0)
        _lock_pin(w,s*.405,.201,-.59,.083,.013,clip_side=s)
        for z,x in [(-.63,s*.45),(.76,s*.49)]:_caster(w,x,z)
        _weld(w,(s*.351,.192,-.713),(s*.351,.192,-.469));_weld(w,(s*.459,.192,-.713),(s*.459,.192,-.469))
        # Reinforced end plug and genuine bolt/washer hardware on the leg.
        _chamfer(w,'dark',(s*.49,.159,.785),(.099,.086,.008),.005)
        for dx in (-.034,.034):_cyl(w,'pin',(s*.49+dx,.156,.789),(s*.49+dx,.156,.797),.0055,8)
    mast0=(0,.183,-.660);mast1=(0,1.60,-.550);pivot=(0,1.605,-.55);boom=(0,1.815,.37)
    _tube(w,'red',mast0,mast1,.146,.143,.008,cap=True)
    _chamfer(w,'red',(0,.214,-.652),(.227,.104,.243),.010)
    for s in (-1,1):
        _tube(w,'red',(s*.41,.205,-.64),(s*.057,.72,-.625),.055,.062,.006,cap=True)
        _brace_gusset(w,s)
        xx=s*.092
        pts=[(xx,1.453,-.661),(xx,1.485,-.709),(xx,1.665,-.680),(xx,1.686,-.596),(xx,1.662,-.475),(xx,1.548,-.464)]
        _plate(w,'red',pts,.015,0)
        for yy,zz in ((1.53,-.625),(1.62,-.63)):_cyl(w,'pin',(xx,yy,zz),(xx+s*.015,yy,zz),.011,12)
        _weld(w,(s*.075,.233,-.705),(s*.075,.233,-.597))
    # Hollow main sleeve with an actual visible interior and inner telescoping
    # chrome/dark section. Mated gap 4–5mm; offset remains the previous tip.
    outer0=(0,1.57,-.71);outer1=(0,1.744,.105)
    _tube(w,'red',outer0,outer1,.146,.147,.009,holes=( (float(np.linalg.norm(np.array(outer1)-outer0))*.89,.012),),cap=False)
    inner0=(0,1.700,-.09);inner1=boom
    lin=np.linalg.norm(np.array(inner1)-inner0)
    _tube(w,'dark',inner0,inner1,.110,.112,.008,holes=tuple((lin*t,.0095) for t in (.22,.40,.58,.76,.90)),cap=True)
    _lock_pin(w,0,pivot[1],pivot[2],.117,.026)
    # Set-length locking pin through selected real bore; unused apertures open.
    pp=np.asarray(inner0)+(np.asarray(inner1)-inner0)*.22
    _lock_pin(w,float(pp[0]),float(pp[1]),float(pp[2]),.085,.009)
    # Reinforced cylinder attachment bracket under main sleeve.
    tip=np.array([0.,1.653,-.095]);base=np.array([0.,.455,-.51]);axis=_unit(tip-base);collar=base+(tip-base)*.64
    for s in (-1,1):
        xx=s*.065;_plate(w,'red',[(xx,1.60,-.18),(xx,1.59,-.04),(xx,1.65,-.01),(xx,1.704,-.04),(xx,1.695,-.18)],.013,0)
        _plate(w,'red',[(xx,.414,-.59),(xx,.421,-.48),(xx,.49,-.445),(xx,.52,-.55),(xx,.499,-.60)],.012,0)
    # Hydraulic ram: powder-coated cylinder, threaded endcap, seal gland,
    # exposed chrome shaft and all pivot clevises share one articulation axis.
    _cyl(w,'red',base+axis*.035,collar-axis*.021,.057,48)
    _cyl(w,'dark',base+axis*.020,base+axis*.051,.061,40)
    _cyl(w,'dark',collar-axis*.031,collar+axis*.012,.063,40)
    _cyl(w,'pin',collar+axis*.012,collar+axis*.035,.043,40)
    _cyl(w,'rubber',collar+axis*.035,collar+axis*.041,.032,36)
    _cyl(w,'pin',collar+axis*.040,tip-axis*.027,.026,40)
    for p in (base,tip):
        _cyl(w,'dark',p+(-.043,0,0),p+(.043,0,0),.040,24)
        _lock_pin(w,p[0],p[1],p[2],.082,.020)
    # Hydraulic manual pump body, release knob, metal fitting, attached hose.
    _chamfer(w,'red',(.085,.515,-.467),(.093,.113,.104),.014)
    _cyl(w,'pin',(.113,.55,-.456),(.168,.55,-.456),.017,10)
    _cyl(w,'dark',(.168,.55,-.456),(.188,.55,-.456),.016,20)
    _cyl(w,'pin',(.154,.525,-.44),(.286,.84,-.37),.012,24)
    _cyl(w,'rubber',(.286,.84,-.37),(.309,.914,-.352),.017,24)
    # Curved pressure line instead of an unconnected hose stub; each segment
    # wet-look rubber and zinc threaded collars at both fittings.
    pts=np.array([(.13,.503,-.453),(.14,.489,-.445),(.165,.44,-.50),(.14,.385,-.56),(.088,.387,-.59),(.067,.421,-.57),(.055,.489,-.49)])
    for a,b in zip(pts,pts[1:]):_cyl(w,'rubber',a,b,.008,12)
    for p,q in ((pts[0],pts[1]),(pts[-1],pts[-2])):_cyl(w,'pin',p,p+_unit(q-p)*.018,.013,12)
    # Actual branding-free maintenance instruction decal. Its UVs are dedicated;
    # simulated workshop signage, not a real equipment rating claim.
    x=.0755;v0=(x,.93,-.613);v1=(x,.93,-.518);v2=(x,1.115,-.507);v3=(x,1.115,-.602)
    w.quad('label',v0,v1,v2,v3,[(0,1),(1,1),(1,0),(0,0)])
    # Through-pin and welded eye on the underslung boom tip.
    _frame(w,"red",boom,(0,1.751,.37),.078,.084)
    _cyl(w,"pin",(-.056,1.753,.37),(.056,1.753,.37),.015,14)
    _oval(w,"chain",(0,1.722,.37),(0,1,0),(0,0,1),.030,.020,.006)
    # Actual interleaved oval links, not a silhouette or textured cord.
    hub=np.array([0.,1.445,.31])
    _chain(w,(0,1.697,.37),hub)
    _oval(w,"chain",hub,(0,1,0),(1,0,0),.035,.034,.0064)
    if nvidia:
        # Detachable brackets secured directly against measured metal head
        # surfaces. These do not alter NVIDIA geometry or crane frame.
        for s,(mount,bend,eye) in zip((-1,1),NVIDIA_MOUNTS):
            mount=np.asarray(mount);bend=np.asarray(bend);eye=np.asarray(eye)
            axis=_unit(bend-mount)
            _frame(w,"pin",mount-axis*.010,bend,.032,.035)
            _frame(w,"pin",bend,eye+(0,-.027,0),.026,.036)
            _cyl(w,"pin",mount-axis*.012,mount+axis*.008,.016,12)
            _oval(w,"chain",eye,(0,1,0),(0,0,1),.029,.018,.0056)
            _chain(w,hub+(s*.018,-.022,0),eye+(0,.018,0),.034)
        return w
    for s in (-1,1):
        # Opposed engine lift tabs; bolts attach to the upper edge of the banks.
        # Offset along length keeps the harness clear of the centre air scoop.
        x=s*(.251 if modern else .255);z=.30+s*.205
        if modern:
            eye=(x,1.204,z)
            # Two dog-legged machined lifting ears anchored at the head boss,
            # ahead of the rocker cover and clear of the intake/fuel rail.
            _frame(w,"pin",(s*.213,1.081,z),(s*.270,1.134,z),.040,.052)
            _frame(w,"pin",(s*.270,1.134,z),(x,1.178,z),.032,.052)
            _cyl(w,"pin",(s*.195,1.091,z),(s*.252,1.091,z),.017,8)
        else:
            eye=(x,1.142,z)
            _frame(w,"pin",(s*.220,1.057,z),eye,.050,.048)
            _cyl(w,"pin",(s*.209,1.067,z),(s*.275,1.067,z),.017,8)
        _oval(w,"chain",eye,(0,1,0),(0,0,1),.029,.018,.0056)
        _chain(w,hub+(s*.018,-.022,0),(x,eye[1]+.018,z),.034)
    return w

def _material(app,name,base,r,m,photo=False):
    pbr={"baseColorFactor":list(base)+[1.],"roughnessFactor":r,"metallicFactor":m}
    mat={"name":name,"pbrMetallicRoughness":pbr}
    if photo:
        maps=room_maps("steel")
        def tex(field):
            im=app.doc.setdefault("images",[])
            im.append({"mimeType":maps["mime_types"][field],"bufferView":app.view(maps[field])})
            t=app.doc.setdefault("textures",[])
            t.append({"source":len(im)-1});return {"index":len(t)-1}
        pbr["baseColorTexture"]=tex("diffuse")
        pbr["metallicRoughnessTexture"]=tex("arm")
        mat["normalTexture"]=tex("normal");mat["normalTexture"]["scale"]=.31
        pbr["metallicFactor"]=0.
        mat["extras"]={"source":maps["source"],"license":"CC0-1.0"}
    dst=app.doc.setdefault("materials",[]);dst.append(mat);return len(dst)-1

def _hoist_label(app):
    from PIL import ImageDraw,ImageFont
    im=Image.new('RGB',(512,768),(231,225,206));d=ImageDraw.Draw(im)
    def font(sz,bold=False):
        try:return ImageFont.truetype(r'C:\Windows\Fonts\segoeuib.ttf' if bold else r'C:\Windows\Fonts\segoeui.ttf',sz)
        except:return ImageFont.load_default()
    d.rectangle((7,7,505,761),outline=(35,36,34),width=5);d.rectangle((12,12,500,107),fill=(219,157,24))
    d.text((33,31),'SAV WORKSHOP',font=font(44,True),fill=(31,31,28))
    d.rectangle((23,129,489,297),outline=(65,65,61),width=3);d.text((43,150),'SERVICE CRANE',font=font(34,True),fill=(25,25,25));d.text((43,208),'VISUAL MODEL',font=font(29),fill=(44,44,43))
    d.text((32,327),'Inspect before use',font=font(34,True),fill=(36,36,34));d.text((35,379),'Keep moving parts clear.',font=font(26),fill=(36,36,34));d.text((35,423),'Follow site procedures.',font=font(26),fill=(36,36,34));d.line((26,492,486,492),fill=(55,55,53),width=5)
    for k in range(45):
        x=29+k*9;d.rectangle((x,565,x+(2 if k%3 else 6),694),fill=(34,34,31))
    d.text((33,716),'SAV / ASSET 04',font=font(25),fill=(38,38,37))
    b=io.BytesIO();im.save(b,format='PNG');dst=app.doc.setdefault('images',[]);dst.append({'name':'Original branding-free workshop label','mimeType':'image/png','bufferView':app.view(b.getvalue())});tex=app.doc.setdefault('textures',[]);tex.append({'source':len(dst)-1});m=app.doc.setdefault('materials',[]);m.append({'name':'Hoist visual maintenance decal','pbrMetallicRoughness':{'baseColorTexture':{'index':len(tex)-1},'metallicFactor':0.,'roughnessFactor':.8},'doubleSided':True});return len(m)-1

def _coat(app):
    # The prior coat multiplied a charcoal diffuse image by red, making it
    # unrecognizably brown. Normalize the source photographic luminance while
    # preserving its tiny imperfections and varied wear. Original map unaltered.
    maps=room_maps('steel');im=Image.open(io.BytesIO(maps['diffuse'])).convert('L');a=np.array(im,dtype=np.float32);p5,p95=np.percentile(a,[5,95]);b=np.clip((a-p5)/max(1.,p95-p5),0,1);gray=(.66+.30*b)*255
    rgb=Image.fromarray(np.uint8(gray)).convert('RGB');out=io.BytesIO();rgb.save(out,format='PNG')
    rough=Image.open(io.BytesIO(maps['arm'])).convert('RGB');a=np.array(rough);a[:,:,1]=np.maximum(a[:,:,1],171);a[:,:,2]=0;buf=io.BytesIO();Image.fromarray(a).save(buf,format='PNG')
    refs={}
    for k,b,mime in [('diffuse',out.getvalue(),'image/png'),('normal',maps['normal'],maps['mime_types']['normal']),('arm',buf.getvalue(),'image/png')]:
        dst=app.doc.setdefault('images',[]);dst.append({'name':'Hoist photo-derived '+k,'mimeType':mime,'bufferView':app.view(b)});ts=app.doc.setdefault('textures',[]);ts.append({'source':len(dst)-1});refs[k]={'index':len(ts)-1}
    mat={'name':'Worn cardinal powder coating, real photographed detail','pbrMetallicRoughness':{'baseColorTexture':refs['diffuse'],'baseColorFactor':[.54,.036,.027,1.],'metallicFactor':0.,'roughnessFactor':1.,'metallicRoughnessTexture':refs['arm']},'normalTexture':{**refs['normal'],'scale':.19},'extras':{'source':maps['source'],'license':'CC0-1.0','derivative':'Luminance normalized and tinted only for powder coat; original source retained'}}
    m=app.doc.setdefault('materials',[]);m.append(mat);return len(m)-1

# NVIDIA original exact folding service hoist, source approval and full CC BY
# provenance preserved in its own folder. This is static VISUAL artwork only.
NVIDIA_CRANE_ROOT=ASSET.parent/'serviceTool_engine_hoist_a01'
NVIDIA_CRANE_SOURCE='https://huggingface.co/datasets/nvidia/simready-assets/tree/c87614185fef57102b9c9dc1d44b5fa7a2a5d844/serviceTool_engine_hoist_a01'
NVIDIA_CRANE_SCALE=1.045
NVIDIA_CRANE_OFFSET=np.array([0.,0.,-.210])
NVIDIA_CRANE_ROT=_rotation('y',-90)

@lru_cache(maxsize=1)
def _nvidia_crane():
    from garage_photoprops import Asset,Primitive
    f=NVIDIA_CRANE_ROOT/'normalized.gltf';proof=json.loads((NVIDIA_CRANE_ROOT/'source-license.json').read_text(encoding='utf-8-sig'))
    assert hashlib.sha256(f.read_bytes()).hexdigest()==proof['normalized_sha256']
    d=json.loads(f.read_text());b=(NVIDIA_CRANE_ROOT/'geometry.bin').read_bytes();assert hashlib.sha256(b).hexdigest()==proof['geometry_sha256']
    out=[]
    def visit(i,parent):
        node=d['nodes'][i];m=parent@_affine(node)
        if 'mesh' in node:
            for pr in d['meshes'][node['mesh']]['primitives']:
                a=pr['attributes'];v=_access(d,(b,),a['POSITION']);n=_access(d,(b,),a['NORMAL']);v=v@m[:3,:3].T+m[:3,3];n=_unit(n@np.linalg.inv(m[:3,:3]));ix=_access(d,(b,),pr['indices']).ravel().astype('u4')
                if np.linalg.det(m[:3,:3])<0:ix=ix.reshape(-1,3)[:,[0,2,1]].ravel()
                uv={k:_access(d,(b,),j).astype('f4') for k,j in a.items() if k.startswith(('TEXCOORD_','COLOR_'))}
                # Original authored hard-surface normals, UVs and original
                # material assignments and maps are retained; renderer derives
                # tangent basis from unchanged source UVs and baked transforms.
                out.append(Primitive(pr['material'],v.astype('f4'),n.astype('f4'),ix,uv))
        for j in node.get('children',[]):visit(j,m)
    for i in d['scenes'][d.get('scene',0)]['nodes']:visit(i,np.eye(4))
    assert sum(len(p.index)//3 for p in out)==1997424
    return Asset('nvidia_serviceTool_engine_hoist_a01',f,d,tuple(out))

def _nvidia_crane_geometry():
    """Original complete source hoist; only one rigid pose and uniform scale.
    Engine remains exactly in its previously validated location and transform."""
    a=_nvidia_crane();lo=np.min([p.xyz.min(0) for p in a.prims],0)
    R=NVIDIA_CRANE_ROT;S=NVIDIA_CRANE_SCALE;offset=NVIDIA_CRANE_OFFSET.copy();offset[1]=-float(lo[1])*S
    return a,tuple((p,(p.xyz@R.T*S+offset).astype('f4'),_unit(p.normal@R.T).astype('f4')) for p in a.prims)

def _rig_link(w,c,t,u,half_length,half_width,wire,segments=40,radial=14):
    # Separate forged oval link with continuous UVs. Alternate link planes
    # to visibly interleave; no alpha card or continuous simulated chain tube.
    c=np.asarray(c,float);t=_unit(np.asarray(t,float));u=_unit(np.asarray(u,float));k=np.cross(t,u)
    def pt(i,j):
        a=2*math.pi*i/segments;b=2*math.pi*j/radial
        side=_unit(t*math.cos(a)/half_length+u*math.sin(a)/half_width)
        return c+t*half_length*math.cos(a)+u*half_width*math.sin(a)+wire*(side*math.cos(b)+k*math.sin(b))
    for i in range(segments):
        for j in range(radial):
            w.quad('chain',pt(i,j),pt(i,j+1),pt(i+1,j+1),pt(i+1,j),[(i/segments,j/radial),(i/segments,(j+1)/radial),((i+1)/segments,(j+1)/radial),((i+1)/segments,j/radial)])

def _rig_chain(w,start,end,nominal=.018,wire=.0038):
    start=np.asarray(start,float);end=np.asarray(end,float);t=_unit(end-start)
    ref=np.array([1.,0,0]) if abs(t[0])<.8 else np.array([0.,0,1.]);u=_unit(ref-t*(ref@t));v=np.cross(t,u)
    count=max(2,round(float(np.linalg.norm(end-start))/nominal)+1);step=np.linalg.norm(end-start)/(count-1)
    for i,c in enumerate(np.linspace(start,end,count)):_rig_link(w,c,t,u if i%2==0 else v,max(.010,.61*step),.010,wire)

def _nvidia_leveler():
    """Visual-only detachable load-leveller with short links, not a real
    rated/engineered lift. The source crane hook and existing V8 geometry
    stay intact. Brackets retain exact measured contact coordinates."""
    w=Workshop();w.group=GROUP
    eyes=[np.array(x[2]) for x in NVIDIA_MOUNTS];start=eyes[0].copy();end=eyes[1].copy();start[1]=end[1]=1.316
    axis=_unit(end-start);center=(start+end)*.5;side=_unit(np.cross(axis,(0,1,0)))
    # Formed twin rail spreader, with original lower through-pin anchors.
    # The upper assembly alone is refined; lower chain geometry is untouched.
    up=np.array([0.,1.,0.])
    # Translate the whole original straight-profile beam and end anchors
    # laterally onto the existing source hook. No bulged center or support
    # block. Engine-end forged eye attachments remain in their saved pose.
    hookz=.548*NVIDIA_CRANE_SCALE+NVIDIA_CRANE_OFFSET[2]-.004
    shift=side*((np.array([0.,1.3683,hookz])-center)@side)
    start=start+shift;end=end+shift;center=center+shift
    _tube(w,'levelbar',start-axis*.024,end+axis*.024,.043,.036,.006,cap=True)
    for s in (-1,1):
        # Steel rolled edge flanges reinforce the rail and cast specular lines.
        for y in (-.017,.017):
            _frame_detail(w,'levelbar',start-axis*.021+side*s*.024+up*y,end+axis*.021+side*s*.024+up*y,.008,.008)
    for sign in (-1,1):
        p=start if sign<0 else end
        _frame_detail(w,'levelbar',p-axis*.026,p+axis*.026,.047,.056)
        # Narrow structural clevis ears with round welded pin eyes, washers
        # and machined fastener heads; all centered at previous anchor.
        for zz in (-.023,.023):
            c=p+side*zz-up*.025
            _frame_detail(w,'levelbar',c+up*.007,c+up*.026,.012,.021)
            _oval(w,'levelbar',c,up,axis,.014,.017,.005,40,14)
            _cyl(w,'pin',c-side*.006,c+side*.006,.012,28)
        ppin=p-up*.025
        _cyl(w,'pin',ppin-side*.036,ppin+side*.036,.009,36)
        for zz in (-.035,.035):
            c=ppin+side*zz
            _cyl(w,'pin',c-side*.002,c+side*.002,.015,32)
            _cyl(w,'pin',c-side*.003,c+side*.004,.011,6)
        # Flat reinforced end-cap with realistic through-bolts.
        cap=p+axis*sign*.027
        for z in (-.017,.017):
            for y in (-.012,.012):
                c=cap+side*z+up*y
                _cyl(w,'pin',c-axis*.002,c+axis*.003,.0042,12)
    # Direct welded eye on the original straight beam top, in the XY plane
    # perpendicular to original crane's YZ hook. Lower arc intersects top
    # steel by .2mm to join it naturally. Original source crane unchanged.
    hookz=.548*NVIDIA_CRANE_SCALE+NVIDIA_CRANE_OFFSET[2]-.004
    eye_center=np.array([0.,1.3683,hookz])
    _rig_link(w,eye_center,up,(1,0,0),.028,.021,.0065,64,24)
    # Subtle fillet weld at direct eye-to-rail contact, not a collar.
    for s in (-1,1):
        _cyl(w,'chain',(-.006,1.334,hookz+s*.0052),(.006,1.334,hookz+s*.0052),.0017,18)
    # Two compact eye-ended forged lifting brackets, curved and rounded
    # instead of square dog-leg bars. Visual-only; each exact source engine
    # attachment and upper chain anchor remain unchanged.
    for (mount,bend,eye),point in zip(NVIDIA_MOUNTS,(start,end)):
        mount=np.asarray(mount);bend=np.asarray(bend);eye=np.asarray(eye)
        sign=float(np.sign(eye[0]));out=np.array([sign,0.,0.]);up=np.array([0.,1.,0.])
        top=point+(0,-.025,0)
        # Short forged eye is at the engine fastener; the remaining span is
        # flexible independent chain links, rather than a rigid bracket.
        outer=.060 if sign<0 else .040
        rise=.045 if sign<0 else .030
        low_eye=mount+out*outer+up*rise
        lower=low_eye-up*.013
        # Rounded eye blends into a continuous forged curved shank. The
        # lower arc turns toward the measured engine face, staying outside
        # the valve-cover silhouette instead of laying a flat bar over it.
        p0=mount
        p1=mount+out*(outer*.65)+up*.003
        p2=lower+out*.004-up*.008
        p3=lower
        def bezier(t):
            return (1-t)**3*p0+3*(1-t)**2*t*p1+3*(1-t)*t*t*p2+t**3*p3
        def tangent(t):
            return _unit(3*(1-t)**2*(p1-p0)+6*(1-t)*t*(p2-p1)+3*t*t*(p3-p2))
        n=42;radial=24
        def swept(i,j):
            t=i/n;c=bezier(t);T=tangent(t);B=np.array([0.,0.,1.]);N=_unit(np.cross(B,T))
            a=2*math.pi*j/radial
            # broad around the lower bolt, gradually slimmer at the eye
            r=(.007+.004*(1-t)**4);z=(.010+.004*(1-t)**4)
            return c+N*(r*math.cos(a))+B*(z*math.sin(a))
        for i in range(n):
            for j in range(radial):
                w.quad('chain',swept(i,j),swept(i,j+1),swept(i+1,j+1),swept(i+1,j),[(i/n,j/radial),(i/n,(j+1)/radial),((i+1)/n,(j+1)/radial),((i+1)/n,j/radial)])
        # Flush round forged boss and seated hex bolt, never a square plate.
        direction=_unit(bend-mount)
        _cyl(w,'chain',mount-direction*.009,mount+direction*.009,.015,32)
        _cyl(w,'pin',mount+direction*.009,mount+direction*.016,.010,6)
        _cyl(w,'pin',mount+direction*.016,mount+direction*.017,.008,24)
        _rig_link(w,low_eye,(0,1,0),(0,0,1),.017,.010,.004,48,16)
        bottom=low_eye+up*.014
        T=_unit(top-bottom);ref=np.array([0.,0.,1.]);U=_unit(ref-T*(ref@T));V=np.cross(T,U)
        count=max(2,round(float(np.linalg.norm(top-bottom))/.014)+1);step=np.linalg.norm(top-bottom)/(count-1)
        for i,c in enumerate(np.linspace(bottom,top,count)):_rig_link(w,c,T,U if i%2 else V,max(.0085,.60*step),.0068,.003,40,14)
    return w

@lru_cache(maxsize=1)
def _leveler_cached_mesh():
    return tuple((name,np.asarray(v),np.asarray(n),np.asarray(i,"u4"),np.asarray(u))
                 for (_,name),(v,n,i,u) in _nvidia_leveler().batches.items())

def _load_station_detail(detail=None):
    """Default optimized display mesh; full original remains selectable.
    A bad/missing derivative safely falls back as one complete station, before
    appending any scene buffers. Never alters or rewrites original resources.
    """
    if detail not in (None,"display","source"):
        raise ValueError("Hoist detail must be display or source")
    if detail=="source" or (detail is None and os.environ.get("SAV_GARAGE_HOIST_FULL_DETAIL","").lower() in ("1","true","yes","on")):
        return _nvidia_crane_geometry(),_nvidia_engine(),"source"
    try:
        from garage_hoist_lod import preview_crane,preview_v8
        return preview_crane(),preview_v8(),"display"
    except (OSError,ValueError,AssertionError,KeyError,ImportError) as ex:
        print("Hoist display derivative unavailable; retaining full original source:",ex,flush=True)
        return _nvidia_crane_geometry(),_nvidia_engine(),"source-fallback"

def _append_nvidia_crane_station(doc,blob,parts,position,yaw=0.,scale=1.,audit=None,detail=None):
    crane_source,engine_source,display_detail=_load_station_detail(detail)
    app=_Append(doc,blob,parts,1024);sceneR=_rotation('y',yaw);delta=np.asarray(position,float);bounds=[]
    def emit(slot,xyz,normal,ix,uv=None,attributes=None):
        xyz=xyz@sceneR.T*scale+delta;bounds.append((xyz.min(0),xyz.max(0),len(ix)//3));attrs=attributes if attributes is not None else {'TEXCOORD_0':uv}
        refs={k:app.accessor(a) for k,a in attrs.items() if a is not None}
        parts.append((app.nextid,slot,xyz.astype('f4'),_unit(normal@sceneR.T).astype('f4'),ix));parts.source.append((refs,sceneR))
    a,rows=crane_source
    for p,v,n in rows:emit(app.material(a,p.mat),v,n,p.index,attributes=p.attrs)
    ids={'levelbar':app.material(a,5),'pin':app.material(a,1),'chain':app.material(a,2)}
    for name,v,n,i,u in _leveler_cached_mesh():emit(ids[name],v,n,i,u)
    _emit_nvidia(app,emit,engine_source)
    app.groups[GROUP].add(app.nextid)
    if audit is not None:
        audit.append({'name':GROUP,'owner':'preview','min':np.min([b[0] for b in bounds],0).tolist(),'max':np.max([b[1] for b in bounds],0).tolist(),'triangles':sum(b[2] for b in bounds),'asset':NVIDIA_SOURCE,'source_sha256':hashlib.sha256(NVIDIA_V8.read_bytes()).hexdigest(),'hoist_source':NVIDIA_CRANE_SOURCE,'hoist_source_triangles':1997424,'display_detail':display_detail,'crane_display_triangles':sum(len(p.index)//3 for p,_,_ in rows),'engine_display_triangles':sum(len(r[3])//3 for r in engine_source[2]),'crane_pose_scale':NVIDIA_CRANE_SCALE,'crane_local_offset':NVIDIA_CRANE_OFFSET.tolist()})
    return app.finish()

def append_engine_hoist(doc,blob,parts,position,yaw=0.,scale=1.,audit=None,engine="nvidia",detail=None):
    """Anchor at physical floor (x,y,z), +Y heading. Optional detail="source"
    or SAV_GARAGE_HOIST_FULL_DETAIL=1 opts out of the display derivative."""
    if engine=="nvidia":return _append_nvidia_crane_station(doc,blob,parts,position,yaw,scale,audit,detail)
    app=_Append(doc,blob,parts,1024)
    R=_rotation("y",yaw);delta=np.asarray(position,float)
    bounds=[]
    def emit(slot,xyz,normal,ix,uv):
        xyz=xyz@R.T*scale+delta
        bounds.append((xyz.min(0),xyz.max(0),len(ix)//3))
        parts.append((app.nextid,slot,xyz.astype("<f4"),_unit(normal@R.T).astype("<f4"),ix))
        parts.source.append(({"TEXCOORD_0":app.accessor(uv)},R))
    ids={
        "red":_coat(app),
        "weld":_material(app,"fused steel weld seams",(.26,.27,.28),.59,.75),
        "label":_hoist_label(app),
        "dark":_material(app,"heat treated satin steel",(.055,.061,.069),.56,.72),
        "pin":_material(app,"zinc shoulder pins and chromed rod",(.62,.65,.66),.23,.91),
        "chain":_material(app,"oiled alloy chain links",(.25,.276,.288),.31,.88),
        "rubber":_material(app,"molded black caster treads",(.019,.023,.028),.77,0),
    }
    modern=engine in ("ignition","nvidia")
    for (_,name),(v,n,i,u) in _hoist(modern,engine=="nvidia").batches.items():
        v=np.asarray(v);n=np.asarray(n)
        uv=room_uv(v,n,"steel")*4.4 if name=="red" else np.asarray(u)
        emit(ids[name],v,n,np.array(i,dtype="u4"),uv)
    if engine=="nvidia":
        _emit_nvidia(app,emit)
    elif modern:
        _emit_ignition(app,emit)
    else:
        orig,b,v,n,uv,ix=_engine()
        mat=copy.deepcopy(orig["materials"][0])
        mat["name"]="Textured V8 (display plinth removed)"
        mat["extras"]={"assetSource":SOURCE,"license":"CC0-1.0","geometry":"V8 mesh from Mint; plinth omitted for suspension"}
        targets={}
        for j,t in enumerate(orig["textures"]):
            img=orig["images"][t["source"]]
            vw=orig["bufferViews"][img["bufferView"]];off=vw.get("byteOffset",0)
            raw=b[off:off+vw["byteLength"]]
            mime=img["mimeType"]
            if img["name"]=="orm":
                with Image.open(io.BytesIO(raw)) as pil:
                    orm=np.array(pil.convert("RGB"))
                # Workshop-used small block, not a mirror-polished display piece.
                orm[:,:,1]=np.maximum(orm[:,:,1],94)
                orm[:,:,2]=(orm[:,:,2].astype(float)*.84).astype(np.uint8)
                out=io.BytesIO();Image.fromarray(orm).save(out,format="PNG")
                raw=out.getvalue();mime="image/png"
            ims=doc.setdefault("images",[]);ims.append({"name":img["name"],"mimeType":mime,"bufferView":app.view(raw)})
            dst=doc.setdefault("textures",[]);targets[j]=len(dst);dst.append({"source":len(ims)-1})
        for container in (mat,mat["pbrMetallicRoughness"]):
            for key,val in container.items():
                if key.endswith("Texture"):val["index"]=targets[val["index"]]
        slots=doc.setdefault("materials",[]);slots.append(mat)
        emit(len(slots)-1,v,n,ix,uv)
    app.groups[GROUP].add(app.nextid)
    if audit is not None:
        audit.append({"name":GROUP,"owner":"preview","min":np.min([b[0] for b in bounds],0).tolist(),
                      "max":np.max([b[1] for b in bounds],0).tolist(),"triangles":sum(b[2] for b in bounds),
                      "asset":NVIDIA_SOURCE if engine=="nvidia" else IGNITION_SOURCE if modern else SOURCE,"source_sha256":hashlib.sha256((NVIDIA_V8 if engine=="nvidia" else IGNITION if modern else ASSET).read_bytes()).hexdigest()})
    return app.finish()











