import numpy as np
from collections import defaultdict
import re
from vehicle_scene import affine,compose,IDENTITY
def accessor(doc,blob,index):
    a=doc["accessors"][index];v=doc["bufferViews"][a["bufferView"]]
    tp=np.dtype({5126:"<f4",5125:"<u4",5123:"<u2",5121:"u1"}[a["componentType"]])
    n={"VEC3":3,"SCALAR":1}[a["type"]]
    return np.ndarray((a["count"],n),tp,blob,v.get("byteOffset",0)+a.get("byteOffset",0),strides=(v.get("byteStride",n*tp.itemsize),tp.itemsize))

def _authored_parts(doc):
    """Strict semantic ancestry. Material fragments are not independent parts."""
    from part_detection import tokens
    nodes=doc.get("nodes",[])
    parents={j:i for i,n in enumerate(nodes) for j in n.get("children",[])}
    cache={}
    for j,n in enumerate(nodes):
        i=j;seen=set()
        while i is not None and i not in seen:
            seen.add(i);name=tokens(nodes[i].get("name",""))
            # Deliberately do not infer a corner from a shared numbered material.
            match=re.fullmatch(r"(?:3_d_?)?wheel_(front|rear)_(left|right|l|r)(?:_[0-9]+)?",name)
            if match:
                end,side=match.groups();cache[j]="wheel_"+side[0]+end[0];break
            if re.search(r"(?:^|_)(?:head_?lights?|tail_?lights?|brake_?lights?|light)_geo(?:_|$)",name):
                cache[j]="light";break
            i=parents.get(i)
    return cache

def geometry_islands(doc,blob,tolerance=0.00015):
    vs=[];fs=[];refs=[];domains=[];offset=0
    authored=_authored_parts(doc)
    domain_ids={"wheel_lf":1,"wheel_rf":2,"wheel_lr":3,"wheel_rr":4,"light":5}
    def visit(i,parent):
        nonlocal offset
        n=doc["nodes"][i];m=np.array(compose(parent,affine(n)))
        if "mesh" in n:
            for pi,p in enumerate(doc["meshes"][n["mesh"]]["primitives"]):
                if p.get("mode",4)!=4:continue
                v=accessor(doc,blob,p["attributes"]["POSITION"])@m[:3,:3].T+m[:3,3]
                ix=(accessor(doc,blob,p["indices"]).reshape(-1) if "indices" in p else np.arange(len(v))).reshape(-1,3)
                domain=authored.get(i)
                material=p.get("material")
                if material is not None and re.search(r"cal{1,2}ipers?|suspension",doc["materials"][material].get("name",""),re.I):
                    domain=None
                domains.append(np.full(len(v),domain_ids.get(domain,0),dtype="i8"))
                vs.append(v);fs.append(ix.astype("i8")+offset);refs.append((i,pi,len(ix),domain));offset+=len(v)
        for c in n.get("children",[]):visit(c,m)
    for i in doc["scenes"][doc.get("scene",0)]["nodes"]:visit(i,IDENTITY)
    if not vs:return []
    vertices=np.concatenate(vs); faces=np.concatenate(fs).astype("i8")
    if tolerance is None:
        # Relative weld for unit discovery: tiny imports must not collapse into one island.
        if not np.isfinite(vertices).all():return []
        vertices=vertices-vertices.min(axis=0)
        tolerance=float(np.ptp(vertices,axis=0).max())*3e-5
        if tolerance<=0:return []
        relative_offset=np.min([v.min(axis=0) for v in vs],axis=0)
    else:relative_offset=0
    key=np.rint(vertices/tolerance).astype("i8")
    if any(x[3] for x in refs):key=np.column_stack([key,np.concatenate(domains)])
    _,ids=np.unique(key,axis=0,return_inverse=True)
    ids=ids.ravel(); parent=list(range(int(ids.max())+1));rank=[0]*len(parent)
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]];i=parent[i]
        return i
    def union(a,b):
        a,b=root(a),root(b)
        if a==b:return
        if rank[a]<rank[b]:a,b=b,a
        parent[b]=a
        if rank[a]==rank[b]:rank[a]+=1
    for a,b,c in ids[faces]:
        union(int(a),int(b));union(int(b),int(c))
    groups=defaultdict(list)
    for i,face in enumerate(faces):groups[root(int(ids[face[0]]))].append(i)
    attributes=[];source_domains={}
    for node,primitive,count,domain in refs:
        attributes.extend([(node,primitive)]*count);source_domains[(node,primitive)]=domain
    results=[]
    vertices=vertices+relative_offset
    for k,face_ids in groups.items():
        vv=vertices[faces[face_ids]];lo=vv.reshape(-1,3).min(0);hi=vv.reshape(-1,3).max(0);extent=hi-lo
        a,b,c=vv.transpose(1,0,2)
        area=float(np.linalg.norm(np.cross(b-a,c-a),axis=1).sum()/2)
        source=sorted({attributes[i] for i in face_ids})
        results.append(dict(id=int(k),triangles=len(face_ids),lo=lo.tolist(),hi=hi.tolist(),extent=extent.tolist(),center=((lo+hi)/2).tolist(),area=area,nodes=sorted({n for n,p in source}),faces=face_ids,primitives=source,authored_part=source_domains[source[0]]))
    return sorted(results,key=lambda x:x["area"],reverse=True)



