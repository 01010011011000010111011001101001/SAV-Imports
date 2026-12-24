"""Recover door surfaces from original unwelded triangle connectivity."""
import numpy as np
from collections import defaultdict
import re
from vehicle_scene import affine,compose,IDENTITY
from geometry_candidates import accessor

def _components(doc,blob,all_parts=False,weld=False):
    rows=[];start=0
    def visit(i,parent):
        nonlocal start
        node=doc["nodes"][i];m=np.asarray(compose(parent,affine(node)))
        if "mesh" in node:
            for pi,p in enumerate(doc["meshes"][node["mesh"]]["primitives"]):
                if p.get("mode",4)!=4:continue
                v=accessor(doc,blob,p["attributes"]["POSITION"])@m[:3,:3].T+m[:3,3]
                f=(accessor(doc,blob,p["indices"]).ravel() if "indices" in p else np.arange(len(v))).reshape(-1,3)
                base=start;start+=len(f)
                mat=doc["materials"][p["material"]].get("name","").lower() if "material" in p else ""
                # Wheel and mechanical materials cannot supply door panels.
                if not all_parts and re.search(r"tire|tyre|tread|wheel|rim|brake|exhaust|engine|suspension|seatbelt|seat_belt|dashboard|dash_|console|pedal",mat):continue
                # Local welding across source UV splits, within the same
                # primitive only; never join unrelated material nodes.
                if weld:
                    _,inverse=np.unique(np.round(v/.00015).astype(np.int64),axis=0,return_inverse=True)
                    topology=inverse.ravel()[f];num=int(inverse.max())+1
                else:topology=f;num=len(v)
                parent_ids=list(range(num))
                def root(i):
                    while parent_ids[i]!=i:parent_ids[i]=parent_ids[parent_ids[i]];i=parent_ids[i]
                    return i
                for a,b,c in topology:
                    a,b,c=root(int(a)),root(int(b)),root(int(c));parent_ids[b]=a;parent_ids[c]=a
                groups=defaultdict(list)
                for j,a in enumerate(topology[:,0]):groups[root(int(a))].append(j)
                for g in groups.values():
                    if not all_parts and len(g)<8:continue
                    pts=v[f[g].ravel()];lo=pts.min(0);hi=pts.max(0)
                    rows.append({"faces":np.asarray(g,dtype=np.int64)+base,"lo":lo,"hi":hi,"center":(lo+hi)/2,"extent":hi-lo,"material":mat,"nodes":[i]})
        for child in node.get("children",[]):visit(child,m)
    for i in doc["scenes"][doc.get("scene",0)]["nodes"]:visit(i,IDENTITY)
    return rows,start

