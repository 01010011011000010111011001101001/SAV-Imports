"""Bounded background turntable for the side-only diagnostic chart regions."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import io, math, time, zlib
import numpy as np
from PIL import Image
from garage_diagnostics import _car_geo,_car_parts,_view_projection,_current_geometry
from garage_lg_diagnostics import OLED,CURVED,_payload

FRAME_COUNT=72
INTERVAL_MS=92
_POOL=ThreadPoolExecutor(max_workers=1,thread_name_prefix="sav-diagnostic-motion")
_JOBS={}
LAYOUTS={"tv":(OLED,"Geometry"),"curve_left":(CURVED,"Workshop / fit"),"curve_right":(CURVED,"Annex / inspection")}

def layout_for(key,label):
    return next((name for name,pair in LAYOUTS.items() if pair==(key,label)),None)

def _template(layout):
    key,label=LAYOUTS[layout]
    # Original chart background, rebuilt using the real chart generators.
    blank=Image.new("RGBA",(1,1))
    stub={"key":"blank","side":blank,"top":blank,"triangles":0,"materials":0,"axes":"-"}
    if key==OLED:
        im=_current_geometry(stub)
        W,H=2048,1156
        scaled=(W,1152)
        stretched=im.resize(scaled,Image.Resampling.LANCZOS)
        full=Image.new("RGB",(W,H),(12,18,27));full.paste(stretched,(0,2))
        # _current_geometry uses paste_scan rectangle (299,292,1397,603).
        rect=(315,311,1493,648)
        window=(319,314,1490,645)
    else:
        data,_=_payload(label,key,stub)
        with Image.open(io.BytesIO(data)) as src:full=src.convert("RGB")
        W,H=full.size;a=round(W*.49);b=round(W*.80)
        left=35 if layout=="curve_left" else a
        right=a-25 if layout=="curve_left" else b-25
        rect=(left+23,215,right-23,H-105)
        window=rect
    return full.size,rect,tuple(v-rect[i%2] for i,v in enumerate(window)),full.crop(rect)

def _projected_frames(geo):
    tri,norm,slot,lo,hi,_=geo
    long_axis=0 if hi[0]-lo[0]>=hi[2]-lo[2] else 2
    cross_axis=2 if long_axis==0 else 0
    center=((lo+hi)*.5).astype(np.float32)
    tri=tri-center
    # Constant world scale and center for every yaw, no breathing when looking
    # end-on; use real corner radius rather than crop-fitting each view.
    radius=float(np.sqrt(np.square(tri[:,:,0])+np.square(tri[:,:,2])).max())
    low=np.array([-radius,float(lo[1]-center[1]),-radius]);high=np.array([radius,float(hi[1]-center[1]),radius])
    rt=np.empty_like(tri);rn=np.empty_like(norm)
    rt[:,:,1]=tri[:,:,1];rn[:,1]=norm[:,1]
    for i in range(FRAME_COUNT):
        angle=i*math.tau/FRAME_COUNT;c=math.cos(angle);s=math.sin(angle)
        rt[:,:,long_axis]=tri[:,:,long_axis]*c+tri[:,:,cross_axis]*s
        rt[:,:,cross_axis]=tri[:,:,cross_axis]*c-tri[:,:,long_axis]*s
        rn[:,long_axis]=norm[:,long_axis]*c+norm[:,cross_axis]*s
        rn[:,cross_axis]=norm[:,cross_axis]*c-norm[:,long_axis]*s
        yield _view_projection(rt,rn,slot,low,high,"side",long_axis,(740,237))

@dataclass
class Frames:
    size:tuple
    box:tuple
    poses:list

def _build(parts,doc,layouts):
    geo=_car_geo(_car_parts(parts,doc))
    if geo is None:return {}
    templates={key:_template(key) for key in layouts}
    # Compress spatially simple RGB crops once in the worker; no per-tick image re-encoding.
    result={key:Frames(size,box,[]) for key,(size,box,_,_) in templates.items()}
    for im in _projected_frames(geo):
        if im is None:return {}
        for key,(_,_,(x0,y0,x1,y1),base) in templates.items():
            q=im.copy()
            q.thumbnail((x1-x0,y1-y0),Image.Resampling.LANCZOS)
            patch=base.copy();patch.paste(q,(x0+(x1-x0-q.width)//2,y0+(y1-y0-q.height)//2),q)
            result[key].poses.append(zlib.compress(patch.tobytes(),1))
    return result

def request(parts,doc):
    mats=doc.get("materials",())
    metadata=[m["extras"] for m in mats if m.get("extras",{}).get("motionLayout")]
    if not metadata:return None
    layout=tuple(sorted({m["motionLayout"] for m in metadata}))
    key=(metadata[0]["fitScan"],layout)
    if not key[0]:return None
    job=_JOBS.get(key)
    if job is not None:return job
    # No unbounded queue if the user rapid-switches cars during preparation.
    if any(not prev.done() for prev in _JOBS.values()):return None
    while len(_JOBS)>=2:_JOBS.pop(next(iter(_JOBS)))
    job=_POOL.submit(_build,parts,doc,layout);_JOBS[key]=job
    return job

def frame_at(start,now=None):
    elapsed=max(0.,(time.monotonic() if now is None else now)-start)
    return int(elapsed*1000/INTERVAL_MS)%FRAME_COUNT

def patch_pixels(frames,index,actual_size):
    x0,y0,x1,y1=frames.box;W,H=frames.size;w,h=actual_size
    a,b,c,d=round(x0*w/W),round(y0*h/H),round(x1*w/W),round(y1*h/H)
    raw=zlib.decompress(frames.poses[index])
    if (w,h)!=(W,H):
        im=Image.frombytes("RGB",(x1-x0,y1-y0),raw)
        raw=im.resize((c-a,d-b),Image.Resampling.LANCZOS).tobytes()
    return a,b,c-a,d-b,raw
