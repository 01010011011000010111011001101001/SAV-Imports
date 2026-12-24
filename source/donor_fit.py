"""Exact stock donor catalogue and offline alignment helpers."""
from pathlib import Path
import json,struct
import numpy as np
from glb_geometry import read_geometry_source
from vehicle_scene import affine,compose,point,IDENTITY
from portable_user_resources import donor_entries, get_path
ANCHORS=("steeringwheel","seat_dside_f","seat_pside_f","seat_dside_r","seat_pside_r","wheel_lf","wheel_rf","wheel_lr","wheel_rr","door_dside_f","door_pside_f","door_dside_r","door_pside_r","bonnet","boot")
def glb_doc(path):
    with path.open("rb") as f:
        magic,v,size=struct.unpack("<4sII",f.read(12))
        n,typ=struct.unpack("<I4s",f.read(8))
        if magic!=b"glTF" or typ!=b"JSON" or n>64000000:raise ValueError("invalid GLB JSON")
        return json.loads(f.read(n))
def index():
    return donor_entries()
def anchors(doc):
    results={}
    def walk(i,m):
        n=doc["nodes"][i];m=compose(m,affine(n));name=n.get("name","")
        if name in ANCHORS:results[name]=point(m,[0,0,0])
        for child in n.get("children",[]):walk(child,m)
    for i in doc["scenes"][doc.get("scene",0)]["nodes"]:walk(i,IDENTITY)
    return results
def source_steering(doc,groups,islands):
    named=anchors(doc)
    if "steeringwheel" in named:return np.asarray(named["steeringwheel"]), "exact source steering joint"
    seats=[g for g in groups if g["role"]=="seat candidate"]
    driver=next((g for g in seats if "Left" in g["name"]),None)
    wheels=[g for g in groups if g["role"]=="wheel" and "Front" in g["name"]]
    if driver and wheels:
        seat=(np.asarray(driver["lo"])+driver["hi"])/2
        front=float(np.mean([(w["lo"][2]+w["hi"][2])/2 for w in wheels]))
        front_dir=np.sign(front-seat[2]);candidates=[]
        for i in islands:
            c=np.array(i["center"]);e=np.array(i["extent"]);df=(c[2]-seat[2])*front_dir
            if abs(c[0]-seat[0])<.15 and .12<c[1]-seat[1]<.55 and .35<df<1.1 and .25<e[0]<.55 and .08<e[1]<.4 and .06<e[2]<.4 and .08<i["area"]<.9:
                score=abs(e[0]-.38)+abs(c[0]-seat[0])+abs(df-.75)*.25
                candidates.append((score,c,i["id"]))
        if candidates:
            score,p,identity=min(candidates,key=lambda row:row[0])
            return p, f"proposed steering-wheel geometry island {identity}; confirm visually"
    return None,"No reliable source steering anchor; pick it manually."


def accessor(doc,blob,key):
    a=doc["accessors"][key];v=doc["bufferViews"][a["bufferView"]]
    dt=np.dtype({5121:"u1",5123:"<u2",5125:"<u4",5126:"<f4"}[a["componentType"]])
    n={"VEC4":4,"VEC3":3,"SCALAR":1}[a["type"]]
    out=np.ndarray((a["count"],n),dt,blob,v.get("byteOffset",0)+a.get("byteOffset",0),strides=(v.get("byteStride",dt.itemsize*n),dt.itemsize))
    if a.get("normalized") and dt.kind in "ui":out=out/np.iinfo(dt).max
    return out
def rim_center(pts):
    pts=np.unique(np.round(np.asarray(pts),5),axis=0)
    lo=pts.min(0);hi=pts.max(0);mid=(lo+hi)/2;span=hi[0]-lo[0]
    # The opposing lateral rim edges are where hands grip. Reject the hub/column.
    left=pts[pts[:,0]<lo[0]+span*.18];right=pts[pts[:,0]>hi[0]-span*.18]
    if len(left) and len(right):
        mid[1:]=(np.median(left,0)[1:]+np.median(right,0)[1:])/2
    return mid,float(span)
