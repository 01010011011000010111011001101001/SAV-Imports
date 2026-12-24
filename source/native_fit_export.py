"""Convert a saved fitted vehicle to high-detail standalone native props, no refitting."""
import argparse,sys,json,math,struct,hashlib,os,time,shutil,re
from copy import deepcopy
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parent
from portable_native import forge_root,phoenix_template,texture_encoder,carrier_path
FORGE=forge_root()
sys.path[:0]=[str(FORGE/"studio"),str(FORGE/"compiler"),str(FORGE/"research")]
from reference_fragment import ReferenceFragment
from complex_drawable import DrawableWriter
from glb_geometry import read_geometry_source,primitive_streams
from material_sources import store_materials
from automotive import plan
from native_materials import MaterialCompiler
from vehicle_scene import affine,point
from sav_imports import native,read_resource,Drawable
from collections import defaultdict

def addressable_faces(indices,vertex_count):
    """Discard only duplicate-index triangles, which mathematically have zero area.

    No positional welding, epsilon, area threshold or repair of invalid indices.
    Keep the input face order so valid native primitives remain byte-stable.
    """
    a=np.asarray(indices)
    if a.dtype.kind not in "iu" or a.ndim!=1 or not len(a) or len(a)%3:
        raise ValueError("Invalid native triangle list")
    if np.any(a<0) or np.any(a>=vertex_count):raise ValueError("Out-of-range native triangle index")
    t=a.reshape(-1,3);skip=(t[:,0]==t[:,1])|(t[:,1]==t[:,2])|(t[:,0]==t[:,2])
    if not skip.any():return indices,()
    return t[~skip].ravel().tolist(),tuple(np.flatnonzero(skip).tolist())

