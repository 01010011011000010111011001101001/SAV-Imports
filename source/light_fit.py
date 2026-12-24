"""Reviewable, source-face lamp surface fitting. No projected lights."""
from copy import deepcopy
import re
import numpy as np
from door_motion import preview_front_sign
HEAD=re.compile(r"head.?light|head.?lamp|front.?light|low.?beam|high.?beam|HLBULB|\bHL[0-9]+\b",re.I)
REAR=re.compile(r"tail.?light|rear.?light|brake.?light|stop.?lamp|tail.?lamp|\bTL[0-9]*\b",re.I)
DENY=re.compile(r"wheel|tyre|tire|steering|airbag|dashboard|instrument|seat|belt|brake.?disc|caliper|badge|logo|license|reflector|interior|windscreen|windscreen",re.I)
GENERIC=re.compile(r"light|lamp|glass|lens|led|optic",re.I)
SOURCE=re.compile(r"bulb|filament|diode|emitter|\bled\b|led[_ -]?strip|projector|position.?lit|light.?source",re.I)
COVER=re.compile(r"cover|lens|glass|window|transparent|windscreen",re.I)
BODY=re.compile(r"body|carpaint|carbon|frame|grille|bumper|spoiler|interior|cockpit|trim|decals",re.I)
NON_LAMP=re.compile(r"suspension|drivetrain|caliper|brake.?disc|wheel|tyre|tire|seat|steering|airbag|gauges|dashboard|radio",re.I)

def lamp_cover(label,material):
    name=material.get("name","");pbr=material.get("pbrMetallicRoughness",{})
    source=bool(SOURCE.search(name)) and not COVER.search(name)
    transparent=material.get("alphaMode")=="BLEND" or pbr.get("baseColorFactor",[1,1,1,1])[3]<.97 or material.get("extensions",{}).get("KHR_materials_transmission",{}).get("transmissionFactor",0)>.05
    # An explicit opaque emitter material wins over an enclosing parent name.
    if source and not transparent:return False
    return bool(COVER.search(label)) or (transparent and not SOURCE.search(label))

def compact_red_emitters(label,material,verts,faces,span):
    """Transparent red LEDs are not glazing: accept small, genuinely 3D islands
    of an explicitly named rear lamp, never a broad flat lens."""
    pbr=material.get("pbrMetallicRoughness",{});rgb=pbr.get("baseColorFactor",[1,1,1,1])
    mask=np.zeros(len(faces),bool)
    if not REAR.search(label) or COVER.search(label) or rgb[0]<.25 or rgb[0]<1.6*max(rgb[1],rgb[2]):return mask
    if not len(faces):return mask
    tri=verts[faces];centers=tri.mean(1);maxsize=float(max(span))*.035
    bulbs=[]
    for island in components(faces):
        ids=np.asarray(island,dtype=int)
        if len(ids)<6:continue
        pts=tri[ids].reshape(-1,3);extent=np.ptp(pts,axis=0);largest=max(extent)
        if 0.0005<largest<=maxsize and min(extent)>.12*largest:
            mask[ids]=True;bulbs.append((pts.min(0),pts.max(0)))
    # UV seams can split a bulb into flat fragments. Recover only within its
    # measured 3D bounding box, rather than blanket-exempting the material.
    for lo,hi in bulbs:
        margin=max(np.max(hi-lo)*.08,.0001)
        mask|=np.all((centers>=lo-margin)&(centers<=hi+margin),axis=1)
    return mask


