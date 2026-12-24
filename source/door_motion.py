"""Shared source-space hinges used by Review, fitted manifests and overlay runtime."""
import math
import numpy as np

def front_sign(groups):
    wheels=[g for g in groups if g.get("role")=="wheel"]
    front=[(g["lo"][2]+g["hi"][2])/2 for g in wheels if "front" in g["name"].lower()]
    rear=[(g["lo"][2]+g["hi"][2])/2 for g in wheels if "rear" in g["name"].lower()]
    return 1 if front and rear and sum(front)/len(front)>sum(rear)/len(rear) else -1

def preview_front_sign(groups):
    """Resolve the actual front for Review; anonymous meshes may face either Z direction."""
    groups=list(groups)
    wheels=[g for g in groups if g.get("role")=="wheel"]
    steering=[g for g in groups if g.get("role")=="steering"]
    seats=[g for g in groups if g.get("role") in ("seat","seat candidate")]
    def z(g):
        return float((np.asarray(g["lo"])+np.asarray(g["hi"]))[2]/2)
    if steering:
        grip=steering[0].get("steering_reference")
        sz=float(grip[2]) if grip is not None else z(steering[0])
        if seats:
            # The driver's seat is behind the steering rim, even for a +Z-facing import.
            nearest=min(seats,key=lambda g: abs(z(g)-sz))
            delta=sz-z(nearest)
            if abs(delta)>.12:return 1 if delta>0 else -1
    explicit=[g for g in wheels if "explicit matching source wheel corner" in g.get("confidence","").lower()]
    if len(explicit)>=2 and any("front" in g["name"].lower() for g in explicit) and any("rear" in g["name"].lower() for g in explicit):
        return front_sign(explicit)
    if len(wheels)>=2:
        ends=[z(g) for g in wheels];lo=min(ends);hi=max(ends);mid=(lo+hi)/2;span=hi-lo
        if span>.3:
            nose=[g for g in groups if g.get("role") in ("bonnet","hood")]
            tail=[g for g in groups if g.get("role") in ("boot","trunk","hatch")]
            if nose and abs(z(nose[0])-mid)>.12*span:return 1 if z(nose[0])>mid else -1
            if tail and abs(z(tail[0])-mid)>.12*span:return -1 if z(tail[0])>mid else 1
            if steering and abs(sz-mid)>.06*span:return 1 if sz>mid else -1
    return front_sign(groups)

def settings(group,motion=None):
    role=group.get("role")
    motion=motion or {}
    hinge=motion.get("hinge",{})
    mode=hinge.get("mode","side")
    if mode not in ("side","gullwing"):mode="side"
    edge=hinge.get("edge","front")
    if edge not in ("front","rear"):edge="front"
    try:angle=float(hinge.get("angle",65))
    except (ValueError,TypeError):angle=65
    if not math.isfinite(angle):angle=65
    return {"mode":mode,"edge":edge,"angle":max(5.,min(120.,angle))}

def definition(group,groups,motion=None,*,front_override=None):
    role=group.get("role");cfg=settings(group,motion)
    full_lo=np.asarray(group["lo"],float);full_hi=np.asarray(group["hi"],float)
    lo=np.asarray(group.get("shell_lo",full_lo),float);hi=np.asarray(group.get("shell_hi",full_hi),float)
    f=front_sign(groups) if front_override is None else (1 if front_override>0 else -1);side=-1 if (float(full_lo[0])+float(full_hi[0]))<0 else 1
    pivot=(lo+hi)/2
    if role=="door":
        if cfg["mode"]=="gullwing":
            pivot=(full_lo+full_hi)/2;pivot[1]=full_hi[1];pivot[0]=full_hi[0] if side<0 else full_lo[0]
            axis=np.array([0,0,side],float)
        else:
            edge=f if cfg["edge"]=="front" else -f
            pivot[2]=hi[2] if edge>0 else lo[2];axis=np.array([0,-side*edge,0],float)
    elif role in ("bonnet","hatch","boot","hood","trunk"):
        isfront=role in ("bonnet","hood")
        edge=-f if isfront else f
        pivot[2]=hi[2] if edge>0 else lo[2];axis=np.array([-f if isfront else f,0,0],float)
    else:raise ValueError("Unsupported moving-panel role "+str(role))
    return {"pivot":pivot.tolist(),"axis":axis.tolist(),"angle":cfg["angle"],"mode":cfg["mode"],"edge":cfg["edge"]}

def rotation(axis,degrees):
    x,y,z=np.asarray(axis,float);a=math.radians(float(degrees));c=math.cos(a);s=math.sin(a);t=1-c
    return np.array([[t*x*x+c,t*x*y-s*z,t*x*z+s*y],[t*y*x+s*z,t*y*y+c,t*y*z-s*x],[t*z*x-s*y,t*z*y+s*x,t*z*z+c]])

def gta(v):
    return np.asarray(v,float)[[0,2,1]]*np.array([1.,-1.,1.])

def fitted(spec,scale,offset,yaw):
    rot=np.array([-1.,1.,-1.]) if yaw==180 else np.ones(3)
    return dict(spec,pivot=gta(np.asarray(spec["pivot"])*rot*scale+offset).tolist(),axis=gta(np.asarray(spec["axis"])*rot).tolist())