def anonymous_tyre_quartet(doc,islands):
    """Four similarly sized circular near-ground components sharing material.
    Relative tests work at any source unit scale; ambiguous sets are rejected.
    """
    import re
    if not islands:return None
    lo=np.min([i["lo"] for i in islands],0);hi=np.max([i["hi"] for i in islands],0)
    span=hi-lo;center=(lo+hi)/2
    if min(span)<=1e-9 or not 1.35<span[2]/span[0]<4.5:return None
    pools=defaultdict(dict)
    for i in islands:
        x,y,z=np.asarray(i["center"])-center;dx,dy,dz=i["extent"]
        if not (.085*span[2]<dy<.25*span[2] and .86<dy/max(dz,1e-12)<1.16
            and .16*dy<dx<.85*dy and .24*span[0]<abs(x)<.58*span[0]
            and .16*span[2]<abs(z)<.43*span[2] and i["lo"][1]<lo[1]+.12*span[1]
            and i["triangles"]>=100):continue
        slots=tuple(sorted({doc["meshes"][doc["nodes"][n]["mesh"]]["primitives"][p].get("material",-1) for n,p in i["primitives"]}))
        if not slots or -1 in slots:continue
        labels=" ".join(doc["materials"][k].get("name","") for k in slots).lower()
        if re.search(r"caliper|calliper|brakes?|rotor|suspension|seat|glass|lights?|lamp|body|paint",labels):continue
        corner=(int(x>0),int(z>0));old=pools[slots].get(corner)
        if old is None or i["area"]>old["area"]:pools[slots][corner]=i
    valid=[]
    for slots,picks in pools.items():
        if len(picks)!=4:continue
        a=list(picks.values());diam=np.asarray([i["extent"][1] for i in a])
        if diam.max()/diam.min()>1.25:continue
        if any(abs(picks[0,z]["center"][2]-picks[1,z]["center"][2])>.035*span[2] or abs(picks[0,z]["extent"][1]-picks[1,z]["extent"][1])>.06*diam.mean() for z in (0,1)):continue
        if any(abs(picks[x,0]["center"][0]-picks[x,1]["center"][0])>.07*span[0] for x in (0,1)):continue
        valid.append((float(diam.mean()),picks))
    if not valid:return None
    valid.sort(key=lambda x:x[0],reverse=True)
    if len(valid)>1 and valid[1][0]>.92*valid[0][0]:return None
    return valid[0][1]