def cover_face_masks(doc,parts,keys,groups):
    points=[v[ix] for _,_,v,n,ix in parts if len(ix)]
    lo=np.min([v.min(0) for v in points],0);hi=np.max([v.max(0) for v in points],0);span=np.maximum(hi-lo,1e-6);center=(lo+hi)/2
    masks=[];centres=[]
    for (_,mat,v,n,ix),key in zip(parts,keys):
        faces=ix.reshape(-1,3);label,material=material_label(doc,key,mat)
        mask=np.zeros(len(faces),bool)
        if lamp_cover(label,material) and not DENY.search(label) and len(faces):
            tri=v[faces];c=tri.mean(1);y=(c[:,1]-lo[1])/span[1]
            mask=(abs(c[:,2]-center[2])>span[2]*.24)&(y>.20)&(y<.91)
            mask &= ~compact_red_emitters(label,material,v,faces,span)
            ids=np.flatnonzero(mask)
            for island in components(faces[ids]):
                if not len(island):continue
                pts=tri[ids[island]].reshape(-1,3);a,b=pts.min(0),pts.max(0);extent=(b-a)/span
                if extent[0]<.95 and extent[1]<.48 and extent[2]<.18:centres.append(((a+b)/2).tolist())
        masks.append(mask)
    return masks,np.asarray(centres,float).reshape(-1,3),lo,hi


def material_label(doc,key,mat):
    node,prim=key;nodes=doc["nodes"];parts=[nodes[node].get("name",""),doc["meshes"][nodes[node]["mesh"]].get("name","")]
    parents={child:i for i,n in enumerate(nodes) for child in n.get("children",[])}
    p=node
    for _ in range(5):
        if p not in parents:break
        p=parents[p];parts.append(nodes[p].get("name",""))
    material=doc.get("materials",[])[mat] if 0<=mat<len(doc.get("materials",[])) else {}
    return " ".join(parts+[material.get("name","")]),material

def components(faces):
    """Connected triangles, exact source vertices; avoid crossing unrelated materials."""
    parent=list(range(len(faces)));seen={}
    def root(i):
        while parent[i]!=i:parent[i]=parent[parent[i]];i=parent[i]
        return i
    for i,row in enumerate(faces):
        for v in row:
            v=int(v)
            if v in seen:
                a,b=root(i),root(seen[v])
                if a!=b:parent[a]=b
            else:seen[v]=i
    groups={}
    for i in range(len(faces)):groups.setdefault(root(i),[]).append(i)
    return list(groups.values())