def donor_grip(doc,blob,parts,keys):
    masks=[];positions=[]
    for (ni,pi),(_,_,v,n,ix) in zip(keys,parts):
        node=doc["nodes"][ni];prim=doc["meshes"][node["mesh"]]["primitives"][pi];a=prim["attributes"];mask=np.zeros(len(v),dtype=bool)
        if "skin" in node and "JOINTS_0" in a and "WEIGHTS_0" in a:
            joints=doc["skins"][node["skin"]]["joints"]
            ids=[j for j,idx in enumerate(joints) if doc["nodes"][idx].get("name","").lower()=="steeringwheel"]
            if ids:
                j=accessor(doc,blob,a["JOINTS_0"]);w=accessor(doc,blob,a["WEIGHTS_0"])
                mask=(np.isin(j,ids)*w).sum(axis=1)>.5
        if mask.any():positions.append(v[mask])
        masks.append(mask[ix.reshape(-1,3)].sum(axis=1)>=2)
    if not positions:return None,0.,masks
    c,width=rim_center(np.vstack(positions))
    return c,width,masks
def source_grip(doc,groups,islands,parts):
    detected=next((g for g in groups if g["role"]=="steering" and "steering_reference" in g),None)
    if detected:return np.asarray(detected["steering_reference"]),detected["steering_width"],detected["faces"],"Detected movable steering assembly; confirm visually."
    faces=np.vstack([v[ix.reshape(-1,3)] for _,_,v,n,ix in parts])
    driver=next((g for g in groups if g["role"]=="seat candidate" and "Left" in g["name"]),None)
    front=[g for g in groups if g["role"]=="wheel" and "Front" in g["name"]]
    seat=(np.asarray(driver["lo"])+driver["hi"])/2 if driver else None
    if seat is None or not front:return None,0.,[],"No reliable seat/steering rim detected; manual position required."
    direction=np.sign(np.mean([(g["lo"][2]+g["hi"][2])/2 for g in front])-seat[2])
    candidates=[]
    for island in islands:
        c=np.array(island["center"]);e=np.array(island["extent"]);df=(c[2]-seat[2])*direction
        if abs(c[0]-seat[0])>.20 or not .08<c[1]-seat[1]<.65 or not .22<df<1.1 or not .24<e[0]<.55 or e[1]<.12:continue
        v=np.unique(np.round(faces[island["faces"]].reshape(-1,3),5),axis=0)
        if len(v)<30:continue
        _,s,axis=np.linalg.svd(v-v.mean(0),full_matrices=False)
        q=(v-v.mean(0))@axis.T;dim=np.ptp(q,axis=0)
        if s[1]/s[0]<.76 or s[2]/s[0]>.22 or abs(axis[-1,2])<.65 or dim[1]/dim[0]<.77:continue
        center,width=rim_center(v)
        score=abs(1-s[1]/s[0])+s[2]/s[0]+abs(width-.36)*.4+abs(c[0]-seat[0])
        candidates.append((score,island,center,width))
    if not candidates:return None,0.,[],"No circular steering rim confidently detected; manual position required."
    _,row,center,width=min(candidates,key=lambda x:x[0])
    matches=[r for _,r,c,w in candidates if np.linalg.norm(c-center)<.045 and abs(w-width)<.045]
    indices=np.unique(np.concatenate([r["faces"] for r in matches]))
    center,width=rim_center(faces[indices].reshape(-1,3))
    return center,width,indices.tolist(),f"Detected circular steering rim: {len(indices)} triangles; verify highlighted geometry."

