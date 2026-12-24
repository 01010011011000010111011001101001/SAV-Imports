"""Conservative vertical mounting-foot contact on reviewed source triangles."""
from __future__ import annotations
import numpy as np

def foot_samples(points,matrix):
    p=np.asarray(points,float);m=np.asarray(matrix,float)
    lo,hi=p.min(0),p.max(0);span=hi-lo
    feet=p[p[:,1]<=lo[1]+max(.002,span[1]*.08)]
    if len(feet)<3:return np.empty((0,3))
    # Keep unique spatial samples, not vertex count biased by tessellation.
    feet=np.unique(np.round(feet,4),axis=0)
    world=feet@m[:3,:3].T+m[:3,3]
    if len(world)>96:
        ids=np.linspace(0,len(world)-1,96).astype(int);world=world[ids]
    return world

def resolve_contact(samples,triangles,owners,tolerance=.07):
    """Actual projected triangle intersections near mounting-foot height."""
    samples=np.asarray(samples,float);tri=np.asarray(triangles,float);owners=np.asarray(owners,dtype=object)
    if len(samples)<3 or not len(tri):return {"status":"manual","reason":"No reliable mounting foot contact. Choose the reviewed mount."}
    a=tri[:,0];b=tri[:,1];c=tri[:,2]
    e=b-a;f=c-a;det=e[:,0]*f[:,2]-e[:,2]*f[:,0]
    hits=[]
    for p in samples:
        ok=np.abs(det)>1e-10
        if not np.any(ok):continue
        q=p-a;den=np.where(ok,det,1.)
        u=(q[:,0]*f[:,2]-q[:,2]*f[:,0])/den;v=(e[:,0]*q[:,2]-e[:,2]*q[:,0])/den
        y=a[:,1]+u*e[:,1]+v*f[:,1]
        # Contact can be slightly recessed/intersecting during manual fit.
        hit=ok&(u>=-1e-6)&(v>=-1e-6)&(u+v<=1.000001)&(abs(y-p[1])<=tolerance)
        if not hit.any():continue
        ids=np.flatnonzero(hit);best=ids[np.argmax(y[ids])]
        tied=ids[abs(y[ids]-y[best])<.002]
        labels={owners[i] for i in tied}
        hits.append(next(iter(labels)) if len(labels)==1 else None)
    # Require real supported contact across most sampled foot area; reject
    # mixed or unsupported owner rather than choosing a nearest group.
    coverage=len(hits)/len(samples)
    labels=set(hits)
    if coverage<.60 or len(labels)!=1 or None in labels:
        return {"status":"manual","reason":"Mounting feet have mixed, missing or ambiguous surface contact. Choose a mount manually.","coverage":coverage}
    return {"status":"suggested","mount":next(iter(labels)),"coverage":coverage,"reason":"Mounting feet contact one reviewed surface. Inspect before applying."}

def studio_mount_contact(studio,asset,matrix):
    samples=foot_samples(asset.points,matrix)
    if len(samples)<3:return {"status":"manual","reason":"No reliable mounting feet detected. Choose a mount manually."}
    doc,blob,source,starts,names=studio.review_original
    center=np.asarray(studio.review_model_center);scale=float(studio.review_model_scale)
    lo=samples.min(0)-.08;hi=samples.max(0)+.08
    selected=[];labels=[]
    glass=np.asarray(getattr(studio,"review_glass_owner",[]))
    for part,start in zip(source,starts):
        _,mat,v,n,ix=part;ids=ix.reshape(-1,3)
        if not len(ids):continue
        pts=v[ids]/scale+center
        candidate=((pts.max(1)>=lo)&(pts.min(1)<=hi)).all(1)
        for i in np.flatnonzero(candidate):
            index=int(start)+int(i);owner=int(studio.face_owner[index])
            # Sliding glass has independent ownership: never silently classify
            # contacts on the pane as fixed body, even if panel owner overlaps.
            if len(glass)>index and glass[index]>=0:label=None
            elif owner<0:label="body"
            else:
                name=names[owner];role=studio.review_motion_groups.get(name,{}).get("role")
                if role in ("bonnet","boot","hatch","door","wheel"):
                    label=name if studio.decisions.get(name) is True and role in ("bonnet","boot","hatch") else None
                elif role in ("sliding-window candidate","wiper candidate","steering"):label=None
                else:label="body" if role in ("fixed/unreviewed","body",None) else None
            selected.append(pts[i]);labels.append(label)
    result=resolve_contact(samples,selected,labels)
    # A spoiler can mount to rear deck or body; bonnet scoops to confirmed hood or body.
    if result.get("status")=="suggested" and result["mount"]!="body":
        role=studio.review_motion_groups.get(result["mount"],{}).get("role")
        allowed=("bonnet",) if asset.category=="bonnet" else ("boot","hatch")
        if role not in allowed:return {"status":"manual","reason":"Mounting feet touch a different moving panel. Choose a reviewed mount."}
    return result