def suggest(doc,parts,keys,groups):
    covers,cover_centres,lo,hi=cover_face_masks(doc,parts,keys,groups)
    span=np.maximum(hi-lo,1e-6);center=(lo+hi)/2
    front=preview_front_sign(groups)
    # Real models can face either model-space direction. Actual labelled lamps
    # beat ambiguous wheel naming: use a clear cluster of head/rear lamp votes.
    votes=[]
    for (_,mat,v,n,ix),key in zip(parts,keys):
        label,material=material_label(doc,key,mat)
        head=bool(HEAD.search(label));rear=bool(REAR.search(label))
        if head==rear or not len(ix):continue
        z=float(v[ix,2].mean())-center[2]
        if abs(z)>.22*span[2]:votes.append((1 if z>0 else -1)*(1 if head else -1))
    if votes and abs(sum(votes))>=max(1,len(votes)*.6):front=1 if sum(votes)>0 else -1
    result=[];base=0
    for (_,mat,v,n,ix),key in zip(parts,keys):
        faces=ix.reshape(-1,3);label,material=material_label(doc,key,mat)
        pbr=material.get("pbrMetallicRoughness",{});rgb=np.asarray(pbr.get("baseColorFactor",[1,1,1,1])[:3]);emission=np.asarray(material.get("emissiveFactor",[0,0,0]))
        red=rgb[0]>max(rgb[1],rgb[2])*1.5 and rgb[0]>.10 or emission[0]>max(emission[1],emission[2])*1.5 and emission[0]>.10
        emissive=bool(material.get("emissiveTexture")) or np.any(emission>.015)
        explicit_head=bool(HEAD.search(label));explicit_rear=bool(REAR.search(label));generic=bool(GENERIC.search(label));source_hint=bool(SOURCE.search(label))
        compact=compact_red_emitters(label,material,v,faces,span)
        if compact.any():
            c=v[faces].mean(1)
            for side in (-1,1):
                sel=np.flatnonzero(compact & ((c[:,0]-center[0])*side>=0))
                if len(sel):
                    result.append((20.,{"role":"rear","faces":(sel+base).tolist(),"offset":[0.,0.,0.],"name":"Rear LED bulbs","_center":c[sel].mean(0).tolist(),"_mat":int(mat)}))
            base+=len(faces);continue
        cover=lamp_cover(label,material);fallback=bool(len(cover_centres) and len(faces)<=9000 and not BODY.search(label))
        eligible=not cover and not NON_LAMP.search(material.get("name","")) and (not DENY.search(label) or source_hint) and (source_hint or explicit_head or explicit_rear or generic or emissive or fallback)
        if eligible and len(faces):
            tri=v[faces];c=tri.mean(1);z=front*(c[:,2]-center[2]);y=(c[:,1]-lo[1])/span[1]
            for role,direction,named in (("head",1,explicit_head),("rear",-1,explicit_rear)):
                if role=="head" and (explicit_rear or red and not explicit_head):continue
                if role=="rear" and explicit_head:continue
                cut=(z*direction>span[2]*(.24 if named else .30))&(y>.20)&(y<.91)
                ids=np.flatnonzero(cut)
                if not len(ids):continue
                for island in components(faces[ids]):
                    selection=ids[np.asarray(island,dtype=int)];pts=tri[selection].reshape(-1,3);a,b=pts.min(0),pts.max(0);ext=(b-a)/span
                    if ext[0]>(.98 if named or red else .63) or ext[1]>.44 or ext[2]>.26:continue
                    # Small separate surfaces are supported; exclude specks.
                    area=float(np.linalg.norm(np.cross(tri[selection,1]-tri[selection,0],tri[selection,2]-tri[selection,0]),axis=1).sum()/2)
                    if len(selection)<3 or area<.000015:continue
                    middle=(a+b)/2;behind=False
                    if len(cover_centres):
                        diff=(cover_centres-middle)/span;depth=diff[:,2]*front*direction
                        behind=bool(np.any((depth>.001)&(depth<.18)&(abs(diff[:,0])<.15)&(abs(diff[:,1])<.13)))
                    if not source_hint and not emissive and not behind:continue
                    if not source_hint and not emissive and (ext[0]>.26 or ext[1]>.22 or ext[2]>.18):continue
                    certain_source=bool(SOURCE.search(material.get("name",""))) or (source_hint and not re.search(r"chrome|reflector|metal|housing|base",material.get("name",""),re.I))
                    name=("Front " if role=="head" else "Rear ")+("bulb / LED source" if certain_source else "emissive source" if emissive else "possible inner lamp source")
                    score=(12 if certain_source else 8 if emissive else 3)+min(2.,area*12)
                    result.append((score,{"role":role,"faces":(selection+base).tolist(),"offset":[0.,0.,0.],"name":name,"_center":middle.tolist(),"_mat":int(mat)}))
        base+=len(faces)
    # Retain distinguishable pieces; sort by confidence rather than selecting
    # automatically when the user hasn't confirmed. Each region remains editable.
    result.sort(key=lambda x:-x[0])
    selected=[]
    for role in ("head","rear"):
        merged=[]
        for score,r in (x for x in result if x[1]["role"]==role):
            near=next((q for q in merged if q["_mat"]==r["_mat"] and np.linalg.norm(np.asarray(q["_center"])-r["_center"])<span[2]*.035),None)
            if near is not None:near["faces"].extend(r["faces"])
            else:merged.append(r)
        selected.extend({k:v for k,v in r.items() if not k.startswith("_")} for r in merged[:24])
    return [{**r,"role":"brake" if r["role"]=="rear" else r["role"]} for r in selected]


