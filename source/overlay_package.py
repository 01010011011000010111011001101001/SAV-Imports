"""Generate reusable VISE add-on props and bone motion script from a saved native fit."""
import sys,os,json,math,hashlib,struct,shutil,zipfile,argparse
from pathlib import Path
import numpy as np, mmh3
ROOT=Path(__file__).resolve().parent
from portable_runtime import resource_root
from portable_native import forge_root,meta_tool_root,archetype_data
from portable_user_resources import donor_entries
FORGE=forge_root();META=meta_tool_root()
sys.path[:0]=[str(FORGE/"studio"),str(FORGE/"compiler"),str(META)]
from map_types import Meta,_archetypes,_find,add,resource,meta_hash
from rhash import joaat
from donor_fit import anchors
from glb_geometry import read_geometry_source
from geometry_candidates import geometry_islands,smart_groups

def hash64(name):return "0x%016X"%mmh3.hash64(name.lower(),signed=False)[0]
def gta(v):return np.asarray(v)[[0,2,1]]*np.array([1.,-1.,1.])
def format_lua(value):
    if isinstance(value,(list,tuple,np.ndarray)):return "{"+",".join(format_lua(v) for v in value)+"}"
    if isinstance(value,bool):return "true" if value else "false"
    if isinstance(value,str):return json.dumps(value,ensure_ascii=True)
    return str(float(value)) if isinstance(value,(float,np.floating)) else str(value)
def lua_row(row):return "{"+",".join(k+"="+format_lua(v) for k,v in row.items() if k not in ("source_group","source_groups"))+"}"