def measured_tyre_contacts(doc,blob,parts,keys,wheel):
    """Contacts from actual wheel geometry, not a body bounding-box estimate.
    Accept legacy named stock wheel assemblies or explicit tyre materials/nodes
    on actual wheel bones in assembled SixNG models. No radii are guessed.
    """
    import re
    corners=("wheel_lf","wheel_rf","wheel_lr","wheel_rr")
    collected=[[] for _ in corners]
    for (ni,pi),(_,_,v,_,ix) in zip(keys,parts):
        node=doc["nodes"][ni];primitive=doc["meshes"][node["mesh"]]["primitives"][pi]
        slot=primitive.get("material",-1);material=doc.get("materials",[])[slot] if 0<=slot<len(doc.get("materials",[])) else {}
        label=" ".join((node.get("name",""),doc["meshes"][node["mesh"]].get("name",""),material.get("name",""),str(material.get("extras",{}).get("shader_name","")))).lower()
        if "stock wheel assembly" not in label and not re.search(r"(?:^|[^a-z])(?:tyre|tire|rubber)(?:$|[^a-z])",label):continue
        used=np.unique(ix);attributes=primitive.get("attributes",{});weights=None
        if "skin" in node and "JOINTS_0" in attributes and "WEIGHTS_0" in attributes:
            joints=doc["skins"][node["skin"]]["joints"];names=[doc["nodes"][i].get("name","").lower() for i in joints]
            j=accessor(doc,blob,attributes["JOINTS_0"]);w=accessor(doc,blob,attributes["WEIGHTS_0"])
            weights=[]
            for corner in corners:
                identities=[k for k,n in enumerate(names) if n==corner]
                weights.append((np.isin(j,identities)*w).sum(axis=1)>.5)
        points=v[used];nearest=np.argmin(np.sum((points[:,None,:]-wheel[None,:,:])**2,axis=2),axis=1)
        for i in range(4):
            mask=nearest==i
            if weights is not None and np.any(weights[i][used]):mask &= weights[i][used]
            if mask.any():collected[i].append(points[mask])
    floors=[]
    for i,chunks in enumerate(collected):
        if not chunks:return None
        pts=np.vstack(chunks);lo=pts.min(0);hi=pts.max(0);diam=hi-lo;center=(lo+hi)/2
        # Require a real tyre surrounding the measured hub in its wheel plane.
        if not (.2<=diam[1]<=1.6 and .2<=diam[2]<=1.6 and .65<=diam[1]/diam[2]<=1.45 and np.linalg.norm((center-wheel[i])[1:])<.18):return None
        floors.append(float(lo[1]))
    return floors

def prepare_donor(entry,world_parts):
    doc,blob=read_geometry_source(Path(entry["path"]));keys=[];parts,bounds=world_parts(doc,blob,keys);a=anchors(doc)
    raw=np.vstack([v for _,_,v,_,_ in parts])
    wheel=np.asarray([a[k] for k in ("wheel_lf","wheel_rf","wheel_lr","wheel_rr")]);span=np.ptp(wheel,axis=0)
    rotations=[np.eye(3)]
    for root in doc["scenes"][doc.get("scene",0)]["nodes"]:
        node=doc["nodes"][root]
        if "mesh" not in node and "children" in node:
            m=np.array(affine(node))[:3,:3]
            if np.allclose(m.T@m,np.eye(3),atol=.001) and np.linalg.det(m)>.99:rotations.append(m)
    def score(rot):
        pts=raw@rot.T;lo=pts.min(0);hi=pts.max(0);dim=hi-lo
        outside=np.maximum(lo-wheel,0)+np.maximum(wheel-hi,0)
        return float(np.sum(outside**2)*30+max(0.,span[2]-dim[2])**2*20+max(0.,dim[1]-dim[2]*.65)**2*10+max(0.,span[0]-dim[0])**2*20)
    rot=min(rotations,key=score)
    if score(rot)>.06:raise ValueError("donor mesh does not match wheel anchors")
    parts=[(m,mat,(v@rot.T).astype("f"),(n@rot.T).astype("f"),ix) for m,mat,v,n,ix in parts]
    pos=np.vstack([v for _,_,v,_,_ in parts]);bounds=[pos.min(0),pos.max(0)]
    grip,width,masks=donor_grip(doc,blob,parts,keys)
    if grip is None or not .18<width<.7:raise ValueError("no reliable steering rim geometry")
    # Ground contact comes from actual stock wheel geometry when present.
    measured=measured_tyre_contacts(doc,blob,parts,keys,wheel)
    tyre_floor=measured if measured is not None else [float(bounds[0][1])]*4
    return {"parts":parts,"bounds":bounds,"anchors":a,"grip":grip,"width":width,"masks":masks,"tyre_floor":tyre_floor,"tyre_exact":measured is not None,"orientation_note":"Donor mesh axes corrected from the skeleton root." if not np.allclose(rot,np.eye(3)) else "Donor mesh axes already match the skeleton."}

