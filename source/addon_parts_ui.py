"""Session-only modular add-on placement in the existing Review viewport.

No downloaded assets, game changes, source mesh changes or native wiring.
Preview confirmation is independent from moving-part/export decisions.
"""
from __future__ import annotations
from dataclasses import dataclass
from pathlib import Path
import math,re,json,sys,os
import numpy as np
from PySide6.QtCore import Qt,Signal,QSignalBlocker,QSize,QEvent,QTimer,QRectF
from PySide6.QtGui import QIcon,QImageReader,QPixmap,QPainter,QPainterPath,QLinearGradient,QColor,QShortcut,QKeySequence
from PySide6.QtWidgets import (QWidget,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,
    QComboBox,QListWidget,QListWidgetItem,QFileDialog,QDoubleSpinBox,QSlider,
    QGridLayout,QFrame,QScrollArea,QToolButton,QSizePolicy)

CATEGORIES=(("steering","Steering wheels"),("spoiler","Spoilers"),("wheel","Complete wheel swap"),("rim","Rim-only swap"),("tire","Tire-only swap"),("seat","Racing seats"),("bonnet","Bonnet scoops"),("custom","Custom body attachment"))
WHEEL_SCOPES=(("all","All four wheels"),("front","Front pair"),("rear","Rear pair"),("lf","Front left"),("rf","Front right"),("lr","Rear left"),("rr","Rear right"))
WHEEL_CORNERS={"all":("lf","rf","lr","rr"),"front":("lf","rf"),"rear":("lr","rr"),**{k:(k,) for k in ("lf","rf","lr","rr")}}
MAX_PART_BYTES=128*1024*1024
MAX_PART_TRIANGLES=600_000
MAX_PARTS=16
from addon_commit import STEERING_REPLACEMENT_ENABLED
CUSTOM_PART_KINDS={"wheel","spoiler","custom"}|({"steering"} if STEERING_REPLACEMENT_ENABLED else set())
WHEEL_KINDS={"wheel","rim","tire"}
CATEGORY_GROUPS=tuple((key,label) for key,label in (("wheel","Wheels"),("spoiler","Spoilers"),("steering","Steering wheels"),("seat","Racing seats"),("bonnet","Bonnet scoops"),("custom","Custom body attachment")) if key!="steering" or STEERING_REPLACEMENT_ENABLED)

def display_part_name(label):
    names={"BBS CH-R + Goodyear Eagle F1 Supercar 3":"BBS CH-R Eagle F1",
           "BBS RS16 Tuner Car Wheel":"BBS RS16","(FREE) Wheels - Lamborghini Sian - SDC":"Lamborghini Sián",
           "(FREE) Wheels SDC - Pure Performance":"SDC Pure Performance"}
    names.update({f"Realistic JDM Wheel {i}":f"JDM Wheels {i}" for i in range(1,5)})
    names.update({"Wide Wing - Low (derived assembly)":"BCL Wide Wing - Low","Wide Wing - High (derived assembly)":"BCL Wide Wing - High"})
    complete=re.fullmatch(r"BCL Complete Wing\s*.*Bracket\s+(\d+)\s*\((High|Low)\)",label)
    if complete:return f"BCL Wing {complete.group(1)} - {complete.group(2)}"
    return names.get(label,label)

def rounded_thumbnail(file,width,height,radius):
    pix=QPixmap(file)
    if pix.isNull():return pix
    pix=pix.scaled(width,height,Qt.KeepAspectRatio,Qt.SmoothTransformation)
    clipped=QPixmap(pix.size());clipped.fill(Qt.transparent)
    painter=QPainter(clipped);painter.setRenderHint(QPainter.Antialiasing)
    path=QPainterPath();path.addRoundedRect(QRectF(clipped.rect()),radius,radius)
    painter.setClipPath(path);painter.drawPixmap(0,0,pix)
    # Leave the wheel pixels in the center intact, but gently fade the
    # dark image rectangle into the card instead of outlining another box.
    painter.setClipping(False);painter.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    w,h=clipped.width(),clipped.height();fade=max(4,min(18,round(min(w,h)*.15)))
    for x1,y1,x2,y2 in ((0,0,fade,0),(w,0,w-fade,0),(0,0,0,fade),(0,h,0,h-fade)):
        gradient=QLinearGradient(x1,y1,x2,y2);gradient.setColorAt(0,QColor(0,0,0,0));gradient.setColorAt(1,QColor(0,0,0,255))
        painter.fillRect(clipped.rect(),gradient)
    painter.end()
    return clipped

def local_catalogue():
    from portable_runtime import resource_root
    roots=[resource_root()/"addon-parts"]
    if getattr(sys,"frozen",False):roots.insert(0,Path(sys.executable).resolve().parent/"SAV Imports Vehicles"/"Parts")
    elif os.environ.get("SAV_IMPORTS_ADDON_LIBRARY"):roots.insert(0,Path(os.environ["SAV_IMPORTS_ADDON_LIBRARY"]))
    aliases={"tyre":"tire","tires":"tire","wheels":"wheel","steeringwheel":"steering","bonnet_scoop":"bonnet","body":"custom"}
    result=[];seen=set()
    for root in roots:
        try:
            root=root.resolve(strict=True);manifest=root/"local-addon-catalog.json"
            if not manifest.is_file() or manifest.stat().st_size>2*1024**2:continue
            data=json.loads(manifest.read_text(encoding="utf-8-sig"))
            if not isinstance(data,dict) or data.get("schema")!=1:continue
            entries=data.get("entries",[])
            if not isinstance(entries,list) or len(entries)>250:continue
            def add(row,kind,label,variant=False):
                if not isinstance(row,dict) or not isinstance(row.get("path"),str):return
                path=Path(row["path"])
                if path.is_absolute() or ".." in path.parts:return
                try:
                    actual=(root/path).resolve(strict=True)
                    if not actual.is_relative_to(root) or not actual.is_file() or actual.suffix.lower()!=".glb" or actual.stat().st_size>MAX_PART_BYTES:return
                except (OSError,ValueError):return
                category=aliases.get(row.get("kind",kind),row.get("kind",kind))
                if category not in dict(CATEGORIES) or category in ("rim","tire") or (category=="steering" and not STEERING_REPLACEMENT_ENABLED):return
                if category=="spoiler":
                    # Only whole wings in the gallery; raw wing decks, mounting
                    # brackets and overlapping source kits are not installable picks.
                    if row.get("variants") or row.get("mode")=="component" or row.get("complete_spoiler") is False:return
                    if variant and row.get("mode")!="assembly" and row.get("complete_spoiler") is not True:return
                if category=="wheel" and (row.get("variants") or not row.get("complete_wheel",False) and str(row.get("id","")) not in {"bbs_ch-r__goodyear_eagle_f1_supercar_3","bbs_rs16_tuner_car_wheel"}):return
                key=(actual,category)
                thumb=None
                relative=row.get("thumbnail")
                checksum=row.get("thumbnail_sha256")
                if isinstance(relative,str) and isinstance(checksum,str) and re.fullmatch(r"[0-9a-f]{64}",checksum):
                    try:
                        from addon_commit import sha
                        t=(root/relative).resolve(strict=True)
                        if t.is_relative_to(root) and t.is_file() and t.suffix.lower() in (".jpg",".jpeg",".png",".webp") and t.stat().st_size<=1024**2 and sha(t)==checksum:
                            reader=QImageReader(str(t));size=reader.size()
                            if 0<size.width()<=1024 and 0<size.height()<=1024:thumb=str(t)
                    except (OSError,ValueError):pass
                digest=row.get("sha256")
                if not isinstance(digest,str) or not re.fullmatch(r"[0-9a-f]{64}",digest):return
                if key not in seen:
                    seen.add(key);result.append({"path":actual,"category":category,"label":str(row.get("label",label))[:128],
                        "status":"Choose an individual variant" if row.get("variants") else str(row.get("status","Local asset"))[:120],
                        "sha256":digest,"thumbnail":thumb,"kit":bool(row.get("variants"))})
            for row in entries:
                if not isinstance(row,dict):continue
                add(row,row.get("kind"),row.get("label","Local part"))
                variants=row.get("variants",[])
                if not isinstance(variants,list):continue
                for variant in variants:
                    if isinstance(variant,str):variant={"path":variant}
                    if not isinstance(variant,dict):continue
                    add(variant,"wheel" if variant.get("complete_wheel") else "rim" if variant.get("mode")=="individual" and row.get("kind")=="wheel" else row.get("kind"),row.get("label","Part")+" variant",variant=True)
        except (OSError,ValueError,TypeError):continue
    # Verified downloaded part versions share the existing one adjacent
    # collection, with no hidden cache or automatic network request.
    try:
        from addon_parts_catalog import list_installed,parts_root
        root=parts_root();digests={(r["sha256"],r["category"]) for r in result}
        for row in list_installed(root):
            category=aliases.get(row["kind"],row["kind"]);digest=row["sha256"]
            if category not in dict(CATEGORIES) or category in ("rim","tire") or (category=="steering" and not STEERING_REPLACEMENT_ENABLED) or (digest,category) in digests:continue
            if category=="wheel" and row.get("complete_wheel") is not True:continue
            if category=="spoiler" and row.get("complete_spoiler") is not True:continue
            actual=(root/row["path"]).resolve(strict=True)
            thumbnail=None
            if not actual.is_relative_to(root.resolve()):continue
            if row.get("thumbnail"):
                candidate=(root/row["thumbnail"]).resolve()
                if candidate.is_relative_to(root.resolve()) and candidate.is_file():thumbnail=str(candidate)
            if actual.suffix.lower()!=".glb" or actual.stat().st_size>MAX_PART_BYTES:continue
            digests.add((digest,category))
            result.append({"path":actual,"category":category,"label":str(row["label"])[:100]+" · v"+str(row["version"])[:20],
                           "status":"Verified downloaded part","sha256":digest,"thumbnail":thumbnail,"kit":False})
    except (ImportError,OSError,ValueError,KeyError,TypeError):pass
    return result

@dataclass
class Asset:
    path:Path
    category:str
    parts:list
    points:np.ndarray
    triangles:int

