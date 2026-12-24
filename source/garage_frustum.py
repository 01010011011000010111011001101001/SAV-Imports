"""Conservative visibility proof for optional Paint draw submissions.

Only an entire mesh AABB strictly outside one homogeneous clip plane can
be rejected. Partial overlap, eye-plane crossings and uncertain numerical
cases are retained. The caller supplies the actual pass GL matrices.
"""
import numpy as np

REL_TOL=64*np.finfo(np.float32).eps

def extents(parts,candidates):
    groups={}
    invalid=set()
    for mid,_,v,_,_ in parts:
        if mid not in candidates or mid in invalid:continue
        a=np.asarray(v)
        if a.ndim!=2 or a.shape[1]!=3 or not len(a):continue
        lo=a.min(0);hi=a.max(0)
        if not np.isfinite(lo).all() or not np.isfinite(hi).all():
            invalid.add(mid)
            groups.pop(mid,None)
            continue
        if mid in groups:
            p,q=groups[mid];lo=np.minimum(lo,p);hi=np.maximum(hi,q)
        groups[mid]=(lo,hi)
    ids=list(groups)
    if not ids:return (),np.empty((0,3)),np.empty((0,3))
    b=np.asarray(list(groups.values()),dtype=np.float64)
    return tuple(ids),b[:,0],b[:,1]

def outside(ids,lo,hi,modelview,projection):
    if not len(ids):return set()
    # glGetMatrix writes its 16 values in OpenGL's column-major order.
    m=np.asarray(modelview,dtype=np.float64).reshape(-1).reshape(4,4,order="F")
    p=np.asarray(projection,dtype=np.float64).reshape(-1).reshape(4,4,order="F")
    mp=p@m
    if not (np.isfinite(mp).all() and np.isfinite(m).all() and np.isfinite(p).all()):return set()
    coeff=np.vstack((mp[3]+mp[:3],mp[3]-mp[:3]))
    xyz=coeff[:,:3]
    support=np.maximum(lo[:,None,:]*xyz,hi[:,None,:]*xyz).sum(2)+coeff[:,3]
    # Bound roundoff using absolute two-stage matrix operations, not just
    # combined coefficients (which may be small after cancellation).
    magnitude=np.maximum(np.abs(lo),np.abs(hi))
    hom=np.c_[magnitude,np.ones(len(ids))]
    precision=(hom@np.abs(m).T)@np.abs(p).T
    error=REL_TOL*(1.+np.c_[precision[:,:3]+precision[:,3:4],precision[:,:3]+precision[:,3:4]])
    misses=np.any(support < -error,axis=1)
    return {ids[j] for j in np.flatnonzero(misses)}
