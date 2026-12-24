"""Bake the exact reviewed fit into a portable, material-preserving GLB."""
from pathlib import Path
from collections import defaultdict
from copy import deepcopy
import numpy as np,json,re,hashlib,mimetypes,base64
from glb_geometry import read_geometry_source,local_asset
from group_export import write_glb,append_indices
from viewport import scene
from geometry_candidates import geometry_islands,smart_groups

def array(doc,raw,key):
    a=doc["accessors"][key];v=doc["bufferViews"][a["bufferView"]]
    if "sparse" in a:raise ValueError("Sparse attributes must be expanded before export.")
    dtype=np.dtype({5120:"i1",5121:"u1",5122:"<i2",5123:"<u2",5125:"<u4",5126:"<f4"}[a["componentType"]])
    num={"SCALAR":1,"VEC2":2,"VEC3":3,"VEC4":4}[a["type"]]
    return np.ndarray((a["count"],num),dtype,raw,v.get("byteOffset",0)+a.get("byteOffset",0),strides=(v.get("byteStride",num*dtype.itemsize),dtype.itemsize))

def append_view(doc,blob,data,target=None):
    blob.extend(b"\0"*((-len(blob))%4));start=len(blob);blob.extend(data)
    v={"buffer":0,"byteOffset":start,"byteLength":len(data)}
    if target:v["target"]=target
    doc["bufferViews"].append(v);return len(doc["bufferViews"])-1

def attr(doc,blob,a,shape,component=5126,normalized=False):
    a=np.ascontiguousarray(a);view=append_view(doc,blob,a.tobytes(),34962)
    rec={"bufferView":view,"componentType":component,"count":len(a),"type":shape}
    if normalized:rec["normalized"]=True
    if shape=="VEC3" and component==5126:rec.update(min=a.min(0).tolist(),max=a.max(0).tolist())
    doc["accessors"].append(rec);return len(doc["accessors"])-1

def normalize(a):
    return a/np.maximum(np.linalg.norm(a,axis=1,keepdims=True),1e-12)