def propose(doc,blob,groups,islands,door_count="Auto"):
    if any(g["role"]=="door" for g in groups):return groups
    lo=np.min([i["lo"] for i in islands],axis=0);hi=np.max([i["hi"] for i in islands],axis=0);span=hi-lo;center=(lo+hi)/2
    body=groups[-1]
    available=np.zeros(sum(g["triangles"] for g in groups),bool);available[body["faces"]]=True
    parts,n=_components(doc,blob)
    if n!=len(available):raise ValueError("Door topology source face count mismatch")
    def glass(p):return bool(re.search(r"glass|window|windscreen|windshield",p["material"]))
    candidates=[]
    for p in parts:
        c=p["center"]-center;e=p["extent"]
        if (abs(c[0])>.31*span[0] and abs(c[2])<.14*span[2] and .31*span[1]<e[1]<.82*span[1]
            and .20*span[2]<e[2]<.38*span[2] and .025*span[0]<e[0]<.25*span[0]
            and len(p["faces"])>=100 and not glass(p) and not re.search(r"interior|leather|fabric|seat|carpet|plastic|light",p["material"])
            and available[p["faces"]].all()):
            candidates.append(p)
    pairs=[]
    for a in candidates:
        c=a["center"]-center
        if c[0]>=0:continue
        reflected=center+c*np.array([-1,1,1])
        for b in candidates:
            err=np.linalg.norm((b["center"]-reflected)/span)
            shape=np.linalg.norm((a["extent"]-b["extent"])/span)
            if b["center"][0]<=center[0] or err>.025 or shape>.04:continue
            if abs(len(a["faces"])-len(b["faces"]))/max(len(a["faces"]),len(b["faces"]))>.30:continue
            # Prefer substantial side shells and paint; do not accept a narrow trim strip.
            score=(2. if any(x in a["material"] for x in ("paint","body")) else 0.)+min(a["extent"][1]/span[1],b["extent"][1]/span[1])+min(a["extent"][2]/span[2],b["extent"][2]/span[2])-.9*err-abs(c[2])/span[2]
            pairs.append((score,a,b))
    if not pairs:return groups
    _,left,right=max(pairs,key=lambda p:p[0])
    selected=[]
    welded,_=_components(doc,blob,all_parts=True,weld=True)
    for side,shell in (("Left",left),("Right",right)):
        sign=-1 if side=="Left" else 1
        shell_low=shell["lo"];shell_high=shell["hi"]
        # Door trim is confined to the same longitudinal seam, on the same side.
        # Inboard dashboard, seats and center console are never picked.
        inner=min(abs(shell_low[0]-center[0]),abs(shell_high[0]-center[0]))-.040*span[0]
        inner=max(inner,.23*span[0])
        low=shell_low-np.array([.09*span[0],.05*span[1],.018*span[2]])
        high=shell_high+np.array([.09*span[0],.09*span[1],.018*span[2]])
        pieces=[shell];windows=[]
        # Door glazing slopes inward above its beltline. Evaluate complete
        # material-connected glass independently of the lower door-card cutoff.
        for p in welded:
            if not glass(p) or re.search(r"glassred|glassclear|light|lamp|mirror",p["material"]):continue
            e=p["extent"];c=p["center"]
            nearest=min(sign*(p["lo"][0]-center[0]),sign*(p["hi"][0]-center[0]))
            if nearest<.23*span[0] or sign*(c[0]-center[0])<.29*span[0]:continue
            if e[2]<.12*span[2] or e[1]<.08*span[1] or e[0]>.16*span[0]:continue
            if p["lo"][2]<shell_low[2]-.025*span[2] or p["hi"][2]>shell_high[2]+.025*span[2]:continue
            if not shell_high[1]-.13*span[1]<=p["lo"][1]<=shell_high[1]+.10*span[1]:continue
            if available[p["faces"]].any():windows.append(p)
        for p in parts:
            if p is shell:continue
            c=p["center"];e=p["extent"]
            if sign*(c[0]-center[0])<inner or sign*(p["lo"][0]-center[0])<inner and sign*(p["hi"][0]-center[0])<inner:continue
            # Require all vertices to be outside the interior exclusion plane.
            if min(sign*(p["lo"][0]-center[0]),sign*(p["hi"][0]-center[0]))<inner:continue
            if p["lo"][2]<low[2] or p["hi"][2]>high[2] or p["lo"][1]<low[1]:continue
            if not shell_low[2]+.008*span[2]<c[2]<shell_high[2]-.008*span[2]:continue
            if not available[p["faces"]].all():continue
            if glass(p):
                if e[2]>.12*span[2] and e[1]>.08*span[1] and p["hi"][1]<=high[1]+.18*span[1]:windows.append(p)
                continue
            if p["hi"][1]>high[1] or e[0]>.26*span[0] or e[2]>.39*span[2] or re.search(r"seat|light|mirror|wiper|steering|dashboard|console|engine|bumper",p["material"]):continue
            pieces.append(p)
        def append(name,role,items,why):
            ids=np.unique(np.concatenate([p["faces"] for p in items]));ids=ids[available[ids]]
            if not len(ids):return
            available[ids]=False
            lo=np.min([p["lo"] for p in items],0);hi=np.max([p["hi"] for p in items],0)
            selected.append({"name":name,"role":role,"confidence":why,"faces":ids.tolist(),"triangles":len(ids),"lo":lo.tolist(),"hi":hi.tolist(),"nodes":sorted({n for p in items for n in p["nodes"]}),"island_ids":[],"hinge_review":True})
        append(f"Door • {side} (seam candidate)","door",pieces,"Matched original side-shell topology and nearby bounded trim. Inspect the highlighted shell and interior before approving; dashboard excluded by the inboard boundary.")
        if selected and selected[-1]["role"]=="door":selected[-1].update(inboard_cutoff=float(inner),shell_lo=shell_low.tolist(),shell_hi=shell_high.tolist())
        if windows:
            existing=next((g for g in groups if g["role"]=="sliding-window candidate" and side in g["name"] and "rear" not in g["name"].lower()),None)
            if existing:
                extra=np.unique(np.concatenate([p["faces"] for p in windows]));extra=extra[available[extra]]
                if len(extra):
                    available[extra]=False;existing["faces"]=np.unique(np.r_[existing["faces"],extra]).tolist();existing["triangles"]=len(existing["faces"])
            else:
                append(f"Glass - {side} front door (seam candidate)","sliding-window candidate",windows,"Complete side glass located above the door seam; review sliding motion.")
    if not selected:return groups
    # Exact coincident layers (front/back material variants or duplicated UV
    # surfaces) must travel together. Only unassigned body faces can be added.
    vertices=[];faces=[];offset=0
    def collect(i,parent):
        nonlocal offset
        node=doc["nodes"][i];m=np.asarray(compose(parent,affine(node)))
        if "mesh" in node:
            for p in doc["meshes"][node["mesh"]]["primitives"]:
                if p.get("mode",4)!=4:continue
                v=accessor(doc,blob,p["attributes"]["POSITION"])@m[:3,:3].T+m[:3,3]
                f=(accessor(doc,blob,p["indices"]).ravel() if "indices" in p else np.arange(len(v))).reshape(-1,3)
                vertices.append(v);faces.append(f.astype(np.int64)+offset);offset+=len(v)
        for c in node.get("children",[]):collect(c,m)
    for i in doc["scenes"][doc.get("scene",0)]["nodes"]:collect(i,IDENTITY)
    v=np.vstack(vertices);f=np.vstack(faces)
    _,vertex=np.unique(np.round(v/.00015).astype(np.int64),axis=0,return_inverse=True)
    vertex=vertex.ravel();fkeys=vertex[f]
    _,duplicate=np.unique(np.sort(fkeys,axis=1),axis=0,return_inverse=True);duplicate=duplicate.ravel()
    # Reconnect UV-split faces only inside their original material primitive.
    # This recovers complete trim cards and door skirts without joining the
    # full welded vehicle or crossing the dashboard's centre.
    for g in selected:
        if g["role"]!="door":continue
        ids=np.asarray(g["faces"],dtype=np.int64)
        related=np.flatnonzero(np.isin(duplicate,duplicate[ids])&available)
        if len(related):
            ids=np.unique(np.r_[ids,related]);available[related]=False
        # Recover other authored patches of a partly duplicated trim component
        # only when the complete component remains in the side-door envelope.
        known=np.zeros(int(vertex.max())+1,bool);known[fkeys[ids].ravel()]=True
        sign=-1 if "Left" in g["name"] else 1
        low=np.asarray(g["lo"])-np.array([.035*span[0],.045*span[1],.018*span[2]])
        high=np.asarray(g["hi"])+np.array([.035*span[0],.045*span[1],.018*span[2]])
        inner=float(g.get("inboard_cutoff",.29*span[0]))
        extra=[]
        for part in parts:
            if not available[part["faces"]].any() or glass(part):continue
            if min(sign*(part["lo"][0]-center[0]),sign*(part["hi"][0]-center[0]))<inner:continue
            if np.any(part["lo"][1:]<low[1:]) or np.any(part["hi"][1:]>high[1:]):continue
            if np.any(part["extent"]>np.array([.25*span[0],.82*span[1],.39*span[2]])):continue
            if re.search(r"dashboard|dash_|console|seat|steering|engine|bumper|wheel|tire|tyre",part["material"]):continue
            keys=np.unique(fkeys[part["faces"]])
            if known[keys].mean()>=.72:
                new=part["faces"][available[part["faces"]]];extra.extend(new);available[new]=False
        if extra:ids=np.unique(np.r_[ids,np.array(extra,dtype=np.int64)])
        membership=np.zeros(len(available),bool);membership[ids]=True
        fixed=np.zeros(len(available),bool)
        for part in welded:
            part_ids=part["faces"];selected_count=int(membership[part_ids].sum())
            if not selected_count:continue
            e=part["extent"];c=part["center"];material=part["material"]
            named_fixed=bool(re.search(r"seat.?belt|dashboard|dash_|console|seat_belt|suspension|exhaust",material))
            bottom_strip=e[1]<.09*span[1] and c[1]<low[1]+.15*span[1] and e[2]>.10*span[2]
            tall_belt=e[1]>.42*span[1] and e[0]<.065*span[0] and e[2]<.065*span[2] and min(abs(c[2]-low[2]),abs(c[2]-high[2]))<.045*span[2]
            # Seat controls and dashboard protrusions are inward of the door
            # card, even when their material is shared with interior trim.
            inboard=sign*(c[0]-center[0])<inner and min(sign*(part["lo"][0]-center[0]),sign*(part["hi"][0]-center[0]))<inner-.006*span[0]
            if named_fixed or bottom_strip or tall_belt or inboard:
                fixed[part_ids]=True
                available[part_ids[membership[part_ids]]]=True
                membership[part_ids]=False
                continue
            outside=min(sign*(part["lo"][0]-center[0]),sign*(part["hi"][0]-center[0]))
            if sign*(c[0]-center[0])<inner or outside<inner-.028*span[0] or glass(part):continue
            if (part["lo"][2]<low[2]-.025*span[2] or part["hi"][2]>high[2]+.025*span[2] or
                part["lo"][1]<low[1]-.035*span[1] or part["hi"][1]>high[1]+.075*span[1]):continue
            if e[2]>.37*span[2] or e[0]>.25*span[0] or e[1]>.85*span[1]:continue
            overlap=selected_count/len(part_ids)
            exterior=outside>.39*span[0] and e[1]>.19*span[1]
            small_trim=(e[1]<.18*span[1] and e[2]<.16*span[2] and low[2]+.05*span[2]<c[2]<high[2]-.05*span[2])
            if overlap>=.20 or (exterior and overlap>=.065) or (small_trim and overlap>=.16):
                new=part_ids[available[part_ids]];available[new]=False;membership[new]=True
        # Recover small fasteners, door-handle buttons, decorative inserts
        # and the mirror-side triangular window mount only when the *whole*
        # local component lies on the door-side seam and touches its surfaces.
        shell_lo=np.asarray(g.get("shell_lo",g["lo"]));shell_hi=np.asarray(g.get("shell_hi",g["hi"]))
        grid=max(.004,min(.016,span[0]*.006))
        seed_ids=np.flatnonzero(membership)
        # Side door glass is a separate sliding part, but can support frame
        # trim detection. It is never itself absorbed by this contact pass.
        glass_ids=[np.asarray(w["faces"],int) for w in groups[:-1]+selected if w["role"]=="sliding-window candidate" and ("Left" if sign<0 else "Right") in w["name"]]
        if glass_ids:seed_ids=np.r_[seed_ids,*glass_ids]
        cells=set(map(tuple,np.unique(np.floor(v[f[seed_ids].ravel()]/grid).astype(np.int64),axis=0)))
        offsets=[(a,b,c) for a in (-1,0,1) for b in (-1,0,1) for c in (-1,0,1)]
        for part in welded:
            ids_part=part["faces"];new=ids_part[available[ids_part]&~fixed[ids_part]]
            if not len(new):continue
            e=part["extent"];c=part["center"];mat=part["material"]
            outside=min(sign*(part["lo"][0]-center[0]),sign*(part["hi"][0]-center[0]))
            if outside<inner-.006*span[0] or sign*(c[0]-center[0])<inner:continue
            if re.search(r"seat.?belt|dashboard|dash_|console|seat|engine|exhaust|wheel|tyre|tire|suspension|light|wiper",mat):continue
            if e[2]>.16*span[2] or e[1]>.30*span[1] or e[0]>.12*span[0]:continue
            if part["lo"][2]<shell_lo[2]-.017*span[2] or part["hi"][2]>shell_hi[2]+.035*span[2]:continue
            if not shell_lo[2]<c[2]<shell_hi[2] or part["lo"][1]<shell_lo[1]-.015*span[1] or part["hi"][1]>shell_hi[1]+.21*span[1]:continue
            if e[1]<.09*span[1] and c[1]<shell_lo[1]+.12*span[1] and e[2]>.10*span[2]:continue
            if glass(part):
                if not (e[2]<.11*span[2] and part["lo"][1]>shell_hi[1]-.12*span[1]):continue
            points=np.unique(np.floor(v[f[ids_part].ravel()]/grid).astype(np.int64),axis=0)
            if len(points)>240:points=points[np.linspace(0,len(points)-1,240).astype(int)]
            hits=sum(any((int(a)+da,int(b)+db,int(c0)+dc) in cells for da,db,dc in offsets) for a,b,c0 in points)
            # Real geometric contact, not mere proximity of bounding boxes.
            if hits>=min(4,len(points)) and hits/max(1,len(points))>=.30:
                membership[new]=True;available[new]=False
        # Small inboard trim needs direct evidence of contact with an
        # independently authored major door panel, not a chain of other
        # nearby small objects. This filters loose cabin and seat hardware.
        trusted=[]
        for part in welded:
            pp=part["faces"];e=part["extent"]
            if membership[pp].all() and e[2]>.115*span[2] and e[1]>.115*span[1] and not glass(part):
                trusted.extend(pp)
        if trusted:
            contact_grid=max(.006,.006*span[0])
            anchor_cells=set(map(tuple,np.unique(np.floor(v[f[np.asarray(trusted,dtype=int)].ravel()]/contact_grid).astype(np.int64),axis=0)))
            for part in welded:
                pp=part["faces"];picked=pp[membership[pp]]
                if not len(picked) or not membership[pp].all():continue
                e=part["extent"];c=part["center"]
                if glass(part) or e[2]>.11*span[2] or e[1]>.18*span[1]:continue
                if sign*(c[0]-center[0])>=min(abs(shell_lo[0]-center[0]),abs(shell_hi[0]-center[0])) or c[1]>shell_hi[1]-.02*span[1]:continue
                pts=np.unique(np.floor(v[f[pp].ravel()]/contact_grid).astype(np.int64),axis=0)
                if len(pts)>300:pts=pts[np.linspace(0,len(pts)-1,300).astype(int)]
                hits=sum(any((int(a)+da,int(b)+db,int(c0)+dc) in anchor_cells for da,db,dc in offsets) for a,b,c0 in pts)
                if hits/max(1,len(pts))<.12:
                    membership[picked]=False;available[picked]=True;fixed[pp]=True
        ids=np.flatnonzero(membership)
        closure=np.flatnonzero(np.isin(duplicate,duplicate[ids])&available&~fixed)
        ids=np.unique(np.r_[ids,closure]);available[closure]=False
        g["faces"]=ids.tolist();g["triangles"]=len(ids)
        points=v[f[ids].ravel()];g["lo"]=points.min(0).tolist();g["hi"]=points.max(0).tolist()
        g["confidence"]+=" Matching overlapping material layers and closely matching trim patches included."
    body["faces"]=np.flatnonzero(available).tolist();body["triangles"]=len(body["faces"])
    result=groups[:-1]+selected+[body]
    assert sum(g["triangles"] for g in result)==len(available)
    assert len(set(f for g in result for f in g["faces"]))==len(available)
    return result