def read_asset(path,category):
    """Decode only a user-chosen standalone GLB, retaining its original metres."""
    from glb_geometry import read_geometry_source
    from viewport import scene
    path=Path(path).resolve(strict=True)
    if category not in dict(CATEGORIES) or path.suffix.lower()!=".glb" or not path.is_file() or path.stat().st_size>MAX_PART_BYTES:
        raise ValueError("Choose a standalone GLB part smaller than 128 MiB.")
    doc,blob=read_geometry_source(path)
    if any("uri" in x for x in doc.get("buffers",[])+doc.get("images",[])):
        raise ValueError("Choose a self-contained GLB with embedded geometry and images.")
    frame=[];parts,_=scene(doc,blob,{},0,frame=frame)
    lo,hi=np.asarray(frame);scale=3.1/max(float(np.max(hi-lo)),1e-8);center=(lo+hi)*.5
    world=[(mesh,mat,v/scale+center,n,ix) for mesh,mat,v,n,ix in parts]
    triangles=sum(len(x[-1])//3 for x in world)
    if not 0<triangles<=MAX_PART_TRIANGLES:raise ValueError("Part exceeds 600,000 triangles. Simplify it before adding.")
    points=np.concatenate([p[2][p[-1]] for p in world],axis=0)
    if not np.isfinite(points).all() or np.max(np.abs(points))>1e6:raise ValueError("Part geometry has invalid coordinates.")
    return Asset(path,category,world,points,triangles)

def _placement_input(studio):
    """Review geometry is normalized for display; restore source coordinates."""
    center=np.asarray(studio.review_model_center,float);factor=float(studio.review_model_scale)
    if factor<=0 or not math.isfinite(factor):raise ValueError("Vehicle display frame is unavailable.")
    selected=[p for label,p in zip(studio.labels,studio.all_parts) if label=="Other geometry" or studio.candidates.get(label,{}).get("role") in ("bonnet","boot","hatch")]
    if not selected:selected=list(studio.all_parts)
    body=np.concatenate([p[2][p[-1][::3]] for p in selected if len(p[-1])],axis=0)
    step=max(1,math.ceil(len(body)/250_000))
    body=body[::step]/factor+center
    wheels={}
    for name,g in studio.review_motion_groups.items():
        if g.get("role")!="wheel":continue
        low=name.lower()
        corner=("l" if "left" in low else "r" if "right" in low else "")+("f" if "front" in low else "r" if "rear" in low else "")
        if corner in ("lf","rf","lr","rr"):wheels[corner]=(np.asarray(g["lo"])+np.asarray(g["hi"]))*0.5
    return body,wheels

def wheel_targets(studio):
    """Use the same original wheel group centres as Fit. No owner changes.

    Rim hiding requires independent explicit rim and rubber surfaces. Shared
    anonymous/metal materials never qualify as rim-only replacement evidence.
    """
    from paint_choice import rubber_material_candidate
    doc,blob,source,starts,names=studio.review_original
    owner=np.asarray(studio.face_owner);center=np.asarray(studio.review_model_center,float);factor=float(studio.review_model_scale)
    targets={}
    for group,name in enumerate(names):
        g=studio.review_motion_groups.get(name,{})
        if g.get("role")!="wheel":continue
        text=name.lower();corner=("l" if "left" in text else "r" if "right" in text else "")+("f" if "front" in text else "r" if "rear" in text else "")
        if corner not in WHEEL_CORNERS or corner in ("all","front","rear"):continue
        lo=np.asarray(g["lo"],float);hi=np.asarray(g["hi"],float);extent=hi-lo;hub=(lo+hi)*.5
        if not np.isfinite(extent).all() or min(extent)<=1e-6:continue
        full=[];rim=[];rubber=[];rimpts=[];rubberpts=[];protected=[]
        for p,start in zip(source,starts):
            mesh,mat,v,n,ix=p;tri=ix.reshape(-1,3)
            ids=np.flatnonzero(owner[int(start):int(start)+len(tri)]==group)
            if not len(ids):continue
            material=doc.get("materials",[])[mat] if 0<=mat<len(doc.get("materials",[])) else {}
            label=str(material.get("name",""))
            keep=bool(re.search(r"brake|rotor|disc|caliper|calliper|hub|suspension",label,re.I))
            global_ids=ids+int(start)
            if keep:protected.append(global_ids);continue
            full.append(global_ids)
            if rubber_material_candidate(material):rubber.append(global_ids);rubberpts.append(v[tri[ids]].reshape(-1,3)/factor+center)
            if re.search(r"rim|alloy|spoke",label,re.I) and not re.search(r"tyre|tire|rubber|tread|thread|sidewall|brake|rotor|disc|caliper|calliper|hub|body|glass|light",label,re.I):
                rim.append(global_ids);rimpts.append(v[tri[ids]].reshape(-1,3)/factor+center)
        pack=lambda rows:np.unique(np.concatenate(rows)).astype(np.int64) if rows else np.empty(0,dtype=np.int64)
        full_ids=pack(full);rim_ids=pack(rim);rubber_ids=pack(rubber);rim_extent=None;rim_center=None;rubber_extent=None;rubber_center=None
        if len(rim_ids) and len(rubber_ids):
            points=np.concatenate(rimpts);a,b=points.min(0),points.max(0)
            e=b-a
            # The rim must lie inside the measured tyre envelope, with a
            # plausible diameter and independently identified rubber.
            if (np.all(e>1e-6) and np.all(e<=extent*1.03) and
                    .45<=max(e[1:])/max(extent[1:])<=1.01):
                rim_extent=e;rim_center=(a+b)*.5
                tire_points=np.concatenate(rubberpts);ta,tb=tire_points.min(0),tire_points.max(0);te=tb-ta
                if np.all(te>1e-6) and np.all(te<=extent*1.03) and max(te[1:])>=max(e[1:]):
                    rubber_extent=te;rubber_center=(ta+tb)*.5
        targets[corner]={"name":name,"hub":hub,"extent":extent,"full_faces":full_ids,
            "rim_faces":rim_ids if rim_extent is not None else np.empty(0,dtype=np.int64),
            "rubber_faces":rubber_ids,"protected_faces":pack(protected),
            "rim_extent":rim_extent,"rim_center":rim_center,"rubber_extent":rubber_extent,"rubber_center":rubber_center,
            "outward":1. if hub[0]>=center[0] else -1.}
    return targets

def wheel_axis_frame(points,axis="auto"):
    """Return a proper source-to-wheel rotation; only infer a clearly thin axle."""
    points=np.asarray(points,dtype=float)
    extent=np.ptp(points,axis=0)
    order=np.argsort(extent)
    if axis=="auto":
        i=int(order[0])
        if extent[i]>=.85*extent[order[1]]:return np.eye(3),False,"Ambiguous axle; explicitly choose X, Y or Z after inspecting the asset."
    else:i={"x":0,"y":1,"z":2}[axis]
    frames=(np.eye(3),np.array([[0.,1,0],[-1.,0,0],[0,0,1]]),np.array([[0.,0,1],[0,1,0],[-1,0,0]]))
    frame=frames[i];dims=np.ptp(points@frame.T,axis=0)
    valid=bool(np.all(dims>1e-8) and .75<=dims[1]/dims[2]<=1.33 and (axis!="auto" or dims[0]<.90*min(dims[1:])))
    return frame,valid,("Matched "+("XYZ"[i])+" axle" if valid else "Asset wheel-plane dimensions are ambiguous; use a separated, correctly oriented wheel.")

def wheel_preview_payload(asset,targets,scope,offset,rotation,scale,flip=False,axle="auto"):
    """Build four/pair/one preview clones with measured wheel reference frame."""
    from addon_placement import manual_transform
    corners=WHEEL_CORNERS[scope];frame,canonical,axis_note=wheel_axis_frame(asset.points,axle);extent=np.ptp(asset.points@frame.T,axis=0)
    pivot=(asset.points.min(0)+asset.points.max(0))/2
    matrices={};records={};hide=[];blocked=[]
    for k in corners:
        t=targets.get(k)
        if t is None:blocked.append(k.upper()+": wheel group not detected");continue
        rim=asset.category=="rim";tire=asset.category=="tire"
        dimensions=t["rim_extent"] if rim else t["rubber_extent"] if tire else t["extent"]
        ids=t["rim_faces"] if rim else t["rubber_faces"] if tire else t["full_faces"]
        visual_center=t["rim_center"] if rim else t["rubber_center"] if tire else t["hub"]
        if dimensions is None or not len(ids):
            blocked.append(k.upper()+": rim and rubber are not independently verified" if rim or tire else k.upper()+": wheel faces unavailable")
            dimensions=t["extent"];visual_center=t["hub"]
        # Keep the measured wheel pivot, even if the rim itself has asymmetric width.
        hub=np.asarray(t["hub"],float);position=np.asarray(visual_center,float)+np.asarray(offset,float)*np.array([t["outward"],1.,1.])
        normal=np.asarray(manual_transform(asset.points,position,rotation,1.),float)
        # Match the exact measured width/height/depth in canonical authored
        # axes; opposite side rotates around Y (never a negative scale).
        dims=np.asarray(dimensions,float)
        if canonical:
            ratio=dims/extent*float(scale)
        else:
            ratio=np.repeat(max(dims[1:])/max(max(extent),1e-8)*float(scale),3)
            blocked.append(k.upper()+": "+axis_note)
        side=-1 if flip else 1;rotate_side=t["outward"]*side<0
        turn=np.diag([-1.,1.,-1.]) if rotate_side else np.eye(3)
        linear=normal[:3,:3]@turn@np.diag(ratio)@frame
        matrix=np.eye(4);matrix[:3,:3]=linear;matrix[:3,3]=position-linear@pivot
        matrices[k]=matrix
        records[k]={"target_group":t["name"],"target_pivot":hub.tolist(),
            "target_dimensions":dims.tolist(),"target_visual_center":np.asarray(visual_center).tolist(),"preview_matrix":matrix.tolist(),
            "binding_slot":"wheel_"+k,"matched_dimensions":canonical}
        if canonical and len(ids) and (not rim or t["rim_extent"] is not None) and (not tire or t["rubber_extent"] is not None):hide.append(ids)
    # A linked selection is all-or-nothing for original hiding; a single
    # ambiguous corner cannot silently remove the other three.
    valid=not blocked and len(matrices)==len(corners)
    return {"matrices":matrices,"targets":records,"scope":scope,
        "hide_faces":np.unique(np.concatenate(hide)) if hide and valid else np.empty(0,dtype=np.int64),
        "confirmable":valid,"reason":"; ".join(dict.fromkeys(blocked)) if blocked else axis_note+". Matched detected wheel centres and dimensions. Inspect clearance; preview only."}

def suggest_bonnet(asset,studio):
    """Conservative front surface estimate using a measured bonnet candidate."""
    from addon_placement import manual_transform
    groups=[g for g in studio.review_motion_groups.values() if g.get("role")=="bonnet"]
    if len(groups)!=1:return {"status":"manual","reason":"No single bonnet panel identified. Position manually or review the bonnet first.","matrix":None}
    body,wheels=_placement_input(studio)
    if set(wheels)!={"lf","rf","lr","rr"}:return {"status":"deferred","reason":"Confirm four wheel groups to establish the front direction.","matrix":None}
    g=groups[0];lo,hi=np.asarray(g["lo"]),np.asarray(g["hi"]);mid=(lo+hi)*.5;span=hi-lo
    front=(wheels["lf"]+wheels["rf"])/2;rear=(wheels["lr"]+wheels["rr"])/2;sign=np.sign(front[2]-rear[2])
    if not sign or sign*(mid[2]-(front[2]+rear[2])*.5)<=0 or span[0]<.45 or span[2]<.25:
        return {"status":"manual","reason":"Bonnet location or width is ambiguous. Use manual placement.","matrix":None}
    center=np.asarray(studio.review_model_center);factor=float(studio.review_model_scale)
    pts=[]
    for label,p in zip(studio.labels,studio.all_parts):
        if label==g["name"]:pts.append(p[2][p[-1]].reshape(-1,3)/factor+center)
    if not pts:return {"status":"manual","reason":"Bonnet has no independently reviewed visible faces.","matrix":None}
    points=np.concatenate(pts)
    central=points[(abs(points[:,0]-mid[0])<span[0]*.22)&(abs(points[:,2]-mid[2])<span[2]*.22)]
    if len(central)<30 or np.ptp(np.quantile(central[:,1],[.55,.95]))>max(.12,span[1]*.45):
        return {"status":"manual","reason":"Central bonnet surface is sparse or uneven; mount manually.","matrix":None}
    e=np.ptp(asset.points,axis=0)
    if min(e)<=1e-8 or e[1]>.8*max(e[0],e[2]):
        return {"status":"manual","reason":"Scoop orientation is unclear; adjust the authored axes manually.","matrix":None}
    scale=min(span[0]*.42/e[0],span[2]*.48/e[2])
    position=np.array([mid[0],float(np.quantile(central[:,1],.90))+e[1]*scale*.5,mid[2]])
    angle=(0.,0. if sign<0 else 180.,0.)
    return {"status":"suggested","reason":"Estimated a central front bonnet mount. Verify both contact edges before confirming.","matrix":manual_transform(asset.points,position,angle,scale)}

def suggest_asset(asset,studio):
    """Never infer a stock steering reference from an unrelated donor."""
    from addon_placement import suggest_steering,suggest_spoiler
    if asset.category=="bonnet":return suggest_bonnet(asset,studio)
    if asset.category=="seat":
        return {"status":"manual","reason":"Position the added seat manually. Fixed body attachment; donor occupant positions and original seats are unchanged.","matrix":None}
    if asset.category=="steering":
        fit=getattr(studio,"fit_dialog",None)
        if fit is not None and fit.ready and Path(fit.source)==Path(studio.current) and getattr(studio,"_fit_steering_panel",None) is not None:
            from addon_commit import steering_solution
            return steering_solution(fit,asset.points)
        result=suggest_steering(asset.points);result["reason"]="Select and align the donor, then use Add steering wheel on Fit to match the driver grip.";return result
    body,wheels=_placement_input(studio)
    return suggest_spoiler(asset.points,body,wheels)

class SliderSpin(QWidget):
    """Compact keyboard-editable numeric control and matching slider."""
    changed=Signal(float)
    def __init__(self,label,minimum,maximum,value,step,decimals=3,suffix=""):
        super().__init__();self.unit=10**decimals
        layout=QVBoxLayout(self);layout.setContentsMargins(0,1,0,1);layout.setSpacing(3)
        header=QHBoxLayout();header.setSpacing(6);layout.addLayout(header)
        self.caption=QLabel(label);self.caption.setMinimumWidth(82);header.addWidget(self.caption,1)
        self.spin=QDoubleSpinBox();self.spin.setRange(minimum,maximum);self.spin.setDecimals(decimals);self.spin.setSingleStep(step);self.spin.setSuffix(suffix);self.spin.setValue(value);self.spin.setMinimumWidth(104);self.spin.setMinimumHeight(32);self.spin.setButtonSymbols(QDoubleSpinBox.NoButtons);header.addWidget(self.spin)
        row=QHBoxLayout();row.setSpacing(5);layout.addLayout(row)
        self.decrease=QPushButton("−");self.increase=QPushButton("+")
        for button,direction,description in ((self.decrease,-1,"Decrease"),(self.increase,1,"Increase")):
            button.setObjectName("partNudge");button.setFixedSize(38,34);button.setAutoRepeat(True);button.setAutoRepeatDelay(350);button.setAutoRepeatInterval(85);button.setAccessibleName(label+": "+description);button.setToolTip(label+": "+description);button.clicked.connect(lambda _,d=direction:self.spin.stepBy(d))
        row.addWidget(self.decrease)
        self.slider=QSlider(Qt.Horizontal);self.slider.setRange(round(minimum*self.unit),round(maximum*self.unit));row.addWidget(self.slider,1);row.addWidget(self.increase)
        self.slider.setValue(round(value*self.unit));self.slider.valueChanged.connect(self._slide);self.spin.valueChanged.connect(self._spin)
    def set_caption(self,label):
        self.caption.setText(label)
        descriptions=("Move inward","Move outward") if label=="In / Out" else ("Decrease "+label,"Increase "+label)
        for button,description in zip((self.decrease,self.increase),descriptions):
            button.setAccessibleName(description);button.setToolTip(description)
    def _slide(self,value):
        with QSignalBlocker(self.spin):self.spin.setValue(value/self.unit)
        self.changed.emit(self.spin.value())
    def _spin(self,value):
        with QSignalBlocker(self.slider):self.slider.setValue(round(value*self.unit))
        self.changed.emit(value)
    def value(self):return self.spin.value()
    def setValue(self,value):
        with QSignalBlocker(self.spin),QSignalBlocker(self.slider):
            self.spin.setValue(value);self.slider.setValue(round(self.spin.value()*self.unit))

class AddonPartsPanel(QWidget):
    def __init__(self,studio,parent=None,*,on_preview,on_confirm,on_clear,on_cancel,on_remove=None,allowed_categories=None,load=read_asset,suggest=suggest_asset):
        super().__init__(parent);self.studio=studio;self.on_preview=on_preview;self.on_confirm=on_confirm;self.on_clear=on_clear;self.on_cancel=on_cancel;self.on_remove=on_remove;self.load_asset=load;self.suggest_asset=suggest
        self.assets=getattr(studio,"_addon_assets",[]);studio._addon_assets=self.assets;self.asset=None;self.matrix=None;self._updating=False;self.wheel_payload=None;self._wheel_targets=None;self.steering_guided=False;self.catalogue=local_catalogue();self.custom_hashes=getattr(studio,"_addon_custom_hashes",{});studio._addon_custom_hashes=self.custom_hashes;self._validation_job=None;self._validated_custom=None;self._updates_job=None;self._updates_rows=[];self._mount_auto=False
        self._preview_timer=QTimer(self);self._preview_timer.setSingleShot(True);self._preview_timer.setInterval(55);self._preview_timer.timeout.connect(self.update_preview)
        from addon_commit import committed,resolve_asset,sha
        self.asset_labels=getattr(studio,"_addon_asset_labels",{});studio._addon_asset_labels=self.asset_labels
        for record in committed(getattr(studio,"_addon_placements",[])):
            try:
                path=resolve_asset(record);category=record["category"];digest=record["asset_sha256"];key=(category,digest)
                origin=Path(record.get("asset_origin_path") or path)
                label=str(record.get("name") or origin.stem).replace("_"," ")
                if re.fullmatch(r"[a-fA-F0-9]{32,64}",label):label="Applied "+category.replace("custom","attachment")
                self.asset_labels.setdefault(key,label)
                existing=next((x for x in self.assets if self.asset_key(x)==key),None)
                if existing is None and len(self.assets)<MAX_PARTS:
                    entry=next((r for r in self.catalogue if (r["category"],r["sha256"])==key),None)
                    preferred=entry["path"] if entry else origin
                    if preferred.is_file() and sha(preferred)==digest:path=preferred
                    existing=self.load_asset(path,category);existing._catalogue_digest=digest;self.assets.append(existing)
                if existing is not None and category=="custom":self.custom_hashes[(str(existing.path),category)]=digest
            except (OSError,ValueError):pass
        self.setObjectName("addonPartsPanel");self.setStyleSheet("""
            QWidget#addonPartsPanel,QWidget#addonScrollContent,QScrollArea#addonScroll{background:transparent;border:0;}
            QWidget#addonCategoryStrip{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 rgba(35,25,47,0),stop:0.5 rgba(54,36,72,90),stop:1 rgba(35,25,47,0));border:0;border-radius:9px;}
            QLabel#addonCategoryLabel{background:transparent;color:#f0e3fa;font-size:14px;font-weight:600;padding:5px;}
            QPushButton#addonCategoryArrow{background:transparent;border:1px solid transparent;border-radius:8px;color:#d8b2ed;font-size:18px;padding:1px;}
            QPushButton#addonCategoryArrow:hover{background:#3a2a4c;color:#f8e8ff;}
            QPushButton#addonCategoryArrow:focus{border-color:#9771b1;color:white;}
            QPushButton#addonCategoryArrow:disabled{color:#6b5e77;background:transparent;border-color:transparent;}
            QPushButton#partCategory {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #2c203a,stop:1 #20172c);border:1px solid transparent;border-radius:9px;padding:6px 4px;color:#e6d0f5;font-weight:600;}
            QPushButton#partCategory:hover {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #4d3264,stop:1 #30213e);border-color:#c980ef;}
            QPushButton#partCategory:checked {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #9251c9,stop:1 #5c2b92);border-color:#d897ff;color:white;}
            QPushButton#partSecondary {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #32213f,stop:1 #23192f);border:1px solid transparent;border-radius:9px;color:#f2e3ff;padding:8px;}
            QPushButton#partSecondary:hover {background:#43275b;border-color:#d897ff;}
            QPushButton#partSecondary:disabled {background:#1b1624;border-color:#493654;color:#8a7796;}
            QPushButton#partApply {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #a759d8,stop:1 #6a32a2);border:1px solid #cb91f4;border-radius:10px;color:white;padding:8px;font-weight:700;}
            QPushButton#partApply:hover {background:#a14ce2;}
            QPushButton#partApply:disabled {background:#35243e;border-color:#564260;color:#91829b;}
            QPushButton#partNudge {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #a95ed7,stop:1 #71379f);border:1px solid #d69beb;border-radius:8px;color:#fff;font-size:19px;font-weight:700;padding:0;}
            QPushButton#partNudge:hover {background:#9d59ce;border-color:#f1c5ff;color:white;}
            QPushButton#partNudge:pressed {background:#65318d;border-color:#e4b2ff;}
            QPushButton#partNudge:disabled {background:#33283f;border-color:#594466;color:#9d8ba9;}
            QPushButton#partImportLink {background:transparent;border:1px solid transparent;color:#bea2d8;font-size:12px;padding:4px 6px;text-align:left;}
            QPushButton#partImportLink:hover {background:#2c203b;color:#efcdff;} QPushButton#partImportLink:disabled {color:#8c799d;}
            QListWidget#partCards {background:transparent;border:0;border-radius:10px;padding:3px;outline:0;color:#f5e8ff;}
            QListWidget#partCards::item {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #211a2a,stop:1 #1a1521);border:1px solid transparent;border-radius:8px;margin:3px;padding:6px;}
            QListWidget#partCards::item:hover {background:#30233e;border-color:transparent;}
            QListWidget#partCards::item:selected {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #49325d,stop:1 #342444);border:1px solid #795895;color:white;}
            QLabel#partPreviewName {color:#e6b7ff;font-weight:700;padding:5px;background:#2a1c38;border:1px solid transparent;border-radius:7px;}
        """)
        shell=QVBoxLayout(self);shell.setContentsMargins(0,0,0,0);shell.setSpacing(7)
        self.content_scroll=QScrollArea();self.content_scroll.setObjectName("addonScroll");self.content_scroll.setWidgetResizable(True);self.content_scroll.setFrameShape(QFrame.NoFrame);self.content_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        shell.addWidget(self.content_scroll,1);content=QWidget();content.setObjectName("addonScrollContent");self.content_scroll.setWidget(content)
        outer=QVBoxLayout(content);outer.setContentsMargins(0,0,6,0);outer.setSpacing(6)
        heading=QLabel("PART LIBRARY");heading.setObjectName("showroomEyebrow");heading.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Maximum);outer.addWidget(heading)
        instruction=QLabel("Choose a part, inspect its placement, then apply.");instruction.setWordWrap(True);instruction.setObjectName("stepHint");instruction.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Maximum);outer.addWidget(instruction)
        help_=QLabel("Click to preview, hover for a closer look.");help_.setWordWrap(True);help_.setObjectName("stepHint");help_.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Maximum);outer.addWidget(help_)
        self.category=QComboBox(self);self.category.setAccessibleName("Part category");self.category.hide()
        for key,label in CATEGORY_GROUPS:
            if (allowed_categories is None or key in allowed_categories) and (key!="bonnet" or any(e["category"]==key for e in self.catalogue) or any(a.category==key for a in self.assets)):self.category.addItem(label,key)
        # Start in the curated wheels library, not the custom-file workflow.
        if allowed_categories is None:self.category.setCurrentIndex(self.category.findData("wheel"))
        # Keep the real category model/signal; the visible strip is only a
        # compact left/right selector, with wraparound and keyboard focus.
        self.category_strip=QWidget();self.category_strip.setObjectName("addonCategoryStrip");self.category_strip.setFixedHeight(34);row=QHBoxLayout(self.category_strip);row.setContentsMargins(3,0,3,0);row.setSpacing(3)
        self.category_previous=QPushButton("‹");self.category_next=QPushButton("›")
        self.category_label=QLabel(self.category.currentText());self.category_label.setObjectName("addonCategoryLabel");self.category_label.setAlignment(Qt.AlignCenter);self.category_label.setAccessibleName("Current part category")
        def cycle(delta):
            n=self.category.count()
            if n>1:self.category.setCurrentIndex((self.category.currentIndex()+delta)%n)
        for button,name,delta in ((self.category_previous,"Previous part category",-1),(self.category_next,"Next part category",1)):
            button.setObjectName("addonCategoryArrow");button.setAccessibleName(name);button.setToolTip(name);button.setFixedSize(32,30);button.setFocusPolicy(Qt.StrongFocus);button.setEnabled(self.category.count()>1);button.clicked.connect(lambda _,d=delta:cycle(d))
            shortcut=QShortcut(QKeySequence(Qt.Key_Left if delta<0 else Qt.Key_Right),self.category_strip);shortcut.setContext(Qt.WidgetWithChildrenShortcut);shortcut.activated.connect(lambda d=delta:cycle(d))
        row.addWidget(self.category_previous);row.addWidget(self.category_label,1);row.addWidget(self.category_next);outer.addWidget(self.category_strip)
        self.category.currentIndexChanged.connect(lambda _:self.category_label.setText(self.category.currentText()))
        self.category_buttons={}
        self.import_btn=QPushButton("+ Import your own GLB / ZDR…");self.import_btn.setObjectName("partImportLink");self.import_btn.setMaximumHeight(29);self.import_btn.clicked.connect(self.choose_file)
        self.library=QListWidget();self.library.setObjectName("partCards");self.library.setMinimumHeight(185);self.library.setMaximumHeight(16777215);self.library.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding);self.library.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);self.library.setWordWrap(True);self.library.setIconSize(QSize(82,56));self.library.setMouseTracking(True);self.library.viewport().setMouseTracking(True);self.library.viewport().installEventFilter(self);self.library.itemEntered.connect(self.hover_part);outer.addWidget(self.library,1);self.empty_state=QLabel("No parts in this category yet. You can import a local GLB or supported ZDR using the link below.");self.empty_state.setWordWrap(True);self.empty_state.setAlignment(Qt.AlignCenter);self.empty_state.setObjectName("stepHint");self.empty_state.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Maximum);outer.insertWidget(outer.indexOf(self.library),self.empty_state)
        self.validation_frame=QFrame();self.validation_frame.setObjectName("importCard");vl=QVBoxLayout(self.validation_frame);vl.setContentsMargins(10,10,10,10);vl.setSpacing(6);outer.addWidget(self.validation_frame)
        self.validation_title=QLabel("Part checks");self.validation_title.setObjectName("showroomEyebrow");vl.addWidget(self.validation_title)
        self.validation_summary=QLabel();self.validation_summary.setWordWrap(True);self.validation_summary.setTextFormat(Qt.PlainText);vl.addWidget(self.validation_summary)
        self.validation_details_toggle=QToolButton();self.validation_details_toggle.setText("Detailed checks");self.validation_details_toggle.setCheckable(True);self.validation_details_toggle.setArrowType(Qt.RightArrow);self.validation_details_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon);vl.addWidget(self.validation_details_toggle)
        self.validation_details=QLabel();self.validation_details.setWordWrap(True);self.validation_details.setTextFormat(Qt.PlainText);vl.addWidget(self.validation_details);self.validation_details.hide()
        self.validation_details_toggle.toggled.connect(self.validation_details.setVisible);self.validation_details_toggle.toggled.connect(lambda on:self.validation_details_toggle.setArrowType(Qt.DownArrow if on else Qt.RightArrow))
        self.validation_preview=QPushButton("Preview checked part");self.validation_preview.setObjectName("partApply");self.validation_preview.clicked.connect(self.preview_validated_part);vl.addWidget(self.validation_preview)
        self.validation_frame.hide();self.validation_timer=QTimer(self);self.validation_timer.setInterval(50);self.validation_timer.timeout.connect(self._poll_validation)
        self.updates_panel=QFrame();self.updates_panel.setObjectName("importCard");ul=QVBoxLayout(self.updates_panel);ul.setContentsMargins(9,9,9,9);ul.setSpacing(7);outer.addWidget(self.updates_panel)
        self.updates_title=QLabel("VERIFIED PARTS UPDATES");self.updates_title.setObjectName("showroomEyebrow");ul.addWidget(self.updates_title)
        self.updates_status=QLabel("Check for parts only when you choose.");self.updates_status.setWordWrap(True);self.updates_status.setTextFormat(Qt.PlainText);ul.addWidget(self.updates_status)
        self.updates_list=QListWidget();self.updates_list.setObjectName("partCards");self.updates_list.setFixedHeight(160);self.updates_list.setWordWrap(True);ul.addWidget(self.updates_list)
        self.updates_list.itemChanged.connect(self.update_download_count)
        update_actions=QHBoxLayout();ul.addLayout(update_actions)
        self.close_updates=QPushButton("Back to library");self.close_updates.setObjectName("partSecondary");self.close_updates.clicked.connect(self.hide_updates);update_actions.addWidget(self.close_updates)
        self.download_updates=QPushButton("Download selected");self.download_updates.setObjectName("partApply");self.download_updates.clicked.connect(self.download_selected_parts);update_actions.addWidget(self.download_updates)
        self.updates_panel.hide();self.updates_timer=QTimer(self);self.updates_timer.setInterval(75);self.updates_timer.timeout.connect(self._poll_parts_updates)
        self.hover_card=QLabel(self,Qt.ToolTip);self.hover_card.setAlignment(Qt.AlignCenter);self.hover_card.hide()
        self.library.currentItemChanged.connect(self.select_asset);self.category.currentIndexChanged.connect(self.reload_library)
        self.preview_name=QLabel();self.preview_name.setObjectName("partPreviewName");self.preview_name.setWordWrap(True);self.preview_name.hide();outer.addWidget(self.preview_name)
        self.gizmo_mode_bar=QWidget();gm=QHBoxLayout(self.gizmo_mode_bar);gm.setContentsMargins(0,0,0,0);gm.setSpacing(5);outer.addWidget(self.gizmo_mode_bar)
        self.gizmo_move_btn=QPushButton("Move");self.gizmo_rotate_btn=QPushButton("Rotate")
        for button,name in ((self.gizmo_move_btn,"move"),(self.gizmo_rotate_btn,"rotate")):
            button.setObjectName("partCategory");button.setCheckable(True);button.setMinimumHeight(30);button.setToolTip("Move with colored axis arrows" if name=="move" else "Rotate using colored pitch, yaw and roll rings");button.clicked.connect(lambda _,m=name:self.set_gizmo_mode(m));gm.addWidget(button,1)
        self.gizmo_mode="move";self.gizmo_move_btn.setChecked(True);self.gizmo_mode_bar.hide()
        self.status=QLabel("Select a part to see it on the car.");self.status.setWordWrap(True);self.status.setObjectName("stepHint");self.status.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Maximum);outer.addWidget(self.status)
        self.details_toggle=QToolButton();self.details_toggle.setText("Placement adjustments");self.details_toggle.setCheckable(True);self.details_toggle.setArrowType(Qt.RightArrow);self.details_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon);self.details_toggle.setObjectName("stepButton");outer.addWidget(self.details_toggle)
        self.details_content=QWidget();details=QVBoxLayout(self.details_content);details.setContentsMargins(0,0,0,0);details.setSpacing(6);outer.addWidget(self.details_content);self.details_content.hide()
        self.details_toggle.toggled.connect(self.details_content.setVisible);self.details_toggle.toggled.connect(lambda on:self.details_toggle.setArrowType(Qt.DownArrow if on else Qt.RightArrow))
        self.wheel_options=QWidget();wheel_box=QVBoxLayout(self.wheel_options);wheel_box.setContentsMargins(0,0,0,0);wheel_box.setSpacing(4)
        wheel_box.addWidget(QLabel("Wheel placement"))
        self.wheel_scope=QComboBox()
        self.wheel_scope.addItem("All four wheels","all")
        wheel_box.addWidget(self.wheel_scope);self.wheel_scope.currentIndexChanged.connect(self.update_preview)
        self.orientation_toggle=QToolButton();self.orientation_toggle.setText("Advanced orientation correction");self.orientation_toggle.setCheckable(True);self.orientation_toggle.setArrowType(Qt.RightArrow);self.orientation_toggle.setToolButtonStyle(Qt.ToolButtonTextBesideIcon);self.orientation_toggle.setObjectName("stepButton");wheel_box.addWidget(self.orientation_toggle)
        self.orientation_details=QWidget();orientation_box=QVBoxLayout(self.orientation_details);orientation_box.setContentsMargins(0,0,0,0);orientation_box.setSpacing(4);wheel_box.addWidget(self.orientation_details);self.orientation_details.hide()
        note=QLabel("Only correct if the imported wheel faces the wrong way. Camber is adjusted in Fit, not here.");note.setWordWrap(True);note.setObjectName("stepHint");orientation_box.addWidget(note)
        self.wheel_axis=QComboBox()
        for key,label in (("auto","Detect wheel axle"),("x","Source axle X"),("y","Source axle Y"),("z","Source axle Z")):self.wheel_axis.addItem(label,key)
        orientation_box.addWidget(self.wheel_axis);self.wheel_axis.currentIndexChanged.connect(self.update_preview)
        self.wheel_flip=QPushButton("Flip wheel face");self.wheel_flip.setCheckable(True);self.wheel_flip.setObjectName("stepButton");self.wheel_flip.toggled.connect(self.update_preview);orientation_box.addWidget(self.wheel_flip)
        self.wheel_hint=QLabel("All four wheels share this choice and preserve their own measured hub and dimensions.");self.wheel_hint.setWordWrap(True);wheel_box.addWidget(self.wheel_hint)
        details.addWidget(self.wheel_options);self.wheel_options.hide()
        self.mount_options=QWidget();mount_box=QVBoxLayout(self.mount_options);mount_box.setContentsMargins(0,0,0,0)
        mount_box.addWidget(QLabel("Mount to"))
        self.mount_group=QComboBox();self.mount_group.currentIndexChanged.connect(self.mount_changed);mount_box.addWidget(self.mount_group)
        note=QLabel("Only confirmed moving parts appear. Body is stationary relative to the chassis.");note.setWordWrap(True);mount_box.addWidget(note);self.check_mount_btn=QPushButton("Check mounting foot contact");self.check_mount_btn.setObjectName("partSecondary");self.check_mount_btn.clicked.connect(self.check_mount_contact);mount_box.addWidget(self.check_mount_btn);outer.insertWidget(outer.indexOf(self.details_toggle),self.mount_options);self.mount_options.hide()
        self.suggest_btn=QPushButton("Suggest placement");self.suggest_btn.setObjectName("stepButton");self.suggest_btn.clicked.connect(self.suggest);details.addWidget(self.suggest_btn)
        self.controls=QWidget();details.addWidget(self.controls);layout=QVBoxLayout(self.controls);layout.setContentsMargins(1,1,1,1);layout.setSpacing(4)
        label=QLabel("Position  |  source model metres");label.setObjectName("showroomEyebrow");layout.addWidget(label)
        center=np.asarray(getattr(studio,"review_model_center",[0,0,0]),float)
        # Absolute vehicle-local position, not the asset's own origin.
        self.position=[SliderSpin(axis,float(c)-20,float(c)+20,float(c),.01,suffix=" m") for axis,c in zip(("Left / Right","Up / Down","Fore / Aft"),center)]
        for control in self.position:layout.addWidget(control);control.changed.connect(self.queue_preview)
        self.rotation_content=QWidget();rotation_layout=QVBoxLayout(self.rotation_content);rotation_layout.setContentsMargins(0,0,0,0);rotation_layout.setSpacing(4);layout.addWidget(self.rotation_content)
        label=QLabel("Rotation  |  degrees");label.setObjectName("showroomEyebrow");rotation_layout.addWidget(label)
        self.rotation=[SliderSpin(axis,-180,180,0,1,decimals=1,suffix="°") for axis in ("Pitch","Yaw","Roll")]
        for control in self.rotation:rotation_layout.addWidget(control);control.changed.connect(self.queue_preview)
        self.orientation_toggle.toggled.connect(self.sync_orientation_controls)
        self.spin_panel=QWidget();spin_box=QVBoxLayout(self.spin_panel);spin_box.setContentsMargins(0,0,0,0)
        spin_box.addWidget(QLabel("Animated rotation (accessory)"))
        self.spin_mode=QComboBox()
        for key,label in (("disabled","Disabled (static)"),("continuous","Always spinning"),("wheel","Follow wheel rotation")):self.spin_mode.addItem(label,key)
        spin_box.addWidget(self.spin_mode)
        self.spin_params=QWidget();params=QVBoxLayout(self.spin_params);params.setContentsMargins(0,0,0,0);spin_box.addWidget(self.spin_params)
        self.spin_axis=QComboBox()
        for key,label in (("x","X - Left / Right axle"),("y","Y - Vertical axle"),("z","Z - Fore / Aft axle")):self.spin_axis.addItem(label,key)
        params.addWidget(self.spin_axis)
        self.spin_direction=QComboBox();self.spin_direction.addItem("Positive direction",1);self.spin_direction.addItem("Reverse direction",-1);params.addWidget(self.spin_direction)
        params.addWidget(QLabel("Pivot offset from accessory centre"))
        self.spin_pivot=[SliderSpin(axis,-10,10,0,.01,decimals=3,suffix=" m") for axis in ("X","Y","Z")]
        for control in self.spin_pivot:params.addWidget(control);control.changed.connect(self.spin_preview_changed)
        self.spin_rpm=SliderSpin("Speed",.1,600,60,1,decimals=1,suffix=" RPM");params.addWidget(self.spin_rpm)
        self.spin_wheel=QComboBox()
        for key,label in (("lf","Reference wheel: front left"),("rf","Reference wheel: front right"),("lr","Reference wheel: rear left"),("rr","Reference wheel: rear right")):self.spin_wheel.addItem(label,key)
        params.addWidget(self.spin_wheel)
        self.spin_ratio=SliderSpin("Wheel ratio",.01,20,1,.1,decimals=2,suffix="x");params.addWidget(self.spin_ratio)
        self.spin_angle=SliderSpin("Test rotation angle",0,360,0,5,decimals=0,suffix=" deg");params.addWidget(self.spin_angle)
        note=QLabel("Scrub the test angle to check your pivot. Applying saves the neutral pose and selected animation; the game supplies actual movement.");note.setWordWrap(True);note.setObjectName("stepHint");params.addWidget(note)
        self.spin_mode.currentIndexChanged.connect(self.spin_preview_changed)
        for control in (self.spin_axis,self.spin_direction,self.spin_wheel):control.currentIndexChanged.connect(self.spin_preview_changed)
        for control in (self.spin_rpm,self.spin_ratio,self.spin_angle):control.changed.connect(self.spin_preview_changed)
        layout.addWidget(self.spin_panel);self.spin_panel.hide();self.spin_params.hide()
        label=QLabel("Scale  |  multiplier");label.setObjectName("showroomEyebrow");layout.addWidget(label)
        self.scale=SliderSpin("Scale",.0001,25,1,.05,decimals=4,suffix="×");layout.addWidget(self.scale);self.scale.changed.connect(self.queue_preview)
        self.undo_gizmo_btn=QPushButton("Undo last gizmo adjustment");self.undo_gizmo_btn.setObjectName("stepButton");self.undo_gizmo_btn.clicked.connect(self.undo_gizmo_move);self.undo_gizmo_btn.setEnabled(False);layout.addWidget(self.undo_gizmo_btn)
        self._gizmo_start=None;self._gizmo_residual=0.;self._gizmo_undo=None
        self.reset_btn=QPushButton("Reset position");self.reset_btn.clicked.connect(self.reset);layout.addWidget(self.reset_btn);layout.addStretch(1)
        footer=QHBoxLayout();footer.setSpacing(3);footer.addWidget(self.import_btn,1)
        self.check_parts_btn=QPushButton("Check parts updates");self.check_parts_btn.setObjectName("partImportLink");self.check_parts_btn.setMaximumHeight(29);self.check_parts_btn.clicked.connect(self.check_parts_updates);footer.addWidget(self.check_parts_btn,1)
        shell.addLayout(footer)
        actions=QHBoxLayout();shell.addLayout(actions)
        self.clear_btn=QPushButton("Clear");self.clear_btn.setObjectName("partSecondary");self.clear_btn.clicked.connect(self.clear);actions.addWidget(self.clear_btn)
        self.cancel_btn=QPushButton("Back");self.cancel_btn.setToolTip("Return to Review. Applied parts stay; an unapplied preview is discarded.");self.cancel_btn.setObjectName("partSecondary");self.cancel_btn.clicked.connect(self.cancel);actions.addWidget(self.cancel_btn)
        self.confirm_btn=QPushButton("Apply part");self.confirm_btn.setObjectName("partApply");self.confirm_btn.clicked.connect(self.confirm);actions.addWidget(self.confirm_btn)
        self.remove_btn=QPushButton("Remove applied part");self.remove_btn.setObjectName("partSecondary");self.remove_btn.clicked.connect(self.remove_committed);shell.addWidget(self.remove_btn);self.remove_btn.hide()
        warning=QLabel("Nothing changes until you Apply.");warning.setWordWrap(True);warning.setObjectName("stepHint");warning.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Maximum);outer.addWidget(warning)
        self._set_active(False);self.reload_library()
    def sync_orientation_controls(self,*_):
        is_wheel=bool(self.asset and self.asset.category in WHEEL_KINDS)
        expanded=is_wheel and self.orientation_toggle.isChecked()
        self.orientation_toggle.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
        self.orientation_details.setVisible(expanded)
        self.rotation_content.setVisible(not is_wheel or expanded)
        self.gizmo_rotate_btn.setVisible(not is_wheel or expanded)
        if is_wheel and not expanded and self.gizmo_mode=="rotate":self.set_gizmo_mode("move")
    def set_gizmo_mode(self,mode):
        if mode not in ("move","rotate"):return
        if mode=="rotate" and self.asset is not None and self.asset.category in WHEEL_KINDS and not self.orientation_toggle.isChecked():mode="move"
        self.finish_gizmo_axis();self.gizmo_mode=mode
        for button,key in ((self.gizmo_move_btn,"move"),(self.gizmo_rotate_btn,"rotate")):
            with QSignalBlocker(button):button.setChecked(mode==key)
        view=getattr(self.studio,"view",None)
        if view is not None:view.addon_gizmo_mode=mode;view.addon_drag=None;view.update()
    def _set_active(self,on):
        for w in (self.controls,self.suggest_btn,self.clear_btn,self.confirm_btn,self.wheel_options):w.setEnabled(on)
        self.controls.setVisible(on);self.suggest_btn.setVisible(on);self.details_toggle.setVisible(on);self.gizmo_mode_bar.setVisible(on)
        if not on:self.details_toggle.setChecked(False);self.details_content.hide()
    def category_accepts(self,kind):
        current=self.category.currentData()
        return kind is not None and kind==current and (kind!="steering" or STEERING_REPLACEMENT_ENABLED)
    def select_category(self,key):
        index=self.category.findData("wheel" if key in WHEEL_KINDS else key)
        if index<0:return
        self.category.setCurrentIndex(index)
        for k,button in self.category_buttons.items():
            with QSignalBlocker(button):button.setChecked(k==self.category.currentData())
    def _start_parts_job(self,action,run):
        from concurrent.futures import ThreadPoolExecutor
        if self._updates_job is not None or self._validation_job is not None:return
        self._updates_action=action;self.check_parts_btn.setEnabled(False);self.download_updates.setEnabled(False);self.close_updates.setEnabled(False);self.updates_list.setEnabled(False);self.import_btn.setEnabled(False)
        pool=ThreadPoolExecutor(max_workers=1);self._updates_job=pool.submit(run);pool.shutdown(wait=False);self.updates_timer.start()
    def check_parts_updates(self):
        """No network happens until this explicit action."""
        from addon_parts_catalog import fetch_catalog,list_installed
        if self._updates_job is not None or self._validation_job is not None:return
        self.validation_frame.hide();self._validated_custom=None;self.updates_panel.show();self.updates_list.clear()
        self.updates_status.setText("Checking the verified SAV parts catalog…")
        self._start_parts_job("check",lambda:(fetch_catalog(),list_installed()))
        self.content_scroll.ensureWidgetVisible(self.updates_panel,0,8)
    def hide_updates(self):
        if self._updates_job is None:
            self.updates_panel.hide();self.catalogue=local_catalogue()
            if self.category.findData("bonnet")<0 and any(e["category"]=="bonnet" for e in self.catalogue) and self.category.findData("custom")>=0:
                with QSignalBlocker(self.category):self.category.insertItem(self.category.findData("custom"),"Bonnet scoops","bonnet")
            if self.asset is None:self.reload_library()
    def update_download_count(self,*_):
        count=sum(self.updates_list.item(i).checkState()==Qt.Checked for i in range(self.updates_list.count()))
        self.download_updates.setText(f"Download selected ({count})")
        self.download_updates.setEnabled(count>0 and self._updates_job is None)
    def download_selected_parts(self):
        from addon_parts_catalog import install_part
        wanted=[self._updates_rows[self.updates_list.item(i).data(Qt.UserRole)] for i in range(self.updates_list.count()) if self.updates_list.item(i).checkState()==Qt.Checked]
        if not wanted:return
        self.updates_status.setText(f"Downloading and verifying {len(wanted)} selected part version(s)…")
        def run():
            successes=[];errors=[]
            for row in wanted:
                try:successes.append(install_part(row))
                except Exception as exc:errors.append(str(row.get("label","Part"))+": "+str(exc))
            return successes,errors
        self._start_parts_job("download",run)
    def _poll_parts_updates(self):
        job=self._updates_job
        if job is None or not job.done():return
        self.updates_timer.stop();self._updates_job=None;self.check_parts_btn.setEnabled(True);self.close_updates.setEnabled(True);self.updates_list.setEnabled(True);self.import_btn.setEnabled(self.category.currentData() in CUSTOM_PART_KINDS)
        try:
            rows,other=job.result()
            if self._updates_action=="check":
                installed={(str(r["id"]),str(r["version"])) for r in other}
                self._updates_rows=[r for r in rows if (str(r["id"]),str(r["version"])) not in installed and r.get("kind") not in ("rim","tire","tyre") and (r.get("kind")!="steering" or STEERING_REPLACEMENT_ENABLED) and (r.get("kind")!="wheel" or r.get("complete_wheel") is True) and (r.get("kind")!="spoiler" or r.get("complete_spoiler") is True)]
                self.updates_list.blockSignals(True);self.updates_list.clear()
                for i,row in enumerate(self._updates_rows):
                    item=QListWidgetItem(str(row["label"])+" · v"+str(row["version"]));item.setData(Qt.UserRole,i);item.setFlags(item.flags()|Qt.ItemIsUserCheckable);item.setCheckState(Qt.Unchecked);self.updates_list.addItem(item)
                self.updates_list.blockSignals(False)
                self.updates_status.setText(f"{len(self._updates_rows)} available part version(s). Choose what to download." if self._updates_rows else "No new verified parts are available.")
            else:
                self.catalogue=local_catalogue()
                # Keep current placement/draft unchanged; refresh available rows
                # only on explicit Back/next category, not in the middle of a draft.
                self.updates_status.setText(f"{len(rows)} verified part version(s) saved to your local library."+("\n"+"\n".join(other) if other else ""))
                self.updates_list.clear();self._updates_rows=[]
            self.update_download_count()
        except Exception as exc:
            self.updates_status.setText("Parts catalog unavailable: "+str(exc));self.updates_list.clear();self._updates_rows=[];self.update_download_count()
    def choose_file(self):
        kind=self.category.currentData()
        if kind not in CUSTOM_PART_KINDS:return
        self._choose_part_file(kind)
    def _choose_part_file(self,kind):
        path,_=QFileDialog.getOpenFileName(self,"Import your own part",str(Path.home()),"Part model (*.glb *.zdr);;GLB part (*.glb);;ZDR drawable (*.zdr)")
        if path:self.validate_custom_part(path,kind)
    def validate_custom_part(self,path,kind=None):
        """Explicit file choice: check asynchronously; do not select or copy until approved."""
        from concurrent.futures import ThreadPoolExecutor
        from addon_asset_validation import validate_addon_glb
        from addon_commit import sha
        kind=kind or self.category.currentData()
        if not self.category_accepts(kind) or kind not in CUSTOM_PART_KINDS or self._validation_job is not None or self._updates_job is not None:return
        self.clear();self._validated_custom=None
        self.validation_frame.show();self.validation_title.setText("CHECKING YOUR PART")
        self.validation_summary.setText("Checking geometry, embedded textures, dimensions and orientation...")
        self.validation_details.clear();self.validation_details_toggle.setChecked(False);self.validation_details_toggle.hide();self.validation_preview.hide()
        self.import_btn.setEnabled(False);self.category.setEnabled(False);self.category_previous.setEnabled(False);self.category_next.setEnabled(False)
        for button in self.category_buttons.values():button.setEnabled(False)
        self.library.setEnabled(False)
        def run():
            raw=Path(path)
            if str(raw).startswith(("//",chr(92)*2)) or "://" in str(raw):return raw,kind,{"status":"fail","ready":False,"summary":"Choose a local GLB or ZDR file, not a network location.","checks":[]},None
            p=raw.resolve(strict=True)
            if str(p).startswith(("//",chr(92)*2)) or not p.is_file() or p.stat().st_size>MAX_PART_BYTES:
                return p,kind,{"status":"fail","ready":False,"summary":"Choose a local GLB or supported ZDR smaller than 128 MiB.","checks":[]},None
            original=p;initial_digest=sha(original);native=None
            if p.suffix.lower()==".zdr":
                from native_zdr_import import prepare_zdr_import
                from portable_runtime import data_root
                import tempfile
                target=Path(tempfile.mkdtemp(prefix="native-part-",dir=data_root()/"temp"))/(p.stem+".glb")
                native=prepare_zdr_import(p,target);p=Path(native["glb_path"])
                if sha(original)!=initial_digest:raise ValueError("The original ZDR changed while decoding.")
            result=validate_addon_glb(p,{"tire":"tyre","custom":"body"}.get(kind,kind))
            if native is not None and result.get("ready"):
                result["native_warning"]=bool(native.get("requires_preview_confirmation",True))
                warnings=native.get("warnings",[])
                if isinstance(warnings,str):warnings=[warnings]
                result["checks"].append({"id":"native","status":"warn" if result["native_warning"] else "pass","message":"Native ZDR converted to editable GLB. "+" ".join(str(x) for x in warnings)})
                if result["native_warning"]:
                    result["status"]="warn";result["summary"]="Native drawable material limits: "+" ".join(str(x) for x in warnings)
            converted_digest=sha(p)
            if kind=="wheel" and result.get("ready") and result.get("complete_wheel") is not True:
                result["status"]="warn";result["summary"]+=(" " if result.get("native_warning") else "")+"Confirm this model contains both its rim and tyre as one complete wheel. Standalone rims/tyres are not supported."
                result["checks"].append({"id":"whole-set","status":"warn","message":"Inspect the complete matched rim and tyre in preview. Apply replaces all four whole wheel assemblies."})
            if result.get("ready") and (p.stat().st_size>MAX_PART_BYTES or result.get("triangles",0)>MAX_PART_TRIANGLES):
                message="Part exceeds the current placement budget (128 MiB or 600,000 triangles). Optimize a copy and try again."
                result.update(status="fail",ready=False,summary=message);result["checks"].append({"id":"placement_budget","status":"fail","message":message})
            digest=sha(p) if result.get("ready") else None
            if digest is not None and (digest!=converted_digest or sha(original)!=initial_digest):result.update(status="fail",ready=False,summary="The part changed while it was being checked. Validate again.");digest=None
            return p,kind,result,digest
        pool=ThreadPoolExecutor(max_workers=1);future=pool.submit(run);pool.shutdown(wait=False)
        self._validation_job=future;self.validation_timer.start()
    def _poll_validation(self):
        job=self._validation_job
        if job is None or not job.done():return
        self.validation_timer.stop();self._validation_job=None
        self.import_btn.setEnabled(True);self.category.setEnabled(True);self.category_previous.setEnabled(self.category.count()>1);self.category_next.setEnabled(self.category.count()>1);self.library.setEnabled(True)
        for button in self.category_buttons.values():button.setEnabled(True)
        try:path,kind,result,digest=job.result()
        except Exception as exc:path=None;kind=None;result={"status":"fail","ready":False,"summary":str(exc),"checks":[]};digest=None
        status=result.get("status","fail");ready=bool(result.get("ready") and status in ("pass","warn") and digest)
        self.validation_title.setText({"pass":"PASSED  ·  READY TO PREVIEW","warn":"REVIEW REQUIRED","fail":"FAILED  ·  PART NOT LOADED"}.get(status,"FAILED"))
        self.validation_title.setStyleSheet("color:"+{"pass":"#a4dea6","warn":"#f4cd94","fail":"#ff9bac"}.get(status,"#ff9bac")+";font-weight:700")
        self.validation_summary.setText(str(result.get("summary","Part checks complete.")))
        checks=result.get("checks",[])
        self.validation_details.setText("\n".join(f"{str(c.get('status','')).upper()}  ·  {c.get('message','')}" for c in checks))
        self.validation_details_toggle.setVisible(bool(checks));self.validation_preview.setVisible(ready)
        self.validation_preview.setText(("Accept material limits, confirm wheel & preview" if kind=="wheel" else "Accept material limits & preview") if result.get("native_warning") and ready else "Confirm complete wheel and preview" if kind=="wheel" and ready else "Review and preview part" if status=="warn" else "Preview checked part")
        self._validated_custom=(path,kind,result,digest) if ready else None
        self.content_scroll.ensureWidgetVisible(self.validation_frame,0,8)
    def preview_validated_part(self):
        pending=self._validated_custom
        if pending is None:return
        from addon_commit import sha
        path,kind,result,digest=pending
        if not self.category_accepts(kind):return
        try:
            if sha(path)!=digest:raise ValueError("The GLB changed since validation. Run the checks again.")
            previous=self.custom_hashes.get((str(path),kind))
            if previous not in (None,digest):self.assets[:]=[a for a in self.assets if not (a.path==path and a.category==kind)]
            self.custom_hashes[(str(path),kind)]=digest
            # Select only now: the earlier check does not add geometry.
            if not self.import_asset(path,kind):raise ValueError(self.status.text())
            if result.get("status")=="warn" or kind=="custom":self.details_toggle.setChecked(True)
        except (OSError,ValueError) as exc:
            self.clear();self.validation_frame.show();self.validation_title.setText("CHECK AGAIN");self.validation_summary.setText(str(exc));self.validation_preview.hide()
    
    @staticmethod
    def asset_key(asset):
        from addon_commit import sha
        digest=getattr(asset,"_catalogue_digest",None)
        if digest is None:
            try:digest=sha(asset.path);asset._catalogue_digest=digest
            except OSError:digest="path:"+str(asset.path)
        return (asset.category,digest)
    def import_asset(self,path,category=None):
        category=category or self.category.currentData()
        if not self.category_accepts(category):return False
        try:
            source=Path(path).resolve(strict=True)
            from addon_commit import sha
            digest=sha(source);key=(category,digest)
            duplicate=next((a for a in self.assets if self.asset_key(a)==key),None)
            if duplicate is None:
                if len(self.assets)>=MAX_PARTS:raise ValueError("This session already has 16 preview parts.")
                duplicate=self.load_asset(source,category);duplicate._catalogue_digest=digest;self.assets.append(duplicate)
            self.asset_labels.setdefault(key,source.stem.replace("_"," "))
            if category=="custom" and self.custom_hashes.get((str(source),category))==digest:self.custom_hashes[(str(duplicate.path),category)]=digest
            self.reload_library(select=duplicate);return True
        except Exception as exc:
            self.status.setText("Could not import part: "+str(exc));return False
    def reload_library(self,*_,select=None):
        self.clear();self.validation_frame.hide();self._validated_custom=None
        self.import_btn.setVisible(self.category.currentData() in CUSTOM_PART_KINDS)
        for key,button in self.category_buttons.items():
            with QSignalBlocker(button):button.setChecked(key==self.category.currentData())
        self.hover_card.hide();self.library.blockSignals(True);self.library.clear()
        loaded={};shown=set()
        for i,a in enumerate(self.assets):loaded.setdefault(self.asset_key(a),(i,a))
        for entry in self.catalogue:
            key=(entry["category"],entry["sha256"])
            if not self.category_accepts(entry["category"]) or key in shown:continue
            shown.add(key)
            if key in loaded:
                i,a=loaded[key];item=QListWidgetItem(display_part_name(entry["label"]));item.setData(Qt.UserRole,i);self.decorate_item(item,entry["path"],entry["category"]);self.library.addItem(item)
                if a is select or (select is not None and self.asset_key(select)==key):self.library.setCurrentItem(item)
                continue
            item=QListWidgetItem(display_part_name(entry["label"])+("\nChoose a variant" if entry["kit"] else ""));item.setData(Qt.UserRole,{"catalogue_path":str(entry["path"]),"sha256":entry["sha256"],"kit":entry["kit"],"category":entry["category"]});self.decorate_item(item,entry["path"],entry["category"]);self.library.addItem(item)
        for key,(i,a) in loaded.items():
            if key in shown or not self.category_accepts(a.category):continue
            shown.add(key);label=self.asset_labels.get(key,a.path.stem.replace("_"," "))
            if re.fullmatch(r"[a-fA-F0-9]{32,64}",label):label="Applied "+a.category.replace("custom","attachment")
            item=QListWidgetItem(display_part_name(label));item.setData(Qt.UserRole,i);self.decorate_item(item,a.path,a.category);self.library.addItem(item)
            if a is select or (select is not None and self.asset_key(select)==key):self.library.setCurrentItem(item)
        self.empty_state.setVisible(self.library.count()==0);self.library.show()
        current=self.library.currentItem();self.library.blockSignals(False)
        if current:self.select_asset(current,None)
    def decorate_item(self,item,path,category):
        thumbnail=next((r.get("thumbnail") for r in self.catalogue if r["path"]==path and r["category"]==category),None)
        if thumbnail:
            item.setIcon(QIcon(rounded_thumbnail(thumbnail,82,56,8)));item.setData(Qt.UserRole+1,thumbnail)
        item.setToolTip(item.text())
    def hover_part(self,item):
        path=item.data(Qt.UserRole+1)
        if not path:self.hover_card.hide();return
        pix=rounded_thumbnail(path,360,240,15)
        if pix.isNull():self.hover_card.hide();return
        self.hover_card.setPixmap(pix)
        self.hover_card.adjustSize()
        pos=self.library.mapToGlobal(self.library.rect().topRight());self.hover_card.move(pos.x()+8,pos.y())
        self.hover_card.show()
    def eventFilter(self,obj,event):
        if obj is self.library.viewport() and event.type() in (QEvent.Leave,QEvent.Hide):self.hover_card.hide()
        return super().eventFilter(obj,event)
    def select_asset(self,item,_previous=None):
        self.hover_card.hide();self.validation_frame.hide();self._validated_custom=None
        if item is None:self.clear();return
        index=item.data(Qt.UserRole)
        if isinstance(index,dict) and "catalogue_path" in index:
            if index.get("kit"):
                self.clear();self.status.setText("This original is a multi-part kit. Choose an individual variant to place it.");return
            from addon_commit import sha
            try:
                if sha(index["catalogue_path"])!=index["sha256"]:raise ValueError("Local library part hash changed.")
                if not self.import_asset(index["catalogue_path"],index.get("category")):self.clear();self.status.setText("Part unavailable; previous applied part restored.")
            except (OSError,ValueError) as exc:self.clear();self.status.setText(str(exc))
            return
        if not isinstance(index,int) or not 0<=index<len(self.assets):self.clear();return
        if not self.category_accepts(self.assets[index].category):self.clear();return
        self._gizmo_start=None;self._gizmo_undo=None;self._gizmo_residual=0.;self.undo_gizmo_btn.setEnabled(False);self.asset=self.assets[index];self.steering_guided=False;self._mount_auto=False;self._set_active(True)
        self.preview_name.setText("PREVIEWING  ·  "+item.text());self.preview_name.show()
        with QSignalBlocker(self.wheel_axis):self.wheel_axis.setCurrentIndex(0)
        with QSignalBlocker(self.wheel_flip):self.wheel_flip.setChecked(False)
        with QSignalBlocker(self.orientation_toggle):self.orientation_toggle.setChecked(False)
        self.sync_orientation_controls();self.set_gizmo_mode("move")
        self.wheel_options.setVisible(self.asset.category in ("wheel","rim","tire"))
        panel=self.asset.category in ("spoiler","bonnet","custom");self.reset_spin_settings(panel);self.mount_options.setVisible(panel);self.remove_btn.setVisible(any(r.get("category")==self.asset.category and r.get("preview_only") is False for r in getattr(self.studio,"_addon_placements",[])))
        self.remove_btn.setText("Remove applied add-on" if panel or self.asset.category in ("steering","custom","seat") else "Remove applied wheel set")
        if panel:
            self.mount_group.clear()
            if self.asset.category!="custom":self.mount_group.addItem("Choose a mount…",None)
            self.mount_group.addItem("Fixed body","body");self.check_mount_btn.setVisible(self.asset.category!="custom")
            roles=("bonnet",) if self.asset.category=="bonnet" else ("boot","hatch")
            if self.asset.category=="custom":
                from addon_commit import custom_mount_target
                for name,g in self.studio.review_motion_groups.items():
                    try:target=custom_mount_target(self.studio,name)
                    except ValueError:continue
                    self.mount_group.addItem(name,name)
            else:
                for name,g in self.studio.review_motion_groups.items():
                    if g.get("role") in roles and self.studio.decisions.get(name) is True:self.mount_group.addItem("Moving "+name,name)
                self.mount_group.setCurrentIndex(0)
        if self.asset.category=="spoiler":self.confirm_btn.setText("Apply spoiler / replace previous")
        elif self.asset.category in ("wheel","rim","tire"):self.confirm_btn.setText("Apply to all four")
        elif self.asset.category=="custom":self.confirm_btn.setText("Attach to selected part")
        else:self.confirm_btn.setText("Apply part")
        self.reset()
        if self.asset.category in ("steering","spoiler","bonnet"):self.suggest()
        elif self.asset.category=="seat":self.status.setText("Added seat: fixed to body. Position it manually; original seats and donor occupant positions stay unchanged.");self.confirm_btn.setText("Apply added seat");self.details_toggle.setChecked(True);self.suggest_btn.hide()
        elif self.asset.category=="custom":self.status.setText("Decorative attachment starts above the car. Position manually and choose a confirmed mount; inherits that part’s existing motion.");self.details_toggle.setChecked(True);self.suggest_btn.hide()
    def spin_settings(self):
        from addon_commit import normalize_spin
        if self.asset is None:return None
        mode=self.spin_mode.currentData()
        return normalize_spin({"mode":mode,"axis":self.spin_axis.currentData(),"direction":self.spin_direction.currentData(),
                               "pivot_offset":[c.value() for c in self.spin_pivot],"rpm":self.spin_rpm.value(),
                               "wheel":self.spin_wheel.currentData(),"ratio":self.spin_ratio.value()},self.asset.category)
    def reset_spin_settings(self,eligible):
        self._spin_resetting=True
        try:
            setting=None
            if eligible:
                from addon_commit import committed,normalize_spin
                key=self.asset_key(self.asset)
                record=next((r for r in committed(getattr(self.studio,"_addon_placements",[])) if (r["category"],r["asset_sha256"])==key),None)
                if record:setting=normalize_spin(record.get("spin"),self.asset.category)
            setting=setting or {"mode":"disabled"}
            for control,value in ((self.spin_mode,setting["mode"]),(self.spin_axis,setting.get("axis","y")),(self.spin_direction,setting.get("direction",1)),(self.spin_wheel,setting.get("wheel","lf"))):
                with QSignalBlocker(control):control.setCurrentIndex(control.findData(value))
            for control,value in zip(self.spin_pivot,setting.get("pivot_offset",[0,0,0])):control.setValue(value)
            self.spin_rpm.setValue(setting.get("rpm",60));self.spin_ratio.setValue(setting.get("ratio",1));self.spin_angle.setValue(0)
            self.spin_panel.setVisible(eligible)
        finally:self._spin_resetting=False
        self.spin_preview_changed(redraw=False)
    def spin_preview_matrix(self):
        from addon_commit import spin_preview_matrix
        return spin_preview_matrix(self.matrix,self.asset.points,self.spin_settings(),self.spin_angle.value())
    def spin_preview_changed(self,*_,redraw=True):
        if getattr(self,"_spin_resetting",False):return
        mode=self.spin_mode.currentData();self.spin_params.setVisible(mode!="disabled")
        self.spin_rpm.setVisible(mode=="continuous");self.spin_wheel.setVisible(mode=="wheel");self.spin_ratio.setVisible(mode=="wheel")
        if redraw and self.asset is not None and self.matrix is not None and self.asset.category in ("custom","spoiler","bonnet"):
            try:self.on_preview(self.asset,self.spin_preview_matrix())
            except Exception as exc:self.status.setText("Rotation preview unavailable: "+str(exc))
    def mount_changed(self,*_):
        self._mount_auto=False
        if self.asset is None or self.asset.category not in ("custom","spoiler","bonnet"):return
        mount=self.mount_group.currentData()
        self.confirm_btn.setEnabled(self.matrix is not None and bool(mount))
        if mount:self.status.setText("Mount: "+self.mount_group.currentText()+". It will inherit only that reviewed part’s motion. Confirm placement to apply.")
        else:self.status.setText("Choose the actual mount or check mounting foot contact.")
        if self.matrix is not None:self.on_preview(self.asset,self.matrix)
    def check_mount_contact(self):
        if self.asset is None or self.asset.category not in ("spoiler","bonnet") or self.matrix is None:return
        from addon_mount_contact import studio_mount_contact
        try:result=studio_mount_contact(self.studio,self.asset,self.matrix)
        except (ValueError,IndexError,TypeError) as exc:result={"status":"manual","reason":"Mounting foot check unavailable: "+str(exc)}
        index=self.mount_group.findData(result.get("mount")) if result.get("status")=="suggested" else -1
        with QSignalBlocker(self.mount_group):self.mount_group.setCurrentIndex(index if index>=0 else 0)
        self._mount_auto=index>=0
        self.confirm_btn.setEnabled(index>=0)
        self.status.setText(result.get("reason","Choose a mount.")+(" Suggested: "+self.mount_group.currentText()+"." if index>=0 else ""))
        self.on_preview(self.asset,self.matrix)
    def reset(self):
        if self.asset is None:return
        center=np.asarray(getattr(self.studio,"review_model_center",[0,0,0]),float).copy()
        if self.asset.category in ("wheel","rim","tire"):
            # Offsets are relative to each detected hub, outward is mirrored
            # on opposite wheels. Scale 1.0 means match original envelope.
            for c,label in zip(self.position,("In / Out","Up / Down","Fore / Aft")):
                c.set_caption(label);c.spin.setRange(-2,2);c.slider.setRange(-2*c.unit,2*c.unit)
            self._values((0.,0.,0.),(0.,0.,0.),1.);self.update_preview();return
        for c,label,val in zip(self.position,("Left / Right","Up / Down","Fore / Aft"),center):
            c.set_caption(label);c.spin.setRange(float(val)-20,float(val)+20);c.slider.setRange(round((float(val)-20)*c.unit),round((float(val)+20)*c.unit))
        # Keep the default preview visible, not at an arbitrary remote world origin.
        if self.asset.category=="spoiler":
            _,wheels=_placement_input(self.studio)
            if "lr" in wheels and "rr" in wheels:center=(wheels["lr"]+wheels["rr"])/2+np.array([0.,.8,0.])
            else:center=center+np.array([0.,.6,0.])
        elif self.asset.category=="bonnet":center=center+np.array([0.,.6,0.])
        elif self.asset.category=="custom":
            body,_=_placement_input(self.studio);center[1]=float(np.max(body[:,1]))+.18
        extent=float(np.max(np.ptp(self.asset.points,axis=0)))
        target=.35 if self.asset.category=="steering" else .65 if self.asset.category in ("seat","bonnet") else 1.3
        scale=1. if extent<=target*2 else target/max(extent,1e-9)
        self._values(center,(0.,0.,0.),scale);self.update_preview()
    def _values(self,position,rotation,scale):
        for c,v in zip(self.position,position):c.setValue(v)
        for c,v in zip(self.rotation,rotation):c.setValue(v)
        self.scale.setValue(scale)
    def move_gizmo_axis(self,axis,delta):
        if self.asset is None or axis not in (0,1,2) or not math.isfinite(delta):return
        if self._gizmo_start is None:self._gizmo_start=("move",[c.value() for c in self.position]);self._gizmo_residual=0.
        c=self.position[axis];previous=c.value();desired=previous+float(delta)+self._gizmo_residual
        desired=min(c.spin.maximum(),max(c.spin.minimum(),desired));c.setValue(desired);applied=c.value()-previous;self._gizmo_residual=desired-c.value()
        if abs(applied)>0:
            view=getattr(self.studio,"view",None)
            if view is not None and view.addon_gizmo is not None:
                point=np.asarray(view.addon_gizmo,float).copy();point[axis]+=applied*view.addon_gizmo_factor*(view.addon_gizmo_x_sign if axis==0 else 1.);view.addon_gizmo=point;view.update()
            self.queue_preview()
    def rotate_gizmo_axis(self,axis,degrees):
        if self.asset is None or axis not in (0,1,2) or not math.isfinite(degrees) or self.gizmo_mode!="rotate":return
        if self.asset.category in WHEEL_KINDS and not self.orientation_toggle.isChecked():return
        if self._gizmo_start is None:self._gizmo_start=("rotate",[c.value() for c in self.rotation]);self._gizmo_residual=0.
        c=self.rotation[axis];previous=c.value();desired=previous+float(degrees)+self._gizmo_residual
        desired=(desired+180.)%360.-180.;c.setValue(desired);self._gizmo_residual=desired-c.value()
        if c.value()!=previous:self.queue_preview()
    def finish_gizmo_axis(self):
        if self._gizmo_start is not None:
            mode,before=self._gizmo_start;controls=self.rotation if mode=="rotate" else self.position
            if [c.value() for c in controls]!=before:self._gizmo_undo=self._gizmo_start;self.undo_gizmo_btn.setEnabled(True)
            self._gizmo_start=None;self._gizmo_residual=0.
        if self._preview_timer.isActive():self.update_preview()
    def undo_gizmo_move(self):
        if self.asset is None or self._gizmo_undo is None:return
        mode,values=self._gizmo_undo
        for c,value in zip(self.rotation if mode=="rotate" else self.position,values):c.setValue(value)
        self._gizmo_undo=None;self.undo_gizmo_btn.setEnabled(False);self.update_preview()
    def queue_preview(self,*_):
        if self.asset is not None:self._preview_timer.start()
    def update_preview(self,*_):
        self._preview_timer.stop()
        if self.asset is None:return
        try:
            if self.asset.category in ("wheel","rim","tire"):
                if self._wheel_targets is None:self._wheel_targets=wheel_targets(self.studio)
                payload=wheel_preview_payload(self.asset,self._wheel_targets,self.wheel_scope.currentData(),[c.value() for c in self.position],[c.value() for c in self.rotation],self.scale.value(),self.wheel_flip.isChecked(),self.wheel_axis.currentData())
                self.wheel_payload=payload;self.matrix=None
                if payload["matrices"]:self.on_preview(self.asset,payload)
                else:self.on_clear()
                self.confirm_btn.setEnabled(payload["confirmable"])
                self.status.setText(payload["reason"]+(" Original geometry is retained until verified." if not payload["confirmable"] else ""))
                return
            from addon_placement import manual_transform
            self.matrix=np.asarray(manual_transform(self.asset.points,[c.value() for c in self.position],[c.value() for c in self.rotation],self.scale.value()),float)
            if self.asset.category in ("spoiler","bonnet"):
                if self._mount_auto:
                    with QSignalBlocker(self.mount_group):self.mount_group.setCurrentIndex(0)
                    self._mount_auto=False;self.status.setText("Placement changed. Recheck mounting foot contact or choose a mount.")
                self.confirm_btn.setEnabled(bool(self.mount_group.currentData()))
            elif self.asset.category=="custom":self.confirm_btn.setEnabled(bool(self.mount_group.currentData()))
            elif self.asset.category=="seat":self.confirm_btn.setEnabled(True)
            self.on_preview(self.asset,self.spin_preview_matrix())
        except Exception as exc:self.matrix=None;self.wheel_payload=None;self.confirm_btn.setEnabled(False);self.on_clear();self.status.setText("Placement unavailable: "+str(exc))
    def suggest(self):
        if self.asset is None:return
        if self.asset.category in ("wheel","rim","tire"):
            self.reset();return
        try:result=self.suggest_asset(self.asset,self.studio)
        except Exception as exc:self.status.setText("Suggestion unavailable: "+str(exc));return
        self.status.setText(str(result.get("reason","Manual placement required."))+(" Existing integral spoiler is not removed." if self.asset.category=="spoiler" else ""))
        if result.get("status")!="suggested" or result.get("matrix") is None:self.details_toggle.setChecked(True);return
        if self.asset.category=="steering":self.steering_guided=True
        # The measured suggestion can use a different pivot (e.g. the feet of
        # a spoiler). Convert its exact matrix to manual controls at the asset
        # bounds centre; preserve the suggested matrix itself until edits.
        matrix=np.asarray(result["matrix"],float)
        if matrix.shape!=(4,4) or not np.isfinite(matrix).all():return
        scale=float(np.linalg.norm(matrix[:3,0]))
        if not scale>0:return
        rot=matrix[:3,:3]/scale
        y=math.asin(float(np.clip(-rot[2,0],-1,1)))
        if abs(math.cos(y))>1e-7:
            x=math.atan2(rot[2,1],rot[2,2]);z=math.atan2(rot[1,0],rot[0,0])
        else:
            x=0.;z=math.atan2(-rot[0,1],rot[1,1])
        center=(self.asset.points.min(0)+self.asset.points.max(0))*.5
        position=matrix[:3,:3]@center+matrix[:3,3]
        self._values(position,np.rad2deg([x,y,z]),scale)
        self.matrix=matrix;self.on_preview(self.asset,self.matrix)
        if self.asset.category in ("spoiler","bonnet"):self.check_mount_contact()
    def clear(self):
        self._preview_timer.stop();self._gizmo_start=None;self._gizmo_residual=0.;self._gizmo_undo=None;self.undo_gizmo_btn.setEnabled(False)
        self.asset=None;self.matrix=None;self.wheel_payload=None;self._set_active(False);self.spin_panel.hide();self.wheel_options.hide();self.mount_options.hide();self.remove_btn.hide();self.on_clear()
        self.library.blockSignals(True);self.library.clearSelection();self.library.setCurrentRow(-1);self.library.blockSignals(False)
        self.preview_name.hide();self.status.setText("Select a part to see it on the car.")
    def confirm(self):
        if self._preview_timer.isActive():self.update_preview()
        if self.asset is None:return
        expected=self.custom_hashes.get((str(self.asset.path),self.asset.category))
        if expected:
            from addon_commit import sha
            try:
                if sha(self.asset.path)!=expected:raise ValueError("The checked GLB changed. Import and validate it again.")
            except (OSError,ValueError) as exc:self.clear();self.status.setText(str(exc));return
        record={"asset_path":str(self.asset.path),"category":self.asset.category,"position":[c.value() for c in self.position],"rotation_degrees":[c.value() for c in self.rotation],"scale":self.scale.value(),"preview_only":True}
        if expected:record["asset_sha256_expected"]=expected
        if self.asset.category in ("wheel","rim","tire"):
            payload=self.wheel_payload
            if not payload or not payload["confirmable"]:return
            record.update(scope=payload["scope"],targets=payload["targets"],matrices={k:m.tolist() for k,m in payload["matrices"].items()},concealed_faces=payload["hide_faces"].tolist(),flip_face=self.wheel_flip.isChecked())
        else:
            if self.matrix is None:return
            record["matrix"]=self.matrix.tolist()
            spin=self.spin_settings()
            if spin is not None:record["spin"]=spin
            if self.asset.category=="steering":record["donor_guided"]=self.steering_guided
            if self.asset.category in ("spoiler","bonnet"):
                if not self.mount_group.currentData():return
                record["mount_group"]=self.mount_group.currentData()
            elif self.asset.category=="custom":record["mount_group"]=self.mount_group.currentData() or "body"
            elif self.asset.category=="seat":record["mount_group"]="body"
        try:
            committed=self.on_confirm(record)
            if committed and getattr(self.studio,"_addon_panel",None) is self:
                # The committed assembly uses the actual reviewed mount slot.
                # Fit steering owns a different draft and its own cleanup.
                self.on_clear()
                self.studio._addon_draft.set_gizmo_for_selection(self.asset,self.wheel_payload if self.asset.category in WHEEL_KINDS else self.matrix)
            if committed:self.preview_name.setText("APPLIED  ·  "+self.library.currentItem().text());self.remove_btn.show()
            self.status.setText("Add-on committed. Included in the fitted GLB using its existing vehicle binding; in-game verification pending." if committed else "Placement confirmed for this session only. Not included in native export.")
        except Exception as exc:self.status.setText("Could not commit placement: "+str(exc))
    def remove_committed(self):
        if self.asset is None or self.asset.category not in ("wheel","rim","tire","spoiler","bonnet","steering","custom","seat") or self.on_remove is None:return
        from addon_commit import sha
        self.on_remove(self.asset.category,WHEEL_CORNERS[self.wheel_scope.currentData()] if self.asset.category in ("wheel","rim","tire") else (sha(self.asset.path),) if self.asset.category=="custom" else ())
        self.clear();self.status.setText("Applied part removed. Original geometry is retained.")
    def cancel(self):
        self.clear();self.on_cancel()