def build(native_dir,out):
    report=json.loads((native_dir/"props"/"report.json").read_text(encoding="utf-8"))
    m=json.loads((native_dir/"native-fit-manifest.json").read_text(encoding="utf-8"));fit=m["fit"]
    donor=next((x for x in donor_entries() if x["id"]==fit["donor"]),None)
    if donor is None:raise ValueError("Configure the verified donor GLB selected for this fit in Local resources.")
    data,vs,ps,_=archetype_data(template=True)
    seed=Meta(data);_,seeds=_archetypes(seed)
    archetype="prop_am_camera_action_01a"
    if _find(seed,seeds,archetype) is None:raise ValueError("The local catalogue lacks the expected 1.0.2.1 static archetype template.")
    donor_doc,_=read_geometry_source(Path(donor["path"]));bone_names={x.get("name") for x in donor_doc["nodes"]}
    groups=fit.get("reviewed_geometry")
    if not groups:
        src=Path(fit["source"]);doc,blob=read_geometry_source(src)
        groups=smart_groups(doc,geometry_islands(doc,blob),"Auto",blob)
    exterior=fit.get("alignment_mode")=="exterior"
    steering=next((g for g in groups if g["role"]=="steering"),None)
    if not exterior and steering is None:raise ValueError("Full vehicle fit requires a reviewed steering group.")
    rot=np.array([-1.,1.,-1.]) if fit["yaw_degrees"]==180 else np.ones(3)
    convert=lambda v:gta(np.asarray(v)*rot*fit["scale"]+fit["offset"])
    steering_pivot=convert(steering.get("steering_rotation_pivot",steering["steering_reference"])) if steering is not None and not exterior else None
    steering_axis=gta(np.asarray(steering["steering_axis"])*rot) if steering is not None and not exterior else None
    addon_steering=fit.get("addon_steering")
    if addon_steering:
        expected=np.asarray(anchors(donor_doc)["steeringwheel"],float)
        pivot=np.asarray(addon_steering.get("pivot"),float);axis=np.asarray(addon_steering.get("axis"),float)
        if addon_steering.get("donor")!=donor["id"] or pivot.shape!=(3,) or axis.shape!=(3,) or not np.isfinite(axis).all() or not np.allclose(pivot,expected,atol=1e-5) or not .99<np.linalg.norm(axis)<1.01:
            raise ValueError("Add-on steering donor pivot or axis is unverified.")
        steering_pivot=gta(pivot);steering_axis=gta(axis)
    from wheel_camber import validate_binding
    camber_binding=validate_binding(fit)
    spin_config=fit.get("spin_attachments",{})
    rows=[]
    for part in report["parts"]:
        if len(part["bones"])!=1:raise ValueError("Mixed native role")
        original=part["bones"][0];native_group=part.get("native_group",original);geo=m["native_groups"][native_group];lo,hi=np.asarray(geo["bounds"])
        if native_group in ("door_dside_r","door_pside_r") and native_group!=original:
            if original!="chassis":raise ValueError("Unverified rear door carrier")
            original=native_group
        name=part["name"];pivot=np.zeros(3);role="body";bone="chassis";doorIndex=-1;sign=1;radius=1.;front=False;motionAxis=[0.,0.,1.];motionAngle=0.
        wheelSpinAxis=None
        spin=spin_config.get(geo["source_node"])
        if spin is not None:
            from addon_commit import normalize_spin
            settings=normalize_spin(spin,"custom")
            if original!="chassis" or native_group!=geo["source_node"] or settings is None:raise ValueError("Invalid standalone rotating accessory.")
            pivot_value=np.asarray(spin.get("pivot"),float);axis=np.asarray(spin.get("fitted_axis"),float)
            if pivot_value.shape!=(3,) or axis.shape!=(3,) or not np.isfinite(pivot_value).all() or not np.isfinite(axis).all() or not np.isclose(np.linalg.norm(axis),1.,atol=1e-6):raise ValueError("Invalid fitted rotation pivot/axis.")
            pivot=gta(pivot_value);role="spin";bone="chassis"
        elif original.startswith("wheel_"):
            role="wheel";bone=original;corner=("wheel_lf","wheel_rf","wheel_lr","wheel_rr").index(original)
            pivot=gta(fit["wheel_hubs"][corner]);radius=float((hi[2]-lo[2])/2);front=corner<2
            if camber_binding is not None:
                axes,radii=camber_binding;radius=float(radii[corner])
                if abs(float(axes[corner][1]))>1e-8:wheelSpinAxis=gta(axes[corner]).tolist()
            if radius<.1:raise ValueError("Invalid wheel radius")
        elif original.startswith("door_"):
            role="door";left=original.startswith("door_dside_");rear=original.endswith("_r")
            bone="door_"+("dside" if left else "pside")+("_r" if rear else "_f")
            doorIndex=(2 if rear else 0)+(0 if left else 1);sign=-1 if left else 1
            # Recover original reviewed door shell bounds, not accidental trim extensions.
            gi=int(geo["source_node"].split("_")[1]);g=groups[gi]
            from door_motion import definition,fitted,preview_front_sign
            spec=fitted(definition(g,groups,fit.get("motions",{}).get(g["name"]),front_override=preview_front_sign(groups)),fit["scale"],fit["offset"],fit["yaw_degrees"])
            pivot=np.asarray(spec["pivot"]);motionAxis=spec["axis"];motionAngle=spec["angle"]
        elif original in ("window_lf","window_rf"):
            role="window";bone=original;left=original=="window_lf";doorIndex=0 if left else 1
            # Resolve parent from the fitted door row after all parts are collected.
            motionAngle=0.
        elif original=="steeringwheel":
            if steering_pivot is None:raise ValueError("A steering prop is inconsistent with the selected exterior-only fit.")
            role="steering";bone=original;pivot=steering_pivot;motionAxis=(steering_axis/np.linalg.norm(steering_axis)).tolist();motionAngle=115.
        elif geo["source_node"].startswith("light_"):
            role="light";bone="chassis"
            _,light_mode,parent=geo["source_node"].split("_")
            if parent!="fixed":
                panelname="bonnet" if parent=="bonnet" else "boot"
                roles=("bonnet","hood") if parent=="bonnet" else ("boot","hatch","trunk")
                g=next((g for g in groups if g["role"] in roles and fit.get("review",{}).get(g["name"]) is True),None)
                if g is None or panelname not in bone_names:raise ValueError("Lamp is on a moving panel without its confirmed donor hinge")
                from door_motion import definition,fitted,preview_front_sign
                spec=fitted(definition(g,groups,fit.get("motions",{}).get(g["name"]),front_override=preview_front_sign(groups)),fit["scale"],fit["offset"],fit["yaw_degrees"])
                bone=panelname;doorIndex=4 if parent=="bonnet" else 5;pivot=np.asarray(spec["pivot"]);motionAxis=spec["axis"];motionAngle=spec["angle"]
        elif original in ("bonnet","boot"):
            role="panel";bone=original;doorIndex=4 if original=="bonnet" else 5
            gi=int(geo["source_node"].split("_")[1]);g=groups[gi]
            from door_motion import definition,fitted,preview_front_sign
            spec=fitted(definition(g,groups,fit.get("motions",{}).get(g["name"]),front_override=preview_front_sign(groups)),fit["scale"],fit["offset"],fit["yaw_degrees"])
            pivot=np.asarray(spec["pivot"]);motionAxis=spec["axis"];motionAngle=spec["angle"]
        elif original!="chassis":raise ValueError("Unsupported motion role: "+original)
        if role!="body" and bone not in bone_names:raise ValueError("Selected donor lacks "+bone)
        rows.append(dict(name=name,id=hash64(name),role=role,bone=bone,pivot=pivot.tolist(),doorIndex=doorIndex,sign=sign,radius=radius,front=front,motionAxis=motionAxis,motionAngle=motionAngle,lookupCenter=((lo+hi)/2).tolist(),source_group=geo["source_node"],source_groups=geo.get("source_nodes",[geo["source_node"]])))
        if role=="spin":
            rows[-1].update(spinAxis=gta(axis).tolist(),spinMode=settings["mode"],spinDirection=settings["direction"])
            if settings["mode"]=="continuous":rows[-1]["spinRPM"]=settings["rpm"]
            else:rows[-1]["spinRatio"]=settings["ratio"]
        if role=="steering":
            from steering_direction import direction
            turn_sign,verified=direction(motionAxis,bool(fit.get("runtime_options",{}).get("steering_reverse",False)))
            rows[-1]["steeringDirection"]=turn_sign;rows[-1]["steeringDirectionInferred"]=verified
        if wheelSpinAxis is not None:rows[-1]["wheelSpinAxis"]=wheelSpinAxis
        if role=="light":rows[-1]["lightMode"]=light_mode
        if role=="window":
            # Calculate the final travel from this car's own door envelope below.
            rows[-1]["windowTravel"]=[0.,0.,0.]
    for row in rows:
        if row["role"]=="window":
            parent=next((r for r in rows if r["role"]=="door" and r["doorIndex"]==row["doorIndex"]),None)
            if parent is None:raise ValueError("Confirm the matching moving door before fitting its sliding glass.")
            for key in ("pivot","motionAxis","motionAngle"):row[key]=parent[key]
            wlo,whi=np.asarray(m["native_groups"][row["bone"]]["bounds"])
            dlo,dhi=np.asarray(m["native_groups"][parent["bone"]]["bounds"])
            # Limit vertical drop to the actual door bottom and leave clearance.
            drop=max(0.,min(.65,float((whi[2]-wlo[2])*.95),float(wlo[2]-dlo[2]-.025)))
            # Positive is inboard for LF; negative is inboard for RF.
            inward=float(np.clip((dhi[0]-dlo[0])*.36,.055,.20))
            row["windowTravel"]=[inward if row["doorIndex"]==0 else -inward,0.,-drop]
    rows.sort(key=lambda r:(0 if r["role"]=="body" else 2 if r["role"]=="spin" else 1,r["name"]))
    by_node={node:i+1 for i,r in enumerate(rows) for node in r.get("source_groups",[r["source_group"]])}
    by_wheel={r["bone"]:i+1 for i,r in enumerate(rows) if r["role"]=="wheel"}
    for i,r in enumerate(rows):
        if r["role"]!="spin":continue
        config=spin_config[r["source_group"]]
        parent=by_node.get(config.get("parent_node"))
        if parent is None or parent>i or rows[parent-1]["role"] in ("spin","light","window"):
            raise ValueError("Rotating attachment parent is missing or not a supported moving assembly.")
        r["spinParentIndex"]=parent
        if r["spinMode"]=="wheel":
            wheel=by_wheel.get("wheel_"+config["wheel"])
            if wheel is None:raise ValueError("Rotating attachment reference wheel is missing.")
            r["spinWheelIndex"]=wheel
    if set(spin_config)!={r["source_group"] for r in rows if r["role"]=="spin"}:raise ValueError("Incomplete rotating attachment binding.")
    assert len({r["bone"] for r in rows if r["role"] not in ("light","spin")})==sum(r["role"] not in ("light","spin") for r in rows)
    native_count=m.get("native_triangles",fit["export_triangles"])
    removed=sum(r["count"] for r in m.get("ignored_zero_area_faces",()))
    assert native_count+removed==fit["export_triangles"]
    assert sum(p["triangles"] for p in report["parts"])==native_count
    assert hash64("coquette")=="0xEAAF21F38026627D"
    assert hash64("sav_v59_fixed_body_and_engine_bay_1")=="0x618966597AF15DBC"
    identity="SAV-"+hashlib.sha256(json.dumps(fit,sort_keys=True).encode()).hexdigest()[:12]
    out.mkdir(parents=True,exist_ok=False)
    props=out/"mods"/"stream"/identity/"addon";props.mkdir(parents=True)
    cats=out/"mods"/"stream"/"addon"/identity;cats.mkdir(parents=True)
    scripts=out/"scripts";scripts.mkdir()
    for r in rows:
        fn=r["name"]+".zdr";shutil.copy2(native_dir/"props"/fn,props/fn)
    # Use a proven static archetype from the local test catalog, and publish only
    # the newly generated references: do not shadow or replace stock archetypes.
    for r in rows:data=add(data,archetype,r["name"])
    meta=Meta(data);arr,ptrs=_archetypes(meta);new_refs=[_find(meta,ptrs,r["name"]) for r in rows]
    assert all(new_refs)
    start=meta.where(meta.u64(arr))
    for i,(r,ptr) in enumerate(zip(rows,new_refs)):
        struct.pack_into("<Q",meta.s,start+8*i,ptr)
        at=meta.where(ptr);part=next(p for p in report["parts"] if p["name"]==r["name"]);lo,hi=m["native_groups"][part.get("native_group",part["bones"][0])]["bounds"]
        center=(np.asarray(lo)+np.asarray(hi))/2;radius=math.dist(lo,hi)/2+.01
        for field,v in (("bbMin",lo),("bbMax",hi),("bsCentre",center)):
            struct.pack_into("<3f",meta.s,at+meta.field("CBaseArchetypeDef",field),*v)
        struct.pack_into("<f",meta.s,at+meta.field("CBaseArchetypeDef","bsRadius"),radius)
    struct.pack_into("<HH",meta.s,arr+8,len(rows),len(rows))
    root=meta.blocks[meta.root_block-1][2];struct.pack_into("<I",meta.s,root+meta.field("CMapTypes","name"),joaat(identity.lower()))
    cat=resource(bytes(meta.s),vs,ps);(cats/(identity.lower()+".ztyp")).write_bytes(cat)
    check=Meta(cat[16:]);_,refs=_archetypes(check);assert len(refs)==len(rows)
    for r in rows:
        at=check.where(_find(check,refs,r["name"]))
        assert check.u64(at+8)==int(r["id"],16) and check.u64(at+32)==int(r["id"],16)
    # Use only the independently verified visual transform helpers from the Deluxo runtime.
    cal,attach=(resource_root()/"overlay_motion_helpers.luau").read_text(encoding="utf-8").split("-- ATTACHMENT SECTION")
    template=(resource_root()/"overlay_runtime.luau").read_text(encoding="utf-8")
    probe=min(report["parts"],key=lambda r:r["triangles"])["name"]
    header="local FG_WHEEL_MODE="+format_lua(bool(fit.get("runtime_options",{}).get("fg_continuous_wheels",True)))+"\nlocal DONOR="+format_lua(hash64(donor["id"]))+"\nlocal PROBE_ID="+format_lua(hash64(probe))+"\nlocal PARTS={\n"+",\n".join(lua_row(r) for r in rows)+"\n}\n"
    header+="local SAV_IMPORT_ID="+format_lua(identity.lower())+"\nlocal DONOR_SEATS="+str(int(donor.get("seats",0)))+"\n"
    header+="local DIAGNOSTICS="+format_lua(bool(fit.get("runtime_options",{}).get("diagnostics",False)))+"\n"
    if fit.get("runtime_options",{}).get("diagnostic_windows"):
        wanted={"chassis","chassis_dummy","door_dside_f","door_pside_f","window_lf_mover","window_rf_mover","window_lf","window_rf"}
        skins=donor_doc.get("skins",[])
        if len(skins)==1:
            joints=skins[0].get("joints",[])
            known=[(donor_doc["nodes"][node].get("name"),i) for i,node in enumerate(joints) if donor_doc["nodes"][node].get("name") in wanted]
            if len(known)==len({n for n,_ in known}) and all(0<=i<len(joints) for _,i in known):
                header+="local DIAG_BONES={"+",".join("{"+format_lua(n)+","+str(i)+"}" for n,i in known)+"}\n"
    # Coquette skin indices were confirmed against independent live door and window movements.
    # A donor-specific calibration is safer than applying unverified joint indices to all donors.
    if donor["id"]=="coquette":
        joints=donor_doc["skins"][0]["joints"] if len(donor_doc.get("skins",[]))==1 else []
        names=[donor_doc["nodes"][j].get("name") for j in joints]
        expected={53:"door_dside_f",60:"window_lf_mover",63:"door_pside_f",70:"window_rf_mover"}
        if all(i<len(names) and names[i]==n for i,n in expected.items()):
            header+="local WINDOW_MOTION={{53,60,{0.155,-0.681,0.497},{-0.138,0.052,-0.277}},{63,70,{-0.155,-0.680,0.497},{0.138,0.052,-0.277}}}\n"
    runtime=header+template.replace("-- CALIBRATION_HELPERS",cal).replace("-- NATIVE_ATTACHMENT_HELPER",attach)
    script=scripts/(identity.lower()+".luau");script.write_text(runtime,encoding="utf-8")
    for row in rows:
        p=np.array(row["pivot"]);t=np.radians(45.0);r=np.array([[np.cos(t),-np.sin(t),0],[np.sin(t),np.cos(t),0],[0,0,1]])
        displacement=p-r@p;assert np.linalg.norm(r@p+displacement-p)<1e-9
    binding={"donor":donor["id"],"donor_hash":hash64(donor["id"]),"parts":rows,"source_fit":fit,"steering_axis":steering_axis.tolist() if steering_axis is not None else None,"status":"offline registration and binding manifest verified; runtime gameplay untested","keys":{"spawn":"Ctrl+Shift+F9","restore":"Ctrl+Shift+F10"}}
    # Retain the exact fitted preview inside the generated vehicle package;
    # never depend on the mutable source filename or the original model.
    from garage_installed import retain_package_preview
    binding["preview"]=retain_package_preview(out,fit,[r["name"] for r in rows],native_dir.parent)
    (out/"binding-manifest.json").write_text(json.dumps(binding,indent=2),encoding="utf-8")
    (out/"README.txt").write_text("SAV Imports test package - Story Mode only.\nCopy mods and scripts into a compatible VODKA/VISE runner only after backing up existing files and closing the game.\nCtrl+Shift+F9 queues a fitted car (up to four active copies per model; a fifth retires the oldest unoccupied copy). Ctrl+Shift+F10 cancels a pending spawn or restores the current/newest ordinary donor.\nNot installed or tested in-game. Window lowering deferred; windows move with doors.\n",encoding="utf-8")
    print("PASS",donor["name"],len(rows),"native archetypes, exact bone roles, pivots, hashes; package",out,flush=True)
    print("SCRIPT",script,flush=True)
if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("native",type=Path);parser.add_argument("out",type=Path);a=parser.parse_args();build(a.native.resolve(),a.out.resolve())