def assess_import_scale(doc,blob):
    """Measure source scale and describe corrections without changing the document."""
    islands=geometry_islands(doc,blob,tolerance=None)
    if not islands:return dict(scale=None, suggested_scale=None, confidence="manual", source_dimensions=None, source_bounds=None, estimated_dimensions=None, orientation_rotated_180=False)
    lo=np.min([i["lo"] for i in islands],0);hi=np.max([i["hi"] for i in islands],0);span=hi-lo
    assessment=dict(scale=None,suggested_scale=None,confidence="manual",source_dimensions=span.tolist(),
        source_bounds=(lo.tolist(),hi.tolist()),estimated_dimensions=None,orientation_rotated_180=False)
    if min(span)<=0:return assessment
    # Normal-sized vehicles are never rescaled or recentered by this check.
    if .95<=span[0]<=3.3 and .65<=span[1]<=3.6 and 2.2<=span[2]<=8.0:
        return dict(assessment,confidence="already plausible",estimated_dimensions=span.tolist())
    suggested=4.5/span[2]; w,h,_=span*suggested
    if 1e-5<=suggested<=1e5 and 1.05<=w<=2.85 and .78<=h<=2.95:
        assessment.update(suggested_scale=float(suggested),estimated_dimensions=(span*suggested).tolist(),
                          scale_evidence="suggestion from length only; confirm manually")
    named={}
    for corner in ("lf","rf","lr","rr"):
        branch=[i for i in islands if i.get("authored_part")=="wheel_"+corner]
        if not branch:continue
        a=np.min([i["lo"] for i in branch],0);b=np.max([i["hi"] for i in branch],0)
        named[corner]={"center":(a+b)/2,"extent":b-a}
    rotate=False
    if len(named)==4:
        picks=named
        track=((named["lf"]["center"]+named["lr"]["center"])-(named["rf"]["center"]+named["rr"]["center"]))/2
        axle=((named["lf"]["center"]+named["rf"]["center"])-(named["lr"]["center"]+named["rr"]["center"]))/2
        if abs(track[0])<.35*span[0] or abs(axle[2])<.35*span[2] or abs(track[2])>.10*span[2] or abs(axle[0])>.10*span[0]:return assessment
        # Rotate only when both axes agree; never mirror a source model.
        rotate=bool(track[0]>0 and axle[2]>0)
    else:
        picks=anonymous_tyre_quartet(doc,islands)
        if not picks:return assessment
    extents=np.asarray([i["extent"] for i in picks.values()])
    centers=np.asarray([i["center"] for i in picks.values()])
    tyres=extents[:,1];diameter=float(np.median(tyres))
    wheelbase=float(np.ptp(centers[:,2]));track=float(np.ptp(centers[:,0]))
    if not (min(tyres)>0 and max(tyres)/min(tyres)<1.3
            and np.all((.76<tyres/extents[:,2]) & (tyres/extents[:,2]<1.30))
            and .45<wheelbase/span[2]<.84 and .45<track/span[0]<1.0
            and .085<diameter/span[2]<.25):return assessment
    def plausible(factor):
        w,h,l=span*factor
        return (1.05<=w<=2.85 and .78<=h<=2.95 and 2.55<=l<=6.8
                and .44<=diameter*factor<=.94 and 1.6<=wheelbase*factor<=4.5
                and .95<=track*factor<=2.55)
    # Unit candidates are generic and independent of naming or model identity.
    fixes=[v for v in (1e-3,1e-2,1e-1,10.,100.,1000.) if plausible(v)]
    if len(fixes)>1:return assessment
    if fixes:
        scale=fixes[0];method="decimal unit conversion"
    else:
        # Arbitrary export scaling is recoverable only as an estimate. Require
        # two independent anchors to agree; don't silently stretch a bad model.
        by_tyre=.65/diameter;by_axles=2.7/wheelbase
        if not .72<=by_tyre/by_axles<=1.38:return assessment
        scale=float(np.sqrt(by_tyre*by_axles));method="estimated from tyres and wheelbase"
        if not 1e-3<=scale<=1000 or not plausible(scale):return assessment
    return dict(assessment,scale=scale,suggested_scale=scale,estimated_dimensions=(span*scale).tolist(),
        confidence="high" if fixes else "estimated",orientation_rotated_180=rotate,scale_evidence=method)


def apply_import_scale(doc,assessment,factor):
    """Apply a selected positive factor to an independent copy of the source."""
    import copy
    scale=float(factor)
    if not np.isfinite(scale) or scale<=0:raise ValueError("Scale factor must be finite and positive")
    if not assessment.get("source_bounds"):raise ValueError("Source bounds are unavailable")
    lo,hi=np.asarray(assessment["source_bounds"],dtype=float)
    new=(hi-lo)*scale
    center=(lo+hi)/2;center[1]=lo[1]
    rotate=bool(assessment.get("orientation_rotated_180"))
    axes=np.array([-1.,1.,-1.]) if rotate else np.ones(3)
    translation=-center*scale*axes
    if not np.isfinite(new).all() or not np.isfinite(translation).all():
        raise ValueError("Selected factor is out of numeric range")
    result=copy.deepcopy(doc);scene=result["scenes"][result.get("scene",0)]
    wrapper={"name":"SAV import scale correction","children":scene["nodes"],"scale":[scale]*3,
             "translation":translation.tolist()}
    if rotate:wrapper["rotation"]=[0.,1.,0.,0.]
    result["nodes"].append(wrapper)
    scene["nodes"]=[len(result["nodes"])-1]
    metadata=dict(assessment,scale=scale,estimated_dimensions=new.tolist())
    # Keep both the chooser's original evidence and the final chosen factor.
    if assessment.get("scale")!=scale:
        metadata.update(applied_manually=True,confidence="manual")
    return result,metadata