class ViewportDraft:
    """Render a neutral temporary mesh on the existing Review viewport."""
    def __init__(self,studio):
        from viewport import Parts
        self.studio=studio;self.view=studio.view
        self.parts=self.view.parts;self.maps=studio.display_face_maps;self.lines=list(self.view.lines)
        self.focus=self.view.focus;self.shading=self.view.shading_mode;self.wire=self.view.wire
        self.center=np.asarray(studio.review_model_center,float);self.factor=float(studio.review_model_scale)
        self.current=None;self._assembly_cache={};self._filtered_cache={}
    def set_gizmo_for_selection(self,asset,matrix):
        if isinstance(matrix,dict):
            matrices=matrix.get("matrices",{})
            if not matrices:self.view.addon_gizmo=None;return
            corner="rf" if "rf" in matrices else next(iter(matrices));transform=np.asarray(matrices[corner],float)
            target=matrix.get("targets",{}).get(corner,{}).get("target_pivot");sign=1. if target is None or float(target[0])>=self.center[0] else -1.
        else:
            if matrix is None:self.view.addon_gizmo=None;return
            transform=np.asarray(matrix,float);sign=1.
        if transform.shape!=(4,4) or not np.isfinite(transform).all():self.view.addon_gizmo=None;return
        pivot=(asset.points.min(0)+asset.points.max(0))*.5
        self.view.addon_gizmo=(pivot@transform[:3,:3].T+transform[:3,3]-self.center)*self.factor;self.view.addon_gizmo_factor=self.factor;self.view.addon_gizmo_x_sign=sign
        panel=getattr(self.studio,"_addon_panel",None)
        if panel is not None:
            _,y,z=np.deg2rad([c.value() for c in panel.rotation]);cy,sy=np.cos(y),np.sin(y);cz,sz=np.cos(z),np.sin(z)
            ry=np.array([[cy,0,sy],[0,1,0],[-sy,0,cy]]);rz=np.array([[cz,-sz,0],[sz,cz,0],[0,0,1]])
            # Rz Ry Rx Euler controls: ring normals correspond to each exact
            # channel's current physical axis (no arbitrary world rotations).
            self.view.addon_rotation_basis=[rz@ry,rz,np.eye(3)];self.view.addon_gizmo_mode=panel.gizmo_mode
        self.view.update()
    def preview(self,asset,matrix):
        from viewport import Parts
        wheel=isinstance(matrix,dict);payload=matrix if wheel else None
        matrices=payload["matrices"] if wheel else {"part":np.asarray(matrix,float)}
        hide=np.asarray(payload["hide_faces"],dtype=np.int64) if wheel else np.empty(0,dtype=np.int64)
        from addon_commit import committed,review_preview
        records=committed(getattr(self.studio,"_addon_placements",[]))
        kind=asset.category
        from addon_commit import sha
        asset_digest=sha(asset.path) if kind=="custom" else None
        def conflict(r):
            other=r["category"]
            if kind=="custom":return other==kind and r["asset_sha256"]==asset_digest
            return other==kind or (kind in ("wheel","rim","tire") and other in ("wheel","rim","tire") and "wheel" in (kind,other))
        rest=[r for r in records if not conflict(r)]
        cache_key=json.dumps(rest,sort_keys=True)
        if cache_key not in self._assembly_cache:
            self._assembly_cache={cache_key:review_preview(self.studio,self.parts,self.maps,rest)}
        base,maps=self._assembly_cache[cache_key]
        from addon_commit import face_hash
        filter_key=(cache_key,face_hash(hide))
        shown=Parts();shown_maps=[]
        cached_filter=self._filtered_cache.get(filter_key)
        if cached_filter is not None:
            shown.extend(cached_filter[0]);shown_maps=list(cached_filter[1])
        elif len(hide):
            if len(base)!=len(maps):raise ValueError("Original review face map unavailable.")
            for part,ids in zip(base,maps):
                mid,mat,v,n,ix=part
                if not len(ids) and mid>=2_100_000:shown.append(part);shown_maps.append(ids);continue
                if len(ids)!=len(ix)//3:raise ValueError("Review geometry and face map differ.")
                keep=~np.isin(ids,hide)
                if keep.any():shown.append((mid,mat,v,n,ix.reshape(-1,3)[keep].ravel()));shown_maps.append(ids[keep])
        else:shown.extend(base);shown_maps=list(maps)
        if cached_filter is None:self._filtered_cache={filter_key:(tuple(shown),tuple(shown_maps))}
        # Drafts inherit only an actual reviewed display owner; no new
        # geometry is assigned to original face maps before Apply.
        from addon_commit import review_semantic_slot
        mesh_id=2_000_000
        panel=getattr(self.studio,"_addon_panel",None)
        mount=panel.mount_group.currentData() if panel is not None and hasattr(panel,"mount_group") else None
        for key,transform in matrices.items():
            group=payload.get("targets",{}).get(key,{}).get("target_group") if wheel else None
            material=review_semantic_slot(self.studio,asset.category,target_group=group,mount_group=mount)
            transform=np.asarray(transform,float)
            if transform.shape!=(4,4) or not np.isfinite(transform).all() or abs(np.linalg.det(transform[:3,:3]))<1e-12:raise ValueError("Invalid add-on placement matrix.")
            for _,_,v,n,ix in asset.parts:
                points=((v@transform[:3,:3].T+transform[:3,3])-self.center)*self.factor
                normals=n@np.linalg.inv(transform[:3,:3]);norm=np.linalg.norm(normals,axis=1,keepdims=True)
                normals=normals/np.maximum(norm,1e-12)
                shown.append((mesh_id,material,points.astype("f"),normals.astype("f"),ix));mesh_id+=1
        self.view.parts=shown;self.visible_original_maps=shown_maps
        self.view.lines=[];self.view.focus=None;self.view.wire=False;self.view.shading_mode=0
        self.current=(asset,payload if wheel else matrices["part"].copy());self.set_gizmo_for_selection(asset,payload if wheel else matrices["part"]);self.view.update()
    def clear(self):
        from addon_commit import review_preview
        try:
            self.view.parts,self.studio.display_face_maps=review_preview(self.studio,self.parts,self.maps)
        except Exception as exc:
            # Cleanup must never strand the Review UI because an old attachment
            # is missing. Retain the records for explicit recovery; use the
            # authoritative original viewport instead of a failed assembly.
            self.view.parts,self.studio.display_face_maps=self.parts,self.maps
            self.studio.review_guide.setText("Committed add-on needs review: "+str(exc))
        finally:
            self.view.lines=list(self.lines)
            self.view.focus=self.focus;self.view.wire=self.wire;self.view.shading_mode=self.shading;self.current=None;self.view.addon_gizmo=None;self.view.addon_drag=None;self.view.update()