def component_map(doc,blob,weld=False):
    rows,n=_components(doc,blob,all_parts=True,weld=weld)
    mapping=np.full(n,-1,np.int32)
    for i,row in enumerate(rows):mapping[row["faces"]]=i
    assert np.all(mapping>=0)
    return mapping,[p["faces"] for p in rows]


def coincident_map(doc,blob):
    vertices=[];faces=[];offset=0
    def visit(i,parent):
        nonlocal offset
        node=doc["nodes"][i];m=np.asarray(compose(parent,affine(node)))
        if "mesh" in node:
            for p in doc["meshes"][node["mesh"]]["primitives"]:
                if p.get("mode",4)!=4:continue
                v=accessor(doc,blob,p["attributes"]["POSITION"])@m[:3,:3].T+m[:3,3]
                f=(accessor(doc,blob,p["indices"]).ravel() if "indices" in p else np.arange(len(v))).reshape(-1,3)
                vertices.append(v);faces.append(f.astype(np.int64)+offset);offset+=len(v)
        for j in node.get("children",[]):visit(j,m)
    for i in doc["scenes"][doc.get("scene",0)]["nodes"]:visit(i,IDENTITY)
    _,vertex=np.unique(np.round(np.vstack(vertices)/.00015).astype(np.int64),axis=0,return_inverse=True)
    _,dupe=np.unique(np.sort(vertex.ravel()[np.vstack(faces)],axis=1),axis=0,return_inverse=True)
    return dupe.ravel()
