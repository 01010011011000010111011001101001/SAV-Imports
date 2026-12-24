"""Conservative front side-pane options for explicit manual rolling-glass review."""
import re,numpy as np

def candidates(doc,blob,groups,manual):
    if any(g.get("role")=="sliding-window candidate" for g in groups):return groups
    doors=[g for g in groups if g.get("role")=="door" and "rear" not in g["name"].lower()]
    if len(doors)!=2:return groups
    lo=np.min([g["lo"] for g in groups],axis=0);hi=np.max([g["hi"] for g in groups],axis=0);span=np.maximum(hi-lo,1e-8);center=(lo+hi)/2
    from door_detection import _components
    components,_=_components(doc,blob,all_parts=True,weld=True)
    materials={m.get("name","").lower():m for m in doc.get("materials",[])};pool={"Left":[],"Right":[]}
    for p in components:
        name=p["material"];m=materials.get(name,{})
        alpha=m.get("pbrMetallicRoughness",{}).get("baseColorFactor",[1,1,1,1])[3]
        transparent=(m.get("alphaMode")=="BLEND" and .05<alpha<.85) or m.get("extensions",{}).get("KHR_materials_transmission",{}).get("transmissionFactor",0)>.1
        if not transparent or re.search(r"windscreen|windshield|rear.?window|quarter|mirror|light|lamp|seat|wheel|brake",name):continue
        c=(p["center"]-lo)/span;e=p["extent"]/span
        if len(p["faces"])<4 or abs(c[0]-.5)<.24 or not .54<c[1]<.91 or not .32<c[2]<.68:continue
        if not (.115<=e[2]<=.33 and .08<=e[1]<=.44 and e[0]<.18):continue
        side="Left" if c[0]<.5 else "Right";door=next((g for g in doors if side.lower() in g["name"].lower()),None)
        if door is None:continue
        dl=np.asarray(door.get("shell_lo",door["lo"]));dh=np.asarray(door.get("shell_hi",door["hi"]))
        if p["lo"][2]<dl[2]-.025*span[2] or p["hi"][2]>dh[2]+.025*span[2]:continue
        # Require material-separated pane with proof of matching actual door
        # ownership/contact, or a pane directly above the bounded door shell.
        if len(set(p["faces"])&set(door["faces"]))<len(p["faces"])*.2 and not dh[1]-.12*span[1]<=p["lo"][1]<=dh[1]+.14*span[1]:continue
        pool[side].append((p,e,c))
    pairs=[]
    for a,ae,ac in pool["Left"]:
        for b,be,bc in pool["Right"]:
            if a["material"]!=b["material"] or np.linalg.norm(ac-np.array([1-bc[0],bc[1],bc[2]]))>.035 or np.linalg.norm(ae-be)>.05:continue
            pairs.append((min(ae[2],be[2]),a,b))
    if not pairs:return groups
    pairs.sort(reverse=True,key=lambda x:x[0]);best=pairs[0]
    if len(pairs)>1 and pairs[1][0]>.88*best[0]:return groups
    result=list(groups)
    for side,p in (("Left",best[1]),("Right",best[2])):
        eligible=sorted(map(int,p["faces"]));selected=manual.get("Glass "+side,eligible)
        if not isinstance(selected,list) or not selected or not set(selected).issubset(eligible):raise ValueError("Manual window selection no longer matches verified side-pane geometry.")
        selected=sorted(set(map(int,selected)))
        result.insert(len(result)-1,dict(name=f"Glass - {side} front door (manual pane)",role="sliding-window candidate",confidence="Separate paired translucent side pane; explicitly inspect and select rolling glass. Fixed quarter panes and windscreen excluded.",faces=selected,triangles=len(selected),lo=p["lo"].tolist(),hi=p["hi"].tolist(),nodes=p["nodes"],island_ids=[],manual_glass=True,manual_glass_side=side,manual_glass_eligible=eligible))
    return result
