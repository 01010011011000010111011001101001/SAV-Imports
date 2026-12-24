"""Pure, non-destructive fitting hints. All coordinates use Y up."""
import numpy as np


def _points(values):
    pts=np.asarray(values,dtype=float)
    if pts.ndim!=2 or pts.shape[1]!=3 or not len(pts) or not np.isfinite(pts).all():
        raise ValueError("Expected finite Nx3 points")
    return pts


def _answer(status,reason,matrix=None,position=None,scale=None,rotation=None):
    return dict(status=status,confidence="review" if status=="suggested" else "none",
                reason=reason,matrix=matrix,position=position,scale=scale,rotation=rotation)


def _matrix(pivot,position,rotation,scale):
    m=np.eye(4);m[:3,:3]=rotation*scale;m[:3,3]=position-m[:3,:3]@pivot
    if not np.isfinite(m).all():raise ValueError("Transform overflow")
    return m.tolist()


def manual_transform(points,position,rotation_degrees=(0,0,0),scale=1.0):
    """Euler XYZ in degrees (X applied first); absolute pivot position in scene."""
    pts=_points(points);p=np.asarray(position,dtype=float);r=np.asarray(rotation_degrees,dtype=float)
    if p.shape!=(3,) or r.shape!=(3,) or not np.isfinite(p).all() or not np.isfinite(r).all():
        raise ValueError("Position and angles must be three finite numbers")
    scale=float(scale)
    if not np.isfinite(scale) or scale<=0:raise ValueError("Scale must be finite and positive")
    x,y,z=np.deg2rad(r)
    a,b=np.cos(x),np.sin(x);rx=np.array([[1,0,0],[0,a,-b],[0,b,a]])
    a,b=np.cos(y),np.sin(y);ry=np.array([[a,0,b],[0,1,0],[-b,0,a]])
    a,b=np.cos(z),np.sin(z);rz=np.array([[a,-b,0],[b,a,0],[0,0,1]])
    return _matrix((pts.min(0)+pts.max(0))/2,p,rz@ry@rx,scale)


def _rim(pts,strict):
    # Remove duplicate UV seams for geometric evidence; don't modify source faces.
    span=float(np.ptp(pts,axis=0).max())
    if not span:return None
    pts=np.unique(np.rint((pts-pts.min(0))/span*1e5),axis=0)*span/1e5+pts.min(0)
    if len(pts)<24:return None
    mean=pts.mean(0);d=pts-mean
    _,axis=np.linalg.eigh(d.T@d);normal=axis[:,0]
    up=np.array([0.,1.,0.])-normal*normal[1];u=np.linalg.norm(up)
    if u<(.55 if strict else .18):return None  # preserve real donor tilt; reject a level, unoriented rim
    up/=u
    # Front of source typically faces the driver (+Z). Normal is unsigned unless
    # a protruding rear hub provides explicit signed geometry evidence.
    side=np.cross(up,normal)
    if side[0]<0:normal=-normal;side=-side
    basis=np.column_stack((side,up,normal));q=d@basis
    lo,hi=np.quantile(q,[.004,.996],axis=0);w,h,t=hi-lo
    if not w or not h or not .55<h/w<1.40 or t>w*(.45 if strict else .55):return None
    mid=(lo+hi)/2;xy=(q[:,:2]-mid[:2])/np.array([w,h])
    radii=np.linalg.norm(xy,axis=1);ring=(radii>.35)&(radii<.65)
    theta=np.arctan2(xy[ring,1],xy[ring,0])
    sectors=np.bincount((np.floor((theta+np.pi)*8/(2*np.pi)).astype(int)%8),minlength=8)
    if (sectors>=2).sum()<(7 if strict else 6):return None
    mid[2]=np.median(q[ring,2])
    if strict and np.max(abs(q[:,2]-mid[2]))>.60*w:return None # separate columns need review
    return mean+basis@mid,basis,float(w)


