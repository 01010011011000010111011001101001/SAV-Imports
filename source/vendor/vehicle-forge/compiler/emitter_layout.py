"""Shared source-space layout for independently addressable native lamps."""
from collections import Counter
import numpy as np
from vehicle_scene import affine, compose
from lamp_pose import targets


JOINTS = tuple(stem+"_"+side+end for stem,end in (
    ("headlight",""),("headlight_hi",""),("taillight",""),("brakelight",""),
    ("reversinglight",""),("indicator","f"),("indicator","r")) for side in "lr")


def imported(doc,cfg,bounds):
    """Converted GTA V pivots are already global. glTF joints are local."""
    low,high = bounds
    middle = (low+high)/2
    rotation = np.asarray(affine({"rotation":cfg["orientation"]}))
    joints = {i for skin in doc.get("skins",[]) for i in skin.get("joints",[])}
    found = {}
    def visit(i,parent):
        node = doc["nodes"][i]
        matrix = np.asarray(compose(parent,affine(node)))
        name = node.get("name","").lower()
        if name in JOINTS:
            extra = node.get("extras") or {}
            point = None
            if isinstance(extra,dict) and "sourceJoint" in extra and "pivot" in extra:
                try:
                    xyz = np.asarray(extra["pivot"],float)
                    if xyz.shape==(3,):
                        point = rotation[:3,:3]@xyz
                except (TypeError,ValueError):
                    pass
            elif i in joints or "mesh" not in node or "translation" in node or "matrix" in node:
                point = matrix[:3,3]
            if point is not None and np.isfinite(point).all():
                side = name.rsplit("_",1)[1]
                front = name.startswith("headlight") or side.endswith("f")
                if ((low<=point).all() and (point<=high).all() and
                        (point[0]-middle[0])*(-1 if side[0]=="l" else 1)>0 and
                        (point[2]-middle[2])*(-1 if front else 1)>0):
                    found.setdefault(name,[]).append(point)
        for child in node.get("children",[]):
            visit(child,matrix)
    for i in doc["scenes"][doc.get("scene",0)]["nodes"]:
        visit(i,rotation)
    return {name:points[0] for name,points in found.items() if len(points)==1}


def layout(doc,cfg,lamps,regions,mapping,bones,placement,bounds):
    """Return name, automatic position, shared low key and provenance per key."""
    if len(bounds)!=2:
        raise ValueError("No usable vehicle bounds for lighting. Check source geometry.")
    low,high = np.asarray(bounds)
    mid = (low+high)/2
    span = high-low
    owners = {}
    targets(np.eye(4),lamps,regions,mapping,{},owners)
    pivots = imported(doc,cfg,(low,high))
    donor = {}
    if bones is not None:
        counts = Counter(b["name"] for b in bones)
        inverse = np.linalg.inv(placement)
        for b in bones:
            name = b["name"]
            if name in JOINTS and counts[name]==1:
                x,y,z = b["pivot"]
                donor[name] = (inverse@np.array([x,z,-y,1.]))[:3]
    records, keys = {}, {}
    for name in JOINTS:
        if bones is not None and name not in donor:
            continue
        key = owners.get(name,"joint:"+name)
        linked = None
        if name in pivots:
            point,source = pivots[name],"Imported joint"
        elif name in owners:
            point,source = lamps[key]["position"],"Detected geometry"
        elif name.startswith("headlight_hi_") and name.replace("_hi_","_") in keys:
            linked = keys[name.replace("_hi_","_")]
            point,source = records[linked][1],"Shared low beam"
        elif name in donor:
            # Convert the donor's fitted pivot back into oriented source units.
            # Short bodies must not leave the projector outside the vehicle.
            point = np.clip(donor[name],low,high)
            source = "Fitted donor"
        else:
            # No local donor data yet. A proportional editing guide only.
            side = name.rsplit("_",1)[1]
            front = name.startswith("headlight") or side.endswith("f")
            point = mid + span*np.array([-.33 if side[0]=="l" else .33,0.,-.48 if front else .48])
            source = "Offline estimate"
        stable = "joint:"+name
        if any(stable in cfg.get(field,{}) for field in ("light_positions","headlamp_aim","inactive_lamp_edits")):
            key = stable
        records[key] = (name,list(map(float,point)),linked,source)
        keys[name] = key
    return records


def effective(records,cfg,key):
    name,point,link,_ = records[key]
    disabled = cfg.get("inactive_lamp_edits",{})
    aim = None
    if link:
        point,aim = effective(records,cfg,link)
    if not disabled.get(key):
        point = cfg.get("light_positions",{}).get(key,point)
        aim = cfg.get("headlamp_aim",{}).get(key,aim)
    return point,aim


def compile_layout(records,cfg,placement,lamps=None):
    positions,owners,aims = {},{},{}
    for key,(name,base,link,_) in records.items():
        point,aim = effective(records,cfg,key)
        xyz = np.asarray(point,float)
        if xyz.shape!=(3,) or not np.isfinite(xyz).all():
            raise ValueError(f"Invalid light XYZ for {name}")
        delta = placement[:3,:3]@(xyz-base)
        # Legacy region edits were checked against their original geometry.
        if lamps and key in lamps and key in cfg.get("light_positions",{}) and np.linalg.norm(delta)>.5:
            delta = placement[:3,:3]@(xyz-lamps[key]["position"])
        if np.linalg.norm(delta)>.5:
            raise ValueError(f"Manual lamp offset exceeds 0.5 m for {name}. Reset the emitter in Lighting.")
        x,y,z,_ = placement@np.r_[xyz,1.]
        positions[name] = np.array([x,-z,y])
        owners[name] = key
        if aim is not None:
            aims[key] = aim
    for field in ("light_positions","headlamp_aim"):
        for key in cfg.get(field,{}).keys()-records.keys():
            print(f"Warning: unmatched {field} override {key}. Check Lighting.",flush=True)
    return positions,owners,aims