def prepare(fit,out):
    exterior=bool(getattr(fit,"exterior_only",False))
    if hasattr(fit,"donor_compatible") and not fit.donor_compatible(fit.donor.currentData()):raise ValueError(f"Approved doors require a donor with {fit.required_door_count()} native door anchors. Select a compatible donor or keep the extra doors fixed in Review.")
    if not fit.source_confirmed:raise ValueError("Confirm wheel alignment before exporting." if exterior else "Confirm imported steering rim before exporting the fitted car.")
    if exterior and fit.source_wheels is None:raise ValueError("Exterior-only alignment requires four measured wheels.")
    original,raw=read_geometry_source(fit.source);doc=deepcopy(original);blob=bytearray(raw)
    from paint_choice import apply as apply_paint
    paint=fit.paint_record()
    apply_paint(doc,paint)
    from paint_gradient import MATERIAL_KEY,DOCUMENT_KEY,fitted_axis,native_gradient_safe,texture as gradient_texture,uv as gradient_uv
    gradient_mats={}
    for i,mat in enumerate(doc.get("materials",())):
        extras=mat.get("extras")
        if isinstance(extras,dict) and extras.get(MATERIAL_KEY):
            gradient_mats[i]=deepcopy(mat)
            doc["materials"][i]=deepcopy(original["materials"][i])
    gradient_axis=fitted_axis(fit) if gradient_mats else None
    ramps={};gradient_slots={}
    def gradient_slot(slot,channel):
        m=gradient_mats[slot];stops=m["extras"][MATERIAL_KEY]
        ramp=tuple((s["position"],s["colour"]) for s in stops)
        if ramp not in ramps:
            samplers=doc.setdefault("samplers",[]);images=doc.setdefault("images",[]);textures=doc.setdefault("textures",[])
            sampler={"magFilter":9729,"minFilter":9729,"wrapS":33071,"wrapT":33071}
            if sampler not in samplers:samplers.append(sampler)
            images.append({"bufferView":append_view(doc,blob,gradient_texture(stops)),"mimeType":"image/png","name":"SAV vehicle gradient"})
            ramps[ramp]=len(textures);textures.append({"source":len(images)-1,"sampler":samplers.index(sampler)})
        key=(slot,channel)
        if key not in gradient_slots:
            out=deepcopy(m);p=out["pbrMetallicRoughness"]
            p["baseColorTexture"]={"index":ramps[ramp],"texCoord":channel}
            gradient_slots[key]=len(doc["materials"]);doc["materials"].append(out)
        return gradient_slots[key]
    doc["buffers"][0].pop("uri",None)
    for image in doc.get("images",[]):
        uri=image.pop("uri",None)
        if uri is not None:
            if uri.startswith("data:"):
                head,data=uri.split(",",1)
                if ";base64" not in head:raise ValueError("Unsupported image data URI.")
                mime=head[5:].split(";")[0];data=base64.b64decode(data,validate=True)
            else:
                path=local_asset(fit.source.parent,uri);mime=mimetypes.guess_type(str(path))[0];data=path.read_bytes()
            if not mime or not mime.startswith("image/"):raise ValueError("Unrecognized linked image.")
            image.update(bufferView=append_view(doc,blob,data),mimeType=mime)
    keys=[];original_parts,_=scene(original,raw,{},0,keys=keys)
    if len(keys)!=len(fit.source_parts):raise ValueError("Source primitive count changed. Reload the model.")
    from geometry_candidates import manual_door_groups
    islands=geometry_islands(original,raw)
    groups=manual_door_groups(original,raw,smart_groups(original,islands,fit.studio.door_count.currentText(),raw),getattr(fit.studio,"manual_doors",{}),fit.studio.face_overrides)
    group_owner=np.full(sum(len(p[-1])//3 for p in fit.source_parts),-1,np.int32)
    for i,g in enumerate(groups):
        if g["role"]!="wheel" and not (exterior and g["role"]=="steering") and fit.studio.decisions.get(g["name"]) is True:group_owner[g["faces"]]=i
    for i,g in enumerate(groups):
        if g["role"]=="sliding-window candidate" and fit.studio.decisions.get(g["name"]) is True:group_owner[g["faces"]]=i
    group_by_name={g["name"]:i for i,g in enumerate(groups) if not (exterior and g["role"]=="steering")}
    for face,name in fit.studio.face_overrides.items():
        face=int(face)
        if 0<=face<len(group_owner):group_owner[face]=group_by_name[name] if name in group_by_name and fit.studio.decisions.get(name) is True else -1
    for i,g in enumerate(groups):
        if g["role"]=="sliding-window candidate" and fit.studio.decisions.get(g["name"]) is True:
            faces=np.asarray(g["faces"],dtype=np.int64);mask=group_owner[faces]>=0;group_owner[faces[mask]]=i
    pieces=defaultdict(list);totals=defaultdict(int)
    doc["nodes"]=[];doc["meshes"]=[];doc["scenes"]=[{"nodes":[]}];doc["scene"]=0
    for k in ("skins","animations","cameras"):doc.pop(k,None)
    rotation=np.array([-1.,1.,-1.]) if fit.import_yaw==180 else np.ones(3)
    offset=fit.get_values(fit.offset);scale=fit.scale.value()
    wheel_scales=fit.wheel_scales()
    widths=np.array([fit.front_width.value()]*2+[fit.rear_width.value()]*2)/100
    from wheel_floor_lock import heights as floor_heights
    heights=floor_heights(fit)
    tracks=np.array([-fit.front_track.value(),fit.front_track.value(),-fit.rear_track.value(),fit.rear_track.value()])/1000
    longitudinal=fit.wheel_longitudinal_offsets()
    names=["wheel_lf","wheel_rf","wheel_lr","wheel_rr"]
    hubs=None if fit.source_wheels is None else fit.source_wheels*scale+offset+np.c_[tracks,heights,longitudinal]
    from addon_commit import validated_for_fit,validated_panels,validated_steering,append_fitted_parts,portable_records
    replacements,concealed=validated_for_fit(fit)
    steering_addons,steering_hidden,steering_proof=validated_steering(fit,groups)
    if np.any(concealed[steering_hidden]):raise ValueError("Steering and wheel replacement overlap.")
    concealed[steering_hidden]=True
    from review_geometry_edits import deletion_mask
    concealed|=deletion_mask(fit.studio.face_overrides,len(group_owner))
    if replacements and hubs is None:raise ValueError("Committed wheel swaps require measured wheel hubs.")
    wall_mats={}
    from paint_choice import rim_material_candidate,rim_finish_material,RIM_FINISHES,wheel_rubber_masks,rubber_finish_material,sidewall_tint_material
    rim_finish=getattr(fit,"rim_finish","Original")
    rubber_masks=wheel_rubber_masks(original,fit.source_parts,fit.wheel_face_masks,islands)
    rubber_mats={}
    def rubber_slot(slot):
        if slot not in rubber_mats:
            rubber_mats[slot]=len(doc["materials"])
            doc["materials"].append(rubber_finish_material(original["materials"][slot]))
        return rubber_mats[slot]
    rim_mats={}
    def rim_slot(slot):
        if slot<0 or rim_finish not in RIM_FINISHES or rim_finish=="Original":return slot
        source=original["materials"][slot]
        if not rim_material_candidate(source):return slot
        if slot not in rim_mats:
            rim_mats[slot]=len(doc["materials"]);doc["materials"].append(rim_finish_material(source,rim_finish))
        return rim_mats[slot]
    def wall_material(slot):
        if slot not in wall_mats:
            m=sidewall_tint_material(original["materials"][slot] if slot>=0 else {},fit.sidewall_rgb())
            wall_mats[slot]=len(doc["materials"]);doc["materials"].append(m)
        return wall_mats[slot]
    from light_fit import validate as validate_lights,material as light_material
    light_regions=validate_lights(getattr(fit.studio,"light_regions",[]),len(group_owner))
    light_owner=np.full(len(group_owner),-1,np.int32)
    for i,r in enumerate(light_regions):light_owner[r["faces"]]=i
    light_slots={};off_slots={};light_count=0
    from paint_decals import project as picture_project,add_material as picture_material,eligible as picture_eligible,normalize as normalize_pictures,MAX_TRIANGLES as MAX_PICTURE_TRIANGLES
    picture_rows=normalize_pictures(paint.get("decals",[]));picture_slots={};picture_count=0
    if any(row["centre"] is None for row in picture_rows):raise ValueError("Place or remove all imported pictures before export.")
    def surface_material(mode):
        if mode not in light_slots:
            light_slots[mode]=len(doc["materials"]);doc["materials"].append(light_material(mode))
            if "KHR_materials_emissive_strength" not in doc.setdefault("extensionsUsed",[]):doc["extensionsUsed"].append("KHR_materials_emissive_strength")
        return light_slots[mode]
    def off_material(slot,role):
        if slot<0:return slot
        from light_fit import unlit_material
        key=(slot,role)
        if key not in off_slots:
            off_slots[key]=len(doc["materials"]);doc["materials"].append(unlit_material(doc["materials"][slot],role))
        return off_slots[key]
    total=0
    from wheel_camber import tilt, matrix as camber_matrix, degrees_for_fit, spin_axis
    wheel_low=np.full(4,np.inf);wheel_high=np.full(4,-np.inf)
    def wheel_transform(v,n,corner,measure_radius=True):
        center=fit.source_wheels[corner]*scale+offset
        factor=np.array([wheel_scales[corner]*widths[corner],wheel_scales[corner],wheel_scales[corner]])
        v=center+(v*scale+offset-center)*factor
        if measure_radius:
            wheel_low[corner]=min(wheel_low[corner],float(v[:,1].min()));wheel_high[corner]=max(wheel_high[corner],float(v[:,1].max()))
        v,n=tilt(fit,corner,v,normalize(n/factor),center)
        v+=np.array([tracks[corner],heights[corner],longitudinal[corner]])
        return v,normalize(n),factor
    for (mesh,mat,v,n,ix),key,(_,matrix),owner,wall,rubber in zip(fit.source_parts,keys,original_parts.source,fit.wheel_face_masks,fit.sidewall_masks,rubber_masks):
        node,pi=key;orig=original["meshes"][original["nodes"][node]["mesh"]]["primitives"][pi]
        if orig.get("targets") or orig.get("extensions"):raise ValueError("Source uses morph targets or compressed geometry; convert to static triangles before export.")
        face=ix.reshape(-1,3);review=group_owner[total:total+len(face)];lamp=light_owner[total:total+len(face)];hidden=concealed[total:total+len(face)];total+=len(face)
        # Split by exact per-face owner and optional sidewall color.
        lab=np.where(owner>=0,owner.astype(np.int32)+100000,review)
        tint=wall&rubber&(owner>=0)&(fit.sidewall_colour.currentText()!="Original")
        if np.any((owner>=0)&(lamp>=0)&~hidden):raise ValueError("Fit Lights includes wheel geometry. Remove that selection in Review.")
        for code,coloured,region_id,tyre in np.unique(np.c_[lab,tint,lamp,rubber],axis=0):
            selected=face[(lab==code)&(tint==coloured)&(lamp==region_id)&(rubber==tyre)&~hidden]
            if not len(selected):continue
            used,remap=np.unique(selected.ravel(),return_inverse=True)
            corner=int(code)-100000
            if corner>=0:
                name=names[corner];positions,normals,factor=wheel_transform(v[used],n[used],corner);positions-=hubs[corner]
            else:
                name="body" if code<0 else "reviewed_"+str(int(code))+"_"+re.sub(r"[^a-z0-9]+","_",groups[int(code)]["name"].lower()).strip("_")
                positions=v[used]*scale+offset;normals=normalize(n[used]);factor=np.ones(3)
            attrs={"POSITION":attr(doc,blob,positions.astype("<f4"),"VEC3"),"NORMAL":attr(doc,blob,normals.astype("<f4"),"VEC3")}
            for semantic,idx in orig["attributes"].items():
                if semantic in ("POSITION","NORMAL") or semantic.startswith(("JOINTS_","WEIGHTS_")):continue
                old=original["accessors"][idx];data=array(original,raw,idx)[used].copy()
                if semantic=="TANGENT":
                    tang=normalize((data[:,:3]@matrix.T)*rotation*factor)
                    if corner>=0:tang=tang@camber_matrix(fit,corner).T
                    data[:,:3]=tang;data[:,3]*=np.sign(np.linalg.det(matrix))
                attrs[semantic]=attr(doc,blob,data,old["type"],old["componentType"],old.get("normalized",False))
            if coloured and mat>=0:slot=wall_material(mat)
            elif corner>=0 and mat>=0 and tyre:slot=rubber_slot(mat)
            else:slot=rim_slot(mat) if corner>=0 else mat
            if corner<0 and mat in gradient_mats:
                uv_channels={int(k[9:]) for k in attrs if k.startswith("TEXCOORD_")}
                channel=next(i for i in range(len(uv_channels)+1) if i not in uv_channels)
                from paint_gradient import native_diffuse_gradient_material
                if native_diffuse_gradient_material(gradient_mats[mat]) and not any(k.startswith("COLOR_") for k in attrs):
                    # UV0 has no remaining sampler dependencies; retain its original
                    # accessor on a spare channel and bake the gradient onto UV0.
                    if "TEXCOORD_0" in attrs:attrs["TEXCOORD_"+str(channel)]=attrs["TEXCOORD_0"]
                    channel=0
                attrs["TEXCOORD_"+str(channel)]=attr(doc,blob,gradient_uv(positions,gradient_axis),"VEC2")
                slot=gradient_slot(mat,channel)
            prim={"attributes":attrs,"indices":append_indices(doc,blob,remap.astype("u4")),"mode":4}
            if region_id>=0:slot=off_material(slot,light_regions[int(region_id)]["role"])
            if slot>=0:prim["material"]=slot
            pieces[name].append(prim);totals[name]+=len(selected)
            if corner<0 and region_id<0 and picture_eligible(original["materials"][mat] if mat>=0 else {}):
                for di,row in enumerate(picture_rows):
                    projected=picture_project(row,v,n,selected,scale,rotation)
                    if projected is None:continue
                    pv,pn,pu,pi=projected
                    if di not in picture_slots:picture_slots[di]=picture_material(doc,blob,row)
                    pa={"POSITION":attr(doc,blob,(pv*scale+offset).astype("<f4"),"VEC3"),"NORMAL":attr(doc,blob,pn.astype("<f4"),"VEC3"),"TEXCOORD_0":attr(doc,blob,pu.astype("<f4"),"VEC2")}
                    pieces[name].append({"attributes":pa,"indices":append_indices(doc,blob,pi.ravel()),"material":picture_slots[di],"mode":4});totals[name]+=len(pi);picture_count+=len(pi)
                    if picture_count>MAX_PICTURE_TRIANGLES:raise ValueError('Picture projection is too complex. Use fewer or smaller pictures.')
            if region_id>=0:
                r=light_regions[int(region_id)]
                parent="fixed"
                if code>=0 and corner<0:
                    role=groups[int(code)]["role"]
                    if role in ("bonnet","hood"):parent="bonnet"
                    elif role in ("boot","hatch","trunk"):parent="boot"
                    elif role in ("door","steering"):raise ValueError("Fit Lights must not include a door or steering surface.")
                modes=(r["role"],)
                shifted=positions+normals*.0015+np.asarray(r["offset"])*rotation*scale
                light_attrs={"POSITION":attr(doc,blob,shifted.astype("<f4"),"VEC3"),"NORMAL":attr(doc,blob,normals.astype("<f4"),"VEC3"),"TEXCOORD_0":attr(doc,blob,np.zeros((len(used),2),dtype="<f4"),"VEC2")}
                light_indices=append_indices(doc,blob,remap.astype("u4"))
                for mode in modes:
                    light_name="light_"+mode+"_"+parent
                    pieces[light_name].append({"attributes":light_attrs,"indices":light_indices,"material":surface_material(mode),"mode":4})
                    totals[light_name]+=len(selected);light_count+=len(selected)
    if total!=len(group_owner):raise ValueError("Source face accounting mismatch.")
    if len(picture_slots)!=len(picture_rows):raise ValueError("One or more pictures no longer project onto printable car geometry. Move or remove them before export.")
    panels=validated_panels(fit,groups)
    addons=replacements+panels+steering_addons
    spin_rows={}
    addon_count=append_fitted_parts(fit,doc,blob,pieces,totals,addons,rotation,hubs,wheel_transform,spin_rows=spin_rows) if addons else 0
    for node,spin in spin_rows.items():
        if not totals.get(node) or not totals.get(spin["parent_node"]):
            raise ValueError("A rotating attachment must have geometry and a confirmed fitted parent.")
    replaced_tires={corner for record,corner,_ in replacements if record["category"] in ("wheel","tire")}
    # An accepted panel with lost/empty ownership must not silently disappear.
    for index,g in enumerate(groups):
        if g.get("role") not in ("door","steering","bonnet","boot","hatch","sliding-window candidate"):continue
        if exterior and g["role"]=="steering":continue
        if fit.studio.decisions.get(g["name"]) is True:
            key="reviewed_"+str(index)+"_"+re.sub(r"[^a-z0-9]+","_",g["name"].lower()).strip("_")
            if not totals.get(key):raise ValueError("Approved moving part has no native export geometry: "+g["name"])
    if not all(totals.get(name) for name in names):raise ValueError("One or more of the four reviewed wheels has no native export geometry.")
    letters=fit.letter_meshes();letter_count=0
    if letters:
        slot=len(doc["materials"])
        c=fit.tyre_text_color
        doc["materials"].append({"name":"SAV tyre lettering","pbrMetallicRoughness":{"baseColorFactor":[c.redF(),c.greenF(),c.blueF(),1.],"metallicFactor":0.,"roughnessFactor":.85},"doubleSided":True})
        for corner,v,n,ix,_ in letters:
            if corner in replaced_tires:continue
            used,remap=np.unique(ix,return_inverse=True)
            positions,normals,_=wheel_transform(v[used],n[used],corner);positions-=hubs[corner]
            attrs={"POSITION":attr(doc,blob,positions.astype("<f4"),"VEC3"),"NORMAL":attr(doc,blob,normals.astype("<f4"),"VEC3"),"TEXCOORD_0":attr(doc,blob,np.zeros((len(used),2),dtype="<f4"),"VEC2")}
            pieces[names[corner]].append({"attributes":attrs,"indices":append_indices(doc,blob,remap.astype("u4")),"material":slot,"mode":4})
            added=len(ix)//3;letter_count+=added;totals[names[corner]]+=added
    # Preflight missing groups before saving the fitted GLB or starting native conversion.
    from finished_catalog import validate_required_groups
    validate_required_groups(dict(totals))
    for name,prims in pieces.items():
        node={"name":name,"mesh":len(doc["meshes"])}
        if name in names:node["translation"]=hubs[names.index(name)].tolist()
        doc["meshes"].append({"name":name,"primitives":prims});doc["scenes"][0]["nodes"].append(len(doc["nodes"]));doc["nodes"].append(node)
    if gradient_slots:
        extras=doc.get("extras");extras=dict(extras) if isinstance(extras,dict) else {}
        extras[DOCUMENT_KEY]={"axis":"vehicle_front_to_rear","front_z":gradient_axis[0],"rear_z":gradient_axis[1]}
        doc["extras"]=extras
        extras[DOCUMENT_KEY]["native_install_supported"]=native_gradient_safe(doc)
    out.mkdir(parents=True,exist_ok=False);target=out/"fitted.glb";write_glb(target,doc,blob)
    test,buf=read_geometry_source(target)
    testparts,_=scene(test,buf,{},0)
    actual=sum(len(p[-1])//3 for p in testparts)
    if actual!=total-int(concealed.sum())+addon_count+letter_count+light_count+picture_count:raise ValueError("Exported triangle tally is wrong.")
    manifest={"alignment_mode":"exterior" if exterior else "full","source":str(fit.source),"source_sha256":hashlib.sha256(fit.source.read_bytes()).hexdigest(),"donor":fit.donor.currentData()["id"],"yaw_degrees":fit.import_yaw,"scale":scale,"offset":offset.tolist(),"steering":None if exterior else fit.get_values(fit.steer).tolist(),"donor_steering":None if exterior else fit.get_values(fit.donor_steer).tolist(),"wheel_floor_alignment":fit.get_values(fit.steer).tolist() if exterior else None,"wheel_hubs":None if hubs is None else hubs.tolist(),"source_triangles":total,"addon_removed_triangles":int(concealed.sum()),"addon_added_triangles":addon_count,"addon_placements":portable_records(getattr(fit.studio,"_addon_placements",[])),"addon_steering":steering_proof,"tyre_letter_triangles":letter_count,"light_triangles":light_count,"picture_triangles":picture_count,"light_regions":light_regions,"runtime_options":{"fg_continuous_wheels":bool(getattr(fit.studio,"fg_wheels",None) and fit.studio.fg_wheels.isChecked()),"steering_reverse":bool(getattr(fit,"steering_reverse",None) and fit.steering_reverse.isChecked())},"paint":paint,"native_gradient_supported":native_gradient_safe(test) if gradient_slots else None,"export_triangles":actual,"groups":dict(totals),"review":fit.studio.decisions,"motions":fit.studio.motions,"reviewed_geometry":[{k:(v.tolist() if isinstance(v,np.ndarray) else v) for k,v in g.items() if k in ("name","role","lo","hi","shell_lo","shell_hi","steering_axis","steering_reference","steering_rotation_pivot")} for g in groups],"status":"fitted GLB, offline verified; native mod packaging pending"}
    if spin_rows:manifest["spin_attachments"]=spin_rows
    camber=degrees_for_fit(fit)
    if any(camber) or any(r["category"]=="custom" and isinstance(slot,int) for r,slot,_ in addons):
        radii=(wheel_high-wheel_low)/2
        if not np.isfinite(radii).all() or np.any(radii<.1) or np.any(radii>2.5):raise ValueError("Cambered wheels require four valid pre-tilt rolling radii.")
        manifest["wheel_camber_degrees"]={"front":camber[0],"rear":camber[1]}
        manifest["wheel_spin_axes"]=[spin_axis(fit,i).tolist() for i in range(4)]
        manifest["wheel_spin_radii"]=radii.tolist()
    (out/"fit-manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
    return target,manifest
