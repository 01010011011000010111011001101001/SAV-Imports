"""Persistent body pictures. Projection is in source car space; PNG alpha is geometrically cut out."""
import base64, hashlib, io, math
from pathlib import Path
from functools import lru_cache
import numpy as np
from PIL import Image,ImageOps
MAX_PICTURES=6
MAX_BYTES=2*1024*1024
MAX_TOTAL=2*1024*1024
MAX_TRIANGLES=120000
DEFAULT_SURFACE_MM=8.0
MIN_SURFACE_MM=2.0
MAX_SURFACE_MM=20.0

def read_picture(path):
    path=Path(path)
    if path.stat().st_size>16*1024*1024:raise ValueError("Picture file exceeds 16 MB.")
    with Image.open(path) as im:
        if im.format not in ("PNG","JPEG"):raise ValueError("Select a PNG or JPEG picture.")
        if im.width*im.height>16000000:raise ValueError("Picture dimensions are too large.")
        im=ImageOps.exif_transpose(im).convert("RGBA");im.info.clear();im.thumbnail((1024,1024))
        if im.getchannel("A").getextrema()[1]<128:raise ValueError("Picture is completely transparent.")
        data=io.BytesIO();im.save(data,format="PNG",optimize=True);raw=data.getvalue()
    if len(raw)>MAX_BYTES:raise ValueError("Picture exceeds the 2 MB saved-image limit; use a smaller picture.")
    return {"name":path.name,"png":base64.b64encode(raw).decode("ascii"),"width":.5,"angle":0.,"surface_mm":DEFAULT_SURFACE_MM,"centre":None,"normal":None}

def normalize(rows):
    if not isinstance(rows,list) or len(rows)>MAX_PICTURES:raise ValueError("Too many pictures.")
    result=[];total=0
    for r in rows:
        if not isinstance(r,dict):raise ValueError("Invalid picture record.")
        encoded=r["png"]
        if not isinstance(encoded,str) or len(encoded)>MAX_BYTES*4//3+8:raise ValueError("Picture data exceeds size limit.")
        raw=base64.b64decode(encoded,validate=True);total+=len(raw)
        if total>MAX_TOTAL or len(raw)>MAX_BYTES:raise ValueError("Total picture data exceeds limit.")
        picture_data(encoded)
        width=float(r["width"]);angle=float(r["angle"]);surface=float(r.get("surface_mm",DEFAULT_SURFACE_MM))
        if not math.isfinite(surface) or not MIN_SURFACE_MM<=surface<=MAX_SURFACE_MM:raise ValueError("Picture surface offset must be 2–20 mm.")
        if not math.isfinite(width) or not .025<=width<=3 or not math.isfinite(angle):raise ValueError("Invalid picture placement.")
        c=r.get("centre");n=r.get("normal")
        if (c is None)!=(n is None):raise ValueError("Incomplete picture placement.")
        if c is not None:
            c=np.asarray(c,float);n=np.asarray(n,float)
            if c.shape!=(3,) or n.shape!=(3,) or not np.isfinite(c).all() or not np.isfinite(n).all() or np.linalg.norm(n)<1e-8:raise ValueError("Invalid picture surface.")
            n=(n/np.linalg.norm(n)).tolist();c=c.tolist()
        result.append({"name":str(r.get("name","Picture"))[:120],"png":encoded,"width":width,"angle":angle%360,"surface_mm":surface,"centre":c,"normal":n})
    return result