def convert(source,out,runner=None):
    manifest=json.loads((source.parent/"fit-manifest.json").read_text(encoding="utf-8"))
    doc,data=read_geometry_source(source)
    from paint_gradient import guard_native
    guard_native(doc,manifest.get("paint"),allow_fitted=True)
    path,ref=phoenix_template()
    carrier=carrier_path(runner)
    encoder=texture_encoder(FORGE)
    out.mkdir(parents=True,exist_ok=False)
    raw=out/"native-source";raw.mkdir()
    appearance=store_materials(source,raw)
    from paint_gradient import prepare_native_textures
    prepare_native_textures(appearance,raw)
    from paint_choice import native_black_gloss_fallback
    gloss=native_black_gloss_fallback(doc)
    if gloss:
        # Compile only the corrected diffuse of these slots; source GLB and
        # all other materials/UV data remain untouched.
        native_materials=list(doc["materials"])
        for index, material in gloss.items():
            native_materials[index]=material
            appearance["materials"][index]=material
        rows=plan({**doc,"materials":native_materials},{})
    else:
        rows=plan(doc,{})
    appearance["automotive"]=rows
    (raw/"automotive.json").write_text(json.dumps(rows,indent=2),encoding="utf-8")
    bones={b["name"]:b["index"] for b in ref["drawable"]["skeleton"]}
    spin_config=manifest.get("spin_attachments",{})
    if not isinstance(spin_config,dict) or len(spin_config)>16 or any(not re.fullmatch(r"spin_(0|[1-9][0-9]?)",k) for k in spin_config):
        raise ValueError("Invalid rotating accessory groups.")
    # Resolve door sides from final fitted coordinates. Generic detected names
    # such as ``Door named component 12`` carry no meaningful side or axle.
    hubs=manifest.get("wheel_hubs")
    if hubs is not None:
        hubs=np.asarray(hubs,float)
        if hubs.shape!=(4,3) or not np.isfinite(hubs).all():raise ValueError("Invalid fitted wheel hub positions.")
        center_x=float(np.mean(hubs[:,0]));front_y=-float(np.mean(hubs[:2,2]));rear_y=-float(np.mean(hubs[2:,2]));axle_split=(front_y+rear_y)*.5
    else:center_x=0.;front_y=1.;rear_y=-1.;axle_split=0.
    door_nodes={}
    for node in doc["nodes"]:
        name=node.get("name","")
        if "mesh" not in node or not name.startswith("reviewed_") or "door" not in name or "_glass_" in name:continue
        coords=np.vstack([np.asarray(primitive_streams(doc,data,pr)[0]) for pr in doc["meshes"][node["mesh"]]["primitives"]])
        center=(coords.min(0)+coords.max(0))*.5
        side="dside" if center[0]<center_x else "pside"
        door_nodes[name]=(side,float(center[1]))
    def door_bone(name):
        side,y=door_nodes[name]
        peers=[other for other,(s,_) in door_nodes.items() if s==side]
        rear=abs(y-rear_y)<abs(y-front_y) if len(peers)>1 else "rear" in name
        return "door_"+side+("_r" if rear else "_f")
    window_fallbacks={}
    def binding(name,node):
        if name in spin_config:return "chassis"
        if name.startswith("light_"):
            _,mode,parent=name.split("_")
            family={"head":"headlight","tail":"taillight","brake":"brakelight"}[mode]
            return family+("_l" if parent=="fixed" else "_r")
        if name=="body":return "chassis"
        if name.startswith("wheel_"):return name
        if name.startswith("reviewed_") and "_glass_" in name and "_door" in name:
            coords=np.vstack([np.asarray(primitive_streams(doc,data,pr)[0]) for pr in doc["meshes"][node["mesh"]]["primitives"]])
            center=(coords.min(0)+coords.max(0))*.5
            side="dside" if center[0]<center_x else "pside"
            calibrated=(manifest["donor"]=="coquette" and "_rear_" not in name and any(k in name for k in ("_left_","_right_")))
            if calibrated:return "window_lf" if side=="dside" else "window_rf"
            # Preserve glass and its alignment. On an uncalibrated donor it
            # follows the nearest confirmed door on its side, but cannot roll
            # independently; if no such door exists it stays on the chassis.
            candidates=[(abs(float(center[1])-y),other) for other,(s,y) in door_nodes.items() if s==side]
            parent=door_bone(min(candidates)[1]) if candidates else "chassis"
            window_fallbacks[name]=parent
            print(f"Window motion not calibrated for {manifest['donor']}: {name} exported fixed to {parent}",flush=True)
            return parent
        if name in door_nodes:return door_bone(name)
        if "steering_wheel" in name:return "steeringwheel"
        if "bonnet" in name or "hood" in name:return "bonnet"
        if "boot" in name or "trunk" in name or "hatch" in name:return "boot"
        raise ValueError("Unsupported reviewed part "+name)
    group_sections=defaultdict(list);counts=defaultdict(int);expected={};zero_area_by_primitive=[]
    old_groups=sum(manifest["groups"].values())!=manifest["export_triangles"]
    old_letter_count=0
    for i,node in enumerate(doc["nodes"]):
        if "mesh" not in node:continue
        name=node["name"];bone=binding(name,node)
        native_group=name if name in spin_config else bone
        if name in spin_config:
            idx=bones["chassis"]
        elif bone not in bones:
            if bone not in ("door_dside_r","door_pside_r"):
                raise ValueError("Encoding template lacks a verified carrier for "+bone)
            idx=bones["chassis"]
        else:
            idx=bones[bone]
        target_sections=group_sections[native_group]
        previous_count=counts[native_group]
        if native_group in expected and native_group not in ("bonnet","boot","door_dside_f","door_pside_f","door_dside_r","door_pside_r","chassis"):
            raise ValueError("Duplicate native motion group "+native_group)
        # Fitted exporter uses only a translation for wheel centres; baked positions elsewhere.
        assert not any(k in node for k in ("matrix","rotation","scale","children"))
        t=np.asarray(node.get("translation",[0,0,0]),float);tn=np.array([t[0],-t[2],t[1]])
        lo=np.full(3,np.inf);hi=-lo;removed=0;group_letters=0
        print("Encoding",name,flush=True)
        for pi,prim in enumerate(doc["meshes"][node["mesh"]]["primitives"]):
            positions,normals,_,uv,ix=primitive_streams(doc,data,prim)
            if old_groups and doc["materials"][prim["material"]].get("name")=="SAV tyre lettering":
                if not name.startswith("wheel_"):raise ValueError("Lettering is not bound to a wheel")
                group_letters+=len(ix)//3
            ix,duplicates=addressable_faces(ix,len(positions))
            if duplicates:
                removed+=len(duplicates)
                zero_area_by_primitive.append({"group":name,"primitive":pi,"count":len(duplicates),
                                               "fitted_triangle_indices":list(duplicates)})
            if not len(ix):continue
            xyz=np.asarray(positions)+tn
            nn=np.asarray(normals)[:,[0,2,1]];nn[:,1]*=-1
            bound_xyz=xyz[np.unique(ix)] if duplicates else xyz
            lo=np.minimum(lo,bound_xyz.min(0));hi=np.maximum(hi,bound_xyz.max(0))
            # Preserve every addressable face; split into valid 16-bit batches.
            for start in range(0,len(ix),65535):
                batch=ix[start:start+65535];used=list(dict.fromkeys(batch));local={old:k for k,old in enumerate(used)}
                target_sections.append((xyz[used].tolist(),nn[used].tolist(),{k:[a[j] for j in used] for k,a in uv.items()},[local[j] for j in batch],idx,prim["material"]))
                counts[native_group]+=len(batch)//3
        this_count=counts[native_group]-previous_count
        if not this_count:raise ValueError("No addressable triangles left in "+name)
        existing=expected.get(native_group)
        if existing:
            existing["bounds"]=[np.minimum(existing["bounds"][0],lo).tolist(),np.maximum(existing["bounds"][1],hi).tolist()]
            existing["triangles"]=counts[native_group]
            existing["source_nodes"].append(name)
            if (name not in window_fallbacks and existing["source_node"] in window_fallbacks) or (name not in window_fallbacks and this_count>existing["primary_triangles"]):
                existing["primary_triangles"]=this_count;existing["source_node"]=name
        else:
            expected[native_group]={"bounds":[lo.tolist(),hi.tolist()],"triangles":this_count,"source_node":name,"source_nodes":[name],"primary_triangles":this_count}
        assert this_count+removed==manifest["groups"][name]+group_letters
        old_letter_count+=group_letters
    if old_groups:
        assert old_letter_count==manifest["tyre_letter_triangles"]
    removed=sum(r["count"] for r in zero_area_by_primitive)
    native_total=sum(counts.values())
    assert native_total+removed==manifest["export_triangles"]
    if removed:print(f"Excluded {removed} zero-area faces with repeated indices from native output only.",flush=True)
    prefix="sav_"+hashlib.sha256(source.read_bytes()).hexdigest()[:12]
    def encode_fragment(fragment,drawable,selected,name):
        level,lo,hi,bounds=drawable.level_data(selected)
        fragment.link(fragment.draw+80,level);fragment.v[fragment.draw+88:fragment.draw+112]=bytes(24);drawable.streaming_rows(bounds,1)
        center=tuple((a+b)/2 for a,b in zip(lo,hi))
        struct.pack_into("<4f",fragment.v,fragment.draw+32,*center,math.dist(center,hi))
        struct.pack_into("<3f",fragment.v,fragment.draw+48,*lo);struct.pack_into("<3f",fragment.v,fragment.draw+64,*hi)
        fragment.rename_vehicle("phoenix_hi",name+"_hi")
        zft=raw/(name+"_hi.zft");zft.write_bytes(fragment.finish());return zft
    # Build each logical prop from a fresh template and only its referenced
    # source material subset. Previously the full-car physical allocation
    # survived dictionary pruning and was copied wholesale into every ZDR.
    # Keep all referenced image bytes and UVs, rather than reducing resolution.
    reports=[];part_bindings={};props=out/"props";props.mkdir()
    if set(spin_config)-set(group_sections):
        raise ValueError("Rotating accessory geometry does not match its manifest.")
    for key,items in sorted(group_sections.items()):
        used=sorted(set(item[-1] for item in items));remap={old:i for i,old in enumerate(used)}
        subset={**appearance,"materials":[appearance["materials"][i] for i in used],
                "automotive":[deepcopy(rows[i]) for i in used]}
        fragment=ReferenceFragment(path)
        compiler=MaterialCompiler(fragment,ref["drawable"],raw/"textures",encoder)
        print("Encoding isolated native prop",key,"with",len(used),"materials",flush=True)
        slot=compiler.compile(subset,raw,set())
        writer=DrawableWriter(fragment,slot);writer.skeleton_count=len(bones)
        selected=[writer.encode_section((*item[:-1],remap[item[-1]])) for item in items]
        auxiliary=key in spin_config or key not in bones
        base=prefix+"_"+key if auxiliary else prefix
        zft=encode_fragment(fragment,writer,selected,prefix+"_"+key)
        sub=raw/(key+"-props")
        native(argparse.Namespace(source=zft,carrier=carrier,out=sub,name=base,compact_materials=True))
        one=json.loads((sub/"report.json").read_text(encoding="utf-8"))
        if len(one["parts"])!=1:raise ValueError("Isolated logical part yielded multiple props: "+key)
        part=one["parts"][0];part["native_group"]=key
        if auxiliary and part["bones"]!=["chassis"]:
            raise ValueError("Independent accessory/door is not a verified static chassis prop.")
        file=sub/(part["name"]+".zdr");dest=props/file.name
        if dest.exists():raise ValueError("Duplicate native prop filename")
        shutil.copy2(file,dest)
        part["resource_bytes"]=dest.stat().st_size
        part["used_source_materials"]=used
        part_bindings[key]=(slot,dict(compiler.material_bindings),used)
        reports.append(part)
        del fragment,writer,compiler,selected
    report={"source":str(source),"source_sha256":hashlib.sha256(source.read_bytes()).hexdigest(),
            "native_version":"RSC8 0x1f62 -> 0x1fb1","parts":reports,
            "packaging":"isolated per-prop material resources",
            "resource_bytes":sum(x["resource_bytes"] for x in reports)}
    (props/"report.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print("Verified isolated native payload bytes:",report["resource_bytes"],flush=True)
    assert sum(x["triangles"] for x in report["parts"])==native_total
    assert set(expected)=={x.get("native_group",x["bones"][0]) for x in report["parts"]}
    for x in report["parts"]:
        bone=x.get("native_group",x["bones"][0]);assert x["triangles"]==expected[bone]["triangles"]
        audit=x.get("material_audit")
        if not audit or not audit["shader_count"]:raise ValueError("Missing per-part material audit")
        slot,bindings_by_subset,used=part_bindings[bone]
        actual_used=set()
        for old,bindings in audit["source_texture_bindings"].items():
            source_index=int(old)-slot
            if source_index<0 or source_index>=len(used):raise ValueError("Borrowed donor shader assigned to imported geometry")
            actual_used.add(used[source_index])
            if bindings!=bindings_by_subset[source_index]:raise ValueError("Source material texture binding mismatch")
        if actual_used!=set(used):raise ValueError("Part material selection mismatch")
        v,p,hv,hp=read_resource(out/"props"/(x["name"]+".zdr"),0x1fb1)
        native_mesh=Drawable(v,p,hv,hp)
        rec=list(native_mesh.records())
        actual=[np.min([r["section"][2][0] for r in rec],0),np.max([r["section"][2][1] for r in rec],0)]
        assert np.max(np.abs(np.asarray(actual)-np.asarray(expected[bone]["bounds"])))<.0002,(bone,actual,expected[bone])
    (out/"native-fit-manifest.json").write_text(json.dumps({"fit":manifest,"encoding_template":"phoenix_hi","native_groups":expected,"window_motion_fallbacks":window_fallbacks,"native_triangles":native_total,"ignored_zero_area_faces":zero_area_by_primitive,"native_black_gloss_fallback_slots":sorted(gloss),"status":"offline props verified; runtime binding pending","coordinate_system":"GTA native X right, Y forward, Z up"},indent=2),encoding="utf-8")
    print("PASS exact fit and group triangle counts; all ZDRs structurally decoded; no game files changed.",flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("source",type=Path);parser.add_argument("out",type=Path)
    parser.add_argument("--runner",type=Path);a=parser.parse_args();convert(a.source.resolve(),a.out.resolve(),a.runner)