def validate(regions,count):
    used=set();out=[]
    for row in regions or ():
        role="brake" if row.get("role")=="rear" else row.get("role")
        if role not in ("head","tail","brake"):raise ValueError("Invalid lamp role")
        ids=sorted({int(i) for i in row.get("faces",[])})
        if not ids:continue
        if ids[0]<0 or ids[-1]>=count or used.intersection(ids):raise ValueError("Lamp face selection is invalid or overlaps")
        offset=np.asarray(row.get("offset",[0.,0.,0.]),float)
        if offset.shape!=(3,) or not np.isfinite(offset).all() or np.max(abs(offset))>.25:raise ValueError("Lamp offset exceeds the adjustment range")
        used.update(ids);out.append(dict(role=role,faces=ids,offset=offset.tolist(),name=str(row.get("name","Manual lamp"))[:100]))
    return out

def material(mode):
    rgb,strength={"head":([.85,.94,1.],3.),"tail":([.25,.004,.002],.35),"brake":([1.,.035,.015],5.)}[mode]
    return {"name":"SAV "+{"head":"headlamp","tail":"tail light","brake":"brake light"}[mode]+" surface","pbrMetallicRoughness":{"baseColorFactor":[*rgb,1.],"metallicFactor":0.,"roughnessFactor":.30},"emissiveFactor":rgb,"extensions":{"KHR_materials_emissive_strength":{"emissiveStrength":strength}},"doubleSided":True}

def unlit_material(material,role):
    """Only approved emitter faces get a dark unpowered optic. Never alter
    an outer lens or another object sharing the original material slot."""
    m=deepcopy(material)
    m["name"]="SAV unlit "+role+" "+m.get("name","bulb")
    m.pop("emissiveTexture",None);m.pop("emissiveFactor",None)
    ext=m.get("extensions",{})
    for k in ("KHR_materials_emissive_strength","KHR_materials_clearcoat","KHR_materials_transmission","KHR_materials_specular"):ext.pop(k,None)
    if not ext:m.pop("extensions",None)
    p=m.setdefault("pbrMetallicRoughness",{})
    c=p.get("baseColorFactor",[1,1,1,1]);strength=.32 if role=="head" else .13
    p["baseColorFactor"]=[min(1.,max(0.,float(v)*strength)) for v in c[:3]]+[1.]
    p["roughnessFactor"]=max(.52,p.get("roughnessFactor",.5));p["metallicFactor"]=min(.2,p.get("metallicFactor",0.))
    p.pop("metallicRoughnessTexture",None)
    m.pop("alphaMode",None);m.pop("alphaCutoff",None)
    return m


def light_mode(role,state):
    if role=="head" and state in ("All lights","Headlights"):return "head"
    if role in ("rear","brake") and state in ("All lights","Brake lights"):return "brake"
    if role=="tail" and state in ("All lights","Tail lights"):return "tail"
    return None

class SurfaceDialogMixin:
    """Marker for the Review workflow; implementation is created lazily below."""

def choice_buttons(parent,layout,rows,initial):
    """Visible exclusive choices; retain a hidden state model for signal compatibility."""
    from PySide6.QtWidgets import QComboBox,QPushButton,QHBoxLayout,QButtonGroup
    model=QComboBox(parent);model.hide()
    values=[value for row in rows for value in row];model.addItems(values);model.setCurrentText(initial)
    group=QButtonGroup(parent);group.setExclusive(True)
    buttons={}
    for row in rows:
        line=QHBoxLayout();line.setSpacing(5)
        for value in row:
            button=QPushButton(value,parent);button.setObjectName("modeToggle")
            button.setCheckable(True);button.setMinimumHeight(34)
            button.setToolTip("Select "+value.lower())
            group.addButton(button);line.addWidget(button,1);buttons[value]=button
            button.clicked.connect(lambda _checked=False,v=value:model.setCurrentText(v))
        layout.addLayout(line)
    model.currentTextChanged.connect(lambda value:buttons[value].setChecked(True))
    buttons[initial].setChecked(True)
    model.choice_group=group
    return model,buttons