@lru_cache(maxsize=6)
def picture_data(encoded):
    raw=base64.b64decode(encoded,validate=True)
    with Image.open(io.BytesIO(raw)) as im:
        if im.format!="PNG" or max(im.size)>1024 or min(im.size)<1:raise ValueError("Invalid saved picture.")
        im=im.convert("RGBA")
        w,h=im.size
        if max(w,h)/min(w,h)>20:raise ValueError('Picture aspect ratio exceeds 20:1.')
        # Alpha occupancy grid keeps geometry bounded; all opaque pictures use one rectangle.
        a=im.getchannel("A")
        if a.getextrema()[0]>=128:rects=((0.,0.,1.,1.),)
        else:
            a.thumbnail((64,64),Image.Resampling.BOX)
            mask=np.asarray(a)>=128;gh,gw=mask.shape
            active={};rects=[]
            for y,row in enumerate(mask):
                edges=np.flatnonzero(np.diff(np.r_[False,row,False]))
                runs=set(zip(edges[::2],edges[1::2]))
                for p,y0 in list(active.items()):
                    if p not in runs:
                        rects.append((p[0]/gw,y0/gh,p[1]/gw,y/gh));del active[p]
                for p in runs:active.setdefault(p,y)
            for p,y0 in active.items():rects.append((p[0]/gw,y0/gh,p[1]/gw,1.))
            rects=tuple(rects)
            if not rects:raise ValueError("Picture has no printable opaque region.")
        rgb=im.convert("RGB")
        # Native encoding uses a conventional power-of-two square texture; the
        # original aspect ratio remains in the projected geometry.
        side=max(4,2**math.ceil(math.log2(max(w,h))))
        rgb=rgb.resize((side,side),Image.Resampling.LANCZOS)
        # no alpha channel in native diffuse: geometry conveys the actual cutout
        out=io.BytesIO();rgb.save(out,format="PNG",optimize=True)
    return out.getvalue(),w/h,rects

def eligible(material):
    if material.get("alphaMode","OPAQUE")!="OPAQUE":return False
    if material.get("extensions",{}).get("KHR_materials_transmission",{}).get("transmissionFactor",0):return False
    words=material.get("name","").lower()
    return not any(x in words for x in ("glass","window","tyre","tire","headlight","taillight","windscreen","windshield","rubber"))

def frame(row,scale,rotation):
    if row["centre"] is None:return None
    c=np.asarray(row["centre"])*rotation;normal=np.asarray(row["normal"])*rotation
    up=np.array([0.,1.,0.]);up-=normal*float(up@normal)
    if np.linalg.norm(up)<.1:
        up=np.array([0.,0.,-1.]);up-=normal*float(up@normal)
    up/=np.linalg.norm(up);right=np.cross(up,normal)
    ang=math.radians(row["angle"]);right,up=right*math.cos(ang)+up*math.sin(ang),up*math.cos(ang)-right*math.sin(ang)
    _,ratio,rects=picture_data(row["png"]);w=row["width"]/scale;h=w/ratio
    if h>3/scale:w*=3/(h*scale);h=3/scale
    return c,normal,right,up,w,h,np.asarray(rects,float)

def clip(poly,axis,limit,sign):
    out=[]
    if len(poly)==0:return out
    old=poly[-1];old_d=(old[axis]-limit)*sign
    for p in poly:
        d=(p[axis]-limit)*sign
        if (d>=0)!=(old_d>=0):
            t=old_d/(old_d-d);out.append(old+(p-old)*t)
        if d>=0:out.append(p)
        old,old_d=p,d
    return out