def prepare_import_scale(doc,blob):
    """Compatibility wrapper: automatic action only with evidence."""
    assessment=assess_import_scale(doc,blob)
    return apply_import_scale(doc,assessment,assessment["scale"]) if assessment["scale"] is not None else None


def smart_groups(doc, islands, door_count='Auto', blob=None):
    """Conservative bundles: all source triangles belong exactly once."""
    import re
    assigned=set();groups=[]
    def add(name,items,role,confidence):
        if not items:return
        ids=[i["id"] for i in items]
        if assigned.intersection(ids):raise ValueError("overlapping group")
        assigned.update(ids)
        lo=np.min([i["lo"] for i in items],axis=0);hi=np.max([i["hi"] for i in items],axis=0)
        groups.append(dict(name=name,role=role,confidence=confidence,island_ids=ids,triangles=sum(i["triangles"] for i in items),lo=lo.tolist(),hi=hi.tolist(),faces=[f for i in items for f in i["faces"]],nodes=sorted({n for i in items for n in i["nodes"]})))
    names=doc.get("nodes",[])
    parents={child:parent for parent,node in enumerate(names) for child in node.get("children",())}
    def wheel(i):
        tagged=i.get("authored_part") or ""
        if tagged.startswith("wheel_"):return tagged[6:]
        values=set()
        for n in i["nodes"]:
            text=names[n].get("name","").lower()
            m=re.search(r"(?:^|[_ -])wheel[_ -]?(lf|rf|lr|rr)(?:[_ -]|$)",text)
            if not m:
                # Imported hierarchies commonly preserve the physical corner
                # in the parent while naming its render meshes by material.
                # Exclude suspension and stationary calipers from inherited
                # wheel ownership; do not infer from an arbitrary root label.
                seen={n};chain=[text];parent=parents.get(n)
                while parent is not None and parent not in seen:
                    seen.add(parent);ancestor=names[parent].get("name","").lower()
                    m=re.search(r"(?:^|[_ -])wheel[_ -]?(lf|rf|lr|rr)(?:[_ -]|$)",ancestor)
                    if m:break
                    chain.append(ancestor);parent=parents.get(parent)
                if m and any(re.search(r"suspension|caliper|calliper|wishbone|control.?arm|shock",t) for t in chain):return None
            if not m:return None
            values.add(m.group(1))
        return next(iter(values)) if len(values)==1 else None
    corners={"lf":"Front left","rf":"Front right","lr":"Rear left","rr":"Rear right"}
    for corner,label in corners.items():
        add("Wheel • "+label,[i for i in islands if wheel(i)==corner],"wheel","explicit matching source wheel corner; suspension not included")
    add("Lights - named fixed geometry",[i for i in islands if i.get("authored_part")=="light"],"lights","explicit original light geometry; not a moving panel")
    mins=np.min([i["lo"] for i in islands],axis=0);maxs=np.max([i["hi"] for i in islands],axis=0)
    span=maxs-mins;center=(mins+maxs)/2
    def material_names(i):
        out=[]
        for n,p in i["primitives"]:
            mesh=names[n]["mesh"];slot=doc["meshes"][mesh]["primitives"][p].get("material")
            if slot is not None:out.append(doc["materials"][slot].get("name","").lower())
        return out
    # For anonymous wheel meshes, paired front/rear light evidence can
    # establish the actual forward direction without mirroring the model.
    def lights_front_sign():
        fronts=[];rears=[]
        for i in islands:
            text=" ".join([names[n].get("name","").lower() for n in i["nodes"]]+material_names(i))
            if re.search(r"head.?light|headlamp|front.?light",text):fronts.append(i["center"][2])
            if re.search(r"tail.?light|rear.?light|brake.?light|stop.?lamp",text):rears.append(i["center"][2])
        if not fronts or not rears:return None
        delta=float(np.median(fronts)-np.median(rears))
        return (1 if delta>0 else -1) if abs(delta)>.35*span[2] else None
    front_evidence=lights_front_sign()
    # Fallback for unlabelled imported cars: require four round tyre-material
    # islands at the four lateral/longitudinal corners. Do not guess from size alone.
    if not any(g["role"]=="wheel" for g in groups):
        tyre_candidates=[]
        for i in islands:
            c=np.asarray(i["center"])-center;dx,dy,dz=i["extent"];mat=material_names(i)
            rubber=any(re.search(r"tyre|tire|sidewall|tread",m) for m in mat)
            if (rubber and min(dy,dz)>.25 and .84<dy/dz<1.18 and .12*span[0]<abs(c[0])<.60*span[0]
                and abs(c[2])>.15*span[2] and i["lo"][1]<mins[1]+.15*span[1]
                and dx<max(dy,dz)*1.1 and i["triangles"]>=100):
                tyre_candidates.append(i)
        picks={}
        for i in tyre_candidates:
            c=np.asarray(i["center"])-center
            f=front_evidence if front_evidence is not None else -1
            corner=("l" if c[0]*f>0 else "r")+("f" if c[2]*f>0 else "r")
            if corner not in picks or i["area"]>picks[corner]["area"]:picks[corner]=i
        # When a complete wheel material has no tyre name, look for four
        # matching, circular, similarly sized near-ground islands.
        anonymous=False
        if len(picks)!=4:
            quartet=anonymous_tyre_quartet(doc,islands)
            if quartet:
                picks={};f=front_evidence if front_evidence is not None else -1
                for i in quartet.values():
                    c=np.asarray(i["center"])-center
                    picks[("l" if c[0]*f>0 else "r")+("f" if c[2]*f>0 else "r")]=i
                anonymous=True
        # Check within each axle: paired diameter and matching longitudinal position.
        if len(picks)==4 and all(
            abs(picks[a]["center"][2]-picks[b]["center"][2])<.12 and
            abs(picks[a]["extent"][1]-picks[b]["extent"][1])<.10
            for a,b in (("lf","rf"),("lr","rr"))):
            for corner,label in corners.items():
                tyre=picks[corner];hub=np.asarray(tyre["center"]);lo=np.asarray(tyre["lo"]);hi=np.asarray(tyre["hi"])
                radius=max(tyre["extent"][1:])*.5
                pieces=[]
                for i in islands:
                    if i["id"] in assigned:continue
                    if i is tyre:pieces.append(i);continue
                    c=np.array(i["center"]);il=np.asarray(i["lo"]);ih=np.asarray(i["hi"])
                    mats=material_names(i)
                    wheel_material=bool(mats) and (all(any(t in m for t in ("wheel","rim","tire","tyre","sidewall","tread","rotor","disc")) for m in mats) or (anonymous and set(mats)==set(material_names(tyre))))
                    # Some exports use material.001 on a complete rim. Require a
                    # near-perfect concentric circular component, not just proximity.
                    ex=np.asarray(i["extent"])
                    generic_rim=(np.linalg.norm(c[1:]-hub[1:])<radius*.10 and
                        min(ex[1:])>radius*1.12 and .90<ex[1]/max(ex[2],1e-8)<1.11 and
                        ex[0]<radius*1.15 and i["triangles"]>=200 and
                        not any(any(t in m for t in ("body","paint","caliper","calliper","glass","light","suspension")) for m in mats))
                    if not (wheel_material or generic_rim):continue
                    if (np.linalg.norm(c[1:]-hub[1:])<radius*.53 and
                        il[0]>=lo[0]-.12 and ih[0]<=hi[0]+.12 and
                        np.all(il[1:]>=lo[1:]-.035) and np.all(ih[1:]<=hi[1:]+.035)):
                        pieces.append(i)
                add("Wheel • "+label,pieces,"wheel","four paired circular rubber islands; wheel-material geometry inside each tyre envelope"+("; physical front from validated front and rear light groups" if front_evidence is not None else ""))
    front_glass=[]
    rear_door_evidence=any(re.search(r"rear.?door|door.?rear|door_(?:dside|pside)_r",n.get("name",""),re.I) for n in names)
    if door_count=="2 doors":rear_door_evidence=False
    elif door_count=="4 doors":rear_door_evidence=True
    glass=[i for i in islands if i["id"] not in assigned and i["area"]>.015 and all("glass" in m or "window" in m for m in material_names(i)) and material_names(i)]
    while glass:
        a=glass.pop(0);items=[a]
        for b in list(glass):
            if np.linalg.norm(np.asarray(a["center"])-b["center"])<.025 and np.linalg.norm(np.asarray(a["extent"])-b["extent"])<.04:
                items.append(b);glass.remove(b)
        c=np.asarray(a["center"])-center
        side="Left" if c[0]<-span[0]*.23 else "Right" if c[0]>span[0]*.23 else "Centre"
        pos="front" if c[2]<-span[2]*.15 else "rear" if c[2]>span[2]*.15 else "middle"
        if side=="Centre":
            front_glass.extend(items)
        elif pos=="middle" or (pos=="rear" and rear_door_evidence):
            add(f"Glass • {side} {'rear' if pos=='rear' else 'front'} door ({len(items)} layer{'s' if len(items)>1 else ''})",items,"sliding-window candidate","side door glass with overlapping layers; confirm it rolls into the door")
        # Centre glass and quarter windows remain fixed in the body unless the
        # source provides explicit evidence of a rear door.
    front_wheels=[g for g in groups if g["role"]=="wheel" and "Front" in g["name"]]
    if front_glass and front_wheels:
        fz=float(np.mean([(g["lo"][2]+g["hi"][2])*.5 for g in front_wheels]))
        wind=min(front_glass,key=lambda i:abs(i["center"][2]-fz))
        edge_z=wind["lo"][2] if fz<wind["center"][2] else wind["hi"][2]
        base_y=wind["lo"][1]
        wipers=[]
        for i in islands:
            if i["id"] in assigned:continue
            x,y,z=i["center"];dx,dy,dz=i["extent"]
            if wind["lo"][0]<x<wind["hi"][0] and abs(z-edge_z)<span[2]*.045 and abs(y-base_y)<span[1]*.09 and dx>span[0]*.10 and dy<span[1]*.065 and dz<span[2]*.035 and .001<i["area"]<.09:
                wipers.append(i)
        for side,subset in (("Left",[i for i in wipers if i["center"][0]<center[0]]),("Right",[i for i in wipers if i["center"][0]>center[0]])):
            if len(subset)>=2:add("Wiper • "+side,subset,"wiper candidate","thin disconnected pieces clustered along the windscreen base; confirm hinge")

    # Thin, flat, side-mounted pieces beneath the car. Group touching extents within
    # a tight radius but don't call them wings: other vehicles have guards and trim.
    lower=[i for i in islands if i["id"] not in assigned and i["area"]>.018 and abs(i["center"][0]-center[0])>span[0]*.28 and i["center"][1]<center[1]-span[1]*.16 and i["extent"][1]<max(.055,.15*min(i["extent"][0],i["extent"][2])) and max(i["extent"][0],i["extent"][2])>.12]
    while lower:
        a=lower.pop(0);items=[a]
        side="Left" if a["center"][0]<center[0] else "Right"
        for b in list(lower):
            if (b["center"][0]<center[0])!=(a["center"][0]<center[0]):continue
            if np.linalg.norm(np.asarray(a["center"])-b["center"])<.13:
                items.append(b);lower.remove(b)
        # A narrow decorative strip or upright fin is not a retractable panel.
        lo=np.min([np.asarray(i["lo"]) for i in items],axis=0);hi=np.max([np.asarray(i["hi"]) for i in items],axis=0)
        ext=hi-lo
        if ext[0]<max(.085,span[0]*.052) or ext[1]>ext[0]*.40:continue
        add(f"Lower side panel • {side} ({len(groups)+1})",items,"possible panel","broad thin disconnected underbody geometry; movement is not inferred")
    # Separable does not imply movable. Only named mechanisms and clear paired
    # upholstered seat groups are promoted. Exhaust, drivetrain and trim remain fixed.
    from part_detection import detect
    for i in islands:
        if i["id"] in assigned:continue
        named=[detect(names[n].get("name","")) for n in i["nodes"]]
        movable={"door","bonnet","hatch","sun visor","mirror","wiper","steering","seat","pedal","aero panel","moving mechanism"}
        explicit={r for r in named if r in movable}
        if len(explicit)==1 and all(r in explicit for r in named):
            role=next(iter(explicit));add(f"{role.title()} • named component {len(groups)+1}",[i],role,"explicitly named movable source geometry; verify hinge")
    seats=[]
    for i in islands:
        if i["id"] in assigned:continue
        c=np.asarray(i["center"])-center;e=np.asarray(i["extent"]);materials=material_names(i)
        upholstered=materials and sum(any(t in m for t in ("leather","seat","fabric","cloth")) for m in materials)>=len(materials)/2
        if upholstered and i["area"]>.45 and .25*span[0]<e[0]<.48*span[0] and e[1]>.35*span[1] and .10*span[0]<abs(c[0])<.37*span[0] and abs(c[2])<.28*span[2]:seats.append(i)
    for i in seats:
        c=np.asarray(i["center"])-center
        mate=next((j for j in seats if i["id"]!=j["id"] and np.linalg.norm(np.asarray(j["center"])-center-np.array([-c[0],c[1],c[2]]))<.045 and np.linalg.norm(np.asarray(j["extent"])-i["extent"])<.06),None)
        if mate:add("Seat • "+("Left" if c[0]<0 else "Right"),[i],"seat candidate","paired upholstered cabin assembly; verify adjustment axis")
    add("Body and remaining geometry",[i for i in islands if i["id"] not in assigned],"fixed/unreviewed","preserved in assembly until explicitly split")
    assert len(assigned)==len(islands)
    assert sum(g["triangles"] for g in groups)==sum(i["triangles"] for i in islands)
    if blob is not None:
        from door_detection import propose
        groups=propose(doc,blob,groups,islands,door_count)
        from steering_detection import propose as detect_steering
        groups=detect_steering(doc,blob,groups,islands)
        # Multiple disconnected windows on a four-door import can share the
        # former "front door" label. Keep all face groups and stable indices;
        # name the physical front pair only when direction is evidenced.
        classify_duplicate_side_glass(groups,front_evidence)
    return groups