def suggest_steering(addon_points,donor_doc=None,donor_blob=None,donor_parts=None,donor_keys=None,donor_to_scene=None):
    source=_rim(_points(addon_points),True)
    if source is None:return _answer("manual","No reliable standalone upright steering rim; select/reorient the rim or position it manually.")
    if donor_doc is None or donor_blob is None or donor_parts is None or donor_keys is None:
        return _answer("deferred","Rim found. Select and fit a donor to get the driver grip pose.")
    from donor_fit import donor_grip
    if len(donor_parts)!=len(donor_keys):raise ValueError("Donor geometry and keys do not match")
    center,width,masks=donor_grip(donor_doc,donor_blob,donor_parts,donor_keys)
    if center is None or not .18<width<.70:return _answer("manual","Donor has no verified steering grip mesh.")
    chunks=[v[ix.reshape(-1,3)[mask]].reshape(-1,3) for (_,_,v,_,ix),mask in zip(donor_parts,masks) if np.any(mask)]
    if not chunks:return _answer("manual","Donor has no verified steering grip mesh.")
    target=np.concatenate(chunks)
    matrix=np.eye(4) if donor_to_scene is None else np.asarray(donor_to_scene,dtype=float)
    if matrix.shape!=(4,4) or not np.isfinite(matrix).all() or not np.allclose(matrix[3],[0,0,0,1]):
        raise ValueError("Expected an affine donor-to-scene matrix")
    seen=_rim(target@matrix[:3,:3].T+matrix[:3,3],False)
    if seen is None:return _answer("manual","Donor grip location is known but rim orientation is uncertain.")
    src,b1,w1=source;dst,b2,w2=seen;rot=b2@b1.T;scale=w2/w1
    return _answer("suggested","Matched the donor's bone-weighted opposing rim grips. Verify the wheel face and column clearance.",
                   _matrix(src,dst,rot,scale),dst.tolist(),scale,rot.tolist())


def suggest_spoiler(addon_points,body_points,wheel_centers):
    """Requires canonical addon axes (X across, Y up). Never edits/replaces body."""
    src=_points(addon_points);body=_points(body_points)
    try:
        lf,rf,lr,rr=_points([wheel_centers[k] for k in ("lf","rf","lr","rr")])
    except (KeyError,ValueError,TypeError):
        return _answer("deferred","Find or confirm all four wheel centers before estimating the rear deck.")
    lo,hi=body.min(0),body.max(0);width,height,length=hi-lo
    front=(lf+rf)/2;rear=(lr+rr)/2;delta=rear-front
    if not (2.2<=length<=8 and .9<=width<=3.3 and .65<=height<=3.6
            and abs(delta[2])>.42*length and abs(delta[0])<.10*width
            and abs(lr[0]-rr[0])>.42*width):
        return _answer("manual","Wheel and body measurements do not establish a reliable rear axis.")
    a,b=src.min(0),src.max(0);w,h,l=b-a
    if not (w>0 and .02<h/w<.55 and .035<l/w<.68):
        return _answer("manual","Asset is not clearly a cross-car spoiler in its authored axes.")
    sign=np.sign(delta[2]);tail=hi[2] if sign>0 else lo[2]
    x=rear[0];depth=(tail-body[:,2])*sign
    # Avoid the bumper and aft glass. Require an independently supported, flat
    # patch on both sides and at multiple points along the fore/aft direction.
    pads=[]
    for frac in (.085,.13,.175):
        for xf in (-.23,.23):
            mask=(abs(depth-frac*length)<.027*length)&(abs(body[:,0]-(x+xf*width))<.095*width)
            vals=body[mask,1]
            if len(vals)<10:return _answer("manual","Rear deck is sparse or missing; choose a mounting point manually.")
            pads.append(float(np.quantile(vals,.90)))
    if np.ptp(pads)>.10*height or not lo[1]+.40*height<np.median(pads)<hi[1]-.07*height:
        return _answer("manual","Rear surfaces are stepped, sloped, or too near roof level; no verified deck.")
    dst=np.array([x,float(np.median(pads)),tail-sign*.13*length])
    pivot=(a+b)/2;pivot[1]=a[1];scale=float(np.clip(w,.45*width,.90*width)/w) if .30*width<=w<=1.15*width else float(.78*width/w)
    rot=np.eye(3)
    return _answer("suggested","Rear deck estimated from supported left/right patches. Verify that both mounting feet touch and face forward.",
                   _matrix(pivot,dst,rot,scale),dst.tolist(),scale,rot.tolist())
