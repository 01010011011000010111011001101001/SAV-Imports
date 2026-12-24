"""Conservative steering-wheel assembly discovery; no vehicle-name rules."""
import re
import numpy as np
from vehicle_scene import affine,compose,IDENTITY
from geometry_candidates import accessor
from door_detection import _components

def world_faces(doc,blob):
    out=[]
    def visit(i,parent):
        node=doc["nodes"][i];m=np.asarray(compose(parent,affine(node)))
        if "mesh" in node:
            for p in doc["meshes"][node["mesh"]]["primitives"]:
                if p.get("mode",4)!=4:continue
                v=accessor(doc,blob,p["attributes"]["POSITION"])@m[:3,:3].T+m[:3,3]
                f=(accessor(doc,blob,p["indices"]).ravel() if "indices" in p else np.arange(len(v))).reshape(-1,3)
                out.append(v[f])
        for j in node.get("children",[]):visit(j,m)
    for i in doc["scenes"][doc.get("scene",0)]["nodes"]:visit(i,IDENTITY)
    return np.concatenate(out)

def propose(doc,blob,groups,islands):
    body=groups[-1];faces=world_faces(doc,blob);parts,_=_components(doc,blob,all_parts=True,weld=True)
    lo=faces.reshape(-1,3).min(0);hi=faces.reshape(-1,3).max(0);span=hi-lo;car=(lo+hi)/2
    existing=[g for g in groups if g["role"]=="steering"]
    eligible=np.zeros(len(faces),bool);eligible[body["faces"]]=True
    for g in existing:eligible[g["faces"]]=True
    named=[p for p in parts if re.search(r"steering.?wheel|steering.?yoke",p["material"],re.I) and eligible[p["faces"]].any()]
    seeds=[];candidates=[]
    if named:
        for p in named:
            if p["extent"][0]>.15 and p["extent"][1]>.10:seeds.append(p)
        if not seeds:seeds=[max(named,key=lambda p:len(p["faces"]))]
        seed=max(seeds,key=lambda p:p["extent"][0]*p["extent"][1])
        wanted=[p for p in named if np.linalg.norm(p["center"]-seed["center"])<.22]
        # Explicit small controls and grips are part of the assembly.
        seed_ids=np.unique(np.concatenate([p["faces"] for p in wanted]))
    elif existing:
        seed_ids=np.unique(np.concatenate([np.asarray(g["faces"]) for g in existing]))
        seed={"faces":seed_ids}
    else:
        # Full welded islands across material layers are stronger evidence
        # than per-material fragments: instrument dials can look like rims.
        # Prefer an intact, substantial wheel-shaped object within the cabin.
        full=[]
        for island in islands:
            q=dict(island);mats=[]
            for node,prim in island.get("primitives",[]):
                slot=doc["meshes"][doc["nodes"][node]["mesh"]]["primitives"][prim].get("material")
                if slot is not None:mats.append(doc["materials"][slot].get("name",""))
            q.update(material=" ".join(mats).lower(),center=np.asarray(q["center"]),extent=np.asarray(q["extent"]),lo=np.asarray(q["lo"]),hi=np.asarray(q["hi"]),faces=np.asarray(q["faces"],int),full=True)
            full.append(q)
        for p in full+parts:
            e=p["extent"];c=p["center"];mat=p["material"]
            if len(p["faces"])<100 or not .23<e[0]<.45 or not .135<e[1]<.46 or e[2]>.40:continue
            if not .085*span[0]<abs(c[0]-car[0])<.34*span[0] or not lo[1]+.42*span[1]<c[1]<lo[1]+.87*span[1] or abs(c[2]-car[2])>.32*span[2]:continue
            if re.search(r"engine|exhaust|wheel|tyre|tire|brake|seat|glass|window|headlight|lightbar",mat):continue
            if not eligible[p["faces"]].all():continue
            # Reject paired seats, dash vents and other mirrored cabin objects.
            mirror=car+(c-car)*[-1,1,1]
            if any(q is not p and np.linalg.norm(q["center"]-mirror)<.075 and np.linalg.norm(q["extent"]-e)<.075 and len(q["faces"])>=.45*len(p["faces"]) for q in parts):continue
            pts=np.unique(np.round(faces[p["faces"]].reshape(-1,3),5),axis=0)
            if len(pts)<40:continue
            _,s,axis=np.linalg.svd(pts-pts.mean(0),full_matrices=False)
            flat=s[2]/s[0];roundness=s[1]/s[0]
            if roundness<.67 or flat>.49 or abs(axis[-1,2])<.72:continue
            proj=(pts-pts.mean(0))@axis.T;size=np.ptp(proj,axis=0)
            if size[1]/size[0]<.65:continue
            ring=np.linalg.norm((proj[:,:2]-(proj[:,:2].max(0)+proj[:,:2].min(0))/2)/(size[:2]/2),axis=1)
            if np.mean(ring>.65)<(.59 if p.get("full") else .65):continue
            score=abs(1-roundness)+flat+abs(e[0]-.35)+abs(1-size[1]/size[0])-.05*np.log1p(len(p["faces"]))-(1.0 if p.get("full") else 0.)
            candidates.append((score,p))
        if not candidates:return groups
        seed=min(candidates,key=lambda a:a[0])[1]
        near=[p for _,p in candidates if np.linalg.norm(p["center"]-seed["center"])<.065 and abs(p["extent"][0]-seed["extent"][0])<.050]
        seed_ids=np.unique(np.concatenate([p["faces"] for p in near]))
    seed_ids=seed_ids[eligible[seed_ids]]
    if not len(seed_ids):return groups
    pts=np.unique(np.round(faces[seed_ids].reshape(-1,3),5),axis=0);sl=pts.min(0);sh=pts.max(0);mid=(sl+sh)/2
    if not .15<sh[0]-sl[0]<.65 or sh[2]-sl[2]>.5:return groups
    # Attach only compact controls and overlays in the wheel's local envelope.
    # Never annex the steering shaft/dash solely because it touches the rim.
    used=np.zeros(len(faces),bool);used[seed_ids]=True
    eps=np.array([.017,.022,.028])
    for p in parts:
        ids=p["faces"];c=p["center"];e=p["extent"]
        if not eligible[ids].all() or np.any(p["lo"]<sl-eps) or np.any(p["hi"]>sh+eps):continue
        if re.search(r"seat|dashboard|dash_|column|pedal|console|engine|glass|window|light",p["material"]):continue
        if np.linalg.norm((c-mid)/np.maximum(sh-sl,.08))>1.05:continue
        if not named and not existing and seed.get("full") and not used[ids].any() and max(e)>.13:continue
        used[ids]=True
    ids=np.flatnonzero(used);points=faces[ids].reshape(-1,3)
    # Rim reference derives from the lateral grip surfaces, not column pivot.
    from donor_fit import rim_center
    grip,width=rim_center(pts)
    _,_,axes=np.linalg.svd(pts-pts.mean(0),full_matrices=False);normal=axes[-1]
    # Orient normal toward the driver, away from inferred front end.
    direction=np.sign(mid[2]-car[2]) or 1.
    if normal[2]*direction>0:normal=-normal
    pivot=grip.copy()
    # A squared racing wheel puts substantial display, switch and grip
    # geometry on one side of its face. Its PCA plane can therefore tilt
    # away from the shaft. Find the rear circular coupling independently.
    hubs=[]
    for part in named if named else []:
        e=part["extent"];c=part["center"]
        if not .045<e[0]<min(.19,width*.70) or not .70<e[1]/max(e[0],1e-8)<1.3 or e[2]>.13:continue
        if abs(c[0]-grip[0])>max(.025,width*.10) or abs(c[1]-grip[1])>.12:continue
        rear=(c[2]-grip[2])*direction
        if not .025<rear<.24:continue
        p0=np.unique(np.round(faces[part["faces"]].reshape(-1,3),5),axis=0)
        if len(p0)<30:continue
        _,ss,ax=np.linalg.svd(p0-p0.mean(0),full_matrices=False)
        if ss[1]/ss[0]<.82 or abs(ax[-1,2])<.87:continue
        score=abs(1-ss[1]/ss[0])+abs(1-e[1]/e[0])+.5*abs(c[0]-grip[0])-rear
        hubs.append((score,c,ax[-1]))
    if hubs:
        _,pivot,normal=min(hubs,key=lambda h:h[0]);normal=normal/np.linalg.norm(normal)
        if normal[2]*direction>0:normal=-normal
    remain=np.asarray(body["faces"],int);body["faces"]=remain[~used[remain]].tolist();body["triangles"]=len(body["faces"])
    g={"name":"Steering wheel - rotate candidate","role":"steering","confidence":"Compact rim/controls separated from fixed cabin; preview rotation and use rear cut plane if needed.","faces":ids.tolist(),"triangles":len(ids),"lo":points.min(0).tolist(),"hi":points.max(0).tolist(),"nodes":[],"island_ids":[],"steering_reference":grip.tolist(),"steering_width":width,"steering_axis":normal.tolist(),"steering_rotation_pivot":pivot.tolist(),"steering_axis_source":"circular rear hub" if hubs else "rim plane estimate"}
    result=[g0 for g0 in groups[:-1] if g0["role"]!="steering"]+[g,body]
    # Return explicit named leftovers to fixed body rather than lose geometry.
    for old in existing:
        body["faces"].extend(int(f) for f in old["faces"] if not used[f])
    body["faces"]=sorted(set(body["faces"]));body["triangles"]=len(body["faces"])
    assert sum(g0["triangles"] for g0 in result)==len(faces)
    assert len({f for g0 in result for f in g0["faces"]})==len(faces)
    return result