def classify_duplicate_side_glass(groups,front_evidence=None):
    front_wheels=[g for g in groups if g.get("role")=="wheel" and "Front" in g["name"]]
    rear_wheels=[g for g in groups if g.get("role")=="wheel" and "Rear" in g["name"]]
    known_front=front_evidence
    midpoint=None
    if len(front_wheels)==len(rear_wheels)==2:
        front_z=float(np.mean([(g["lo"][2]+g["hi"][2])*.5 for g in front_wheels]))
        rear_z=float(np.mean([(g["lo"][2]+g["hi"][2])*.5 for g in rear_wheels]))
        midpoint=(front_z+rear_z)/2
        if known_front is None and all("explicit matching source wheel corner" in g.get("confidence","") or "physical front from validated" in g.get("confidence","") for g in front_wheels+rear_wheels):
            known_front=1 if front_z>rear_z else -1
        if known_front is None:
            steering=next((g for g in groups if g.get("role")=="steering"),None)
            if steering is not None:
                z=float(np.asarray(steering.get("steering_reference",(np.asarray(steering["lo"])+steering["hi"])*.5))[2])
                if abs(z-midpoint)>.05*abs(front_z-rear_z):known_front=1 if z>midpoint else -1
    for side in ("Left","Right"):
        panes=[g for g in groups if g.get("role")=="sliding-window candidate" and side.casefold() in g["name"].casefold() and "front door" in g["name"].casefold()]
        if len(panes)<2:continue
        # Never infer that two different longitudinal panes share one moving
        # front-door slot. If orientation is not proven, keep candidates fixed.
        z=lambda g:float((np.asarray(g["lo"])[2]+np.asarray(g["hi"])[2])*.5)
        ordered=sorted(panes,key=z,reverse=known_front==1)
        selected=None
        if known_front is not None and midpoint is not None and known_front*(z(ordered[0])-midpoint)>0:
            selected=ordered[0]
        occupied={g["name"] for g in groups if all(g is not pane for pane in panes)}
        if selected is not None:occupied.add(selected["name"])
        for index,g in enumerate(ordered):
            if g is selected:continue
            is_rear=known_front is not None and midpoint is not None and known_front*(z(g)-midpoint)<0
            label=g["name"].replace("front door","rear door" if is_rear else "side pane - unverified")
            if label in occupied:label+=f" [{index+1}]"
            while label in occupied:label+="*"
            g["name"]=label;occupied.add(label)
            g["confidence"]+="; distinct pane, not calibrated as front rolling glass"
    return groups