def precision_pick(vertices,faces,seed,point,radius,visible=None):
    """Physical brush selection bounded to edge-connected, local source faces."""
    v=np.asarray(vertices);f=np.asarray(faces).reshape(-1,3);seed=int(seed)
    if not 0<=seed<len(f) or not np.isfinite(radius) or radius<=0:return np.empty(0,dtype=int),False
    visible=np.ones(len(f),bool) if visible is None else np.asarray(visible,bool)
    if len(visible)!=len(f) or not visible[seed]:return np.empty(0,dtype=int),False
    point=np.asarray(point,float)
    if point.shape!=(3,) or not np.isfinite(point).all():point=v[f[seed]].mean(0)
    distance=np.sum((v-point)**2,axis=1);limit=(float(radius)+1e-8)**2
    # Whole source triangles cannot be subdivided during face review. Keep
    # an oversized clicked triangle alone instead of expanding across fins.
    if np.any(distance[f[seed]]>limit):return np.asarray([seed],int),True
    nearby=np.flatnonzero(visible&np.all(distance[f]<=limit,axis=1));edges={}
    for idx in nearby:
        a,b,c=map(int,f[idx])
        for x,y in ((a,b),(b,c),(c,a)):edges.setdefault((min(x,y),max(x,y)),[]).append(int(idx))
    seen={seed};queue=[seed]
    while queue:
        i=queue.pop();a,b,c=map(int,f[i])
        for x,y in ((a,b),(b,c),(c,a)):
            for j in edges.get((min(x,y),max(x,y)),()):
                if j not in seen:seen.add(j);queue.append(j)
    return np.asarray(sorted(seen),int),False

