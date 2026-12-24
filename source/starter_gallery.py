"""Optional ready-made car collection; a single resident showroom and car selector."""
import hashlib,json,struct
import numpy as np
from pathlib import Path
from copy import deepcopy
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QCheckBox,QComboBox,QButtonGroup,QFileDialog,QMessageBox
from paint_gradient_ui import GradientControlsMixin
from studio import DonorFit
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QPushButton,QLabel,QListWidget,QListWidgetItem
from portable_runtime import resource_root,data_root

def _sha(path):
    with path.open("rb") as stream:return hashlib.file_digest(stream,"sha256").hexdigest()

def catalogue():
    root=resource_root()/"starter-cars"
    p=root/"catalogue.json"
    if not p.is_file():return []
    data=json.loads(p.read_text(encoding="utf-8"))
    if data.get("schema")!=1:raise ValueError("Unsupported starter library")
    rows=[]
    for row in data.get("cars",[]):
        item=dict(row)
        for name in ("model","preview","project"):
            file=(root/row[name]).resolve()
            if not file.is_relative_to(root.resolve()) or not file.is_file():raise ValueError("Incomplete starter library: "+row["name"])
            item[name+"_path"]=file
        rows.append(item)
    return rows

def prepare_showroom(rows,mode):
    # Build the room exactly once, using the same Paint garage renderer.
    # Preload the three preview cars into coincident podium slots. Switching
    # changes ONLY visibility, never doc/blob/part identity or GPU buffers.
    from garage_full_cache import Parts,append_cached_workshop
    from garage_performance import append_performance_workshop
    from garage_installed import append_installed_cars
    from garage_optional import ASSET_ERRORS
    doc={"buffers":[{"byteLength":0}],"materials":[]};parts=Parts();top=-.48
    try:blob,groups=append_cached_workshop(doc,b"",parts,0.,0.,top,(1.6,3.1),annex=True,lift_count=4,garage_mode=mode)
    except ASSET_ERRORS as exc:
        print("Collection showroom fallback:",exc,flush=True)
        doc={"buffers":[{"byteLength":0}],"materials":[]};parts=Parts()
        blob,groups=append_performance_workshop(doc,b"",parts,0.,0.,top,(1.6,3.1),lift_count=4)
    slots=[dict(x=0.,z=0.,y=top,width=4.2,length=5.5,height=3.,orientation=0) for _ in rows]
    entries=[dict(bay=i,id=row["id"],name=row["name"],preview_path=row["preview_path"],preview_sha256=row["preview_sha256"]) for i,row in enumerate(rows)]
    blob,ids,status=append_installed_cars(doc,blob,parts,entries,slots)
    from paint_choice import fitted_rubber_slots,fitted_rubber_material
    for row,item in zip(rows,status):
        if not item.get("visible"):continue
        local=glb_document(row["preview_path"])
        offset=item["material_offset"]
        mapped=doc["materials"][offset:offset+item["material_count"]]
        for slot in fitted_rubber_slots(local):
            if slot<len(mapped):
                doc["materials"][offset+slot]=fitted_rubber_material(mapped,slot)
    visible=[set(item.get("mesh_ids",[])) for item in status]
    return doc,blob,parts,groups,visible,status

def project_record(row,paint=None):
    for key in ("model","project"):
        if _sha(row[key+"_path"])!=row[key+"_sha256"]:raise ValueError("Starter car files changed unexpectedly")
    record=json.loads(row["project_path"].read_text(encoding="utf-8"))
    record["source"]=str(row["model_path"])
    if "fit" in record:record["fit"]["source"]=str(row["model_path"])
    if paint is not None:record["fit"]["paint"]=deepcopy(paint)
    return record

def materialize_project(row,paint=None):
    record=project_record(row,paint)
    dest=data_root()/"temp"/("starter-"+row["id"]+".sav-project.json")
    dest.parent.mkdir(exist_ok=True,parents=True)
    dest.write_text(json.dumps(record),encoding="utf-8")
    return dest

def glb_document(path):
    with path.open("rb") as f:
        magic,version,total=struct.unpack("<4sII",f.read(12));n,kind=struct.unpack("<II",f.read(8))
        if magic!=b"glTF" or version!=2 or kind!=0x4e4f534a:raise ValueError("Invalid starter GLB")
        return json.loads(f.read(n))