class FitSteeringDraft:
    """A measured source placement transformed once into the existing Fit viewport."""
    def __init__(self,fit):
        self.fit=fit;self.view=fit.view;self.parts=self.view.parts
        self.lines=list(self.view.lines);self.focus=self.view.focus;self.current=None
    def preview(self,asset,matrix):
        from viewport import Parts
        from addon_commit import source_to_fit
        fitted=source_to_fit(self.fit)@np.asarray(matrix,float)
        if fitted.shape!=(4,4) or not np.isfinite(fitted).all():raise ValueError("Invalid donor steering placement.")
        shown=Parts()
        # Mat 2 is the verified source steering group in Fit; donor grip/hand
        # guides remain visible and the real original vehicle remains intact.
        confirmed=any(g.get("role")=="steering" and self.fit.studio.decisions.get(name) is True for name,g in self.fit.studio.review_motion_groups.items())
        shown.extend(p for p in self.parts if not (confirmed and p[1]==2 or p[0]>=2_300_000))
        for i,(_,_,v,n,ix) in enumerate(asset.parts):
            positions=((v@fitted[:3,:3].T+fitted[:3,3])-self.fit.center)*self.fit.factor
            normals=n@np.linalg.inv(fitted[:3,:3]);normals/=np.maximum(np.linalg.norm(normals,axis=1,keepdims=True),1e-12)
            shown.append((2_400_000+i,2,positions.astype("f"),normals.astype("f"),ix))
        self.view.parts=shown;self.view.lines=list(self.lines);self.view.focus=None;self.current=(asset,fitted);self.view.update()
    def clear(self):
        self.view.parts=self.parts;self.view.lines=list(self.lines);self.view.focus=self.focus;self.current=None;self.view.update()