def project(row,v,n,faces,scale,rotation):
    f=frame(row,scale,rotation)
    if f is None or not len(faces):return None
    c,normal,right,up,w,h,rects=f
    pts=(np.asarray(v,float)-c);uvz=np.c_[pts@right/w+.5,.5-pts@up/h,pts@normal]
    face_coords=uvz[faces]
    lo=face_coords.min(1);hi=face_coords.max(1)
    depth=max(.035/scale,min(w,h)*.3)
    ids=np.flatnonzero((lo[:,0]<1)&(hi[:,0]>0)&(lo[:,1]<1)&(hi[:,1]>0)&(lo[:,2]<depth)&(hi[:,2]>-depth))
    if not len(ids):return None
    verts=[];norm=[];uv=[];indices=[]
    for i in ids:
        face=faces[i];p=v[face];nn=n[face]
        fn=np.cross(p[1]-p[0],p[2]-p[0]);fl=np.linalg.norm(fn)
        if fl<1e-10 or float(fn@normal)/fl<.45:continue
        coords=face_coords[i];poly0=np.c_[coords,p,nn]
        candidate=rects[(rects[:,0]<hi[i,0])&(rects[:,2]>lo[i,0])&(rects[:,1]<hi[i,1])&(rects[:,3]>lo[i,1])]
        for x,y,X,Y in candidate:
            poly=poly0
            for axis,limit,sign in ((0,x,1),(0,X,-1),(1,y,1),(1,Y,-1),(2,-depth,1),(2,depth,-1)):
                poly=clip(poly,axis,limit,sign)
                if len(poly)<3:break
            if len(poly)<3:continue
            a=np.asarray(poly);base=len(verts)
            # Native positions are quantized; a 1.5 mm shell can collapse back
            # into the painted mesh. Lift along a verified outward normal.
            outward=a[:,6:9].copy()
            outward/=np.maximum(np.linalg.norm(outward,axis=1,keepdims=True),1e-10)
            face_normal=fn/fl
            outward[(outward@face_normal)<.35]=face_normal
            verts.extend(a[:,3:6]+outward*(float(row.get("surface_mm",DEFAULT_SURFACE_MM))*.001/scale))
            norm.extend(outward);uv.extend(a[:,:2])
            for j in range(1,len(a)-1):
                if np.linalg.norm(np.cross(a[j,3:6]-a[0,3:6],a[j+1,3:6]-a[0,3:6]))>1e-10:indices.append([base,base+j,base+j+1])
            if len(indices)>MAX_TRIANGLES:raise ValueError("Picture projection is too complex; select a smaller picture.")
    if not indices:return None
    vv=np.asarray(verts,np.float32);nn=np.asarray(norm,np.float32);nn/=np.maximum(np.linalg.norm(nn,axis=1,keepdims=True),1e-10)
    return vv,nn,np.asarray(uv,np.float32),np.asarray(indices,np.uint32)

def add_material(doc,blob,row):
    from fit_export import append_view
    raw,*_=picture_data(row["png"])
    images=doc.setdefault("images",[]);textures=doc.setdefault("textures",[]);samplers=doc.setdefault("samplers",[])
    sampler={"magFilter":9729,"minFilter":9729,"wrapS":33071,"wrapT":33071}
    if sampler not in samplers:samplers.append(sampler)
    images.append({"bufferView":append_view(doc,blob,raw),"mimeType":"image/png","name":"SAV picture texture"})
    textures.append({"source":len(images)-1,"sampler":samplers.index(sampler)})
    slot=len(doc["materials"])
    doc["materials"].append({"name":"SAV picture decal","pbrMetallicRoughness":{"baseColorFactor":[1,1,1,1],"baseColorTexture":{"index":len(textures)-1},"metallicFactor":0.,"roughnessFactor":.38}})
    return slot

def append_preview(fit,parts,doc,blob,hide,offset,scale):
    from fit_export import attr
    rows=getattr(fit,"picture_decals",[]);count=0;visible=set()
    rotation=np.array([-1.,1.,-1.]) if fit.import_yaw==180 else np.ones(3)
    for i,row in enumerate(rows):
        if row["centre"] is None:continue
        slot=None
        for (_,mat,v,n,ix),own,concealed in zip(fit.source_parts,fit.wheel_face_masks,hide):
            if not eligible(fit.source_doc["materials"][mat] if mat>=0 else {}):continue
            faces=ix.reshape(-1,3)[(own<0)&~concealed]
            mesh=project(row,v,n,faces,scale,rotation)
            if mesh is None:continue
            visible.add(i)
            if slot is None:slot=add_material(doc,blob,row)
            vv,nn,uv,ii=mesh;count+=len(ii)
            if count>MAX_TRIANGLES:raise ValueError('Picture projection is too complex. Use fewer or smaller pictures.')
            verts=((vv*scale+offset-fit.center)*fit.factor).astype("f")
            parts.append((97000+i,slot,verts,nn,ii.ravel()))
            parts.source.append(({"TEXCOORD_0":attr(doc,blob,uv,"VEC2")},np.eye(3)))

    fit.view.picture_visible_indices=visible