class StarterGallery(QWidget,GradientControlsMixin):
    def __init__(self,studio,rows):
        super().__init__(studio);self.studio=studio;self.rows=rows;self.ready=False;self.selected=-1;self.loaded_mode=None
        self.paint_mode=True;self.control_mode=studio.control_mode;self.paint_extra={"secondary":{},"interior":{}}
        self.source_docs=[glb_document(row["model_path"]) for row in rows];self.preview_docs=[glb_document(row["preview_path"]) for row in rows]
        self.records=[project_record(row)["fit"]["paint"] for row in rows]
        for src,preview in zip(self.source_docs,self.preview_docs):
            if [m.get("name") for m in src["materials"]]!=[m.get("name") for m in preview["materials"]][:len(src["materials"])]:
                raise ValueError("Starter paint material IDs don't match fitted preview")
        from studio import FitView,ShowroomStage
        self.view=FitView();self.view.perspective=True;self.view.target=np.array([0.,.14,0.]);self.view.yaw=142.;self.view.pitch=8.;self.view.distance=4.25
        self.stage=ShowroomStage(self.view);self.showroom_stage=self.stage;layout=QVBoxLayout(self);layout.setContentsMargins(8,4,8,4);layout.addWidget(self.stage,1)
        title=self.stage.card("title");tl=QVBoxLayout(title);tl.addWidget(QLabel("SAV CATALOG / PAINT"));heading=QLabel("Look & finish");heading.setObjectName("showroomHeading");tl.addWidget(heading)
        left=self.stage.card("nav");left.setProperty("starterCollection",True);ll=QVBoxLayout(left);ll.setContentsMargins(12,10,12,10);ll.setSpacing(8)
        caption=QLabel("SAV CATALOG");caption.setObjectName("showroomEyebrow");ll.addWidget(caption)
        self.list=QListWidget();self.list.setFixedHeight(240);self.list.setWordWrap(True);self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list.setStyleSheet("QListWidget{background:#17131f;border:1px solid #3e304d;border-radius:9px;padding:4px;outline:none;} QListWidget::item{min-height:36px;padding:8px 7px;margin:3px 0;border:1px solid transparent;border-radius:7px;} QListWidget::item:selected{background:#5e3485;border:1px solid #a76ad0;color:white;} QListWidget::item:hover{background:#39264d;}")
        ll.addWidget(self.list)
        for row in rows:
            item=QListWidgetItem(row["name"]);item.setToolTip(row["status"]);self.list.addItem(item)
        self.list.currentRowChanged.connect(self.select)
        back=QPushButton("Back to SAV Catalog");back.setObjectName("stepButton");back.clicked.connect(studio.show_finished_cars);ll.addWidget(back)
        right=self.stage.card("paint");rl=QVBoxLayout(right);rl.setContentsMargins(16,12,16,12);rl.setSpacing(7)
        self.name=QLabel("Select a car");self.name.setObjectName("showroomColour");rl.addWidget(self.name)
        self.status=QLabel("Preparing showroom...");self.status.setWordWrap(True);rl.addWidget(self.status)
        layer=QHBoxLayout();rl.addLayout(layer);self.paint_layer_group=QButtonGroup(self);self.paint_layer_group.setExclusive(True);self.paint_layer_buttons={}
        for key,name in (("primary","Primary"),("secondary","Secondary"),("interior","Interior Trim")):
            button=QPushButton(name);button.setObjectName("modeToggle");button.setCheckable(True);self.paint_layer_group.addButton(button);layer.addWidget(button,1);self.paint_layer_buttons[key]=button
            button.clicked.connect(lambda _,k=key:self.select_paint_layer(k))
        body=QHBoxLayout();rl.addLayout(body);colour=QVBoxLayout();finish=QVBoxLayout();body.addLayout(colour,3);body.addLayout(finish,2)
        self.paint_status=QLabel("Original colour");self.paint_status.setObjectName("showroomColour");colour.addWidget(self.paint_status)
        chips=QHBoxLayout();colour.addLayout(chips);self.paint_swatch_buttons={}
        for name,cl in (("Yellow","#d8b820"),("Blue","#398fbc"),("White","#e3e0dd"),("Purple","#694995"),("Pink","#e5a4cf"),("Graphite","#53545e"),("Black","#171717")):
            b=QPushButton("");b.setCheckable(True);b.setFixedSize(29,29);b.setToolTip(name);b.setAccessibleName(name);b.clicked.connect(lambda _,c=cl:self.set_paint(QColor(c)));chips.addWidget(b);self.paint_swatch_buttons[cl]=(b,name)
        chips.addStretch(1)
        actions=QHBoxLayout();colour.addLayout(actions)
        for label,handler in (("Custom",self.choose_paint),("Original",self.reset_paint)):
            b=QPushButton(label);b.setObjectName("stepButton");b.clicked.connect(handler);actions.addWidget(b)
        self.paint_surface_button=QPushButton("Choose paint materials");self.paint_surface_button.setObjectName("stepButton");self.paint_surface_button.clicked.connect(self.choose_paint_materials);colour.addWidget(self.paint_surface_button)
        self.paint_solid_box=QCheckBox("Keep original graphics (tint)");self.paint_solid_box.toggled.connect(self.change_solid_paint);colour.addWidget(self.paint_solid_box)
        self.add_gradient_ui(colour,rl);rl.addWidget(self.gradient_panel)
        self.finish_picker=QComboBox(self);self.finish_picker.addItems(["Original","Matte","Gloss"]);self.finish_picker.hide()
        self.paint_list=QListWidget(self);self.paint_list.hide()
        self.finish_chips={};self.finish_chip_group=QButtonGroup(self);self.finish_chip_group.setExclusive(True)
        finish.addWidget(QLabel("Finish"));fr=QHBoxLayout();finish.addLayout(fr)
        for name in ("Matte","Gloss"):
            b=QPushButton(name);b.setObjectName("finishChip");b.setCheckable(True);self.finish_chip_group.addButton(b);b.clicked.connect(lambda _,n=name:self.change_finish(n));self.finish_chips[name]=b;fr.addWidget(b)
        bar=QHBoxLayout();finish.addLayout(bar)
        for label,step in (("Rotate left",-10),("Rotate right",10)):
            button=QPushButton(label);button.setObjectName("stepButton");button.setAutoRepeat(True);button.clicked.connect(lambda _,d=step:self.rotate(d));bar.addWidget(button,1)
        from paint_rotation_keys import PaintRotationKeys
        self.paint_rotation_keys=PaintRotationKeys(self,lambda:self.ready,self.rotate,3.)
        key_hint=QLabel("A / D rotate");key_hint.setObjectName("stepHint");finish.addWidget(key_hint)
        reset_view=QPushButton("Reset view");reset_view.setObjectName("stepButton");reset_view.clicked.connect(self.reset_camera);finish.addWidget(reset_view)
        finish.addStretch(1)
        self.use=QPushButton("Next: Export / Install");self.use.setObjectName("primary");self.use.setEnabled(False);self.use.clicked.connect(self.open_selected);rl.addWidget(self.use)
        self.stage.set_paint(True)
    def load(self,force=False):
        mode=self.studio.garage_mode
        if self.ready and self.loaded_mode==mode and not force:return
        from studio import load_with_progress
        from automotive import plan
        if self.selected>=0:self.records[self.selected]=self.paint_record()
        chosen=max(0,self.selected)
        doc,blob,parts,groups,visible,status=load_with_progress(self,"Loading the showroom and its ready-made cars...",lambda:prepare_showroom(self.rows,mode),title="Preparing car collection")
        self.visible,self.preview_status=visible,status
        self.materials=[deepcopy(doc["materials"][row["material_offset"]:row["material_offset"]+row["material_count"]]) if row.get("visible") else [] for row in status]
        self.axes=[]
        for i,active in enumerate(visible):
            ranges=[(float(v[ix,2].min()),float(v[ix,2].max())) for mid,mat,v,n,ix in parts if mid in active and len(ix)]
            lo=min((v[0] for v in ranges),default=-1.);hi=max((v[1] for v in ranges),default=1.)
            nodes={n.get("name"):n.get("translation",[0,0,0])[2] for n in self.preview_docs[i].get("nodes",[])}
            front=np.mean([nodes.get(k,0) for k in ("wheel_lf","wheel_rf")]);rear=np.mean([nodes.get(k,0) for k in ("wheel_lr","wheel_rr")])
            self.axes.append((hi,lo) if front>rear else (lo,hi))
        self.view.set_source(self.rows[0]["preview_path"],doc,blob);self.view.parts=parts;self.view.rows=plan(doc);self.view.garage_groups=groups
        self.view.garage_center=(0.,0.);self.view.garage_floor_y=-.48-__import__("garage_floor").FLOOR_DROP;self.view.garage_platform_y=-.482
        self.view.garage_lift_count=4;self.view.garage_annex=True;self.view.clean_shell=False
        self.view.paint_turntable_enabled=True
        # set_source may reset the camera using the full workshop bounds.
        # Set the exact ordinary Paint podium pose only after installing the
        # room/parts. Do not touch the fixed pose when switching vehicles.
        self.reset_camera();self.view.set_showroom_lock(True)
        self.loaded_mode=mode;self.ready=True;self.selected=-1;self.list.blockSignals(True);self.list.setCurrentRow(chosen);self.list.blockSignals(False);self.select(chosen)
        if mode=="complex" and "performance" in groups:self.status.setText("Detailed room unavailable; performance room shown")
    def select(self,index):
        if not self.ready or not 0<=index<len(self.rows):return
        if self.selected>=0:
            self.gradient_refresh_timer.stop();self.records[self.selected]=self.paint_record()
        self.selected=index;active=self.visible[index];self.control_mode=self.studio.control_mode
        self.view.showroom_hidden_vehicle_ids=frozenset(set().union(*self.visible)-active);self.view.hidden=set(self.view.showroom_hidden_vehicle_ids)
        self.view.paint_turntable_ids=frozenset(active)
        self.name.setText(self.rows[index]["name"]);self.status.setText(self.rows[index]["status"] if active else self.preview_status[index]["status"])
        self.source_doc=self.source_docs[index];record=self.records[index]
        self.suggested_paint_layers={k:list((record if k=="primary" else record.get(k,{})).get("materials",[])) for k in ("primary","secondary","interior")}
        self._restore_paint_record(record);self.use.setEnabled(bool(active));self.refresh()
    def refresh(self,*_):
        if self.selected<0 or not self.ready:return
        from paint_choice import apply
        from automotive import classify
        index=self.selected;status=self.preview_status[index];paint=self.paint_record();self.records[index]=paint
        if not status.get("visible"):return
        old=self.materials[index];doc={"materials":deepcopy(old)};apply(doc,paint,preview=True)
        offset=status["material_offset"]
        for local,material in enumerate(doc["materials"]):
            i=offset+local
            if self.view.doc["materials"][i]!=material:
                self.view.doc["materials"][i]=material
                self.view.rows[i]=classify(material,self.view.rows[i].get("meshes",()))
        self.view.paint_gradient_axis=self.axes[index] if any(x.get("gradient") and x.get("materials") for x in (paint,paint["secondary"])) else None
        self.view.update()
    def reset_camera(self):
        eye,target=DonorFit._showroom_pose(self,False)
        DonorFit._set_showroom_pose(self,eye,target)
    def rotate(self,step):
        if self.ready:self.view.paint_turntable_angle=(self.view.paint_turntable_angle+step)%360.;self.view.update()
    def open_selected(self):
        if self.selected>=0:self.studio.open_starter_paint(self.rows[self.selected],self.paint_record(),target="install")
    def save_project(self):
        from sav_dialogs import message
        if self.selected<0:return
        row=self.rows[self.selected];path,_=QFileDialog.getSaveFileName(self,"Save ready-made car project",str(Path.home()/(row["name"]+".sav-project.json")),"SAV project (*.sav-project.json)")
        if not path:return
        record=project_record(row,self.paint_record());record["starter_id"]=row["id"];record["starter_model_sha256"]=row["model_sha256"];record["source"]="model.glb";record["fit"]["source"]="model.glb"
        Path(path).write_text(json.dumps(record,indent=2),encoding="utf-8");message(self,"Project saved",str(path),kind="information")

# Use the same paint commands and validation as ordinary Paint, with the
# collection's resident material refresh and per-car recipe state.
for _name in ("_paint_layer_values","_change_layer_values","_sync_paint_layer_controls","select_paint_layer","choose_paint_materials","choose_paint","set_paint","change_finish","change_solid_paint","reset_paint","paint_record","_restore_paint_record"):
    setattr(StarterGallery,_name,getattr(DonorFit,_name))