def review_panel(studio,doc,blob,parts,keys,groups,existing,scale,view,parent,on_confirm,on_cancel):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QLabel,QListWidget,QListWidgetItem,QComboBox,QPushButton,QDoubleSpinBox
    from automotive import plan
    from garage_full_cache import Parts
    total=sum(len(ix)//3 for _,_,_,_,ix in parts)
    regions=deepcopy(existing) if existing else suggest(doc,parts,keys,groups)
    regions=validate(regions,total)
    if not existing:
        for r in regions:r["_enabled"]=not "possible inner" in r["name"]
    panel=QWidget(parent);side=QVBoxLayout(panel);side.setContentsMargins(0,8,0,0);side.setSpacing(5)
    h=QLabel("Fit lights");h.setObjectName("showroomHeading");side.addWidget(h)
    help=QLabel("Choose Headlights, Tail lights or Brake lights, then click a bulb to make it glow. Right-click a lit region to remove it. Confirm when done.");help.setWordWrap(True);side.addWidget(help)
    side.addWidget(QLabel("PREVIEW LIGHTS"))
    mode,preview_buttons=choice_buttons(panel,side,(("Headlights","Tail lights","Brake lights"),("All lights","Off")),"Headlights")
    selected_only=QPushButton("Preview selected region only",panel);selected_only.setCheckable(True);selected_only.hide()
    hide_cover=QPushButton("Hide outer lamp lenses (inspect bulbs)");hide_cover.setObjectName("modeToggle");hide_cover.setCheckable(True);hide_cover.setChecked(True);side.addWidget(hide_cover)
    radius_label=QLabel("PICK RADIUS  •  Smaller for precision");radius_label.setObjectName("showroomHeading");side.addWidget(radius_label)
    radius_row=QHBoxLayout();radius_row.addWidget(QLabel("Small"))
    from PySide6.QtWidgets import QSlider
    radius_slider=QSlider(Qt.Horizontal);radius_slider.setRange(5,200);radius_slider.setValue(25);radius_slider.setToolTip("Physical brush radius; selects only connected nearby source faces.");radius_row.addWidget(radius_slider,1)
    radius_row.addWidget(QLabel("Large"))
    area=QDoubleSpinBox();area.setRange(5,200);area.setValue(25);area.setDecimals(0);area.setSingleStep(1);area.setSuffix(" mm");area.setMinimumWidth(78);radius_row.addWidget(area)
    radius_slider.valueChanged.connect(area.setValue);area.valueChanged.connect(lambda value:radius_slider.setValue(int(value)))
    side.addLayout(radius_row)
    side.addWidget(QLabel("ASSIGNED LIGHTS (checked = included)"))
    rows=QListWidget();rows.setMinimumHeight(100);side.addWidget(rows,1)
    # One mode determines both appearance and what you assign. Advanced
    # positioning is available without occupying the everyday editing surface.
    add=QPushButton("Click bulbs to assign",panel);add.setCheckable(True);add.setChecked(True);add.hide()
    advanced=QPushButton("Advanced adjustments");advanced.setCheckable(True);side.addWidget(advanced)
    advanced_panel=QWidget(panel);adv=QVBoxLayout(advanced_panel);adv.setContentsMargins(0,0,0,0);adv.setSpacing(4)
    offsets=[]
    for name in ("Left / right","Up / down","Front / rear"):
        row=QHBoxLayout();row.addWidget(QLabel(name));control=QDoubleSpinBox();control.setRange(-250,250);control.setSuffix(" mm");control.setSingleStep(1);row.addWidget(control);adv.addLayout(row);offsets.append(control)
    side.addWidget(advanced_panel);advanced_panel.hide();advanced.toggled.connect(advanced_panel.setVisible)
    action=QHBoxLayout();remove=QPushButton("Remove region");action.addWidget(remove);retry=QPushButton("Resuggest");action.addWidget(retry);side.addLayout(action)
    status=QLabel("");status.setWordWrap(True);side.addWidget(status)
    yes=QPushButton("Confirm light surfaces");yes.setObjectName("primary");cancel=QPushButton("Cancel");buttons=QHBoxLayout();buttons.addWidget(yes,2);buttons.addWidget(cancel,1);side.addLayout(buttons)
    full={**doc,"materials":deepcopy(doc.get("materials",[]))}
    slot={};off_slots={}
    for i,m in enumerate(list(full["materials"])):
        for role in ("head","rear"):
            off_slots[(i,role)]=len(full["materials"]);full["materials"].append(unlit_material(m,role))
    for k in ("head","tail","brake"):slot[k]=len(full["materials"]);full["materials"].append(material(k))
    view.set_source(studio.current,full,blob);view.rows=plan(full);view.target=np.zeros(3);view.distance=4.6
    front=preview_front_sign(groups);view.yaw=0 if front>0 else 180;view.pitch=8.
    view.selection_edit_active=True
    cover_masks,_,_,_=cover_face_masks(doc,parts,keys,groups)
    starts=np.r_[0,np.cumsum([len(p[-1])//3 for p in parts])];display_maps=[];centers=np.concatenate([v[ix.reshape(-1,3)].mean(1) for _,_,v,n,ix in parts])
    # Old drafts can contain lens-face selections from the earlier detector.
    # Keep prior confirmed data intact until Confirm; present a clean lamp-only
    # draft instead of silently re-emitting those outer covers.
    covered=np.concatenate(cover_masks)
    removed_lens_faces=0
    for r in regions:
        old=r["faces"];r["faces"]=[i for i in old if not covered[i]];removed_lens_faces+=len(old)-len(r["faces"])
    regions[:]=[r for r in regions if r["faces"]]

    def refresh():
        nonlocal display_maps
        composite=Parts();display_maps=[]
        enabled=[region for i,region in enumerate(regions) if rows.item(i) is not None and rows.item(i).checkState()==Qt.Checked]
        selected_roles={role:{face for region in enabled if (region["role"]=="head") == (role=="head") for face in region["faces"]} for role in ("head","rear")}
        for i,(mesh,mat,v,n,ix) in enumerate(parts):
            ids=np.arange(starts[i],starts[i+1])
            front_mask=np.fromiter((int(face) in selected_roles["head"] for face in ids),dtype=bool,count=len(ids))
            rear_mask=np.fromiter((int(face) in selected_roles["rear"] for face in ids),dtype=bool,count=len(ids))
            for subset,material_id in ((~(front_mask|rear_mask),mat),(front_mask,off_slots.get((mat,"head"),mat)),(rear_mask,off_slots.get((mat,"rear"),mat))):
                if hide_cover.isChecked():subset=subset&~cover_masks[i]
                if not subset.any():continue
                composite.append((mesh,material_id,v,n,ix.reshape(-1,3)[subset].ravel()));composite.source.append(parts.source[i]);display_maps.append(ids[subset])
        for region in enabled:
            if selected_only.isChecked() and (rows.currentRow()<0 or region is not regions[rows.currentRow()]):continue
            key=light_mode(region["role"],mode.currentText())
            if not key:continue
            ids=np.array(region["faces"],dtype=int)
            shift=np.asarray(region["offset"],float)*scale
            for i,(mesh,mat,v,n,ix) in enumerate(parts):
                selected=ids[(ids>=starts[i])&(ids<starts[i+1])]-starts[i]
                if hide_cover.isChecked():selected=selected[~cover_masks[i][selected]]
                if not len(selected):continue
                composite.append((900000+len(composite),slot[key],(v+n*.0015+shift).astype("f"),n,ix.reshape(-1,3)[selected].ravel()))
                composite.source.append(({},np.eye(3)));display_maps.append(selected+starts[i])
        view.parts=composite;view.lamp_pick_masks=[~covered[m] for m in display_maps];view.update()
        status.setText(f"{sum(r['role']=='head' for r in enabled)} front regions • {sum(r['role']=='tail' for r in enabled)} tail, {sum(r['role']=='brake' for r in enabled)} rear regions assigned. Click bulbs to add; right-click to remove."+(f" {removed_lens_faces:,} old lens faces excluded from this draft; Cancel keeps the original." if removed_lens_faces else ""))
    def load_rows(index=0):
        rows.blockSignals(True);rows.clear()
        for i,region in enumerate(regions):
            row=QListWidgetItem(f"{region['role'].title()} | {region['name']}  ({len(region['faces'])} faces)");row.setFlags(row.flags()|Qt.ItemIsUserCheckable);row.setCheckState(Qt.Checked if region.get("_enabled",True) else Qt.Unchecked);rows.addItem(row)
        rows.blockSignals(False)
        if regions:rows.setCurrentRow(min(index,len(regions)-1))
        refresh()
    def select(i):
        if not 0<=i<len(regions):return
        for control,val in zip(offsets,regions[i]["offset"]):
            control.blockSignals(True);control.setValue(val*1000);control.blockSignals(False)
        if selected_only.isChecked():refresh()
    def offset(*_):
        i=rows.currentRow()
        if 0<=i<len(regions):
            regions[i]["offset"]=[control.value()/1000 for control in offsets];refresh()
    def clicked(_):
        if view.last_face is None:return
        i,j=view.last_face
        if i>=len(display_maps) or j>=len(display_maps[i]):return
        face=int(display_maps[i][j])
        hit=next((idx for idx,r in enumerate(regions) if face in r["faces"]),None)
        state=mode.currentText()
        if state in ("All lights","Off"):
            if hit is not None:rows.setCurrentRow(hit)
            status.setText("Choose Headlights, Tail lights or Brake lights to assign bulbs.")
            return
        role={"Headlights":"head","Tail lights":"tail","Brake lights":"brake"}[state]
        if hit is not None:
            rows.setCurrentRow(hit)
            if regions[hit]["role"]==role:
                rows.item(hit).setCheckState(Qt.Checked);refresh()
                status.setText("Already assigned • this bulb is lit in the selected preview.")
            else:status.setText("Already assigned to the other light type. Remove it first if needed.")
            return
        part=int(np.searchsorted(starts,face,side="right")-1)
        label,mat=material_label(doc,keys[part],parts[part][1])
        if DENY.search(label) and not SOURCE.search(label):
            status.setText("Not a lamp surface • click a bulb or LED.");return
        if BODY.search(label) and not (HEAD.search(label) or REAR.search(label) or SOURCE.search(label)):
            status.setText("That is bodywork • click the bulb itself.");return
        _,_,verts,_,indices=parts[part]
        seed=face-int(starts[part]);point=getattr(view,"last_hit_point",None)
        if point is None:point=centers[face]
        visible=~cover_masks[part]
        used={v for r in regions for v in r["faces"]}
        if used:visible=visible&~np.isin(np.arange(starts[part],starts[part+1]),np.fromiter(used,dtype=np.int64))
        local,oversized=precision_pick(verts,indices,seed,point,area.value()/1000.*float(scale),visible)
        selected=local+starts[part]
        if not len(selected):status.setText("No exposed bulb here. Rotate the car or hide the outer lenses.");return
        used={v for r in regions for v in r["faces"]};selected=[int(v) for v in selected if v not in used]
        if not selected:status.setText("Already assigned.");return
        regions.append(dict(role=role,faces=selected,offset=[0.,0.,0.],name="Manual "+{"head":"headlamp","tail":"tail light","brake":"brake light"}[role]));load_rows(len(regions)-1)
        status.setText(f"Added and lit: {len(selected)} surface triangles."+(" This single source triangle extends beyond the pick radius; no neighbouring faces were added." if oversized else ""))
    def drop():
        i=rows.currentRow()
        if 0<=i<len(regions):regions.pop(i);load_rows(max(0,i-1))
    def regenerate():
        regions[:]=suggest(doc,parts,keys,groups)
        for r in regions:r["_enabled"]=not "possible inner" in r["name"]
        load_rows()
    def confirm():
        on_confirm(validate([r for i,r in enumerate(regions) if rows.item(i).checkState()==Qt.Checked],total))
    def checked(item):
        i=rows.row(item)
        if 0<=i<len(regions):regions[i]["_enabled"]=item.checkState()==Qt.Checked
        refresh()
    rows.itemChanged.connect(checked);rows.currentRowChanged.connect(select);mode.currentTextChanged.connect(lambda _:refresh());selected_only.toggled.connect(lambda _:refresh());hide_cover.toggled.connect(lambda _:refresh())
    for control in offsets:control.valueChanged.connect(offset)
    def subtract(_):
        if view.last_face is None:return
        i,j=view.last_face
        if i>=len(display_maps) or j>=len(display_maps[i]):return
        face=int(display_maps[i][j]);hit=next((idx for idx,r in enumerate(regions) if face in r["faces"]),None)
        if hit is not None:rows.setCurrentRow(hit);drop()
    view.picked.connect(clicked);view.subtract_pick.connect(subtract);view.quick_pick.connect(clicked);remove.clicked.connect(drop);retry.clicked.connect(regenerate);yes.clicked.connect(confirm);cancel.clicked.connect(on_cancel)
    def dispose():
        view.lamp_pick_masks=None
        for sig,fn in ((view.picked,clicked),(view.subtract_pick,subtract),(view.quick_pick,clicked)):
            try:sig.disconnect(fn)
            except (RuntimeError,TypeError):pass
    panel.dispose_light_signals=dispose;panel.light_rows=rows;panel.light_preview=mode;panel.light_preview_buttons=preview_buttons;panel.light_radius=area;panel.light_radius_slider=radius_slider;panel.light_confirm=yes;panel.light_cancel=cancel;panel.light_add=add;panel.light_selected_only=selected_only;panel.light_hide_cover=hide_cover
    try:load_rows()
    except Exception:dispose();raise
    return panel
