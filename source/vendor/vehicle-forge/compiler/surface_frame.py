"""Frame generation in final mesh space, including mirrored UVs."""
from math import hypot, isfinite


def sub(a,b):
    return tuple(x-y for x,y in zip(a,b))


def cross(a,b):
    return tuple(a[i-2]*b[i-1]-a[i-1]*b[i-2] for i in range(3))


def dot(a,b):
    return sum(x*y for x,y in zip(a,b))


def unit(v):
    size=hypot(*v)
    if not isfinite(size) or size<1e-12:
        raise ValueError("degenerate surface vector")
    return tuple(x/size for x in v)


def accumulate(target,face,v):
    for i in face:
        for j in range(3):
            target[i][j]+=v[j]


def normals(points,indices):
    sums=[[0.,0.,0.] for _ in points]
    for k in range(0,len(indices),3):
        a,b,c=face=indices[k:k+3]
        accumulate(sums,face,cross(sub(points[b],points[a]),sub(points[c],points[a])))
    return [unit(v) for v in sums]


def tangents(points,ns,uv,indices):
    ts=[[0.,0.,0.] for _ in points]
    bs=[[0.,0.,0.] for _ in points]
    if uv:
        for k in range(0,len(indices),3):
            a,b,c=face=indices[k:k+3]
            u,v=sub(uv[b],uv[a])
            s,t=sub(uv[c],uv[a])
            d=u*t-v*s
            if abs(d)<1e-12:
                continue
            edges=list(zip(sub(points[b],points[a]),sub(points[c],points[a])))
            accumulate(ts,face,[(t*x-v*y)/d for x,y in edges])
            accumulate(bs,face,[(u*y-s*x)/d for x,y in edges])
    for n,t,b in zip(ns,ts,bs,strict=True):
        n=unit(n)
        proj=dot(n,t)
        axis=sub(t,[proj*x for x in n])
        if hypot(*axis)<1e-12:
            axis=cross((0,0,1) if abs(n[2])<.9 else (1,0,0),n)
        axis=unit(axis)
        yield (*axis,-1 if dot(cross(n,axis),b)<0 else 1)