def fit_metrics(source_grip,source_wheels,source_floor,source_width,donor,scale=1.):
    sw=np.asarray(source_wheels)*scale;sf=np.asarray(source_floor)*scale;sg=np.asarray(source_grip)*scale
    dw=np.asarray(donor["wheels"]);df=np.asarray(donor["floor"]);dg=np.asarray(donor["grip"])
    # Compare relative steering-to-axle geometry before moving either car.
    front_err=np.linalg.norm((sg-sw[:2].mean(0))-(dg-dw[:2].mean(0)))
    rear_err=np.linalg.norm((sg-sw[2:].mean(0))-(dg-dw[2:].mean(0)))
    steering_error=.7*front_err+.3*rear_err
    shift=dg-sg
    floor_error=float(np.mean(np.abs(sf+shift[1]-df)))
    axle_error=float(np.sqrt(np.mean(np.sum((sw+shift-dw)**2,axis=1))))
    rim_error=abs(source_width*scale-donor["width"])
    # Steering first, floor second, axle geometry third; no automated rotation.
    score=4*steering_error+3*floor_error+1.5*axle_error+.5*rim_error
    return {"score":float(score),"steering":float(steering_error),"floor":floor_error,"axles":axle_error,"rim":float(rim_error),"floor_exact":donor["floor_exact"]}

def exterior_anchor(wheels,floors):
    """Measured four-wheel centre in X/Z and actual tyre floor in Y."""
    w=np.asarray(wheels,dtype=float); f=np.asarray(floors,dtype=float)
    if w.shape!=(4,3) or f.shape!=(4,) or not np.isfinite(w).all() or not np.isfinite(f).all():
        raise ValueError("Exterior alignment requires four located wheels and tyre contact points.")
    if abs(w[1,0]-w[0,0])<.1 or abs(w[3,0]-w[2,0])<.1 or abs(w[:2,2].mean()-w[2:,2].mean())<.2:
        raise ValueError("Exterior alignment needs distinct front and rear axle pairs.")
    a=w.mean(0);a[1]=f.mean();return a

def exterior_metrics(source_wheels,source_floor,donor,scale=1.):
    sw=np.asarray(source_wheels)*scale; sf=np.asarray(source_floor)*scale
    dw=np.asarray(donor["wheels"]);df=np.asarray(donor["floor"])
    shift=exterior_anchor(dw,df)-exterior_anchor(sw,sf)
    rms=float(np.sqrt(np.mean(np.sum((sw+shift-dw)**2,axis=1))))
    floor=float(np.mean(np.abs(sf+shift[1]-df)))
    track=float(np.mean(np.abs(np.array([abs(sw[1,0]-sw[0,0]),abs(sw[3,0]-sw[2,0])])-np.array([abs(dw[1,0]-dw[0,0]),abs(dw[3,0]-dw[2,0])]))))
    wheelbase=abs(abs(sw[:2,2].mean()-sw[2:,2].mean())-abs(dw[:2,2].mean()-dw[2:,2].mean()))
    return {"score":4*rms+3*floor+track+wheelbase,"axles":rms,"floor":floor,"track":track,"wheelbase":wheelbase,"floor_exact":donor["floor_exact"]}
