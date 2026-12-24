"""Exact NVIDIA SimReady exterior lower-wall crop, with original material UVs.
The exterior plane faces inward; only unseen rear thickness is compressed to
match the existing facade envelope. Repeated cut modules span any room wall;
end caps are emitted once, and internal joins have no duplicate coplanar faces.
"""
from pathlib import Path
from functools import lru_cache
import numpy as np
import json
ROOT=Path(__file__).resolve().parent/'assets'/'gallery_selected'/'modular_warehouse_a12_h10m_straight_a01'
HEIGHT=3.38
WIDTH=6.78
DEPTH=.265 # Existing outer boundary -.230 to inward facade +.035.
FRONT=.035

@lru_cache(maxsize=1)
def _source():
    a=np.load(ROOT/'cropped_lower_wall.npz');p=a['positions'].astype(float);n=a['normals'];uv=a['uv'].astype(float);idx=a['indices'].reshape(-1,3)
    # Original USD has <30um source transform noise; exact nominal physical
    # dimensions make modular joins coincide bit-for-bit at room boundaries.
    p[:,0]=(p[:,0]-p[:,0].min())/np.ptp(p[:,0])*WIDTH-WIDTH*.5
    p[:,1]=(p[:,1]-p[:,1].min())/np.ptp(p[:,1])*HEIGHT
    p[:,2]=(p[:,2]-p[:,2].max())/np.ptp(p[:,2])*DEPTH+FRONT
    # Remove source transform sub-micrometre numerical wobble on planar faces.
    # This is not surface reshaping: exact nominal front/back planes and all
    # adjoining edge vertices now coincide for clipped modular joins.
    for axis,bounds in ((0,(-WIDTH*.5,WIDTH*.5)),(1,(0.,HEIGHT)),(2,(FRONT-DEPTH,FRONT))):
        for limit in bounds:p[np.abs(p[:,axis]-limit)<1e-5,axis]=limit
    return p,n,uv,idx

def _clip(poly,axis,value,keep_positive):
    result=[]
    for a,b in zip(poly,np.roll(poly,-1,axis=0)):
        da=(a[axis]-value)*(1 if keep_positive else -1);db=(b[axis]-value)*(1 if keep_positive else -1)
        ai=da>=-1e-9;bi=db>=-1e-9
        if ai:result.append(a.copy())
        if ai!=bi:
            p=a+(b-a)*(da/(da-db));p[axis]=value;result.append(p)
    return np.asarray(result)

def _emit(w,poly):
    if len(poly)<3:return
    # Side-local transform is a reflection in every wall orientation. Reverse
    # triangle winding after that reflection so outward source face normal
    # actually points inward into our room, including physical normal maps.
    origin=w.transform((0.,0.,0.));matrix=np.column_stack([w.transform(x)-origin for x in ((1.,0.,0.),(0.,1.,0.),(0.,0.,1.))]);reverse=np.linalg.det(matrix)<0.
    # Drop near-coincident clipping corners; preserve exact source triangles/UV.
    for j in range(1,len(poly)-1):
        a,b,c=poly[[0,j,j+1]]
        if np.linalg.norm(np.cross(b[:3]-a[:3],c[:3]-a[:3]))<1e-9:continue
        if reverse:b,c=c,b
        w.quad('warehouse_wall',a[:3],b[:3],c[:3],c[:3],uv=[a[3:].tolist(),b[3:].tolist(),c[3:].tolist(),c[3:].tolist()])

def build_warehouse_wall(w,span,phase=0.):
    """Populate a local side span using the actual lower wall mesh and texture.
    `phase` is tile-centre offset relative to this section (keeps shared main/
    annex front and back UVs consistent). Exterior at z=.035, rear at -.23.
    """
    span=float(span);p,n,uv,ix=_source();low=-span;high=span
    first=int(np.floor((low-phase-WIDTH*.5)/WIDTH));last=int(np.ceil((high-phase+WIDTH*.5)/WIDTH))
    for k in range(first,last+1):
        dx=phase+k*WIDTH
        if dx+WIDTH*.5<=low+1e-9 or dx-WIDTH*.5>=high-1e-9:continue
        v=p.copy();v[:,0]+=dx
        for tri in ix:
            # Internal repeated side caps are omitted; only physical wall-end
            # caps below are emitted. Original visible exterior, reverse and
            # top/bottom crop triangles keep their source UVs unchanged.
            if abs(float(n[tri[0],0]))>.99:continue
            poly=np.c_[v[tri],uv[tri]];poly=_clip(poly,0,low,True)
            if len(poly)>=3:poly=_clip(poly,0,high,False);_emit(w,poly)
    # A single source-material side cap at each fitted boundary. Invisible
    # original slab depth is already adapted to the prior envelope.
    for side in (-1,1):
        ids=np.flatnonzero(n[:,0]*side>.99);fit=np.linalg.lstsq(np.c_[p[ids,1],p[ids,2],np.ones(len(ids))],uv[ids],rcond=None)[0]
        x=side*span;a=np.array([[x,0.,FRONT-DEPTH],[x,HEIGHT,FRONT-DEPTH],[x,HEIGHT,FRONT],[x,0.,FRONT]])
        if side<0:a=a[::-1]
        t=np.c_[a[:,1],a[:,2],np.ones(4)]@fit
        _emit(w,np.c_[a,t])
    return w.batches