def manual_door_groups(doc,blob,groups,manual,overrides=None):
    """Promote only explicitly accepted body face IDs, preserving every face."""
    if not manual:
        from manual_glass import candidates
        return candidates(doc,blob,groups,{})
    import copy
    groups=copy.deepcopy(groups);body=groups[-1]
    if body["role"]!="fixed/unreviewed":raise ValueError("Manual door requires a fixed body group")
    allowed=set(body["faces"]);total=sum(g["triangles"] for g in groups);overrides=overrides or {}
    tris=[];nodes=[]
    def visit(i,parent):
        node=doc["nodes"][i];m=np.asarray(compose(parent,affine(node)))
        if "mesh" in node:
            for p in doc["meshes"][node["mesh"]]["primitives"]:
                if p.get("mode",4)!=4:continue
                v=accessor(doc,blob,p["attributes"]["POSITION"])@m[:3,:3].T+m[:3,3]
                ix=(accessor(doc,blob,p["indices"]).ravel() if "indices" in p else np.arange(len(v))).reshape(-1,3)
                tris.append(v[ix]);nodes.extend([i]*len(ix))
        for c in node.get("children",[]):visit(c,m)
    for i in doc["scenes"][doc.get("scene",0)]["nodes"]:visit(i,IDENTITY)
    tris=np.concatenate(tris)
    if len(tris)!=total:raise ValueError("Manual door source face numbering differs")
    for side in ("Left","Right","Rear left","Rear right","Bonnet","Boot"):
        if side not in manual:continue
        name=side+" • manual candidate" if side in ("Bonnet","Boot") else "Door • "+side+" (manual candidate)"
        if any(g["name"]==name for g in groups):continue
        ids=sorted(set(int(i) for i in manual[side]))
        if not ids or ids[0]<0 or ids[-1]>=total:
            raise ValueError("Manual panel contains no valid source faces")
        panel=side in ("Bonnet","Boot")
        if not panel and len(ids)>min(25000,max(1,int(total*.25))):
            raise ValueError("Manual door exceeds the safe preview limit")
        # A manual hood/boot is an editable proposal, not a fixed-size door.
        # Original ownership remains disjoint. Faces expressly released from an
        # existing moving group can join the panel through the explicit override;
        # any other overlapping face stays with its reviewed group.
        seed=sorted(set(ids)&allowed)
        released=[i for i in ids if i not in allowed and overrides.get(str(i))==name]
        if not panel and len(seed)+len(released)!=len(ids):
            raise ValueError("Manual door overlaps protected moving geometry")
        active=seed+released
        if not active:raise ValueError("Select fixed body geometry for this panel; existing moving parts are protected")
        pts=tris[active].reshape(-1,3);lo=pts.min(0).tolist();hi=pts.max(0).tolist()
        groups.insert(len(groups)-1,dict(name=name,role=side.lower() if panel else "door",confidence="Manually accepted moving panel; correct and verify before export.",faces=seed,triangles=len(seed),lo=lo,hi=hi,shell_lo=lo,shell_hi=hi,nodes=sorted({nodes[i] for i in active}),island_ids=[],hinge_review=True))
        allowed.difference_update(seed)
    body["faces"]=sorted(allowed);body["triangles"]=len(allowed)
    if sum(g["triangles"] for g in groups)!=total:raise ValueError("Manual door triangle count changed")
    from manual_glass import candidates
    return candidates(doc,blob,groups,manual)

def sidewall_faces(doc,parts,wheels):
    faces=np.vstack([v[ix.reshape(-1,3)] for _,_,v,n,ix in parts])
    mats=np.concatenate([np.full(len(ix)//3,mat,dtype=np.int32) for _,mat,v,n,ix in parts])
    rubber=np.array([bool(__import__("re").search(r"tyre|tire|sidewall|tread",m.get("name",""),__import__("re").I)) for m in doc.get("materials",[])],dtype=bool)
    valid=(mats>=0)&(mats<len(rubber));rubber_face=np.zeros(len(mats),dtype=bool);rubber_face[valid]=rubber[mats[valid]]
    result=np.zeros(len(mats),dtype=bool);coverage={}
    for g in wheels:
        ids=np.asarray(g["faces"],dtype=np.int64);xyz=faces[ids]
        lo=np.asarray(g["lo"]);hi=np.asarray(g["hi"]);hub=(lo+hi)/2
        rad=np.linalg.norm(xyz[:,:,1:]-hub[1:],axis=2);radius=np.quantile(rad,.995)
        c=xyz.mean(1);n=np.cross(xyz[:,1]-xyz[:,0],xyz[:,2]-xyz[:,0])
        nx=np.abs(n[:,0])/np.maximum(np.linalg.norm(n,axis=1),1e-9)
        side=np.sign(hub[0])
        ring=(side*(c[:,0]-hub[0])>(hi[0]-lo[0])*.12)&(nx>.5)&(rad.min(1)>radius*.70)&(rad.mean(1)<radius*.97)&rubber_face[ids]
        q=c[ring,1:]-hub[1:];a=np.arctan2(q[:,0],q[:,1]);bins=np.unique(((a+np.pi)/(2*np.pi)*36).astype(int)%36)
        if len(bins)>=32 and ring.sum()>=24:result[ids[ring]]=True
        coverage[g["name"]]={"triangles":int(ring.sum()) if len(bins)>=32 else 0,"degrees_coverage":int(len(bins))*10}
    return result,coverage
