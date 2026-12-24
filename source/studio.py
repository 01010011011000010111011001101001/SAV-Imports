"""SAV Imports Studio: local offline inspection UI (GPL-3.0-only integration)."""
from pathlib import Path
import os, sys, json, math, re, traceback, subprocess, time, struct, unicodedata
from portable_runtime import resource_root,data_root,worker_args
from portable_user_resources import get_path,require_path,donor_entries,FIELDS,resource_status,set_path,detect_selected_root,donor_matches_filter
HOME=resource_root();DATA=data_root()
BRAND_ICON=HOME/"assets"/"branding"/"sav-imports.ico"
BRAND_MARK=HOME/"assets"/"branding"/"sav-imports.png"
# Keep this application's state and temporary outputs inside the requested folder.
(DATA/"state").mkdir(exist_ok=True)
(DATA/"temp").mkdir(exist_ok=True)
import tempfile
tempfile.tempdir=str(DATA/"temp")
from PySide6.QtCore import Qt, Signal, QTimer, QEvent, QObject, QPoint, QRect, QRectF, QPropertyAnimation, QVariantAnimation, QEasingCurve, QSignalBlocker
from PySide6.QtGui import QFont,QFontDatabase,QSurfaceFormat, QMatrix4x4, QShortcut, QKeySequence, QColor, QIcon, QPixmap, QPainter, QPainterPath
from PySide6.QtWidgets import *
from sav_loading import StartupSplash, LoadingPanel
from sav_dialogs import message as sav_message, choose_colour as sav_choose_colour, apply_rounded_window
def _startup_application():
    fmt=QSurfaceFormat();fmt.setVersion(2,1);fmt.setProfile(QSurfaceFormat.CompatibilityProfile);fmt.setDepthBufferSize(24);fmt.setStencilBufferSize(8);fmt.setSamples(4);QSurfaceFormat.setDefaultFormat(fmt)
    if QApplication.instance() is None:QApplication.setAttribute(Qt.AA_ShareOpenGLContexts,True)
    app=QApplication.instance() or QApplication(sys.argv)
    if BRAND_ICON.is_file():app.setWindowIcon(QIcon(str(BRAND_ICON)))
    # In the frozen EXE a bootloader splash is already visible. Keep one
    # window until Studio is ready, then close it; source runs retain Qt splash.
    try:
        import pyi_splash
        if not pyi_splash.is_alive():raise RuntimeError("No bootloader splash")
        class BootSplash:
            def stage(self,done,label):pyi_splash.update_text("SAV:"+str(label))
            def finish(self,window):
                QApplication.processEvents()
                pyi_splash.close()
        splash=BootSplash()
    except (ImportError,RuntimeError,ConnectionError):
        splash=StartupSplash(BRAND_MARK);splash.show()
    splash.stage(1,"Loading core tools and graphics")
    return app,splash
_startup_app,_startup_splash=_startup_application() if __name__=="__main__" else (None,None)
from sav_imports import FORGE, Drawable, standalone, read_resource, part_name, VIRTUAL, PHYSICAL, u, native
sys.path.insert(0,str(FORGE/"studio"))
import numpy as np
from OpenGL.GL import *
from viewport import View, scene, Parts
from glb_geometry import read_geometry_source
from position_buffer import AXES
from part_detection import detect, scene_candidates, native_candidates, mesh_candidate
from geometry_candidates import geometry_islands, smart_groups
from review_geometry_edits import GeometryEditsMixin,DELETED,deletion_mask,face_ownership,visible_original,hide_deleted_in_fit
import colorsys
import argparse



GARAGE_SETTINGS=DATA/"state"/"garage-settings.json"
GARAGE_MODES={"performance":("Performance Garage","Floor, podium, parking lifts and cars only. No detailed building or equipment; lighter on your PC."),
              "complex":("Complex Garage","The full photoreal workshop with building, lights, detailed equipment, podium, lifts and cars. Uses more graphics memory.")}
def read_garage_preference(path=None):
    try:
        value=json.loads(Path(path or GARAGE_SETTINGS).read_text(encoding="utf8")).get("garage_mode")
        return value if value in GARAGE_MODES else None
    except (OSError,ValueError,TypeError):return None
def write_garage_preference(mode,path=None):
    if mode not in GARAGE_MODES:raise ValueError("Invalid garage mode")
    path=Path(path or GARAGE_SETTINGS);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_name(path.name+f".{os.getpid()}.tmp")
    temp.write_text(json.dumps({"garage_mode":mode},indent=2),encoding="utf8");os.replace(temp,path)

def review_path(source):
    import hashlib
    key=hashlib.sha256(os.path.normcase(str(Path(source).resolve())).encode("utf-8")).hexdigest()[:20]
    folder=DATA/"reviews";folder.mkdir(exist_ok=True)
    return folder/(key+".json")

def load_review(source):
    path=review_path(source)
    if path.exists():return json.loads(path.read_text(encoding="utf-8"))
    legacy=DATA/"part-review.json"
    if legacy.exists():
        data=json.loads(legacy.read_text(encoding="utf-8"))
        if Path(data.get("source","")).resolve()==Path(source).resolve():
            path.write_text(json.dumps(data,indent=2),encoding="utf-8");return data
    return {}

def comparison_floor_reference(anchors,floor):
    """Common axle-centre and median tyre contact, in native donor-local metres."""
    wheels=np.asarray([anchors[k] for k in ("wheel_lf","wheel_rf","wheel_lr","wheel_rr")],float)
    ref=wheels.mean(0);ref[1]=float(np.median(floor));return ref

# Movement review colours are visual only; do not use these to assign faces.
REVIEW_COLOURS={"wheel":(.33,.66,.17,1.),"door":(.93,.18,.48,1.),
    "sliding-window candidate":(.22,.40,.98,1.),"bonnet":(.96,.40,.12,1.),
    "boot":(.57,.25,.88,1.),"hatch":(.57,.25,.88,1.),"steering":(.62,.29,.16,1.)}
REVIEW_STATIC=(.32,.34,.38,1.)
REVIEW_OTHER=(.62,.64,.70,1.)
def review_colour(role):
    return REVIEW_COLOURS.get(role,REVIEW_OTHER if role not in ("body","geometry island / review","") else REVIEW_STATIC)

def review_glass_display(parts,maps,glass_owner):
    """Display-only split. Keep the source triangle ids and owner array intact."""
    result=Parts(); mapping=[]
    for (mesh,mat,v,n,ix),ids in zip(parts,maps):
        tags=glass_owner[ids]
        if not np.any(tags>=0):
            result.append((mesh,mat,v,n,ix));mapping.append(ids);continue
        tri=ix.reshape(-1,3)
        for tag in np.unique(tags):
            mask=tags==tag
            result.append((mesh,int(tag)+1 if tag>=0 else mat,v,n,tri[mask].ravel()))
            mapping.append(ids[mask])
    return result,mapping

def review_part_label(role):
    return {"door":"door","steering":"steering wheel","bonnet":"bonnet","boot":"boot","hatch":"hatch","wheel":"wheel"}.get(role,"part")

def save_review(source,data):
    path=review_path(source);tmp=path.with_name(path.stem+"-"+str(os.getpid())+".tmp")
    existing=load_review(source)
    existing.update(data)
    tmp.write_text(json.dumps(existing,indent=2),encoding="utf-8");os.replace(tmp,path)

def load_with_progress(parent,label,job,*,title="Loading",reports_progress=False,hold=False):
    """Give active model work priority over speculative showroom reads."""
    warm=getattr(parent.window(),"_garage_preload",None)
    if warm is not None:warm.pause()
    try:return _load_with_progress(parent,label,job,title=title,reports_progress=reports_progress,hold=hold)
    finally:
        if warm is not None:warm.resume()

def _load_with_progress(parent,label,job,*,title="Loading",reports_progress=False,hold=False):
    """CPU-only work; queued stage reports are consumed on the GUI thread."""
    from concurrent.futures import ThreadPoolExecutor
    from queue import SimpleQueue,Empty
    from PySide6.QtCore import QEventLoop
    dialog=LoadingPanel(parent,BRAND_MARK,label,title)
    loop=QEventLoop();timer=QTimer(dialog);timer.setInterval(50)
    started=time.monotonic();messages=SimpleQueue()
    def report(done,total,stage):messages.put((done,total,stage))
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(job,report) if reports_progress else pool.submit(job)
        def poll():
            while True:
                try:dialog.progress(*messages.get_nowait())
                except Empty:break
            dialog.elapsed(time.monotonic()-started)
            if future.done():loop.quit()
        timer.timeout.connect(poll);dialog.show();QApplication.processEvents();timer.start()
        if not future.done():loop.exec()
        poll();timer.stop()
        try:result=future.result()
        except Exception:
            dialog.hide();dialog.deleteLater();raise
        if hold:
            dialog.current.setText("Preparing graphics and drawing the first frame")
            dialog.bar.setRange(0,0);dialog.note.setText("CPU scene complete | waiting for graphics")
            dialog.repaint();return result,dialog
        dialog.hide();dialog.deleteLater();return result

def _finish_showroom_loading(dialog,view):
    """Keep the branded loader until the renderer confirms a real complete frame."""
    finished=False;timer=QTimer(dialog);timer.setInterval(125);start=time.monotonic();last_change=start;last_status=None
    def finish():
        nonlocal finished
        if finished:return
        finished=True;timer.stop()
        try:view.frameSwapped.disconnect(on_frame)
        except (AttributeError,RuntimeError,TypeError):pass
        dialog.hide();dialog.deleteLater()
    def on_frame():
        renderer=getattr(view,"renderer",None)
        ready=getattr(renderer,"workshop_ready",None)
        try:
            if ready is not None and not ready(view):return
        except Exception as exc:print("Workshop readiness query:",exc,flush=True)
        finish()
    def poll():
        nonlocal last_change,last_status
        now=time.monotonic();renderer=getattr(view,"renderer",None);status=getattr(renderer,"workshop_upload_status",None)
        if status is not None:
            try:
                done,total,label=status()
                value=(done,total,label)
                if value!=last_status:last_status=value;last_change=now
                if int(total)>0:
                    dialog.progress(int(done),int(total),str(label));dialog.note.setText("Graphics preparation | "+str(label))
                else:dialog.bar.setRange(0,0);dialog.current.setText(str(label))
            except Exception as exc:print("Workshop GPU progress:",exc,flush=True)
        # No fake 15-second completion while actual graphics are still loading.
        # A hidden/invalid context or stalled renderer must not trap the user.
        if now-start>15. and (not view.isVisible() or renderer is None):
            print("Workshop loading panel closed because no view is rendering",flush=True);finish()
        elif now-last_change>120.:
            print("Workshop loading panel released after no graphics progress",flush=True);finish()
    if not hasattr(view,"frameSwapped"):
        finish();return
    view.frameSwapped.connect(on_frame);timer.timeout.connect(poll);timer.start()

def classify(name):
    n=name.lower().replace("-","_").replace(" ","_")
    if "gullwing" in n: return "door"
    if "light_bar" in n or "brake_bar" in n or "rear_bar" in n or "sav02" in n or "sav_02" in n: return "rear light bar"
    if "wing" in n: return "flight wing"
    if "wheel" in n or "tire" in n or "tyre" in n: return "wheel"
    if "door" in n: return "door"
    if "hood" in n or "bonnet" in n: return "hood"
    if "seat" in n or "occupant" in n: return "seat"
    if "boot" in n or "trunk" in n: return "trunk"
    return "body"

def native_mesh(f,record):
    ptr,mat,bb,bone=record; g=ptr-VIRTUAL; vb=f.ptr(g+8); decl=f.ptr(vb+64); ib=f.ptr(f.ptr(g+64))
    p=f.p; po=u(f.v,vb+24)-PHYSICAL; io=u(f.v,ib+24)-PHYSICAL
    axis=struct.unpack_from("<I",p,po+108)[0]; lower=np.array(struct.unpack_from("<3f",p,po+96)); step=np.array(struct.unpack_from("<3f",p,po+112))
    off=(struct.unpack_from("<I",p,po)[0]>>8)*2; nv=u(f.v,decl+312)>>10
    j,k=np.frombuffer(p,dtype="<u4",count=nv*2,offset=po+off).reshape(-1,2).T
    vals=np.stack((j>>8,((k&65535)<<8)|(j&255),k>>16),axis=1)
    v=np.empty((nv,3),dtype="f"); v[:,AXES[axis]]=lower+step*vals
    groups,nf,_=struct.unpack_from("<III",p,io); groups &= 0x7fffffff
    tb=io+12+16*groups; mb=tb+nf*4; faces=[]
    for at in range(groups):
        flags,vs,ts=struct.unpack_from("<IHH",p,io+12+at*16)
        ids=np.frombuffer(p,dtype="<u2",count=(flags&127)+1,offset=mb+vs*2)
        words=np.frombuffer(p,dtype="<u4",count=((flags>>7)&127)+1,offset=tb+ts*4)
        faces.append(ids[np.stack((words&127,(words>>7)&127,(words>>14)&127),axis=1)])
    face=np.concatenate(faces).astype("u4")
    if len(face)!=nf or face.max()>=nv:raise ValueError("native index decode mismatch")
    # GTA Z-up into the viewport's glTF Y-up view.
    v=v[:,[0,2,1]];v[:,2]*=-1
    n=np.zeros_like(v);a,b,c=v[face].transpose(1,0,2)
    for col in face.T:np.add.at(n,col,np.cross(b-a,c-a))
    return v,n,face.reshape(-1)

def load_native(path):
    if path.suffix.lower()==".zft":
        f,rows=standalone(path,require_path("carrier"))
    else:
        v,p,hv,hp=read_resource(path,0x1fb1);f=Drawable(v,p,hv,hp);rows=list(f.records())
    parts=Parts(); labels=[]; mats=[]; bones=f.bones()
    for i,r in enumerate(rows):
        v,n,ix=native_mesh(f,r["section"]); labels.append(path.stem if r["bone"]=="chassis" and classify(path.stem) in ("flight wing","rear light bar") else r["bone"])
        parts.append((i,r["section"][1],v,n,ix))
    lo=np.min([p[2].min(0) for p in parts],0);hi=np.max([p[2].max(0) for p in parts],0)
    center=(lo+hi)*.5;scale=3.1/max(max(hi-lo),1e-8)
    for _,_,v,_,_ in parts:v-=center;v*=scale
    # Native material slots are preserved during ZDR export. Native shader/texture
    # preview is not yet decoded, so label the slot-colour visualization clearly.
    count=max(p[1] for p in parts)+1
    palette=[(.63,.63,.68,1),(.31,.35,.42,1),(.49,.27,.66,1),(.2,.41,.56,1)]
    for i in range(count):mats.append({"name":f"Native material slot {i}","pbrMetallicRoughness":{"baseColorFactor":palette[i%len(palette)]}})
    doc={"materials":mats,"meshes":[]}
    return doc,b"",parts,labels,bones,hi-lo

STYLE="""
QWidget { background:#11111a; color:#ede5f4; font: 11pt 'Segoe UI'; }
QMainWindow { background:#11111a; }
QLabel { background:transparent; }
QFrame#appChrome {background:#11111a;border:0;}
QToolButton#captionButton {background:transparent;color:#e6dcef;border:1px solid transparent;border-radius:7px;font-size:19px;font-weight:500;padding:0;}
QToolButton#captionButton:hover {background:#34283e;border-color:#584764;}
QToolButton#captionClose {background:transparent;color:#e6dcef;border:1px solid transparent;border-radius:7px;font-size:22px;padding:0;}
QToolButton#captionClose:hover {background:#b82e48;color:#fff;border-color:#d3546d;}
QLabel#title { color:#f3ceff; font-size:23px; font-weight:700; }
QLabel#subtitle { color:#b8a4c8; font-size:12px; }
QGroupBox {border:1px solid #34283f; border-radius:11px; margin-top:12px; padding-top:10px;}
QGroupBox::title {subcontrol-origin:margin; left:12px; color:#e6b0ff;font-weight:600;}
QPushButton,QToolButton {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #30223f,stop:1 #21182c);color:#f2e3fb;padding:7px 11px;border:1px solid transparent;border-radius:9px;}
QPushButton:hover,QToolButton:hover {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #4a3265,stop:1 #322344);border-color:#5b416e;}
QPushButton:pressed,QToolButton:pressed {background:#49305f;border-color:#d796ff;}
QPushButton:checked,QToolButton:checked {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #7e47a3,stop:1 #4f2b73);border-color:#c484ee;color:white;font-weight:600;}
QPushButton:focus,QToolButton:focus {border-color:#be86e9;}
QPushButton#primary {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #a052d2,stop:1 #653098);border:1px solid #c487ed;color:white;font-weight:700;}
QPushButton#primary:hover {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #b46fe0,stop:1 #7a3bb5);border-color:#e1b3ff;}
QPushButton#primary:pressed {background:#6b319d;}
QPushButton:disabled,QToolButton:disabled {color:#94839f;background:#211a2b;border-color:#43334e;}
QPushButton#primary:disabled {background:#33253f;color:#9b87a5;border-color:#55415f;}
QLabel#appTitle { color:#f2b4ff;font-size:20px;font-weight:700;}
QPushButton#stepButton {font-size:13px;padding:6px 9px;}
QPushButton#modeToggle {font-size:13px;padding:6px 10px;border:1px solid transparent;background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #30223f,stop:1 #21182c);color:#dbc8e9;font-weight:600;}
QPushButton#modeToggle:checked {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #8950b6,stop:1 #5a2e80);border:1px solid #d08be5;color:#fff;}
QPushButton#modeToggle:hover {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #4a3265,stop:1 #322344);}
QPushButton#modeToggle:disabled {background:#211a2b;color:#94839f;border-color:#43334e;}
QFrame#importCard {background:#191522;border:1px solid transparent;border-radius:14px;}
QFrame#showroomCard {background:#1a1624;border:1px solid transparent;border-radius:15px;}
QLabel#showroomHeading {color:#faefff;font-size:23px;font-weight:700;}
QLabel#showroomEyebrow {color:#d8b0f7;font-size:11px;font-weight:700;}
QLabel#showroomColour {color:#f5eafc;font-size:17px;font-weight:700;}
QPushButton#paintAccent {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #ecd3ff,stop:1 #c29ade);color:#1a1025;border:1px solid #e5c9ff;font-weight:700;border-radius:10px;padding:9px 18px;}
QPushButton#paintAccent:hover {background:#e6ccff;}
QPushButton#finishChip {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #2c203b,stop:1 #201728);border:1px solid transparent;font-size:13px;font-weight:600;padding:7px 10px;}
QPushButton#finishChip:hover {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #49345e,stop:1 #30213f);border-color:#c487ed;}
QPushButton#finishChip:checked {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #744998,stop:1 #46265f);border:1px solid #d58aff;color:#f3dfff;}
QLabel#stepHint {color:#cbb8dc;font-size:13px;}
QComboBox,QListWidget,QPlainTextEdit,QLineEdit,QDoubleSpinBox,QSpinBox {background:#1b1625;border:1px solid #3e304b;border-radius:8px;padding:5px;color:#eee4f5;selection-background-color:#673895;}
QComboBox:hover,QLineEdit:hover,QDoubleSpinBox:hover,QSpinBox:hover {border-color:#a56fce;}
QComboBox:focus,QLineEdit:focus,QDoubleSpinBox:focus,QSpinBox:focus {border-color:#c88cf3;}
QComboBox:disabled,QLineEdit:disabled,QDoubleSpinBox:disabled,QSpinBox:disabled {background:#211b29;color:#94839f;border-color:#43334e;}
QComboBox QAbstractItemView {background:#20172c;color:#f0def9;border:1px solid #7b5594;selection-background-color:#693d91;selection-color:white;outline:0;}
QListWidget::item {padding:6px;margin:2px;border:1px solid transparent;border-radius:8px;}
QListWidget::item:hover {background:#37234c;}
QListWidget::item:selected {background:#543071;border-color:#c78aee;color:#fff;}
QTabWidget::pane {border:0;border-radius:10px;}
QTabBar::tab {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #30223f,stop:1 #21182c);color:#dfcce9;padding:8px 12px;border:1px solid transparent;border-radius:8px;margin:0 3px 3px 0;}
QTabBar::tab:hover {background:#3b2750;border-color:#b57add;}
QTabBar::tab:selected {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #9250bb,stop:1 #5e2f87);border-color:#d28df5;color:white;font-weight:600;}
QTabBar::tab:disabled {background:#211a2b;color:#94839f;border-color:#43334e;}
QSplitter::handle {background:#453653;} QSplitter::handle:hover {background:#aa6de0;}
QScrollBar:vertical {background:#1a1423;width:10px;border-radius:5px;margin:0;}
QScrollBar:horizontal {background:#1a1423;height:10px;border-radius:5px;margin:0;}
QScrollBar::handle {background:#684d7e;border-radius:5px;min-height:22px;min-width:22px;}
QScrollBar::handle:hover {background:#a46ac9;}
QScrollBar::add-line,QScrollBar::sub-line {width:0;height:0;}
QScrollBar::add-page,QScrollBar::sub-page {background:transparent;}
QSlider::groove:horizontal {height:5px;background:#3c2c4c;border-radius:2px;}
QSlider::sub-page:horizontal {background:#8553ac;border-radius:2px;}
QSlider::handle:horizontal {background:#dfb0ff;border:1px solid #ac75d5;width:14px;margin:-5px 0;border-radius:7px;}
QSlider::handle:horizontal:disabled {background:#776586;border-color:#51435e;}
QCheckBox,QRadioButton {background:transparent;color:#e9dbf3;spacing:6px;}
QCheckBox:disabled,QRadioButton:disabled {color:#94839f;}
QStatusBar {color:#c3afd5;}
QToolTip {background:#2b1e37;color:#f4e7ff;border:1px solid #9d68c7;border-radius:7px;padding:6px;}
"""

class InstallSheet(QDialog):
    """One opaque, window-modal export form independent of the OpenGL stack."""
    def __init__(self,host,content,close,container=None):
        container=container or host
        super().__init__(container,Qt.Dialog|Qt.FramelessWindowHint)
        self.host=host;self.content=content;self.close_requested=close;self._active=False
        self._watchers=[]
        self.setObjectName("installDialog");self.setWindowTitle("Export & Install")
        self.setWindowModality(Qt.WindowModal);self.setAttribute(Qt.WA_StyledBackground,True)
        self.setStyleSheet("QDialog#installDialog{background:#21182d;} QFrame#installSheet{background:qradialgradient(cx:.5,cy:.48,radius:.78,fx:.5,fy:.48,stop:0 #21182d,stop:.56 #292036,stop:1 #342540);border:0;border-radius:18px;} QScrollArea#installScroll,QWidget#installViewport,QWidget#installForm,QWidget#installGroup,QWidget#installRunnerGroup{background:#21182d;border:0;}")
        # Keep dimming separate from the controls. A native, opaque modal
        # avoids QWidget/GL child stacking defects after a mode round trip.
        self.backdrop=QWidget(container);self.backdrop.setObjectName("installBackdrop")
        self.backdrop.setAttribute(Qt.WA_StyledBackground,True)
        self.backdrop.setStyleSheet("QWidget#installBackdrop{background:rgba(12,8,18,190);}")
        self.backdrop.hide()
        shell=QVBoxLayout(self);shell.setContentsMargins(0,0,0,0);shell.setSpacing(0)
        self.card=QFrame();self.card.setObjectName("installSheet");shell.addWidget(self.card)
        layout=QVBoxLayout(self.card);layout.setContentsMargins(18,12,18,12);layout.setSpacing(8)
        head=QHBoxLayout();layout.addLayout(head);title=QLabel("Export & Install");title.setObjectName("showroomHeading");title.setAlignment(Qt.AlignCenter)
        self.done=QPushButton("Close");self.done.setObjectName("stepButton");self.done.clicked.connect(close);head.addSpacing(self.done.sizeHint().width());head.addWidget(title,1);head.addWidget(self.done)
        self.scroll=QScrollArea();self.scroll.setObjectName("installScroll");self.scroll.setWidgetResizable(True);self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.viewport().setObjectName("installViewport");self.scroll.viewport().setAttribute(Qt.WA_StyledBackground,True)
        self.scroll.viewport().setAutoFillBackground(True);self.scroll.setAutoFillBackground(True)
        content.setAutoFillBackground(True);content.setAttribute(Qt.WA_StyledBackground,True);self.scroll.setWidget(content);layout.addWidget(self.scroll,1)
        self.hide()
    def activate(self,host):
        if self._active:
            self.raise_();self.activateWindow();return
        self.host=host;self._active=True
        for w in (host,self.parentWidget(),host.window()):
            if w is not None and w not in self._watchers:w.installEventFilter(self);self._watchers.append(w)
        self.content.show();self._place()
        self.backdrop.show();self.backdrop.raise_()
        self.show();self.raise_();self.activateWindow();self.done.setFocus()
        # A previously hidden or resized scroll form may need a second settle
        # after the dialog is polished. Do nothing if closed in the meantime.
        QTimer.singleShot(0,self._settle)
    def _settle(self):
        if not self._active:return
        self.content.show();self._place()
        self.layout().activate();self.card.layout().activate();self.content.layout().activate()
        self.scroll.viewport().update();self.content.update();self.raise_()
    def _place(self):
        if self.host is None:return
        parent=self.backdrop.parentWidget()
        origin=self.host.mapToGlobal(QPoint(0,0))
        self.backdrop.setGeometry(QRect(parent.mapFromGlobal(origin),self.host.size()))
        width=max(260,min(730,self.host.width()-40))
        usable=max(180,min(570,width-56))
        runner=self.content.findChild(QWidget,"installRunnerGroup")
        if runner is not None:runner.setFixedWidth(usable)
        for btn in self.content.findChildren(QPushButton):
            if btn.property("installAction"):btn.setFixedWidth(usable)
        self.content.layout().invalidate();self.content.layout().activate()
        needed=self.content.sizeHint().height()+74
        height=max(220,min(max(480,needed),self.host.height()-28))
        self.setFixedSize(width,height);self.move(origin+QPoint((self.host.width()-width)//2,(self.host.height()-height)//2))
    def eventFilter(self,obj,event):
        if self._active and obj in self._watchers and event.type() in (QEvent.Resize,QEvent.Move):self._place()
        return super().eventFilter(obj,event)
    def reject(self):
        # Escape and window-manager dismiss use the same cleanup path as Close.
        if self._active:self.close_requested()
        else:super().reject()
    def closeEvent(self,event):
        if self._active:
            self.close_requested()
            event.accept()
        else:super().closeEvent(event)
    def deactivate(self):
        if not self._active:return
        self._active=False
        for w in self._watchers:
            try:w.removeEventFilter(self)
            except RuntimeError:pass
        self._watchers=[]
        self.hide();self.backdrop.hide();self.host.update()
    def detach(self,parent):
        self.deactivate();content=self.scroll.takeWidget()
        if content is not None:content.hide();content.setParent(parent);content.hide()
        self.backdrop.deleteLater();self.deleteLater()

class ReviewTaskCard(QPushButton):
    hovered=Signal(bool)
    def enterEvent(self,event):
        super().enterEvent(event);self.hovered.emit(True)
    def leaveEvent(self,event):
        super().leaveEvent(event);self.hovered.emit(False)

INSTALL_COMBO_STYLE="""QComboBox{background:#2a2035;border:1px solid #76549a;border-radius:9px;padding:5px 26px 5px 12px;min-height:24px;} QComboBox::drop-down{subcontrol-origin:padding;subcontrol-position:top right;border:0;width:24px;background:transparent;} QComboBox::down-arrow{image:none;width:0;height:0;border:0;} QComboBox QAbstractItemView{background:#261b33;color:#f5e8fb;border:1px solid #69448b;border-radius:7px;selection-background-color:#7446a0;padding:4px;outline:0;}"""

class ReviewDisplayCombo(QComboBox):
    """Paint a single rounded shell and a light chevron, not a native boxed arrow."""
    def paintEvent(self,event):
        super().paintEvent(event)
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing,True)
        pen=p.pen();pen.setColor(QColor("#e6b0ff"));pen.setWidthF(1.65);pen.setCapStyle(Qt.RoundCap);pen.setJoinStyle(Qt.RoundJoin);p.setPen(pen)
        x=self.width()-15.;y=self.height()/2.-1.;path=QPainterPath();path.moveTo(x-4,y-2);path.lineTo(x,y+2);path.lineTo(x+4,y-2);p.drawPath(path);p.end()

class ViewEyeButton(QPushButton):
    """Compact theme-colored eye; it changes visibility only."""
    def __init__(self,parent=None):
        super().__init__(parent);self.setCheckable(True);self.setFixedSize(36,36);self.setObjectName("viewEye");self.setAccessibleName("Show viewport controls");self.setToolTip("Show or hide view and camera controls")
        self.setStyleSheet("QPushButton#viewEye{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #59416c,stop:1 #2c213a);border:1px solid #8d65ad;border-radius:10px;} QPushButton#viewEye:hover{background:#734995;border-color:#c58ce7;} QPushButton#viewEye:checked{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #ad66d8,stop:1 #7541a2);border-color:#e0b1f9;} QPushButton#viewEye:focus{border:2px solid #e6b8ff;}")
        self.toggled.connect(lambda checked:self.setAccessibleName("Hide viewport controls" if checked else "Show viewport controls"))
    def paintEvent(self,event):
        super().paintEvent(event)
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing,True);pen=p.pen();pen.setColor(QColor("#fff0ff"));pen.setWidthF(1.8);pen.setCapStyle(Qt.RoundCap);p.setPen(pen)
        x=self.width()/2;y=self.height()/2;outline=QPainterPath();outline.moveTo(x-10,y);outline.quadTo(x,y-11,x+10,y);outline.quadTo(x,y+11,x-10,y);p.drawPath(outline);p.drawEllipse(QRectF(x-3,y-3,6,6));p.end()

class WheelGuard(QObject):
    """Scrolling over an input never changes a setting; scroll its panel instead."""
    def __init__(self,parent,scroll=None):
        super().__init__(parent);self.scroll=scroll
        for control in parent.findChildren(QWidget):
            if isinstance(control,(QAbstractSpinBox,QComboBox,QSlider)):
                control.installEventFilter(self)
                if isinstance(control,QAbstractSpinBox) and control.lineEdit() is not None:
                    control.lineEdit().installEventFilter(self)
    def eventFilter(self,watched,event):
        if event.type()==QEvent.Wheel:
            if self.scroll is not None:
                bar=self.scroll.verticalScrollBar()
                dy=event.pixelDelta().y() or event.angleDelta().y()/120*bar.singleStep()*3
                bar.setValue(bar.value()-round(dy))
            event.accept();return True
        return super().eventFilter(watched,event)

class OrbitView(View):
    picked=Signal(int)
    subtract_pick=Signal(int)
    quick_pick=Signal(int)
    cut_drawn=Signal(object,object)
    cut_side=Signal(object)
    cut_cancelled=Signal()
    cut_points_changed=Signal()
    lasso_ready=Signal(object)
    seam_changed=Signal()
    seam_region=Signal(int)
    seam_delete_requested=Signal(int,int)
    box_face_moved=Signal(int,float)
    addon_axis_moved=Signal(int,float)
    addon_angle_moved=Signal(int,float)
    addon_axis_released=Signal()
    def __init__(self):
        super().__init__();self.setFocusPolicy(Qt.StrongFocus)
        self.cut_stage=0;self.cut_line=None;self.cut_drag=False;self.cut_points=[];self.cut_closed=False;self.cut_nav=False;self.cut_faces=None;self.cut_plane=None;self.cut_basis=None;self.seam=None;self.seam_drag=False;self.seam_last=None;self.cut_hit_face=None;self.steering_quad=None;self.steering_box=None;self.box_handles=[];self.box_drag=None;self.seam_misses=0;self.seam_show_ends=False;self.seam_delete_mode=False;self.seam_delete_hover=None;self.keys=set();self.move_timer=QTimer(self);self.move_timer.setInterval(16);self.move_timer.timeout.connect(self.move_tick)
        self.addon_gizmo=None;self.addon_drag=None;self.addon_gizmo_factor=1.;self.addon_gizmo_x_sign=1.;self.addon_gizmo_mode="move";self.addon_rotation_basis=[np.eye(3) for _ in range(3)]
    def reset(self):
        self.target=np.zeros(3,dtype=float);self.distance=6.;self.free_look=False
        self.pan=(0.,0.);super().reset()
    def rotation(self):
        m=QMatrix4x4();m.rotate(float(self.pitch),1,0,0);m.rotate(float(self.yaw),0,1,0)
        return np.asarray(m.data(),dtype=float).reshape(4,4,order="F")[:3,:3]
    def eye(self):
        return self.target+self.rotation().T@np.array([0.,0.,self.distance])
    def keyPressEvent(self,e):
        if self.cut_stage and e.key()==Qt.Key_Escape:
            self.cancel_cut();e.accept();return
        if e.key() in (Qt.Key_W,Qt.Key_A,Qt.Key_S,Qt.Key_D,Qt.Key_Space,Qt.Key_Shift,Qt.Key_F):
            if not e.isAutoRepeat():
                self.keys.add(e.key());self.last_tick=time.monotonic();self.move_timer.start()
            e.accept();return
        super().keyPressEvent(e)
    def keyReleaseEvent(self,e):
        if e.key() in self.keys:
            if not e.isAutoRepeat():self.keys.discard(e.key())
            if not self.keys:self.move_timer.stop()
            e.accept();return
        super().keyReleaseEvent(e)
    def focusOutEvent(self,e):
        if self.addon_drag is not None:self.addon_drag=None;self.addon_axis_released.emit()
        self.keys.clear();self.move_timer.stop();super().focusOutEvent(e)
    def enterEvent(self,e):
        if self.window().isActiveWindow():self.setFocus(Qt.MouseFocusReason)
        super().enterEvent(e)
    def move_tick(self):
        now=time.monotonic();dt=min(.05,max(0.,now-self.last_tick));self.last_tick=now
        direction=np.array([float(Qt.Key_D in self.keys)-float(Qt.Key_A in self.keys),
                            0.,
                            float(Qt.Key_S in self.keys)-float(Qt.Key_W in self.keys)])
        vertical=float(Qt.Key_Space in self.keys)-float(Qt.Key_Shift in self.keys)
        world=self.rotation().T@direction+np.array([0.,vertical,0.])
        length=np.linalg.norm(world)
        if length:
            # Camera-relative motion; no mode change or visual jump.
            speed=max(.025,self.distance*.48)*(.18 if Qt.Key_F in self.keys else 1.)
            self.target+=world/length*(speed*dt)
            self.free_look=True;self.update()
    def prepare_cut_surface(self,triangles):
        self.cut_faces=np.asarray(triangles,dtype=float)
        self.cut_plane=self.cut_faces.reshape(-1,3).mean(0)
        r=self.rotation();self.cut_basis=np.stack((r[0],-r[1]));self.cut_normal=r[2]
    def cut_coords(self,points):
        # Fixed world-space reference plane: camera motion never changes
        # the geometric region represented by an already placed seam.
        return (np.asarray(points)-self.cut_plane)@self.cut_basis.T*1000.
    def lasso_plane_point(self,x,y):
        if self.cut_plane is None or not hasattr(self,"matrix"):return None
        mat=np.asarray(self.matrix.data(),dtype=float).reshape(4,4,order="F")
        try:inv=np.linalg.inv(mat)
        except np.linalg.LinAlgError:return None
        sx=2*x/max(self.width(),1)-1;sy=1-2*y/max(self.height(),1)
        clip=np.array([[sx,sy,-1.,1.],[sx,sy,1.,1.]])@inv.T
        if np.any(np.abs(clip[:,3])<1e-14):return None
        a,b=clip[:,:3]/clip[:,3,None];d=b-a;den=float(d@self.cut_normal)
        if abs(den)<1e-12:return None
        return a+d*float((self.cut_plane-a)@self.cut_normal)/den
    def append_lasso_point(self,x,y):
        point=np.array([x,y],float)
        if self.lasso_xy and np.linalg.norm(point-self.lasso_xy[-1])<1.5:return
        if len(self.lasso_xy)>=1200:return
        # The outline is a screen-space stroke, not a world-plane intersection.
        self.lasso_xy.append(point);self.update()
    def cut_point_at(self,x,y):
        if self.cut_faces is None or not hasattr(self,"matrix"):return None
        mat=np.asarray(self.matrix.data(),dtype=float).reshape(4,4,order="F")
        try:inv=np.linalg.inv(mat)
        except np.linalg.LinAlgError:return None
        sx=2*x/max(self.width(),1)-1;sy=1-2*y/max(self.height(),1)
        clip=np.array([[sx,sy,-1.,1.],[sx,sy,1.,1.]])@inv.T
        if np.any(np.abs(clip[:,3])<1e-14):return None
        a,b=clip[:,:3]/clip[:,3,None];d=b-a;d/=max(np.linalg.norm(d),1e-15)
        t=self.cut_faces;v0=t[:,0];e1=t[:,1]-v0;e2=t[:,2]-v0
        h=np.cross(d,e2);det=np.sum(e1*h,axis=1);ok=np.abs(det)>1e-12
        invdet=np.divide(1.,det,out=np.zeros_like(det),where=ok);delta=a-v0
        u=np.sum(delta*h,axis=1)*invdet;q=np.cross(delta,e1);v=q@d*invdet;ray=np.sum(e2*q,axis=1)*invdet
        hit=ok&(u>=-1e-6)&(v>=-1e-6)&(u+v<=1+1e-6)&(ray>=0)
        self.cut_hit_face=None
        if hit.any():
            self.cut_hit_face=int(np.argmin(np.where(hit,ray,np.inf)));return a+d*ray[self.cut_hit_face]
        if self.cut_stage in (4,5):return None
        # Allow a cut stroke to begin/end just off the object's boundary.
        # It anchors on the initial cut plane rather than on the screen.
        den=float(d@self.cut_normal)
        if abs(den)<1e-7:return None
        dist=float((self.cut_plane-a)@self.cut_normal)/den
        return a+d*dist if dist>=0 else None
    def cancel_cut(self):
        self.cut_stage=0;self.cut_line=None;self.cut_drag=False;self.cut_points=[];self.cut_closed=False;self.cut_nav=False;self.seam_drag=False;self.seam=None;self.seam_delete_mode=False;self.seam_delete_hover=None;self.update();self.cut_cancelled.emit()
    def box_project(self,point):
        if not hasattr(self,"matrix"):return None
        m=np.asarray(self.matrix.data(),dtype=float).reshape(4,4,order="F");q=m@np.r_[point,1.]
        if q[3]<=1e-8:return None
        return np.array([(q[0]/q[3]+1)*self.width()/2,(1-q[1]/q[3])*self.height()/2])
    def nearest_seam_segment(self,x,y,threshold=12.):
        if self.seam is None or self.cut_stage not in (4,5):return None
        cursor=np.array([x,y]);best=None
        for i,path in enumerate(self.seam.strokes):
            for j,(a,b) in enumerate(zip(path,path[1:])):
                p,q=self.box_project(self.seam.vertices[a]),self.box_project(self.seam.vertices[b])
                if p is None or q is None:continue
                delta=q-p;t=np.clip(float((cursor-p)@delta/max(delta@delta,1.e-10)),0,1)
                distance=float(np.linalg.norm(cursor-(p+t*delta)))
                if distance<=threshold and (best is None or distance<best[0]):best=(distance,i,j)
        return None if best is None else best[1:]
    def addon_gizmo_length(self,point):
        depth=float(-(self.rotation()@(np.asarray(point)-self.eye()))[2])
        return 44*max(depth,1e-9)*2*math.tan(math.radians(17.5))/max(self.height(),1)
    def addon_ring_points(self,center,radius,axis):
        basis=np.asarray(self.addon_rotation_basis[axis],float)
        u=basis@np.eye(3)[(axis+1)%3];v=basis@np.eye(3)[(axis+2)%3]
        t=np.linspace(0,math.tau,49)
        return np.asarray(center)+radius*(np.cos(t)[:,None]*u+np.sin(t)[:,None]*v)
    def addon_ring_hit(self,point):
        center=np.asarray(self.addon_gizmo,float);radius=self.addon_gizmo_length(center)*.88;cursor=np.asarray(point,float);best=None
        for axis in range(3):
            projected=[self.box_project(q) for q in self.addon_ring_points(center,radius,axis)]
            for start,end in zip(projected,projected[1:]):
                if start is None or end is None:continue
                direction=end-start;length2=float(direction@direction)
                if length2<4.:continue
                fraction=float(np.clip((cursor-start)@direction/length2,0,1));distance=float(np.linalg.norm(cursor-start-fraction*direction))
                if distance<=9.5 and (best is None or distance<best[0]):best=(distance,axis,direction,360./48)
        return best
    def addon_axis_hit(self,point):
        if self.addon_gizmo is None or self.cut_stage or self.steering_box is not None:return None
        center=np.asarray(self.addon_gizmo,float);length=self.addon_gizmo_length(center);start=self.box_project(center)
        if start is None:return None
        p=np.asarray(point,float);best=None
        for axis in range(3):
            end=self.box_project(center+np.eye(3)[axis]*length)
            if end is None:continue
            d=end-start;squared=float(d@d)
            if squared<100:continue
            fraction=float(np.clip((p-start)@d/squared,.30,1.18));distance=float(np.linalg.norm(p-start-fraction*d))
            if distance<=11 and (best is None or distance<best[0]):best=(distance,axis,d,length)
        return best
    def mousePressEvent(self,e):
        if e.button()==Qt.LeftButton and self.addon_gizmo is not None:
            p=np.array([e.position().x(),e.position().y()]);mode=self.addon_gizmo_mode
            hit=self.addon_ring_hit(p) if mode=="rotate" and not self.cut_stage and self.steering_box is None else self.addon_axis_hit(p)
            if hit is not None:
                _,axis,direction,length=hit;self.addon_drag=(axis,direction,length,p,mode);self.setCursor(Qt.SizeAllCursor);e.accept();return
        if self.cut_stage==4 and self.seam_delete_mode and e.button()==Qt.LeftButton:
            hit=self.nearest_seam_segment(e.position().x(),e.position().y())
            if hit is not None:self.seam_delete_requested.emit(*hit)
            return
        if self.steering_box is not None and not self.cut_stage and e.button()==Qt.LeftButton:
            q=np.array([e.position().x(),e.position().y()]);hits=[]
            for i,(point,axis) in enumerate(self.box_handles):
                px=self.box_project(point)
                if px is not None and np.linalg.norm(px-q)<22:hits.append((np.linalg.norm(px-q),i,point,axis))
            if hits:
                _,i,point,axis=min(hits,key=lambda x:x[0])
                p0=self.box_project(point);p1=self.box_project(point+axis*.02)
                if p1 is not None and np.linalg.norm(p1-p0)>1:
                    self.box_drag=(i,q,(p1-p0)/.02);self.setCursor(Qt.SizeAllCursor);return
        if self.cut_stage:
            if e.button() in (Qt.RightButton,Qt.MiddleButton):
                self.cut_nav=True
            elif e.button()==Qt.LeftButton:
                if self.keys & {Qt.Key_W,Qt.Key_A,Qt.Key_S,Qt.Key_D,Qt.Key_Shift,Qt.Key_Space}:return
                if self.cut_stage==6:
                    # Freeze the outline to the camera at stroke start.
                    self.lasso_xy=[];self.cut_points=[];self.cut_line=None;self.cut_drag=True
                    self.lasso_matrix=np.asarray(self.matrix.data(),dtype=float).reshape(4,4,order="F").copy() if hasattr(self,"matrix") else None
                    self.append_lasso_point(e.position().x(),e.position().y());return
                if self.cut_stage==5:
                    # Regions are keyed by global face ID, so they remain
                    # pickable even after one group moves with the door.
                    hit=self.pick(e.position().x(),e.position().y())
                    if hit is not None:self.seam_region.emit(hit)
                    return
                q=self.cut_point_at(e.position().x(),e.position().y())
                if self.cut_stage==4:
                    # Begin even just outside a thin selected piece; the stroke
                    # can enter it rather than silently losing the whole drag.
                    self.seam_drag=True;self.seam_last=np.array([e.position().x(),e.position().y()])
                    if q is not None:self.seam.sample(self.cut_hit_face,q)
                    self.update()
                    return
                if q is None:return
                if self.cut_stage==3:
                    if not self.cut_points or np.linalg.norm(q-self.cut_points[-1])>.0005:self.cut_points.append(q);self.cut_points_changed.emit();self.update()
                elif self.cut_stage==1:
                    self.cut_line=(q,q.copy());self.cut_drag=True;self.update()
                elif self.cut_stage==2:self.cut_side.emit(q)
                return
            else:return
        self.prev=e.position();self.start=e.position();self.button=e.button();self.dragged=bool(self.keys);self.setFocus()
        if e.button() in (Qt.LeftButton,Qt.RightButton):self.setCursor(Qt.ClosedHandCursor)
    def mouseMoveEvent(self,e):
        if self.addon_drag is not None and e.buttons()&Qt.LeftButton:
            axis,direction,length,last,mode=self.addon_drag;p=np.array([e.position().x(),e.position().y()]);self.addon_drag=(axis,direction,length,p,mode)
            value=float((p-last)@direction/(direction@direction))*length
            if mode=="rotate":
                if abs(value)>1e-6:self.addon_angle_moved.emit(axis,value)
            else:
                value/=max(self.addon_gizmo_factor,1e-9)
                if axis==0:value*=self.addon_gizmo_x_sign
                if abs(value)>1e-6:self.addon_axis_moved.emit(axis,value)
            e.accept();return
        if self.box_drag is not None:
            i,last,axis=self.box_drag;q=np.array([e.position().x(),e.position().y()]);d=float((q-last)@axis/max(axis@axis,1e-9))
            self.box_drag=(i,q,axis);self.box_face_moved.emit(i,d);return
        if self.cut_stage and not self.cut_nav:
            if self.cut_stage==4 and self.seam_delete_mode:
                hit=self.nearest_seam_segment(e.position().x(),e.position().y())
                if hit!=self.seam_delete_hover:self.seam_delete_hover=hit;self.update()
                return
            if self.seam_drag and self.cut_stage==4:
                xy=np.array([e.position().x(),e.position().y()])
                if np.linalg.norm(xy-self.seam_last)>=1.5:
                    # Mouse events can skip narrow trim. Sample the intervening
                    # screen segment, bounded to keep the viewport responsive.
                    delta=xy-self.seam_last
                    count=min(10,max(1,int(math.ceil(np.linalg.norm(delta)/2.))))
                    for i in range(1,count+1):
                        q=self.cut_point_at(*(self.seam_last+delta*(i/count)))
                        if q is not None:self.seam.sample(self.cut_hit_face,q)
                        else:self.seam_misses+=1;self.seam.end()
                    self.seam_last=xy;self.update()
            if self.cut_drag and self.cut_stage==6:
                self.append_lasso_point(e.position().x(),e.position().y());return
            if self.cut_drag:
                q=self.cut_point_at(e.position().x(),e.position().y())
                if q is not None:self.cut_line=(self.cut_line[0],q);self.update()
            return
        delta=e.position()-self.prev;self.prev=e.position()
        if e.buttons() & (Qt.LeftButton|Qt.RightButton):
            if (e.position()-self.start).manhattanLength()>3:self.dragged=True
            if not self.dragged:return
            eye=self.eye()
            sensitivity=.17*(.18 if Qt.Key_F in self.keys else 1.)
            self.yaw+=delta.x()*sensitivity;self.pitch=min(89.99,max(-89.99,self.pitch+delta.y()*sensitivity))
            if (e.buttons() & Qt.LeftButton or (self.cut_stage and e.buttons() & Qt.RightButton)) and not (e.modifiers() & Qt.AltModifier):
                self.target=eye-self.rotation().T@np.array([0.,0.,self.distance])
                self.free_look=True
        elif e.buttons() & Qt.MiddleButton:
            factor=2*self.distance*math.tan(math.radians(17.5))/max(self.height(),1)*(.18 if Qt.Key_F in self.keys else 1.)
            self.target+=self.rotation().T@np.array([-delta.x()*factor,delta.y()*factor,0.])
        self.update()
    def mouseReleaseEvent(self,e):
        if self.addon_drag is not None and e.button()==Qt.LeftButton:
            self.addon_drag=None;self.setCursor(Qt.OpenHandCursor);self.addon_axis_released.emit();e.accept();return
        if self.box_drag is not None:
            self.box_drag=None;self.setCursor(Qt.OpenHandCursor);return
        if self.cut_stage:
            if self.cut_nav:
                self.cut_nav=False;self.setCursor(Qt.OpenHandCursor)
                if e.button()==Qt.RightButton and not self.dragged and self.cut_stage not in (4,5):self.cancel_cut()
                return
            if self.seam_drag and e.button()==Qt.LeftButton:
                self.seam_drag=False
                q=self.cut_point_at(e.position().x(),e.position().y())
                if q is not None:self.seam.sample(self.cut_hit_face,q)
                self.seam.end();self.seam_changed.emit();self.update();return
            if self.cut_drag and self.cut_stage==6 and e.button()==Qt.LeftButton:
                self.append_lasso_point(e.position().x(),e.position().y());self.cut_drag=False
                self.lasso_ready.emit(np.asarray(self.lasso_xy,dtype=float));self.update();return
            if self.cut_drag and e.button()==Qt.LeftButton:
                self.cut_drag=False;a,b=self.cut_line
                if np.linalg.norm(b-a)>.001:self.cut_stage=2;self.cut_drawn.emit(a,b)
                else:self.cut_line=None
                self.update()
            return
        self.setCursor(Qt.OpenHandCursor)
        if not self.dragged and not self.keys and (e.position()-self.start).manhattanLength()<4:
            if e.button()==Qt.LeftButton or (e.button()==Qt.RightButton and getattr(self,"selection_edit_active",False)):
                hit=self.pick(e.position().x(),e.position().y())
                if hit is not None:
                    if e.button()==Qt.RightButton:self.subtract_pick.emit(hit)
                    elif getattr(self,"selection_edit_active",False) and bool(e.modifiers()&Qt.ControlModifier):self.quick_pick.emit(hit)
                    else:self.picked.emit(hit)
    def mouseDoubleClickEvent(self,e):
        if e.button()==Qt.RightButton and not getattr(self,"selection_edit_active",False):self.reset()
    def wheelEvent(self,e):
        steps=e.angleDelta().y()/120.
        if steps:
            old=self.distance;new=old*math.exp(-steps*.16*(.18 if Qt.Key_F in self.keys else 1.))
            # Only guard impossible floating-point values, not a fixed user zoom range.
            if math.isfinite(new) and new>1e-12:self.distance=new
            self.update()
        e.accept()
    def paintGL(self):
        glEnable(GL_DEPTH_TEST);glEnable(GL_BLEND);glBlendFunc(GL_SRC_ALPHA,GL_ONE_MINUS_SRC_ALPHA)
        glClearColor(.095,.111,.14,1);glClear(GL_COLOR_BUFFER_BIT|GL_DEPTH_BUFFER_BIT)
        aspect=self.width()/max(self.height(),1);eye=self.eye()
        # Adapt clip planes to view distance and movement, allowing close inspection
        # and distant views instead of the previous fixed zoom range.
        near=max(1e-8,min(.05,self.distance*.002));far=max(100.,float(np.linalg.norm(eye))+self.distance*4+30)
        projection=QMatrix4x4();projection.perspective(35.,aspect,near,far)
        view=QMatrix4x4();view.rotate(float(self.pitch),1,0,0);view.rotate(float(self.yaw),0,1,0);view.translate(*(-eye))
        self.matrix=projection*view
        self.span=self.distance*math.tan(math.radians(17.5))
        glMatrixMode(GL_PROJECTION);glLoadMatrixf(projection.data())
        glMatrixMode(GL_MODELVIEW);glLoadMatrixf(view.data())
        self.render_scene()
        if self.lines:
            glDisable(GL_DEPTH_TEST);glLineWidth(1.5);glBegin(GL_LINES)
            for color,a,b in self.lines:
                glColor3f(*color);glVertex3f(*a);glVertex3f(*b)
            glEnd();glLineWidth(1.);glEnable(GL_DEPTH_TEST)
        if self.addon_gizmo is not None and not self.cut_stage and self.steering_box is None:
            center=np.asarray(self.addon_gizmo,float);length=self.addon_gizmo_length(center)
            if self.box_project(center) is not None:
                glDisable(GL_DEPTH_TEST);glLineWidth(2.5);glBegin(GL_LINES)
                for axis,color in enumerate(((1.,.20,.18),(.26,1.,.38),(.24,.55,1.))):
                    glColor3f(*color)
                    if self.addon_gizmo_mode=="rotate":
                        ring=self.addon_ring_points(center,length*.88,axis)
                        for a,b in zip(ring,ring[1:]):glVertex3f(*a);glVertex3f(*b)
                    else:
                        d=np.eye(3)[axis];end=center+d*length;glVertex3f(*center);glVertex3f(*end)
                        for perp in np.eye(3):
                            if abs(perp@d)<.5:
                                glVertex3f(*end);glVertex3f(*(end-d*length*.25+perp*length*.13))
                                glVertex3f(*end);glVertex3f(*(end-d*length*.25-perp*length*.13))
                glEnd();glLineWidth(1.);glEnable(GL_DEPTH_TEST)
        if self.steering_box is not None:
            glDisable(GL_DEPTH_TEST);glColor4f(.96,.19,.65,.09);glBegin(GL_QUADS)
            for face in ((0,1,3,2),(4,5,7,6),(0,1,5,4),(2,3,7,6),(0,2,6,4),(1,3,7,5)):
                for k in face:glVertex3f(*self.steering_box[k])
            glEnd();glColor3f(1.,.25,.75);glLineWidth(2.);glBegin(GL_LINES)
            for a in range(8):
                for b in (a^1,a^2,a^4):
                    if a<b:glVertex3f(*self.steering_box[a]);glVertex3f(*self.steering_box[b])
            glEnd();glLineWidth(1.);glPointSize(15.);glBegin(GL_POINTS)
            for i,(point,normal) in zip(range(6),self.box_handles):
                glColor3f(*( (1.,.24,.7) if i//2==0 else (.25,1.,.6) if i//2==1 else (.25,.75,1.) ));glVertex3f(*point)
            glEnd();glPointSize(1.);glEnable(GL_DEPTH_TEST)
        if self.steering_quad is not None:
            glDisable(GL_DEPTH_TEST);glColor4f(.9,.18,.65,.23);glBegin(GL_QUADS)
            for point in self.steering_quad:glVertex3f(*point)
            glEnd();glColor3f(1.,.25,.75);glLineWidth(2.);glBegin(GL_LINE_LOOP)
            for point in self.steering_quad:glVertex3f(*point)
            glEnd();glLineWidth(1.);glEnable(GL_DEPTH_TEST)
        if self.seam is not None and self.cut_stage in (4,5):
            glDisable(GL_DEPTH_TEST);glLineWidth(3.);glColor3f(1.,.25,.7)
            for line_index,path in enumerate(self.seam.strokes+[self.seam.active]):
                if len(path)<2:continue
                hovered=self.seam_delete_hover
                glColor3f(1.,.75,.1) if self.seam_delete_mode and hovered is not None and hovered[0]==line_index and not getattr(self,"seam_delete_segment_only",False) else glColor3f(1.,.25,.7)
                glBegin(GL_LINE_STRIP)
                for idx in path:glVertex3f(*self.seam.vertices[idx])
                glEnd()
            if self.seam_delete_mode and self.seam_delete_hover is not None and getattr(self,"seam_delete_segment_only",False):
                i,j=self.seam_delete_hover
                if i<len(self.seam.strokes) and j+1<len(self.seam.strokes[i]):
                    glColor3f(1.,.75,.1);glLineWidth(5.);glBegin(GL_LINES)
                    for k in self.seam.strokes[i][j:j+2]:glVertex3f(*self.seam.vertices[k])
                    glEnd()
            if self.seam_show_ends:
                glColor3f(1.,.57,.1);glPointSize(11.);glBegin(GL_POINTS)
                for idx in self.seam.open_ends():glVertex3f(*self.seam.vertices[idx])
                glEnd();glPointSize(1.)
            glLineWidth(1.);glEnable(GL_DEPTH_TEST)
        if self.cut_stage==6 and getattr(self,"lasso_xy",None):
            glDisable(GL_DEPTH_TEST);glMatrixMode(GL_PROJECTION);glPushMatrix();glLoadIdentity();glOrtho(0,self.width(),self.height(),0,-1,1)
            glMatrixMode(GL_MODELVIEW);glPushMatrix();glLoadIdentity();glLineWidth(3.);glColor3f(1.,.25,.7)
            glBegin(GL_LINE_STRIP if self.cut_drag else GL_LINE_LOOP)
            for x,y in self.lasso_xy:glVertex3f(x,y,0.)
            glEnd();glLineWidth(1.);glPopMatrix();glMatrixMode(GL_PROJECTION);glPopMatrix();glMatrixMode(GL_MODELVIEW);glEnable(GL_DEPTH_TEST)
        if self.cut_stage!=6 and (self.cut_line is not None or self.cut_points):
            glDisable(GL_DEPTH_TEST)
            glLineWidth(3.);glColor3f(1.,.25,.7);path=self.cut_points if self.cut_points else self.cut_line
            glBegin(GL_LINE_LOOP if self.cut_closed and self.cut_stage==2 else GL_LINE_STRIP)
            for q in path:glVertex3f(*q)
            glEnd()
            if self.cut_points:
                glPointSize(7.);glBegin(GL_POINTS)
                for q in path:glVertex3f(*q)
                glEnd();glPointSize(1.)
            glLineWidth(1.);glEnable(GL_DEPTH_TEST)
    def render_scene(self):
        # Technical view only: a transparent, stationary grid beneath actual
        # vehicle geometry. Paint owns all workshop floor and room rendering.
        floor=getattr(self,"donor_grid_y",getattr(self,"review_grid_y",None))
        if floor is not None and self.parts and not getattr(self,"garage_groups",{}):
            prior=int(glGetIntegerv(GL_CURRENT_PROGRAM))
            glPushAttrib(GL_ENABLE_BIT|GL_CURRENT_BIT|GL_DEPTH_BUFFER_BIT|GL_LINE_BIT|GL_COLOR_BUFFER_BIT)
            try:
                glUseProgram(0);glDisable(GL_LIGHTING);glEnable(GL_DEPTH_TEST);glEnable(GL_BLEND);glBlendFunc(GL_SRC_ALPHA,GL_ONE_MINUS_SRC_ALPHA);glDepthMask(False)
                glColor4f(.25,.28,.32,.25);glBegin(GL_LINES)
                for i in range(-12,13):
                    t=i*.5;glVertex3f(t,floor,-6);glVertex3f(t,floor,6);glVertex3f(-6,floor,t);glVertex3f(6,floor,t)
                glEnd()
            finally:glPopAttrib();glUseProgram(prior)
        if self.renderer:self.renderer.render(self)
    def pick(self,x,y):
        if not hasattr(self,"matrix") or not self.parts:return None
        matrix=np.asarray(self.matrix.data(),dtype=float).reshape(4,4,order="F")
        # Ray-test rendered world triangles, including triangles crossing the
        # near plane. Screen-space vertex bounds incorrectly rejected those.
        try:inv=np.linalg.inv(matrix)
        except np.linalg.LinAlgError:return None
        sx=2.*x/max(self.width(),1)-1.;sy=1.-2.*y/max(self.height(),1)
        points=np.asarray([[sx,sy,-1.,1.],[sx,sy,1.,1.]])@inv.T
        if np.any(np.abs(points[:,3])<1e-15):return None
        origin,end=points[:,:3]/points[:,3,None]
        ray=end-origin;length=float(np.linalg.norm(ray))
        if not np.isfinite(length) or length<1e-12:return None
        ray/=length;best=None;best_depth=length;self.last_face=None;self.last_hit_point=None
        from garage_turntable import pose_from_view
        pose=pose_from_view(self)
        for i,part in enumerate(self.parts):
            mesh,_,v,_,ix=part
            if getattr(self,"picture_pick_active",False) and 97000<=mesh<97006:continue
            if pose.applies(mesh):v=v@pose.matrix[:3,:3].T+pose.matrix[:3,3]
            faces=ix.reshape(-1,3)
            if not len(faces):continue
            a,b,c=np.asarray(v,dtype=float)[faces].transpose(1,0,2)
            ab=b-a;ac=c-a;h=np.cross(ray,ac);det=np.einsum('ij,ij->i',ab,h)
            ok=np.abs(det)>1e-15;den=np.where(ok,det,1.)
            q=origin-a;u=np.einsum('ij,ij->i',q,h)/den
            cross=np.cross(q,ab);vv=cross@ray/den;t=np.einsum('ij,ij->i',ac,cross)/den
            ok &= (u>=-1e-7)&(vv>=-1e-7)&(u+vv<=1.0000001)&(t>=0.)&(t<=best_depth)
            lamp_masks=getattr(self,"lamp_pick_masks",None)
            if lamp_masks is not None and i<len(lamp_masks) and len(lamp_masks[i])==len(faces):
                ok &= lamp_masks[i]
            if not np.any(ok):continue
            dist=np.where(ok,t,np.inf);j=int(np.argmin(dist));depth=float(dist[j])
            if depth<best_depth:best_depth=depth;best=i;self.last_face=(i,j);self.last_hit_point=origin+ray*depth
        return best
    def preset(self,name):
        self.pan=(0.,0.);self.target=np.zeros(3,dtype=float);self.free_look=False
        self.yaw,self.pitch={"Front":(0,0),"Rear":(180,0),"Left":(-90,0),"Right":(90,0),"Top":(0,89),"Under":(0,-89)}[name]
        self.update()



class ViewportCorner(QWidget):
    """Draw only the outer corner wedge, leaving the real GL view untouched."""
    def __init__(self,parent,corner):
        super().__init__(parent);self.corner=corner
        self.setAttribute(Qt.WA_TransparentForMouseEvents,True)
        self.setAttribute(Qt.WA_NoSystemBackground,True)
        self.setStyleSheet("background:transparent;border:0;")
    def paintEvent(self,event):
        r=float(min(self.width(),self.height()))
        outer=QPainterPath();outer.addRect(QRectF(0,0,r,r))
        inner=QPainterPath();x=-r if self.corner in (1,3) else 0.;y=-r if self.corner in (2,3) else 0.
        inner.addRoundedRect(QRectF(x,y,2*r,2*r),r,r)
        q=QPainter(self);q.setRenderHint(QPainter.Antialiasing,True);q.fillPath(outer.subtracted(inner),QColor("#11111a"));q.end()

class TyreFontSelector(QComboBox):
    """Read-only family picker: portable display faces first, system fonts below."""
    currentFontChanged=Signal(QFont)
    def __init__(self,parent=None):
        super().__init__(parent);self.setEditable(False)
        font_dir=HOME/"assets"/"fonts";families=set()
        try:entries=json.loads((font_dir/"manifest.json").read_text(encoding="utf8")).get("fonts",[])
        except (OSError,ValueError):entries=[]
        for entry in entries:
            try:
                file=font_dir/entry["file"];font_id=QFontDatabase.addApplicationFont(str(file))
                if font_id<0:continue
                loaded=QFontDatabase.applicationFontFamilies(font_id);family=entry.get("family")
                if family not in loaded:family=loaded[0] if loaded else None
                if not family or family.casefold() in families:continue
                families.add(family.casefold());self.addItem(family+"  |  "+str(entry.get("category","Custom")),family)
                self.setItemData(self.count()-1,QFont(family),Qt.FontRole)
            except (OSError,KeyError,TypeError,IndexError):continue
        if self.count():self.insertSeparator(self.count())
        for family in QFontDatabase.families():
            if family.casefold() not in families:self.addItem(family,family)
        self.currentIndexChanged.connect(lambda _:self.currentFontChanged.emit(self.currentFont()))
    def currentFont(self):
        return QFont(self.currentData() or QApplication.font().family())
    def setCurrentFont(self,font):
        family=font.family()
        for i in range(self.count()):
            if str(self.itemData(i) or "").casefold()==family.casefold():self.setCurrentIndex(i);return
        # Retain a previously saved family name even when this workstation
        # cannot render it, so loading never silently changes the project.
        self.addItem(family+" (unavailable on this PC)",family);self.setCurrentIndex(self.count()-1)

class RoundedViewport(QWidget):
    """Decorative corners only; no view mask or altered picking coordinates."""
    def __init__(self,view):
        super().__init__();self.view=view
        l=QVBoxLayout(self);l.setContentsMargins(0,0,0,0);l.addWidget(view)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
        self._corners=[ViewportCorner(self,i) for i in range(4)]
    def layout_corners(self):
        r=min(18,max(2,min(self.width(),self.height())//5));w=self.width();h=self.height()
        for corner,(x,y) in zip(self._corners,[(0,0),(w-r,0),(0,h-r),(w-r,h-r)]):
            corner.setGeometry(x,y,r,r);corner.show();corner.raise_()
    def resizeEvent(self,event):
        super().resizeEvent(event);self.layout_corners()
    def showEvent(self,event):
        super().showEvent(event);self.layout_corners()

class ShowroomStage(RoundedViewport):
    """A permanent viewport wrapper. Cards are real interactive Qt siblings."""
    def __init__(self,view):
        super().__init__(view);self.cards={};self.paint=False;self.fit_island=False;self.fit_collapsed=False
    def card(self,name):
        card=QFrame(self);card.setObjectName("showroomCard");card.hide();self.cards[name]=card;return card
    def set_paint(self,active):
        self.paint=bool(active)
        for name,card in self.cards.items():card.setVisible(self.fit_island and not self.paint if name=="fit" else self.paint);card.raise_()
        self.layout_cards()
    def set_fit_island(self,active,collapsed=False):
        self.fit_island=bool(active);self.fit_collapsed=bool(collapsed)
        card=self.cards.get("fit")
        if card:card.setVisible(self.fit_island and not self.paint);card.raise_()
        self.layout_cards()
    def resizeEvent(self,event):
        super().resizeEvent(event);self.layout_cards()
    def showEvent(self,event):
        super().showEvent(event);self.layout_cards()
    def layout_cards(self):
        if not self.cards:return
        w,h=self.width(),self.height();m=18
        if not self.paint:
            fit=self.cards.get("fit")
            if self.fit_island and fit:
                review=fit.property("reviewIsland") is True
                fw=min(570 if review else 475,max(340 if review else 320,int(w*(.43 if review else .39))),max(200,w-2*m))
                fh=55 if self.fit_collapsed else min(760 if review else 610,max(300 if review else 260,int(h*(.86 if review else .75))),max(100,h-2*m))
                fit.setFixedSize(fw,fh);fit.move(max(0,w-m-fw),max(0,h-m-fh));fit.raise_()
            self.layout_corners();return
        top=self.cards.get("title");left=self.cards.get("nav");right=self.cards.get("paint")
        if top:
            top.setFixedWidth(min(350,max(245,w-2*m)));top.adjustSize();top.move(m,m)
        # Adapt the two bottom cards to actual available width, preserving the
        # central hero car. They are stacked only on very narrow windows.
        split=w>=820
        collection=bool(left is not None and left.property("starterCollection"))
        navw=min(282,max(215,int(w*.19))) if collection else min(522,max(310,(w-3*m)//2))
        paintw=min(555,max(340,w-navw-3*m))
        if not split:navw=paintw=max(280,w-2*m)
        if right:
            right.setFixedWidth(paintw);right.adjustSize();right.move(max(m,w-m-right.width()),max(m,h-m-right.height()));right.raise_()
        if left:
            left.setFixedWidth(navw);left.adjustSize();left.move(m,max(m,h-m-left.height()-(right.height()+8 if right and not split else 0)));left.raise_()
        catalog=self.cards.get("catalog")
        if catalog is not None and catalog.isVisible():
            catalog.setFixedWidth(min(255,max(210,int(w*.2))));catalog.adjustSize();catalog.move(m,m);catalog.raise_()
            if top:top.hide()
        elif top:top.raise_()
        self.layout_corners()

class FitView(OrbitView):
    picture_picked=Signal(int)
    moved=Signal(int,float)
    target_selected=Signal(int)
    moved_vector=Signal(object)
    def __init__(self):
        super().__init__();self.gizmo=None;self.drag_axis=None;self.gizmo_factor=1.;self.reference_points=[];self.click_start=None;self.drag_plane=None
        self.garage_motion_state=None;self._motion_parts=None;self._motion_job=None;self.showroom_locked=False;self.paint_turntable_angle=0.;self.paint_turntable_enabled=False;self.paint_turntable_ids=frozenset()
        self._motion_start=0.;self._motion_timer=QTimer(self);self._motion_timer.setInterval(92)
        self._motion_timer.timeout.connect(self._tick_garage_motion)

    def set_showroom_lock(self,locked):
        self.showroom_locked=bool(locked);self.keys.clear();self.move_timer.stop();self.drag_axis=None;self.drag_plane=None;self.click_start=None
        self.setCursor(Qt.ArrowCursor if locked else Qt.OpenHandCursor)
    def keyPressEvent(self,e):
        if self.showroom_locked:e.accept();return
        super().keyPressEvent(e)
    def keyReleaseEvent(self,e):
        if self.showroom_locked:self.keys.clear();e.accept();return
        super().keyReleaseEvent(e)
    def wheelEvent(self,e):
        if self.showroom_locked and not getattr(self,"picture_pick_active",False):e.accept();return
        super().wheelEvent(e)
    def mouseDoubleClickEvent(self,e):
        if self.showroom_locked:e.accept();return
        super().mouseDoubleClickEvent(e)
    def move_tick(self):
        if self.showroom_locked:self.keys.clear();self.move_timer.stop();return
        super().move_tick()
    def _tick_garage_motion(self):
        if not self.isVisible() or not getattr(self,"garage_groups",{}) or "performance" in self.garage_groups:
            self._motion_timer.stop();self._motion_parts=None;self._motion_job=None;self.garage_motion_state=None;return
        from garage_scan_motion import request,frame_at,time
        if self._motion_parts is not self.parts:
            self._motion_parts=self.parts;self._motion_job=None;self._motion_start=0.;self.garage_motion_state=None
        if self._motion_job is None:self._motion_job=request(self.parts,self.doc)
        job=self._motion_job
        if job is None or not job.done():return
        try:frames=job.result()
        except Exception as exc:
            print("Diagnostic turntable unavailable:",exc,flush=True);self._motion_timer.stop();return
        if not frames:return
        if not self._motion_start:self._motion_start=time.monotonic()
        index=frame_at(self._motion_start)
        if self.garage_motion_state is None or index!=self.garage_motion_state[2]:
            self.garage_motion_state=(self.parts,frames,index);self.update()

    def cleanup(self):
        try:
            from garage_paint_residency import release_paint_view
            release_paint_view(self)
        except Exception as exc:print("Retained Paint cleanup:",exc,flush=True)
        super().cleanup()
    def initializeGL(self):
        super().initializeGL()
        try:
            from garage_render import GaragePreview
            improved=GaragePreview()
            original=self.renderer;self.renderer=improved
            if original:original.destroy()
        except Exception as exc:
            print("Paint lighting fallback:",exc,flush=True)
    def eye(self):
        eye=super().eye()
        if getattr(self,"garage_groups",{}):
            x,z=self.garage_center;floor=getattr(self,"garage_floor_y",-.45)
            # Real room, no dissolving walls. Keep the camera on its interior side.
            from garage_annex import width
            wing=width(getattr(self,"garage_lift_count",4)) if getattr(self,"garage_annex",False) else 0.
            eye=np.clip(eye,[x-3.48-wing,floor+.07,z-4.08],[x+3.48,floor+2.70,z+4.08])
        return eye
    def render_scene(self):
        if not getattr(self,"clean_shell",True):
            # Render the complete workshop at every camera position.
            # Never make walls/equipment disappear as the camera approaches.
            self.hidden=set(getattr(self,"showroom_hidden_vehicle_ids",()))
            if getattr(self,"garage_groups",{}) and "performance" not in self.garage_groups and self.isVisible() and not self._motion_timer.isActive():self._motion_timer.start()
            return super().render_scene()
        if not self.parts:return
        # Draw each car as a single nearest-surface translucent shell rather
        # than blending every internal and back-facing triangle repeatedly.
        floor=self.donor_grid_y if hasattr(self,"donor_grid_y") else min(float(p[2][p[-1],1].min()) for p in self.parts if len(p[-1]))
        glUseProgram(0);glDisable(GL_LIGHTING);glEnable(GL_DEPTH_TEST);glEnable(GL_BLEND)
        glDepthMask(False);glColor4f(.25,.28,.32,.30)
        glBegin(GL_LINES)
        for i in range(-12,13):
            t=i*.5
            glVertex3f(t,floor,-6);glVertex3f(t,floor,6)
            glVertex3f(-6,floor,t);glVertex3f(6,floor,t)
        glEnd();glDepthMask(True)
        glBindBuffer(GL_ARRAY_BUFFER,0);glBindBuffer(GL_ELEMENT_ARRAY_BUFFER,0)
        glEnableClientState(GL_VERTEX_ARRAY);glEnableClientState(GL_NORMAL_ARRAY)
        glEnable(GL_NORMALIZE);glEnable(GL_LIGHT0)
        glLightfv(GL_LIGHT0,GL_POSITION,(.4,1.,.7,0.));glLightfv(GL_LIGHT0,GL_DIFFUSE,(.70,.70,.70,1.))
        glLightModelfv(GL_LIGHT_MODEL_AMBIENT,(.45,.45,.45,1.))
        glEnable(GL_COLOR_MATERIAL);glColorMaterial(GL_FRONT_AND_BACK,GL_AMBIENT_AND_DIFFUSE)
        def draw(part):
            _,_,v,n,ix=part
            glVertexPointer(3,GL_FLOAT,0,np.ascontiguousarray(v,dtype=np.float32))
            glNormalPointer(GL_FLOAT,0,np.ascontiguousarray(n,dtype=np.float32))
            glDrawElements(GL_TRIANGLES,len(ix),GL_UNSIGNED_INT,np.ascontiguousarray(ix,dtype=np.uint32))
        for group in ({1,3},{0,2,4,5}):
            batch=[p for p in self.parts if p[1] in group]
            if not batch:continue
            glClear(GL_DEPTH_BUFFER_BIT|GL_STENCIL_BUFFER_BIT)
            glDisable(GL_BLEND);glDisable(GL_LIGHTING)
            glDepthMask(True);glDepthFunc(GL_LESS);glColorMask(False,False,False,False)
            for part in batch:draw(part)
            glColorMask(True,True,True,True);glDepthMask(False);glDepthFunc(GL_EQUAL)
            glEnable(GL_BLEND);glEnable(GL_LIGHTING)
            glEnable(GL_STENCIL_TEST);glStencilMask(0xff);glStencilFunc(GL_EQUAL,0,0xff);glStencilOp(GL_KEEP,GL_KEEP,GL_INCR)
            for part in batch:
                c=self.rows[part[1]]["linear"];glColor4f(*c);draw(part)
            glDisable(GL_STENCIL_TEST);glDepthMask(True)
        glDisable(GL_LIGHTING);glDisable(GL_LIGHT0);glDisable(GL_COLOR_MATERIAL);glDisable(GL_NORMALIZE)
        glDisableClientState(GL_NORMAL_ARRAY);glDisableClientState(GL_VERTEX_ARRAY)
        glDepthFunc(GL_LESS);glDepthMask(True)
    def units_per_pixel(self,p):
        depth=float(-(self.rotation()@(np.asarray(p)-self.eye()))[2])
        return max(1e-9,depth)*2*math.tan(math.radians(17.5))/max(self.height(),1)
    def gizmo_length(self,p):
        return 42*self.units_per_pixel(p)
    def paintGL(self):
        super().paintGL()
        glDisable(GL_DEPTH_TEST);glLineWidth(2.)
        glBegin(GL_LINES)
        # View-facing reference markers stay compact at every camera distance.
        rot=self.rotation().T
        for index,point in self.reference_points:
            radius=self.units_per_pixel(point)*16
            if self.project_point(point) is None:continue
            col=(1.,.15,.70) if index==1 else (.10,.95,1.)
            glColor3f(*col)
            for k in range(32):
                a=k*math.tau/32;b=(k+1)*math.tau/32
                glVertex3f(*(point+rot@np.array([radius*math.cos(a),radius*math.sin(a),0.])))
                glVertex3f(*(point+rot@np.array([radius*math.cos(b),radius*math.sin(b),0.])))
            for axis in range(2):
                vec=rot[:,axis]*radius*.45;glVertex3f(*(point-vec));glVertex3f(*(point+vec))
        if self.gizmo is not None:
            center,_=self.gizmo;length=self.gizmo_length(center)
            self.gizmo=(center,length)
            if self.project_point(center) is not None:
                for axis,color in enumerate(((1.,.18,.16),(.25,1.,.35),(.23,.52,1.))):
                    d=np.eye(3)[axis];end=center+d*length;glColor3f(*color)
                    glVertex3f(*center);glVertex3f(*end)
                    for perp in np.eye(3):
                        if abs(perp@d)<.5:
                            glVertex3f(*end);glVertex3f(*(end-d*length*.23+perp*length*.12))
                            glVertex3f(*end);glVertex3f(*(end-d*length*.23-perp*length*.12))
        glEnd();glLineWidth(1.);glEnable(GL_DEPTH_TEST)
    def project_point(self,p):
        if not hasattr(self,"matrix"):return None
        m=np.asarray(self.matrix.data(),dtype=float).reshape(4,4,order="F")
        q=m@np.r_[p,1.]
        if q[3]<=1e-6:return None
        q=q[:3]/q[3]
        return np.array([(q[0]+1)*self.width()/2,(1-q[1])*self.height()/2])
    def mousePressEvent(self,e):
        if self.showroom_locked:
            if getattr(self,"picture_pick_active",False):
                self.prev=e.position();self.start=e.position();self.dragged=False
                if e.button()==Qt.RightButton:self.setCursor(Qt.ClosedHandCursor)
            e.accept();return
        if e.button()==Qt.LeftButton:self.click_start=np.array([e.position().x(),e.position().y()])
        if e.button()==Qt.LeftButton and self.gizmo is not None:
            center,_=self.gizmo;length=self.gizmo_length(center);start=self.project_point(center);p=np.array([e.position().x(),e.position().y()])
            best=None
            if start is not None:
                for axis in range(3):
                    end=self.project_point(center+np.eye(3)[axis]*length)
                    if end is None:continue
                    d=end-start;z=float(d@d)
                    if z<100:continue
                    t=float(np.clip((p-start)@d/z,.42,1.2))
                    dist=np.linalg.norm(p-start-t*d)
                    if dist<10 and (best is None or dist<best[0]):best=(dist,axis,d,length)
            if best:
                self.drag_axis=best[1];self.drag_direction=best[2];self.drag_length=best[3];self.drag_prev=p
                self.setCursor(Qt.SizeAllCursor);e.accept();return
        if e.button()==Qt.LeftButton:
            p=np.array([e.position().x(),e.position().y()]);hits=[]
            for idx,point in self.reference_points:
                screen=self.project_point(point)
                if screen is not None:
                    dist=np.linalg.norm(p-screen)
                    if dist<=23:hits.append((dist,idx,point))
            if hits:
                _,idx,point=min(hits,key=lambda x:x[0]);self.target_selected.emit(idx)
                self.drag_plane=self.units_per_pixel(point)/self.gizmo_factor;self.drag_prev=p;self.setCursor(Qt.SizeAllCursor);e.accept();return
        super().mousePressEvent(e)
    def mouseMoveEvent(self,e):
        if self.showroom_locked:
            if getattr(self,"picture_pick_active",False) and e.buttons()&Qt.RightButton:
                delta=e.position()-self.prev;self.prev=e.position();self.yaw+=delta.x()*.17;self.pitch=min(89.,max(-89.,self.pitch+delta.y()*.17));self.update()
            e.accept();return
        if self.drag_plane is not None and e.buttons()&Qt.LeftButton:
            p=np.array([e.position().x(),e.position().y()]);delta=p-self.drag_prev;self.drag_prev=p
            self.moved_vector.emit(self.rotation().T@np.array([delta[0],-delta[1],0.])*self.drag_plane)
            e.accept();return
        if self.drag_axis is not None and e.buttons()&Qt.LeftButton:
            p=np.array([e.position().x(),e.position().y()]);delta=p-self.drag_prev;self.drag_prev=p
            d=self.drag_direction;value=float(delta@d/(d@d))*self.drag_length/self.gizmo_factor
            if abs(value)>1e-6:self.moved.emit(self.drag_axis,value)
            e.accept();return
        super().mouseMoveEvent(e)
    def mouseReleaseEvent(self,e):
        if self.showroom_locked:
            if e.button()==Qt.RightButton and getattr(self,"picture_pick_active",False):self.setCursor(Qt.CrossCursor)
            if e.button()==Qt.LeftButton and getattr(self,"picture_pick_active",False) and (e.position()-self.start).manhattanLength()<5:
                hit=self.pick(e.position().x(),e.position().y())
                if hit is not None:self.picture_picked.emit(hit)
            e.accept();return
        if self.drag_plane is not None:
            self.drag_plane=None;self.click_start=None;self.setCursor(Qt.OpenHandCursor);e.accept();return
        if self.drag_axis is not None:
            self.drag_axis=None;self.setCursor(Qt.OpenHandCursor);e.accept();return
        if e.button()==Qt.LeftButton and self.click_start is not None:
            q=np.array([e.position().x(),e.position().y()]);d=np.linalg.norm(q-self.click_start);self.click_start=None
            if d<5:
                hits=[]
                for idx,point in self.reference_points:
                    screen=self.project_point(point)
                    if screen is not None and np.linalg.norm(q-screen)<18:hits.append((np.linalg.norm(q-screen),idx))
                if hits:self.target_selected.emit(min(hits)[1])
        super().mouseReleaseEvent(e)

from paint_gradient_ui import GradientControlsMixin
from paint_decals_ui import PictureControls
class DonorFit(QWidget,GradientControlsMixin,PictureControls):
    def __init__(self,studio):
        super().__init__(studio)
        from donor_fit import anchors,source_grip
        self.studio=studio;self.source=studio.current;self.exterior_only=getattr(studio,"alignment_mode","full")=="exterior";self.control_mode=getattr(studio,"control_mode","easy");self.wheel_tweak_open=False;self._fit_split_sizes=None;self.easy_fit_stage=0;self.manual_align_open=False;self._fit_camera_state=None;self._paint_camera_job=None;self.paint_camera_destination="podium"
        self.setWindowTitle("Donor alignment")
        self.setStyleSheet(STYLE)
        cache=getattr(studio,"review_cache",None);door_count=studio.door_count.currentText();path=self.source
        def prepare_source():
            if cache is not None and cache[0]==(path,door_count,True):
                _,doc,blob,islands,groups,_,_=cache
            else:
                doc,blob=read_geometry_source(path);islands=geometry_islands(doc,blob)
                from geometry_candidates import manual_door_groups
                groups=manual_door_groups(doc,blob,smart_groups(doc,islands,door_count,blob),studio.manual_doors,studio.face_overrides)
            parts,bounds=self.world_parts(doc,blob)
            candidate,width,faces,note=source_grip(doc,groups,islands,parts)
            return doc,blob,parts,bounds,groups,candidate,width,faces,note
        doc,self.source_blob,self.source_parts,self.source_bounds,groups,candidate,self.source_width,source_faces,note=load_with_progress(studio,"Preparing donor alignment and reviewed steering geometry...",prepare_source);self.source_doc=doc;self.source_uv=list(self.source_parts.source)
        self.source_door_groups=tuple(g["name"] for g in groups if g.get("role")=="door")
        self.source_requires_doors=any(studio.decisions.get(name) is True for name in self.source_door_groups)
        global_faces=np.zeros(sum(len(p[-1])//3 for p in self.source_parts),dtype=bool);global_faces[np.asarray(source_faces,dtype=int)]=True
        steering_group=next((g for g in groups if g["role"]=="steering"),None)
        if steering_group is not None:
            for face,name in studio.face_overrides.items():
                face=int(face)
                if 0<=face<len(global_faces):global_faces[face]=name==steering_group["name"]
        sizes=np.cumsum([len(p[-1])//3 for p in self.source_parts]);self.source_masks=np.split(global_faces,sizes[:-1])
        self.source_anchor=np.asarray(candidate if candidate is not None else [0.,0.,0.]);self.measured_source_anchor=self.source_anchor.copy() if candidate is not None and steering_group is not None else None;self._source_marker_edited=False;self.source_confirmed=bool(candidate is not None and steering_group is not None and studio.decisions.get(steering_group["name"]) is True);self.import_yaw=0
        order=["Front left","Front right","Rear left","Rear right"]
        wheel_groups=[next((g for g in groups if g["role"]=="wheel" and suffix in g["name"]),None) for suffix in order]
        from review_geometry_edits import corrected_wheels
        wheel_groups=corrected_wheels(wheel_groups,self.source_parts,studio.face_overrides)
        self.source_wheels=np.asarray([(np.asarray(g["lo"])+g["hi"])/2 for g in wheel_groups]) if all(wheel_groups) else None
        self.source_floor=np.asarray([g["lo"][1] for g in wheel_groups]) if all(wheel_groups) else None
        self.wheel_labels_physical=bool(all(wheel_groups) and all("explicit matching source wheel corner" in g.get("confidence","") or "physical front from validated" in g.get("confidence","") for g in wheel_groups))
        if self.exterior_only:
            from donor_fit import exterior_anchor
            if self.source_wheels is None:raise ValueError("Exterior-only alignment needs all four wheel groups. Correct the wheels in Review first.")
            self.source_anchor=exterior_anchor(self.source_wheels,self.source_floor)
            self.source_confirmed=True
            self.source_masks=[np.zeros_like(mask) for mask in self.source_masks]
            note="Exterior-only alignment uses measured wheel centres and tyre contacts; no steering reference required."
        self.wheel_face_masks=[]
        face_count=sum(len(p[-1])//3 for p in self.source_parts)
        wheel_owner=np.full(face_count,-1,dtype=np.int8)
        if all(wheel_groups):
            for i,g in enumerate(wheel_groups):wheel_owner[g["faces"]]=i
        self.wheel_face_masks=np.split(wheel_owner,sizes[:-1])
        from geometry_candidates import sidewall_faces
        sidewall_mask,self.sidewall_coverage=load_with_progress(studio,"Measuring tyres and sidewalls...",lambda:sidewall_faces(doc,self.source_parts,[g for g in wheel_groups if g is not None]))
        self.sidewall_masks=np.split(sidewall_mask,sizes[:-1]);self.sidewall_custom=QColor("#ff4ccd")
        self.sidewall_total=int(sidewall_mask.sum());self.tyre_text_cache=None;self.tyre_text_meshes=[];self.tyre_text_color=QColor("white")
        handling_file=HOME/"stock-suspension.json"
        self.stock_suspension=json.loads(handling_file.read_text(encoding="utf-8")) if handling_file.is_file() else {}

        metric_path=HOME/"donor-fit-metrics.json";self.metric_data=json.loads(metric_path.read_text(encoding="utf-8")) if metric_path.is_file() else {}

        self.paint_colour=None;self.paint_gradient=None;self.paint_slots=set();self.paint_solid=False;self.paint_finish="Original";self.paint_mode=False
        self.paint_layer="primary";self.paint_extra={k:{"colour":None,"materials":[],"solid":False,"finish":"Original","gradient":None} for k in ("secondary","interior")}
        self.note=note;self.ghost=None;self.ghost_index=None;self.donor_cache={};self.donor_parts=[];self.donor_anchors={};self.center=np.zeros(3);self.factor=1.;self.ready=False
        self._wheel_refresh_timer=QTimer(self);self._wheel_refresh_timer.setSingleShot(True);self._wheel_refresh_timer.setInterval(65);self._wheel_refresh_timer.timeout.connect(self.refresh)
        layout=QVBoxLayout(self);title=QLabel("DONOR ALIGNMENT");self.fit_title=title;title.setObjectName("title");layout.addWidget(title)
        hint=QLabel("Fit your car over a stock vehicle. Follow the four steps below.")
        hint.setWordWrap(True);layout.addWidget(hint);self.fit_hint=hint;self.fit_hint_text=hint.text()
        bar=QHBoxLayout();layout.addLayout(bar)
        self.donor=QComboBox(self);self.donor.hide()
        self.vehicle_button=QPushButton("Vehicles  ▾");self.vehicle_button.setCheckable(True);self.vehicle_button.setObjectName("primary");bar.addWidget(self.vehicle_button)
        self.donor_label=QLabel("Choose a donor");bar.addWidget(self.donor_label,1)
        entries=donor_entries()
        if not entries:raise ValueError("No compatible local donor GLBs. Open Local resources and select the extracted stock vehicle folder.")
        selected={entry["id"] for entry in entries}
        self.specialty_count=sum(e["id"] in selected and e["doors"]==0 for e in entries)
        for e in entries:
            if e["id"] in selected and (e["doors"]!=0 or not self.source_requires_doors):
                label=f'{e["doors"]} doors' if e["doors"] else "Specialty / no standard door pair"
                self.donor.addItem(f'{e["class"]} | {label} | {e["name"]}',e)
        refpath=HOME/"donor-bike-references.json";self.reference_bikes=[{**e,"path":str(get_path("donor_models")/(e["id"]+".glb"))} for e in json.loads(refpath.read_text(encoding="utf8")) if get_path("donor_models") and (get_path("donor_models")/(e["id"]+".glb")).is_file()] if refpath.is_file() else []
        self.catalogue_panel=QFrame();self.catalogue_panel.setObjectName("donorCatalogue");self.catalogue_panel.setStyleSheet("""
QFrame#donorCatalogue {border:1px solid transparent;border-radius:13px;background:#171321;}
QFrame#donorCatalogue QLabel {background:transparent;border:0;}
QFrame#donorCatalogue QListWidget {background:#191423;border:0;border-radius:9px;padding:4px;outline:none;}
QFrame#donorCatalogue QListWidget::item {padding:10px 7px;margin:2px;border:1px solid transparent;border-radius:7px;color:#ede2f6;}
QFrame#donorCatalogue QListWidget::item:hover {background:#382647;border-color:#63447d;}
QFrame#donorCatalogue QListWidget::item:selected {background:#69369e;border-color:#ac79e0;color:white;font-weight:600;}
QFrame#donorCatalogue QListWidget::item:disabled {color:#8c809c;}
QFrame#donorCatalogue QPushButton {border-radius:8px;}
""")
        self.catalogue_panel.setMinimumWidth(245)
        cl=QVBoxLayout(self.catalogue_panel);cl.setContentsMargins(8,8,8,8)
        self.catalogue_back=QPushButton("‹ Back");self.catalogue_back.clicked.connect(self.catalogue_go_back);cl.addWidget(self.catalogue_back)
        self.catalogue_title=QLabel("CHOOSE DONOR");self.catalogue_title.setObjectName("title");cl.addWidget(self.catalogue_title)
        self.catalogue_path=QLabel("1  Choose seat count / class");self.catalogue_path.setWordWrap(True);cl.addWidget(self.catalogue_path)
        self.catalogue_stack=QStackedWidget();cl.addWidget(self.catalogue_stack,1)
        self.catalogue_done=QPushButton("Done comparing donors");self.catalogue_done.setObjectName("primary");self.catalogue_done.setMinimumHeight(38);self.catalogue_done.clicked.connect(self.done_donor_comparison);cl.addWidget(self.catalogue_done)
        def column():
            block=QWidget();col=QVBoxLayout(block);col.setContentsMargins(0,0,0,0)
            choices=QListWidget();choices.setWordWrap(True);choices.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);choices.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding);col.addWidget(choices,1)
            self.catalogue_stack.addWidget(block);return block,choices
        self.door_panel,self.door_list=column()
        self.class_panel,self.class_list=column()
        self.car_panel,self.car_list=column()
        self.catalogue_back.setEnabled(False)
        for count,label in ((-1,"All compatible cars"),(1,"One-seater"),(2,"Two-seater"),(4,"Four-seater"),(-3,"Other seating"),(0,"Specialty / no standard door pair")):
            n=sum(self.donor_compatible(self.donor.itemData(i)) and donor_matches_filter(self.donor.itemData(i),count) for i in range(self.donor.count()))
            if count==-3 and not n:continue
            if count==0:n=self.specialty_count
            item=QListWidgetItem(f"{label} ({n})");item.setData(Qt.UserRole,count)
            if count==0:
                item.setToolTip("Four-wheel specialty donors; no conventional door pair. Available only for imports without reviewed moving doors.")
                if self.source_requires_doors or not n:item.setFlags(item.flags()&~Qt.ItemIsEnabled&~Qt.ItemIsSelectable)
            if count not in (-1,0) and not n:item.setFlags(item.flags()&~Qt.ItemIsEnabled&~Qt.ItemIsSelectable)
            if count==1:item.setToolTip("One native occupant position; ideal starting point for single-seat race cars and buggies. Check wheelbase and handling before export.")
            self.door_list.addItem(item)
        if self.reference_bikes:
            item=QListWidgetItem(f"Motorcycles ({len(self.reference_bikes)} references)");item.setData(Qt.UserRole,-2)
            item.setToolTip("Stock references only. Two-wheel fit, handlebar binding, and export are not supported yet.");self.door_list.addItem(item)
        self.door_list.itemClicked.connect(self.browse_door)
        best=QPushButton("Best fit - wheels first" if self.exterior_only else "Best fit • steering first");best.clicked.connect(self.browse_best);cl.insertWidget(3,best)
        self.class_list.itemClicked.connect(self.browse_class)
        self.car_list.itemClicked.connect(self.browse_car)
        self.car_list.setMouseTracking(True);self.car_list.viewport().setMouseTracking(True)
        self.car_list.itemEntered.connect(self.queue_ghost);self.car_list.viewport().installEventFilter(self)
        self.hover_timer=QTimer(self);self.hover_timer.setSingleShot(True);self.hover_timer.setInterval(450);self.hover_timer.timeout.connect(self.show_ghost)
        self.catalogue_panel.hide()
        self.vehicle_button.toggled.connect(self.toggle_donor_catalogue)
        self.auto=QPushButton("Auto-align wheels" if self.exterior_only else "Auto-align steering");self.auto.setObjectName("primary");self.auto.clicked.connect(self.align);bar.addWidget(self.auto)
        r=QPushButton("Reset fit");r.clicked.connect(self.reset_fit);bar.addWidget(r)
        self.save=QPushButton("Save alignment");self.save.clicked.connect(self.save_fit);bar.addWidget(self.save)
        self.export_fitted=QPushButton("Final fit");self.export_fitted.setObjectName("primary");self.export_fitted.clicked.connect(lambda:self.select_fit_island_tab(2));bar.addWidget(self.export_fitted);self.fit_top_controls=[self.vehicle_button,self.donor_label,self.auto,r,self.save]
        self.paint_back_button=QPushButton("Back to fit");self.paint_back_button.clicked.connect(studio.fit_donor);self.paint_back_button.hide();bar.insertWidget(0,self.paint_back_button)
        # Four explicit guided actions; they operate the existing fit controls.
        # Highlight the next suggested action, never pretend a fit is verified.
        self.easy_fit_checklist=QFrame();self.easy_fit_checklist.setObjectName("importCard");layout.addWidget(self.easy_fit_checklist)
        ef=QVBoxLayout(self.easy_fit_checklist);ef.setContentsMargins(10,7,10,7);ef.setSpacing(4)
        buttons=QHBoxLayout();ef.addLayout(buttons);self.easy_fit_buttons=[]
        for i,(label,action) in enumerate((("1 Check wheels / floor",self.easy_check_wheels),("2 Choose donor",self.easy_choose_donor),("3 Adjust car position",self.easy_refine_alignment),("4 Confirm and paint",self.easy_finish_fit))):
            b=QPushButton(label);b.setObjectName("stepButton");b.clicked.connect(action);buttons.addWidget(b);self.easy_fit_buttons.append(b)
        steering_line=QHBoxLayout();ef.addLayout(steering_line)
        self.steering_fit_ack=QCheckBox("Donor and wheels aligned");self.steering_fit_ack.toggled.connect(self._ack_steering_alignment);steering_line.addWidget(self.steering_fit_ack)
        self.steering_addon_button=QPushButton("Add steering wheel");self.steering_addon_button.setObjectName("stepButton");self.steering_addon_button.clicked.connect(studio.open_fit_steering);self.steering_addon_button.setEnabled(False);steering_line.addWidget(self.steering_addon_button)
        from addon_commit import STEERING_REPLACEMENT_ENABLED
        if not STEERING_REPLACEMENT_ENABLED:self.steering_fit_ack.hide();self.steering_addon_button.hide()
        self.easy_fit_guidance=QLabel();self.easy_fit_guidance.setWordWrap(True);self.easy_fit_guidance.setObjectName("stepHint");ef.addWidget(self.easy_fit_guidance)
        split=QSplitter();self.fit_split=split;split.setHandleWidth(12);layout.addWidget(split,1)
        split.addWidget(self.catalogue_panel);split.setCollapsible(0,False)
        self.view=getattr(studio,"_catalog_retained_view",None) or FitView();studio._catalog_retained_view=None;self.view.perspective=True;self.view.moved.connect(self.drag_move);self.view.moved_vector.connect(self.drag_vector);self.showroom_stage=ShowroomStage(self.view);split.addWidget(self.showroom_stage)
        scroll=QScrollArea();self.fit_scroll=scroll;scroll.setWidgetResizable(True);scroll.setMinimumWidth(355);scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        panel=QWidget();panel.setObjectName("fitInspectorContent");panel.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred);panel_layout=QVBoxLayout(panel);panel_layout.setContentsMargins(6,4,6,4);scroll.setWidget(panel);split.addWidget(scroll);split.setSizes([0,800,415]);split.setStretchFactor(0,0);split.setStretchFactor(1,1);split.setStretchFactor(2,0)
        self.fit_island_card=self.showroom_stage.card("fit");self.fit_island_collapsed=False
        self.fit_island_layout=QVBoxLayout(self.fit_island_card);self.fit_island_layout.setContentsMargins(12,10,12,10);self.fit_island_layout.setSpacing(7)
        fit_heading=QHBoxLayout();self.fit_island_layout.addLayout(fit_heading)
        heading=QVBoxLayout();heading.setSpacing(2);fit_heading.addLayout(heading,1)
        label=QLabel("STEP 03 / FIT");label.setObjectName("showroomEyebrow");heading.addWidget(label)
        fit_title=QLabel("Align & fit");fit_title.setObjectName("showroomHeading");heading.addWidget(fit_title)
        self.fit_island_toggle=QPushButton("Hide controls");self.fit_island_toggle.setObjectName("stepButton");self.fit_island_toggle.clicked.connect(self.toggle_fit_island);fit_heading.addWidget(self.fit_island_toggle)
        self.fit_island_tab_row=QWidget();fit_tabs_row=QHBoxLayout(self.fit_island_tab_row);fit_tabs_row.setContentsMargins(0,0,0,0);fit_tabs_row.setSpacing(5);self.fit_island_layout.addWidget(self.fit_island_tab_row)
        self.fit_island_tab_group=QButtonGroup(self);self.fit_island_tab_group.setExclusive(True);self.fit_island_tabs=[]
        for i,name in enumerate(("Align car","Wheel fit","Final fit")):
            tab=QPushButton(name);tab.setObjectName("modeToggle");tab.setCheckable(True);tab.setMinimumHeight(36)
            self.fit_island_tab_group.addButton(tab,i);fit_tabs_row.addWidget(tab,1);self.fit_island_tabs.append(tab)
            tab.clicked.connect(lambda _,j=i:self.select_fit_island_tab(j))
        self.fit_island_tabs[0].setChecked(True)
        self.fit_next_card=QWidget();nextrow=QHBoxLayout(self.fit_next_card);nextrow.setContentsMargins(0,4,0,0);nextrow.setSpacing(6)
        self.fit_next_action=QPushButton("Check wheels →");self.fit_next_action.setObjectName("primary");self.fit_next_action.setMinimumHeight(42);self.fit_next_action.clicked.connect(self.next_fit_action);nextrow.addWidget(self.fit_next_action,1);self.fit_next_card.hide()
        self.paint_title_card=self.showroom_stage.card("title");pt=QVBoxLayout(self.paint_title_card);pt.setContentsMargins(17,13,17,13);pt.setSpacing(3)
        eye=QLabel("STEP 04  /  SHOWROOM");eye.setObjectName("showroomEyebrow");pt.addWidget(eye)
        heading=QLabel("Look & finish");heading.setObjectName("showroomHeading");pt.addWidget(heading)
        caption=QLabel("Preview your car’s original materials and paint.");caption.setWordWrap(True);caption.setObjectName("stepHint");pt.addWidget(caption)
        self.paint_toolbar=self.showroom_stage.card("nav")
        nav=QVBoxLayout(self.paint_toolbar);nav.setContentsMargins(12,10,12,10);nav.setSpacing(7)
        pbar=QHBoxLayout();pbar.setSpacing(5);nav.addLayout(pbar)
        self.paint_layer_group=QButtonGroup(self);self.paint_layer_group.setExclusive(True);self.paint_layer_buttons={}
        for layer,name in (("primary","Primary"),("secondary","Secondary"),("interior","Interior Trim")):
            button=QPushButton(name);button.setObjectName("modeToggle");button.setCheckable(True);button.setAccessibleName(name+" paint layer")
            self.paint_layer_group.addButton(button);self.paint_layer_buttons[layer]=button;pbar.addWidget(button,1)
            button.clicked.connect(lambda _,k=layer:self.select_paint_layer(k))
        self.paint_layer_buttons["primary"].setChecked(True)
        navrow=QHBoxLayout();navrow.setSpacing(5);nav.addLayout(navrow)
        self.paint_footer=QFrame();self.paint_footer.hide();footer=QHBoxLayout(self.paint_footer);footer.setContentsMargins(4,5,4,2)
        footer.addStretch(1)
        bar.removeWidget(self.paint_back_button);footer.addWidget(self.paint_back_button)
        self.paint_next=QPushButton("Next: Export / Install  >");self.paint_next.setObjectName("paintAccent");self.paint_next.clicked.connect(studio.next_from_fit);footer.addWidget(self.paint_next)
        layout.addWidget(self.paint_footer)
        self.paint_control_card=self.showroom_stage.card("paint");pc=QVBoxLayout(self.paint_control_card);pc.setContentsMargins(16,12,16,12);pc.setSpacing(7)
        paintbody=QHBoxLayout();paintbody.setSpacing(14);pc.addLayout(paintbody)
        colour_column=QVBoxLayout();colour_column.setSpacing(5);paintbody.addLayout(colour_column,3)
        fin_column=QVBoxLayout();fin_column.setSpacing(5);paintbody.addLayout(fin_column,2)
        ey=QLabel("PAINT");ey.setObjectName("showroomEyebrow");colour_column.addWidget(ey)
        self.paint_status=QLabel("Original colour");self.paint_status.setWordWrap(True);self.paint_status.setObjectName("showroomColour");colour_column.addWidget(self.paint_status)
        swatches=QHBoxLayout();swatches.setSpacing(5);colour_column.addLayout(swatches)
        self.paint_swatch_buttons={}
        for name,cl in (("Yellow","#d8b820"),("Blue","#398fbc"),("White","#e3e0dd"),("Purple","#694995"),("Pink","#e5a4cf"),("Graphite","#53545e"),("Black","#171717")):
            b=QPushButton("");b.setCheckable(True);b.setFixedSize(29,29);b.setToolTip(name+" "+cl.upper());b.setAccessibleName(name);b.clicked.connect(lambda _,c=cl:self.set_paint(QColor(c)));swatches.addWidget(b);self.paint_swatch_buttons[cl]=(b,name)
        swatches.addStretch(1)
        color_actions=QHBoxLayout();color_actions.setSpacing(4);colour_column.addLayout(color_actions)
        pick=QPushButton("Custom");pick.setObjectName("stepButton");pick.clicked.connect(self.choose_paint);color_actions.addWidget(pick)
        original=QPushButton("Original");original.setObjectName("stepButton");original.clicked.connect(self.reset_paint);color_actions.addWidget(original)
        self.paint_surface_button=QPushButton("Choose paint materials");self.paint_surface_button.setObjectName("stepButton");self.paint_surface_button.clicked.connect(self.choose_paint_materials);colour_column.addWidget(self.paint_surface_button)
        self.add_gradient_ui(colour_column,pc)
        self.create_picture_controls(colour_column)
        fin=QLabel("Finish");fin.setObjectName("stepHint");fin_column.addWidget(fin)
        self.finish_picker=QComboBox(self);self.finish_picker.hide();self.finish_picker.addItems(["Original","Matte","Gloss"]);self.finish_picker.currentTextChanged.connect(self.change_finish)
        self.finish_chips={};fg=QButtonGroup(self);self.finish_chip_group=fg;fg.setExclusive(True)
        chips=QHBoxLayout();chips.setSpacing(5);fin_column.addLayout(chips)
        for name in ("Matte","Gloss"):
            b=QPushButton(name);b.setObjectName("finishChip");b.setCheckable(True);fg.addButton(b);chips.addWidget(b);b.clicked.connect(lambda _,n=name:self.change_finish(n));self.finish_chips[name]=b
        rim_title=QLabel("Wheel rim finish");rim_title.setObjectName("stepHint");fin_column.addWidget(rim_title)
        self.rim_finish="Original";self.rim_finish_chips={};self.rim_finish_group=QButtonGroup(self);self.rim_finish_group.setExclusive(True)
        for pair in (("Original","Matte"),("Satin","Gloss")):
            line=QHBoxLayout();line.setSpacing(5);fin_column.addLayout(line)
            for name in pair:
                b=QPushButton(name);b.setObjectName("finishChip");b.setCheckable(True);b.setToolTip("Wheel rim finish only; rubber and brake parts stay unchanged.")
                self.rim_finish_group.addButton(b);line.addWidget(b,1);self.rim_finish_chips[name]=b;b.clicked.connect(lambda _,n=name:self.change_rim_finish(n))
        self.rim_finish_chips["Original"].setChecked(True)
        turn=QHBoxLayout();turn.setSpacing(5);fin_column.addLayout(turn)
        self.turntable_left=QPushButton("◀");self.turntable_right=QPushButton("▶")
        for b,angle,name in ((self.turntable_left,-3.,"Rotate car left"),(self.turntable_right,3.,"Rotate car right")):
            b.setObjectName("stepButton");b.setAccessibleName(name);b.setAutoRepeat(True);b.setAutoRepeatDelay(250);b.setAutoRepeatInterval(50);b.setEnabled(False);b.clicked.connect(lambda _,v=angle:self.rotate_turntable(v))
        turn.addWidget(self.turntable_left);caption=QLabel("Rotate (A/D)");caption.setAlignment(Qt.AlignCenter);caption.setObjectName("stepHint");turn.addWidget(caption,1);turn.addWidget(self.turntable_right)
        from paint_rotation_keys import PaintRotationKeys
        self.turntable_shortcuts=[]
        self.paint_rotation_keys=PaintRotationKeys(self,lambda:self.turntable_left.isEnabled() and self.paint_mode,self.rotate_turntable,3.)
        fin_column.addStretch();pc.addWidget(self.gradient_panel)
        self.fit_tabs=QTabWidget();self.fit_tabs.currentChanged.connect(self.sync_fit_island_tab);self.fit_tabs.setObjectName("fitTabs");self.fit_tabs.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred);self.fit_tabs.setUsesScrollButtons(True);self.fit_tabs.tabBar().setExpanding(False);self.fit_tabs.setStyleSheet("""
QTabWidget#fitTabs::pane {border:0;border-radius:11px;background:#191522;top:3px;}
QTabWidget#fitTabs QTabBar::tab {background:#241c30;color:#dccde9;border:1px solid transparent;border-radius:8px;padding:9px 11px;margin-right:4px;font-weight:600;min-width:62px;}
QTabWidget#fitTabs QTabBar::tab:hover {background:#382747;border-color:#8a5ab1;}
QTabWidget#fitTabs QTabBar::tab:selected {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #9250bb,stop:1 #5e2f87);color:#fff;border:1px solid #d28df5;}
QTabWidget#fitTabs QTabBar::tab:disabled {color:#8d829d;background:#1c1825;}
""");panel_layout.addWidget(self.fit_tabs)
        def fit_page(name):
            page=QWidget();page.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred);vertical=QVBoxLayout(page);vertical.setContentsMargins(7,8,7,8);self.fit_tabs.addTab(page,name);return vertical
        pl=fit_page("Align car");wheel_page=fit_page("Wheel fit");tyre_page=fit_page("Final fit");paint_page=fit_page("Paint");advanced=fit_page("Precision")
        for i,tip in enumerate(("Match the imported car to the donor.","Position and size the wheels.","Final stance, camber, tyre colour and optional lettering before Paint.","Paint materials and garage settings.","Advanced alignment measurements.")):self.fit_tabs.setTabToolTip(i,tip)
        self.paint_advanced=QWidget();pal=QVBoxLayout(self.paint_advanced);pal.setContentsMargins(0,0,0,0);paint_page.addWidget(self.paint_advanced,1)
        label=QLabel("Complete Control: assign exact materials to the selected paint layer.");label.setWordWrap(True);pal.addWidget(label)
        self.paint_list=QListWidget();pal.addWidget(self.paint_list,1)
        from paint_choice import geometric_body_candidates
        detected=geometric_body_candidates(doc,self.source_parts,self.source_bounds,self.wheel_face_masks,self.source_masks)
        self.suggested_paint_layers=detected;self.paint_assignment_reviewed=False
        for layer in self.paint_extra:self.paint_extra[layer]["materials"]=list(detected.get(layer,[]))
        for i,m in enumerate(doc.get("materials",[])):
            item=QListWidgetItem(m.get("name",f"Material {i}"));item.setData(Qt.UserRole,i);item.setFlags(item.flags()|Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if i in detected["primary"] else Qt.Unchecked);self.paint_list.addItem(item)
        self.paint_slots=set(detected["primary"]);self.paint_list.itemChanged.connect(self.update_paint_slots)
        self.paint_solid_box=QCheckBox("Keep original graphics (tint)");self.paint_solid_box.setToolTip("Keep the baked livery texture and tint it with your paint colour. Turn off for a clean solid colour. Original restores the untouched design.");colour_column.addWidget(self.paint_solid_box)
        self.paint_advanced_button=QPushButton("Manual paint materials");self.paint_advanced_button.hide();self.paint_advanced_button.clicked.connect(lambda:self.studio.set_control_mode("complete"));pal.addWidget(self.paint_advanced_button)
        self.paint_solid_box.toggled.connect(self.change_solid_paint)
        self.garage_checkbox=QCheckBox("Detailed workshop showroom");self.garage_checkbox.setChecked(True);self.garage_checkbox.toggled.connect(self.refresh);paint_page.addWidget(self.garage_checkbox)
        self.garage_bay_button=QPushButton("Installed Cars");self.garage_bay_button.setObjectName("stepButton");self.garage_bay_button.clicked.connect(self.view_parking_bays);navrow.addWidget(self.garage_bay_button,1)
        self.garage_podium_button=QPushButton("Podium");self.garage_podium_button.setObjectName("stepButton");self.garage_podium_button.clicked.connect(self.view_editing_podium);navrow.addWidget(self.garage_podium_button,1)
        self.paint_installed_button=QPushButton("My Installed Vehicles");self.paint_installed_button.setObjectName("stepButton");self.paint_installed_button.clicked.connect(self.studio.show_installed_cars);navrow.addWidget(self.paint_installed_button,1)
        self.garage_inventory_note=QLabel("Installed cars: checking when Paint opens.");self.garage_inventory_note.setWordWrap(True);paint_page.addWidget(self.garage_inventory_note)
        self.orbit_checkbox=QCheckBox("Slow turntable view");self.orbit_checkbox.setEnabled(False);self.orbit_checkbox.hide();pal.addWidget(self.orbit_checkbox)
        self.orbit_timer=QTimer(self);self.orbit_timer.setInterval(33);self.orbit_timer.timeout.connect(self.orbit_paint)
        self.paint_camera_timer=QTimer(self);self.paint_camera_timer.setInterval(16);self.paint_camera_timer.timeout.connect(self._tick_paint_camera)
        self.orbit_checkbox.toggled.connect(lambda on:self.orbit_timer.start() if on and self.paint_mode else self.orbit_timer.stop())
        paint_note=QLabel("Preview uses the original textures. GTA lighting may vary.");paint_note.setWordWrap(True);paint_page.addWidget(paint_note)
        self.align_orientation_card=QFrame();self.align_orientation_card.setObjectName("showroomCard");orient=QVBoxLayout(self.align_orientation_card);orient.setContentsMargins(10,9,10,9);orient.setSpacing(5);pl.addWidget(self.align_orientation_card)
        title=QLabel("01  FACE THE SAME WAY");title.setObjectName("showroomEyebrow");orient.addWidget(title)
        orientrow=QHBoxLayout();orient.addLayout(orientrow)
        self.orientation=QPushButton("Flip car 180°");self.orientation.setObjectName("stepButton");self.orientation.setMinimumHeight(38);self.orientation.clicked.connect(self.flip_orientation);orientrow.addWidget(self.orientation,1)
        self.orientation_status=QLabel("Facing: original");self.orientation_status.setWordWrap(True);orientrow.addWidget(self.orientation_status,1)
        self.align_primary_card=QFrame();self.align_primary_card.setObjectName("showroomCard");primary=QVBoxLayout(self.align_primary_card);primary.setContentsMargins(10,9,10,9);primary.setSpacing(6);pl.addWidget(self.align_primary_card)
        title=QLabel("02  MATCH WHEELS & FLOOR" if self.exterior_only else "02  MATCH THE STEERING WHEEL");title.setObjectName("showroomEyebrow");primary.addWidget(title)
        self.fit_align_instruction=QLabel("Align by wheel centres, then check tyre contact." if self.exterior_only else "Match the pink imported rim to the cyan donor rim.");self.fit_align_instruction.setWordWrap(True);primary.addWidget(self.fit_align_instruction)
        self.align_primary_button=QPushButton("Auto-align wheels" if self.exterior_only else "Auto-align steering wheel");self.align_primary_button.setObjectName("primary");self.align_primary_button.setMinimumHeight(44);self.align_primary_button.clicked.connect(self.easy_auto_align);primary.addWidget(self.align_primary_button)
        self.manual_align_button=QPushButton("Car position controls");self.manual_align_button.setToolTip("Move the whole imported car up/down, forward/back or sideways relative to the donor.");self.manual_align_button.setObjectName("stepButton");self.manual_align_button.setMinimumHeight(38);self.manual_align_button.setCheckable(True);self.manual_align_button.toggled.connect(self.toggle_manual_alignment);primary.addWidget(self.manual_align_button)
        self.manual_align_panel=QWidget();al=QVBoxLayout(self.manual_align_panel);al.setContentsMargins(0,0,0,0);pl.addWidget(self.manual_align_panel)
        adjust_title=QLabel("MOVE & ALIGN");adjust_title.setObjectName("showroomEyebrow");al.addWidget(adjust_title)
        self.move_target=QComboBox()
        self.move_target.addItems(["Move imported car"] if self.exterior_only else ["Move imported car","Pink steering marker","Cyan donor marker"]);self.move_target.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon);self.move_target.setMinimumContentsLength(14)
        self.move_target.hide();al.addWidget(self.move_target)
        self.view.target_selected.connect(self.move_target.setCurrentIndex)
        targetrow=QHBoxLayout();targetrow.setSpacing(5);al.addLayout(targetrow)
        self.move_target_buttons=QButtonGroup(self);self.move_target_buttons.setExclusive(True);self.move_target_chips={}
        for label,idx,colour in ((("Car",0,"#d8d8de"),) if self.exterior_only else (("Car",0,"#d8d8de"),("Imported rim",1,"#ff4ccd"),("Donor rim",2,"#2ee8ff"))):
            button=QPushButton(label);button.setObjectName("modeToggle");button.setCheckable(True);button.setMinimumHeight(36);button.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);button.setToolTip(self.move_target.itemText(idx));button.setAccessibleName(self.move_target.itemText(idx));button.setStyleSheet(f"QPushButton{{color:{colour};font-weight:600;}} QPushButton:checked{{color:white;}}")
            self.move_target_buttons.addButton(button,idx);self.move_target_chips[idx]=button;button.clicked.connect(lambda _,i=idx:self.move_target.setCurrentIndex(i));targetrow.addWidget(button,1)
        self.move_target_chips[0].setChecked(True);self.move_target.currentIndexChanged.connect(lambda i:self.move_target_chips[i].setChecked(True) if i in self.move_target_chips else None)
        self.ref_status=QLabel();self.ref_status.setWordWrap(True);al.addWidget(self.ref_status)
        self.confirm_ref=QPushButton("Confirm steering marker");self.confirm_ref.clicked.connect(self.confirm_steering);al.addWidget(self.confirm_ref)
        self.steering_reverse=QCheckBox("Reverse steering rotation");self.steering_reverse.setToolTip("Only use if the imported steering wheel turns opposite to the front wheels in game. Does not alter donor physics.");self.steering_reverse.setVisible(not self.exterior_only);advanced.addWidget(self.steering_reverse)
        desc=QLabel("Move the selected car or rim with these controls or the viewport gizmo. Tyres stay grounded when moving the body.");desc.setWordWrap(True);desc.setObjectName("stepHint");al.addWidget(desc)
        precision=QHBoxLayout();precision.addWidget(QLabel("Movement step"));self.step=QComboBox();self.step.addItems(["1 mm  •  fine","5 mm","10 mm  •  normal","25 mm","50 mm","100 mm  •  coarse"]);self.step.setCurrentIndex(2);precision.addWidget(self.step,1);al.addLayout(precision)
        self.align_direction_buttons={}
        for caption,axis,actions in (("Front / back",2,(("Forward",-1),("Back",1))),("Left / right",0,(("Left",-1),("Right",1))),("Body height",1,(("Up",1),("Down",-1)))):
            label=QLabel(caption);label.setObjectName("stepHint");al.addWidget(label);pair=QHBoxLayout();pair.setSpacing(6);al.addLayout(pair)
            for text,sign in actions:
                btn=QPushButton(text);btn.setObjectName("wheelDirection");btn.setAccessibleName(caption+": "+text);btn.setMinimumHeight(40);btn.setMinimumWidth(86);btn.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);btn.setAutoRepeat(True);btn.setAutoRepeatDelay(320);btn.setAutoRepeatInterval(80)
                btn.setStyleSheet("QPushButton{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #a260d2,stop:1 #653493);border:1px solid #ce91f3;border-radius:8px;color:#fff;font-weight:700;padding:8px 10px;} QPushButton:hover{background:#9f65cd;} QPushButton:pressed{background:#4a226b;}");btn.clicked.connect(lambda _,a=axis,d=sign:self.nudge(a,d));pair.addWidget(btn,1);self.align_direction_buttons[text]=btn
        reset_target=QPushButton("Reset position");reset_target.clicked.connect(self.reset_target);al.addWidget(reset_target)
        advanced.addWidget(QLabel("DONOR OVERLAY"))
        self.opacity=QSlider(Qt.Horizontal);self.opacity.setRange(5,85);self.opacity.setValue(25);advanced.addWidget(QLabel("Donor opacity"));advanced.addWidget(self.opacity)
        self.custom_opacity=QSlider(Qt.Horizontal);self.custom_opacity.setRange(10,100);self.custom_opacity.setValue(65);advanced.addWidget(QLabel("Imported opacity"));advanced.addWidget(self.custom_opacity)
        self.xray_overlay=QCheckBox("X-ray internal surfaces");advanced.addWidget(self.xray_overlay);self.xray_overlay.toggled.connect(lambda v:(setattr(self.view,"clean_shell",not v),self.view.update()))
        self.show_donor=QCheckBox("Show stock donor");self.show_donor.setChecked(True);pl.addWidget(self.show_donor)
        self.show_anchors=QCheckBox("Show wheel guides");self.show_anchors.setChecked(True);advanced.addWidget(self.show_anchors)
        self.show_occupants=QCheckBox("Show driver and passenger");self.show_occupants.setChecked(True);self.show_occupants.setToolTip("Preview where the donor seats place people. Body pose is estimated; no extra seats or geometry are exported.");pl.addWidget(self.show_occupants)
        self.occupants_note=QLabel("Amber figures show the donor seating positions.");self.occupants_note.setWordWrap(True);pl.addWidget(self.occupants_note)
        adv=QPushButton("Exact coordinates ▾");adv.setCheckable(True);advanced.addWidget(adv)
        exact=QWidget();ep=QVBoxLayout(exact);ep.setContentsMargins(0,0,0,0);advanced.addWidget(exact);exact.hide();adv.toggled.connect(exact.setVisible)
        ep.addWidget(QLabel("Imported wheel/floor reference (metres)" if self.exterior_only else "Imported steering reference (metres)"))
        self.steer=self.coords(ep,self.source_anchor,-30,30)
        ep.addWidget(QLabel("Donor wheel/floor reference (metres)" if self.exterior_only else "Donor steering reference (metres)"))
        self.donor_steer=self.coords(ep,[0,0,0],-30,30)
        ep.addWidget(QLabel("Imported vehicle offset (metres)"))
        self.offset=self.coords(ep,[0,0,0],-30,30)
        scale_title=QLabel("Overall car size");scale_title.setObjectName("showroomEyebrow");al.addWidget(scale_title)
        self.scale=QDoubleSpinBox();self.scale.setRange(.05,20);self.scale.setDecimals(3);self.scale.setSingleStep(.01);self.scale.setValue(1);self.scale.setAccessibleName("Uniform vehicle scale");size_row=QHBoxLayout();al.addLayout(size_row);self.align_size_buttons={}
        for text,delta in (("Smaller",-1),("Larger",1)):
            b=QPushButton(text);b.setObjectName("modeToggle");b.setMinimumHeight(36);b.clicked.connect(lambda _,d=delta:self.scale.stepBy(d));size_row.addWidget(b,1);self.align_size_buttons[text]=b
        al.addWidget(self.scale)
        wheel_tip=QLabel("Set wheel position and size. Visual fit only; donor handling stays unchanged.");wheel_tip.setWordWrap(True);wheel_page.addWidget(wheel_tip)
        floor_quick=QPushButton("Recheck tyre floor");self.floor_quick=floor_quick;floor_quick.setObjectName("stepButton");floor_quick.setMinimumHeight(36);floor_quick.setToolTip("Reapply the measured tyre contact to the donor ground without moving body or changing stance.");floor_quick.clicked.connect(self.match_floor);wheel_page.addWidget(floor_quick);self._floor_lock_enabled=True;self._legacy_floor_signature=None
        ground_note=QLabel("Tyres stay on the floor automatically.");ground_note.setWordWrap(True);wheel_page.addWidget(ground_note)
        wheel_view=QPushButton("Inspect from floor level");wheel_view.clicked.connect(self.floor_view);wheel_page.addWidget(wheel_view)
        # One control group moves between the two task pages; no mirrored
        # widgets, competing values or second set of slider callbacks.
        self.align_wheel_toggle=QPushButton("Wheel size & position");self.align_wheel_toggle.setObjectName("modeToggle");self.align_wheel_toggle.setCheckable(True);self.align_wheel_toggle.setMinimumHeight(40);self.align_wheel_toggle.toggled.connect(self.toggle_wheel_tweaks);pl.addWidget(self.align_wheel_toggle)
        self.align_wheel_host=QWidget();self.align_wheel_host_layout=QVBoxLayout(self.align_wheel_host);self.align_wheel_host_layout.setContentsMargins(0,0,0,0);pl.addWidget(self.align_wheel_host)
        self.more_wheel=QPushButton("Wheel size & position");self.more_wheel.setObjectName("modeToggle");self.more_wheel.setCheckable(True);self.more_wheel.setMinimumHeight(40);self.more_wheel.toggled.connect(self.toggle_wheel_tweaks);wheel_page.addWidget(self.more_wheel)
        self.wheel_adjust_host=QWidget();self.wheel_adjust_host_layout=QVBoxLayout(self.wheel_adjust_host);self.wheel_adjust_host_layout.setContentsMargins(0,0,0,0);wheel_page.addWidget(self.wheel_adjust_host)
        self.wheel_adjust_group=QGroupBox("WHEEL SIZE & POSITION");su=QVBoxLayout(self.wheel_adjust_group);self.wheel_adjust_host_layout.addWidget(self.wheel_adjust_group)
        su.addWidget(QLabel("Which wheels?"))
        self.wheel_scope=QComboBox();self.wheel_scope.addItems(["Front and rear separately","Front pair","Rear pair","All four together"]);self.wheel_scope.hide();su.addWidget(self.wheel_scope)
        self.wheel_scope_group=QButtonGroup(self);self.wheel_scope_group.setExclusive(True);self.wheel_scope_buttons={}
        scope_row=QHBoxLayout();scope_row.setSpacing(5);su.addLayout(scope_row)
        for index,title in ((1,"Front pair"),(2,"Rear pair"),(3,"Both")):
            button=QPushButton(title);button.setObjectName("modeToggle");button.setCheckable(True);button.setMinimumHeight(36)
            button.setAccessibleName("Adjust "+title.lower()+" wheels");self.wheel_scope_group.addButton(button,index);scope_row.addWidget(button,1);self.wheel_scope_buttons[index]=button
            button.clicked.connect(lambda _,j=index:self.wheel_scope.setCurrentIndex(j))
        separate=QPushButton("Front and rear separately");separate.setObjectName("modeToggle");separate.setCheckable(True);separate.setMinimumHeight(34)
        self.wheel_scope_group.addButton(separate,0);self.wheel_scope_buttons[0]=separate;su.addWidget(separate);separate.clicked.connect(lambda _:self.wheel_scope.setCurrentIndex(0))
        separate.setVisible(self.control_mode=="complete")
        self.wheel_scope_help=QLabel("Adjust each axle separately.");self.wheel_scope_help.setWordWrap(True);su.addWidget(self.wheel_scope_help)
        self.wheel_edit_rows=[];self.wheel_direction_rows=[]
        directions={"forward / back":("Forward","Back"),"up / down":("Up","Down"),"out / in":("Outward","Inward"),"diameter":("Larger","Smaller"),"tyre width":("Wider","Narrower"),"camber (top in / out)":("Top in","Top out")}
        def add_wheel_pair(group,caption,front,rear,minimum,maximum,default,suffix,step,tip,handler):
            def nudge(ctrl,other,sign):
                if not self.ready or self.source_wheels is None:return
                if self.wheel_scope.currentIndex()!=3:ctrl.stepBy(sign);return
                # Nudge both axles relative to their own previous value, rather
                # than overwriting independently adjusted axle values.
                for c in (ctrl,other):
                    c.blockSignals(True);c.setValue(c.value()+sign*c.singleStep());c.blockSignals(False)
                handler()
            for axle,ctrl,other in (("Front",front,rear),("Rear",rear,front)):
                box=QWidget();row=QVBoxLayout(box);row.setContentsMargins(0,2,0,2);row.setSpacing(4);label=QLabel(axle+" "+caption);label.setWordWrap(True);row.addWidget(label)
                pair=QWidget();buttons=QHBoxLayout(pair);buttons.setContentsMargins(0,0,0,0);buttons.setSpacing(6)
                for text,direction in zip(directions[caption],(1,-1)):
                    btn=QPushButton(text);btn.setObjectName("wheelDirection");btn.setToolTip(axle+" wheels: "+text+". "+tip);btn.setAccessibleName(axle+" wheels "+text)
                    btn.setMinimumHeight(40);btn.setMinimumWidth(74);btn.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred)
                    btn.setStyleSheet("QPushButton{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #a260d2,stop:1 #653493);border:1px solid #ce91f3;border-radius:8px;color:#fff;font-weight:700;padding:8px 10px;} QPushButton:hover{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #9f65cd,stop:1 #69369e);} QPushButton:pressed{background:#4a226b;} QPushButton:disabled{background:#30273b;color:#9b91aa;border-color:#51405f;}")
                    btn.setEnabled(self.source_wheels is not None);btn.clicked.connect(lambda _,c=ctrl,o=other,d=direction:nudge(c,o,d));buttons.addWidget(btn,1)
                row.addWidget(pair);row.addWidget(ctrl);group.addWidget(box)
                ctrl.setRange(minimum,maximum);ctrl.setValue(default);ctrl.setSuffix(suffix);ctrl.setSingleStep(step);ctrl.setToolTip(tip);ctrl.setEnabled(self.source_wheels is not None)
                ctrl.setButtonSymbols(QSpinBox.NoButtons);ctrl.setMinimumHeight(32);pair.show();ctrl.setVisible(self.control_mode=="complete")
                self.wheel_direction_rows.append((pair,ctrl))
                self.wheel_edit_rows.append((axle,caption,box,label,ctrl))
            def changed(control,other,value):
                if self.ready and self.wheel_scope.currentIndex()==3:
                    other.blockSignals(True);other.setValue(value);other.blockSignals(False)
                handler()
            front.valueChanged.connect(lambda value:changed(front,rear,value));rear.valueChanged.connect(lambda value:changed(rear,front,value))
        pos=QGroupBox("POSITION");pu=QVBoxLayout(pos);su.addWidget(pos)
        self.front_longitudinal=QSpinBox();self.rear_longitudinal=QSpinBox()
        add_wheel_pair(pu,"forward / back",self.front_longitudinal,self.rear_longitudinal,-500,500,0," mm",5,"Positive moves toward the nose; negative moves toward the rear.",self.queue_wheel_refresh)
        self.front_height=QSpinBox();self.rear_height=QSpinBox()
        add_wheel_pair(pu,"up / down",self.front_height,self.rear_height,-150,150,0," mm",5,"Positive lifts wheels; negative lowers them. Changing manually turns off automatic floor matching.",self.manual_wheel_height)
        self.front_track=QSpinBox();self.rear_track=QSpinBox()
        add_wheel_pair(pu,"out / in",self.front_track,self.rear_track,-150,250,0," mm",5,"Positive moves wheels outward; negative moves them inward.",self.queue_wheel_refresh)
        reset_long=QPushButton("Reset forward/back only");reset_long.clicked.connect(self.reset_axle_longitudinal);pu.addWidget(reset_long)
        self.keep_floor=QCheckBox("Keep tyres on floor");self.keep_floor.setChecked(True);self.keep_floor.hide()
        size=QGroupBox("SIZE");sz=QVBoxLayout(size);su.addWidget(size)
        self.front_size=QSpinBox();self.rear_size=QSpinBox()
        add_wheel_pair(sz,"diameter",self.front_size,self.rear_size,60,180,100," %",1,"100% = original diameter.",self.queue_wheel_refresh)
        self.front_width=QSpinBox();self.rear_width=QSpinBox()
        add_wheel_pair(sz,"tyre width",self.front_width,self.rear_width,50,200,100," %",1,"Width only, independent of diameter and wheel-centre position.",self.queue_wheel_refresh)
        # Camber is a final stance adjustment, independent of wheel-matching scope.
        self.front_camber=QSpinBox(self);self.rear_camber=QSpinBox(self)
        camber_card=QGroupBox("CAMBER");cl=QVBoxLayout(camber_card);tyre_page.addWidget(camber_card)
        camber_note=QLabel("Tilt the wheels for your final stance. Tyres stay on the floor.");camber_note.setWordWrap(True);cl.addWidget(camber_note)
        self.camber_scope=QButtonGroup(self);self.camber_scope.setExclusive(True);self.camber_scope_buttons={};cr=QHBoxLayout();cl.addLayout(cr)
        for i,title in enumerate(("Front","Rear","Both")):
            b=QPushButton(title);b.setObjectName("modeToggle");b.setCheckable(True);b.setMinimumHeight(36);self.camber_scope.addButton(b,i);self.camber_scope_buttons[i]=b;cr.addWidget(b,1)
        self.camber_scope_buttons[2].setChecked(True)
        self.camber_value=QLabel();self.camber_value.setAlignment(Qt.AlignCenter);cl.addWidget(self.camber_value)
        def update_camber_label(*_):
            self.camber_value.setText(f"Front {self.front_camber.value():+d}°  |  Rear {self.rear_camber.value():+d}°")
        for c in (self.front_camber,self.rear_camber):
            c.setRange(-20,20);c.setSingleStep(1);c.setSuffix("°");c.setEnabled(self.source_wheels is not None);c.hide();c.valueChanged.connect(update_camber_label);c.valueChanged.connect(self.manual_wheel_camber)
        def nudge_camber(delta):
            if self.source_wheels is None:return
            selected=self.camber_scope.checkedId()
            for i,c in enumerate((self.front_camber,self.rear_camber)):
                if selected in (i,2):c.setValue(c.value()+delta)
        cr=QHBoxLayout();cl.addLayout(cr);self.camber_nudges={}
        for delta,label in ((1,"Top in +"),(-1,"Top out −")):
            b=QPushButton(label);b.setObjectName("wheelDirection");b.setMinimumHeight(40);b.setEnabled(self.source_wheels is not None);b.clicked.connect(lambda _,d=delta:nudge_camber(d));cr.addWidget(b,1);self.camber_nudges[delta]=b
        reset_camber=QPushButton("Reset camber");reset_camber.clicked.connect(lambda:(self.front_camber.setValue(0),self.rear_camber.setValue(0)));cl.addWidget(reset_camber);update_camber_label()
        self.track_note=QLabel();self.track_note.setWordWrap(True);su.addWidget(self.track_note)
        self.suspension_label=QLabel("Handling reference");self.suspension_label.setWordWrap(True);su.addWidget(self.suspension_label)
        self.wheel_scope.currentIndexChanged.connect(self.set_wheel_scope)
        self.wheel_scope.setCurrentIndex(1 if self.control_mode!="complete" else 0);self.set_wheel_scope(self.wheel_scope.currentIndex())
        tyre_tip=QLabel("Style the tyre sidewalls. Your original model stays unchanged.");tyre_tip.setWordWrap(True);tyre_page.addWidget(tyre_tip)
        wall_card=QGroupBox("SIDEWALL COLOUR");self.sidewall_card=wall_card;wall_layout=QVBoxLayout(wall_card);tyre_page.addWidget(wall_card)
        self.replacement_tyre_note=QLabel("Unavailable for imported tyres");self.replacement_tyre_note.setWordWrap(True);self.replacement_tyre_note.hide();tyre_page.addWidget(self.replacement_tyre_note)
        self.sidewall_colour=QComboBox();self.sidewall_colour.addItems(["Original","Whitewall","Redwall","Pinkwall","Custom colour"]);self.sidewall_colour.hide();wall_layout.addWidget(self.sidewall_colour)
        self.sidewall_buttons={};self.sidewall_group=QButtonGroup(self);self.sidewall_group.setExclusive(True)
        wall_grid=QGridLayout();wall_grid.setSpacing(6);wall_layout.addLayout(wall_grid)
        for i,(title,swatch) in enumerate((("Original","#25232c"),("Whitewall","#f4f4f4"),("Redwall","#e83838"),("Pinkwall","#ff388f"),("Custom colour",None))):
            button=QPushButton(title);button.setObjectName("modeToggle");button.setCheckable(True);button.setMinimumHeight(38)
            if swatch:
                chip=QPixmap(15,15);chip.fill(QColor(swatch));button.setIcon(QIcon(chip))
            self.sidewall_group.addButton(button,i);self.sidewall_buttons[title]=button;wall_grid.addWidget(button,i//2,i%2,1,2 if i==4 else 1)
            button.setEnabled(self.sidewall_total>0)
            button.clicked.connect(lambda _,name=title:self.select_sidewall_button(name))
        self.sidewall_buttons["Original"].setChecked(True)
        self.sidewall_colour.setEnabled(self.sidewall_total>0);self.sidewall_colour.currentTextChanged.connect(self.select_sidewall)
        self.tyre_coverage_label=QLabel(f"Sidewall rings verified: {sum(1 for v in self.sidewall_coverage.values() if v['triangles'])}/4");self.tyre_coverage_label.setWordWrap(True);tyre_page.addWidget(self.tyre_coverage_label)
        letters=QGroupBox("ADD LETTERING (OPTIONAL)");self.letter_card=letters;tl=QVBoxLayout(letters);tyre_page.addWidget(letters)
        tl.addWidget(QLabel("Tyre text"))
        self.tyre_text=QLineEdit();self.tyre_text.setMaxLength(80);self.tyre_text.setPlaceholderText("Type the word or phrase here");self.tyre_text.setAccessibleName("Tyre text");tl.addWidget(self.tyre_text)
        self.letter_details=QWidget();ld=QVBoxLayout(self.letter_details);ld.setContentsMargins(0,0,0,0);ld.setSpacing(6);tl.addWidget(self.letter_details)
        ld.addWidget(QLabel("Lettering style"))
        self.tyre_font=TyreFontSelector();self.tyre_font.setAccessibleName("Typeface");self.tyre_font.setToolTip("Select a lettering style here. Enter the actual words in Tyre text above.");ld.addWidget(self.tyre_font)
        self.tyre_font_sample=QLabel("YOUR TYRE TEXT");self.tyre_font_sample.setAlignment(Qt.AlignCenter);self.tyre_font_sample.setMinimumHeight(46);self.tyre_font_sample.setWordWrap(True);self.tyre_font_sample.setStyleSheet("background:#191421;border:1px solid #5c456e;border-radius:7px;padding:5px;color:#f4edf8;");ld.addWidget(self.tyre_font_sample)
        ld.addWidget(QLabel("Lettering layout"))
        self.tyre_text_layout=QComboBox();self.tyre_text_layout.addItems(["Single word or phrase","Repeat around tyre"]);self.tyre_text_layout.hide();ld.addWidget(self.tyre_text_layout)
        self.tyre_layout_group=QButtonGroup(self);self.tyre_layout_group.setExclusive(True);self.tyre_layout_buttons=[]
        layout_buttons=QHBoxLayout();layout_buttons.setSpacing(5);ld.addLayout(layout_buttons)
        for i,title in enumerate(("Single","Repeat")):
            button=QPushButton(title);button.setObjectName("modeToggle");button.setCheckable(True);button.setMinimumHeight(36);self.tyre_layout_group.addButton(button,i);self.tyre_layout_buttons.append(button);layout_buttons.addWidget(button,1)
            button.clicked.connect(lambda _,j=i:self.tyre_text_layout.setCurrentIndex(j))
        self.tyre_layout_buttons[0].setChecked(True)
        self.tyre_text_repeat=QSpinBox();self.tyre_text_repeat.setRange(1,12);self.tyre_text_repeat.setValue(1);self.tyre_text_repeat.setSuffix(" copies");self.tyre_text_repeat.setToolTip("Repeated words are spaced evenly around the tyre.");self.tyre_repeat_label=QLabel("Repeat count (evenly spaced)");ld.addWidget(self.tyre_repeat_label);ld.addWidget(self.tyre_text_repeat);self.tyre_repeat_label.hide();self.tyre_text_repeat.hide()
        self.tyre_text_size=QSpinBox();self.tyre_text_size.setRange(25,95);self.tyre_text_size.setValue(75);self.tyre_text_size.setSuffix(" %");ld.addWidget(QLabel("Letter size"));ld.addWidget(self.tyre_text_size)
        self.tyre_size_buttons=QWidget();tyre_sizes=QHBoxLayout(self.tyre_size_buttons);tyre_sizes.setContentsMargins(0,0,0,0)
        for label,direction in (("Smaller",-1),("Larger",1)):
            button=QPushButton(label);button.setObjectName("modeToggle");button.setMinimumHeight(34);button.clicked.connect(lambda _,d=direction:self.tyre_text_size.stepBy(d));tyre_sizes.addWidget(button,1)
        ld.addWidget(self.tyre_size_buttons)
        def refresh_font_sample(*_):
            font=QFont(self.tyre_font.currentFont());font.setPointSize(19);self.tyre_font_sample.setFont(font);self.tyre_font_sample.setText(self.tyre_text.text() or "YOUR TYRE TEXT")
        def layout_changed(index):
            self.tyre_layout_buttons[index].setChecked(True)
            self.tyre_repeat_label.setVisible(index==1);self.tyre_text_repeat.setVisible(index==1)
            if index==0:self.tyre_text_repeat.setValue(1)
            elif self.tyre_text_repeat.value()==1:self.tyre_text_repeat.setValue(3)
        def repeat_changed(value):
            index=int(value>1);self.tyre_layout_buttons[index].setChecked(True);self.tyre_text_layout.blockSignals(True);self.tyre_text_layout.setCurrentIndex(index);self.tyre_text_layout.blockSignals(False)
            self.tyre_repeat_label.setVisible(index==1);self.tyre_text_repeat.setVisible(index==1)
        self.tyre_text_layout.currentIndexChanged.connect(layout_changed);self.tyre_text_repeat.valueChanged.connect(repeat_changed)
        self.tyre_text.textChanged.connect(self.sync_tyre_style);self.tyre_text.textChanged.connect(refresh_font_sample);self.tyre_font.currentFontChanged.connect(refresh_font_sample);refresh_font_sample()
        tb=QPushButton("Lettering colour");tb.clicked.connect(self.choose_text_color);ld.addWidget(tb)
        self.tyre_text_note=QLabel("Lettering preview — verified rubber sidewalls only.");self.tyre_text_note.setWordWrap(True);ld.addWidget(self.tyre_text_note)
        letters.setEnabled(self.sidewall_total>0);self.sync_tyre_style()
        self.tyre_text_timer=QTimer(self);self.tyre_text_timer.setSingleShot(True);self.tyre_text_timer.setInterval(300);self.tyre_text_timer.timeout.connect(self.refresh)
        for signal in (self.tyre_text.textChanged,self.tyre_font.currentFontChanged,self.tyre_text_size.valueChanged,self.tyre_text_repeat.valueChanged):signal.connect(lambda *_:self.tyre_text_timer.start())
        self.height_note=QLabel("Preview only: wheel mesh offsets, not a physics or handling edit.");self.height_note.setWordWrap(True);wheel_page.addWidget(self.height_note)
        wheel_page.addStretch();tyre_page.addStretch();self.final_complete_confirm=QPushButton("Confirm & Paint");self.final_complete_confirm.setObjectName("primary");self.final_complete_confirm.setMinimumHeight(44);self.final_complete_confirm.clicked.connect(self.easy_finish_fit);tyre_page.addWidget(self.final_complete_confirm);advanced.addStretch()
        self.steering_complete_ack=QCheckBox("Confirm donor and wheel alignment for steering add-on");self.steering_complete_ack.toggled.connect(self._ack_steering_alignment);pl.addWidget(self.steering_complete_ack)
        self.steering_complete_button=QPushButton("Fit steering wheel to donor grip");self.steering_complete_button.clicked.connect(studio.open_fit_steering);self.steering_complete_button.setEnabled(False);pl.addWidget(self.steering_complete_button)
        if not STEERING_REPLACEMENT_ENABLED:self.steering_complete_ack.hide();self.steering_complete_button.hide()
        self.fit_detail_toggle=QPushButton("Show fit details");self.fit_detail_toggle.setCheckable(True);pl.addWidget(self.fit_detail_toggle)
        self.info=QLabel();self.info.setWordWrap(True);self.info.hide();pl.addWidget(self.info)
        self.fit_detail_toggle.toggled.connect(lambda on:(self.info.setVisible(on or self.control_mode=="complete"),self.fit_detail_toggle.setText("Hide fit details" if on else "Show fit details")))
        self.fit_eye=ViewEyeButton(self.showroom_stage);self.fit_eye.move(24,23)
        self.fit_camera_card=QFrame(self.showroom_stage);self.fit_camera_card.setObjectName("showroomCard");self.fit_camera_card.setFixedWidth(205);self.fit_camera_card.move(68,23)
        cam=QVBoxLayout(self.fit_camera_card);cam.setContentsMargins(7,6,7,6);cam.setSpacing(4)
        views=QComboBox();views.addItems(["View","Front","Rear","Left","Right","Top","Under"]);views.currentTextChanged.connect(lambda v:self.view.preset(v) if v!="View" else None);cam.addWidget(views);self.fit_camera_presets=views
        floor=QPushButton("Floor-level • driver side");floor.clicked.connect(self.floor_view);cam.addWidget(floor)
        reset=QPushButton("Reset camera");reset.clicked.connect(self.view.reset);cam.addWidget(reset)
        controls=QLabel("WASD fly • Space up • Shift down • Hold F for precision\nHold left to look • right orbit • middle pan\nScroll to zoom");controls.setWordWrap(True);cam.addWidget(controls);self.fit_camera_help=controls
        self.fit_eye.toggled.connect(self.sync_fit_view_controls);self.sync_fit_view_controls()
        pl.addStretch()
        self.fit_tabs.currentChanged.connect(lambda _:scroll.verticalScrollBar().setValue(0))
        for control in self.steer:control.valueChanged.connect(self._mark_source_marker_edited)
        for control in (*self.steer,*self.donor_steer,*self.offset,self.scale,self.opacity,self.custom_opacity):
            control.valueChanged.connect(self.refresh)
        self.show_donor.toggled.connect(self.refresh);self.show_anchors.toggled.connect(self.refresh);self.show_occupants.toggled.connect(self.refresh);self.move_target.currentIndexChanged.connect(self.refresh)
        self.donor.currentIndexChanged.connect(self.load_donor)
        self.donor.blockSignals(True)
        idx=next((i for i in range(self.donor.count()) if self.donor.itemData(i)["id"]=="coquette" and self.donor_compatible(self.donor.itemData(i))),next((i for i in range(self.donor.count()) if self.donor_compatible(self.donor.itemData(i))),0))
        self.donor.setCurrentIndex(idx);self.donor.blockSignals(False)
        self.load_donor()
        self.restore_saved_fit()
        self._prepare_confident_initial_alignment()
        from fit_task_hub import install_fit_task_hub
        install_fit_task_hub(self,layout)
        self.wheel_guard=WheelGuard(panel,scroll);self.apply_control_mode(self.control_mode)
    def _prepare_confident_initial_alignment(self):
        """Only propose a first alignment for verified geometry; never modify saved fits."""
        if load_review(self.source).get("fit") or not self.ready:return
        if not self.source_confirmed or self.source_wheels is None:
            self.fit_align_instruction.setText("Review the reference before auto alignment. Manual correction is available below.")
            return
        # Initial translation is safe only when measured front/rear labels agree.
        src=float(np.mean(self.source_wheels[:2,2])-np.mean(self.source_wheels[2:,2]))
        dst=float(np.mean([self.donor_anchors[k][2] for k in ("wheel_lf","wheel_rf")])-np.mean([self.donor_anchors[k][2] for k in ("wheel_lr","wheel_rr")]))
        if abs(src)<.5 or abs(dst)<.5 or src*dst<=0:
            self.fit_align_instruction.setText("Check which way the car faces before auto-aligning.")
            return
        self.align();self.fit_align_instruction.setText("Initial alignment applied from reviewed geometry. Inspect the fit; adjust only if needed.")
    def _guide_fit_stage(self,stage=None,message=None):
        if stage is not None:self.easy_fit_stage=int(stage)
        steps=("First check the imported wheels and tyre contact on the ground. Adjust wheels if needed.","Compare stock donors against the fixed ground and imported wheel fit.","Adjust the car position or explicitly Auto-align wheels." if self.exterior_only else "Adjust the car position or explicitly Auto-align steering.","Looks right? Confirm the fit to choose your paint.")
        self.easy_fit_guidance.setText(message or steps[min(max(self.easy_fit_stage,0),3)])
        for i,b in enumerate(self.easy_fit_buttons):b.setStyleSheet("background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #9250bb,stop:1 #5e2f87);border:1px solid #d28df5;color:white;font-weight:bold;border-radius:9px;" if i==self.easy_fit_stage else "")
        if hasattr(self,"fit_task_hub"):self.fit_task_hub.refresh_summary()
    def toggle_donor_catalogue(self,opening):
        if hasattr(self,"fit_task_hub") and self.fit_task_hub.catalogue_toggled(opening):return
        if not opening:
            self.catalogue_panel.hide();self.clear_ghost();return
        self.catalogue_panel.show()
        # A hidden splitter child can retain a zero width. Allocate readable
        # width on every explicit open, while retaining vertical scrolling and
        # as much of the viewport and user's inspector width as will fit.
        total=max(620,self.fit_split.width()-2*self.fit_split.handleWidth())
        wanted=min(335,max(245,round(total*.23)))
        inspector=max(355,self.fit_scroll.width()) if self.fit_scroll.isVisible() and self.fit_scroll.parentWidget() is self.fit_split else 0
        inspector=min(inspector,max(355,total-wanted-270)) if inspector else 0
        self.fit_split.setSizes([wanted,max(270,total-wanted-inspector),inspector])
    def easy_choose_donor(self):
        self.fit_tabs.setCurrentIndex(0);self._guide_fit_stage(1)
        # Freeze the established wheel adjustments, not the donor physics.
        self.vehicle_button.setChecked(not self.vehicle_button.isChecked())
    def done_donor_comparison(self):
        self.vehicle_button.setChecked(False);self._guide_fit_stage(2)
    def easy_refine_alignment(self):
        self.fit_tabs.setCurrentIndex(0);self.vehicle_button.setChecked(False);self.manual_align_button.setChecked(True)
        self.move_target.setCurrentIndex(0);self._guide_fit_stage(2,"Adjust car position without changing wheel size. Auto-align is available if needed.")
    def easy_auto_align(self):
        self.fit_tabs.setCurrentIndex(0);self.vehicle_button.setChecked(False)
        if not self.source_confirmed:
            self.manual_align_button.setChecked(True);self._guide_fit_stage(1,"Steering reference needs confirmation. Move the pink ring onto the imported steering wheel, then Confirm imported steering position. Click Auto-align car again.");return
        if not self.ready:self._guide_fit_stage(0,"Choose a valid donor first.");return
        self.align();self.fit_align_instruction.setText("Wheel centres aligned. Check floor and wheel arches." if self.exterior_only else "Steering rims aligned. Inspect the driver position and wheel fit.");self._guide_fit_stage(2)
    def easy_check_wheels(self):
        if not self.ready:self._guide_fit_stage(0,"Choose a compatible donor first.");return
        self.fit_tabs.setCurrentIndex(1);self.vehicle_button.setChecked(False)
        self._guide_fit_stage(1,"Set the imported wheel fit and tyre contact first. When satisfied, choose a donor; comparison keeps these wheels and the ground in place.")
    def easy_finish_fit(self):
        if not self.ready or not self.source_confirmed:
            self.fit_tabs.setCurrentIndex(0);self.manual_align_button.setChecked(True);self._guide_fit_stage(1,"Confirm the imported steering reference before saving your fit.");return
        self.studio.show_paint()
    def toggle_manual_alignment(self,on):
        self.manual_align_open=bool(on);self.manual_align_panel.setVisible(self.control_mode=="complete" or self.manual_align_open or not self.source_confirmed)
    def _sync_wheel_control_host(self,index=None):
        if not hasattr(self,"wheel_adjust_group"):return
        index=self.fit_tabs.currentIndex() if index is None else index
        target=self.align_wheel_host if index==0 else self.wheel_adjust_host
        layout=self.align_wheel_host_layout if index==0 else self.wheel_adjust_host_layout
        if self.wheel_adjust_group.parentWidget() is not target:
            self.wheel_adjust_group.hide();layout.addWidget(self.wheel_adjust_group)
        opened=self.control_mode=="complete" or self.wheel_tweak_open
        self.wheel_adjust_group.setVisible(opened);self.align_wheel_host.setVisible(opened);self.wheel_adjust_host.setVisible(opened)
    def toggle_wheel_tweaks(self,on):
        self.wheel_tweak_open=bool(on)
        for button in (self.more_wheel,self.align_wheel_toggle):
            with QSignalBlocker(button):button.setChecked(self.wheel_tweak_open)
        self._sync_wheel_control_host()
    def select_fit_island_tab(self,index):
        self.fit_tabs.setCurrentIndex(index);self.fit_scroll.verticalScrollBar().setValue(0)
    def next_fit_action(self):
        if self.fit_tabs.currentIndex()==0:self.easy_check_wheels()
        elif self.fit_tabs.currentIndex()==1:self.select_fit_island_tab(2)
        else:self.easy_finish_fit()
    def sync_fit_island_tab(self,index):
        if 0<=index<len(self.fit_island_tabs):self.fit_island_tabs[index].setChecked(True)
        if hasattr(self,"fit_next_action"):self.fit_next_action.setText(("Check wheels →","Tyre style →","Confirm fit & paint →")[min(index,2)])
        if hasattr(self,"fit_scroll"):self.fit_scroll.verticalScrollBar().setValue(0)
        self._sync_wheel_control_host(index)
    def toggle_fit_island(self):
        self.fit_island_collapsed=not self.fit_island_collapsed
        self.fit_island_toggle.setText("Show controls" if self.fit_island_collapsed else "Hide controls")
        self.sync_fit_island()
    def sync_fit_island(self):
        if hasattr(self,"fit_task_hub"):self.fit_task_hub.sync();return
        easy_fit=self.control_mode!="complete" and not self.paint_mode
        total=max(500,sum(self.fit_split.sizes()))
        if easy_fit:
            if self.fit_scroll.parentWidget() is not self.fit_island_card:
                left=self.fit_split.sizes()[0] if self.catalogue_panel.isVisible() else 0
                self.fit_scroll.setParent(self.fit_island_card);self.fit_island_layout.addWidget(self.fit_scroll,1)
                self.fit_island_layout.removeWidget(self.fit_next_card);self.fit_island_layout.addWidget(self.fit_next_card)
                self.fit_split.setSizes([left,max(300,total-left)])
            self.fit_scroll.setMinimumWidth(0)
            self.fit_scroll.setStyleSheet("QScrollArea{background:transparent;border:0;} QWidget#fitInspectorContent{background:transparent;border:0;}")
            self.fit_island_tab_row.setVisible(not self.fit_island_collapsed);self.fit_scroll.setVisible(not self.fit_island_collapsed);self.fit_next_card.setVisible(not self.fit_island_collapsed)
        else:
            self.fit_next_card.hide()
            if self.fit_scroll.parentWidget() is not self.fit_split:
                self.fit_island_layout.removeWidget(self.fit_scroll);self.fit_split.addWidget(self.fit_scroll)
                self.fit_scroll.setMinimumWidth(285 if self.paint_mode else 355)
                self.fit_split.setSizes([0,max(300,total-400),400])
            self.fit_scroll.setStyleSheet("");self.fit_scroll.setVisible(not self.paint_mode or self.control_mode=="complete")
        self.showroom_stage.set_fit_island(easy_fit,self.fit_island_collapsed)
    def apply_control_mode(self,mode):
        """Never rebuild donor/garage, refresh geometry, or alter fit/paint state."""
        self.control_mode=mode;advanced=mode=="complete"
        self.wheel_scope_buttons[0].setVisible(advanced)
        if not advanced and self.wheel_scope.currentIndex()==0:self.wheel_scope.setCurrentIndex(1)
        self.easy_fit_checklist.setVisible(not advanced and not self.paint_mode)
        for button in self.fit_top_controls:button.setVisible(not self.paint_mode and (advanced or button is self.donor_label))
        self.export_fitted.setVisible(advanced and not self.paint_mode)
        self.manual_align_button.setVisible(not advanced);self.manual_align_panel.setVisible(advanced or self.manual_align_open or not self.source_confirmed)
        self._guide_fit_stage()
        self.fit_detail_toggle.setVisible(not advanced and not self.paint_mode);self.info.setVisible(advanced or self.fit_detail_toggle.isChecked())
        self.fit_camera_help.setVisible(advanced);self.suspension_label.setVisible(advanced)
        self.fit_tabs.setTabVisible(3,self.paint_mode or advanced)
        self.fit_tabs.setTabVisible(4,advanced and not self.paint_mode)
        if not self.paint_mode and not advanced and self.fit_tabs.currentIndex()>=3:self.fit_tabs.setCurrentIndex(0)
        self.fit_tabs.tabBar().setVisible(advanced and not self.paint_mode)
        self._sync_wheel_control_host();self.more_wheel.setVisible(not advanced);self.align_wheel_toggle.setVisible(not advanced)
        for pair,ctrl in self.wheel_direction_rows:pair.show();ctrl.setVisible(advanced)
        self.final_complete_confirm.setVisible(advanced and not self.paint_mode);self.sync_tyre_style();self.track_note.setVisible(advanced);self.height_note.setVisible(advanced);self.tyre_coverage_label.setVisible(advanced);self.tyre_text_size.setVisible(advanced);self.tyre_size_buttons.setVisible(not advanced)
        self.paint_advanced.setVisible(advanced);self.paint_advanced_button.hide();self.showroom_stage.set_paint(self.paint_mode);self.sync_fit_island();self._sync_paint_layer_controls()
    def required_door_count(self):
        approved=[name for name in self.source_door_groups if self.studio.decisions.get(name) is True]
        if not approved:return 0
        if len(approved)>=3 or any("rear" in name.casefold() for name in approved):return 4
        return 2
    def donor_compatible(self,entry):
        return bool(entry and int(entry.get("doors",0))>=self.required_door_count())
    def browse_door(self,item):
        self.clear_ghost()
        count=item.data(Qt.UserRole);self.class_list.clear();self.car_list.clear()
        if count==-2:
            for bike in self.reference_bikes:
                row=QListWidgetItem(bike["name"]+" | Reference only");row.setToolTip(bike["status"]);row.setData(Qt.UserRole,None);self.car_list.addItem(row)
            self.catalogue_stack.setCurrentIndex(2);self.catalogue_back.setEnabled(True);self.catalogue_path.setText("Motorcycles: two-wheel workflow not supported");return
        if count==0 and self.required_door_count():return
        categories={}
        for i in range(self.donor.count()):
            e=self.donor.itemData(i)
            if self.donor_compatible(e) and donor_matches_filter(e,count):categories[e["class"]]=categories.get(e["class"],0)+1
        preferred={"Sports":0,"Super":1,"Sports Classics":2,"Muscle":3,"Coupes & Sedans":4,"SUVs & Pickups":5}
        for name,num in sorted(categories.items(),key=lambda v:(preferred.get(v[0],99),v[0])):
            row=QListWidgetItem(f"{name}  ({num})  ›");row.setData(Qt.UserRole,(count,name));self.class_list.addItem(row)
        self.catalogue_stack.setCurrentIndex(1);self.catalogue_back.setEnabled(True);self.catalogue_path.setText(self.seat_filter_name(count)+" | Choose class")
    @staticmethod
    def seat_filter_name(group):
        return {-1:"All compatible cars",0:"Specialty",-3:"Other seating",1:"One-seater",2:"Two-seater",4:"Four-seater"}.get(group,"Seat count")
    def browse_class(self,item):
        self.clear_ghost()
        doors,category=item.data(Qt.UserRole);self.car_list.clear()
        for i in range(self.donor.count()):
            e=self.donor.itemData(i)
            if self.donor_compatible(e) and donor_matches_filter(e,doors) and e["class"]==category:
                row=QListWidgetItem(e["name"]+(f" | {e['seats']} seats" if doors in (-1,-3,0) else ""));row.setData(Qt.UserRole,i);self.car_list.addItem(row)
                if i==self.donor.currentIndex():self.car_list.setCurrentItem(row)
        self.catalogue_stack.setCurrentIndex(2);self.catalogue_path.setText(self.seat_filter_name(doors)+" | "+category);self.catalogue_back.setEnabled(True)
    def catalogue_go_back(self):
        self.clear_ghost();i=self.catalogue_stack.currentIndex()
        if i==2 and self.class_list.count():
            self.catalogue_stack.setCurrentIndex(1);self.catalogue_path.setText("Choose vehicle class")
        else:
            self.catalogue_stack.setCurrentIndex(0);self.catalogue_back.setEnabled(False);self.catalogue_path.setText("Choose seat count")
    def add_prepared_donors(self):
        # Appending validated local donors is presentation-only; existing fit
        # and active donor remain untouched.
        current={self.donor.itemData(i)["id"] for i in range(self.donor.count())}
        self.donor.blockSignals(True)
        for e in donor_entries():
            if e["id"] in current or (not e["doors"] and self.required_door_count()):continue
            label=f"{e['doors']} doors" if e["doors"] else "Specialty / no standard door pair"
            self.donor.addItem(f"{e['class']} | {label} | {e['name']}",e)
        self.donor.blockSignals(False)
        for i in range(self.door_list.count()):
            item=self.door_list.item(i);count=item.data(Qt.UserRole)
            if count in (-3,-1,0,1,2,4):
                n=sum(self.donor_compatible(self.donor.itemData(j)) and donor_matches_filter(self.donor.itemData(j),count) for j in range(self.donor.count()))
                item.setText(item.text().rsplit(" (",1)[0]+f" ({n})")
                if n and not (count==0 and self.required_door_count()):item.setFlags(item.flags()|Qt.ItemIsEnabled|Qt.ItemIsSelectable)
    def browse_best(self):
        self.clear_ghost()
        if self.source_wheels is None or (not self.exterior_only and self.source_width<=0) or not self.source_confirmed:
            self.catalogue_path.setText("Best fit needs four detected wheels." if self.exterior_only else "Best fit needs a detected steering rim and four wheels.");return
        from donor_fit import fit_metrics,exterior_metrics,prepare_donor
        AUTO_DONOR_VERIFIED=False
        if AUTO_DONOR_VERIFIED and get_path("game_folder") and not (self.studio.donor_setup_thread is not None and self.studio.donor_setup_thread.is_alive()):
            candidate_ids=[str(e["id"]) for e in json.loads((HOME/"starter-donors.json").read_text(encoding="utf8"))]
            all_prepared={e["id"] for e in donor_entries()}
            pending=[id for id in candidate_ids if id not in all_prepared]
            if pending:
                choice=sav_message(self,"Best fit donor coverage",f"{len(all_prepared)} of {len(candidate_ids)} candidate IDs have prepared actual geometry. Rank the prepared models now, or prepare all remaining candidates first (takes considerable time and disk space)? Choose Yes for all, No for prepared only.",kind="question")
                if choice==QMessageBox.Yes:
                    try:self.studio.prepare_stock_donors(pending)
                    except Exception as exc:sav_message(self,"Additional donors",str(exc),kind="warning")
        uncached=[self.donor.itemData(i) for i in range(self.donor.count()) if self.donor_compatible(self.donor.itemData(i)) and self.donor.itemData(i)["id"] not in self.metric_data]
        if uncached:
            def measure():
                metrics={}
                for entry in uncached:
                    try:
                        data=prepare_donor(entry,self.world_parts);anchors=data["anchors"]
                        metrics[entry["id"]]={"wheels":[anchors[k] for k in ("wheel_lf","wheel_rf","wheel_lr","wheel_rr")],"floor":data["tyre_floor"],"floor_exact":data["tyre_exact"],"grip":data["grip"],"width":data["width"]}
                    except Exception:continue
                return metrics
            self.metric_data.update(load_with_progress(self,"Measuring local donor steering and wheel geometry (first best-fit search)…",measure))
        results=[]
        for i in range(self.donor.count()):
            e=self.donor.itemData(i)
            if not self.donor_compatible(e) or e["id"] not in self.metric_data:continue
            m=exterior_metrics(self.source_wheels,self.source_floor,self.metric_data[e["id"]],self.scale.value()) if self.exterior_only else fit_metrics(self.source_anchor,self.source_wheels,self.source_floor,self.source_width,self.metric_data[e["id"]],self.scale.value())
            results.append((m["score"],i,m))
        self.car_list.clear()
        for rank,(_,i,m) in enumerate(sorted(results),1):
            e=self.donor.itemData(i);doorlabel=f"{e['doors']} doors" if e["doors"] else "Specialty / no standard door pair";item=QListWidgetItem(f"{rank}. {e['name']} | {doorlabel}\n"+(f"Wheel hubs {m['axles']*1000:.0f} mm | floor {m['floor']*1000:.0f} mm" if self.exterior_only else f"Steering {m['steering']*1000:.0f} mm | floor {m['floor']*1000:.0f} mm"))
            item.setToolTip(f"Wheelbase mismatch: {m['wheelbase']*1000:.1f} mm\nWheel hub RMS: {m['axles']*1000:.1f} mm\nFloor error: {m['floor']*1000:.1f} mm" if self.exterior_only else f"Steering-relative axle error: {m['steering']*1000:.1f} mm\nTyre floor error after aligning steering: {m['floor']*1000:.1f} mm\nWheel hub RMS: {m['axles']*1000:.1f} mm")
            item.setData(Qt.UserRole,i);self.car_list.addItem(item)
        self.catalogue_stack.setCurrentIndex(2);self.catalogue_path.setText("Best fit - wheels and tyre floor" if self.exterior_only else "Best fit • steering first, then floor and wheel hubs");self.catalogue_back.setEnabled(True)
    def browse_car(self,item):
        self.clear_ghost()
        idx=item.data(Qt.UserRole)
        if idx is None or not 0<=idx<self.donor.count():return
        entry=self.donor.itemData(idx)
        if not self.donor_compatible(entry):
            sav_message(self,"Choose another donor",f"The approved moving doors require a donor with {self.required_door_count()} native door anchors. Select a compatible donor, or explicitly keep the unwanted doors fixed in Review.",kind="warning");return
        self.donor.setCurrentIndex(idx)
        if self.control_mode=="easy":self._guide_fit_stage(1,"Donor selected. Compare another car from this list, or click Done comparing donors to continue.")
        # Both control modes keep the catalogue page and existing list open.
        # The explicit Done button or another guided step closes it.
    def eventFilter(self,obj,event):
        if hasattr(self,"car_list") and obj==self.car_list.viewport() and event.type()==QEvent.Leave:self.clear_ghost()
        return super().eventFilter(obj,event)
    def queue_ghost(self,item):
        # Easy mode ranks only on explicit Best fit and decodes a selected car
        # only on click. Avoid a transient hover-triggered geometry load.
        if self.control_mode=="easy":return
        idx=item.data(Qt.UserRole)
        if idx is None:self.clear_ghost();return
        if idx==self.donor.currentIndex():self.clear_ghost();return
        self.ghost_index=idx;self.hover_timer.start()
    def get_donor(self,index,entry=None):
        from donor_fit import prepare_donor
        if index not in self.donor_cache:
            # bounded cache avoids accumulating hundreds of large stock meshes
            if len(self.donor_cache)>=5:self.donor_cache.pop(next(iter(self.donor_cache)))
            self.donor_cache[index]=prepare_donor(entry if entry is not None else self.donor.itemData(index),self.world_parts)
        return self.donor_cache[index]
    def show_ghost(self):
        if self.ghost_index is None or not self.ready:return
        try:
            idx=self.ghost_index;self.ghost=self.get_donor(idx)
            self.donor_label.setText("PREVIEW ONLY: "+self.donor.itemData(idx)["name"]+"  •  Click to select")
            self.refresh()
        except Exception:self.clear_ghost()
    def clear_ghost(self):
        if hasattr(self,"hover_timer"):self.hover_timer.stop()
        self.ghost_index=None
        if self.ghost is not None:
            self.ghost=None
            e=self.donor.currentData()
            if e:self.donor_label.setText(f"{e['name']} | "+(f"{e['doors']} doors" if e["doors"] else "Specialty / no standard door pair")+f" | {e['class']}")
            self.refresh()
    @staticmethod
    def world_parts(doc,blob,keys=None):
        frame=[];parts,_=scene(doc,blob,{},0,frame=frame,keys=keys)
        lo,hi=frame;center=(lo+hi)/2;factor=3.1/max(max(hi-lo),1e-8)
        result=Parts();result.source=list(parts.source);result.extend((mesh,mat,v/factor+center,n,ix) for mesh,mat,v,n,ix in parts);return result,frame
    @staticmethod
    def coords(layout,values,lo,hi):
        row=QHBoxLayout();controls=[];layout.addLayout(row)
        for name,value in zip("XYZ",values):
            col=QVBoxLayout();row.addLayout(col);col.addWidget(QLabel(name))
            control=QDoubleSpinBox();control.setRange(lo,hi);control.setDecimals(4);control.setSingleStep(.01);control.setValue(float(value));col.addWidget(control);controls.append(control)
        return controls
    def load_donor(self,*_):
        from donor_fit import anchors
        e=self.donor.currentData()
        if not e:return
        self.donor_label.setText(f"{e['name']} | "+(f"{e['doors']} doors" if e["doors"] else "Specialty / no standard door pair")+f" | {e['class']}")
        comparison=None
        if self.ready and self.vehicle_button.isChecked() and not self.paint_mode and getattr(self,"donor_anchors",None):
            try:comparison=(comparison_floor_reference(self.donor_anchors,self.donor_floor),self.get_values(self.offset).copy(),self.center.copy(),self.factor,self.front_height.value(),self.rear_height.value())
            except (KeyError,ValueError):pass
        self.ready=False
        try:
            idx=self.donor.currentIndex();data=load_with_progress(self,"Loading selected donor and measuring tyre contact...",lambda:self.get_donor(idx,e))
            self.donor_parts=data["parts"];self.donor_bounds=data["bounds"];self.donor_anchors=data["anchors"]
            self.donor_grip=data["grip"];self.donor_width=data["width"];self.donor_masks=data["masks"];self.donor_floor=data["tyre_floor"]
            self.donor_floor_exact=bool(data["tyre_exact"]);self.keep_floor.setEnabled(self.donor_floor_exact);self.floor_quick.setEnabled(self.source_wheels is not None)
            warning=" | Check wheel height manually (estimated floor)" if not self.donor_floor_exact else ""
            if not self.donor_compatible(e):warning+=f" | Choose a donor with {self.required_door_count()} native doors before export."
            if e["id"]!="coquette" and any(c.get("role")=="sliding-window candidate" and self.studio.decisions.get(n) is True for n,c in self.studio.candidates.items()):warning+=" | Rolling glass is not calibrated for this donor; glass stays attached to its matching door."
            self.donor_label.setText(self.donor_label.text()+warning);self.donor_label.setToolTip(warning.strip(" |"));self.orientation_note=data["orientation_note"]+warning;self.auto.setEnabled(self.source_confirmed)
            handling=self.stock_suspension.get(e["id"])
            if handling:
                fmt=lambda values:" / ".join(f"{v*1000:.0f}" for v in values)
                self.suspension_label.setText(f"Stock handling (two axle records)\nRaise: {fmt(handling['raise'])} mm\nUpper: {fmt(handling['upper'])} mm\nLower: {fmt(handling['lower'])} mm")
            else:self.suspension_label.setText("Stock suspension fields not decoded for this model.")
            self.keep_floor.setChecked(True)
            for ctrl,v in zip(self.donor_steer,self.donor_alignment_anchor()):ctrl.setValue(float(v))
            if comparison is not None:
                old_ref,old_offset,old_center,old_factor,front_height,rear_height=comparison
                delta=comparison_floor_reference(self.donor_anchors,self.donor_floor)-old_ref
                # Offset is still donor-local for saving/export. Transform the
                # viewport origin by the same delta, so the source/floor stay
                # perfectly stationary in the comparison world.
                self.front_height.setValue(front_height);self.rear_height.setValue(rear_height)
                for ctrl,v in zip(self.offset,old_offset+delta):ctrl.setValue(float(v))
                self.center=old_center+(self.get_values(self.offset)-old_offset);self.factor=old_factor
            else:
                self.front_height.setValue(0);self.rear_height.setValue(0)
                lo=np.minimum(self.donor_bounds[0],self.source_bounds[0]);hi=np.maximum(self.donor_bounds[1],self.source_bounds[1])
                self.center=(lo+hi)/2;self.factor=3.1/max(max(hi-lo),1e-8)
                for c in self.offset:c.setValue(0)
            self.ready=True;self.refresh()
        except Exception as ex:sav_message(self,"Donor",str(ex),kind="warning")
    def choose_text_color(self):
        c=sav_choose_colour(self.tyre_text_color,self,"Tyre lettering colour")
        if c.isValid():self.tyre_text_color=c;self.refresh()
    def _replaced_tyre_corners(self):
        from addon_commit import committed,CORNERS
        return {CORNERS.index(r["corner"]) for r in committed(getattr(self.studio,"_addon_placements",[])) if r["category"] in ("wheel","tire")}
    def letter_meshes(self):
        replaced=self._replaced_tyre_corners()
        key=(self.tyre_text.text().strip(),self.tyre_font.currentFont().family(),self.tyre_text_size.value(),self.import_yaw,self.tyre_text_repeat.value(),tuple(sorted(replaced)),frozenset(k for k,v in self.studio.face_overrides.items() if v==DELETED))
        if key==self.tyre_text_cache:return self.tyre_text_meshes
        self.tyre_text_cache=key;self.tyre_text_meshes=[]
        if not key[0] or self.source_wheels is None:
            self.tyre_text_note.setText("Enter lettering to preview on the detected sidewalls.");return []
        from tyre_lettering import raster,project_ring
        deletion_masks=hide_deleted_in_fit(self,[np.zeros(len(p[-1])//3,dtype=bool) for p in self.source_parts])
        mask=raster(key[0],key[1])
        for corner in range(4):
            if corner in replaced:continue
            triangles=[v[ix.reshape(-1,3)[(owner==corner)&wall&~deleted]] for (_,_,v,n,ix),owner,wall,deleted in zip(self.source_parts,self.wheel_face_masks,self.sidewall_masks,deletion_masks) if np.any((owner==corner)&wall&~deleted)]
            if not triangles:continue
            mesh=project_ring(np.vstack(triangles),self.source_wheels[corner],mask,key[2],repeat=key[4])
            if mesh is not None:self.tyre_text_meshes.append((corner,*mesh))
        hits=len(self.tyre_text_meshes)
        if hits:self.tyre_text_note.setText(f"Projected {key[4]} per tyre on {hits}/4 verified sidewalls.")
        else:self.tyre_text_note.setText("Lettering does not fit on the verified rubber. Try fewer repeats or a smaller size.")
        return self.tyre_text_meshes
    def sync_tyre_style(self,*_):
        self.letter_details.setVisible(bool(self.tyre_text.text().strip()) or self.control_mode=="complete")
        self.sidewall_buttons[self.sidewall_colour.currentText()].setChecked(True)
        replaced=self._replaced_tyre_corners();available=bool(self.sidewall_total and len(replaced)<4)
        self.sidewall_card.setEnabled(available);self.letter_card.setEnabled(available)
        self.replacement_tyre_note.setVisible(bool(replaced));self.replacement_tyre_note.setText("Unavailable for imported tyres" if len(replaced)==4 else "Unavailable for imported tyres; style applies only to original tyres.")
    def select_sidewall_button(self,name):
        if name==self.sidewall_colour.currentText():
            if name=="Custom colour":self.select_sidewall(name)
        else:self.sidewall_colour.setCurrentText(name)
    def select_sidewall(self,name):
        self.sidewall_buttons[name].setChecked(True)
        if name=="Custom colour":
            color=sav_choose_colour(self.sidewall_custom,self,"Sidewall colour")
            if color.isValid():self.sidewall_custom=color
        self.refresh()
    def sidewall_rgb(self):
        return {"Whitewall":(1.,1.,1.,1.),"Redwall":(.95,.025,.025,1.),"Pinkwall":(1.,.12,.57,1.)}.get(self.sidewall_colour.currentText(),(self.sidewall_custom.redF(),self.sidewall_custom.greenF(),self.sidewall_custom.blueF(),1.))
    def _paint_layer_values(self,key=None):
        key=key or self.paint_layer
        if key=="primary":return {"colour":None if self.paint_colour is None else self.paint_colour.name(),"materials":sorted(self.paint_slots),"solid":self.paint_solid,"finish":self.paint_finish,"gradient":None if self.paint_gradient is None else [dict(stop) for stop in self.paint_gradient]}
        return dict(self.paint_extra[key])
    def _change_layer_values(self,**updates):
        key=self.paint_layer
        if key=="primary":
            if "colour" in updates:self.paint_colour=QColor(updates["colour"]) if updates["colour"] else None
            if "materials" in updates:self.paint_slots=set(updates["materials"])
            if "solid" in updates:self.paint_solid=bool(updates["solid"])
            if "finish" in updates:self.paint_finish=updates["finish"]
            if "gradient" in updates:self.paint_gradient=None if updates["gradient"] is None else [dict(stop) for stop in updates["gradient"]]
        else:self.paint_extra[key].update(updates)
    def _sync_paint_layer_controls(self):
        # Presentation-only signal-blocked sync: no paint work or garage refresh.
        labels={"primary":"Primary","secondary":"Secondary","interior":"Interior Trim"}
        if self.control_mode=="easy" and self.paint_layer!="primary" and not self._paint_layer_values()["materials"]:self.paint_layer="primary"
        record=self._paint_layer_values();keys=("primary","secondary","interior")
        for key,button in self.paint_layer_buttons.items():
            slots=self._paint_layer_values(key)["materials"];available=key=="primary" or bool(slots) or self.control_mode=="complete"
            button.setEnabled(available);button.setText(labels[key]+(" (none)" if not slots and key!="primary" else ""))
            button.setToolTip(f"{len(slots)} assigned material(s)" if slots else "No distinct paint layer detected. Use Complete Control to assign actual materials manually.")
            button.blockSignals(True);button.setChecked(key==self.paint_layer);button.blockSignals(False)
        taken={i:labels[k] for k in keys if k!=self.paint_layer for i in self._paint_layer_values(k)["materials"]}
        self.paint_list.blockSignals(True)
        for i in range(self.paint_list.count()):
            item=self.paint_list.item(i);idx=item.data(Qt.UserRole);flags=item.flags()
            item.setFlags(flags&~Qt.ItemIsUserCheckable if idx in taken else flags|Qt.ItemIsUserCheckable)
            item.setToolTip(f"Assigned to {taken[idx]}. Remove from that layer first." if idx in taken else "")
            item.setCheckState(Qt.Checked if idx in record["materials"] else Qt.Unchecked)
        self.paint_list.blockSignals(False)
        for widget,value in ((self.paint_solid_box,record["solid"]),(self.finish_picker,record["finish"])):
            widget.blockSignals(True)
            if widget is self.paint_solid_box:widget.setChecked(not bool(value))
            else:widget.setCurrentText(value)
            widget.blockSignals(False)
        colour=record.get("colour");n=len(record["materials"])
        gradient=record.get("gradient")
        if gradient:
            idx=min(max(self.gradient_selection.get(self.paint_layer,0),0),len(gradient)-1);colour=gradient[idx]["colour"]
        name=next((title for hex_,(_,title) in self.paint_swatch_buttons.items() if colour and hex_.lower()==colour.lower()),colour.upper() if colour else "Original colour")
        textured=any(self.source_doc["materials"][i].get("pbrMetallicRoughness",{}).get("baseColorTexture") for i in record["materials"])
        self.paint_solid_box.setVisible(bool(textured) and not bool(gradient))
        self.paint_status.setText((f"Gradient | {len(gradient)} colours" if gradient else name) if n else "Choose a paint material")
        self.paint_surface_button.setText("Change paint materials" if n else "Choose paint materials")
        self._sync_gradient_controls(record)
        self.paint_status.setToolTip(f"{labels[self.paint_layer]} | {n} material(s) assigned")
        for hex_,(button,title) in self.paint_swatch_buttons.items():
            chosen=bool(colour and hex_.lower()==colour.lower())
            button.setChecked(chosen);button.setText("✓" if chosen else "")
            button.setStyleSheet(f"background:{hex_};color:{'#171019' if title in ('Yellow','White','Pink') else '#fff'};border:{'2px solid #e8c8ff' if chosen else '1px solid #74677d'};border-radius:6px;padding:0;")
        self.finish_chip_group.setExclusive(False)
        for finish,button in self.finish_chips.items():button.setChecked(record["finish"]==finish)
        self.finish_chip_group.setExclusive(True)
    def select_paint_layer(self,key):
        if key not in ("primary","secondary","interior"):return
        if key!="primary" and not self._paint_layer_values(key)["materials"] and self.control_mode!="complete":return
        self.paint_layer=key;self._sync_paint_layer_controls()
    def choose_paint_materials(self):
        dialog=QDialog(self);dialog.setWindowTitle("Choose paint materials");dialog.resize(460,510);layout=QVBoxLayout(dialog)
        hint=QLabel("Select the materials for this paint layer. Avoid shared textures, lights, glass and rubber. Existing bodywork stays intact.");hint.setWordWrap(True);layout.addWidget(hint)
        choices=QListWidget();layout.addWidget(choices,1)
        active=set(self._paint_layer_values()["materials"])
        occupied={i for k in ("primary","secondary","interior") if k!=self.paint_layer for i in self._paint_layer_values(k)["materials"]}
        for i,m in enumerate(self.source_doc.get("materials",[])):
            label=m.get("name",f"Material {i}")
            if i in self.suggested_paint_layers.get(self.paint_layer,[]):label="Suggested body paint | "+label
            if i in occupied:label+=" (another layer)"
            row=QListWidgetItem(label);row.setData(Qt.UserRole,i);row.setFlags(row.flags()|Qt.ItemIsUserCheckable if i not in occupied else row.flags()&~Qt.ItemIsEnabled)
            row.setCheckState(Qt.Checked if i in active else Qt.Unchecked)
            q=m.get("pbrMetallicRoughness",{});rgb=q.get("baseColorFactor",[1,1,1,1])
            pix=QPixmap(18,18);pix.fill(QColor.fromRgbF(*[float(max(0,min(1,k))) for k in rgb]));row.setIcon(QIcon(pix));choices.addItem(row)
        buttons=QDialogButtonBox(QDialogButtonBox.Ok|QDialogButtonBox.Cancel);buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
        if dialog.exec()!=QDialog.Accepted:return
        slots=[choices.item(i).data(Qt.UserRole) for i in range(choices.count()) if choices.item(i).checkState()==Qt.Checked]
        self.paint_assignment_reviewed=True;self._change_layer_values(materials=slots,**({"gradient":None} if not slots else {}));self._sync_paint_layer_controls();self.refresh()
    def update_paint_slots(self,*_):
        slots={self.paint_list.item(i).data(Qt.UserRole) for i in range(self.paint_list.count()) if self.paint_list.item(i).checkState()==Qt.Checked}
        occupied={i for k in ("primary","secondary","interior") if k!=self.paint_layer for i in self._paint_layer_values(k)["materials"]}
        self.paint_assignment_reviewed=True;self._change_layer_values(materials=sorted(slots-occupied),**({"gradient":None} if not slots-occupied else {}));self._sync_paint_layer_controls();self.refresh()
    def choose_paint(self):
        row=self._paint_layer_values();stops=self._gradient_stops();idx=min(self.gradient_selection.get(self.paint_layer,0),len(stops)-1)
        current=stops[idx]["colour"] if stops else row.get("colour")
        c=sav_choose_colour(QColor(current) if current else QColor("#ff349d"),self,"Choose gradient stop colour" if stops else "Choose layer colour")
        if c.isValid():self.set_paint(c)
    def set_paint(self,c):
        stops=self._gradient_stops()
        if stops and c is not None:
            idx=min(self.gradient_selection.get(self.paint_layer,0),len(stops)-1);stops[idx]["colour"]=c.name();self._set_gradient_stops(stops,idx);return
        record=self._paint_layer_values()
        textured=any(self.source_doc["materials"][i].get("pbrMetallicRoughness",{}).get("baseColorTexture") for i in record["materials"])
        # First colour choice on a textured painted body defaults to solid;
        # unchecking the visible option subsequently preserves/tints the original design.
        solid=True if c is not None and record["colour"] is None and textured else record["solid"]
        self._change_layer_values(colour=None if c is None else c.name(),gradient=None,solid=solid);self._sync_paint_layer_controls();self.refresh()
    def change_rim_finish(self,value):
        from paint_choice import RIM_FINISHES
        self.rim_finish=value if value in RIM_FINISHES else "Original"
        self.rim_finish_chips[self.rim_finish].setChecked(True)
        self.refresh()
    def change_finish(self,value):
        self._change_layer_values(finish=value);self._sync_paint_layer_controls();self.refresh()
    def change_solid_paint(self,value):
        self._change_layer_values(solid=not bool(value));self.refresh()
    def reset_paint(self):
        self.gradient_refresh_timer.stop();self.gradient_stash.pop(self.paint_layer,None)
        self._change_layer_values(colour=None,gradient=None,solid=False,finish="Original");self._sync_paint_layer_controls();self.refresh()
    def paint_record(self):
        row=self._paint_layer_values("primary")
        for key in ("secondary","interior"):row[key]=self._paint_layer_values(key)
        row["assignment_reviewed"]=self.paint_assignment_reviewed
        row["decals"]=list(self.picture_decals)
        return row
    def _restore_paint_record(self,record):
        from paint_choice import normalize_record
        row=normalize_record(record,self.source_doc);self.paint_layer="primary"
        self.paint_assignment_reviewed=bool(record.get("assignment_reviewed",False))
        if not self.paint_assignment_reviewed and not row["materials"] and not row["secondary"]["materials"] and not row["interior"]["materials"]:
            for key in ("primary","secondary","interior"):
                (row if key=="primary" else row[key])["materials"]=list(self.suggested_paint_layers.get(key,[]))
        self.paint_colour=QColor(row["colour"]) if row.get("colour") else None;self.paint_slots=set(row["materials"]);self.paint_solid=bool(row["solid"]);self.paint_finish=row["finish"];self.paint_gradient=row.get("gradient");self.gradient_selection={"primary":0,"secondary":0};self.gradient_stash={}
        for key in ("secondary","interior"):self.paint_extra[key]=dict(row[key])
        from paint_decals import normalize as normalize_pictures
        self.picture_decals=normalize_pictures(record.get("decals",[]));self.refresh_picture_list()
        self._sync_paint_layer_controls()
    def orbit_paint(self):
        # The showcase is intentionally camera-locked; only designated
        # showroom destinations animate. Legacy orbit control is disabled.
        self.orbit_timer.stop()
    def refresh_parking_inventory(self):
        from garage_installed import enumerate_installed
        from runner_install import discover
        paths=list(discover())
        paths.extend(getattr(self.studio,"manager_extra",[]))
        runner=getattr(self.studio,"runner_select",None)
        if runner and runner.currentText().strip():
            paths.append(Path(runner.currentText().strip()))
        self._parking_entries=enumerate_installed(paths,max_cars=16)
        self._parking_lifts=max(4,(len(self._parking_entries)+1)//2)
    def _sync_turntable_controls(self):
        enabled=bool(self.paint_mode and self.paint_camera_destination=="podium" and self._paint_camera_job is None and getattr(self.view,"garage_groups",{}))
        self.turntable_left.setEnabled(enabled);self.turntable_right.setEnabled(enabled)
        self._turntable_focus_changed(None,QApplication.focusWidget())
    @staticmethod
    def _turntable_typing_focus(widget):
        while widget is not None:
            if isinstance(widget,(QLineEdit,QTextEdit,QPlainTextEdit,QAbstractSpinBox,QFontComboBox)):return True
            if isinstance(widget,QComboBox) and widget.isEditable():return True
            widget=widget.parentWidget()
        return False
    def _turntable_focus_changed(self,old,current):
        enabled=bool(self.turntable_left.isEnabled() and not self._turntable_typing_focus(current))
        for shortcut in self.turntable_shortcuts:shortcut.setEnabled(enabled)
    def _rotate_turntable_key(self,step):
        if self._turntable_typing_focus(QApplication.focusWidget()):return
        self.rotate_turntable(step)
    def rotate_turntable(self,step):
        # Display only. The shared renderer rotates the editable car and inner
        # platform disk; fitted geometry/export coordinates never change.
        if not self.paint_mode or self.paint_camera_destination!="podium" or self._paint_camera_job is not None or not getattr(self.view,"garage_groups",{}):return
        self.view.paint_turntable_angle=(getattr(self.view,"paint_turntable_angle",0.)+float(step))%360.
        self.view.update()
    def _showroom_pose(self,wing=False):
        # Reference showroom frame is a low, flattering 142°/8° three-quarter
        # look at the centered car. Installed overview uses the same physical
        # front aisle and a target scaled to the current modular garage width.
        has_room=bool(getattr(self.view,"garage_groups",{}));cx,cz=getattr(self.view,"garage_center",(0.,0.)) if has_room else (0.,0.)
        top=getattr(self.view,"garage_platform_y",-.49) if has_room else -.49
        if wing and has_room:
            from garage_annex import parking_slots
            count=getattr(self.view,"garage_lift_count",4)
            eye=np.array([cx+1.20,top+1.62,cz-3.74])
            slots=parking_slots(cx,cz,getattr(self.view,"garage_floor_y",top-.10),lift_count=count)
            # Frame the real near and far parking extents, not merely the
            # numerical midpoint of a long row. Retain a slight far-bay bias.
            angles=[math.atan2(z-eye[2],eye[0]-x) for slot in slots
                    for x in (slot["x"]-slot["width"]*.5,slot["x"]+slot["width"]*.5)
                    for z in (slot["z"]-slot["length"]*.5,slot["z"]+slot["length"]*.5)]
            aim=(min(angles)+max(angles))*.5-math.radians(3.)
            distance=13.+max(0,count-4)
            target=np.array([eye[0]-distance*math.cos(aim),top+.82,eye[2]+distance*math.sin(aim)])
        else:
            target=np.array([cx,top+.62,cz]);yaw=math.radians(142.);pitch=math.radians(8.);dist=4.25
            eye=target+dist*np.array([-math.sin(yaw)*math.cos(pitch),math.sin(pitch),math.cos(yaw)*math.cos(pitch)])
        if has_room:
            from garage_annex import width
            wing_width=width(getattr(self.view,"garage_lift_count",4)) if getattr(self.view,"garage_annex",False) else 0.
            floor=getattr(self.view,"garage_floor_y",top-.1)
            eye=np.clip(eye,[cx-3.48-wing_width,floor+.07,cz-4.08],[cx+3.48,floor+2.70,cz+4.08])
        return eye,target
    def _set_showroom_pose(self,eye,target):
        delta=np.asarray(eye)-np.asarray(target);horizontal=float(np.linalg.norm(delta[[0,2]]))
        self.view.target=np.asarray(target,dtype=float).copy();self.view.distance=max(.01,float(np.linalg.norm(delta)))
        self.view.yaw=math.degrees(math.atan2(-delta[0],delta[2]));self.view.pitch=math.degrees(math.atan2(delta[1],horizontal));self.view.free_look=False;self.view.pan=(0.,0.)
        self.view.update()
    def _animate_showroom_pose(self,wing):
        if not self.paint_mode:return
        self.paint_camera_destination="wing" if wing else "podium";end_eye,end_target=self._showroom_pose(wing);self._paint_camera_job=(time.monotonic(),np.asarray(self.view.eye()).copy(),np.asarray(self.view.target).copy(),end_eye,end_target)
        self._sync_turntable_controls();self.paint_camera_timer.start();self._tick_paint_camera()
    def _tick_paint_camera(self):
        if not self.paint_mode or self._paint_camera_job is None:self.paint_camera_timer.stop();return
        t,a,b,c,d=self._paint_camera_job;f=min(1.,max(0.,(time.monotonic()-t)/1.05));q=f*f*(3.-2.*f)
        # Eyes and targets move inside the convex room, not through its walls.
        # Position/rotation only: renderer reuses the existing parts and upload.
        self._set_showroom_pose(a+(c-a)*q,b+(d-b)*q)
        if f>=1.:self.paint_camera_timer.stop();self._paint_camera_job=None;self._sync_turntable_controls()
    def view_parking_bays(self):
        if getattr(self.view,"garage_annex",False):self._animate_showroom_pose(True)
    def view_editing_podium(self):
        self._animate_showroom_pose(False)
    def sync_fit_view_controls(self,*_):
        if not hasattr(self,"fit_eye"):return
        self.fit_eye.setVisible(not self.paint_mode);self.fit_camera_card.setVisible(not self.paint_mode and self.fit_eye.isChecked());self.fit_camera_card.adjustSize();self.fit_eye.raise_()
        if self.fit_eye.isChecked():self.fit_camera_card.raise_()
    def set_paint_mode(self,active):
        was_active=self.paint_mode
        if active and not was_active:
            self._fit_split_sizes=self.fit_split.sizes();self._fit_camera_state=(np.asarray(self.view.target).copy(),self.view.yaw,self.view.pitch,self.view.distance,self.view.free_look,self.view.pan)
        from garage_paint_residency import switch_paint_view
        switch_paint_view(self.view,active)
        self.paint_mode=active
        self.sync_fit_view_controls()
        self.view.progressive_workshop_upload=bool(active)
        if not active:self.view.paint_gradient_axis=None
        self.paint_camera_timer.stop();self._paint_camera_job=None;self.paint_camera_destination="podium";self.view.set_showroom_lock(active);
        if not active:self._picture_pending=False;self.view.picture_pick_active=False
        self.view.paint_turntable_enabled=bool(active)
        for button in self.fit_top_controls:button.setVisible(not active)
        self.paint_back_button.setVisible(active);self.paint_footer.setVisible(active);self.showroom_stage.set_paint(active);self.fit_title.setVisible(not active);self.fit_hint.setVisible(not active)
        self.fit_title.setText("PAINT & FINISH  |  SHOWROOM" if active else "DONOR ALIGNMENT")
        self.fit_hint.setText("Choose a paint layer, preview the fixed showroom view, or pan to installed cars." if active else self.fit_hint_text)
        self.fit_scroll.setMinimumWidth(285 if active else 355)
        if active:
            total=max(600,sum(self.fit_split.sizes()));self.fit_split.setSizes([0,total-330 if self.control_mode=="complete" else total,330 if self.control_mode=="complete" else 0])
        elif was_active and self._fit_split_sizes:self.fit_split.setSizes(self._fit_split_sizes)
        self.apply_control_mode(self.control_mode);self.fit_tabs.setCurrentIndex(3 if active else 0);self.vehicle_button.setChecked(False);self.catalogue_panel.hide()
        if active:
            self.refresh_parking_inventory();self.clear_ghost();self.view.clean_shell=False
        else:
            self.view.clean_shell=not self.xray_overlay.isChecked();self.view.garage_groups={};self.view.garage_annex=False;self.view.hidden=set();self.orbit_timer.stop();self.view._motion_timer.stop();self.view._motion_parts=None;self.view._motion_job=None;self.view.garage_motion_state=None
        self.export_fitted.setText("Next: export & install" if active else "Next: paint & finish");self.refresh()
        if active:self._set_showroom_pose(*self._showroom_pose(False))
        elif was_active and self._fit_camera_state is not None:
            self.view.target,self.view.yaw,self.view.pitch,self.view.distance,self.view.free_look,self.view.pan=self._fit_camera_state;self.view.update()
        self._sync_turntable_controls()
    def refresh_paint(self):
        from copy import deepcopy
        from paint_choice import apply as apply_paint
        from automotive import classify,plan
        # Only paint material dictionaries are changed here. Share immutable
        # source mesh/texture tables until an actual workshop rebuild is needed.
        paint=self.paint_record()
        doc={**self.source_doc,"materials":deepcopy(self.source_doc.get("materials",[]))}
        apply_paint(doc,paint,preview=True)
        from paint_choice import rim_material_candidate,rim_finish_material,wheel_rubber_masks,mixed_tyre_atlas_slots,rubber_finish_material,sidewall_tint_material
        rim_source=sorted({mat for (_,mat,_,_,_),owner in zip(self.source_parts,self.wheel_face_masks)
                           if 0<=mat<len(self.source_doc.get("materials",[])) and (owner>=0).any() and rim_material_candidate(self.source_doc["materials"][mat])})
        rim_slots={mat:len(doc["materials"])+2+i for i,mat in enumerate(rim_source)}
        rim_rows={rim_slots[mat]:rim_finish_material(self.source_doc["materials"][mat],self.rim_finish) for mat in rim_source}
        tags=tuple(id(x) for x in self.wheel_face_masks)
        if getattr(self,"_rubber_mask_tags",None)!=tags:
            islands=None
            if mixed_tyre_atlas_slots(self.source_doc):
                from geometry_candidates import geometry_islands
                islands=geometry_islands(self.source_doc,self.source_blob)
            self._rubber_mask_tags=tags
            self._rubber_masks=wheel_rubber_masks(self.source_doc,self.source_parts,self.wheel_face_masks,islands)
        rubber_source=sorted({mat for (_,mat,_,_,_),mask in zip(self.source_parts,self._rubber_masks)
                              if mat>=0 and mask.any()})
        rubber_slots={mat:len(doc["materials"])+2+len(rim_slots)+i for i,mat in enumerate(rubber_source)}
        rubber_rows={rubber_slots[mat]:rubber_finish_material(self.source_doc["materials"][mat]) for mat in rubber_source}
        wall_source=sorted({mat for (_,mat,_,_,_),owner,wall in zip(self.source_parts,self.wheel_face_masks,self.sidewall_masks)
                            if 0<=mat<len(self.source_doc.get("materials",[])) and ((owner>=0)&wall).any()})
        wall_slots={mat:len(doc["materials"])+2+len(rim_slots)+len(rubber_slots)+i for i,mat in enumerate(wall_source)}
        wall_rows={wall_slots[mat]:sidewall_tint_material(self.source_doc["materials"][mat],self.sidewall_rgb()) for mat in wall_source}
        offset=self.get_values(self.offset);scale=self.scale.value()
        from paint_gradient import fitted_axis
        self.view.paint_gradient_axis=fitted_axis(self,preview=True) if any(layer.get("gradient") and layer.get("materials") for layer in (paint,paint.get("secondary",{}))) else None
        # Paint modes never alter geometry or the source texture bindings
        # seen by the GPU. The renderer reads sampler overrides per material.
        garage_mode=getattr(self.studio,"garage_mode","complex") or "complex"
        from addon_commit import preview_key,preview_fit_data,append_preview
        from wheel_camber import tilt,matrix as camber_matrix
        config=(id(self.source_doc),preview_key(self),float(scale),tuple(offset),self.import_yaw,tuple(self.center),float(self.factor),tuple(self.donor_floor),garage_mode,
                tuple(self.wheel_scales()),tuple(self.wheel_height_offsets()),
                self.front_width.value(),self.rear_width.value(),self.front_camber.value(),self.rear_camber.value(),self.front_track.value(),self.rear_track.value(),self.front_longitudinal.value(),self.rear_longitudinal.value(),
                self.sidewall_colour.currentText(),self.garage_checkbox.isChecked(),
                self.tyre_text.text().strip(),self.tyre_font.currentFont().family(),self.tyre_text_size.value(),self.tyre_text_repeat.value(),
                tuple((e["id"],str(e["runner"]),e.get("preview_sha256")) for e in getattr(self,"_parking_entries",())))
        picture_key=json.dumps(self.picture_decals,sort_keys=True)
        if (getattr(self,"_paint_geometry_key",None)==config and
            getattr(self,"_paint_cached_doc",None) is self.view.doc and self.view.parts):
            # Keep document, part, GPU buffers, texture handles and every
            # workshop / installed-car material live. Touch only changed rows.
            target=self.view.doc["materials"]
            for i,mat in enumerate(doc["materials"]):
                if mat!=target[i]:
                    target[i]=mat
                    self.view.rows[i]=classify(mat,self.view.rows[i].get("meshes",()))
            for slot,mat in rim_rows.items():
                if mat!=target[slot]:
                    target[slot]=mat;self.view.rows[slot]=classify(mat,self.view.rows[slot].get("meshes",()))
            k=len(doc["materials"])+1  # the hero lettering material
            c=self.tyre_text_color
            value=[c.redF(),c.greenF(),c.blueF(),1.]
            if target[k]["pbrMetallicRoughness"].get("baseColorFactor")!=value:
                target[k]["pbrMetallicRoughness"]["baseColorFactor"]=value
                self.view.rows[k]=classify(target[k],self.view.rows[k].get("meshes",()))
            if getattr(self,"_paint_picture_key",None)!=picture_key:
                self._refresh_picture_layer(offset,scale,picture_key)
            self.view.update()
            return
        doc=deepcopy(doc)
        parts=Parts();wheel_contact=[]
        heights=self.wheel_height_offsets()
        widths=np.array([self.front_width.value()]*2+[self.rear_width.value()]*2)/100
        track=np.array([-self.front_track.value(),self.front_track.value(),-self.rear_track.value(),self.rear_track.value()])/1000
        longitudinal=self.wheel_longitudinal_offsets()
        sizes=self.wheel_scales()
        wall_idx=len(doc["materials"]);doc["materials"].append(sidewall_tint_material({},self.sidewall_rgb()))
        text_idx=len(doc["materials"]);c=self.tyre_text_color;doc["materials"].append({"name":"Tyre lettering","pbrMetallicRoughness":{"baseColorFactor":[c.redF(),c.greenF(),c.blueF(),1],"metallicFactor":0.,"roughnessFactor":.85}})
        doc["materials"].extend(rim_rows.values())
        doc["materials"].extend(rubber_rows.values())
        doc["materials"].extend(wall_rows.values())
        yaw=np.diag([-1.,1.,-1.]) if self.import_yaw==180 else np.eye(3)
        hide,addon_records,addon_assets,replaced_tires=preview_fit_data(self);hide=hide_deleted_in_fit(self,hide)
        self.view.picture_body_indices=set()
        for (mesh,mat,v,n,ix),owners,wall,rubber,(attrs,matrix),concealed in zip(self.source_parts,self.wheel_face_masks,self.sidewall_masks,self._rubber_masks,self.source_uv,hide):
            verts=((v*scale+offset-self.center)*self.factor).astype("f");faces=ix.reshape(-1,3)
            def add(slot,pts,norm,indices,source):
                if len(indices):parts.append((mesh,slot,pts,norm,indices.ravel()));parts.source.append(source)
            body=(owners<0)&~concealed
            if body.any():self.view.picture_body_indices.add(len(parts))
            add(mat,verts,n,faces[body],(attrs,yaw@matrix))
            for corner in range(4):
                whe=(owners==corner)&~concealed
                if not whe.any():continue
                hub=(self.source_wheels[corner]*scale+offset-self.center)*self.factor
                factor=np.array([sizes[corner]*widths[corner],sizes[corner],sizes[corner]])
                moved=(hub+(verts-hub)*factor).astype("f");normal=(n/factor).astype("f");normal/=np.maximum(np.linalg.norm(normal,axis=1,keepdims=True),1e-10)
                moved,normal=tilt(self,corner,moved,normal,hub);moved[:,1]+=heights[corner]*self.factor;moved[:,0]+=track[corner]*self.factor;moved[:,2]+=longitudinal[corner]*self.factor
                wheel_contact.append(float(moved[faces[whe].ravel(),1].min()))
                coloured=whe&wall&rubber if self.sidewall_colour.currentText()!="Original" else np.zeros_like(whe)
                add(rim_slots.get(mat,mat),moved,normal,faces[whe&~coloured&~rubber],(attrs,camber_matrix(self,corner)@yaw@matrix))
                add(rubber_slots.get(mat,mat),moved,normal,faces[whe&~coloured&rubber],(attrs,camber_matrix(self,corner)@yaw@matrix))
                add(wall_slots.get(mat,wall_idx),moved,normal,faces[coloured],(attrs,camber_matrix(self,corner)@yaw@matrix))
        blob=bytearray(self.source_blob) if addon_records else self.source_blob
        self.view.picture_base_part_count=len(parts)
        wheel_contact.extend(append_preview(self,parts,addon_records,addon_assets,offset,scale,widths,heights,track,longitudinal,sizes,doc=doc,blob=blob))
        if addon_records:doc["buffers"][0]["byteLength"]=len(blob);blob=bytes(blob)
        for corner,v,n,ix,_ in self.letter_meshes():
            if corner in replaced_tires:continue
            hub=(self.source_wheels[corner]*scale+offset-self.center)*self.factor;verts=((v*scale+offset-self.center)*self.factor).astype("f")
            factor=np.array([sizes[corner]*widths[corner],sizes[corner],sizes[corner]]);moved=(hub+(verts-hub)*factor).astype("f");moved,n=tilt(self,corner,moved,n,hub)
            moved[:,1]+=heights[corner]*self.factor;moved[:,0]+=track[corner]*self.factor;moved[:,2]+=longitudinal[corner]*self.factor
            parts.append((90000+corner,text_idx,moved,n,ix));parts.source.append(({},np.eye(3)))
        self.view.paint_turntable_ids=frozenset(mesh for mesh,*_ in parts)
        loading_panel=None
        self.view.garage_groups={};self.view.garage_annex=False;self.view.hidden=set()
        self.garage_bay_button.setEnabled(self.garage_checkbox.isChecked());self.garage_podium_button.setEnabled(self.garage_checkbox.isChecked())
        if self.garage_checkbox.isChecked():
            doc=deepcopy(doc)
            from garage_scene import workshop_stage_count
            from garage_full_cache import append_cached_workshop
            from garage_floor import FLOOR_DROP
            midpoint=((self.source_bounds[0]+self.source_bounds[1])*.5*scale+offset-self.center)*self.factor
            # Place the Paint podium just below the lowest actual fitted
            # wheel triangle; use donor floor only when no source wheel exists.
            top=(min(wheel_contact) if wheel_contact else (float(np.median(self.donor_floor))-self.center[1])*self.factor)-.004
            extent=(self.source_bounds[1]-self.source_bounds[0])*scale*self.factor
            from garage_annex import parking_slots
            from garage_installed import append_installed_cars
            entries=getattr(self,"_parking_entries",())
            lift_count=getattr(self,"_parking_lifts",4)
            cx,cz=float(midpoint[0]),float(midpoint[2])
            warm=getattr(self.window(),"_garage_preload",None) if garage_mode=="complex" else None
            ready=warm.summary()[0] if warm is not None else 0
            def prepare_showroom(report):
                # The foreground wrapper has paused new slices. Let the
                # current immutable cache fill complete, then stop
                # speculative work and assemble this specific fitted scene.
                slots=parking_slots(cx,cz,top-FLOOR_DROP,lift_count=lift_count)
                scene_count=workshop_stage_count(annex=True,garage_mode=garage_mode);total=1+scene_count+len(slots)
                report(0,total,"Preparing fitted car and asset inventory")
                if warm is not None:
                    # A full static scene already building may be promoted. Poll
                    # its actual stage metadata in this CPU worker, never the UI.
                    from garage_full_cache import status as full_preload_status
                    while True:
                        warm.wait_running_slice(timeout=.25)
                        with warm.cv:active=warm.active if not warm.closed else None
                        if active is None:break
                        if active==("prepare_startup",()):
                            (done,count,label),building=full_preload_status()
                            report(0,total,f"Background workshop: {done}/{count} stages | {label}")
                        else:report(0,total,"Finishing the active background asset")
                    warm.stop()
                report(1,total,"Prepared fitted car and asset inventory")
                from garage_optional import ASSET_ERRORS
                from garage_performance import append_performance_workshop
                saved=deepcopy(doc);num_parts=len(parts);num_source=len(parts.source)
                try:
                    full,groups=append_cached_workshop(doc,blob,parts,cx,cz,top,(extent[0],extent[2]),annex=True,lift_count=lift_count,display_quality="optimized",garage_mode=garage_mode,
                        progress=lambda done,count,label:report(1+done,total,label))
                except ASSET_ERRORS as exc:
                    print("Detailed showroom unavailable; using open floor:",exc,flush=True)
                    doc.clear();doc.update(deepcopy(saved));del parts[num_parts:];del parts.source[num_source:]
                    try:full,groups=append_performance_workshop(doc,blob,parts,cx,cz,top,(extent[0],extent[2]),lift_count=lift_count)
                    except ASSET_ERRORS as fallback:
                        print("Showroom unavailable; keeping car preview:",fallback,flush=True)
                        doc.clear();doc.update(deepcopy(saved));del parts[num_parts:];del parts.source[num_source:]
                        return blob,{},[]
                # Do not place floating installed cars where their lifts could not be loaded.
                if not any(groups.get(k) for k in ("parking","lifts","parking_lifts")):
                    return full,groups,[]
                before=deepcopy(doc);n=len(parts);m=len(parts.source)
                try:
                    full,ids,statuses=append_installed_cars(doc,full,parts,entries,slots,
                        progress=lambda done,count,label:report(1+scene_count+done,total,label))
                except ASSET_ERRORS as exc:
                    print("Installed preview skipped:",exc,flush=True)
                    doc.clear();doc.update(before);del parts[n:];del parts.source[m:];ids=set();statuses=[]
                groups["installed"]=ids
                return full,groups,statuses
            label=("Preparing lightweight floor, podium, lifts and installed cars..." if garage_mode=="performance" else "Preparing detailed showroom, parking lifts and installed cars...")+(f" {ready} static sources already prepared." if ready else "")
            (blob,groups,statuses),loading_panel=load_with_progress(self,label,prepare_showroom,title="Loading workshop",reports_progress=True,hold=True)
            self.view.garage_groups=groups;self.view.garage_annex=True;self.view.garage_lift_count=lift_count;self.view.garage_center=(cx,cz);self.view.garage_floor_y=top-FLOOR_DROP;self.view.garage_platform_y=top-.002
            count=sum(1 for row in statuses if row["visible"])
            missing=[row for row in statuses if row["id"] and not row["visible"]]
            self.garage_inventory_note.setText(f"Installed car bays: {count}/{lift_count*2} displayed" + (f" | {len(missing)} preview unavailable" if missing else ""))
            self.garage_inventory_note.setToolTip("\n".join(f"Bay {r['bay']+1}: {r['name'] or 'Empty'} — {r['status']}" for r in statuses))
        try:
            self._paint_base_scene=(doc,blob,parts,self.view.paint_turntable_ids,hide)
            self._paint_picture_key=None
            self.view.set_source(self.source,doc,blob);self.view.parts=parts;self.view.rows=plan(doc)
            self._paint_cached_doc=doc;self._paint_geometry_key=config
            self._refresh_picture_layer(offset,scale,picture_key)
            self._sync_turntable_controls()
            self.view.lines=[];self.view.gizmo=None;self.view.reference_points=[];self.view.focus=None;self.view.clean_shell=False
            if loading_panel is not None:_finish_showroom_loading(loading_panel,self.view)
            self.view.update()
        except Exception:
            if loading_panel is not None:loading_panel.hide();loading_panel.deleteLater()
            raise
    def _refresh_picture_layer(self,offset,scale,picture_key):
        # Reproject only the picture tail on the immutable fitted workshop.
        from paint_decals import append_preview as append_pictures
        from automotive import plan
        base_doc,base_blob,base_parts,hero_ids,hide=self._paint_base_scene
        old_parts=self.view.parts
        if self.view.doc is not base_doc:
            base_doc["materials"][:]=self.view.doc["materials"][:len(base_doc["materials"])]
        doc=dict(base_doc)
        for key in ("materials","images","textures","samplers","bufferViews","accessors"):
            doc[key]=list(base_doc.get(key,[]))
        doc["buffers"]=[dict(b) for b in base_doc["buffers"]]
        parts=Parts();parts.extend(base_parts);parts.source.extend(base_parts.source)
        if any(row["centre"] is not None for row in self.picture_decals):
            blob=bytearray(base_blob)
            append_pictures(self,parts,doc,blob,hide,offset,scale)
            doc["buffers"][0]["byteLength"]=len(blob);blob=bytes(blob)
        else:
            blob=base_blob;self.view.picture_visible_indices=set()
        self.view.doc,self.view.blob,self.view.parts=doc,blob,parts
        self.view.rows=plan(doc)
        self.view.picture_scene_base_count=len(base_parts)
        self.view.picture_scene_base_images=len(base_doc.get("images",[]))
        self.view.paint_turntable_ids=hero_ids|frozenset(p[0] for p in parts[len(base_parts):])
        if self.view._motion_parts is old_parts:
            self.view._motion_parts=parts
            state=self.view.garage_motion_state
            if state is not None and state[0] is old_parts:self.view.garage_motion_state=(parts,state[1],state[2])
        self._paint_cached_doc=doc;self._paint_picture_key=picture_key
        self.view.update()
    def wheel_scales(self):
        return np.array([self.front_size.value(),self.front_size.value(),self.rear_size.value(),self.rear_size.value()])/100
    def base_tyre_floor(self):
        from wheel_floor_lock import unshifted
        return unshifted(self)
    def wheel_height_offsets(self):
        from wheel_floor_lock import heights
        return heights(self)
    def manual_wheel_camber(self,*_):
        self.queue_wheel_refresh()
    def manual_wheel_height(self,*_):
        self.queue_wheel_refresh()
    def match_floor(self):
        self._legacy_floor_signature=None;self._floor_contact_cache=None;self.refresh()
    def floor_view(self):
        # Driver-side view; camera is horizontal and exactly above the donor floor
        # by 10 cm. The target height is fixed, not changed by imported vehicle fit.
        floor=float(np.median(self.donor_floor))
        self.view.yaw=-90;self.view.pitch=0
        self.view.target=np.array([0.,(floor+.10-self.center[1])*self.factor,0.])
        self.view.distance=6.;self.view.free_look=False;self.view.update()
    def get_values(self,controls):
        return np.array([c.value() for c in controls])
    def selected_controls(self):
        return [self.offset,self.steer,self.donor_steer][self.move_target.currentIndex()]
    def drag_vector(self,delta):
        if not self.ready:return
        delta=np.asarray(delta)
        if self.move_target.currentIndex()==1:
            delta=delta/self.scale.value();self._source_marker_edited=True
        self.ready=False
        for ctrl,d in zip(self.selected_controls(),delta):ctrl.setValue(ctrl.value()+float(d))
        self.ready=True;self.refresh()
    def drag_move(self,axis,delta):
        if not self.ready:return
        if self.move_target.currentIndex()==1:delta/=self.scale.value()
        c=self.selected_controls()[axis];c.setValue(c.value()+delta)
    def nudge(self,axis,sign):
        self.drag_move(axis,sign*[.001,.005,.010,.025,.050,.100][self.step.currentIndex()])
    def reset_target(self):
        values=[np.zeros(3),self.source_anchor,self.donor_grip if self.donor_grip is not None else self.donor_anchors["steeringwheel"]][self.move_target.currentIndex()]
        self.ready=False
        for c,v in zip(self.selected_controls(),values):c.setValue(float(v))
        self.ready=True;self.refresh()
    def flip_orientation(self):
        if not self.ready:return
        self.ready=False
        rotation=np.array([-1.,1.,-1.]);self.import_yaw=(self.import_yaw+180)%360
        self.source_parts=[(m,mat,(v*rotation).astype("f"),(n*rotation).astype("f"),ix) for m,mat,v,n,ix in self.source_parts]
        lo,hi=self.source_bounds;self.source_bounds=[np.minimum(lo*rotation,hi*rotation),np.maximum(lo*rotation,hi*rotation)]
        self.source_anchor=self.source_anchor*rotation
        if self.measured_source_anchor is not None:self.measured_source_anchor=self.measured_source_anchor*rotation
        steer=self.get_values(self.steer)*rotation
        for ctrl,val in zip(self.steer,steer):ctrl.setValue(float(val))
        if self.source_wheels is not None:
            order=[0,1,2,3] if self.wheel_labels_physical else [3,2,1,0];self.source_wheels=(self.source_wheels*rotation)[order];self.source_floor=self.source_floor[order]
            if not self.wheel_labels_physical:
                owners=np.array([3,2,1,0],dtype=np.int8)
                self.wheel_face_masks=[np.where(mask>=0,owners[np.maximum(mask,0)],-1) for mask in self.wheel_face_masks]
        for c in self.offset:c.setValue(0)
        self.keep_floor.setChecked(True);self.front_height.setValue(0);self.rear_height.setValue(0)
        self.orientation_status.setText(f"Facing: {self.import_yaw}° from original")
        self.ready=True;self.refresh()
        self.fit_align_instruction.setText("Orientation changed. Auto-align the four wheels and check the floor." if self.exterior_only else "Orientation changed. Auto-align the pink and cyan steering-wheel rims, then check the grip alignment.")
        if not self.paint_mode:
            self.select_fit_island_tab(0);self._guide_fit_stage(1,"Car flipped. Use the highlighted alignment button, then check the wheel fit.")
    def donor_alignment_anchor(self):
        if self.exterior_only:
            from donor_fit import exterior_anchor
            return exterior_anchor([self.donor_anchors[k] for k in ("wheel_lf","wheel_rf","wheel_lr","wheel_rr")],self.donor_floor)
        return self.donor_grip if self.donor_grip is not None else self.donor_anchors["steeringwheel"]
    def confirm_steering(self):
        if self.exterior_only:return
        self.source_confirmed=True;self.source_anchor=self.get_values(self.steer);self.note="Imported steering reference manually confirmed.";self.auto.setEnabled(True);self.refresh()
    def _mark_source_marker_edited(self,*_):
        if self.ready:self._source_marker_edited=True
    def align(self):
        if not self.source_confirmed:return
        self.ready=False
        # Old saved fits can predate automatic unit normalization. A detected
        # marker then no longer matches its actual source rim. Refresh only
        # the detected marker on explicit Auto-align, not on project open and
        # never override a manually positioned/confirmed steering marker.
        anchor=self.measured_source_anchor
        if not self.exterior_only and anchor is not None and not self._source_marker_edited and str(self.note).lower().startswith("detected"):
            for c,v in zip(self.steer,anchor):c.setValue(float(v))
            self.source_anchor=self.get_values(self.steer)
        p=self.get_values(self.donor_steer)-self.get_values(self.steer)*self.scale.value()
        for c,v in zip(self.offset,p):c.setValue(float(v))
        self.ready=True;self.refresh()
    def wheel_longitudinal_offsets(self):
        # Infer physical front from actual measured wheel groups in the current
        # orientation, not a hard-coded sign in the GLB coordinate convention.
        if self.source_wheels is None:return np.zeros(4)
        dz=float(np.mean(self.source_wheels[:2,2])-np.mean(self.source_wheels[2:,2]))
        direction=float(np.sign(dz))
        return direction*np.array([self.front_longitudinal.value()]*2+[self.rear_longitudinal.value()]*2)/1000.
    def set_wheel_scope(self,index):
        if index in self.wheel_scope_buttons:self.wheel_scope_buttons[index].setChecked(True)
        self.wheel_scope_help.setText(("Front and rear separately.","Front pair selected.","Rear pair selected.","Adjust all four wheels together.")[index])
        for axle,caption,box,label,ctrl in self.wheel_edit_rows:
            box.setVisible(caption!="up / down" and (index==0 or (axle=="Front" and index in (1,3)) or (axle=="Rear" and index==2)))
            scope="All wheels" if index==3 else axle+" wheels"
            label.setText(scope+" - "+caption)
            # The row title clearly identifies the target, including all-wheel mode.
            for button in box.findChildren(QPushButton):
                button.setAccessibleName(scope+" "+button.text());button.setToolTip(scope+": "+button.text())
    def reset_axle_longitudinal(self):
        for ctrl in (self.front_longitudinal,self.rear_longitudinal):
            ctrl.blockSignals(True);ctrl.setValue(0);ctrl.blockSignals(False)
        self.refresh()
    def reset_fit(self):
        self.ready=False
        for c,v in zip(self.steer,self.source_anchor):c.setValue(float(v))
        for c in self.offset:c.setValue(0)
        for c,v in zip(self.donor_steer,self.donor_alignment_anchor()):c.setValue(float(v))
        self.scale.setValue(1);self.keep_floor.setChecked(True);self.front_size.setValue(100);self.rear_size.setValue(100);self.front_camber.setValue(0);self.rear_camber.setValue(0);self.front_width.setValue(100);self.rear_width.setValue(100);self.front_track.setValue(0);self.rear_track.setValue(0);self.front_longitudinal.setValue(0);self.rear_longitudinal.setValue(0);self.front_height.setValue(0);self.rear_height.setValue(0);self.ready=True;self.refresh()
    def center_fit_camera(self):
        pts=[p[2] for p in self.view.parts if len(p[-1])]
        if not pts:return
        lo=np.min([v.min(0) for v in pts],axis=0);hi=np.max([v.max(0) for v in pts],axis=0)
        self.view.reset();self.view.target=(lo+hi)*.5
        self.view.distance=max(4.7,float(np.linalg.norm(hi-lo))*1.5)
        self.view.pitch=12.;self.view.yaw=-38.;self.view.free_look=False;self.view.pan=(0.,0.);self.view.update()
    def _steering_alignment_key(self):
        entry=self.donor.currentData()
        return (entry.get("id") if entry else None,self.import_yaw,self.scale.value(),tuple(self.get_values(self.offset)),tuple(self.wheel_scales()),self.front_width.value(),self.rear_width.value(),self.front_height.value(),self.rear_height.value(),self.front_track.value(),self.rear_track.value(),tuple(self.wheel_longitudinal_offsets()),self.front_camber.value(),self.rear_camber.value())
    def _ack_steering_alignment(self,on):
        if not hasattr(self,"steering_complete_ack"):return
        self._steering_alignment_approval=self._steering_alignment_key() if on and self.ready and self.source_confirmed and self.source_wheels is not None else None
        self._sync_steering_alignment_gate()
    def _sync_steering_alignment_gate(self):
        if not hasattr(self,"steering_complete_ack"):return
        valid=bool(self.ready and self.source_confirmed and self.source_wheels is not None)
        approval=getattr(self,"_steering_alignment_approval",None)
        from addon_commit import STEERING_REPLACEMENT_ENABLED
        approved=bool(STEERING_REPLACEMENT_ENABLED and valid and approval==self._steering_alignment_key())
        for checkbox in (self.steering_fit_ack,self.steering_complete_ack):
            checkbox.blockSignals(True);checkbox.setChecked(approved);checkbox.setEnabled(valid and STEERING_REPLACEMENT_ENABLED);checkbox.blockSignals(False)
        self.steering_addon_button.setEnabled(approved);self.steering_complete_button.setEnabled(approved)
    def queue_wheel_refresh(self,*_):
        # Spin controls can emit dozens of changes in one drag or keyboard burst.
        # Preserve final values, coalesce the expensive full-scene rebuild.
        if not self.ready:return
        self._sync_steering_alignment_gate()
        self._wheel_refresh_timer.start()
    def refresh(self,*_):
        if hasattr(self,"_wheel_refresh_timer"):self._wheel_refresh_timer.stop()
        if not self.ready:return
        self._sync_steering_alignment_gate()
        if self.paint_mode:return self.refresh_paint()
        offset=self.get_values(self.offset);scale=self.scale.value();source_anchor=self.get_values(self.steer)*scale+offset
        donor_anchor=self.get_values(self.donor_steer)
        colors=[(.73,.73,.78,self.custom_opacity.value()/100),(.15,.80,1.,self.opacity.value()/100),(1.,.10,.65,1.),(.08,.95,1.,1.),self.sidewall_rgb(),(self.tyre_text_color.redF(),self.tyre_text_color.greenF(),self.tyre_text_color.blueF(),1.)]
        if self.paint_colour is not None:
            colors.append((self.paint_colour.redF(),self.paint_colour.greenF(),self.paint_colour.blueF(),self.custom_opacity.value()/100))
        mats=[{"alphaMode":"BLEND","pbrMetallicRoughness":{"baseColorFactor":list(c)}} for c in colors]
        doc={"materials":mats};parts=Parts()
        base_floor=self.base_tyre_floor()
        heights=self.wheel_height_offsets()
        wheel_scales=self.wheel_scales()
        widths=np.array([self.front_width.value(),self.front_width.value(),self.rear_width.value(),self.rear_width.value()])/100
        track_offsets=np.array([-self.front_track.value(),self.front_track.value(),-self.rear_track.value(),self.rear_track.value()])/1000
        longitudinal=self.wheel_longitudinal_offsets()
        if self.source_wheels is not None:
            visual=self.source_wheels[:,0]*scale+track_offsets
            visual_z=self.source_wheels[:,2]*scale+longitudinal
            wheelbase=abs(float(visual_z[:2].mean()-visual_z[2:].mean()))
            self.track_note.setText(f"Visual track: {abs(visual[1]-visual[0])*1000:.0f} mm front / {abs(visual[3]-visual[2])*1000:.0f} mm rear\nVisual wheelbase: {wheelbase*1000:.0f} mm")
        from addon_commit import preview_fit_data,append_preview
        from wheel_camber import tilt
        hide,addon_records,addon_assets,replaced_tires=preview_fit_data(self);hide=hide_deleted_in_fit(self,hide)
        for (mesh,mat,v,n,ix),mask,owners,wall,concealed in zip(self.source_parts,self.source_masks,self.wheel_face_masks,self.sidewall_masks,hide):
            verts=((v*scale+offset-self.center)*self.factor).astype("f");f=ix.reshape(-1,3)
            body=(~mask)&(owners<0)&~concealed
            if body.any():parts.append((mesh,6 if self.paint_colour is not None and mat in self.paint_slots else 0,verts,n,f[body].ravel()))
            if (mask&~concealed).any():parts.append((mesh,2,verts,n,f[mask&~concealed].ravel()))
            for corner in range(4):
                wh=(owners==corner)&~concealed
                if wh.any():
                    hub=(self.source_wheels[corner]*scale+offset-self.center)*self.factor
                    factor=np.array([wheel_scales[corner]*widths[corner],wheel_scales[corner],wheel_scales[corner]],dtype="f")
                    moved=(hub+(verts-hub)*factor).astype("f")
                    normal=(n/factor).astype("f")
                    length=np.linalg.norm(normal,axis=1,keepdims=True);normal/=np.maximum(length,1e-10)
                    moved,normal=tilt(self,corner,moved,normal,hub)
                    moved[:,1]+=heights[corner]*self.factor
                    moved[:,0]+=track_offsets[corner]*self.factor;moved[:,2]+=longitudinal[corner]*self.factor
                    colour=wh&wall if self.sidewall_colour.currentText()!="Original" else np.zeros_like(wh)
                    plain=wh&~colour
                    if plain.any():parts.append((mesh,0,moved,normal,f[plain].ravel()))
                    if colour.any():parts.append((mesh,4,moved,normal,f[colour].ravel()))
        append_preview(self,parts,addon_records,addon_assets,offset,scale,widths,heights,track_offsets,longitudinal,wheel_scales)
        for corner,v,n,ix,coverage in self.letter_meshes():
            if corner in replaced_tires:continue
            hub=(self.source_wheels[corner]*scale+offset-self.center)*self.factor
            verts=((v*scale+offset-self.center)*self.factor).astype("f")
            factor=np.array([wheel_scales[corner]*widths[corner],wheel_scales[corner],wheel_scales[corner]],dtype="f")
            moved=(hub+(verts-hub)*factor).astype("f");moved,n=tilt(self,corner,moved,n,hub);moved[:,1]+=heights[corner]*self.factor;moved[:,0]+=track_offsets[corner]*self.factor;moved[:,2]+=longitudinal[corner]*self.factor
            parts.append((90000+corner,5,moved,n,ix))
        if base_floor is not None:
            delta_floor=base_floor+heights-float(np.median(self.donor_floor))
            self.height_note.setText(("Saved stance preserved until you adjust the fit.\n" if self._legacy_floor_signature is not None else "Automatic tyre-floor lock.\n")+"Front: "+"/".join(f"{v*1000:+.0f}" for v in delta_floor[:2])+" mm | Rear: "+"/".join(f"{v*1000:+.0f}" for v in delta_floor[2:])+" mm\nVisual only; donor physics unchanged.")

        if self.show_donor.isChecked():
            display_parts=self.ghost["parts"] if self.ghost is not None else self.donor_parts
            display_masks=self.ghost["masks"] if self.ghost is not None else self.donor_masks
            for (mesh,mat,v,n,ix),mask in zip(display_parts,display_masks):
                verts=((v-self.center)*self.factor).astype("f");f=ix.reshape(-1,3)
                if (~mask).any():parts.append((mesh+100000,1,verts,n,f[~mask].ravel()))
                if mask.any():parts.append((mesh+100000,1 if self.ghost is not None else 3,verts,n,f[mask].ravel()))
        self.view.set_source(self.source,doc,b"")
        self.view.parts=parts;self.view.rows=[{"linear":c,"roughness":.62} for c in colors];self.view.lines=[];self.view.focus=None
        self.view.donor_grid_y=(float(np.median(self.donor_floor))-self.center[1])*self.factor
        def mark(p,c,size):
            p=(np.asarray(p)-self.center)*self.factor
            for axis in np.eye(3):self.view.lines.append((c,p-axis*size,p+axis*size))
            # ring around steering joint, clearly visible through both cars
            for i in range(24):
                a=i*np.pi/12;b=(i+1)*np.pi/12
                self.view.lines.append((c,p+size*np.array([np.cos(a),np.sin(a),0]),p+size*np.array([np.cos(b),np.sin(b),0])))
        self.occupants_note.setVisible(self.show_occupants.isChecked())
        if self.ghost is None and (self.show_anchors.isChecked() or self.show_occupants.isChecked()):
            # Use measured stock seat anchors even when the import has no interior.
            # Front occupants only in exterior mode; never fabricate absent seats.
            from occupant_guides import guide_lines,GREEN
            anchors={k:v for k,v in self.donor_anchors.items() if not self.exterior_only or not k.startswith("seat_") or k in ("seat_dside_f","seat_pside_f")}
            guides,hand_points=guide_lines(anchors,self.donor_parts,self.donor_masks,self.donor_grip,self.donor_width,self.donor_floor)
            self.occupant_hands=hand_points
            count=sum(k.startswith("seat_") for k in anchors)
            self.occupants_note.setText("Amber figures show the donor seating positions." if count else "No verified donor seat positions available.")
            for colour,a,b in guides:
                if colour==GREEN and not self.show_anchors.isChecked():continue
                if colour!=GREEN and not self.show_occupants.isChecked():continue
                self.view.lines.append((colour,(a-self.center)*self.factor,(b-self.center)*self.factor))
        self.ref_status.setText("Four-wheel exterior alignment. Steering confirmation is not required." if self.exterior_only else ("Pink: steering rim located." if self.source_confirmed else "Pink: not detected. Move the pink ring to the centre of the imported steering-wheel grip (the middle of the visible rim, not its stalk or dashboard), then confirm."))
        self.confirm_ref.setVisible(not self.exterior_only and (not self.source_confirmed or self.move_target.currentIndex()==1))
        self.auto.setEnabled(self.source_confirmed);self.align_primary_button.setEnabled(self.ready);self.export_fitted.setEnabled(self.source_confirmed);self.paint_next.setEnabled(self.source_confirmed)
        self.view.reference_points=[] if self.exterior_only else [(1,(source_anchor-self.center)*self.factor)]
        if self.ghost is None and not self.exterior_only:
            self.view.reference_points.append((2,(donor_anchor-self.center)*self.factor))
            self.view.lines.append(((1.,1.,1.),(donor_anchor-self.center)*self.factor,(source_anchor-self.center)*self.factor))
        # The gizmo is a world-space translate tool, never a rotation control.
        target=[(self.source_bounds[0]+self.source_bounds[1])/2*scale+offset,source_anchor,donor_anchor][self.move_target.currentIndex()]
        center=(target-self.center)*self.factor
        self.view.gizmo=(center,self.view.gizmo_length(center));self.view.gizmo_factor=self.factor
        delta=np.linalg.norm(donor_anchor-source_anchor)
        self.info.setText("HOVER PREVIEW ONLY — click the vehicle to select. Current fit is unchanged.\n" if self.ghost is not None else f"Steering residual: {f'{delta*1000:.1f} mm' if self.source_confirmed else 'not confirmed'}\n{self.orientation_note}\nCyan: donor wheel geometry (skin weights).\nPink: detected source wheel geometry.\nRim widths: donor {self.donor_width*1000:.0f} mm / imported {self.source_width*scale*1000:.0f} mm.\nAlignment is translation only.\n{self.note}\nGreen = donor wheel hubs (wheel-face rings). Amber = seated fit guides; driver hands at measured rim grips, body pose estimated.\nDrag arrows or use direction buttons. Exact coordinates are optional. Reference edits do not move the stock geometry.")
        if self.exterior_only and self.ghost is None:self.info.setText(f"Exterior-only alignment | four measured wheel groups\nWheel/floor reference residual: {delta*1000:.1f} mm\nAmber figures are estimated poses at real donor seats. No steering or seat-fit guarantee. Check all tyres and arches before confirming.")
        self.view.update()
    def export_fitted_mesh(self):
        try:
            from fit_export import prepare
            self.info.setText("Baking the verified fit into a standalone GLB...");QApplication.processEvents()
            out=DATA/"exports"/f"fitted-{self.source.stem}-{time.time_ns()}"
            target,manifest=prepare(self,out)
            self.info.setText(f"Fitted GLB saved: {target}\n{manifest['export_triangles']:,} verified triangles. Native mod packaging is separate.")
            sav_message(self,"Fitted model saved",f"Saved fitted model to:\n{target}\n\nOriginal model and game unchanged.",kind="information")
        except Exception as ex:sav_message(self,"Fitted export",str(ex),kind="warning")
    def fit_record(self):
        row={"source":str(self.source),"donor":self.donor.currentData(),"source_steering":self.get_values(self.steer).tolist(),"donor_steering":self.get_values(self.donor_steer).tolist(),"donor_pivot":list(self.donor_anchors["steeringwheel"]),"offset":self.get_values(self.offset).tolist(),"scale":self.scale.value(),"source_anchor_note":self.note,"imported_yaw_degrees":self.import_yaw,"wheel_height_preview_mm":{"front":self.front_height.value(),"rear":self.rear_height.value()},"wheel_size_percent":{"front":self.front_size.value(),"rear":self.rear_size.value()},"keep_tyre_floor":self.keep_floor.isChecked(),"donor_floor_exact":getattr(self,"donor_floor_exact",True),"wheel_outward_per_side_mm":{"front":self.front_track.value(),"rear":self.rear_track.value()},"wheel_width_percent":{"front":self.front_width.value(),"rear":self.rear_width.value()},"wheel_longitudinal_mm":{"front":self.front_longitudinal.value(),"rear":self.rear_longitudinal.value()},"sidewall_colour":self.sidewall_colour.currentText(),"sidewall_rgba":self.sidewall_rgb(),"tyre_lettering":{"text":self.tyre_text.text(),"font":self.tyre_font.currentFont().family(),"size_percent":self.tyre_text_size.value(),"repeat_count":self.tyre_text_repeat.value(),"colour":self.tyre_text_color.name()},"units":"metres"}
        row["floor_lock_mode"]="legacy-preserved" if self._legacy_floor_signature is not None else "automatic"
        row["wheel_height_offsets_mm"]=(self.wheel_height_offsets()*1000).tolist()
        row["steering_reverse"]=self.steering_reverse.isChecked()
        row["rim_finish"]=self.rim_finish
        row["wheel_camber_degrees"]={"front":self.front_camber.value(),"rear":self.rear_camber.value()}
        row["alignment_mode"]="exterior" if self.exterior_only else "full";row["steering_confirmed"]=bool(self.source_confirmed and not self.exterior_only);row["exterior_confirmed"]=bool(self.source_confirmed and self.exterior_only);row["paint"]=self.paint_record()
        return row
    def save_fit(self,checked=False,*,status="user-saved"):
        if not self.ready:return
        row=self.fit_record();row["status"]=status
        save_review(self.source,{"source":str(self.source),"fit":row})
        self.info.setText(self.info.text()+"\nSaved donor fit and part review together for this car.")
    def restore_saved_fit(self):
        row=load_review(self.source).get("fit")
        if not row or row.get("alignment_mode","full")!=("exterior" if self.exterior_only else "full"):return
        idx=next((i for i in range(self.donor.count()) if self.donor.itemData(i)["id"]==row["donor"]["id"]),None)
        if idx is None:return
        if idx!=self.donor.currentIndex():self.donor.setCurrentIndex(idx)
        if self.import_yaw!=row["imported_yaw_degrees"]:self.flip_orientation()
        self.ready=False
        try:
            for key,controls in (("source_steering",self.steer),("donor_steering",self.donor_steer),("offset",self.offset)):
                for c,v in zip(controls,row[key]):c.setValue(float(v))
            self.source_confirmed=bool(row.get("exterior_confirmed" if self.exterior_only else "steering_confirmed",False))
            self.source_anchor=self.get_values(self.steer)
            self.note=row.get("source_anchor_note",self.note)
            self.scale.setValue(row["scale"])
            for key,controls in (("wheel_height_preview_mm",(self.front_height,self.rear_height)),("wheel_size_percent",(self.front_size,self.rear_size)),("wheel_outward_per_side_mm",(self.front_track,self.rear_track)),("wheel_width_percent",(self.front_width,self.rear_width))):
                for c,axle in zip(controls,("front","rear")):c.setValue(row[key][axle])
            longitudinal=row.get("wheel_longitudinal_mm",{})
            self.front_longitudinal.setValue(longitudinal.get("front",0));self.rear_longitudinal.setValue(longitudinal.get("rear",0))
            camber=row.get("wheel_camber_degrees",{});self.front_camber.setValue(camber.get("front",0));self.rear_camber.setValue(camber.get("rear",0))
            self.keep_floor.setChecked(True)
            self.sidewall_custom=QColor.fromRgbF(*row["sidewall_rgba"])
            self.sidewall_colour.blockSignals(True);self.sidewall_colour.setCurrentText(row["sidewall_colour"]);self.sidewall_colour.blockSignals(False);self.sync_tyre_style()
            self.steering_reverse.setChecked(bool(row.get("steering_reverse",False)))
            self.change_rim_finish(row.get("rim_finish","Original"))
            paint=row.get("paint")
            if paint is not None:self._restore_paint_record(paint)
            from tyre_lettering import repeat_count
            lettering=row["tyre_lettering"];self.tyre_text.setText(lettering["text"]);self.tyre_font.setCurrentFont(QFont(lettering["font"]));self.tyre_text_size.setValue(lettering["size_percent"]);self.tyre_text_color=QColor(lettering["colour"])
            self.tyre_text_repeat.setValue(repeat_count(lettering.get("repeat_count")))
        finally:self.ready=True
        from wheel_floor_lock import signature
        self._legacy_floor_signature=signature(self) if row.get("floor_lock_mode")!="automatic" else None
        self.refresh()
        self.info.setText(self.info.text()+"\nRestored saved fit: "+row.get("status","saved"))

class TitleDrag(QWidget):
    """Native system move with a small cross-platform fallback."""
    def __init__(self,window):
        super().__init__();self.window_ref=window;self.drag_origin=None
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred)
    def mousePressEvent(self,event):
        if event.button()!=Qt.LeftButton:return super().mousePressEvent(event)
        w=self.window_ref;handle=w.windowHandle()
        self.drag_origin=None
        if handle is not None and handle.startSystemMove():event.accept();return
        if not w.isMaximized():self.drag_origin=event.globalPosition().toPoint()-w.frameGeometry().topLeft()
        event.accept()
    def mouseMoveEvent(self,event):
        if self.drag_origin is not None and event.buttons()&Qt.LeftButton:
            self.window_ref.move(event.globalPosition().toPoint()-self.drag_origin);event.accept();return
        super().mouseMoveEvent(event)
    def mouseReleaseEvent(self,event):
        self.drag_origin=None;super().mouseReleaseEvent(event)
    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.LeftButton:
            self.drag_origin=None;self.window_ref.toggle_caption_maximized();event.accept();return
        super().mouseDoubleClickEvent(event)

def _caption_edge_hit(x,y,left,top,right,bottom,edge):
    """Win32 HT* values, calculated in physical desktop pixels for mixed DPI."""
    l=x<left+edge;r=x>=right-edge;t=y<top+edge;b=y>=bottom-edge
    if t:return 13 if l else 14 if r else 12
    if b:return 16 if l else 17 if r else 15
    return 10 if l else 11 if r else 0

class Studio(QMainWindow,GeometryEditsMixin):
    def showEvent(self,event):
        super().showEvent(event);apply_rounded_window(self)
    def toggle_caption_maximized(self):
        if self.isMaximized():self.showNormal()
        else:self.showMaximized()
    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type()==QEvent.WindowStateChange and hasattr(self,"caption_max"):
            # Windows may restore an invisible rounded frame during a state change.
            apply_rounded_window(self);QTimer.singleShot(0,lambda:apply_rounded_window(self))
            self.caption_max.setText("❐" if self.isMaximized() else "□")
            self.caption_max.setToolTip("Restore window" if self.isMaximized() else "Maximize window")
            self.caption_max.setAccessibleName(self.caption_max.toolTip())
    def nativeEvent(self,event_type,message):
        # Frameless HWND edge hit-testing preserves native resize cursors,
        # snapping/drag and per-monitor physical DPI; no system theme changes.
        if sys.platform=="win32":
            try:
                import ctypes
                from ctypes import wintypes
                msg=wintypes.MSG.from_address(int(message))
                if msg.message==0x0024: # WM_GETMINMAXINFO: full available monitor work area, no border gap.
                    class MinMaxInfo(ctypes.Structure):
                        _fields_=[(n,wintypes.POINT) for n in ("reserved","max_size","max_position","min_track","max_track")]
                    class MonitorInfo(ctypes.Structure):
                        _fields_=[("size",wintypes.DWORD),("monitor",wintypes.RECT),("work",wintypes.RECT),("flags",wintypes.DWORD)]
                    user=ctypes.windll.user32
                    user.MonitorFromWindow.argtypes=(wintypes.HWND,wintypes.DWORD);user.MonitorFromWindow.restype=wintypes.HMONITOR
                    user.GetMonitorInfoW.argtypes=(wintypes.HMONITOR,ctypes.POINTER(MonitorInfo));user.GetMonitorInfoW.restype=wintypes.BOOL
                    monitor=user.MonitorFromWindow(wintypes.HWND(int(self.winId())),2)
                    mi=MonitorInfo();mi.size=ctypes.sizeof(mi)
                    if monitor and user.GetMonitorInfoW(monitor,ctypes.byref(mi)):
                        mm=MinMaxInfo.from_address(int(msg.lParam))
                        mm.max_position.x=mi.work.left-mi.monitor.left;mm.max_position.y=mi.work.top-mi.monitor.top
                        mm.max_size.x=mi.work.right-mi.work.left;mm.max_size.y=mi.work.bottom-mi.work.top
                        return True,0
            except Exception:pass
        if sys.platform=="win32" and not self.isMaximized() and not self.isMinimized():
            try:
                import ctypes
                from ctypes import wintypes
                msg=wintypes.MSG.from_address(int(message))
                if msg.message==0x84: # WM_NCHITTEST
                    rect=wintypes.RECT();user=ctypes.windll.user32;hwnd=wintypes.HWND(int(self.winId()))
                    if user.GetWindowRect(hwnd,ctypes.byref(rect)):
                        dpi=user.GetDpiForWindow(hwnd) if hasattr(user,"GetDpiForWindow") else 96
                        x=ctypes.c_short(msg.lParam&0xffff).value;y=ctypes.c_short((msg.lParam>>16)&0xffff).value
                        hit=_caption_edge_hit(x,y,rect.left,rect.top,rect.right,rect.bottom,max(5,round(7*dpi/96)))
                        if hit:return True,hit
            except Exception:pass
        return super().nativeEvent(event_type,message)
    def __init__(self):
        super().__init__();self.setWindowFlags(Qt.Window|Qt.FramelessWindowHint|Qt.WindowSystemMenuHint|Qt.WindowMinMaxButtonsHint|Qt.WindowCloseButtonHint)
        self.setWindowTitle("SAV Imports | Vehicle Studio");self.resize(1430,850);self.setStyleSheet(STYLE)
        self.control_mode="easy";self.alignment_mode="full";self._building_easy=False;self.garage_mode=read_garage_preference();self._pending_import=None
        if BRAND_ICON.is_file():self.setWindowIcon(QIcon(str(BRAND_ICON)))
        self.candidates={};self.decisions={};self.motions={};self.island_mode=False;self.smart_mode=False;self.glass_children=[];self.source=None;self.all_parts=None;self.labels=[];self.bones=[];self.document=None;self.blob=None;self.output=None;self.tiers={}
        root=QWidget();self.setCentralWidget(root);main=QVBoxLayout(root);main.setContentsMargins(12,8,12,8)
        chrome=QFrame();chrome.setObjectName("appChrome");main.addWidget(chrome);header=QHBoxLayout(chrome);header.setContentsMargins(5,3,4,3);header.setSpacing(6)
        self.title_drag=TitleDrag(self);self.title_drag.setMinimumWidth(175);self.title_drag.setMinimumHeight(38);self.title_drag.setToolTip("Drag to move the window; double-click to maximize or restore");draglayout=QHBoxLayout(self.title_drag);draglayout.setContentsMargins(0,0,12,0);draglayout.setSpacing(7);header.addWidget(self.title_drag,1)
        if BRAND_MARK.is_file():
            self.brand_mark=QLabel();pm=QPixmap(str(BRAND_MARK))
            if not pm.isNull():
                self.brand_mark.setPixmap(pm.scaled(34,34,Qt.KeepAspectRatio,Qt.SmoothTransformation));self.brand_mark.setAccessibleName("SAV Imports Apex Ribbon logo");self.brand_mark.setAttribute(Qt.WA_TransparentForMouseEvents);draglayout.addWidget(self.brand_mark)
        heading=QLabel("SAV IMPORTS");heading.setObjectName("appTitle");heading.setAttribute(Qt.WA_TransparentForMouseEvents);draglayout.addWidget(heading);draglayout.addStretch(1)
        self.control_modes=QButtonGroup(self);self.control_modes.setExclusive(True)
        self.easy_mode_button=QPushButton("Easy Mode");self.complete_mode_button=QPushButton("Complete Control")
        for mode,button in (("easy",self.easy_mode_button),("complete",self.complete_mode_button)):
            button.setObjectName("modeToggle");button.setCheckable(True);button.setAccessibleName(button.text());self.control_modes.addButton(button)
            button.clicked.connect(lambda _,m=mode:self.set_control_mode(m));header.addWidget(button)
        self.easy_mode_button.setToolTip("Guided import, review, fitting, paint and install with simplified controls.")
        self.complete_mode_button.setToolTip("Show precision editing and export controls. Your current project stays intact.")
        self.easy_mode_button.setChecked(True)
        self.resources_button=QPushButton("Prepared donor resources");self.resources_button.setObjectName("stepButton");self.resources_button.clicked.connect(self.search_donor_cars);header.addWidget(self.resources_button)
        self.resource_tools_button=QPushButton("Resource settings");self.resource_tools_button.setObjectName("stepButton");self.resource_tools_button.clicked.connect(self.show_local_resources);header.addWidget(self.resource_tools_button);self.resource_tools_button.hide()
        self.donor_setup_stop=QPushButton("Stop donor search");self.donor_setup_stop.setObjectName("stepButton");self.donor_setup_stop.clicked.connect(self.stop_donor_setup);self.donor_setup_stop.hide();header.addWidget(self.donor_setup_stop)
        self.donor_setup_message=QLabel("");self.donor_setup_message.setObjectName("stepHint");self.donor_setup_message.setWordWrap(True);self.donor_setup_message.hide();main.addWidget(self.donor_setup_message)
        self.donor_progress_panel=QWidget();self.donor_progress_panel.setStyleSheet("QWidget{background:transparent;} QProgressBar{background:#292333;border:0;border-radius:4px;min-height:8px;max-height:8px;} QProgressBar::chunk{border-radius:4px;background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #793cdc,stop:1 #f16cc9);}")
        donor_progress_layout=QVBoxLayout(self.donor_progress_panel);donor_progress_layout.setContentsMargins(4,0,4,4);donor_progress_layout.setSpacing(4)
        self.donor_progress_all=QProgressBar();self.donor_progress_all.setTextVisible(False);self.donor_progress_all.setAccessibleName("Overall donor search progress");donor_progress_layout.addWidget(self.donor_progress_all)
        self.donor_progress_panel.hide();main.addWidget(self.donor_progress_panel)
        self.donor_setup_thread=None;self.donor_setup_cancel=None;self.donor_setup_queue=None;self.donor_setup_timer=QTimer(self);self.donor_setup_timer.setInterval(150);self.donor_setup_timer.timeout.connect(self.poll_donor_setup)
        QApplication.instance().aboutToQuit.connect(self.shutdown_donor_setup)
        self.save_project_button=QPushButton("Save project");self.save_project_button.setObjectName("stepButton");self.save_project_button.clicked.connect(self.save_project_file);header.addWidget(self.save_project_button)
        self.garage_mode_button=QPushButton("Garage: Choose");self.garage_mode_button.setObjectName("stepButton");self.garage_mode_button.clicked.connect(self.show_garage_mode_menu);self.garage_mode_button.setToolTip("Change the Paint garage detail level; independent of Easy / Complete Control.");header.addWidget(self.garage_mode_button)
        self.settings_hidden=QWidget(self);self.settings_hidden.hide()
        for widget in (self.easy_mode_button,self.complete_mode_button,self.resources_button,self.resource_tools_button,self.donor_setup_stop,self.save_project_button,self.garage_mode_button):
            header.removeWidget(widget);widget.setParent(self.settings_hidden)
        self.settings_button=QToolButton();self.settings_button.setText("⚙");self.settings_button.setAccessibleName("Settings");self.settings_button.setToolTip("Settings");self.settings_button.setFixedSize(38,34);self.settings_button.setObjectName("captionButton");self.settings_button.clicked.connect(self.show_settings_menu);header.addWidget(self.settings_button)
        header.addSpacing(8)
        for attr,text,name,action in (("caption_min","−","Minimize window",self.showMinimized),("caption_max","□","Maximize window",self.toggle_caption_maximized),("caption_close","×","Close window",self.close)):
            b=QToolButton();setattr(self,attr,b);b.setText(text);b.setAccessibleName(name);b.setToolTip(name);b.setFixedSize(38,34);b.setObjectName("captionClose" if attr=="caption_close" else "captionButton");b.clicked.connect(action);header.addWidget(b)
        self.caption_quit=QShortcut(QKeySequence("Alt+F4"),self);self.caption_quit.setContext(Qt.WindowShortcut);self.caption_quit.activated.connect(self.close)
        navigation=QHBoxLayout();main.addLayout(navigation);self.step_buttons=[]
        for step,text in enumerate(("1 Import","2 Review","3 Fit","4 Paint")):
            button=QPushButton(text);button.setObjectName("stepButton");button.clicked.connect(lambda _,j=step:self.navigate_step(j));button.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Fixed);button.setMinimumWidth(100);navigation.addWidget(button);self.step_buttons.append(button)
        navigation.addStretch(1)
        self.manage_cars=QPushButton("My Installed Vehicles");self.manage_cars.setObjectName("stepButton");self.manage_cars.clicked.connect(self.show_installed_cars);navigation.addWidget(self.manage_cars)
        self.step_note=QLabel("STEP 1 | Import a model to begin.");self.step_note.setWordWrap(True);self.step_note.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred);self.step_note.setAlignment(Qt.AlignRight|Qt.AlignVCenter);self.step_note.setObjectName("stepHint");navigation.insertWidget(navigation.count()-1,self.step_note)
        self.pages=QStackedWidget();self.pages.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Ignored);self.pages.setMinimumSize(0,0);main.addWidget(self.pages,1);self.fit_dialog=None;self.fitted_path=None;self.native_path=None;self.package_path=None
        self.import_page=QWidget();self.pages.addWidget(self.import_page)
        il=QVBoxLayout(self.import_page);il.setContentsMargins(0,0,0,0)
        self.import_layers=QStackedLayout();self.import_layers.setStackingMode(QStackedLayout.StackAll);il.addLayout(self.import_layers)
        self.import_canvas=QWidget();self.import_canvas_layout=QHBoxLayout(self.import_canvas);self.import_canvas_layout.setContentsMargins(8,4,8,8);self.import_canvas_layout.setSpacing(12)
        self.import_background_view=OrbitView();self.import_background_view.perspective=True;self.import_background_view.setMinimumSize(160,160)
        self.import_background_view.lines=self.import_empty_grid();self.import_background_view.reset()
        self.import_background=RoundedViewport(self.import_background_view);self.import_canvas_layout.addWidget(self.import_background,1)
        self.import_layers.addWidget(self.import_canvas)
        self.import_scroll=QScrollArea();self.import_scroll.setWidgetResizable(True);self.import_scroll.setFrameShape(QFrame.NoFrame);self.import_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.import_scroll.setStyleSheet("QScrollArea{background:transparent;border:0;} QWidget#importLanding{background:transparent;}")
        self.import_scroll.viewport().setStyleSheet("background:transparent;")
        self.import_layers.addWidget(self.import_scroll);self.import_layers.setCurrentWidget(self.import_scroll)
        landing=QWidget();landing.setObjectName("importLanding");self.import_scroll.setWidget(landing)
        ll=QVBoxLayout(landing);ll.setContentsMargins(22,18,22,18);ll.setSpacing(12);ll.setSizeConstraint(QLayout.SetMinimumSize)
        card=QFrame();self.import_card=card;card.setObjectName("importHero");card.setMaximumWidth(760);card.setMinimumWidth(450);card.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred)
        card.setStyleSheet("""QFrame#importHero{background:#181420;border:1px solid transparent;border-radius:16px;}
QLabel{background:transparent;} QLabel#heroEyebrow{color:#e2a4ee;font-size:12px;font-weight:700;}
QLabel#heroTitle{color:#fcf0ff;font-size:28px;font-weight:700;} QLabel#heroHelp{color:#e1d3e9;font-size:15px;}
QLabel#heroFormat{color:#bfb1cd;font-size:13px;} QFrame#landingSection{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 rgba(47,29,61,115),stop:0.72 rgba(31,23,42,45),stop:1 rgba(24,20,32,0));border:0;border-radius:12px;}
QPushButton#primary{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #a052d2,stop:1 #653098);color:#fff;border:1px solid #c487ed;font-size:15px;font-weight:700;padding:8px 13px;margin:0px;border-radius:9px;}
QPushButton#primary:hover{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #ad6add,stop:1 #6e329c);border-color:#da96ff;} QPushButton#primary:focus{border-color:#f0c4ff;} QPushButton#primary:pressed{background:#612789;}
QPushButton#secondary{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #3a284a,stop:1 #281e35);color:#ead8f5;border:1px solid transparent;border-radius:9px;font-weight:600;} QPushButton#secondary:hover{background:#48305d;} QPushButton#secondary:disabled{background:#211a2b;color:#887b93;}
QPushButton#primary:disabled{background:#30253b;color:#a69ab0;border-color:#493b58;}""")
        ll.addStretch(1);centered=QHBoxLayout();centered.setContentsMargins(0,0,0,0);centered.addStretch(1);centered.addWidget(card,2);centered.addStretch(1);ll.addLayout(centered);ll.addStretch(1)
        ic=QVBoxLayout(card);ic.setContentsMargins(24,20,24,20);ic.setSpacing(10);ic.setSizeConstraint(QLayout.SetMinimumSize)
        def heading(text,name="heroEyebrow"):
            label=QLabel(text);label.setObjectName(name);label.setAlignment(Qt.AlignCenter);label.setWordWrap(True);label.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred);return label
        ic.addWidget(heading("YOUR VEHICLE WORKSPACE"))
        ic.addWidget(heading("Let's build a car.", "heroTitle"))
        ic.addWidget(heading("Start from a GLB, compatible FBX or supported ZDR, or reopen a fitted vehicle. Review, fit, paint and install at your own pace.","heroHelp"))
        def section(title):
            frame=QFrame();frame.setObjectName("landingSection");frame.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred);vl=QVBoxLayout(frame);vl.setContentsMargins(15,12,15,12);vl.setSpacing(8);vl.setSizeConstraint(QLayout.SetMinimumSize);vl.addWidget(heading(title));ic.addWidget(frame);return vl
        self.garage_choice_panel=QWidget();self.garage_choice_panel.setObjectName("garageChoice")
        gcl=QVBoxLayout(self.garage_choice_panel);gcl.setContentsMargins(0,0,0,0);gcl.setSpacing(7);ic.addWidget(self.garage_choice_panel)
        gcl.addWidget(heading("Choose your Paint workshop"))
        choices=QHBoxLayout();choices.setSpacing(16);gcl.addLayout(choices)
        for key,(title,description) in GARAGE_MODES.items():
            subtitle="Lightweight" if key=="performance" else "Detailed"
            b=QPushButton();b.setObjectName("primary");b.setMinimumHeight(62);b.setMinimumWidth(160);b.setAccessibleName(title+" — "+subtitle);b.setToolTip(description);b.clicked.connect(lambda _,m=key:self.choose_garage_mode(m))
            card_text=QVBoxLayout(b);card_text.setContentsMargins(8,6,8,6);card_text.setSpacing(2);card_text.setAlignment(Qt.AlignCenter)
            title_label=QLabel(title);title_label.setAlignment(Qt.AlignCenter);title_label.setAttribute(Qt.WA_TransparentForMouseEvents);title_label.setStyleSheet("color:white;font-size:15px;font-weight:700;background:transparent;")
            sub_label=QLabel(subtitle);sub_label.setAlignment(Qt.AlignCenter);sub_label.setAttribute(Qt.WA_TransparentForMouseEvents);sub_label.setStyleSheet("color:#eedcf9;font-size:12px;font-weight:400;background:transparent;")
            card_text.addWidget(title_label);card_text.addWidget(sub_label);choices.addWidget(b,1)
        self.garage_mode_summary=heading("","heroFormat");ic.addWidget(self.garage_mode_summary)
        actions=section("START A VEHICLE")
        self.choose_model_button=QPushButton("Import a vehicle");self.choose_model_button.setToolTip("Import a GLB, compatible binary FBX, supported ZDR drawable, or saved project");self.choose_model_button.setObjectName("primary");self.choose_model_button.setFixedHeight(50);self.choose_model_button.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed);self.choose_model_button.clicked.connect(self.choose);actions.addWidget(self.choose_model_button)
        self.finished_cars_button=QPushButton("SAV Catalog");self.finished_cars_button.setToolTip("Built-in, downloaded vehicles and updates");self.finished_cars_button.setObjectName("secondary");self.finished_cars_button.setFixedHeight(44);self.finished_cars_button.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed);self.finished_cars_button.clicked.connect(self.show_finished_cars);actions.addWidget(self.finished_cars_button)
        self.ready_made_button=self.finished_cars_button;self.starter_gallery=None
        setup=section("VEHICLE SETUP")
        from portable_donor_cache import bundled_cache_path
        self.builtin_cache=bundled_cache_path();self.test_cache_path=self.builtin_cache
        self.import_donor_search=QPushButton("Load verified donor library" if self.builtin_cache else "Choose prepared donor folder");self.import_donor_search.setObjectName("secondary");self.import_donor_search.setFixedHeight(44);self.import_donor_search.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed);self.import_donor_search.clicked.connect(self.search_donor_cars);setup.addWidget(self.import_donor_search)
        self.test_cache_label=heading("Companion donor library  •  129 prepared donors" if self.builtin_cache else "","heroFormat");self.test_cache_label.setMinimumHeight(26);self.test_cache_label.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Minimum);self.test_cache_label.setStyleSheet("padding:2px 2px; margin:0px;");setup.addWidget(self.test_cache_label);self.test_cache_label.setVisible(bool(self.builtin_cache))
        disclosure=QToolButton();disclosure.setText("Other cache options");disclosure.setCheckable(True);disclosure.setToolButtonStyle(Qt.ToolButtonTextBesideIcon);disclosure.setArrowType(Qt.RightArrow);setup.addWidget(disclosure,0,Qt.AlignHCenter)
        advanced=QWidget();advanced_layout=QVBoxLayout(advanced);advanced_layout.setContentsMargins(0,4,0,0);advanced_layout.setSpacing(10)
        self.test_cache_button=QPushButton("Choose cache");self.test_cache_button.setObjectName("secondary");self.test_cache_button.setFixedHeight(42);self.test_cache_button.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed);self.test_cache_button.setToolTip("Manually locate a donor cache");self.test_cache_button.clicked.connect(self.choose_test_cache);advanced_layout.addWidget(self.test_cache_button)
        advanced_layout.addWidget(heading("Put the verified donor ZIP beside the EXE, or choose its ZIP or .cache here.","heroFormat"));setup.addWidget(advanced);advanced.hide()
        disclosure.toggled.connect(advanced.setVisible);disclosure.toggled.connect(lambda opened:disclosure.setArrowType(Qt.DownArrow if opened else Qt.RightArrow))
        ic.addWidget(heading("Original game and source files stay untouched.","heroFormat"))
        tagline=heading("Built for creators, designed to be improved.","heroFormat");tagline.setAlignment(Qt.AlignCenter);ic.addWidget(tagline)
        self.pages.currentChanged.connect(lambda _:self.resources_button.setVisible(self.pages.currentWidget() is not self.import_page))
        self.resources_button.hide()
        outer=QWidget();self.review_page=outer;self.pages.addWidget(outer);layout=QVBoxLayout(outer);layout.setContentsMargins(8,4,8,4)
        sub=QLabel("Vehicle preparation");sub.setObjectName("subtitle");self.review_header=sub;layout.addWidget(sub)
        review_actions=QHBoxLayout();layout.addLayout(review_actions);bar=QHBoxLayout();layout.addLayout(bar)
        self.import_btn=self.step_buttons[0]
        self.fit_btn=QPushButton("Next: fit donor");self.fit_btn.setObjectName("primary");self.fit_btn.clicked.connect(self.fit_donor);review_actions.addWidget(self.fit_btn)
        self.formats=QLabel("GLB vehicle / saved SAV project");self.formats.setWordWrap(True);self.formats.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred);review_actions.addWidget(self.formats,1);self.formats.hide();review_actions.addStretch()
        self.mode=QComboBox();self.mode.addItems(["Materials","Solid","Wireframe"]);self.mode.currentIndexChanged.connect(self.shade);bar.addWidget(self.mode)
        self.smart_btn=QPushButton("Detect & review");self.smart_btn.setCheckable(True);self.smart_btn.setObjectName("primary");self.smart_btn.clicked.connect(self.toggle_smart);review_actions.addWidget(self.smart_btn)
        self.door_count=QComboBox();self.door_count.addItems(["Auto","2 doors","4 doors"]);self.door_count.setToolTip("Rear door glass is eligible only with 4-door evidence or a manual 4-door choice.");self.door_count.currentTextChanged.connect(lambda _:self.toggle_smart(True) if self.smart_btn.isChecked() else None);review_actions.addWidget(self.door_count)
        self.islands_btn=QPushButton("Raw islands");self.islands_btn.setCheckable(True);self.islands_btn.clicked.connect(self.toggle_raw);bar.addWidget(self.islands_btn)
        self.lod=QComboBox();self.lod.addItem("Source");self.lod.currentTextChanged.connect(self.load_tier);bar.addWidget(self.lod)
        presets=QComboBox();presets.addItems(["View","Front","Rear","Left","Right","Top","Under"]);presets.currentTextChanged.connect(lambda name:self.view.preset(name) if name!="View" else None);self.review_presets=presets;bar.addWidget(presets)
        reset=QPushButton("Reset view");reset.clicked.connect(lambda:self.view.reset());self.review_reset=reset;bar.addWidget(reset)
        self.split=QSplitter();self.split.setHandleWidth(12);self.split.setChildrenCollapsible(True);layout.addWidget(self.split,1)
        self.review_legend=QLabel('<b>Movement colours:</b> <font color="#92db57">Wheels</font> · <font color="#ff5d94">Doors</font> · <font color="#809bff">Windows</font> · <font color="#ff9a4f">Bonnet</font> · <font color="#c19aff">Boot</font> · <font color="#d89c76">Steering</font> · Grey body / fixed · Light grey other')
        self.review_legend.setWordWrap(True);self.review_legend.setObjectName("stepHint");layout.addWidget(self.review_legend);self.review_legend.hide()
        left=QWidget();ll=QVBoxLayout(left);self.review_left_layout=ll;ll.setContentsMargins(0,0,0,0);ll.setSpacing(10);self.review_list_title=QLabel("Choose a part");self.review_list_title.setStyleSheet("font-size:16px;font-weight:700;color:#f4e9fb;");ll.addWidget(self.review_list_title)
        self.review_source_row=QHBoxLayout();self.review_source_row.setSpacing(8);ll.addLayout(self.review_source_row)
        self.review_drawer_open=False
        self.review_material_button=QPushButton("Source materials");self.review_material_button.setObjectName("stepButton");self.review_material_button.clicked.connect(self.review_source_materials);self.review_source_row.addWidget(self.review_material_button,1)
        self.review_advanced_button=QPushButton("Complete Control");self.review_advanced_button.setObjectName("stepButton");self.review_advanced_button.clicked.connect(lambda:self.set_control_mode("complete"));self.review_source_row.addWidget(self.review_advanced_button,1)
        self.review_category_box=QWidget();category_grid=QGridLayout(self.review_category_box);category_grid.setContentsMargins(0,0,0,0);category_grid.setSpacing(6);self.review_categories={};self.review_category_buttons={};self.review_category="Whole vehicle"
        for i,(category,label) in enumerate((("Whole vehicle","Whole vehicle"),("Doors","Doors"),("Wheels & tyres","Wheels & tyres"),("Windows & glass","Windows"),("Steering & interior","Interior"),("Other moving parts","Other moving"),("Body & other parts","Body"))):
            button=QPushButton(label);button.setCheckable(True);button.setAutoExclusive(True);button.setMinimumHeight(34);button.setObjectName("reviewCategory");button.setStyleSheet("QPushButton{background:#281e36;color:#e4d4f5;border:1px solid #634782;border-radius:9px;font-weight:600;padding:3px;} QPushButton:hover{background:#443057;} QPushButton:checked{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #a05ad7,stop:1 #633198);color:white;border:1px solid #cb8cf7;}");button.clicked.connect(lambda _,category=category:self.choose_review_category(category));category_grid.addWidget(button,i//2,i%2);self.review_category_buttons[category]=button
        self.review_category_buttons["Whole vehicle"].setChecked(True);ll.addWidget(self.review_category_box);self.review_category_box.hide()
        self.parts=QListWidget();self.parts.setStyleSheet("QListWidget{border:1px solid #493456;border-radius:12px;background:#191522;padding:5px;outline:0;} QListWidget::item{padding:9px 12px;margin:2px;border:1px solid transparent;border-radius:8px;color:#eee6f5;} QListWidget::item:hover{background:#3d294d;border-color:#6b4685;} QListWidget::item:selected{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #ae62de,stop:1 #5c2b89);color:white;font-weight:bold;border-color:#c38af2;} QListWidget::item:disabled{color:#d9a2fa;}");self.parts.currentItemChanged.connect(self.isolate);ll.addWidget(self.parts,1);self.make_geometry_delete_controls(ll,save_review)
        sub=QLabel("Click-select • Hold left to look • WASD fly • Space up • Shift down • Hold F for precision • Right-drag orbit • Middle pan • Wheel zoom.");sub.setWordWrap(True);self.review_camera_help=sub;ll.addWidget(sub);self.split.addWidget(left);self.left_panel=left;left.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.view=OrbitView();self.view.addon_axis_moved.connect(self.move_addon_axis);self.view.addon_angle_moved.connect(self.rotate_addon_axis);self.view.addon_axis_released.connect(self.finish_addon_axis);self.view.perspective=True;self.view.picked.connect(self.pick_part);self.view.subtract_pick.connect(lambda index:self.pick_part(index,True));self.view.quick_pick.connect(lambda index:self.pick_part(index,quick=True));self.view.cut_drawn.connect(self.cut_line_ready);self.view.cut_side.connect(self.choose_cut_side);self.view.cut_cancelled.connect(self.cancel_cut_ui);self.view.cut_points_changed.connect(self.cut_points_changed);self.view.lasso_ready.connect(self.choose_lasso_outline);self.view.seam_changed.connect(self.seams_changed);self.view.seam_region.connect(self.choose_seam_region);self.view.seam_delete_requested.connect(self.delete_seam_line);self.view.box_face_moved.connect(self.move_box_face);self.review_viewport=ShowroomStage(self.view);self.split.addWidget(self.review_viewport)
        self.review_display=ReviewDisplayCombo(self.review_viewport);self.review_display.addItems(["View parts (moving)","View materials","View all groups","Wireframe"]);self.review_display.setFixedWidth(205);self.review_display.move(24,23);self.review_display.setObjectName("reviewDisplay");self.review_display.setStyleSheet("QComboBox#reviewDisplay{background:#21192e;border:1px solid #735294;border-radius:8px;padding:5px 28px 5px 9px;min-height:24px;} QComboBox#reviewDisplay::drop-down{subcontrol-origin:padding;subcontrol-position:top right;width:26px;border:0;background:transparent;} QComboBox#reviewDisplay::down-arrow{image:none;width:0;height:0;}");self.review_display.currentIndexChanged.connect(self.set_review_display)
        self.review_display.setToolTip("Choose moving-part colours, actual source materials, all detected groups or wireframe.")
        self.review_camera_card=QFrame(self.review_viewport);self.review_camera_card.setObjectName("showroomCard");self.review_camera_card.setFixedWidth(205);self.review_camera_card.move(24,65)
        cam=QVBoxLayout(self.review_camera_card);cam.setContentsMargins(7,6,7,6);cam.setSpacing(4)
        self.review_presets.setMinimumHeight(25);cam.addWidget(self.review_presets)
        self.review_camera_buttons=QHBoxLayout();self.review_camera_buttons.setSpacing(4);cam.addLayout(self.review_camera_buttons)
        self.review_reset.setObjectName("stepButton");self.review_reset.setMinimumHeight(24);self.review_camera_buttons.addWidget(self.review_reset,1)
        self.review_eye=ViewEyeButton(self.review_viewport);self.review_eye.move(24,23);self.review_eye.toggled.connect(self.sync_review_view_controls);self.sync_review_view_controls()
        right=QWidget();self.review_right_widget=right;right.setObjectName("selectedPartCard");right.setStyleSheet("QWidget#selectedPartCard{background:#21192d;border:1px solid #513961;border-radius:11px;}");rl=QVBoxLayout(right);self.review_right_layout=rl;rl.setContentsMargins(12,10,12,10);rl.setSpacing(7);self.review_inspector_title=QLabel("SELECTED PART");self.review_inspector_title.setObjectName("showroomEyebrow");rl.addWidget(self.review_inspector_title)
        self.review_compact_info=QLabel("Choose a part or material group above.");self.review_compact_info.setWordWrap(True);self.review_compact_info.setObjectName("stepHint");self.review_compact_info.setStyleSheet("font-size:15px;font-weight:600;color:#f5eafa;");rl.addWidget(self.review_compact_info)
        self.review_motion_shortcut=QPushButton("Open motion controls");self.review_motion_shortcut.setObjectName("primary");self.review_motion_shortcut.setMinimumHeight(39);self.review_motion_shortcut.clicked.connect(lambda:self.review_island_tabs.setCurrentIndex(1));rl.addWidget(self.review_motion_shortcut);self.review_motion_shortcut.hide()
        self.details=QPlainTextEdit();self.details.setReadOnly(True);rl.addWidget(self.details,1)
        self.technical=QCheckBox("Show technical mesh details");self.technical.toggled.connect(lambda _:self.isolate(self.parts.currentItem(),None));rl.addWidget(self.technical)
        self.movable=QCheckBox("Mark selected group movable");self.movable.setEnabled(False);self.movable.toggled.connect(self.review);rl.addWidget(self.movable)
        self.glass_review_controls=QWidget();gc=QVBoxLayout(self.glass_review_controls);gc.setContentsMargins(0,0,0,0);gc.setSpacing(5)
        self.glass_review_hint=QLabel("Only mark the glass that rolls into a door. Windscreen, rear hatch glass and fixed quarter panes remain fixed.");self.glass_review_hint.setWordWrap(True);gc.addWidget(self.glass_review_hint)
        ga=QHBoxLayout();gc.addLayout(ga)
        self.glass_mark_movable=QPushButton("Mark rolling glass");self.glass_mark_movable.setObjectName("primary");self.glass_mark_movable.clicked.connect(lambda:self.set_glass_review(True));ga.addWidget(self.glass_mark_movable)
        self.glass_mark_fixed=QPushButton("Keep fixed");self.glass_mark_fixed.setObjectName("stepButton");self.glass_mark_fixed.clicked.connect(lambda:self.set_glass_review(False));ga.addWidget(self.glass_mark_fixed)
        self.glass_select_button=QPushButton("Select glass surfaces");self.glass_select_button.clicked.connect(self.begin_manual_glass);gc.addWidget(self.glass_select_button)
        self.glass_preview_slider=QSlider(Qt.Horizontal);self.glass_preview_slider.setRange(0,100);self.glass_preview_slider.setToolTip("Preview window sliding into door (visual estimate)");self.glass_preview_slider.valueChanged.connect(lambda _:self.isolate(self.parts.currentItem(),None));gc.addWidget(QLabel("Preview window open / closed"));gc.addWidget(self.glass_preview_slider)
        self.glass_selection_controls=QWidget();gs=QVBoxLayout(self.glass_selection_controls);gs.setContentsMargins(0,0,0,0);gc.addWidget(self.glass_selection_controls);self.glass_selection_controls.hide()
        self.glass_select_mode=QComboBox();self.glass_select_mode.addItems(["Connected pane","Single triangle"]);gs.addWidget(self.glass_select_mode)
        self.glass_selection_note=QLabel("Click to add, right-click to remove.");self.glass_selection_note.setWordWrap(True);gs.addWidget(self.glass_selection_note)
        clear=QPushButton("Clear selection");clear.clicked.connect(self.clear_manual_glass);gs.addWidget(clear)
        sr=QHBoxLayout();gs.addLayout(sr);self.glass_apply_selection=QPushButton("Apply selection");self.glass_apply_selection.setObjectName("primary");self.glass_apply_selection.clicked.connect(lambda:self.finish_manual_glass(True));sr.addWidget(self.glass_apply_selection);cancel=QPushButton("Cancel");cancel.clicked.connect(lambda:self.finish_manual_glass(False));sr.addWidget(cancel)
        self._glass_edit_active=False
        rl.addWidget(self.glass_review_controls);self.glass_review_controls.hide()
        self.review_motion_label=QLabel("Movement type");rl.addWidget(self.review_motion_label)
        self.motion=QComboBox();self.motion.addItems(["Unreviewed","Fixed","Hinged","Sliding","Rotating","Custom"]);self.motion.setEnabled(False);self.motion.currentTextChanged.connect(self.review_motion);rl.addWidget(self.motion)
        self.review_precision=QWidget();rpl=QVBoxLayout(self.review_precision);rpl.setContentsMargins(0,0,0,0);rl.addWidget(self.review_precision)
        rpl.addWidget(QLabel("Movement axis (model coordinates)"))
        self.motion_axis=QComboBox();self.motion_axis.addItems(["Not set","X","Y","Z"]);self.motion_axis.setEnabled(False);self.motion_axis.currentTextChanged.connect(lambda _:self.review_motion(self.motion.currentText()));rpl.addWidget(self.motion_axis)
        self.travel=QDoubleSpinBox();self.travel.setRange(0.,360.);self.travel.setDecimals(3);self.travel.setSuffix(" travel");self.travel.setEnabled(False);self.travel.valueChanged.connect(lambda _:self.review_motion(self.motion.currentText()));rpl.addWidget(self.travel)
        self.door_test=QGroupBox("DOOR MOTION PREVIEW");self.door_test.setStyleSheet("QGroupBox{background:#21192d;border:1px solid #513961;border-radius:13px;margin-top:14px;padding-top:9px;} QGroupBox::title{subcontrol-origin:margin;left:12px;padding:0 7px;color:#e5bbfc;font-weight:700;}");dt=QVBoxLayout(self.door_test);dt.setContentsMargins(15,13,15,15);dt.setSpacing(10);rl.addWidget(self.door_test);self.door_test.hide()
        guide=QLabel("Open the door to check what moves.");guide.setWordWrap(True);self.door_guide=guide;dt.addWidget(guide)
        self.hinge_type_label=QLabel("Door type");self.hinge_type_label.setObjectName("showroomEyebrow");dt.addWidget(self.hinge_type_label)
        self.hinge_mode=QComboBox();self.hinge_mode.setAccessibleName("Door type");self.hinge_mode.addItems(["Normal side door","Gullwing door"]);dt.addWidget(self.hinge_mode)
        self.hinge_options=QToolButton();self.hinge_options.setText("Advanced hinge settings");self.hinge_options.setCheckable(True);self.hinge_options.setToolButtonStyle(Qt.ToolButtonTextOnly);dt.addWidget(self.hinge_options)
        self.hinge_edge=QComboBox();self.hinge_edge.addItems(["Hinge at front","Hinge at rear"]);dt.addWidget(self.hinge_edge)
        self.door_angle=QSlider(Qt.Horizontal);self.door_angle.setRange(0,100);self.door_angle.setValue(0);dt.addWidget(self.door_angle)
        self.door_angle_label=QLabel("Open: 0°");dt.addWidget(self.door_angle_label)
        test_open=QPushButton("Test open / close (45°)");self.test_motion=test_open;test_open.clicked.connect(lambda:self.door_angle.setValue(0 if self.door_angle.value() else 100));dt.addWidget(test_open)
        self.fix_part_button=QPushButton("Fix this part with Complete Control");self.fix_part_button.clicked.connect(lambda:self.set_control_mode("complete"));dt.addWidget(self.fix_part_button)
        self.correction_tools=QWidget();ct=QVBoxLayout(self.correction_tools);ct.setContentsMargins(0,6,0,0);ct.setSpacing(9);dt.addWidget(self.correction_tools)
        self.steering_plane_btn=QPushButton("Set rear steering cut plane");self.steering_plane_btn.clicked.connect(self.start_steering_plane);ct.addWidget(self.steering_plane_btn);self.steering_plane_btn.hide()
        self.steering_box_btn=QPushButton("Select steering with a 3D box");self.steering_box_btn.clicked.connect(self.start_steering_box);ct.addWidget(self.steering_box_btn);self.steering_box_btn.hide()
        self.steering_box_panel=QGroupBox("Six-sided cut box");sb=QVBoxLayout(self.steering_box_panel);ct.addWidget(self.steering_box_panel);self.steering_box_panel.hide()
        label=QLabel("Drag a coloured face handle, or adjust its distance in mm. Everything yellow stays with the wheel.");label.setWordWrap(True);sb.addWidget(label)
        grid=QGridLayout();sb.addLayout(grid);self.box_values=[]
        for i,title in enumerate(("Side -","Side +","Bottom","Top","Dash side","Driver side")):
            val=QDoubleSpinBox();val.setRange(-500,800);val.setDecimals(1);val.setSingleStep(2);val.setSuffix(" mm");val.setValue(180)
            grid.addWidget(QLabel(title),i//2,i%2*2);grid.addWidget(val,i//2,i%2*2+1);self.box_values.append(val);val.valueChanged.connect(lambda _:self.preview_steering_box())
        self.box_apply=QPushButton("Confirm 3D steering box");self.box_apply.clicked.connect(self.apply_steering_box);sb.addWidget(self.box_apply)
        self.box_cancel=QPushButton("Cancel 3D box");self.box_cancel.clicked.connect(self.cancel_steering_box);sb.addWidget(self.box_cancel)
        self.box_active=False;self.box_drag_values=None
        self.steering_plane_box=QGroupBox("Rear cut plane");sp=QVBoxLayout(self.steering_plane_box);ct.addWidget(self.steering_plane_box);self.steering_plane_box.hide()
        h=QLabel("Move the flat square behind the rim. The yellow driver-side geometry will turn; dashboard-side faces stay fixed.");h.setWordWrap(True);sp.addWidget(h)
        self.plane_depth=QSpinBox();self.plane_depth.setRange(-300,300);self.plane_depth.setValue(-75);self.plane_depth.setSuffix(" mm depth");sp.addWidget(self.plane_depth)
        self.plane_size=QSpinBox();self.plane_size.setRange(100,800);self.plane_size.setValue(420);self.plane_size.setSuffix(" mm square");sp.addWidget(self.plane_size)
        self.plane_flip=QCheckBox("Keep opposite side");sp.addWidget(self.plane_flip)
        self.plane_apply=QPushButton("Confirm steering wheel split");self.plane_apply.clicked.connect(self.apply_steering_plane);sp.addWidget(self.plane_apply)
        self.plane_cancel=QPushButton("Cancel cut plane");self.plane_cancel.clicked.connect(self.cancel_steering_plane);sp.addWidget(self.plane_cancel)
        self.plane_active=False
        self.plane_depth.valueChanged.connect(lambda _:self.preview_steering_plane());self.plane_size.valueChanged.connect(lambda _:self.preview_steering_plane());self.plane_flip.toggled.connect(lambda _:self.preview_steering_plane())
        self.fine_edit=QCheckBox("Edit door pieces");ct.addWidget(self.fine_edit);self.fine_edit.toggled.connect(self.begin_fine)
        self.fine_granularity=QComboBox();self.fine_granularity.addItems(["Select connected piece","Select one triangle","Select original mesh","Select a small area"]);self.fine_granularity.setCurrentIndex(0);self.fine_granularity.hide()
        self.selection_tools=QWidget();tools=QVBoxLayout(self.selection_tools);tools.setContentsMargins(0,0,0,0);tools.setSpacing(5);caption=QLabel("SELECT GEOMETRY");caption.setObjectName("showroomEyebrow");tools.addWidget(caption)
        selection_grid=QGridLayout();selection_grid.setSpacing(6);tools.addLayout(selection_grid);self.selection_tool_buttons={}
        for index,label,tip,row,col,span in ((0,"Connected piece","Select a large connected piece",0,0,1),(2,"Original mesh","Select the original mesh surface",0,1,1),(3,"Small area","Too much selected? Click small patches instead.",1,0,1),(1,"One triangle","Select one individual triangle",1,1,1)):
            button=QPushButton(label);button.setCheckable(True);button.setAutoExclusive(True);button.setMinimumHeight(36);button.setToolTip(tip);button.setObjectName("selectionMode");button.setStyleSheet("QPushButton{background:#2a2037;color:#ebd9f7;border:1px solid #5d4275;border-radius:8px;font-weight:600;} QPushButton:hover{background:#45305d;} QPushButton:checked{background:#8138c4;border:1px solid #cb8cf7;color:white;} QPushButton:disabled{color:#74697c;}");button.clicked.connect(lambda _,index=index:self.fine_granularity.setCurrentIndex(index));selection_grid.addWidget(button,row,col,1,span);self.selection_tool_buttons[index]=button
        self.fine_multiple=QPushButton("Multiple");self.fine_multiple.setCheckable(True);self.fine_multiple.setAutoExclusive(False);self.fine_multiple.setMinimumHeight(36);self.fine_multiple.setToolTip("Select multiple pieces using the active tool. Click an already selected piece again, or right-click, to deselect.");self.fine_multiple.setObjectName("selectionMode");self.fine_multiple.setStyleSheet(self.selection_tool_buttons[0].styleSheet());self.fine_multiple.toggled.connect(self.fine_multiple_changed);selection_grid.addWidget(self.fine_multiple,2,0,1,2)
        self.selection_tool_buttons[0].setChecked(True);ct.addWidget(self.selection_tools)
        self.fine_radius=QDoubleSpinBox();self.fine_radius.setRange(5,200);self.fine_radius.setValue(35);self.fine_radius.setSuffix(" mm patch radius");ct.addWidget(self.fine_radius);self.fine_radius.hide();self.fine_granularity.currentIndexChanged.connect(self.fine_mode_changed)
        self.fine_accumulate=QComboBox();self.fine_accumulate.addItems(["Add patches to cut selection","Erase patches from selection","Replace selection with one patch"]);ct.addWidget(self.fine_accumulate);self.fine_accumulate.hide()
        self.fine_clear=QPushButton("Clear selection");self.fine_clear.clicked.connect(self.clear_fine);ct.addWidget(self.fine_clear);self.fine_clear.hide()
        self.draw_cut=QPushButton("Freehand cut outline");self.draw_cut.clicked.connect(self.start_lasso_outline);ct.addWidget(self.draw_cut);self.draw_cut.hide()
        self.draw_path=QPushButton("3D cut selected piece");self.draw_path.clicked.connect(self.start_surface_seams);ct.addWidget(self.draw_path);self.draw_path.hide()
        self.focus_cut=QPushButton("Focus camera on cut piece");self.focus_cut.clicked.connect(self.focus_cut_piece);ct.addWidget(self.focus_cut);self.focus_cut.hide()
        self.cancel_seams=QPushButton("Cancel 3D cut");self.cancel_seams.clicked.connect(self.view.cancel_cut);ct.addWidget(self.cancel_seams);self.cancel_seams.hide()
        self.finish_regions=QPushButton("Finish using these cuts");self.finish_regions.setObjectName("stepButton");self.finish_regions.clicked.connect(self.finish_cut_regions);ct.addWidget(self.finish_regions);self.finish_regions.hide()
        self.region_bank={};self.region_selected=set()
        self.cut_shape=QComboBox();self.cut_shape.addItems(["Open seam - choose side","Closed outline - inside/outside"]);ct.addWidget(self.cut_shape);self.cut_shape.hide()
        self.confirm_path=QPushButton("Confirm cut points");self.confirm_path.clicked.connect(self.confirm_surface_seams);ct.addWidget(self.confirm_path);self.confirm_path.hide()
        self.undo_point=QPushButton("Undo last cut point");self.undo_point.clicked.connect(self.undo_surface_stroke);ct.addWidget(self.undo_point);self.undo_point.hide()
        self.delete_seam_btn=QPushButton("Delete cut line");self.delete_seam_btn.setCheckable(True);self.delete_seam_btn.toggled.connect(self.toggle_delete_seam);ct.addWidget(self.delete_seam_btn);self.delete_seam_btn.hide()
        self.seam_delete_kind=QComboBox();self.seam_delete_kind.addItems(["Entire drawn line","Single mesh edge"]);self.seam_delete_kind.currentIndexChanged.connect(self.seam_delete_kind_changed);ct.addWidget(self.seam_delete_kind);self.seam_delete_kind.hide()
        self.undo_seam_delete=QPushButton("Undo deleted cut line");self.undo_seam_delete.clicked.connect(self.undo_deleted_seam);ct.addWidget(self.undo_seam_delete);self.undo_seam_delete.hide();self.seam_deleted=[]
        self.cut_shape.currentIndexChanged.connect(lambda _:self.cut_points_changed())
        self.correction_heading=QLabel("");self.correction_heading.setObjectName("showroomHeading");self.correction_heading.setWordWrap(True);ct.addWidget(self.correction_heading);self.correction_heading.hide()
        self.fine_hint=QLabel("Click a little piece in the viewport, then choose add or remove.");self.fine_hint.setWordWrap(True);ct.addWidget(self.fine_hint)
        self.add_piece=QPushButton("Add highlighted piece to door?");self.add_piece.setObjectName("primary");self.add_piece.setMinimumHeight(42);self.add_piece.clicked.connect(lambda:self.apply_fine(True));ct.addWidget(self.add_piece)
        self.remove_piece=QPushButton("Remove highlighted piece from door?");self.remove_piece.setMinimumHeight(42);self.remove_piece.clicked.connect(lambda:self.apply_fine(False));ct.addWidget(self.remove_piece)
        self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False);self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False)
        self.face_overrides={};self.fine_selected=None;self.component_cache=None;self.coincident_cache=None;self.face_maps=[];self.display_face_maps=[];self.fine_history=[];self.cut_history=[];self.fine_centroids=None
        self.hinge_limit=QSpinBox();self.hinge_limit.setRange(5,120);self.hinge_limit.setValue(65);self.hinge_limit.setSuffix("° open");dt.insertWidget(4,self.hinge_limit)
        self.hinge_options.toggled.connect(lambda _:self.isolate(self.parts.currentItem(),None))
        for signal in (self.hinge_mode.currentIndexChanged,self.hinge_edge.currentIndexChanged,self.hinge_limit.valueChanged):signal.connect(self.save_panel_hinge)
        self.undo_piece=QPushButton("Undo last piece correction");self.undo_piece.setEnabled(False);self.undo_piece.clicked.connect(self.undo_fine);dt.addWidget(self.undo_piece)
        for signal in (self.door_angle.valueChanged,):signal.connect(lambda _:self.isolate(self.parts.currentItem(),None))
        self.isolation=QCheckBox("Isolate selected geometry");self.isolation.toggled.connect(lambda _:self.isolate(self.parts.currentItem(),None));rl.addWidget(self.isolation)
        self.export_btn=QPushButton("Advanced: raw test ZDR export");self.export_btn.setObjectName("primary");self.export_btn.setEnabled(False);self.export_btn.clicked.connect(self.export);rl.addWidget(self.export_btn)
        review_scroll=QScrollArea();review_scroll.setWidgetResizable(True);review_scroll.setMinimumWidth(245);review_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);review_scroll.setWidget(right);self.split.addWidget(review_scroll);self.right_panel=review_scroll;right.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.review_door_original_index=rl.indexOf(self.door_test)
        self.review_island=self.review_viewport.card("fit");self.review_island.setProperty("reviewIsland",True)
        self.review_island.setStyleSheet("QFrame#showroomCard{background:#1b1624;border:1px solid #684982;border-radius:18px;}")
        ri=QVBoxLayout(self.review_island);ri.setContentsMargins(18,16,18,16);ri.setSpacing(12)
        heading=QHBoxLayout();ri.addLayout(heading);island_title=QLabel("Review vehicle");island_title.setStyleSheet("font-size:20px;font-weight:700;color:#f9ecfd;");heading.addWidget(island_title,1)
        island_close=QPushButton("Close");island_close.setObjectName("stepButton");island_close.setMinimumWidth(82);island_close.setMinimumHeight(34);island_close.clicked.connect(lambda:self.toggle_review_drawer(False));heading.addWidget(island_close)
        self.review_island_tabs=QTabWidget();self.review_island_tabs.setObjectName("fitTabs");self.review_island_tabs.setStyleSheet("QTabWidget::pane {background:transparent;border:0;} QTabBar::tab {background:#241c30;color:#dccde9;border:1px solid #544064;border-radius:9px;padding:11px 18px;margin-right:7px;font-size:14px;font-weight:600;} QTabBar::tab:selected {background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #994acd,stop:1 #602c91);color:white;border:1px solid #ba7cf0;}")
        ri.addWidget(self.review_island_tabs,1)
        parts_tab=QWidget();self.review_parts_tab_layout=QVBoxLayout(parts_tab);self.review_parts_tab_layout.setContentsMargins(0,12,0,0);self.review_parts_tab_layout.setSpacing(12);self.review_island_tabs.addTab(parts_tab,"Parts & materials")
        door_tab=QWidget();door_layout=QVBoxLayout(door_tab);door_layout.setContentsMargins(0,12,0,0);door_layout.setSpacing(12);self.review_island_tabs.addTab(door_tab,"Door motion")
        self.review_door_help=QLabel("Select a door from the Parts tab to test its movement.");self.review_door_help.setWordWrap(True);door_layout.addWidget(self.review_door_help)
        self.review_island_correct=QPushButton("Correct this door");self.review_island_correct.setObjectName("primary");self.review_island_correct.setMinimumHeight(42);self.review_island_correct.clicked.connect(self.correct_selected_review_part);self.review_island_correct.setEnabled(False);door_layout.addWidget(self.review_island_correct)
        self.review_door_scroll=QScrollArea();self.review_door_scroll.setWidgetResizable(True);self.review_door_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);self.review_door_scroll.setStyleSheet("QScrollArea{background:transparent;border:0;}")
        door_content=QWidget();self.review_door_layout=QVBoxLayout(door_content);self.review_door_layout.setContentsMargins(0,0,3,0);self.review_door_layout.setSpacing(10);self.review_door_layout.addStretch(1);self.review_door_scroll.setWidget(door_content);door_layout.addWidget(self.review_door_scroll,1)
        # The primary editing actions stay outside the scroll area.
        self.piece_action_footer=QWidget();footer=QVBoxLayout(self.piece_action_footer);footer.setContentsMargins(0,4,0,0);footer.setSpacing(6)
        row=QHBoxLayout();row.setSpacing(8);footer.addLayout(row)
        for button in (self.add_piece,self.remove_piece):
            ct.removeWidget(button);row.addWidget(button,1);button.setMinimumHeight(44);button.show()
        self.add_piece.setText("Add to door (yellow)");self.remove_piece.setText("Remove from door (cyan)")
        self.remove_piece.setStyleSheet("QPushButton{background:#243b48;color:#bdf8ff;border:1px solid #378998;border-radius:9px;font-weight:700;} QPushButton:hover{background:#305867;} QPushButton:disabled{background:#211d2a;color:#70667d;border:1px solid #383044;}")
        self.transfer_piece=QPushButton("Transfer from another part");self.transfer_piece.setMinimumHeight(40);self.transfer_piece.clicked.connect(self.transfer_fine);self.transfer_piece.setEnabled(False);footer.addWidget(self.transfer_piece);self.transfer_piece.hide();self.transfer_group_btn=QPushButton("Transfer whole detected group");self.transfer_group_btn.clicked.connect(self.transfer_whole_group);footer.addWidget(self.transfer_group_btn);self.transfer_group_btn.hide()
        undo_row=QHBoxLayout();undo_row.setSpacing(8);footer.addLayout(undo_row)
        self.selection_history=[];self.undo_selection_button=QPushButton("Undo selection");self.undo_selection_button.setObjectName("stepButton");self.undo_selection_button.setMinimumHeight(34);self.undo_selection_button.setEnabled(False);self.undo_selection_button.clicked.connect(self.undo_selection);undo_row.addWidget(self.undo_selection_button,1)
        dt.removeWidget(self.undo_piece);undo_row.addWidget(self.undo_piece,1);self.undo_piece.setMinimumHeight(34);self.undo_piece.show();door_layout.addWidget(self.piece_action_footer);self.piece_action_footer.hide()
        self.review_door_guard=WheelGuard(self.door_test,self.review_door_scroll)
        self.split.setStretchFactor(0,0);self.split.setStretchFactor(1,1);self.split.setStretchFactor(2,0);self.split.setCollapsible(0,True);self.split.setCollapsible(2,True)
        self.split.setSizes([260,850,320])
        self.left_btn=QPushButton("Parts");self.left_btn.setCheckable(True);self.left_btn.setChecked(True);self.left_btn.toggled.connect(lambda on:self.toggle_panel(0,on));bar.addWidget(self.left_btn)
        self.right_btn=QPushButton("Inspector");self.right_btn.setCheckable(True);self.right_btn.setChecked(True);self.right_btn.toggled.connect(lambda on:self.toggle_panel(2,on));bar.addWidget(self.right_btn)
        self.clear_btn=QPushButton("Deselect");self.clear_btn.setObjectName("stepButton");self.clear_btn.setMinimumHeight(24);self.clear_btn.clicked.connect(self.deselect);self.review_camera_buttons.addWidget(self.clear_btn,1);self.review_camera_card.adjustSize();self.review_camera_card.raise_()
        self.escape_shortcut=QShortcut(QKeySequence("Esc"),self.review_page);self.escape_shortcut.setContext(Qt.WidgetWithChildrenShortcut);self.escape_shortcut.activated.connect(self.escape_review)
        self.workflow=QLabel("Check the moving parts, then fit the donor.");self.workflow.setWordWrap(True);layout.insertWidget(1,self.workflow);self.workflow.hide()
        self.easy_review_bar=QFrame();self.easy_review_bar.setObjectName("importCard");rv=QVBoxLayout(self.easy_review_bar);rv.setContentsMargins(10,7,10,7);rv.setSpacing(5)
        btns=QHBoxLayout();rv.addLayout(btns);self.review_role_buttons={};self.review_role_cursor={}
        for role,label in (("wheel","1 Check wheels"),("door","2 Test doors"),("steering","3 Test steering"),("sliding-window candidate","Review glass")):
            b=QPushButton(label);b.setObjectName("stepButton");b.clicked.connect(lambda _,r=role:self.review_focus_role(r));btns.addWidget(b);self.review_role_buttons[role]=b
        self.review_bonnet_button=QPushButton("Test bonnet");self.review_bonnet_button.setObjectName("stepButton");self.review_bonnet_button.clicked.connect(lambda:self.open_bonnet_review("Bonnet"));btns.addWidget(self.review_bonnet_button)
        self.review_boot_button=QPushButton("Test boot");self.review_boot_button.setObjectName("stepButton");self.review_boot_button.clicked.connect(lambda:self.open_bonnet_review("Boot"));btns.addWidget(self.review_boot_button)
        self.fit_lights_button=QPushButton("Fit lights");self.fit_lights_button.setObjectName("stepButton");self.fit_lights_button.clicked.connect(self.fit_lights_review);btns.addWidget(self.fit_lights_button)
        self.review_missing_door_button=QPushButton("Test missing door");self.review_missing_door_button.setObjectName("stepButton");self.review_missing_door_button.clicked.connect(self.open_missing_door_tests);btns.insertWidget(2,self.review_missing_door_button);self.review_missing_door_button.hide()
        self.trial_door_active=False;self.trial_door_side=-1
        self.manual_doors={};self.trial_door_faces=[];self.trial_door_name=None
        self.trial_door_panel=QWidget();trial_layout=QVBoxLayout(self.trial_door_panel);trial_layout.setContentsMargins(0,0,0,0);trial_layout.setSpacing(6)
        self.trial_door_label=QLabel("Missing doors? Try a manual door preview.");self.trial_door_label.setWordWrap(True);trial_layout.addWidget(self.trial_door_label)
        row=QGridLayout();row.setSpacing(5);trial_layout.addLayout(row);self.trial_door_buttons={}
        for i,side in enumerate(("Left","Right","Rear left","Rear right")):
            button=QPushButton("Test "+side.lower()+" door");button.setObjectName("stepButton");button.setMinimumHeight(38);button.clicked.connect(lambda _,side=side:self.preview_trial_door(side));row.addWidget(button,i//2,i%2);self.trial_door_buttons[side]=button
        self.trial_bonnet_button=QPushButton("Test bonnet");self.trial_bonnet_button.setObjectName("stepButton");self.trial_bonnet_button.setMinimumHeight(38);self.trial_bonnet_button.clicked.connect(lambda:self.preview_trial_door("Bonnet"));row.addWidget(self.trial_bonnet_button,2,0)
        self.trial_boot_button=QPushButton("Test boot");self.trial_boot_button.setObjectName("stepButton");self.trial_boot_button.setMinimumHeight(38);self.trial_boot_button.clicked.connect(lambda:self.preview_trial_door("Boot"));row.addWidget(self.trial_boot_button,2,1)
        actions=QHBoxLayout();trial_layout.addLayout(actions)
        self.trial_door_undo=QPushButton("Undo test door");self.trial_door_undo.setObjectName("stepButton");self.trial_door_undo.clicked.connect(self.undo_trial_door);actions.addWidget(self.trial_door_undo);self.trial_door_undo.hide()
        self.trial_door_accept=QPushButton("Use this door");self.trial_door_accept.setObjectName("primary");self.trial_door_accept.clicked.connect(self.accept_trial_door);actions.addWidget(self.trial_door_accept);self.trial_door_accept.hide()
        door_layout.insertWidget(2,self.trial_door_panel);self.trial_door_panel.hide()
        self.review_original_button=QPushButton("4 Confirm parts & fit");self.review_original_button.setToolTip("Detected doors and steering will move unless fixed. Only explicitly marked rolling glass gets separate window motion.");self.review_original_button.setObjectName("primary");self.review_original_button.clicked.connect(self.confirm_review_and_fit);btns.addWidget(self.review_original_button)
        self.review_guide=QLabel("1 Check the coloured wheels. The grey car body stays fixed. Then test doors and steering; correct any missing parts before continuing.");self.review_guide.setWordWrap(True);self.review_guide.setObjectName("stepHint");self.review_guide.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Maximum)
        help_row=QHBoxLayout();help_row.addWidget(self.review_guide,1)
        self.review_correct_button=QPushButton("Correct this door");self.review_correct_button.setObjectName("primary");self.review_correct_button.clicked.connect(self.correct_selected_review_part);help_row.addWidget(self.review_correct_button);self.review_correct_button.hide()
        self.review_drawer_button=QPushButton("Find missing or misidentified parts");self.review_drawer_button.setObjectName("stepButton");self.review_drawer_button.setCheckable(True);self.review_drawer_button.toggled.connect(self.toggle_review_drawer);help_row.addWidget(self.review_drawer_button)
        rv.addLayout(help_row)
        self.review_detection_summary=QLabel("Detecting parts…");self.review_detection_summary.setObjectName("stepHint");self.review_detection_summary.setWordWrap(True);rv.addWidget(self.review_detection_summary);self.review_detection_summary.hide()
        layout.insertWidget(2,self.easy_review_bar)
        # Easy review is a task hub first, an expanded focused canvas second.
        # Existing review controls stay alive and remain the single source of truth.
        self.review_hub_task=None;self._addon_assets=[];self._addon_placements=[];self.addon_fit_active=False
        self.review_hub=QScrollArea();self.review_hub.setWidgetResizable(True);self.review_hub.setFrameShape(QFrame.NoFrame)
        self.review_hub.setMinimumWidth(0);self.review_hub.setMaximumWidth(0);self.review_hub.setSizePolicy(QSizePolicy.Fixed,QSizePolicy.Expanding)
        self.review_hub.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._review_hub_open=False;self._review_hover_role=None
        self.review_hub_anim=QVariantAnimation(self);self.review_hub_anim.valueChanged.connect(self._set_review_hub_width);self.review_hub_anim.setDuration(250);self.review_hub_anim.setEasingCurve(QEasingCurve.InOutCubic)
        self.review_hub_anim.finished.connect(self._finish_review_hub_animation)
        hub=QWidget();hub_layout=QVBoxLayout(hub);hub_layout.setContentsMargins(12,8,12,8);hub_layout.setSpacing(5)
        heading=QLabel("Review your car");heading.setObjectName("showroomHeading");hub_layout.addWidget(heading)
        hint=QLabel("Hover to highlight. Pick a part to review.");hint.setWordWrap(True);hint.setObjectName("stepHint");hub_layout.addWidget(hint)
        tiles=QGridLayout();tiles.setSpacing(4);hub_layout.addLayout(tiles);self.review_hub_cards={}
        for i,(role,title,description) in enumerate((("wheel","Wheels","Check the four wheel groups"),("door","Doors","Open and inspect each side"),("sliding-window candidate","Windows","Mark only rolling glass"),("bonnet","Bonnet","Check the front panel"),("boot","Boot","Check the rear panel"),("lights","Fit lights (optional)","Select bulbs only if you want animated lights"),("steering","Steering","Check the wheel rotation"),("addons","Add Parts","Preview wheels, spoilers and accessories"),("all_parts","All Parts","Open the complete detected-parts list"))):
            card=ReviewTaskCard(title);card.setMinimumHeight(42);card.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);card.setAccessibleName(title+" review");card.setToolTip(description)
            card.setStyleSheet("QPushButton{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #2c203b,stop:1 #201728);border:1px solid transparent;border-radius:10px;padding:4px 10px;text-align:left;font-size:13px;font-weight:600;color:#f6e6ff;} QPushButton:hover{background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #4a3265,stop:1 #322344);border-color:#754c88;} QPushButton:disabled{background:#211a2b;color:#94839f;border-color:#43334e;}")
            card.clicked.connect(lambda _,r=role:self.open_review_task(r));card.hovered.connect(lambda on,r=role:self.hover_review_task(r if on else None));tiles.addWidget(card,i,0);self.review_hub_cards[role]=(card,title,description)
        hub_layout.addStretch(1)
        self.review_hub_fit=QPushButton("Continue to fit  >");self.review_hub_fit.setObjectName("primary");self.review_hub_fit.setMinimumHeight(42);self.review_hub_fit.clicked.connect(self.confirm_review_and_fit);hub_layout.addWidget(self.review_hub_fit)
        self.review_hub.setWidget(hub)
        # The same splitter / OpenGL viewport stays resident throughout.
        # Only the sidebar width changes; no viewport is hidden or reparented
        # during a task transition after this one-time construction.
        position=layout.indexOf(self.split);layout.removeWidget(self.split)
        self.review_body=QWidget();body=QHBoxLayout(self.review_body);body.setContentsMargins(0,0,0,0);body.setSpacing(0)
        body.addWidget(self.review_hub,0)
        self.review_addon_sidebar=QFrame();self.review_addon_sidebar.setObjectName("reviewAddonSidebar");self.review_addon_sidebar.setStyleSheet("QFrame#reviewAddonSidebar{background:qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 rgba(48,30,61,65),stop:0.55 rgba(37,25,50,34),stop:1 rgba(24,20,31,0));border:0;border-radius:12px;}");self.review_addon_sidebar.setMinimumWidth(330);self.review_addon_sidebar.setMaximumWidth(410);self.review_addon_sidebar.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Expanding)
        self.review_addon_sidebar_layout=QVBoxLayout(self.review_addon_sidebar);self.review_addon_sidebar_layout.setContentsMargins(12,12,12,12);self.review_addon_sidebar_layout.setSpacing(7)
        body.addWidget(self.review_addon_sidebar,0);self.review_addon_sidebar.hide()
        body.addWidget(self.split,1);layout.insertWidget(position,self.review_body,1)
        self.review_canvas_bar=QFrame();self.review_canvas_bar.setObjectName("importCard");cb=QHBoxLayout(self.review_canvas_bar);cb.setContentsMargins(8,7,8,7);cb.setSpacing(8)
        self.review_hub_back=QPushButton("< Back to tasks");self.review_hub_back.setObjectName("stepButton");self.review_hub_back.clicked.connect(self.return_review_hub);cb.addWidget(self.review_hub_back)
        self.review_canvas_title=QLabel("Review part");self.review_canvas_title.setWordWrap(True);self.review_canvas_title.setObjectName("showroomHeading");cb.addWidget(self.review_canvas_title,1)
        self.review_canvas_next=QPushButton("Next part");self.review_canvas_next.setObjectName("stepButton");self.review_canvas_next.clicked.connect(self.next_review_task_part);cb.addWidget(self.review_canvas_next)
        self.review_canvas_door_count=QComboBox();self.review_canvas_door_count.addItems(["Auto","2 doors","4 doors"]);self.review_canvas_door_count.setAccessibleName("Number of doors");self.review_canvas_door_count.currentIndexChanged.connect(self.door_count.setCurrentIndex);cb.addWidget(self.review_canvas_door_count)
        self.review_canvas_hinge=QComboBox();self.review_canvas_hinge.addItems(["Normal side door","Gullwing door"]);self.review_canvas_hinge.setAccessibleName("Door type");self.review_canvas_hinge.setToolTip("Choose the actual hinge motion");self.review_canvas_hinge.currentIndexChanged.connect(self.hinge_mode.setCurrentIndex);cb.addWidget(self.review_canvas_hinge)
        self.review_canvas_test=QPushButton("Test motion");self.review_canvas_test.setObjectName("stepButton");self.review_canvas_test.clicked.connect(self.toggle_review_motion_preview);cb.addWidget(self.review_canvas_test)
        self.review_canvas_correct=QPushButton("Correct part");self.review_canvas_correct.setObjectName("stepButton");self.review_canvas_correct.clicked.connect(self.open_review_task_precision);cb.addWidget(self.review_canvas_correct)
        self.review_canvas_fixed=QPushButton("Keep fixed");self.review_canvas_fixed.setObjectName("stepButton");self.review_canvas_fixed.clicked.connect(lambda:self.confirm_review_task_part(False));cb.addWidget(self.review_canvas_fixed)
        self.review_canvas_confirm=QPushButton("Confirm part");self.review_canvas_confirm.setObjectName("primary");self.review_canvas_confirm.clicked.connect(lambda:self.confirm_review_task_part(True));cb.addWidget(self.review_canvas_confirm)
        layout.insertWidget(layout.indexOf(self.review_body),self.review_canvas_bar);self.review_canvas_bar.hide();self.review_hub.hide()
        self.review_canvas_details=QToolButton();self.review_canvas_details.setText("More review controls");self.review_canvas_details.setCheckable(True);self.review_canvas_details.setArrowType(Qt.RightArrow);self.review_canvas_details.setToolButtonStyle(Qt.ToolButtonTextBesideIcon);cb.addWidget(self.review_canvas_details)
        self.review_canvas_details.toggled.connect(self._review_details_toggled)
        self.review_canvas_colours=QToolButton();self.review_canvas_colours.setText("Part colours");self.review_canvas_colours.setCheckable(True);self.review_canvas_colours.setArrowType(Qt.RightArrow);self.review_canvas_colours.setToolButtonStyle(Qt.ToolButtonTextBesideIcon);cb.addWidget(self.review_canvas_colours)
        self.review_canvas_colours.toggled.connect(self._review_colours_toggled)
        self._review_original_task_buttons=[*self.review_role_buttons.values(),self.review_bonnet_button,self.review_boot_button,self.fit_lights_button,self.review_missing_door_button,self.review_original_button,self.review_correct_button,self.review_drawer_button]
        self.wheel_guard=WheelGuard(outer,review_scroll);self.review_door_guard=WheelGuard(self.door_test,self.review_door_scroll)
        self.export_page=QWidget(self);self.export_page.setObjectName("installForm");self.export_page.setStyleSheet("QWidget#installForm,QWidget#installGroup,QWidget#installRunnerGroup{background:transparent;border:0;} QWidget#installForm QCheckBox,QWidget#installForm QToolButton{background:transparent;}");self.export_page.hide();el=QVBoxLayout(self.export_page);el.setContentsMargins(5,2,5,2);el.setSpacing(6)
        self._install_sheet=None;self._install_sheet_cache=None;self._install_signature=None;self._install_prior_focus=None
        self.pages.currentChanged.connect(self._install_page_changed)
        title=QLabel("Prepare your car");title.hide()
        tips=QLabel("Automatically saves an editable fitted GLB. Original game files stay untouched.");tips.setWordWrap(True);tips.setAlignment(Qt.AlignCenter);tips.setMaximumWidth(540);el.addWidget(tips,0,Qt.AlignHCenter)
        self.export_summary=QLabel("");self.export_summary.setWordWrap(True);self.export_summary.hide()
        self.fg_wheels=QCheckBox("Stable wheel motion (recommended)");self.fg_wheels.setChecked(True);self.fg_wheels.setToolTip("Keeps continuous wheel phase and avoids renewing the wheel attachment on every frame. Turn off only to compare the alternate wheel transport. Rebuild after changing.")
        self.fg_wheels.toggled.connect(self.invalidate_runtime_package)
        self.install_stage_label=QLabel("1  Build package   >   2  Install car");self.install_stage_label.setWordWrap(True);self.install_stage_label.setObjectName("showroomHeading");self.install_stage_label.hide()
        self.easy_build=QPushButton("Export && Install");self.easy_build.setObjectName("primary");self.easy_build.clicked.connect(self.export_install_action)
        self.easy_build_hint=QLabel("Exports fitted geometry, builds native parts, then prepares the playable package. Installation is separate.");self.easy_build_hint.setWordWrap(True);self.easy_build_hint.setObjectName("stepHint")
        self.save_raw_glb=QPushButton("Save separate fitted GLB + manifest");self.save_raw_glb.clicked.connect(self.save_raw_fitted_copy);el.addWidget(self.save_raw_glb);self.save_raw_glb.hide()
        self.install_advanced=QToolButton();self.install_advanced.setCheckable(True);self.install_advanced.setText("Advanced export steps");self.install_advanced.setArrowType(Qt.RightArrow);self.install_advanced.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.install_advanced_body=QWidget();self.install_advanced_body.setObjectName("installGroup");self.install_advanced_body.setMaximumWidth(460);adv=QVBoxLayout(self.install_advanced_body);adv.setContentsMargins(0,0,0,0);adv.addWidget(self.fg_wheels,0,Qt.AlignHCenter)
        el.removeWidget(self.save_raw_glb);adv.addWidget(self.save_raw_glb);self.save_raw_glb.show()
        self.make_glb=QPushButton("1. Export fitted GLB");self.make_glb.setObjectName("primary");self.make_glb.clicked.connect(self.guided_glb);adv.addWidget(self.make_glb)
        self.make_props=QPushButton("2. Build native GTA props");self.make_props.setEnabled(False);self.make_props.clicked.connect(self.guided_native);adv.addWidget(self.make_props)
        self.make_package=QPushButton("3. Create playable test package");self.make_package.setEnabled(False);self.make_package.clicked.connect(self.guided_package);adv.addWidget(self.make_package)
        self.install_advanced.toggled.connect(self._toggle_install_advanced);self.install_advanced_body.hide()
        self.mod_name=QLineEdit();self.mod_name.setMaxLength(48);self.mod_name.setPlaceholderText("e.g. Midnight Bugatti");self.mod_name.setMinimumWidth(260);self.mod_name.setMaximumWidth(320);self.mod_name.setAlignment(Qt.AlignCenter);el.addWidget(QLabel("Car nickname"),0,Qt.AlignHCenter);el.addWidget(self.mod_name,0,Qt.AlignHCenter)
        nickname_hint=QLabel("Shown in the in-game SAV Imports menu.");nickname_hint.setWordWrap(True);nickname_hint.setObjectName("stepHint");nickname_hint.hide()
        from runner_install import discover,_REQUIRED_VISE,config_ok
        runners=QWidget();runners.setObjectName("installRunnerGroup");runners.setMaximumWidth(570);runners.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Preferred);rl=QVBoxLayout(runners);rl.setContentsMargins(0,0,0,0);el.addWidget(runners,0,Qt.AlignHCenter);label=QLabel("Game / runner location");label.setAlignment(Qt.AlignCenter);rl.addWidget(label)
        runnerbar=QHBoxLayout();rl.addLayout(runnerbar);self.runner_select=ReviewDisplayCombo();self.runner_select.setObjectName("installRunner");self.runner_select.setMaxVisibleItems(8);self.runner_select.setEditable(True);self.runner_select.setStyleSheet(INSTALL_COMBO_STYLE+" QComboBox QLineEdit{background:transparent;border:0;padding:0;color:#f5e8fb;} ");self.runner_select.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon);self.runner_select.setMinimumContentsLength(16);runnerbar.addWidget(self.runner_select,1)
        candidates=list(discover());detected=[p for p in candidates if all((p.parent/rel).is_file() for rel in _REQUIRED_VISE) and config_ok(p.parent/"vise-vfs.ini")]
        for p in candidates:self.runner_select.addItem(str(p))
        if len(detected)==1:self.runner_select.setCurrentText(str(detected[0]))
        elif len(candidates)!=1:self.runner_select.setCurrentIndex(-1);self.runner_select.setEditText("")
        self.runner_select.lineEdit().setPlaceholderText("Choose a compatible runner");self.runner_select.lineEdit().setCursorPosition(0)
        self.runner_select.currentTextChanged.connect(lambda text:(self.runner_select.setToolTip(text),self.runner_select.lineEdit().setCursorPosition(0)))
        browse=QPushButton("Change");browse.clicked.connect(self.browse_runner);runnerbar.addWidget(browse)
        keys=QHBoxLayout();keys.setAlignment(Qt.AlignCenter);rl.addLayout(keys);self.menu_key=ReviewDisplayCombo();self.menu_key.setFixedWidth(94);self.menu_key.setMaxVisibleItems(10);self.menu_key.setStyleSheet(INSTALL_COMBO_STYLE);self.menu_key.addItems([f"F{i}" for i in range(1,13)]+list("ABCDEFGHIJKLMNOPQRSTUVWXYZ"));self.menu_key.setCurrentText("F8")
        keys.addWidget(QLabel("Open SAV Imports Menu (shared)"));keys.addWidget(self.menu_key);self._menu_key_drafts={};self.menu_key.currentTextChanged.connect(self.remember_menu_key)
        self.menu_hint=QLabel("One shortcut for all your installed cars. In-game use the arrow keys and Enter to choose a car; Esc closes the menu.");self.menu_hint.setWordWrap(True);self.menu_hint.setObjectName("stepHint");self.menu_hint.hide()
        self.runner_select.currentTextChanged.connect(self.sync_menu_key);self.sync_menu_key()
        existing_vise=QLabel("Requires compatible VISE already installed in the selected runner.");existing_vise.setWordWrap(True);existing_vise.hide()
        self.easy_build.setAccessibleName("Export & Install");self.easy_build.setProperty("installAction",True);self.easy_build.setMinimumHeight(46);self.easy_build.setMaximumWidth(570);self.easy_build.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);self.easy_build_hint.setAlignment(Qt.AlignCenter);self.easy_build_hint.setMaximumWidth(520);el.addWidget(self.easy_build,0,Qt.AlignHCenter);el.addWidget(self.easy_build_hint,0,Qt.AlignHCenter);el.addWidget(self.install_advanced,0,Qt.AlignHCenter);el.addWidget(self.install_advanced_body,0,Qt.AlignHCenter);self.make_installer=QPushButton("Install car");self.make_installer.setObjectName("primary");self.make_installer.setProperty("installAction",True);self.make_installer.setEnabled(False);self.make_installer.clicked.connect(self.install_runner);self.make_installer.setMinimumHeight(46);self.make_installer.setMaximumWidth(570);el.addWidget(self.make_installer,0,Qt.AlignHCenter)
        self.open_installer=QPushButton("Launch selected runner",self.export_page);self.open_installer.setEnabled(False);self.open_installer.clicked.connect(self.launch_runner);self.open_installer.hide();self.install_exe=None
        self.uninstall_vehicle=QPushButton("Uninstall this vehicle (preserve VISE)");self.uninstall_vehicle.setEnabled(False);self.uninstall_vehicle.clicked.connect(self.remove_runner_vehicle);el.addWidget(self.uninstall_vehicle,0,Qt.AlignHCenter)
        self.autosave_status=QLabel("");self.autosave_status.setWordWrap(True);self.autosave_status.setObjectName("stepHint");self.autosave_status.hide();self.autosave_status.setAlignment(Qt.AlignCenter);self.autosave_status.setMaximumWidth(540);el.addWidget(self.autosave_status,0,Qt.AlignHCenter)
        self.export_result=QLabel("Not exported yet.");self.export_result.setWordWrap(True);self.export_result.setAlignment(Qt.AlignCenter);self.export_result.setMaximumWidth(540);el.addWidget(self.export_result,0,Qt.AlignHCenter)
        back=QPushButton("Back to Paint");back.clicked.connect(self.close_install_sheet);back.hide();self.set_step(0)
        self.manager_page=QWidget();self.pages.addWidget(self.manager_page);ml=QVBoxLayout(self.manager_page)
        title=QLabel("MY INSTALLED VEHICLES");title.setObjectName("title");ml.addWidget(title)
        hint=QLabel("Manage your installed cars and their shared in-game menu. Older cars keep their existing controls. Changes require the runner to be closed.");hint.setWordWrap(True);ml.addWidget(hint)
        mr=QHBoxLayout();ml.addLayout(mr)
        self.manager_runner=QComboBox();self.manager_runner.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon);self.manager_runner.setMinimumContentsLength(16);mr.addWidget(self.manager_runner,1)
        self.manager_runner.currentIndexChanged.connect(lambda _:self.refresh_installed_cars())
        refresh=QPushButton("Refresh");refresh.clicked.connect(self.show_installed_cars);mr.addWidget(refresh)
        browse=QPushButton("Find other runner");browse.clicked.connect(self.manager_browse_runner);mr.addWidget(browse)
        self.installed_list=QListWidget();ml.addWidget(self.installed_list,1);self.installed_list.currentItemChanged.connect(self.select_installed_car)
        self.manage_menu_box=QGroupBox("SHARED IN-GAME MENU");menu_controls=QHBoxLayout(self.manage_menu_box);ml.addWidget(self.manage_menu_box)
        self.manage_menu_key=QComboBox();self.manage_menu_key.addItems([f"F{i}" for i in range(1,13)]+list("ABCDEFGHIJKLMNOPQRSTUVWXYZ"));menu_controls.addWidget(QLabel("Open menu"));menu_controls.addWidget(self.manage_menu_key)
        self.manage_menu_ctrl=QCheckBox("Ctrl");self.manage_menu_shift=QCheckBox("Shift");menu_controls.addWidget(self.manage_menu_ctrl);menu_controls.addWidget(self.manage_menu_shift);menu_controls.addStretch()
        self.manage_menu_save=QPushButton("Save menu shortcut");self.manage_menu_save.clicked.connect(self.save_shared_menu);menu_controls.addWidget(self.manage_menu_save);self.manage_menu_box.hide()
        self.manage_legacy_box=QGroupBox("LEGACY CAR CONTROLS");controls=QHBoxLayout(self.manage_legacy_box);ml.addWidget(self.manage_legacy_box)
        self.manage_spawn=QComboBox();self.manage_restore=QComboBox();self.manage_spawn.addItem("Unbound")
        for box in (self.manage_spawn,self.manage_restore):box.addItems([f"F{i}" for i in range(1,13)]+list("ABCDEFGHIJKLMNOPQRSTUVWXYZ"))
        controls.addWidget(QLabel("Spawn"));controls.addWidget(self.manage_spawn);controls.addWidget(QLabel("Restore donor"));controls.addWidget(self.manage_restore)
        self.manage_ctrl=QCheckBox("Ctrl");self.manage_shift=QCheckBox("Shift");controls.addWidget(self.manage_ctrl);controls.addWidget(self.manage_shift)
        self.manage_apply=QPushButton("Save controls");self.manage_apply.clicked.connect(lambda:self.mutate_installed("rebind"));controls.addWidget(self.manage_apply)
        actions=QHBoxLayout();ml.addLayout(actions)
        self.manage_unbind=QPushButton("Unbind spawn (keep car)");self.manage_unbind.clicked.connect(lambda:self.mutate_installed("unbind"));actions.addWidget(self.manage_unbind)
        self.manage_remove=QPushButton("Uninstall selected car");self.manage_remove.clicked.connect(lambda:self.mutate_installed("uninstall"));actions.addWidget(self.manage_remove)
        back=QPushButton("Back to workflow");back.clicked.connect(self.leave_manager);actions.addWidget(back)
        self.manager_message=QLabel("");self.manager_message.setWordWrap(True);ml.addWidget(self.manager_message)
        self.make_installer.show();self.runner_select.currentTextChanged.connect(self.sync_install_actions);self.manager_extra=[];self.manager_return=None;self.select_installed_car(None,None)
        self.statusBar().clearMessage();self.statusBar().hide()
        self.pages.setCurrentWidget(self.import_page);self.set_control_mode("easy");self._sync_garage_preference()
    def _correction_pending(self):
        return bool(getattr(self,"_glass_edit_active",False) or getattr(self,"light_fit_active",False) or getattr(self,"addon_fit_active",False) or self.plane_active or self.box_active or self.fine_edit.isChecked() or getattr(self.view,"cut_stage",0) or getattr(self.view,"cut_drag",False) or getattr(self,"fine_selected",None) is not None)
    def review_source_materials(self):
        if self._correction_pending():return
        # The existing original-material/source mesh list is a real inspection
        # mode. It does not invent a new automatic moving-part assignment.
        if self.smart_mode:
            self.smart_btn.setChecked(False);self.toggle_smart(False)
            self.review_guide.setText("Select an original material group. Return to detected parts when ready.")
        elif self.current and self.current.suffix.lower() in (".glb",".gltf"):
            self.smart_btn.setChecked(True);self.toggle_smart(True)
            self.review_guide.setText("Check wheels, doors and steering, then confirm the fit.")
        self.review_material_button.setText("Source materials" if self.smart_mode else "Detected parts")
    def _update_detection_summary(self):
        if not hasattr(self,"review_detection_summary"):return
        if not self.smart_mode:
            self.review_detection_summary.setText("Original source groups • Return to detected parts for the moving-part summary.");return
        categories=(("wheel","wheel"),("door","door"),("steering","steering wheel"),("bonnet","bonnet"),("hatch","hatch"),("sliding-window candidate","window"),("wiper","wiper"),("mirror","mirror"),("aero panel","aero panel"),("moving mechanism","other mechanism"))
        counts={role:sum(c.get("role")==role and self.decisions.get(name,True) is not False for name,c in self.candidates.items()) for role,_ in categories}
        items=[f"{counts[role]} {label}{'' if counts[role]==1 else 's'} detected" for role,label in categories if counts[role] or role in ("wheel","door","steering")]
        if counts["wheel"]!=4 or not counts["steering"]:items.append("Check missing or ambiguous parts")
        elif not counts["door"]:items.append("No doors identified — review if expected")
        self.review_detection_summary.setText("  |  ".join(items))
    def review_part_label(self,name):
        if name is None:return "Whole vehicle"
        if name=="@glass_all":return "All detected windows"
        if name=="Other geometry":return "Body and other geometry"
        role=self.candidates.get(name,{}).get("role","")
        low=name.lower()
        side="left" if "left" in low else "right" if "right" in low else ""
        end="front" if "front" in low else "rear" if "rear" in low else ""
        pos=" ".join(t for t in (end,side) if t).capitalize()
        if role=="wheel" and pos:return pos+" wheel"
        if role=="door" and pos:return ("Front "+pos.lower() if self.four_door_intent() and not end else pos)+" door"
        if "window" in role or low.startswith("glass"):
            return (pos+" window") if pos else "Window - "+name.replace("Glass","",1).strip(" -•")
        if role=="steering":return "Steering wheel"
        return re.sub(r"\s*\((seam candidate|candidate)\)","",name).replace(" • "," - ")
    def populate_review_part_picker(self,names,smart):
        self.parts.blockSignals(True);self.parts.clear();self.glass_children=[]
        self.parts.addItem("Whole vehicle");self.review_categories={None:"Whole vehicle"}
        groups={"Doors":[],"Wheels & tyres":[],"Windows & glass":[],"Steering & interior":[],"Other moving parts":[],"Body & other parts":[],"Source material groups":[]}
        for name in names:
            role=self.candidates.get(name,{}).get("role","")
            if not smart:category="Source material groups"
            elif role=="door":category="Doors"
            elif role=="wheel":category="Wheels & tyres"
            elif "window" in role or name.startswith("Glass"):category="Windows & glass"
            elif role in ("steering","seat","pedal","sun visor") or role.startswith("seat"):category="Steering & interior"
            elif name=="Other geometry" or role in ("body","geometry island / review",""):category="Body & other parts"
            else:category="Other moving parts"
            groups[category].append(name);self.review_categories[name]=category
        self.review_categories["@glass_all"]="Windows & glass"
        for category,items in groups.items():
            if not items:continue
            header=QListWidgetItem(f"{category.upper()}  ·  {len(items)}")
            header.setFlags(Qt.NoItemFlags);header.setForeground(QColor("#d9a2fa"));header.setBackground(QColor("#30213f"))
            font=header.font();font.setBold(True);header.setFont(font);self.parts.addItem(header)
            if category=="Windows & glass":
                item=QListWidgetItem("All detected windows");item.setData(Qt.UserRole,"@glass_all");self.parts.addItem(item)
            labels={}
            for name in items:
                label=self.review_part_label(name);labels[label]=labels.get(label,0)+1
            seen={}
            for name in items:
                label=self.review_part_label(name);seen[label]=seen.get(label,0)+1
                if labels[label]>1:label+=f" {seen[label]}"
                item=QListWidgetItem(label);item.setData(Qt.UserRole,name);item.setToolTip(name)
                self.parts.addItem(item)
        self.parts.setCurrentRow(0);self.parts.blockSignals(False);self.review_category="Whole vehicle";self.sync_review_categories()
    def choose_review_category(self,category):
        if self._correction_pending():return
        self.review_category=category
        matches=[self.parts.item(i) for i in range(self.parts.count()) if self.parts.item(i).flags()!=Qt.NoItemFlags and self.review_categories.get(self.parts.item(i).data(Qt.UserRole))==category]
        if not matches and category=="Doors":
            self.review_island_tabs.setCurrentIndex(1);self._sync_manual_door_tests();return
        if matches:
            for item in matches:item.setHidden(False)
            self.parts.setCurrentItem(matches[0]);self.parts.scrollToTop()
        self.sync_review_categories()
    def sync_review_categories(self):
        simple=self.control_mode=="easy" and self.smart_mode
        self.review_category_box.setVisible(simple)
        item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
        if simple and name in self.review_categories:self.review_category=self.review_categories[name]
        counts={category:sum(v==category for k,v in self.review_categories.items() if k!="@glass_all") for category in self.review_category_buttons}
        for category,button in self.review_category_buttons.items():
            button.setVisible(simple and (counts[category]>0 or category in ("Whole vehicle","Doors")))
            button.setChecked(category==self.review_category);button.setEnabled(not self._correction_pending())
            label={"Windows & glass":"Windows","Steering & interior":"Interior","Other moving parts":"Other moving","Body & other parts":"Body"}.get(category,category)
            button.setText(label+(f" ({counts[category]})" if category!="Whole vehicle" else ""))
        for i in range(self.parts.count()):
            row=self.parts.item(i)
            if simple:row.setHidden(row.flags()==Qt.NoItemFlags or self.review_categories.get(row.data(Qt.UserRole))!=self.review_category)
            else:row.setHidden(False)
        self.parts.setVisible(not simple or self.review_category!="Whole vehicle")
    def _review_compact_summary(self):
        self._update_detection_summary();self.sync_review_categories()
        item=self.parts.currentItem() if hasattr(self,"parts") else None
        name=item.data(Qt.UserRole) if item is not None else None
        if name is None:
            wheels=sum(c.get("role")=="wheel" for c in self.candidates.values());doors=sum(c.get("role")=="door" for c in self.candidates.values())
            self.review_compact_info.setText(f"Whole vehicle  ·  {wheels} wheels  ·  {doors} doors")
        else:
            c=self.candidates.get(name,{})
            role=c.get("role","Source material group");decision=self.decisions.get(name)
            moving="Movable" if decision is True else "Fixed" if decision is False else "Not yet reviewed"
            tris=c.get("triangles");detail=f" | {tris:,} triangles" if isinstance(tris,(int,np.integer)) else ""
            self.review_compact_info.setText(f"{self.review_part_label(name)}\n{moving}"+(detail if self.control_mode=="complete" else ""))
    def _set_review_hub_width(self,value):
        self.review_hub.setFixedWidth(int(value))
        if hasattr(self,"review_body"):
            layout=self.review_body.layout();layout.invalidate();layout.activate()
    def _finish_review_hub_animation(self):
        if not self._review_hub_open:self.review_hub.hide()
    def _set_review_hub_open(self,opened):
        opened=bool(opened)
        if self._review_hub_open==opened:return
        self._review_hub_open=opened
        self.review_hub_anim.stop()
        target=max(275,min(310,int(max(self.review_body.width(),1100)*.25))) if opened else 0
        start=min(self.review_hub.width() or self.review_hub.maximumWidth(),self.review_hub.maximumWidth()) if not self.review_hub.isHidden() else 0
        if opened:self.review_hub.show()
        if self.pages.currentWidget() is not self.review_page or self.control_mode=="complete":
            self._set_review_hub_width(target)
            if not opened:self.review_hub.hide()
            return
        self.review_hub_anim.setStartValue(start);self.review_hub_anim.setEndValue(target);self.review_hub_anim.start()
    def hover_review_task(self,role):
        if not self.smart_mode or self.control_mode!="easy" or self.review_hub_task is not None or self._correction_pending():return
        if role in ("addons","all_parts"):role=None
        if role==self._review_hover_role:return
        self._review_hover_role=role
        if role is None and self.review_display.currentIndex()==1:self._show_review_original()
        else:self._show_review_hub_geometry()
    def _show_review_hub_geometry(self):
        if not self.review_original or self._correction_pending():return
        self._show_review_groups()
        # Cached view-only splits avoid remeshing each pointer movement.
        if not getattr(self,"_review_hub_geometry",None):
            overview,maps=review_glass_display(self.all_parts,self.face_maps,self.review_glass_owner)
            from addon_commit import review_preview
            try:overview,maps=review_preview(self,overview,maps)
            except Exception as exc:self.review_guide.setText("Committed add-on needs review: "+str(exc))
            lights=np.full(len(self.face_owner),-1,dtype=np.int32)
            regions=getattr(self,"light_regions",[]) or getattr(self,"review_hover_light_regions",[])
            for region in regions:
                faces=np.asarray(region.get("faces",[]),dtype=np.int64)
                faces=faces[(faces>=0)&(faces<len(lights))]
                lights[faces]=self.hub_lamp_mat-1
            lamp_parts,lamp_maps=review_glass_display(overview,maps,lights)
            self._review_hub_geometry=(overview,maps,lamp_parts,lamp_maps)
        overview,maps,lamps,lamp_maps=self._review_hub_geometry
        role=self._review_hover_role
        self.view.parts,self.display_face_maps=(lamps,lamp_maps) if role=="lights" else (overview,maps)
        colours=self._easy_part_palette()
        if role:
            roles=("boot","hatch") if role=="boot" else (role,)
            names=self.review_original[4]
            colours=[(.18,.19,.23,1.)]*len(colours)
            for i,name in enumerate(names):
                detected=self.candidates.get(name,{}).get("role","")
                if detected in roles:colours[i+1]=review_colour(detected)
            for extra_role,slot in getattr(self,"addon_role_mat",{}).items():
                if extra_role in roles:colours[slot]=review_colour(extra_role)
            if role=="lights":colours[self.hub_lamp_mat]=(.98,.74,.26,1.)
        for row,col in zip(self.view.rows,colours):row["linear"]=col
        self.view.wire=False;self.view.shading_mode=0;self.view.focus=None;self.view.lines=[];self.view.update()
    def _sync_review_hub(self):
        if not hasattr(self,"review_hub"):return
        easy=self.control_mode=="easy" and self.smart_mode
        task=self.review_hub_task
        hub=easy and task is None and not self._correction_pending() and not getattr(self,"light_fit_active",False)
        canvas=easy and not hub
        self._set_review_hub_open(hub);self.review_canvas_bar.setVisible(canvas)
        self.split.show();self.review_legend.setVisible(not hub and self.smart_mode and not getattr(self,"review_original_active",False) and not getattr(self,"light_fit_active",False) and (not easy or self.review_canvas_colours.isChecked()))
        self.easy_review_bar.setVisible(canvas and not getattr(self,"addon_fit_active",False))
        if canvas:
            expanded=self.review_canvas_details.isChecked() and not getattr(self,"light_fit_active",False)
            for button in self._review_original_task_buttons:
                button.setVisible(expanded)
            if expanded:
                self.review_missing_door_button.setVisible(bool(self.missing_door_sides()) and any(c.get("role")=="door" for c in self.candidates.values()))
                self.review_bonnet_button.setVisible(any(c.get("role")=="bonnet" for c in self.candidates.values()))
                self.review_boot_button.setVisible(any(c.get("role") in ("boot","hatch") for c in self.candidates.values()))
                current=self.parts.currentItem();name=current.data(Qt.UserRole) if current else None
                self.review_correct_button.setVisible(self.candidates.get(name,{}).get("role") in ("door","steering","wheel","bonnet","hatch","boot"))
            self.review_detection_summary.hide()
        elif not easy and self.control_mode=="easy" and not getattr(self,"addon_fit_active",False):
            self.easy_review_bar.show()
            for button in self._review_original_task_buttons:button.show()
        for role,(card,title,description) in self.review_hub_cards.items():
            roles=("boot","hatch") if role=="boot" else (role,)
            names=[n for n,c in self.candidates.items() if c.get("role") in roles]
            count=len(names);confirmed=sum(n in self.decisions for n in names)
            status=(f"{len(self.candidates)} detected groups" if role=="all_parts" else f"{len(getattr(self,'_addon_placements',[]))} preview placements" if role=="addons" else (f"{len(getattr(self,'light_regions',[]))} surfaces confirmed" if getattr(self,"light_regions",[]) else "Optional — not fitted") if role=="lights" else f"{confirmed}/{count} reviewed" if count else "Not detected - inspect" if role in ("door","bonnet","boot","sliding-window candidate") else "Not detected")
            if role=="door" and self.four_door_intent():
                status=f"{4-len(self.missing_door_sides())}/4 detected · {confirmed} reviewed"
            card.setText(title+"\n"+status)
            card.setEnabled(bool(count or role in ("door","bonnet","boot","lights","addons","all_parts","sliding-window candidate")))
        item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
        role=self.candidates.get(name,{}).get("role")
        pending=self._correction_pending();light=getattr(self,"light_fit_active",False) or getattr(self,"addon_fit_active",False)
        self.review_canvas_title.setText("All Parts" if task=="all_parts" else "Add Parts" if task=="addons" else "Lights" if task=="lights" else self.review_part_label(name) if name else self.review_hub_cards[task][1] if task in self.review_hub_cards else "Review part")
        self.review_hub_back.setEnabled(getattr(self,"addon_fit_active",False) or (not pending and not light))
        self.review_canvas_next.setVisible(task in ("wheel","door","sliding-window candidate","steering"))
        self.review_canvas_next.setEnabled(not pending and not light)
        self.review_canvas_door_count.setVisible(task=="door" and not light);self.review_canvas_door_count.setEnabled(not pending and not self.trial_door_active)
        self.review_canvas_door_count.blockSignals(True);self.review_canvas_door_count.setCurrentIndex(self.door_count.currentIndex());self.review_canvas_door_count.blockSignals(False)
        if hasattr(self,"review_canvas_hinge"):
            self.review_canvas_hinge.setVisible(role=="door" and not light)
            self.review_canvas_hinge.blockSignals(True);self.review_canvas_hinge.setCurrentIndex(self.hinge_mode.currentIndex());self.review_canvas_hinge.blockSignals(False)
        self.review_canvas_test.setVisible(role in ("door","steering","bonnet","hatch","boot","sliding-window candidate") and not light);self.review_canvas_test.setEnabled(not pending)
        self.review_canvas_test.setText(("Close window" if self.glass_preview_slider.value() else "Test window") if role=="sliding-window candidate" else "Close / reset" if self.door_angle.value() else "Test motion")
        self.review_canvas_correct.setVisible(not light and (role in ("door","steering","wheel","bonnet","hatch","boot") or task in ("door","bonnet","boot") or bool(getattr(self,"review_motion_groups",{}).get(name,{}).get("manual_glass"))))
        self.review_canvas_correct.setText("Select glass surfaces" if role=="sliding-window candidate" else "Finish correction" if self.fine_edit.isChecked() else "Correct part" if role else "Find missing part")
        self.review_canvas_confirm.setVisible(not light and bool(role) and role in ("wheel","door","steering","bonnet","hatch","boot","sliding-window candidate"))
        self.review_canvas_confirm.setEnabled(not pending and self.has_review_geometry(name) and (role!="sliding-window candidate" or self._rolling_glass_supported(name)))
        self.review_canvas_confirm.setText("Mark rolling glass" if role=="sliding-window candidate" else "Confirm part")
        self.review_canvas_fixed.setVisible(not light and bool(role) and role!="wheel" and role in ("door","steering","bonnet","hatch","boot","sliding-window candidate"))
        self.review_canvas_fixed.setEnabled(not pending)
    def _review_details_toggled(self,on):
        self.review_canvas_details.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self._sync_review_hub()
    def _review_colours_toggled(self,on):
        self.review_canvas_colours.setArrowType(Qt.DownArrow if on else Qt.RightArrow)
        self._sync_review_hub()
    def open_review_task(self,role):
        if not self.smart_mode or self._correction_pending():return
        self._review_hover_role=None
        self.review_hub_task=role;self.review_canvas_details.setChecked(False);self._sync_review_hub()
        if role=="lights":self.fit_lights_review()
        elif role=="addons":
            self.open_add_parts();return
        elif role=="all_parts":
            self.choose_review_category("Whole vehicle");self.review_drawer_open=True
            self.review_island_tabs.setCurrentIndex(0);self._apply_review_layout();self._sync_review_correction_panel();return
        elif role in ("bonnet","boot"):self.open_bonnet_review(role.title())
        elif role=="sliding-window candidate" and not any(c.get("role")==role for c in self.candidates.values()):self.deselect();self.review_guide.setText("No safely separable side-door glass found. Windscreen and quarter glass stay fixed. You can skip this task.")
        else:self.review_focus_role(role)
        # Use the large viewport until precision controls are explicitly requested;
        # a missing part's test and Lights must retain their existing inspector.
        selected=self.parts.currentItem();name=selected.data(Qt.UserRole) if selected else None
        if role!="lights" and self.candidates.get(name,{}).get("role") in (role,"hatch" if role=="boot" else role):
            self.review_drawer_open=False;self._apply_review_layout()
        self._sync_review_hub()
    def open_fit_steering(self):
        from addon_commit import STEERING_REPLACEMENT_ENABLED
        if not STEERING_REPLACEMENT_ENABLED:return
        fit=self.fit_dialog
        if fit is None or not fit.ready or not fit.source_confirmed or fit.source_wheels is None:return
        if getattr(fit,"_steering_alignment_approval",None)!=fit._steering_alignment_key():
            fit.easy_fit_guidance.setText("Confirm donor and wheel alignment before fitting the new steering wheel.");return
        if getattr(self,"_fit_steering_panel",None) is not None:return
        try:
            from addon_parts_ui import AddonPartsPanel,FitSteeringDraft
            fit.vehicle_button.setChecked(False);fit.fit_island_collapsed=False;fit.sync_fit_island()
            self._fit_steering_occupants=fit.show_occupants.isChecked();fit.show_occupants.setChecked(True);fit.refresh()
            self._fit_steering_draft=FitSteeringDraft(fit)
            def confirm(record):
                result=self.confirm_addon_placement(record)
                if result:self.close_fit_steering()
                return result
            panel=AddonPartsPanel(self,fit.fit_tabs,on_preview=self._fit_steering_draft.preview,on_confirm=confirm,on_clear=self._fit_steering_draft.clear,on_cancel=self.close_fit_steering,on_remove=self.remove_addon_placement,allowed_categories={"steering"})
            self._fit_steering_panel=panel;self._fit_steering_tab=fit.fit_tabs.currentIndex();idx=fit.fit_tabs.addTab(panel,"Donor steering")
            self._fit_steering_tabs=[fit.fit_tabs.isTabEnabled(i) for i in range(idx)]
            for i in range(idx):fit.fit_tabs.setTabEnabled(i,False)
            fit.fit_tabs.setCurrentIndex(idx)
            widgets=[*self.step_buttons,self.easy_mode_button,self.complete_mode_button,*fit.easy_fit_buttons,*fit.fit_island_tabs,fit.fit_next_action,fit.paint_next,fit.vehicle_button,fit.fit_island_toggle,fit.steering_fit_ack,fit.steering_addon_button,fit.steering_complete_ack,fit.steering_complete_button]
            self._fit_steering_locked=[(w,w.isEnabled()) for w in widgets]
            for w,_ in self._fit_steering_locked:w.setEnabled(False)
            fit.easy_fit_guidance.setText("Choose a steering wheel. Amber hand guides and the verified donor grip remain fixed; adjust, then confirm.")
        except Exception as exc:self.error(exc)
    def close_fit_steering(self):
        fit=self.fit_dialog;panel=getattr(self,"_fit_steering_panel",None)
        if fit is None or panel is None:return
        self._fit_steering_panel=None;self._fit_steering_draft.clear();self._fit_steering_draft=None
        idx=fit.fit_tabs.indexOf(panel)
        if idx>=0:fit.fit_tabs.removeTab(idx)
        panel.deleteLater()
        for i,enabled in enumerate(self._fit_steering_tabs):fit.fit_tabs.setTabEnabled(i,enabled)
        for w,enabled in self._fit_steering_locked:w.setEnabled(enabled)
        fit.fit_tabs.setCurrentIndex(self._fit_steering_tab);fit.show_occupants.setChecked(self._fit_steering_occupants)
        fit.refresh()
    def open_add_parts(self):
        if not self.smart_mode or self._correction_pending() or not self.review_original:
            if self.review_hub_task=="addons" and not self._correction_pending():self.return_review_hub()
            return
        self._addon_locked=[];self._addon_draft=None;self._addon_panel=None
        self._addon_header_state=(self.review_header.text(),self.workflow.isHidden(),self.formats.isHidden())
        try:
            from addon_parts_ui import AddonPartsPanel,ViewportDraft
            self.review_display.blockSignals(True);self.review_display.setCurrentIndex(0);self.review_display.blockSignals(False)
            self.deselect();self._show_review_groups()
            # Drafts always start from authoritative original review geometry,
            # not a previously committed display-only assembly.
            self.view.parts,self.display_face_maps=review_glass_display(self.all_parts,self.face_maps,self.review_glass_owner)
            self._addon_draft=ViewportDraft(self);self.addon_fit_active=True;self.review_drawer_open=False
            locked=[self.review_canvas_details,self.review_canvas_colours,*self.step_buttons,*self.review_role_buttons.values(),self.review_bonnet_button,self.review_boot_button,self.review_missing_door_button,self.fit_lights_button,self.review_display,self.review_drawer_button,self.review_material_button,self.review_advanced_button,self.easy_mode_button,self.complete_mode_button]
            self._addon_locked=[(w,w.isEnabled()) for w in locked]
            for w,_ in self._addon_locked:w.setEnabled(False)
            panel=AddonPartsPanel(self,self.review_addon_sidebar,on_preview=self._addon_draft.preview,on_confirm=self.confirm_addon_placement,on_clear=self._addon_draft.clear,on_cancel=self.finish_add_parts,on_remove=self.remove_addon_placement)
            self._addon_panel=panel;self.review_addon_sidebar_layout.addWidget(panel)
            panel.show();self.review_addon_sidebar.show();self.review_viewport.set_fit_island(False)
            self.review_header.setText("Vehicle preparation");self.workflow.hide();self.formats.hide()
            self._sync_review_hub()
        except Exception as exc:
            self.finish_add_parts();self.error(exc)
    def move_addon_axis(self,axis,delta):
        panel=getattr(self,"_addon_panel",None)
        if getattr(self,"addon_fit_active",False) and panel is not None:panel.move_gizmo_axis(axis,delta)
    def rotate_addon_axis(self,axis,degrees):
        panel=getattr(self,"_addon_panel",None)
        if getattr(self,"addon_fit_active",False) and panel is not None:panel.rotate_gizmo_axis(axis,degrees)
    def finish_addon_axis(self):
        panel=getattr(self,"_addon_panel",None)
        if getattr(self,"addon_fit_active",False) and panel is not None:panel.finish_gizmo_axis()
    def confirm_addon_placement(self,record):
        from addon_commit import COMMITTED_KINDS,snapshot,merge,STEERING_REPLACEMENT_ENABLED
        if record.get("category")=="steering" and not STEERING_REPLACEMENT_ENABLED:return False
        if record["category"] in COMMITTED_KINDS and (record["category"]!="steering" or (record.get("donor_guided") and getattr(self,"_fit_steering_panel",None) is not None)):
            new=snapshot(self,record,DATA/"temp"/"committed-addons")
            self._addon_placements=merge(self._addon_placements,new);self._review_hub_geometry=None
            save_review(self.current,{"addon_placements":self._addon_placements})
            self._install_signature=None;self.invalidate_runtime_package()
            self._sync_review_hub();return True
        # Steering/spoiler remain preview-only until their ownership is verified.
        records=self._addon_placements
        key=(record["asset_path"],record["category"],record.get("scope"))
        records[:]=[r for r in records if (r["asset_path"],r["category"],r.get("scope"))!=key]
        records.append(record);self._sync_review_hub();return False
    def remove_addon_placement(self,category,corners):
        self._addon_placements=[r for r in self._addon_placements if not (r.get("category")==category and (not corners or (r.get("asset_sha256") if category=="custom" else r.get("corner")) in corners))];self._review_hub_geometry=None
        save_review(self.current,{"addon_placements":self._addon_placements})
        self._install_signature=None;self.invalidate_runtime_package();self._sync_review_hub()
    def finish_add_parts(self):
        # Always unwind the edit context, even if stale add-on assets cannot
        # be rendered or sidebar creation only partially completed.
        if not getattr(self,"addon_fit_active",False) and self.review_hub_task!="addons":return
        draft=getattr(self,"_addon_draft",None);problem=None
        try:
            if draft is not None:draft.clear()
        except Exception as exc:
            problem=exc
            if self.review_original:
                self.view.parts,self.display_face_maps=review_glass_display(self.all_parts,self.face_maps,self.review_glass_owner)
                self.view.addon_gizmo=None;self.view.addon_drag=None;self.view.update()
        finally:
            self.addon_fit_active=False;self._addon_draft=None
            panel=getattr(self,"_addon_panel",None);self._addon_panel=None
            if panel is not None:self.review_addon_sidebar_layout.removeWidget(panel);panel.hide();panel.deleteLater()
            # An exception during QWidget construction can leave a child
            # that was never added to the layout. Do not keep stale panels.
            for child in self.review_addon_sidebar.findChildren(QWidget,options=Qt.FindDirectChildrenOnly):
                if child is not panel:child.hide();child.deleteLater()
            self.review_addon_sidebar.hide()
            if hasattr(self,"_addon_header_state"):
                previous,workflow_hidden,formats_hidden=self._addon_header_state
                self.review_header.setText(previous);self.workflow.setVisible(not workflow_hidden);self.formats.setVisible(not formats_hidden);del self._addon_header_state
            self.review_island_tabs.setCurrentIndex(0)
            for w,enabled in getattr(self,"_addon_locked",[]):w.setEnabled(enabled)
            self._addon_locked=[]
        self.review_drawer_open=False;self.return_review_hub()
        if problem:self.review_guide.setText("Add Parts closed; a previously saved add-on could not be rendered: "+str(problem))
    def next_review_task_part(self):
        task=self.review_hub_task
        if task in ("wheel","door","sliding-window candidate","steering"):self.open_review_task(task)
    def return_review_hub(self):
        if getattr(self,"addon_fit_active",False):return self.finish_add_parts()
        if self._correction_pending() or getattr(self,"light_fit_active",False):return
        self.cancel_geometry_delete();self.review_hub_task=None;self._review_hover_role=None
        self.review_canvas_details.setChecked(False);self.review_drawer_open=False
        self.review_display.blockSignals(True);self.review_display.setCurrentIndex(0);self.review_display.blockSignals(False)
        self.deselect();self._show_review_hub_geometry();self._apply_review_layout();self._sync_review_hub()
    def toggle_review_motion_preview(self):
        item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
        if self.candidates.get(name,{}).get("role")=="sliding-window candidate":
            self.glass_preview_slider.setValue(0 if self.glass_preview_slider.value() else 100);self._sync_review_hub()
        else:self.door_angle.setValue(0 if self.door_angle.value() else 100)
    def open_review_task_precision(self):
        item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
        if self.review_motion_groups.get(name,{}).get("manual_glass"):
            self.review_drawer_open=True;self._apply_review_layout();self.review_island_tabs.setCurrentIndex(0);self.begin_manual_glass();return
        if self.candidates.get(name,{}).get("role")=="wheel":
            self.correct_selected_review_part();self._sync_review_hub();return
        if self.candidates.get(name,{}).get("role") in ("door","steering","bonnet","hatch","boot"):
            self.correct_selected_review_part();self._sync_review_hub();return
        if self.review_hub_task=="door":self.open_missing_door_tests()
        elif self.review_hub_task in ("bonnet","boot"):self.open_bonnet_review(self.review_hub_task.title())
    def confirm_review_task_part(self,movable):
        if self._correction_pending() or getattr(self,"light_fit_active",False):return
        item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
        role=self.candidates.get(name,{}).get("role")
        if role=="sliding-window candidate":
            if movable and not self._rolling_glass_supported(name):return
            self.set_glass_review(movable)
        elif role in ("wheel","door","steering","bonnet","hatch","boot"):
            if movable and not self.has_review_geometry(name):self.review_guide.setText("No geometry in this candidate. Keep fixed.");return
            self.movable.blockSignals(True);self.movable.setChecked(bool(movable));self.movable.blockSignals(False);self.review(bool(movable))
        else:return
        self.return_review_hub()
    def toggle_review_drawer(self,on):
        if getattr(self,"addon_fit_active",False):
            self.review_guide.setText("Cancel the Add Parts preview before closing this panel.");return
        if getattr(self,"light_fit_active",False):
            self.review_guide.setText("Confirm or cancel the light surfaces before closing the Lights tab.");return
        if self.control_mode=="complete":return
        if not on and self.review_hub_task=="all_parts" and not self._correction_pending():return self.return_review_hub()
        if not on and self._correction_pending():
            on=True;self.review_guide.setText("Finish or cancel the active correction before closing this panel.")
        self.review_drawer_open=bool(on)
        if on and not self._correction_pending():self.review_island_tabs.setCurrentIndex(0)
        self._apply_review_layout();self._sync_review_correction_panel()
    def _apply_review_layout(self):
        if getattr(self,"addon_fit_active",False):
            self.review_viewport.set_fit_island(False);return
        if getattr(self,"light_fit_active",False):
            self.review_viewport.set_fit_island(True);return
        advanced=self.control_mode=="complete";pending=self._correction_pending()
        total=max(650,self.split.width())
        previous=getattr(self,"_review_layout_mode",None);transition=previous!=self.control_mode
        self._review_layout_mode=self.control_mode
        if advanced:
            self.review_viewport.set_fit_island(False)
            if self.left_panel.parentWidget() is not self.split:
                self.review_parts_tab_layout.removeWidget(self.left_panel);self.split.insertWidget(0,self.left_panel)
            if self.right_panel.parentWidget() is not self.split:
                self.review_parts_tab_layout.removeWidget(self.right_panel);self.split.addWidget(self.right_panel)
            if hasattr(self,"trial_door_panel") and self.review_right_layout.indexOf(self.trial_door_panel)<0:self.review_right_layout.addWidget(self.trial_door_panel)
            if self.review_right_layout.indexOf(self.piece_action_footer)<0:self.review_right_layout.addWidget(self.piece_action_footer)
            if self.review_right_layout.indexOf(self.door_test)<0:
                self.review_door_layout.removeWidget(self.door_test);self.review_right_layout.insertWidget(self.review_door_original_index,self.door_test)
            self.review_door_guard.scroll=self.right_panel
            self.right_panel.setMinimumWidth(245);self.right_panel.setMinimumHeight(0);self.right_panel.setMaximumHeight(16777215);self.right_panel.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Expanding);self.left_panel.setMinimumWidth(210);self.parts.setMinimumHeight(105);self.parts.setMaximumHeight(16777215);self.review_camera_help.show();self.review_advanced_button.hide();self.review_list_title.setText("Parts / material groups")
            self.review_inspector_title.setText("INSPECTOR");self.review_compact_info.hide();self.details.show();self.right_panel.show();self.left_panel.show()
            self.split.setStretchFactor(0,0);self.split.setStretchFactor(1,1);self.split.setStretchFactor(2,0)
            self.split.setCollapsible(0,True);self.split.setCollapsible(1,False);self.split.setCollapsible(2,True)
            self.review_viewport.show()
            self.split.setSizes([min(270,total//4),max(270,total-630),330])
            for b in (self.left_btn,self.right_btn):b.blockSignals(True);b.setChecked(True);b.blockSignals(False);b.show()
            self.review_drawer_button.hide()
        else:
            if self.review_parts_tab_layout.indexOf(self.left_panel)!=0:
                self.review_parts_tab_layout.removeWidget(self.left_panel);self.review_parts_tab_layout.insertWidget(0,self.left_panel,1)
            if self.review_parts_tab_layout.indexOf(self.right_panel)!=1:
                self.review_parts_tab_layout.removeWidget(self.right_panel);self.review_parts_tab_layout.insertWidget(1,self.right_panel,0)
            self.review_parts_tab_layout.setStretch(0,1);self.review_parts_tab_layout.setStretch(1,0)
            # A collapsed advanced splitter pane must not leave the only
            # remaining viewport at width zero on the Easy return.
            if self.split.count()==1:
                self.split.setStretchFactor(0,1);self.split.setCollapsible(0,False);self.review_viewport.show()
                if transition:self.split.setSizes([max(1,self.split.width())])
            if self.review_door_layout.indexOf(self.door_test)<0:
                self.review_right_layout.removeWidget(self.door_test);self.review_door_layout.insertWidget(0,self.door_test)
            self.review_door_guard.scroll=self.review_door_scroll
            if hasattr(self,"trial_door_panel") and self.review_island_tabs.widget(1).layout().indexOf(self.trial_door_panel)<0:self.review_island_tabs.widget(1).layout().insertWidget(2,self.trial_door_panel)
            if self.review_island_tabs.widget(1).layout().indexOf(self.piece_action_footer)<0:self.review_island_tabs.widget(1).layout().addWidget(self.piece_action_footer)
            self.left_panel.setMinimumWidth(0);self.right_panel.setMinimumWidth(0);self.right_panel.setMinimumHeight(0);self.right_panel.setMaximumHeight(16777215);self.right_panel.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Preferred);self.parts.setMinimumHeight(100);self.parts.setMaximumHeight(16777215);self.review_camera_help.hide();self.review_advanced_button.show();self.review_list_title.setText("Choose a part")
            self.review_inspector_title.setText("SELECTED PART");self.review_compact_info.show();self.details.hide();self.right_panel.show();self.left_panel.show()
            self.left_btn.hide();self.right_btn.hide();self.review_drawer_button.show()
            if transition and previous=="complete":
                item=self.parts.currentItem();name=item.data(Qt.UserRole) if item is not None else None
                # Return to a useful inspector for the selected group; never
                # let a hidden tab from Complete strand the Easy island.
                if name not in (None,"Other geometry"):self.review_drawer_open=True
                role=self.candidates.get(name,{}).get("role")
                self.review_island_tabs.setCurrentIndex(1 if pending or role in ("door","steering","bonnet","hatch","boot") else 0)
            visible=self.review_drawer_open or pending or self.review_hub_task=="all_parts"
            self.review_viewport.set_fit_island(visible)
            if pending:self.review_island_tabs.setCurrentIndex(1)
            self.review_drawer_button.blockSignals(True);self.review_drawer_button.setChecked(visible);self.review_drawer_button.setText("Close parts panel" if visible else "Find missing or misidentified parts");self.review_drawer_button.blockSignals(False)
        self._review_compact_summary();self.sync_review_inspector()
        self._sync_review_hub() if hasattr(self,"review_hub") else None;self.sync_geometry_edit_controls()
        if transition:
            for scroll in (self.right_panel,self.review_door_scroll):scroll.verticalScrollBar().setValue(0);scroll.horizontalScrollBar().setValue(0)
            QTimer.singleShot(0,self._settle_review_layout)
    def _settle_review_layout(self):
        if getattr(self,"addon_fit_active",False):self.review_viewport.set_fit_island(False);return
        # Re-evaluate only after deferred Qt parenting/layout events settle.
        # A rapid second mode switch must not revive the wrong island.
        if self.control_mode=="complete" and not getattr(self,"light_fit_active",False):
            self.review_viewport.set_fit_island(False);return
        self.review_parts_tab_layout.invalidate();self.review_parts_tab_layout.activate()
        tab=self.review_island_tabs.widget(self.review_island_tabs.currentIndex())
        if tab is not None and tab.layout() is not None:tab.layout().invalidate();tab.layout().activate()
        self.review_viewport.set_fit_island(bool(self.review_drawer_open or self.review_hub_task=="all_parts" or self._correction_pending() or getattr(self,"light_fit_active",False)))
    def sync_review_inspector(self):
        advanced=self.control_mode=="complete";item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
        role=self.candidates.get(name,{}).get("role")
        actual=bool(name and name not in ("@glass_all","Other geometry"))
        glass=role=="sliding-window candidate"
        self.review_motion_label.setVisible(not glass and (advanced or (actual and not self.smart_mode)))
        self.motion.setVisible(not glass and (advanced or (actual and not self.smart_mode)))
        self.movable.setVisible(not glass and (advanced or actual))
        self.glass_review_controls.setVisible(glass)
        if glass:
            supported=self._rolling_glass_supported(name)
            self.glass_mark_movable.setEnabled(supported and not self._correction_pending())
            self.glass_mark_fixed.setEnabled(not self._correction_pending())
            self.glass_select_button.setVisible(bool(getattr(self,"review_motion_groups",{}).get(name,{}).get("manual_glass")));self.glass_select_button.setEnabled(not self._correction_pending());self.glass_preview_slider.setEnabled(not self._correction_pending())
            self.glass_review_hint.setText("Only confirm glass that rolls down inside this front door. The matched door must be movable; Coquette is the currently calibrated donor." if supported else "Rear door glass is detected for inspection but not calibrated for motion yet. Keep it fixed.")
        self.review_precision.setVisible(advanced and not glass)
        self.isolation.setVisible(advanced or actual)
        self.review_motion_shortcut.setVisible(not advanced and role in ("door","steering","bonnet","hatch","boot"))
        self.review_motion_shortcut.setText("Review steering motion" if role=="steering" else "Review "+self.review_part_label(name).lower())
        self.review_door_help.setVisible(role not in ("door","steering","bonnet","hatch","boot"))
        if not advanced:
            height=(420 if getattr(self,"_glass_edit_active",False) else 300) if glass else 220 if actual and not self.smart_mode else 174 if actual and role in ("door","steering","bonnet","hatch","boot") else 130 if actual else 82
            self.right_panel.setFixedHeight(height)
        else:
            self.right_panel.setMinimumHeight(0);self.right_panel.setMaximumHeight(16777215)
    def correct_selected_review_part(self):
        item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
        role=self.candidates.get(name,{}).get("role")
        if not self.smart_mode or role not in ("door","steering","wheel","bonnet","hatch","boot"):return
        if self.fine_edit.isChecked():
            if self.view.cut_stage or self.plane_active or self.box_active:
                self.review_guide.setText("Finish or cancel the active cut before leaving correction mode.");return
            self.fine_edit.setChecked(False)
            if role in ("door","steering","bonnet","hatch","boot"):
                self.movable.blockSignals(True);self.movable.setChecked(self.decisions.get(name) is True);self.movable.blockSignals(False)
            self.review_guide.setText("Correction finished. Test motion and explicitly Confirm part to make it movable.");return
        if self._correction_pending():return
        self.toggle_review_drawer(True)
        self.parts.scrollToItem(item)
        if role in ("door","steering","wheel","bonnet","hatch","boot"):
            self.review_island_tabs.setCurrentIndex(1)
            self.fine_edit.setChecked(True)
            self.review_guide.setText("Correcting "+self.review_part_label(name)+". Click geometry to highlight it, then Add or Remove. Undo reverses the last saved change. Finish correction when done.")
            self.fine_hint.setText("Click geometry to highlight it. Add includes it in this part; Remove returns it to the fixed body. Use Single triangle or Cut region for attached pieces.")
            QTimer.singleShot(0,lambda:(self.right_panel if self.control_mode=="complete" else self.review_door_scroll).ensureWidgetVisible(self.fine_edit,8,28))
        else:
            self.review_guide.setText("Check the selected wheel group. Review its moving status and inspect source groups if geometry was missed.")
            QTimer.singleShot(0,lambda:self.right_panel.ensureWidgetVisible(self.movable,8,20))
        self._sync_review_correction_panel()
    def _sync_review_correction_panel(self):
        if getattr(self,"light_fit_active",False) or getattr(self,"addon_fit_active",False):return
        advanced=self.control_mode=="complete";pending=self._correction_pending()
        if pending and not advanced and not self.review_drawer_open:
            self.review_drawer_open=True;self._apply_review_layout()
        item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
        role=self.candidates.get(name,{}).get("role")
        editable=self.smart_mode and role in ("door","steering","wheel","bonnet","hatch","boot")
        # A selected moving part always exposes correction in Easy mode.
        # Reparenting the panel between layouts can hide its widgets; sync explicitly.
        self.door_test.setVisible(role in ("door","steering","bonnet","hatch","boot"))
        self.correction_tools.setVisible(editable)
        self.fix_part_button.hide()
        self.fine_edit.setVisible(editable)
        part=review_part_label(role)
        self.fine_edit.setText("Edit "+part+" pieces")
        self.add_piece.setText("Add to "+part+" (yellow)");self.remove_piece.setText("Remove from "+part+" (cyan)")
        editing=self.fine_edit.isChecked() and editable
        self.selection_tools.setVisible(editing)
        self.correction_heading.setVisible(editing)
        self.correction_heading.setText("Correcting "+self.review_part_label(name)+"\nYellow: add to part · Cyan: remove from part")
        self.review_legend.setVisible(self.smart_mode and not getattr(self,"review_original_active",False) and not getattr(self,"light_fit_active",False))
        self.view.selection_edit_active=editing or getattr(self,"_glass_edit_active",False) or getattr(self,"geometry_delete_active",False)
        self.undo_selection_button.setEnabled(editing and bool(self.selection_history) and not self.view.cut_stage)
        self.fine_granularity.hide()
        for index,button in self.selection_tool_buttons.items():
            button.setChecked(index==self.fine_granularity.currentIndex());button.setEnabled(not self.view.cut_stage)
        patch=editing and self.fine_granularity.currentIndex()==3
        self.fine_multiple.setEnabled(not self.view.cut_stage);self.fine_radius.setVisible(patch);self.fine_accumulate.hide();self.fine_clear.setVisible(editing and (patch or self.fine_multiple.isChecked()))
        self.fine_hint.setVisible(advanced or editing)
        self.piece_action_footer.setVisible(editable and (editing or bool(self.fine_history) or bool(self.view.cut_stage)))
        self.add_piece.show();self.remove_piece.show();self.undo_piece.show();self.transfer_piece.setVisible(editing and role in ("door","bonnet","boot","hatch","wheel"));self.transfer_group_btn.setVisible(editing and role in ("door","bonnet","boot","hatch"))
        self.review_display.setEnabled(not pending);self.review_material_button.setText("Source materials" if self.smart_mode else "Detected parts");self.review_material_button.setEnabled(not pending);self.review_advanced_button.setEnabled(not pending or advanced);self._review_compact_summary();self.sync_review_inspector()
        for role,b in getattr(self,"review_role_buttons",{}).items():
            found=any(c.get("role")==role for c in self.candidates.values())
            b.setEnabled(not pending and self.smart_mode and (found or role in ("door","sliding-window candidate")))
            if role=="sliding-window candidate":
                count=sum(c.get("role")==role for c in self.candidates.values())
                b.setText(f"Review glass ({count})" if count else "Review glass")
                b.setToolTip("Review only rolling side-door glass. Unreviewed glass is never auto-approved." if count else "No sliding door-glass candidates were detected.")
            if role=="door":
                count=sum(c.get("role")=="door" for c in self.candidates.values())
                b.setText("2 Review doors" if count>=2 else "2 Review door" if count else "2 Test doors")
                self.review_missing_door_button.setVisible(self.smart_mode and count>0 and bool(self.missing_door_sides()))
                self.review_missing_door_button.setEnabled(not pending)

        self._sync_manual_door_tests()
        if hasattr(self,"review_original_button"):self.review_original_button.setEnabled(not pending and self.smart_mode)
        if hasattr(self,"review_correct_button"):
            item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
            role=self.candidates.get(name,{}).get("role")
            self.review_correct_button.setVisible(not advanced and self.smart_mode and role in ("door","steering","wheel","bonnet","hatch","boot"))
            editing=self.fine_edit.isChecked() and role in ("door","steering","wheel","bonnet","hatch","boot")
            self.review_correct_button.setEnabled(not pending or editing)
            self.review_correct_button.setText("Finish correction" if editing else {"door":"Correct this door","steering":"Correct steering wheel","wheel":"Correct this wheel"}.get(role,"Correct part"))
            self.review_island_correct.setText("Finish correction" if editing else "Correct this door" if role=="door" else "Correct steering wheel" if role=="steering" else "Correct this wheel" if role=="wheel" else "Correct this bonnet" if role=="bonnet" else "Correct this panel" if role in ("hatch","boot") else "Select a door to correct")
            self.review_island_correct.setEnabled(self.smart_mode and role in ("door","steering","wheel","bonnet","hatch","boot") and (not pending or editing))
            self.review_island_correct.setVisible(role in ("door","steering","wheel","bonnet","hatch","boot"))
        self._sync_review_hub() if hasattr(self,"review_hub") else None;self.sync_geometry_edit_controls()
    def sync_review_view_controls(self,*_):
        if not hasattr(self,"review_eye"):return
        expanded=self.review_eye.isChecked();advanced=self.control_mode=="complete"
        self.review_display.move(68,23);self.review_display.setVisible(expanded and not advanced)
        self.review_camera_card.move(68,23 if advanced else 65);self.review_camera_card.setVisible(expanded)
        self.review_eye.raise_()
        if expanded:self.review_display.raise_();self.review_camera_card.raise_()
    def set_control_mode(self,mode):
        """Presentation only. No geometry, donor, paint, review or export state changes."""
        if mode not in ("easy","complete"):return
        if getattr(self,"_fit_steering_panel",None) is not None:return
        if getattr(self,"addon_fit_active",False):
            self.review_guide.setText("Cancel the Add Parts preview before changing control mode.");return
        if getattr(self,"light_fit_active",False):
            self.review_guide.setText("Confirm or cancel Lights before changing control mode.");return
        self.control_mode=mode;advanced=mode=="complete"
        self.resource_tools_button.setVisible(advanced)
        self.easy_mode_button.setChecked(not advanced);self.complete_mode_button.setChecked(advanced)
        for w in (self.islands_btn,self.lod,self.technical,self.review_precision,self.export_btn,self.mode,self.door_count,self.smart_btn,self.fit_btn):w.setVisible(advanced)
        self.sync_review_view_controls()
        self.details.setMaximumHeight(16777215 if advanced else 132)
        self._apply_review_layout();self._sync_review_correction_panel()
        self.easy_review_bar.setVisible(not advanced);self._sync_review_hub()
        if self.smart_mode and self.parts.currentRow()==0 and not self._correction_pending():
            if advanced:
                self._show_review_groups();self.view.wire=False
                self.view.parts,self.display_face_maps=review_glass_display(self.all_parts,self.face_maps,self.review_glass_owner)
                for row,c in zip(self.view.rows,self._review_display_palette()):row["linear"]=c
                self.view.update()
            else:self._show_easy_review()
        self.install_advanced.setChecked(advanced)
        self.easy_build.setVisible(not advanced);self.easy_build_hint.setVisible(not advanced);self.sync_install_actions()
        if self.fit_dialog is not None:self.fit_dialog.apply_control_mode(mode)
    def sync_install_actions(self,*_):
        if not hasattr(self,"make_installer"):return
        package=bool(self.package_path and Path(self.package_path).is_dir())
        runner=Path(self.runner_select.currentText())
        installed=bool(self.install_exe and Path(self.install_exe)==runner and runner.is_file())
        self.make_installer.setVisible(True);self.make_installer.setEnabled(package and runner.is_file() and not installed)
        self.open_installer.setEnabled(installed);self.open_installer.hide();self.uninstall_vehicle.setVisible(installed);self.uninstall_vehicle.setEnabled(installed)
        self.install_stage_label.setText("Package built  /  Car installed" if installed else "Package built  /  Install car" if package else "1  Build package  /  2  Install car")
        self.easy_build.setText("Installed" if installed else "Export && Install");self.easy_build.setVisible(not package and self.control_mode!="complete");self.make_installer.setVisible(package and not installed)
        self.easy_build_hint.setText("Installed successfully. Close this panel to return to Paint." if installed else ("Package ready. Name the car, select the runner, then click Install car." if runner.is_file() else "Package ready. Choose a compatible runner executable first.") if package else "")
        self.easy_build_hint.setVisible(bool(self.easy_build_hint.text()) and self.control_mode!="complete")
    def invalidate_runtime_package(self,*_):
        if getattr(self,"package_path",None) is not None:
            self.package_path=None;self.native_path=None;self.fitted_path=None;self.install_exe=None
            self.export_result.setText("Wheel runtime choice changed. Build a new package before installing; previously installed cars were not removed.")
            self.sync_install_actions()
    def export_install_action(self):
        self.build_easy_package()
        # Native or chosen-runner failure cannot undo the automatic GLB save.
        # Installation remains the normal explicit confirmation, never silent.
        if self.package_path is not None and Path(self.runner_select.currentText()).is_file():
            self.install_runner()
    def _close_vise_prompt(self):
        prompt=getattr(self,"_vise_prompt",None)
        if prompt is not None:
            self._vise_prompt=None;prompt.dismiss()
    def _ensure_vise(self,resume):
        from vise_preflight_ui import assess,apply_verified,RuntimePrompt,display_details
        runner=Path(self.runner_select.currentText())
        result=assess(runner)
        if result["status"]=="healthy":return True
        if result["status"]=="unsupported":
            self.export_result.setText(display_details(result));return False
        if getattr(self,"_vise_prompt",None) is not None:return False
        host=self._install_sheet
        if host is None:
            self.open_install_sheet();host=self._install_sheet
        if host is None:return False
        def cancel():
            self._close_vise_prompt()
            self.export_result.setText("VISE setup cancelled. Your fitted GLB remains saved.")
        def proceed():
            if result.get("repair_available") is not True:return
            if Path(self.runner_select.currentText())!=runner:
                cancel();self.export_result.setText("Runner selection changed. Check VISE again.");return
            self._close_vise_prompt()
            try:
                load_with_progress(self,"Installing or repairing the verified VISE runtime...",lambda:apply_verified(runner,result))
                after=assess(runner)
                if after.get("status")!="healthy":raise ValueError("VISE did not pass the post-install compatibility check.")
                self.export_result.setText("VISE compatibility verified.");resume()
            except Exception as exc:self.error(exc)
        self._vise_prompt=RuntimePrompt(host,result,proceed,cancel);return False
    def _resume_after_runtime(self):
        self.build_easy_package(resume=True)
        if self.package_path is not None and Path(self.runner_select.currentText()).is_file():self.install_runner()
    def build_easy_package(self,resume=False):
        if self._building_easy:return
        f=self.fit_dialog
        if f is None or not f.ready or not f.source_confirmed:return
        self._building_easy=True;self.easy_build.setEnabled(False)
        try:
            # The existing handlers catch failures; only proceed if each
            # stage produced its own output. Never install automatically.
            if not resume:
                self.fitted_path=None;self.native_path=None;self.package_path=None;self.install_exe=None
                for b in (self.make_props,self.make_package,self.make_installer,self.open_installer,self.uninstall_vehicle):b.setEnabled(False)
                self.guided_glb()
            if self.fitted_path is None or not Path(self.fitted_path).is_file():return
            if not self._ensure_vise(self._resume_after_runtime):return
            self.guided_native()
            if self.native_path is None or not (Path(self.native_path)/"props"/"report.json").is_file():return
            self.guided_package()
            if self.package_path is None or not Path(self.package_path).is_dir():return
            self.easy_build_hint.setText("Package ready. Name your car, choose a runner and install when ready.")
        finally:
            self._building_easy=False;self.easy_build.setEnabled(True);self.sync_install_actions()
    def navigate_step(self,step):
        if getattr(self,"_fit_steering_panel",None) is not None:
            self.fit_dialog.easy_fit_guidance.setText("Confirm or cancel the donor steering preview first.");return
        if getattr(self,"_install_sheet",None) is not None:self.close_install_sheet()
        if getattr(self,"_import_preview",None) is not None:
            if step==0:self.close_import_preview()
            return
        if getattr(self,"addon_fit_active",False):
            self.review_guide.setText("Cancel Add Parts before changing steps.");return
        if getattr(self,"light_fit_active",False):
            self.review_guide.setText("Confirm or cancel the Lights tab before changing steps.");return
        gallery=getattr(self,"starter_gallery",None)
        if gallery is not None and self.pages.currentWidget() is gallery:
            if step==3:return
            if step==4:return gallery.open_selected()
            if sav_message(self,"Already fitted vehicle","This ready-made car already has a saved fit. Go back and change the model or alignment?",kind="question")!=QMessageBox.Yes:return
            if step==0:return self.return_from_starter_gallery()
            if gallery.selected>=0:return self.open_starter_paint(gallery.rows[gallery.selected],gallery.paint_record(),target="review" if step==1 else "fit")
        if step==3 and getattr(self,"starter_gallery_export_active",False) and gallery is not None:
            self.pages.setCurrentWidget(gallery);self.set_step(3);return
        self.starter_gallery_export_active=False
        return (self.choose,self.show_review,self.fit_donor,self.show_paint,self.finish_fit)[step]()
    def set_step(self,step):
        if step!=1 and getattr(self,"geometry_delete_active",False):self.cancel_geometry_delete()
        self.step=step
        self.statusBar().clearMessage();self.statusBar().hide()
        for i,b in enumerate(self.step_buttons):
            b.setStyleSheet("background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #ae62de,stop:1 #5c2b89);color:white;font-weight:bold" if i==step else "")
            b.setEnabled(i==0 or (self.source is not None and i<3) or (i>=3 and self.fit_dialog is not None and self.fit_dialog.ready))
        self.step_note.setText(("Choose a vehicle","Review moving parts","Fit to a donor","Paint workspace","Export / install")[step])
        gallery=getattr(self,"starter_gallery",None)
        if gallery is not None and self.pages.currentWidget() is gallery:
            for button in self.step_buttons:button.setEnabled(True)
            self.step_note.setText("Ready-made cars | Paint & finish")
    def _easy_part_palette(self):
        # Display-only colours: retain exact group material IDs and triangle ownership.
        static=(.32,.34,.38,1.)
        roles={"wheel","door","steering","bonnet","hatch","sun visor","mirror","wiper","pedal","aero panel","moving mechanism"}
        names=self.review_original[4] if self.review_original else []
        return [static]+[review_colour(self.candidates.get(name,{}).get("role","")) if self.decisions.get(name,self.candidates.get(name,{}).get("role") in roles or self.candidates.get(name,{}).get("role")=="sliding-window candidate") else static for name in names]+self.base_palette[len(names)+1:]
    def _review_display_palette(self):
        if not self.smart_mode:return self.base_palette
        if self.control_mode=="easy" and self.review_display.currentIndex()!=2:return self._easy_part_palette()
        names=self.review_original[4] if self.review_original else []
        return [REVIEW_STATIC]+[review_colour(self.candidates.get(name,{}).get("role","")) for name in names]+self.base_palette[len(names)+1:]
    def _show_easy_review(self):
        if not self.smart_mode or self._correction_pending():return
        mode=self.review_display.currentIndex()
        if self.control_mode=="easy" and getattr(self,"review_hub_task",None) is None and mode!=1:
            self._show_review_hub_geometry();return
        if mode==1:
            self._show_review_original()
        else:
            self._show_review_groups()
            self.view.parts,self.display_face_maps=review_glass_display(self.all_parts,self.face_maps,self.review_glass_owner)
            from addon_commit import review_preview
            try:self.view.parts,self.display_face_maps=review_preview(self,self.view.parts,self.display_face_maps)
            except Exception as exc:self.review_guide.setText("Committed add-on needs review: "+str(exc))
            for row,col in zip(self.view.rows,self._review_display_palette()):row["linear"]=col
        self.view.shading_mode=0;self.view.wire=mode==3;self.view.update()
    def set_review_display(self,index):
        self.cancel_geometry_delete()
        if self._correction_pending():return
        if self.smart_mode:
            self.deselect();self._show_easy_review()
        else:
            self.shade(2 if index==3 else 0)
    def _show_review_original(self):
        """Render the actual source materials without changing reviewed face ownership."""
        if not self.smart_mode or not getattr(self,"review_original",None) or getattr(self,"review_original_active",False):return
        from automotive import plan
        doc,blob,source,starts,names=self.review_original
        self.view.set_source(self.current,doc,blob);self.view.parts,self.display_face_maps=visible_original(source,self.face_overrides);self.view.rows=plan(doc);self.view.focus=None;self.view.lines=[]
        self.review_original_active=True;self.review_legend.hide();self.view.update()
    def _show_review_groups(self):
        if not getattr(self,"review_original_active",False):return
        self.view.set_source(self.current,self.review_group_doc,b"");self.view.parts=self.all_parts
        self.view.rows=[{"linear":tuple(c),"roughness":.65} for c in self.base_palette]
        self.review_original_active=False;self.view.update()
    def undo_trial_door(self):
        if not self.trial_door_active:return
        self.trial_door_active=False;self.trial_door_undo.hide();self.trial_door_accept.hide();self.trial_door_faces=[]
        self.deselect();self._show_easy_review();self._sync_manual_door_tests();self.review_guide.setText("Door test undone. Original body and reviewed parts remain unchanged.")
    def four_door_intent(self):
        mode=self.door_count.currentText()
        if mode=="4 doors":return True
        if mode=="2 doors":return False
        if any(re.search(r"rear.?door|door.?rear|door_(?:dside|pside)_r",str(n.get("name","")),re.I) for n in (getattr(self,"document",None) or {}).get("nodes",[])):return True
        if any("rear" in n.lower() and c.get("role")=="door" for n,c in self.candidates.items()):return True
        fit=getattr(self,"fit_dialog",None)
        donor=fit.donor.currentData() if fit is not None and hasattr(fit,"donor") else None
        return isinstance(donor,dict) and donor.get("doors")==4
    def missing_door_sides(self):
        expected=("Left","Right","Rear left","Rear right") if self.four_door_intent() else ("Left","Right")
        found={side for side in expected if side in self.manual_doors}
        center=getattr(self,"review_model_center",None)
        for name,candidate in self.candidates.items():
            if candidate.get("role")!="door":continue
            low=name.lower()
            rear="rear" in low or bool(re.search(r"door_(?:dside|pside)_r",low))
            if "left" in low or "dside" in low:found.add("Rear left" if rear else "Left");continue
            if "right" in low or "pside" in low:found.add("Rear right" if rear else "Right");continue
            # Some native/authored names are unconventional. Only infer a side
            # from a confidently lateral shell, never merely from the count.
            group=getattr(self,"review_motion_groups",{}).get(name,{})
            lo=group.get("shell_lo",group.get("lo"));hi=group.get("shell_hi",group.get("hi"))
            if center is not None and lo is not None and hi is not None:
                mid=(float(lo[0])+float(hi[0]))/2-float(center[0])
                half=max(.001,(float(hi[0])-float(lo[0]))/2)
                if abs(mid)>half:found.add("Left" if mid<0 else "Right")
        return [side for side in expected if side not in found]
    def _sync_manual_door_tests(self):
        missing=self.missing_door_sides() if self.smart_mode and self.all_parts else []
        active=self.trial_door_active;pending=self._correction_pending()
        bonnet_missing=self.smart_mode and self.all_parts and not any(c.get("role")=="bonnet" for c in self.candidates.values())
        self.trial_bonnet_button.setVisible(bool(bonnet_missing) and not active);self.trial_bonnet_button.setEnabled(not pending and not active)
        self.review_bonnet_button.setText("Review bonnet");self.review_bonnet_button.setEnabled(self.smart_mode and not pending and not bonnet_missing)
        if bonnet_missing:self.review_bonnet_button.hide()
        boot_missing=self.smart_mode and self.all_parts and not any(c.get("role") in ("boot","hatch") for c in self.candidates.values())
        self.trial_boot_button.setVisible(bool(boot_missing) and not active);self.trial_boot_button.setEnabled(not pending and not active)
        self.review_boot_button.setText("Review boot");self.review_boot_button.setEnabled(self.smart_mode and not pending and not boot_missing)
        if boot_missing:self.review_boot_button.hide()
        self.trial_door_panel.setVisible(bool(missing) or bool(bonnet_missing) or bool(boot_missing) or active)
        label=self.trial_door_name.lower() if self.trial_door_name in ("Bonnet","Boot") else "door"
        self.trial_door_accept.setText("Use this "+label)
        self.trial_door_undo.setText("Undo test "+label)
        self.trial_door_label.setText("Previewing "+(self.trial_door_name.lower() if self.trial_door_name in ("Bonnet","Boot") else str(self.trial_door_name).lower()+" door")+". Use it or undo the test." if active else "Test missing panels only.")
        for side,button in self.trial_door_buttons.items():
            button.setText("Test "+("front " if self.four_door_intent() and side in ("Left","Right") else "")+side.lower()+" door");button.setVisible(side in missing and not active);button.setEnabled(not pending and not active)
        self.trial_door_undo.setVisible(active);self.trial_door_accept.setVisible(active)
    def preview_trial_door(self,requested=None):
        # Deliberately preview-only: a bounded region of a fused body is not
        # a verified movable door. Never modify ownership, fit or saved project.
        if not self.smart_mode or not self.all_parts:return
        if self.trial_door_active:self.undo_trial_door();return
        self.deselect();self._show_review_groups()
        lo=np.min([p[2][p[-1]].min(0) for p in self.all_parts if len(p[-1])],0)
        hi=np.max([p[2][p[-1]].max(0) for p in self.all_parts if len(p[-1])],0)
        span=hi-lo;center=(lo+hi)/2
        missing=self.missing_door_sides()
        bonnet=requested in ("Bonnet","Boot")
        if bonnet:
            target_roles=("bonnet",) if requested=="Bonnet" else ("boot","hatch")
            if any(c.get("role") in target_roles for c in self.candidates.values()):return
        else:
            if not missing:return
            requested=requested if requested in missing else missing[0]
        side=-1 if "left" in requested.lower() else 1
        self.trial_door_side=-side;self.trial_door_name=requested
        from door_motion import rotation as panel_rotation,preview_front_sign
        front=preview_front_sign(list(self.review_motion_groups.values()))
        if front not in (-1,1):front=-1
        rear=bool(requested.startswith("Rear "))
        four=self.four_door_intent() and not bonnet
        pivot=np.array([center[0]+side*span[0]*.44,center[1],center[2]+front*span[2]*(.015 if rear else .19)])
        axis=np.array([0.,1.,0.]);rotation=panel_rotation(axis,-side*front*48.)
        end=front if requested=="Bonnet" else -front
        if bonnet:
            pivot=np.array([center[0],lo[1]+span[1]*.61,center[2]+end*span[2]*.16])
            rotation=panel_rotation(np.array([-end,0.,0.]),55.)
        preview=Parts();maps=[];count=0;selected_faces=[]
        # Previously accepted raw regions may contain faces later returned to
        # body by correction. Keep raw candidate ownership disjoint.
        reserved=np.asarray([face for faces in self.manual_doors.values() for face in faces],dtype=np.int64)
        for part,ids in zip(self.all_parts,self.face_maps):
            m,mat,v,n,ix=part;f=ix.reshape(-1,3);c=v[f].mean(1)
            # Only currently fixed body regions; keep wheel, seats and other
            # confirmed assignments outside the speculative panel.
            mask=(self.face_owner[ids]<0)&(side*(c[:,0]-center[0])>span[0]*.29)&(abs(c[:,2]-center[2])<span[2]*.19)&(c[:,1]>lo[1]+span[1]*.22)&(c[:,1]<hi[1]-span[1]*.12)
            if four:
                relative=front*(c[:,2]-center[2])/span[2]
                mask&=((relative<.015)&(relative>-.19)) if rear else ((relative>=.015)&(relative<.19))
            if bonnet:
                # Preview-only upper nose patch; never claim a welded panel is separable.
                mask=(self.face_owner[ids]<0)&(end*(c[:,2]-center[2])>span[2]*.17)&(end*(c[:,2]-center[2])<span[2]*.47)&(np.abs(c[:,0]-center[0])<span[0]*.39)&(c[:,1]>lo[1]+span[1]*.44)
            if len(reserved):mask&=~np.isin(ids,reserved)
            if (~mask).any():preview.append((m,mat,v,n,f[~mask].ravel()));maps.append(ids[~mask])
            if mask.any():
                moved=((v-pivot)@rotation.T+pivot).astype(v.dtype);norm=(n@rotation.T).astype(n.dtype)
                preview.append((m,self.fine_mat,moved,norm,f[mask].ravel()));maps.append(ids[mask]);count+=int(mask.sum());selected_faces.extend(ids[mask].tolist())
        if not count:self.review_guide.setText("No safe door region could be suggested. Leave the body fixed.");return
        self.view.parts=preview;self.display_face_maps=maps;self.trial_door_faces=selected_faces;self.trial_door_active=True;self.trial_door_undo.show();self.trial_door_accept.show()
        safe=bonnet or count<=min(25000,max(1,int(len(self.face_owner)*.25)))
        self.trial_door_accept.setEnabled(safe)
        self.review_guide.setText("Experimental "+(self.trial_door_name.lower() if bonnet else self.trial_door_name.lower()+" door")+": "+("Accept, then correct its pieces, or Undo if it moves too much." if safe else "Too much bodywork. Undo and leave it fixed."))
        self._sync_manual_door_tests();self.view.update()
    def accept_trial_door(self):
        if not self.trial_door_active or not self.trial_door_faces or not self.trial_door_accept.isEnabled():return
        side=self.trial_door_name;ids=list(self.trial_door_faces)
        previous=(dict(self.manual_doors),dict(self.decisions),dict(self.face_overrides))
        name=side+" • manual candidate" if side in ("Bonnet","Boot") else "Door • "+side+" (manual candidate)"
        self.manual_doors[side]=ids
        self.decisions[name]=True
        # Preview selected only currently fixed faces. A previously removed part
        # has an explicit empty override; change that to this new panel, not body.
        for face in ids:
            key=str(int(face))
            if key in self.face_overrides and not self.face_overrides[key]:self.face_overrides[key]=name
        self.trial_door_active=False;self.trial_door_faces=[];self.trial_door_accept.hide();self.trial_door_undo.hide()
        self.review_cache=None
        if not self.toggle_islands(True,True) or name not in self.candidates:
            self.manual_doors,self.decisions,self.face_overrides=previous
            self.review_cache=None;self.toggle_islands(True,True);self._sync_manual_door_tests()
            self.review_guide.setText("Panel was not accepted. Your previous review is intact. Test the panel again.");return
        save_review(self.current,{"source":str(self.current),"movable":self.decisions,"motions":self.motions,"face_overrides":self.face_overrides,"manual_doors":self.manual_doors,"light_regions":getattr(self,"light_regions",[])})
        self._dispose_fit_view()
        item=next((self.parts.item(i) for i in range(self.parts.count()) if self.parts.item(i).data(Qt.UserRole)==name),None)
        if item is None:return
        self.parts.setCurrentItem(item);self.door_angle.setValue(100);self.correct_selected_review_part()
        self.review_guide.setText("Correct the "+(side.lower() if side in ("Bonnet","Boot") else "door")+" pieces, then finish correction. The accepted panel is included in the native motion package.")
    def fit_lights_review(self):
        if not self.smart_mode or self._correction_pending() or not self.review_original:return
        try:
            from light_fit import review_panel
            from viewport import scene
            doc,blob,_,_,_=self.review_original
            keys=[];parts,_=scene(doc,blob,{},0,keys=keys)
            self.deselect();self._light_previous_drawer=self.review_drawer_open
            self._light_camera={k:getattr(self.view,k) for k in ("pitch","yaw","distance","target","pan","free_look")}
            self.light_fit_active=True;self.review_drawer_open=True
            self._light_locked_widgets=[self.review_canvas_details,self.review_canvas_colours,*self.step_buttons,*self.review_role_buttons.values(),self.review_bonnet_button,self.review_boot_button,self.review_missing_door_button,self.fit_lights_button,self.review_display,self.review_drawer_button,self.review_material_button,self.review_advanced_button,self.easy_mode_button,self.complete_mode_button]
            self._light_locked_states=[widget.isEnabled() for widget in self._light_locked_widgets]
            for widget in self._light_locked_widgets:widget.setEnabled(False)
            panel=review_panel(self,doc,blob,parts,keys,list(self.review_motion_groups.values()),getattr(self,"light_regions",[]),self.review_model_scale,self.view,self.review_island_tabs,self.finish_lights_review,lambda:self.finish_lights_review(None))
            self._light_panel=panel;idx=self.review_island_tabs.addTab(panel,"Lights")
            self.review_island_tabs.setTabEnabled(0,False);self.review_island_tabs.setTabEnabled(1,False);self.review_island_tabs.setCurrentIndex(idx)
            self.review_viewport.set_fit_island(True);self._sync_review_hub();self.review_guide.setText("Fit Lights: check the lamp suggestions in full colour, add missing surfaces, then confirm or cancel.")
        except Exception as exc:
            if getattr(self,"light_fit_active",False):self.finish_lights_review(None)
            self.error(exc)
    def finish_lights_review(self,regions):
        if not getattr(self,"light_fit_active",False):return
        panel=getattr(self,"_light_panel",None)
        if panel is not None:
            panel.dispose_light_signals();idx=self.review_island_tabs.indexOf(panel)
            if idx>=0:self.review_island_tabs.removeTab(idx)
            panel.deleteLater();self._light_panel=None
        self.light_fit_active=False;self.review_island_tabs.setTabEnabled(0,True);self.review_island_tabs.setTabEnabled(1,True);self.review_island_tabs.setCurrentIndex(0)
        for widget,before in zip(getattr(self,"_light_locked_widgets",[]),getattr(self,"_light_locked_states",[])):widget.setEnabled(before)
        self.review_drawer_open=getattr(self,"_light_previous_drawer",False)
        self.review_original_active=True;self._show_review_groups();self._apply_review_layout();self._sync_review_correction_panel();self.set_review_display(self.review_display.currentIndex())
        for k,val in getattr(self,"_light_camera",{}).items():setattr(self.view,k,val)
        self.view.update()
        if regions is not None:
            self.light_regions=regions;self._review_hub_geometry=None;self._install_signature=None;self.invalidate_runtime_package();save_review(self.current,{"source":str(self.current),"light_regions":regions})
            self.review_guide.setText(f"{len(regions)} light surfaces confirmed. These will be included in the native package.")
            if self.control_mode=="easy" and getattr(self,"review_hub_task",None)=="lights":self.return_review_hub()
        else:self.review_guide.setText("Light fitting cancelled; your previously confirmed surfaces are unchanged.")
        if self.control_mode=="easy" and getattr(self,"review_hub_task",None)=="lights":self.return_review_hub()
    def open_bonnet_review(self,requested="Bonnet"):
        if not self.smart_mode or self._correction_pending():return
        self.review_drawer_open=True;self._apply_review_layout();self.review_island_tabs.setCurrentIndex(1)
        roles=("bonnet",) if requested=="Bonnet" else ("boot","hatch")
        item=next((self.parts.item(i) for i in range(self.parts.count()) if self.candidates.get(self.parts.item(i).data(Qt.UserRole),{}).get("role") in roles),None)
        if item:
            item.setHidden(False);self.parts.setCurrentItem(item);self.door_angle.setValue(100)
        else:self.preview_trial_door(requested)
    def open_missing_door_tests(self):
        if not self.smart_mode or self._correction_pending() or not self.missing_door_sides():return
        self.review_drawer_open=True;self._apply_review_layout();self.review_island_tabs.setCurrentIndex(1);self._sync_manual_door_tests()
        self.review_guide.setText("Choose the undetected door to preview it. Use this door to edit it, or Undo to reject.")
    @staticmethod
    def _rolling_glass_supported(name):
        low=str(name).lower()
        return "front" in low and "door" in low and ("left" in low or "right" in low)
    def begin_manual_glass(self):
        item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None;g=self.review_motion_groups.get(name,{})
        if self._correction_pending() or not g.get("manual_glass"):return
        self.review_drawer_open=True;self._apply_review_layout();self.review_island_tabs.setCurrentIndex(0)
        self._glass_edit_active=True;self._glass_edit_name=name;self._glass_edit_original=set(g["faces"]);self._glass_edit_selected=set(g["faces"]);self._glass_edit_eligible=set(g["manual_glass_eligible"]);self._glass_edit_side=g["manual_glass_side"]
        self.glass_preview_slider.setValue(0);self.glass_selection_controls.show();self.view.selection_edit_active=True;self.isolation.setChecked(False);self.refresh_manual_glass();self._sync_review_hub()
    def refresh_manual_glass(self):
        names=self.review_original[4];idx=names.index(self._glass_edit_name)
        self.review_glass_owner[self.review_glass_owner==idx]=-1;self.review_glass_owner[list(self._glass_edit_selected)]=idx
        self.glass_selection_note.setText(f"{len(self._glass_edit_selected)} faces selected. Click to add, right-click to remove. Only this eligible side pane can change.")
        self.glass_apply_selection.setEnabled(bool(self._glass_edit_selected));self.isolate(self.parts.currentItem(),None)
    def clear_manual_glass(self):
        if self._glass_edit_active:self._glass_edit_selected.clear();self.refresh_manual_glass()
    def pick_manual_glass(self,subtract=False):
        hit=getattr(self.view,"last_face",None)
        if not hit or hit[0]>=len(self.display_face_maps) or hit[1]>=len(self.display_face_maps[hit[0]]):return
        face=int(self.display_face_maps[hit[0]][hit[1]])
        if face not in self._glass_edit_eligible:self.glass_selection_note.setText("Outside the verified side pane. Fixed glass and other geometry are protected.");return
        ids=self._glass_edit_eligible if self.glass_select_mode.currentIndex()==0 else {face}
        if subtract:self._glass_edit_selected.difference_update(ids)
        else:self._glass_edit_selected.update(ids)
        self.refresh_manual_glass()
    def finish_manual_glass(self,apply):
        if not self._glass_edit_active:return
        if apply and not self._glass_edit_selected:return
        name=self._glass_edit_name;idx=self.review_original[4].index(name)
        if apply:
            self.manual_doors["Glass "+self._glass_edit_side]=sorted(self._glass_edit_selected);self.decisions.pop(name,None)
            save_review(self.current,{"source":str(self.current),"manual_doors":self.manual_doors,"movable":self.decisions})
        else:
            self.review_glass_owner[self.review_glass_owner==idx]=-1;self.review_glass_owner[list(self._glass_edit_original)]=idx
        self._glass_edit_active=False;self.glass_selection_controls.hide();self.view.selection_edit_active=False
        if apply:self.review_cache=None;self.toggle_smart(True)
        for i in range(self.parts.count()):
            if self.parts.item(i).data(Qt.UserRole)==name:self.parts.setCurrentRow(i);break
        self._sync_review_hub();self.review_guide.setText("Check the selected pane, preview sliding, then explicitly Mark rolling glass or Keep fixed.")
    def set_glass_review(self,movable):
        item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
        if self.candidates.get(name,{}).get("role")!="sliding-window candidate" or self._correction_pending():return
        if movable and not self._rolling_glass_supported(name):return
        # Explicitly write the decision even if the generic check box is
        # already unchecked: "Keep fixed" is a distinct review decision.
        self.movable.blockSignals(True);self.movable.setChecked(bool(movable));self.movable.blockSignals(False)
        self.review(bool(movable))
        self.review_guide.setText(("Rolling glass confirmed: " if movable else "Glass stays fixed: ")+self.review_part_label(name)+". Click Review glass again to inspect the next pane.")
    def review_focus_role(self,role):
        if not self.smart_mode or self._correction_pending():return
        if role=="door" and not any(c.get("role")=="door" for c in self.candidates.values()):
            self.open_missing_door_tests();return
        choices=[self.parts.item(i) for i in range(self.parts.count()) if self.candidates.get(self.parts.item(i).data(Qt.UserRole),{}).get("role")==role]
        if not choices:return
        self.review_display.blockSignals(True);self.review_display.setCurrentIndex(0);self.review_display.blockSignals(False);self.view.wire=False
        current=self.parts.currentItem();previous=choices.index(current) if current in choices else self.review_role_cursor.get(role,-1)
        pos=(previous+1)%len(choices);self.review_role_cursor[role]=pos
        item=choices[pos];item.setHidden(False);self.parts.setCurrentItem(item);self.parts.scrollToItem(item)
        if role in ("door","steering","bonnet","hatch","boot"):
            self.door_angle.setValue(100)
            if self.control_mode!="complete":
                self.review_drawer_open=True;self._apply_review_layout();self.review_island_tabs.setCurrentIndex(1)
        if role=="sliding-window candidate":
            if self.control_mode!="complete":
                self.review_drawer_open=True;self._apply_review_layout();self.review_island_tabs.setCurrentIndex(0)
            self.review_guide.setText(f"{pos+1}/{len(choices)}: {self.review_part_label(item.data(Qt.UserRole))}. Inspect the highlighted door-glass pane, then choose Mark rolling glass or Keep fixed. Use Next part to inspect another pane.")
            return
        label={"wheel":"Check the highlighted wheel and tyre are complete.","door":"Check the highlighted door opens without taking the cabin with it.","steering":"Check only the steering wheel turns."}[role]
        self.review_guide.setText(f"{pos+1}/{len(choices)}: {item.data(Qt.UserRole)}. {label} Click again for the next part. Use the correction button if needed.")
    def _sync_garage_preference(self):
        selected=self.garage_mode in GARAGE_MODES
        self.garage_choice_panel.setVisible(not selected);self.choose_model_button.setEnabled(selected)
        self.finished_cars_button.setEnabled(selected)
        self.garage_mode_summary.setVisible(selected)
        self.garage_mode_summary.setText((GARAGE_MODES[self.garage_mode][0]+" selected. Change it any time in Settings.") if selected else "")
        self.garage_mode_button.setText("Garage: "+self.garage_mode.title() if selected else "Garage: Choose")
        self.statusBar().clearMessage();self.statusBar().hide()
    def show_settings_menu(self):
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        from finished_catalog import PROGRAM_RELEASES
        menu=QMenu(self)
        for text,button in (("Easy Mode",self.easy_mode_button),("Complete Control",self.complete_mode_button)):
            action=menu.addAction(text);action.setCheckable(True);action.setChecked(button.isChecked());action.setEnabled(button.isEnabled());action.triggered.connect(button.click)
        menu.addSeparator()
        for text,button in (("Save project",self.save_project_button),("Prepared donor resources",self.resources_button),("Resource settings",self.resource_tools_button)):
            action=menu.addAction(text);action.setEnabled(button.isEnabled());action.triggered.connect(button.click)
        if self.donor_setup_thread is not None and self.donor_setup_thread.is_alive():menu.addAction("Stop donor search",self.stop_donor_setup)
        from PySide6.QtGui import QActionGroup
        menu.addSeparator()
        garage=QActionGroup(menu);garage.setExclusive(True)
        for key,(title,description) in GARAGE_MODES.items():
            action=menu.addAction(title);action.setCheckable(True);garage.addAction(action);action.setChecked(self.garage_mode==key);action.setToolTip(description);action.triggered.connect(lambda _,m=key:self.choose_garage_mode(m))
        from program_updater_ui import show_program_updates
        menu.addSeparator();menu.addAction("Check for program updates",lambda:show_program_updates(self))
        menu.addAction("Program release page",lambda:QDesktopServices.openUrl(QUrl(PROGRAM_RELEASES)))
        menu.exec(self.settings_button.mapToGlobal(self.settings_button.rect().bottomLeft()))
    def show_garage_mode_menu(self):
        menu=QMenu(self);menu.setStyleSheet("QMenu {background:#201a2a;color:#eee6f5;border:1px solid #5c466d;padding:5px;} QMenu::item {padding:9px 15px;} QMenu::item:selected {background:#55346c;}")
        for key,(title,description) in GARAGE_MODES.items():
            action=menu.addAction(title);action.setCheckable(True);action.setChecked(self.garage_mode==key);action.setToolTip(description);action.triggered.connect(lambda _,m=key:self.choose_garage_mode(m))
        menu.exec(self.garage_mode_button.mapToGlobal(self.garage_mode_button.rect().bottomLeft()))
    def save_project_file(self):
        gallery=getattr(self,"starter_gallery",None)
        if gallery is not None and self.pages.currentWidget() is gallery:return gallery.save_project()
        if self.source is None:return
        path,_=QFileDialog.getSaveFileName(self,"Save reviewed project",str(Path.home()/(self.source.stem+".sav-project.json")),"SAV project (*.sav-project.json)")
        if not path:return
        try:
            from addon_commit import save_project_document
            data=self.editable_project_record()
            saved=save_project_document(path,data)
            companion=("\nKeep the matching .assets folder beside this JSON when moving the project." if data.get("addon_placements") else "")
            sav_message(self,"Project saved",str(saved)+companion,kind="information")
        except (OSError,ValueError) as exc:self.error(exc)
    def editable_project_record(self):
        data={"schema":1,"alignment_mode":self.alignment_mode,"source":str(self.source if getattr(self,"import_scale_info",None) else self.current),"movable":self.decisions,"motions":self.motions,"face_overrides":self.face_overrides}
        if getattr(self,"import_scale_info",None):data["automatic_unit_correction"]=self.import_scale_info
        if getattr(self,"import_scale_factor",None) is not None:data["import_scale_factor"]=float(self.import_scale_factor)
        if self.manual_doors:data["manual_doors"]=self.manual_doors
        if getattr(self,"light_regions",None):data["light_regions"]=self.light_regions
        from addon_commit import committed
        if committed(getattr(self,"_addon_placements",[])):data["addon_placements"]=committed(self._addon_placements)
        if self.fit_dialog is not None and self.fit_dialog.ready:data["fit"]=self.fit_dialog.fit_record()
        return json.loads(json.dumps(data))
    def choose_test_cache(self):
        if self.donor_setup_thread is not None and self.donor_setup_thread.is_alive():
            sav_message(self,"Donor search is running","Stop the current search before switching caches.",kind="information");return
        if self.fit_dialog is not None or self.source is not None:
            sav_message(self,"Choose before importing","Reopen SAV Imports to compare another cache before importing a vehicle.",kind="information");return
        menu=QMenu(self)
        existing=menu.addAction("Choose a donor ZIP or cache file")
        builtin=menu.addAction("Use companion donor library") if self.builtin_cache else None
        default=menu.addAction("Use an already prepared donor GLB folder")
        selected=menu.exec(self.test_cache_button.mapToGlobal(self.test_cache_button.rect().bottomLeft()))
        if selected is existing:
            path,_=QFileDialog.getOpenFileName(self,"Choose a donor cache",str(Path.home()/"Desktop"),"Donor downloads (*.zip *.cache)")
            if not path:return
            self.test_cache_path=Path(path).resolve(strict=True)
        elif builtin is not None and selected is builtin:self.test_cache_path=self.builtin_cache
        elif selected is default:self.test_cache_path=None
        else:return
        set_path("donor_models",None);set_path("phoenix_reference",None)
        bundled=self.test_cache_path is not None and self.test_cache_path==self.builtin_cache
        self.test_cache_label.setText("Companion donor library • 129 prepared donors" if bundled else self.test_cache_path.name if self.test_cache_path else "");self.test_cache_label.setToolTip("Verified companion donor library" if bundled else str(self.test_cache_path or ""));self.test_cache_label.setVisible(self.test_cache_path is not None)
        self.import_donor_search.setText("Load verified donor library" if bundled else "Load checked prepared cache" if self.test_cache_path else "Choose prepared donor folder")
        self.donor_setup_message.hide();self.donor_progress_panel.hide()
    def search_donor_cars(self):
        from portable_donor_cache import restore_prepared
        if getattr(self,"_local_cache_busy",False):return
        cache=self.test_cache_path
        if cache is None:
            from portable_donor_cache import bundled_cache_path
            cache=bundled_cache_path()
            if cache is not None:self.test_cache_path=cache
        if cache is None:
            self.show_local_resources();return
        self._local_cache_busy=True
        self.import_donor_search.setEnabled(False);self.resources_button.setEnabled(False)
        try:
            restored,refs,n=load_with_progress(self,"Reading your prepared donor cache (no game archive access).",
                  lambda report:restore_prepared(cache,report),title="Prepared donor cache",reports_progress=True)
            set_path("donor_models",restored)
            if refs is not None:set_path("phoenix_reference",refs)
            self.donor_setup_message.setText(f"{n} verified prepared donors ready. No game files read or changed.")
            self.donor_setup_message.show()
            if self.fit_dialog is not None:self.fit_dialog.add_prepared_donors()
        except (OSError,ValueError) as exc:
            sav_message(self,"Prepared donor cache",str(exc),kind="warning")
        finally:
            self._local_cache_busy=False
            self.import_donor_search.setEnabled(True);self.resources_button.setEnabled(True)
    def choose_gta_game_folder(self):
        return None
    def start_donor_setup(self,game,ids):
        return self.search_donor_cars()
    def poll_donor_setup(self):
        import queue
        if self.donor_setup_queue is None:return
        stage=None
        while True:
            try:kind,value=self.donor_setup_queue.get_nowait()
            except queue.Empty:break
            if kind=="progress":
                done,total,label=value;percent=round(100*done/total) if total>0 else None
                lower=str(label).lower()
                self.donor_setup_stage=("Preparing donor cars" if "stock donor" in lower or self.donor_setup_count else "Preparing game data")
                stage=self.donor_setup_stage
                if lower.startswith("preparing requested stock donor "):
                    self.donor_preparation_active=False
                    self.donor_estimate_start=time.monotonic();self.donor_estimated=True
                    match=re.search(r"\((\d+) at a time\)",lower)
                    self.donor_parallel_active=self.donor_active_count
                if self.donor_preparation_active:
                    self.donor_setup_stage="Preparing game data";stage=self.donor_setup_stage
                    self.donor_setup_step_percent=None
                    if "checksums" in lower:floor=1.
                    elif "indexing" in lower and "levels" in lower and "names" in lower:floor=3.4
                    elif "indexing" in lower and "packs" in lower:floor=6.2
                    elif "indexing" in lower and "data" in lower:floor=7.8
                    else:floor=0.
                    self.donor_preparation_floor=max(self.donor_preparation_floor,floor)
                else:
                    self.donor_setup_stage="Preparing donor cars";stage=self.donor_setup_stage
            elif kind=="active":
                self.donor_active_count=max(0,int(value));self.donor_parallel_active=self.donor_active_count
            elif kind=="model":
                self.donor_setup_count,self.donor_setup_failed,model_id=value
                if self.donor_estimate_start is not None:
                    if model_id is not None:self.donor_estimate_samples.append(time.monotonic()-self.donor_estimate_start)
                    self.donor_estimate_start=None;self.donor_estimated=False
                stage=self.donor_setup_stage
                if self.fit_dialog is not None:self.fit_dialog.add_prepared_donors()
            elif kind=="done":
                count,failed,stopped=value
                if count is not None:self.donor_setup_count=count
                if failed is not None:self.donor_setup_failed=failed
                self.donor_setup_timer.stop();self.resources_button.setEnabled(True);self.import_donor_search.setEnabled(True);self.import_donor_search.setText("Search / resume donor cars");self.donor_setup_stop.hide()
                self.donor_progress_all.setValue(min(self.donor_setup_total,self.donor_setup_count+self.donor_setup_failed))
                self.donor_progress_all.setRange(0,max(1,self.donor_setup_total));self.donor_progress_all.setValue(min(self.donor_setup_total,self.donor_setup_count+self.donor_setup_failed))
                self.donor_setup_message.setText(f"{'Donor search stopped' if stopped else ('Cache validation finished' if getattr(self,'test_cache_path',None) is not None else 'Donor search finished')} · {self.donor_setup_count} of {self.donor_setup_total} donor cars ready"+(f" · {self.donor_setup_failed} unavailable" if self.donor_setup_failed else ""))
                return
            elif kind=="cache_invalid":
                reason,game,ids=value
                self.donor_setup_timer.stop();self.resources_button.setEnabled(True);self.import_donor_search.setEnabled(True);self.import_donor_search.setText("Search / resume donor cars");self.donor_setup_stop.hide()
                self.donor_setup_message.setText("Donor cache did not validate. You can prepare a fresh cache from your GTA folder.")
                self.donor_progress_all.setRange(0,100);self.donor_progress_all.setValue(0)
                if self.donor_setup_cancel is not None and self.donor_setup_cancel.is_set():return
                if getattr(self,"test_cache_path",None) is not None:
                    sav_message(self,"Selected cache did not validate",reason+"\n\nThe selected cache is unchanged. Choose another cache or use the default donor search.",kind="warning");return
                if self.fit_dialog is not None:
                    sav_message(self,"Donor cache needs rebuilding","Save your project, then reopen SAV Imports before rebuilding the donor cache.",kind="warning");return
                if sav_message(self,"Rebuild donor cache?","The existing donor cache does not match the selected game or failed its integrity checks. Rebuild it automatically from your own GTA folder? This replaces only SAV Imports Local Donors.cache and does not edit the game.",kind="question")!=QMessageBox.Yes:return
                try:
                    from portable_donor_cache import cache_path
                    target=cache_path()
                    if target.name!="SAV Imports Local Donors.cache" or target.is_symlink() or not target.is_file():raise ValueError("Cache file could not be verified for replacement.")
                    target.unlink()
                    if self.donor_setup_thread is not None:self.donor_setup_thread.join(.3)
                    QTimer.singleShot(300,lambda:self.start_donor_setup(game,ids))
                except Exception as exc:sav_message(self,"Could not rebuild cache",str(exc),kind="warning")
                return
            elif kind=="error":
                self.donor_setup_timer.stop();self.resources_button.setEnabled(True);self.import_donor_search.setEnabled(True);self.import_donor_search.setText("Search / resume donor cars");self.donor_setup_stop.hide();self.donor_progress_all.setRange(0,max(1,self.donor_setup_total));self.donor_progress_all.setValue(min(self.donor_setup_total,self.donor_setup_count+self.donor_setup_failed));self.donor_setup_message.setText(self.donor_setup_game_label+"Donor search incomplete. "+value);return
        total=max(1,self.donor_setup_total)
        if self.donor_preparation_active:
            # Setup accounts for the first estimated 10%; actual donor readiness stays zero.
            elapsed=max(0.,time.monotonic()-self.donor_preparation_start)
            value=min(9.9,max(self.donor_preparation_floor,9.9*(1-math.exp(-2.6*elapsed/300.))))
            title="Validating donor cache" if getattr(self,"donor_cache_validating",False) else "Preparing game data"
        else:
            checked=min(total,self.donor_setup_count+self.donor_setup_failed)
            fraction=0.
            if self.donor_estimate_start is not None:
                samples=sorted(self.donor_estimate_samples[-8:])
                expected=max(20.,samples[len(samples)//2]) if samples else 150.
                elapsed=max(0.,time.monotonic()-self.donor_estimate_start)
                fraction=min(.95,1-math.exp(-3*elapsed/expected))*min(self.donor_parallel_active,max(0,total-checked))
            value=min(99.99,10.+90.*(checked+fraction)/total)
            title="Preparing donor cars"
        value=max(self.donor_overall_high,value);self.donor_overall_high=value
        self.donor_progress_all.setRange(0,10000);self.donor_progress_all.setValue(int(value*100))
        self.donor_setup_message.setText(f"{title} · {self.donor_setup_count} of {self.donor_setup_total} donor cars ready · Overall: {int(value)}% (estimated)"+(f" · {self.donor_active_count} currently preparing" if self.donor_active_count else "")+(f" · {self.donor_setup_failed} unavailable" if self.donor_setup_failed else ""))
    def stop_donor_setup(self):
        if self.donor_setup_cancel is not None:self.donor_setup_cancel.set()
        self.donor_setup_stop.setEnabled(False);self.donor_setup_message.setText("Stopping donor search safely. Verified cached models will remain.")
    def shutdown_donor_setup(self):
        self.stop_donor_setup()
        if self.donor_setup_thread is not None and self.donor_setup_thread.is_alive():self.donor_setup_thread.join(20)
    def show_local_resources(self):
        dialog=QDialog(self);dialog.setWindowTitle("Local resources");dialog.setWindowFlags(Qt.Dialog|Qt.FramelessWindowHint);dialog.resize(730,650);apply_rounded_window(dialog)
        dlg=QVBoxLayout(dialog);dlg.setContentsMargins(18,13,18,18)
        head=QHBoxLayout();title=QLabel("LOCAL RESOURCES");title.setObjectName("title");head.addWidget(title,1)
        close=QPushButton("Close");close.clicked.connect(dialog.accept);head.addWidget(close);dlg.addLayout(head)
        note=QLabel("Select your own compatible GTA build 1.0.2.1 resources. The native registration reference and compiler tools are included. VISE repair uses the verified bundled runtime. No original game files are changed. Game files remain read-only. Selected donor cache is retained in the companion folder; extracted working data exists only in this session. Import / Review work without native resources.");note.setWordWrap(True);dlg.addWidget(note)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);dlg.addWidget(scroll,1)
        panel=QWidget();rows=QVBoxLayout(panel);scroll.setWidget(panel);labels={}
        def refresh_labels():
            for key,label in labels.items():
                path=get_path(key)
                if path:
                    summary=f"{len(donor_entries(path))} supported local donors found" if key=="donor_models" else "Selected"
                    label.setText(summary+"  |  "+str(path))
                elif key=='carrier':label.setText("Automatic  |  Built-in standalone drawable header")
                else:label.setText("Not configured")
        def choose_resource(key):
            title,desc,kind,filter_=FIELDS[key]
            path=QFileDialog.getExistingDirectory(dialog,title,str(get_path(key) or Path.home())) if kind=="dir" else QFileDialog.getOpenFileName(dialog,title,str(get_path(key) or Path.home()),filter_)[0]
            if path:
                try:set_path(key,path);refresh_labels()
                except Exception as exc:sav_message(dialog,title,str(exc),kind="warning")
        for key,(caption,description,kind,filter_) in FIELDS.items():
            if key in ("catalogue_template","game_folder"):continue
            box=QGroupBox(caption);vl=QVBoxLayout(box);text=QLabel(description);text.setWordWrap(True);vl.addWidget(text)
            label=QLabel();label.setWordWrap(True);label.setTextInteractionFlags(Qt.TextSelectableByMouse);labels[key]=label;vl.addWidget(label)
            line=QHBoxLayout();pick=QPushButton("Choose folder" if kind=="dir" else "Choose file");pick.clicked.connect(lambda _,k=key:choose_resource(k));line.addWidget(pick);clear=QPushButton("Clear");clear.clicked.connect(lambda _,k=key:(set_path(k,None),refresh_labels()));line.addWidget(clear);line.addStretch();vl.addLayout(line);rows.addWidget(box)
        rows.addStretch()
        runner_button=QPushButton("Select runner and find adjacent donor data…")
        def choose_runner():
            path,_=QFileDialog.getOpenFileName(dialog,"Select your existing runner executable",str(Path.home()),"Windows executable (*.exe)")
            if path:
                self.runner_select.setCurrentText(path);self.detect_runner_resources(path);refresh_labels()
        runner_button.clicked.connect(choose_runner);dlg.addWidget(runner_button)
        refresh_labels();dialog.exec()
    def prepare_stock_donors(self,ids):
        raise ValueError("Choose a prepared donor library or verified offline cache.")
    def detect_runner_resources(self,path):
        # Discover only specific existing provider folders next to a runner
        # explicitly selected by the user; never scan arbitrary game directories.
        p=Path(path)
        if not p.is_file() or get_path("donor_models") is not None:return
        for root in (p.parent,p.parent.parent/"SAVLauncher",p.parent.parent/"VehicleModels"):
            if root.is_dir() and detect_selected_root(root):return
    def ensure_resources(self,*keys):
        if "donor_models" in keys and get_path("donor_models") is None and self.test_cache_path is not None and not getattr(self,"_local_cache_busy",False):
            self.search_donor_cars()
        absent=[key for key in keys if get_path(key) is None]
        if absent:
            if "donor_models" in absent:
                AUTO_DONOR_VERIFIED=False
                if AUTO_DONOR_VERIFIED:
                    if self.donor_setup_thread is None or not self.donor_setup_thread.is_alive():self.search_donor_cars()
                    if get_path("donor_models") is None:
                        sav_message(self,"Donor search underway","Continue reviewing your car. Fit becomes available as soon as a stock donor passes validation.",kind="information");return False
                else:self.show_local_resources()
            else:self.show_local_resources()
        absent=[key for key in keys if get_path(key) is None]
        if absent:
            sav_message(self,"Local resources required","Configure: "+", ".join(FIELDS[k][0] for k in absent)+". Your project remains open.",kind="warning");return False
        return True
    def choose_garage_mode(self,mode):
        if mode not in GARAGE_MODES or self.garage_mode==mode:return
        old=self.garage_mode;fit=self.fit_dialog
        was_paint=bool(fit is not None and fit.paint_mode and self.pages.currentWidget() is fit)
        # Park the previous Paint scene and release its inactive renderer before
        # changing the environment, preserving the editable fit/paint record.
        if fit is not None and old is not None:
            if fit.paint_mode:fit.set_paint_mode(False)
            from garage_paint_residency import release_paint_view
            release_paint_view(fit.view);fit._paint_geometry_key=None;fit._paint_cached_doc=None
            if was_paint:self.set_step(2)
        self.garage_mode=mode
        try:write_garage_preference(mode)
        except OSError as exc:sav_message(self,"Garage preference","Your garage choice applies for this session. The preference could not be saved.",kind="warning")
        try:
            from garage_gpu_preload import pause_complex_workshop
            pause_complex_workshop(self,paused=(mode=="performance"))
        except (ImportError,AttributeError):pass
        self._sync_garage_preference()
        if getattr(self,"step",0) in (1,2):self._start_workshop_preload()
        gallery=getattr(self,"starter_gallery",None)
        if gallery is not None and self.pages.currentWidget() is gallery:
            QTimer.singleShot(0,lambda:gallery.load(force=True))
        elif was_paint:QTimer.singleShot(0,self.show_paint)
        elif getattr(self,"_pending_finished_restore",None) is not None:
            pending=self._pending_finished_restore;self._pending_finished_restore=None;self._pending_import=None;QTimer.singleShot(0,lambda:self.restore_finished_project(pending))
        elif self._pending_import is not None:
            pending=self._pending_import;self._pending_import=None;QTimer.singleShot(0,lambda:self.open(pending))
    def _start_workshop_preload(self):
        if self.garage_mode!="complex":return
        warm=getattr(self,"_garage_preload",None)
        if warm is None:
            _setup_garage_preload(QApplication.instance(),self,attach=True)
            warm=getattr(self,"_garage_preload",None)
        if warm is not None:
            warm.start()
            try:
                from garage_gpu_preload import pause_complex_workshop,arm_gpu_preload
                pause_complex_workshop(self,paused=False);arm_gpu_preload(self)
            except (ImportError,AttributeError):pass
    def _dispose_fit_view(self):
        if self.fit_dialog is None:return
        old=self.fit_dialog;self.fit_dialog=None
        if getattr(self,"_catalog_switching",False):
            if old.paint_mode:old.set_paint_mode(False)
            view=old.view
            try:view.moved.disconnect(old.drag_move);view.moved_vector.disconnect(old.drag_vector)
            except (RuntimeError,TypeError):pass
            view.hide();view.setParent(self.pages);self._catalog_retained_view=view
            self.pages.removeWidget(old);old.deleteLater();return
        try:
            if old.view.isValid():old.view.cleanup()
        except Exception as exc:print("Old fit view cleanup:",exc,flush=True)
        self.pages.removeWidget(old);old.deleteLater()
    def show_review(self):
        if self.source is None:self.pages.setCurrentWidget(self.import_page);self.set_step(0);return
        entering_import=getattr(self,"_import_confirm_loading",False)
        if not getattr(self,"_starter_preparing",False) and not entering_import:
            self.pages.setCurrentWidget(self.review_page);self.set_step(1);self._start_workshop_preload()
        if not self.smart_mode and self.current.suffix.lower() in (".glb",".gltf"):
            self.smart_btn.setChecked(True);self.toggle_smart(True)
        elif self.control_mode=="easy" and self.parts.currentRow()==0 and not self._correction_pending():self._show_easy_review()
        if entering_import and not getattr(self,"_starter_preparing",False):
            self.pages.setCurrentWidget(self.review_page);self.set_step(1);self._start_workshop_preload()
    def pending_motion_bindings(self):
        return [name for name,record in self.candidates.items()
                if name not in self.decisions and (record.get("role") in ("door","bonnet","hatch","boot") or (record.get("role")=="steering" and self.alignment_mode!="exterior"))]
    def approve_reviewed_motion(self):
        # Preserve explicit choices. Unreviewed candidates stay fixed; no bulk approval.
        save_review(self.current,{"source":str(self.current),"movable":self.decisions,"motions":self.motions,"face_overrides":self.face_overrides,"manual_doors":self.manual_doors,"light_regions":getattr(self,"light_regions",[])})
    def confirm_review_and_fit(self):
        if self._correction_pending() or not self.smart_mode:return
        # Confirm & Fit never makes a candidate movable automatically.
        # Only explicit part review, selection and confirmation may approve motion.
        self.approve_reviewed_motion()
        self._sync_review_correction_panel();self.fit_donor()
    def fit_donor(self):
        if self.source is None:return self.choose()
        if self.current.suffix.lower() not in (".glb",".gltf"):
            sav_message(self,"Donor fit","Import a GLB or glTF vehicle to fit a stock donor.",kind="information");return
        try:
            if not self.ensure_resources("donor_models"):return
            if not self.smart_mode:self.show_review()
            fresh=self.fit_dialog is None or self.fit_dialog.source!=self.current
            if fresh:
                self._dispose_fit_view();self.fit_dialog=DonorFit(self);self.pages.addWidget(self.fit_dialog)
            self.fit_dialog.apply_control_mode(self.control_mode)
            self.fit_dialog.set_paint_mode(False)
            if not getattr(self,"_starter_preparing",False):
                self.pages.setCurrentWidget(self.fit_dialog);self.set_step(2);self._start_workshop_preload()
            if fresh:self.fit_dialog.center_fit_camera()
        except Exception as e:self.error(e)
    def next_from_fit(self):
        if self.fit_dialog.paint_mode:self.finish_fit()
        else:self.show_paint()
    def show_paint(self):
        gallery=getattr(self,"starter_gallery",None)
        if getattr(self,"_install_sheet",None) is not None:
            self.close_install_sheet();return
        if getattr(self,"starter_gallery_export_active",False) and gallery is not None and self.pages.currentWidget() is gallery:
            self.set_step(3);return
        if self.fit_dialog is None:self.fit_donor()
        f=self.fit_dialog
        if f is None or not f.source_confirmed:
            self.step_note.setText("Confirm steering alignment before choosing paint.");return
        f.save_fit();self.pages.setCurrentWidget(f)
        # Returning from Install should not discard resident material/geometry
        # state or refresh the room's inventory unless the fit actually changed.
        if not f.paint_mode:f.set_paint_mode(True)
        else:f.view.update()
        self.set_step(3)
        if getattr(self,"_catalog_selected",None) is not None:
            from paint_catalog import install_selector
            install_selector(self,f,self._catalog_selected)
    def browse_runner(self):
        path,_=QFileDialog.getOpenFileName(self,"Select compatible runner executable",str(Path.home()),"Windows executable (*.exe)")
        if path:self.runner_select.setCurrentText(path);self.detect_runner_resources(path)
    @staticmethod
    def key_code(text):
        return 111+int(text[1:]) if len(text)>1 else ord(text)
    @staticmethod
    def nickname(value):
        # A display string, never a path, script identifier or model ID.
        raw=unicodedata.normalize("NFC",str(value))
        if any(unicodedata.category(c).startswith("C") for c in raw):raise ValueError("Use plain visible characters in the car nickname.")
        name=" ".join(raw.split())
        if not name or len(name)>48:raise ValueError("Enter a car nickname between 1 and 48 characters.")
        return name
    @staticmethod
    def key_name(k):
        return "Unbound" if not k else "F"+str(k-111) if 112<=k<=123 else chr(k)
    def _runner_menu_key_id(self):
        return str(Path(self.runner_select.currentText()).resolve()).casefold() if self.runner_select.currentText().strip() else ""
    def remember_menu_key(self,key):
        if key:self._menu_key_drafts[self._runner_menu_key_id()]=key
    def sync_menu_key(self,*_):
        if not hasattr(self,"menu_key"):return
        try:
            from runner_install import menu_settings,installed
            exe=Path(self.runner_select.currentText());root=exe.parent
            existing=exe.is_file() and any(c.get("menu_mode") for c in installed(root))
            settings=menu_settings(root) if existing else {"key":119,"ctrl":False,"shift":False}
        except (ImportError,OSError,ValueError):existing=False;settings={"key":119,"ctrl":False,"shift":False}
        self._existing_menu_settings=settings if existing else None
        with QSignalBlocker(self.menu_key):self.menu_key.setCurrentText(self._menu_key_drafts.get(self._runner_menu_key_id(),self.key_name(settings["key"])))
        self.menu_key.setEnabled(True)
        self.menu_key.setToolTip("This is the shared shortcut for all installed cars in this runner. Changes are applied only when you confirm Install." if existing else "Choose the shortcut to open SAV Imports in this runner.")
    def install_runner(self):
        if self.package_path is None:return
        if not self._ensure_vise(self.install_runner):return
        try:
            from runner_install import install
            runner=Path(self.runner_select.currentText());package=self.package_path
            name=self.nickname(self.mod_name.text());menu_key=self.key_code(self.menu_key.currentText())
            prior=getattr(self,"_existing_menu_settings",None)
            if prior and menu_key!=prior["key"] and sav_message(self,"Change shared menu shortcut","Install this car and change the shared SAV Imports shortcut for every installed car in this runner to "+self.menu_key.currentText()+"?",kind="question")!=QMessageBox.Yes:return
            # Export & Install or Install car is the explicit action. Existing
            # runner validation, VISE prompt and transactional backup remain mandatory.
            if self.fitted_path is not None:self._autosave_finished_glb(self.fitted_path)
            result=load_with_progress(self,"Installing and verifying selected runner...",lambda:install(package,runner,display_name=name,menu_mode=True,menu_key=menu_key))
            self.export_result.setText(result+("\nFitted GLB: "+str(self._autosaved_fitted_glb) if getattr(self,"_autosaved_fitted_glb",None) is not None else ""));self.install_exe=runner;self.open_installer.setEnabled(True);self.uninstall_vehicle.setEnabled(True);self._menu_key_drafts.pop(self._runner_menu_key_id(),None);self.sync_menu_key();self.sync_install_actions()
            save_review(self.fit_dialog.source,{"install_options":{"runner":str(runner),"name":name,"menu_mode":True,"menu_key":menu_key}})
        except Exception as e:self.error(e)
    def remove_runner_vehicle(self):
        if self.package_path is None:return
        try:
            from runner_install import uninstall
            runner=Path(self.runner_select.currentText());package=self.package_path
            if sav_message(self,"Uninstall car","Move only this vehicle into a recovery backup? Shared VISE stays installed.",kind="question")!=QMessageBox.Yes:return
            self.export_result.setText(load_with_progress(self,"Removing verified vehicle files...",lambda:uninstall(package,runner)))
            self.open_installer.setEnabled(False);self.install_exe=None;self.sync_install_actions()
        except Exception as e:self.error(e)
    def show_installed_cars(self):
        from runner_install import discover
        if self.pages.currentWidget() is not self.manager_page:self.manager_return=(self.pages.currentWidget(),self.step)
        self.manager_runner.blockSignals(True);previous=self.manager_runner.currentData()
        self.manager_runner.clear();self.manager_runner.addItem("All known runners",None)
        paths=list(dict.fromkeys([*discover(),*self.manager_extra]))
        for path in paths:self.manager_runner.addItem(str(path),str(path))
        if previous:
            i=self.manager_runner.findData(previous)
            if i>=0:self.manager_runner.setCurrentIndex(i)
        self.manager_runner.blockSignals(False)
        self.pages.setCurrentWidget(self.manager_page);self.step_note.setText("MY INSTALLED VEHICLES | Manage the shared menu or remove a single vehicle.")
        for b in self.step_buttons:b.setStyleSheet("")
        self.refresh_installed_cars()
    def manager_browse_runner(self):
        file,_=QFileDialog.getOpenFileName(self,"Select Windows runner",str(Path.home()),"Windows executable (*.exe)")
        if file:
            self.manager_extra.append(Path(file));self.show_installed_cars()
            i=self.manager_runner.findData(file)
            if i>=0:self.manager_runner.setCurrentIndex(i)
    def refresh_installed_cars(self):
        from runner_install import installed,control_text
        if not hasattr(self,"installed_list"):return
        selected=self.manager_runner.currentData()
        paths=[selected] if selected else [self.manager_runner.itemData(i) for i in range(1,self.manager_runner.count())]
        chosen=self.installed_list.currentItem();prior=chosen.data(Qt.UserRole) if chosen else None
        self.installed_list.clear();count=0;seen=set()
        for runner in paths:
            if not runner or not Path(runner).is_file():continue
            root=Path(runner).parent.resolve()
            if root in seen:continue
            seen.add(root)
            for car in installed(root):
                car["runner"]=runner;label="SAV Imports menu" if car.get("menu_mode") else (control_text(car["spawn"],car["restore"],car["ctrl"],car["shift"]) if car["spawn"] else "Spawn unbound")
                item=QListWidgetItem(f'{car["name"]} | {car["donor"]} | {Path(runner).name}  -  {label}\n{car["status"]}')
                item.setData(Qt.UserRole,car);self.installed_list.addItem(item);count+=1
                if prior and prior["id"]==car["id"] and prior["runner"]==runner:self.installed_list.setCurrentItem(item)
        self.manager_message.setText(f"{count} installed SAV Imports vehicle(s). Shared or unrelated mods are not managed here.")
        if self.installed_list.count() and not self.installed_list.currentItem():self.installed_list.setCurrentRow(0)
    def select_installed_car(self,item,previous=None):
        car=item.data(Qt.UserRole) if item is not None else None
        menu=bool(car and car.get("menu_mode"));legacy=bool(car and not menu)
        self.manage_legacy_box.setVisible(legacy);self.manage_unbind.setVisible(legacy);self.manage_unbind.setEnabled(legacy);self.manage_apply.setEnabled(legacy)
        self.manage_remove.setEnabled(car is not None);self.manage_menu_box.setVisible(menu)
        if menu:
            try:
                from runner_install import menu_settings
                settings=menu_settings(Path(car["runner"]).parent);self.manage_menu_key.setCurrentText(self.key_name(settings["key"]));self.manage_menu_ctrl.setChecked(settings["ctrl"]);self.manage_menu_shift.setChecked(settings["shift"]);self.manage_menu_save.setEnabled(True)
            except (OSError,ValueError,ImportError):self.manage_menu_save.setEnabled(False)
        elif legacy:
            self.manage_spawn.setCurrentText(self.key_name(car["spawn"]));self.manage_restore.setCurrentText(self.key_name(car["restore"]));self.manage_ctrl.setChecked(car["ctrl"]);self.manage_shift.setChecked(car["shift"])
    def save_shared_menu(self):
        item=self.installed_list.currentItem();car=item.data(Qt.UserRole) if item else None
        if not car or not car.get("menu_mode"):return
        try:
            from runner_install import change_menu_settings
            exe=Path(car["runner"]);key=self.key_code(self.manage_menu_key.currentText());ctrl=self.manage_menu_ctrl.isChecked();shift=self.manage_menu_shift.isChecked()
            if sav_message(self,"Change shared menu shortcut","Apply this shortcut to the SAV Imports menu for every menu-enabled car in this runner?",kind="question")!=QMessageBox.Yes:return
            result=load_with_progress(self,"Saving shared menu shortcut...",lambda:change_menu_settings(exe,key,ctrl,shift))
            self.refresh_installed_cars();self.sync_menu_key();self.manager_message.setText(str(result))
        except Exception as e:self.error(e)
    def mutate_installed(self,kind):
        item=self.installed_list.currentItem()
        if item is None:return
        car=item.data(Qt.UserRole);id=car["id"];exe=Path(car["runner"])
        from runner_install import change_controls,uninstall_id
        if car.get("menu_mode") and kind!="uninstall":return
        try:
            if kind=="uninstall":
                if sav_message(self,"Remove vehicle",f"Uninstall {car['name']} and preserve VISE and other cars? Files will be moved to a backup.",kind="question")!=QMessageBox.Yes:return
                job=lambda:uninstall_id(id,exe)
            elif kind=="unbind":job=lambda:change_controls(id,exe,spawn=0)
            else:
                spawn=0 if self.manage_spawn.currentText()=="Unbound" else self.key_code(self.manage_spawn.currentText())
                restore=self.key_code(self.manage_restore.currentText());ctrl=self.manage_ctrl.isChecked();shift=self.manage_shift.isChecked()
                job=lambda:change_controls(id,exe,spawn,restore,ctrl,shift)
            result=load_with_progress(self,"Updating selected installed vehicle...",job)
            self.refresh_installed_cars();self.manager_message.setText(result)
        except Exception as e:self.error(e)
    def leave_manager(self):
        if self.manager_return:
            page,step=self.manager_return;self.pages.setCurrentWidget(page);self.set_step(step)
            if page is self.fit_dialog and page.paint_mode:
                page.refresh_parking_inventory();page.refresh_paint()
        else:self.show_review()
    def launch_runner(self):
        from runner_install import check_root
        try:
            exe=self.install_exe
            if exe is None:return
            root=check_root(exe);subprocess.Popen([str(exe)],cwd=str(root))
        except Exception as e:self.error(e)
    def _toggle_install_advanced(self,on):
        self.install_advanced.setArrowType(Qt.DownArrow if on else Qt.RightArrow);self.install_advanced_body.setVisible(on)
        if self._install_sheet is not None:self._install_sheet._place()
    def _install_page_changed(self,*_):
        sheet=getattr(self,"_install_sheet",None)
        if sheet is not None and self.pages.currentWidget() is not sheet.host:self.close_install_sheet()
    def close_install_sheet(self):
        self._close_vise_prompt()
        sheet=getattr(self,"_install_sheet",None)
        if sheet is None:return
        self._install_sheet=None;focus=self._install_prior_focus;self._install_prior_focus=None
        sheet.deactivate()
        if self.pages.currentWidget() is sheet.host:
            self.set_step(3)
            if focus is not None:
                try:focus.setFocus()
                except RuntimeError:pass
    def open_install_sheet(self):
        if getattr(self,"_install_sheet_opening",False):return
        if self._install_sheet is not None:self._install_sheet.raise_();return
        host=self.pages.currentWidget()
        if host is not self.fit_dialog and host is not getattr(self,"starter_gallery",None):
            self.show_paint();host=self.pages.currentWidget()
        if host is not self.fit_dialog and host is not getattr(self,"starter_gallery",None):return
        if host is self.fit_dialog and not host.paint_mode:self.show_paint()
        self._install_prior_focus=QApplication.focusWidget()
        self.sync_install_actions();self._toggle_install_advanced(self.install_advanced.isChecked())
        self._install_sheet_opening=True
        try:
            sheet=self._install_sheet_cache
            if sheet is None:
                sheet=InstallSheet(host,self.export_page,self.close_install_sheet,container=self.pages);self._install_sheet_cache=sheet
            self._install_sheet=sheet
            self.set_step(3);sheet.activate(host)
        finally:self._install_sheet_opening=False
    def finish_fit(self):
        f=self.fit_dialog
        if f is None or not f.ready:return
        if not f.donor_compatible(f.donor.currentData()):
            self.step_note.setText(f"Choose a donor with {f.required_door_count()} native doors, or keep the extra doors fixed in Review.");return
        if not f.source_confirmed:
            self.step_note.setText("Confirm the imported pink steering-ring position before exporting.");return
        # Unreviewed candidates are fixed, not a bulk approval prompt.
        f.save_fit()
        signature=json.dumps({"source":str(f.source),"fit":f.fit_record(),"decisions":self.decisions,"motions":self.motions,"face_overrides":self.face_overrides,"lights":getattr(self,"light_regions",[]),"stable_wheels":self.fg_wheels.isChecked(),"addon_placements":self._addon_placements},sort_keys=True,default=str)
        if signature!=self._install_signature:
            self._install_signature=signature
            self.fitted_path=None;self.native_path=None;self.package_path=None;self.make_props.setEnabled(False);self.make_package.setEnabled(False);self.make_installer.setEnabled(False);self.open_installer.setEnabled(False);self.install_exe=None;self.export_result.setText("Ready to export updated fit.");self.autosave_status.hide()
        if not self.mod_name.text():self.mod_name.setText(getattr(self,"model_display_name",f.source.stem)[:48])
        if not self.runner_select.currentText().strip():
            prior=load_review(f.source).get("install_options",{}).get("runner","")
            if prior and self.runner_select.findText(prior)>=0:self.runner_select.setCurrentText(prior)
        self.export_summary.setText(f"Model: {getattr(self,'model_display_name',f.source.name)} | Donor: {f.donor.currentData()['name']} | Scale: {f.scale.value():.3f} | Reviewed face edits: {len(self.face_overrides):,}")
        self.sync_install_actions();self.open_install_sheet()
    def save_fitted_copy(self):
        if self.fitted_path is None or not Path(self.fitted_path).is_file():
            if self.fit_dialog is None or not self.fit_dialog.ready or not self.fit_dialog.source_confirmed:return
            self.guided_glb()
            if self.fitted_path is None or not Path(self.fitted_path).is_file():return
        if not getattr(self,"_finished_recipe",None):self.error(ValueError("Export the current fit first."));return
        name=re.sub(r"[^a-zA-Z0-9._ -]","-",getattr(self,"model_display_name",self.source.stem))[:80].strip() or "Vehicle"
        path,_=QFileDialog.getSaveFileName(self,"Save finished GLB",str(Path.home()/(name+"-finished.glb")),"GLB vehicle (*.glb)")
        if not path:return
        try:
            from finished_glb import create
            fitted=Path(self.fitted_path);recipe=self._finished_recipe;prepared=self._finished_prepared;original=self._finished_original
            result=load_with_progress(self,"Embedding and verifying exact fitted geometry, editable source and review recipe...",lambda:create(fitted,fitted.parent/"fit-manifest.json",recipe,prepared,Path(path),original_source=original,source_name=name))
            sav_message(self,"Finished GLB saved",str(result)+"\n\nOpen it to build/install directly or reopen the saved editable source. Standard GLB viewers display the fitted vehicle.",kind="information")
        except Exception as exc:self.error(exc)
    def save_raw_fitted_copy(self):
        if self.fitted_path is None or not Path(self.fitted_path).is_file():return
        parent=QFileDialog.getExistingDirectory(self,"Save separate fitted GLB and fit manifest",str(Path.home()))
        if not parent:return
        import shutil
        try:
            folder=Path(parent)/f"fitted-raw-{time.time_ns()}";folder.mkdir(exist_ok=False)
            fitted=Path(self.fitted_path);shutil.copyfile(fitted,folder/"fitted.glb");shutil.copyfile(fitted.parent/"fit-manifest.json",folder/"fit-manifest.json")
            sav_message(self,"Fitted pair saved",str(folder),kind="information")
        except Exception as exc:self.error(exc)
    def _autosave_finished_glb(self,target):
        from finished_glb import save_installable
        name=self.mod_name.text().strip() or getattr(self,"model_display_name",self.source.stem)
        self._autosaved_fitted_glb=load_with_progress(self,"Saving and verifying your editable installable GLB...",lambda:save_installable(Path(target),Path(target).parent/"fit-manifest.json",self._finished_recipe,self._finished_prepared,original_source=self._finished_original,source_name=getattr(self,"model_display_name",self.source.stem),nickname=name))
        self.autosave_status.setText("Fitted GLB saved: "+str(self._autosaved_fitted_glb));self.autosave_status.show()
        return self._autosaved_fitted_glb
    def guided_glb(self):
        try:
            from fit_export import prepare
            self.fitted_path=None;self.native_path=None;self.package_path=None;self.install_exe=None
            for button in (self.make_props,self.make_package,self.make_installer):button.setEnabled(False)
            f=self.fit_dialog;out=DATA/"exports"/f"fitted-{f.source.stem}-{time.time_ns()}"
            self.export_result.setText("Exporting fitted geometry and verifying triangle count...");QApplication.processEvents()
            target,manifest=prepare(f,out);self._finished_recipe=self.editable_project_record();self._finished_prepared=Path(f.source);self._finished_original=Path(getattr(self,"_embedded_original_source",None) or self.source)
            self._autosaved_fitted_glb=None
            self._autosave_finished_glb(target)
            self.fitted_path=target;self.native_path=None;self.package_path=None;self.make_props.setEnabled(manifest.get("native_gradient_supported") is not False);self.make_package.setEnabled(False);self.make_installer.setEnabled(False);self.open_installer.setEnabled(False);self.install_exe=None
            self.export_result.setText(f"Editable installable GLB saved: {self._autosaved_fitted_glb}\n{manifest['export_triangles']:,} triangles verified.")
            if manifest.get("native_gradient_supported") is False:self.export_result.setText(self.export_result.text()+"\nThis paint layout is not supported for GTA native conversion yet. Your fitted GLB is saved.")
        except Exception as e:self.error(e)
    def guided_native(self):
        if self.fitted_path is None:return
        if not self.ensure_resources("phoenix_reference","forge"):return
        try:
            from portable_native import carrier_path,forge_root,texture_encoder
            texture_encoder(forge_root())  # fail before starting the worker
            runner=Path(self.runner_select.currentText())
            try:carrier_path(runner if runner.is_file() else None)
            except (ValueError,OSError):
                self.show_local_resources()
                runner=Path(self.runner_select.currentText())
                carrier_path(runner if runner.is_file() else None)
            manifest=json.loads((Path(self.fitted_path).parent/"fit-manifest.json").read_text(encoding="utf8"))
            if manifest.get("native_gradient_supported") is False:
                self.make_props.setEnabled(False);self.export_result.setText("Fitted GLB saved; this paint layout is not supported for GTA native conversion yet.");return
            out=DATA/"exports"/f"native-{time.time_ns()}"
            args=worker_args("native_fit_export",str(self.fitted_path),str(out),*(("--runner",str(runner)) if runner.is_file() else ()))
            def build():
                return subprocess.run(args,cwd=HOME,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            result=load_with_progress(self,"Building native GTA props and verifying all part geometry...",build)
            if result.returncode:raise ValueError(result.stderr or result.stdout)
            report=json.loads((out/"props"/"report.json").read_text(encoding="utf-8"));self.native_path=out;self.package_path=None;self.make_package.setEnabled(True);self.make_installer.setEnabled(False);self.open_installer.setEnabled(False);self.install_exe=None
            self.export_result.setText(f"Native assets verified: {len(report['parts'])} props.\n{out/'props'}\nOffline only; runtime packaging and in-game testing pending.")
        except Exception as e:self.error(e)
    def guided_package(self):
        if self.native_path is None:return
        if not self.ensure_resources("stock_meta","meta_tools"):return
        try:
            out=DATA/"exports"/f"test-package-{time.time_ns()}"
            args=worker_args("overlay_package",str(self.native_path),str(out))
            def build():
                return subprocess.run(args,cwd=HOME,capture_output=True,text=True,encoding="utf-8",errors="replace",timeout=600,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            result=load_with_progress(self,"Creating VISE registration and automatic donor bone bindings...",build)
            if result.returncode:raise ValueError(result.stderr or result.stdout)
            self.package_path=out;self.sync_install_actions()
            binding=json.loads((out/"binding-manifest.json").read_text(encoding="utf-8"))
            parts=binding.get("parts",[])
            panel_names={"bonnet":"Front bonnet","boot":"Rear boot / hatch"}
            moving=[panel_names.get(x["bone"],x["bone"].replace("_"," ")) for x in parts if x.get("role") in ("door","panel","steering","wheel")]
            lights=sorted({x.get("lightMode") for x in parts if x.get("role")=="light"})
            summary="Bound moving parts: "+", ".join(moving)+("\nLight surfaces: "+", ".join(lights) if lights else "")
            self.export_result.setText(f"Test package created: {out}\n{summary}\nReady to install. Bindings verified offline; live movement not tested.")
        except Exception as e:self.error(e)
    def guided_installer(self):
        sav_message(self,"Install inside SAV Imports","Standalone per-vehicle installers are not included. Use Install selected runner.",kind="information")
    def launch_installer(self):
        if self.install_exe is not None and self.install_exe.is_file():
            subprocess.Popen([str(self.install_exe)],cwd=str(self.install_exe.parent))
    def toggle_panel(self,index,on):
        if self.control_mode!="complete":return
        sizes=self.split.sizes()
        if on and sizes[index]==0:
            recovered=min(300,max(160,sizes[1]//3))
            sizes[index]=recovered;sizes[1]=max(50,sizes[1]-recovered)
        elif not on:
            sizes[1]+=sizes[index];sizes[index]=0
        self.split.setSizes(sizes)
    def show_finished_cars(self):
        try:
            from paint_catalog import entries
            rows=entries()
            if not rows or not self.ensure_resources("donor_models"):return self.show_catalog_updates()
            previous=getattr(self,"_catalog_selected",None)
            self.open_catalog_selection(next((r for r in rows if r["key"]==previous),rows[0]))
        except Exception as exc:self.error(exc)
    def show_catalog_updates(self):
        from finished_cars_ui import open_finished_cars
        return open_finished_cars(self,updates=True)
    def open_catalog_selection(self,entry):
        if getattr(self,"_catalog_switching",False):return
        if entry["key"]==getattr(self,"_catalog_selected",None) and self.fit_dialog is not None:
            self.show_paint();return
        try:
            if not self.ensure_resources("donor_models"):return
            from starter_gallery import materialize_project
            from finished_glb import extract
            from finished_catalog import verify_saved,NAMES
            key=entry["key"];row=entry["row"]
            if entry["kind"]=="starter":
                if not any(d["id"]==row["donor"] for d in donor_entries()):raise ValueError("Matching donor cache is required for Paint.")
                project=materialize_project(row);result=None
            elif "project" not in row["files"]:
                def verify():
                    verify_saved(entry["folder"],row,deep=True)
                    return extract(entry["folder"]/NAMES["fitted"],DATA/"exports")
                result=load_with_progress(self,"Verifying saved fitted vehicle and its editable source...",verify);project=result["project"]
            else:return self.show_catalog_updates()
            stored=getattr(self,"_catalog_edits",{});self._catalog_edits=stored
            oldkey=getattr(self,"_catalog_selected",None)
            if oldkey is not None and self.fit_dialog is not None and self.fit_dialog.ready:
                self.fit_dialog.save_fit();stored[oldkey]=(self.editable_project_record(),getattr(self,"_embedded_original_source",None))
            if key in stored:
                rec,original=stored[key];project=DATA/"temp"/("catalog-resume-"+str(time.time_ns())+".sav-project.json");project.write_text(json.dumps(rec),encoding="utf8")
            else:original=result["original"] if result else None
            self._catalog_switching=True;self._starter_preparing=True
            try:self.open(project,_embedded_prepared=bool(result or key in stored))
            finally:self._starter_preparing=False
            self._embedded_original_source=original;self.model_display_name=entry["name"];self._catalog_selected=key
            self.fit_donor();fit=self.fit_dialog
            if fit is not None and fit.ready and fit.source_confirmed:self.show_paint()
            else:self.step_note.setText("Saved donor fit needs confirmation before Paint.")
        except Exception as exc:self.error(exc)
        finally:
            self._catalog_switching=False
            leftover=getattr(self,"_catalog_retained_view",None)
            if leftover is not None:
                self._catalog_retained_view=None
                try:
                    if leftover.isValid():leftover.cleanup()
                except Exception:pass
                leftover.deleteLater()
    def show_starter_gallery(self):
        if self.garage_mode not in GARAGE_MODES:return
        try:
            from starter_gallery import catalogue,StarterGallery
            rows=catalogue()
            if not rows:sav_message(self,"Ready-made cars","No ready-made cars are bundled in this build.",kind="information");return
            if self.starter_gallery is None:
                self.starter_gallery=StarterGallery(self,rows);self.pages.addWidget(self.starter_gallery)
            self.pages.setCurrentWidget(self.starter_gallery);self.set_step(3);self.starter_gallery.load()
        except Exception as exc:self.error(exc)
    def return_from_starter_gallery(self):
        self.pages.setCurrentWidget(self.import_page);self.set_step(0)
    def open_starter_paint(self,row,paint=None,target="install"):
        try:
            from starter_gallery import materialize_project
            if not any(e["id"]==row["donor"] for e in donor_entries()):
                sav_message(self,"Donor cache needed","Use Search for donor cars and validate your existing cache before customizing this ready-made car. The collection preview remains available.",kind="information");return
            path=materialize_project(row,paint)
            self._starter_preparing=(target=="install")
            try:
                self.open(path)
                if target=="review":return
                # The bundled recipe is already reviewed. Preserve explicit approval.
                # No implicit approval of missing candidate flags.
                self.approve_reviewed_motion()
                self.fit_donor()
            finally:self._starter_preparing=False
            if target=="install" and self.fit_dialog is not None and self.fit_dialog.source_confirmed:
                self.mod_name.setText(row["name"]);self.starter_gallery_export_active=True;self.finish_fit()
        except Exception as exc:self.error(exc)
    def choose(self):
        if self.garage_mode is None:
            self.pages.setCurrentWidget(self.import_page);self.set_step(0);self._sync_garage_preference();return
        path,_=QFileDialog.getOpenFileName(self,"Import vehicle model",str(HOME),"Vehicle model / SAV project (*.glb *.fbx *.zdr *.sav-project.json);;GLB vehicle (*.glb);;Binary FBX (static mesh) (*.fbx);;ZDR drawable (*.zdr);;SAV project (*.sav-project.json)")
        if path:
            path=Path(path)
            if path.suffix.lower()==".fbx":
                try:
                    from fbx_import import prepare_fbx_import
                    import tempfile
                    target=Path(tempfile.mkdtemp(prefix="fbx-vehicle-",dir=DATA/"temp"))/(path.stem+".glb")
                    result=load_with_progress(self,"Converting supported static FBX geometry and embedded images...",lambda:prepare_fbx_import(path,target))
                    self.preview_import_alignment(Path(result["glb_path"]),native_result={**result,"format":"FBX"})
                except Exception as exc:self.error(ValueError("FBX import: "+str(exc)))
                return
            if path.suffix.lower()==".zdr":
                try:
                    from native_zdr_import import prepare_zdr_import
                    import tempfile
                    target=Path(tempfile.mkdtemp(prefix="native-vehicle-",dir=DATA/"temp"))/(path.stem+".glb")
                    result=load_with_progress(self,"Decoding supported native drawable into an editable GLB...",lambda:prepare_zdr_import(path,target))
                    normalized=Path(result["glb_path"]);self.preview_import_alignment(normalized,native_result=result)
                except Exception as exc:self.error(exc)
                return
            from finished_glb import is_finished
            try:finished=is_finished(path)
            except Exception as exc:self.error(exc);return
            if not finished and not path.name.lower().endswith(".sav-project.json"):
                return self.preview_import_alignment(path)
            self.open(path)
    @staticmethod
    def import_empty_grid():
        lines=[]
        for i in range(-10,11):
            q=i*.35;colour=(.18,.20,.28) if i%5 else (.28,.22,.37)
            lines.extend(((colour,(q,-.8,-3.5),(q,-.8,3.5)),(colour,(-3.5,-.8,q),(3.5,-.8,q))))
        return lines
    def preview_import_alignment(self,path,native_result=None):
        """Read-only model inspection before choosing how the actual fit aligns."""
        self.close_import_preview()
        previous=self.pages.currentWidget()
        try:
            def read_preview():
                doc,blob=read_geometry_source(path)
                parts,dims=scene(doc,blob,{},0)
                from geometry_candidates import assess_import_scale
                assessment=assess_import_scale(doc,blob)
                return doc,blob,parts,dims,assessment
            doc,blob,parts,dims,assessment=load_with_progress(self,"Opening vehicle preview and measuring size...",read_preview)
            if not parts:raise ValueError("This vehicle contains no previewable mesh.")
            page=self.import_page;layout=self.import_canvas_layout
            view=self.import_background_view;view.set_source(path,doc,blob,lambda msg,level:print("Import preview:",level,msg,flush=True));view.lines=[]
            from automotive import plan
            try:view.rows=plan(doc)
            except Exception:view.rows=[{"linear":tuple(m.get("pbrMetallicRoughness",{}).get("baseColorFactor",[.55,.55,.55,1]))} for m in doc.get("materials",[])]
            view.parts=parts;view.focus=None;view.review_grid_y=min(float(v[ix,1].min()) for _,_,v,_,ix in parts if len(ix));view.reset()
            panel=QFrame();panel.setObjectName("showroomCard");panel.setMinimumWidth(250);panel.setMaximumWidth(330);panel.setSizePolicy(QSizePolicy.Preferred,QSizePolicy.Expanding)
            side=QVBoxLayout(panel);side.setContentsMargins(15,15,15,15);side.setSpacing(10)
            heading=QLabel("CHECK YOUR MODEL");heading.setObjectName("showroomEyebrow");side.addWidget(heading)
            name=QLabel(path.stem);name.setObjectName("showroomHeading");name.setWordWrap(True);side.addWidget(name)
            prompt=QLabel("Does it have an interior and steering wheel?");prompt.setObjectName("heroTitle");prompt.setWordWrap(True);side.addWidget(prompt)
            help_=QLabel("Inspect the car before choosing. Right-drag to orbit, middle-drag to pan, scroll to zoom, or use WASD to move.");help_.setWordWrap(True);side.addWidget(help_)
            self._import_native_ack=None
            if native_result is not None:
                warnings=native_result.get("warnings",[])
                if isinstance(warnings,str):warnings=[warnings]
                native_prefix="Compatible binary FBX - static geometry; legacy shader appearance is approximate. " if native_result.get("format")=="FBX" else "Native ZDR drawable - not necessarily a whole car. "
                native_note=QLabel(native_prefix+(" ".join(str(w) for w in warnings) or "Verified conversion to editable GLB."));native_note.setWordWrap(True);native_note.setObjectName("stepHint");side.addWidget(native_note)
                if native_result.get("requires_preview_confirmation",True):
                    self._import_native_ack=QCheckBox("Accept converted geometry and stated material limits");self._import_native_ack.setChecked(False);side.addWidget(self._import_native_ack)
            original=assessment.get("source_dimensions")
            scale=assessment.get("scale")
            suggested=assessment.get("suggested_scale") or scale
            confidence=assessment.get("confidence","manual")
            uncertain=confidence not in ("already plausible","high")
            if original:
                measured=QLabel("Source size (W × H × L): "+" × ".join(f"{v:.4g}" for v in original)+" m");measured.setWordWrap(True);side.addWidget(measured)
            proposal=QLabel(("Suggested scale: ×"+f"{suggested:.6g}"+" • "+("confirm this estimate" if uncertain else "geometry verified")) if suggested else "Original model size looks plausible." if confidence=="already plausible" else "No confident scale correction. Choose a size manually or retain the original.");proposal.setWordWrap(True);side.addWidget(proposal)
            scale_picker=QComboBox()
            if uncertain:scale_picker.addItem("Choose size correction…","pending")
            if suggested is not None:scale_picker.addItem("Use suggested scale", "suggested")
            scale_picker.addItem("Keep original size", "original")
            scale_picker.addItem("Custom scale factor", "custom")
            side.addWidget(scale_picker)
            manual=QDoubleSpinBox();manual.setDecimals(6);manual.setRange(.000001,1000000.);manual.setValue(min(1000000.,max(.000001,float(suggested or 1.))));manual.setPrefix("× ");manual.setToolTip("Enter a uniform multiplier. 1 keeps original size; less than 1 shrinks; greater than 1 enlarges.");side.addWidget(manual)
            resulting=QLabel("");resulting.setWordWrap(True);side.addWidget(resulting)
            decision_buttons=[]
            self._import_scale_selection=None
            def update_scale():
                choice=scale_picker.currentData()
                factor=(float(suggested) if choice=="suggested" and suggested is not None else manual.value() if choice=="custom" else 1. if choice=="original" else None)
                self._import_scale_selection=factor
                manual.setVisible(choice=="custom")
                resulting.setText("Choose a proposed or manual size before continuing." if factor is None else ("Estimated fitted size: "+" × ".join(f"{v*factor:.3g}" for v in original)+" m" if original else f"Selected factor: ×{factor:.6g}"))
                for button in decision_buttons:button.setEnabled(factor is not None and (self._import_native_ack is None or self._import_native_ack.isChecked()))
            for mode,label,hint in (("full","Yes - Interior & steering","Align using the steering wheel, then check wheel fit."),("exterior","No - Exterior only","Align using the four wheels and tyre floor.")):
                button=QPushButton(label);button.setObjectName("primary");button.setMinimumHeight(42)
                button.clicked.connect(lambda _,m=mode:self.confirm_import_alignment(m));side.addWidget(button);decision_buttons.append(button)
                detail=QLabel(hint);detail.setWordWrap(True);side.addWidget(detail)
            scale_picker.currentIndexChanged.connect(update_scale);manual.valueChanged.connect(update_scale)
            if self._import_native_ack is not None:self._import_native_ack.toggled.connect(update_scale)
            if not uncertain:
                scale_picker.setCurrentIndex(scale_picker.findData("suggested" if suggested is not None else "original"))
            update_scale()
            side.addStretch(1)
            reset=QPushButton("Reset camera");reset.clicked.connect(view.reset);side.addWidget(reset)
            back=QPushButton("Back to Import");back.clicked.connect(lambda:self.close_import_preview());side.addWidget(back)
            preview_scroll=QScrollArea();preview_scroll.setWidgetResizable(True);preview_scroll.setFrameShape(QFrame.NoFrame);preview_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff);preview_scroll.setWidget(panel);preview_scroll.setFixedWidth(0);layout.addWidget(preview_scroll)
            self._import_preview=(page,view,path,previous,preview_scroll)
            self.pages.setCurrentWidget(page);self.import_layers.setCurrentWidget(self.import_canvas);self.import_scroll.hide();self.set_step(0)
            motion=QVariantAnimation(page);motion.setStartValue(0);motion.setEndValue(330);motion.setDuration(250);motion.setEasingCurve(QEasingCurve.OutCubic);motion.valueChanged.connect(lambda value:preview_scroll.setFixedWidth(int(value)));self._import_preview_motion=motion;motion.start()
            self.step_note.setText("Inspect vehicle before Review")
            for i,button in enumerate(self.step_buttons):button.setEnabled(i==0)
            self.resources_button.hide();view.setFocus(Qt.OtherFocusReason);view.update()
        except Exception as exc:self.error(exc)
    def close_import_preview(self,restore=True,keep_canvas=False):
        pending=getattr(self,"_import_preview",None)
        if pending is None:return
        self._import_preview=None;self._import_scale_selection=None;self._import_native_ack=None
        page,view,path,previous,panel=pending
        motion=getattr(self,"_import_preview_motion",None)
        if motion is not None:motion.stop();motion.deleteLater();self._import_preview_motion=None
        self.import_canvas_layout.removeWidget(panel);panel.hide();panel.deleteLater()
        try:view.set_source(path,{"materials":[]},b"");view.rows=[];view.lines=self.import_empty_grid();view.review_grid_y=None;view.focus=None;view.reset()
        except Exception as exc:print("Preview reset:",exc,flush=True)
        self.import_scroll.setVisible(not keep_canvas);self.import_layers.setCurrentWidget(self.import_canvas if keep_canvas else self.import_scroll)
        if restore:self.pages.setCurrentWidget(previous if self.pages.indexOf(previous)>=0 else self.import_page);self.set_step(0 if self.pages.currentWidget() is self.import_page else getattr(self,"step",0))
    def confirm_import_alignment(self,mode):
        pending=getattr(self,"_import_preview",None)
        if pending is None or mode not in ("full","exterior"):return
        factor=getattr(self,"_import_scale_selection",None)
        if factor is None or (getattr(self,"_import_native_ack",None) is not None and not self._import_native_ack.isChecked()):return
        path=pending[2];self.close_import_preview(restore=False,keep_canvas=True);self.alignment_mode=mode
        self._import_confirm_loading=True
        try:self.open(path,_import_scale_override=factor)
        finally:
            self._import_confirm_loading=False;self.import_scroll.show();self.import_layers.setCurrentWidget(self.import_scroll)
    def restore_finished_project(self,result):
        if self.garage_mode is None:
            self._pending_finished_restore=result;self._pending_import=None;self.pages.setCurrentWidget(self.import_page);self.set_step(0);self._sync_garage_preference();return
        self.open(result["project"],_embedded_prepared=True)
        if self.source!=result["source"]:return
        self._embedded_original_source=result["original"]
        self.model_display_name=result["name"]
        self.review_guide.setText("Restored the original editable model and saved fit. No fitted geometry was re-imported or double-scaled. Confirm the fit and export a new Finished GLB to save changes.")
    def open_finished_glb(self,path,mode=None):
        try:
            from finished_glb import extract
            result=load_with_progress(self,"Verifying and restoring the exact finished GLB...",lambda:extract(path,DATA/"exports"))
            if mode is None:
                dlg=QDialog(self);dlg.setWindowTitle("Open finished vehicle");box=QVBoxLayout(dlg)
                title=QLabel(result["name"]);title.setObjectName("showroomHeading");box.addWidget(title)
                hint=QLabel("This GLB contains an already-fitted vehicle and its separate editable source. Choose one workflow. Your original file will stay unchanged.");hint.setWordWrap(True);box.addWidget(hint)
                selected=[]
                for action,label in (("install","Build / install finished vehicle as-is"),("edit","Reopen original model and saved fit for editing")):
                    button=QPushButton(label);button.setObjectName("primary");button.clicked.connect(lambda _,a=action:(selected.append(a),dlg.accept()));box.addWidget(button)
                cancel=QPushButton("Cancel");cancel.clicked.connect(dlg.reject);box.addWidget(cancel)
                if dlg.exec()!=QDialog.Accepted or not selected:return
                mode=selected[0]
            if mode=="edit":self.restore_finished_project(result)
            elif mode=="install":
                from finished_cars_ui import open_finished_cars
                open_finished_cars(self,opened=result)
        except Exception as exc:self.error(exc)
    def open(self,path,_embedded_prepared=False,_import_scale_override=None):
        if not getattr(self,"_catalog_switching",False):self._catalog_selected=None
        if self.garage_mode is None:
            self._pending_import=path;self.pages.setCurrentWidget(self.import_page);self.set_step(0);self._sync_garage_preference();return
        try:
            self._embedded_original_source=None
            from finished_glb import is_finished
            if is_finished(path):return self.open_finished_glb(path)
            project_record=None
            if path.name.lower().endswith(".sav-project.json"):
                if path.stat().st_size>64*1024**2:raise ValueError("Project file is too large.")
                record=json.loads(path.read_text(encoding="utf8"))
                if record.get("schema")!=1 or not isinstance(record.get("source"),str):raise ValueError("Unknown SAV project format.")
                model=Path(record["source"])
                if record.get("starter_id"):
                    from starter_gallery import catalogue,_sha
                    starter=next((x for x in catalogue() if x["id"]==record["starter_id"] and x["model_sha256"]==record.get("starter_model_sha256")),None)
                    if starter is not None and _sha(starter["model_path"])==starter["model_sha256"]:model=starter["model_path"]
                if not model.is_file():
                    selected,_=QFileDialog.getOpenFileName(self,"Locate original source model",str(path.parent),"Vehicle model (*.glb *.gltf *.zft *.zdr *.blend)")
                    if not selected:return
                    model=Path(selected)
                project_record={k:record[k] for k in ("movable","motions","face_overrides","fit","manual_doors","light_regions","addon_placements") if k in record}
                # An older no-add-on project must clear the current session's
                # per-source placement state; an absent field means no attachments.
                from addon_commit import restore_project_addons
                def locate_addon(row):
                    chosen,_=QFileDialog.getOpenFileName(self,"Locate exact saved add-on: "+row["name"],str(path.parent),"GLB model (*.glb)")
                    return chosen
                project_record["addon_placements"]=restore_project_addons(path,project_record.get("addon_placements",[]),locate=locate_addon)
                path=model
                if _import_scale_override is None and not _embedded_prepared:
                    _import_scale_override=record.get("import_scale_factor")
                self.alignment_mode="exterior" if record.get("alignment_mode",(record.get("fit") or {}).get("alignment_mode","full"))=="exterior" else "full"
            self.model_display_name=path.stem
            try:
                from starter_gallery import catalogue
                starter_name=next((x["name"] for x in catalogue() if x["model_path"].resolve()==path.resolve()),None)
                if starter_name:self.model_display_name=starter_name
            except (OSError,ValueError):pass
            self.source=path;self.import_scale_info=None;self.import_scale_factor=None if _embedded_prepared else _import_scale_override
            if path.suffix.lower()==".glb" and not _embedded_prepared:
                from geometry_candidates import prepare_import_scale,assess_import_scale,apply_import_scale
                def check_scale():
                    doc,blob=read_geometry_source(path)
                    # Self-contained GLBs only: external references need their original location.
                    if any(i.get("uri") and not i["uri"].startswith("data:") for i in doc.get("images",[])):return None
                    if any(v.get("uri") for v in doc.get("buffers",[])):return None
                    if _import_scale_override is not None:
                        factor=float(_import_scale_override)
                        if not math.isfinite(factor) or not .000001<=factor<=1000000.:raise ValueError("Invalid model scale factor")
                        if factor==1.:return None
                        assessment=assess_import_scale(doc,blob)
                        result=apply_import_scale(doc,assessment,factor)
                    else:result=prepare_import_scale(doc,blob)
                    if not result:return None
                    transformed,info=result
                    import hashlib
                    target=DATA/"temp"/(path.stem+"-"+hashlib.sha256(path.read_bytes()).hexdigest()[:12]+"-"+hashlib.sha256(str(info.get("scale",1.)).encode()).hexdigest()[:10]+"-units.glb")
                    payload=json.dumps(transformed,separators=(",",":")).encode("utf-8");payload+=b" "*(-len(payload)%4)
                    binary=bytes(blob);binary+=b"\0"*(-len(binary)%4)
                    target.write_bytes(struct.pack("<4sII",b"glTF",2,12+8+len(payload)+8+len(binary))+struct.pack("<I4s",len(payload),b"JSON")+payload+struct.pack("<I4s",len(binary),b"BIN\0")+binary)
                    return target,info
                normalized=load_with_progress(self,"Checking vehicle scale and wheel proportions...",check_scale)
                if normalized:path,self.import_scale_info=normalized
            if project_record is not None:
                project_record["source"]=str(path);save_review(path,project_record)
            self.tiers={"Source":path}
            if path.suffix.lower()==".zft":
                stem=re.sub(r"_(hi|mid|low)$","",path.stem,flags=re.I)
                for label,suffix in (("High","_hi"),("Medium","_mid"),("Base","")):
                    p=path.with_name(stem+suffix+path.suffix)
                    if p.is_file():self.tiers[label]=p
            self.lod.blockSignals(True);self.lod.clear();self.lod.addItems(list(self.tiers));self.lod.blockSignals(False)
            self._dispose_fit_view();self.review_drawer_open=False;self.review_display.blockSignals(True);self.review_display.setCurrentIndex(0);self.review_display.blockSignals(False);self._apply_review_layout()
            self.fitted_path=None;self.native_path=None;self.package_path=None;self.make_props.setEnabled(False);self.make_package.setEnabled(False);self.make_installer.setEnabled(False);self.open_installer.setEnabled(False);self.install_exe=None;self.mod_name.clear();self.export_result.setText("Not exported yet.");self.autosave_status.hide();self.sync_install_actions()
            if not getattr(self,"_starter_preparing",False) and not getattr(self,"_import_confirm_loading",False):self.pages.setCurrentWidget(self.review_page)
            self.load(path);self.show_review()
            if self.import_scale_info:
                dims=self.import_scale_info["estimated_dimensions"]
                self.review_guide.setText(f"Model scale corrected automatically (estimated {dims[2]:.2f} m long). Check the wheels, doors and donor fit.")
        except Exception as e:self.error(e)
    def load_tier(self,name):
        if name in self.tiers:
            try:self.load(self.tiers[name])
            except Exception as e:self.error(e)
    def load(self,path):
        kind=path.suffix.lower()
        if kind==".blend":
            filepath,_=QFileDialog.getOpenFileName(self,"Select your Blender executable",r"C:\Program Files","Blender executable (blender.exe)")
            if not filepath: raise ValueError("Blender must be selected to read .blend files.")
            output=DATA/"temp"/f"blend-{time.time_ns()}.glb"
            subprocess.run([filepath,"--background",str(path),"--python-expr",f"import bpy; bpy.ops.export_scene.gltf(filepath={str(output)!r},export_format='GLB')"],check=True,cwd=HOME,timeout=180)
            path=output;kind=".glb"
        self.current=path;self.bones=[];self.island_mode=False;self.smart_mode=False;self.glass_children=[];self.islands_btn.setChecked(False);self.smart_btn.setChecked(False)
        if kind in (".zft",".zdr"):
            doc,blob,parts,labels,bones,dims=load_with_progress(self,"Reading native vehicle geometry...",lambda:load_native(path))
            self.bones=bones
            note="Native material slot colours (actual shader textures are not decoded in this preview)."
        elif kind in (".glb",".gltf"):
            def decode():
                doc,blob=read_geometry_source(path);keys=[]
                parts,dims=scene(doc,blob,{},0,keys=keys)
                labels=[doc["nodes"][k[0]].get("name",f"Mesh {k[0]}") if k else "Unnamed" for k in keys]
                return doc,blob,parts,dims,labels
            doc,blob,parts,dims,labels=load_with_progress(self,"Importing model and decoding mesh geometry...",decode)
            note="Source materials and textures; native export requires validated vehicle fitting."
        else:raise ValueError("Unsupported file")
        self.document,self.blob,self.all_parts,self.labels=doc,blob,parts,labels
        self.review_hub_task=None;self.geometry_delete_active=False;self.geometry_delete_selection=np.empty(0,dtype=np.int64);self.delete_select_btn.blockSignals(True);self.delete_select_btn.setChecked(False);self.delete_select_btn.blockSignals(False);self._addon_placements=[];self._review_hover_role=None;self._review_hub_geometry=None;self.review_hover_light_regions=[];self.review_cache=None;self.review_original=None;self.review_original_active=False;self.decisions={};self.motions={};self.face_overrides={};self.manual_doors={};self.light_regions=[];self.fine_history=[];self.cut_history=[];self.selection_history=[];self.fine_centroids=None;self.undo_piece.setEnabled(False);self.undo_piece.setText("Undo last piece correction");self.component_cache=None;self.coincident_cache=None;self.fine_selected=None;self.face_maps=[]
        try:
            previous=load_review(path)
            if Path(previous.get("source","")).resolve()==path.resolve():
                self.decisions=previous.get("movable",{});self.motions=previous.get("motions",{});self.face_overrides=previous.get("face_overrides",{});self.manual_doors=previous.get("manual_doors",{});self.light_regions=previous.get("light_regions",[]);self._addon_placements=previous.get("addon_placements",[])
        except (OSError,ValueError):pass
        rows=native_candidates(self.bones,labels) if self.bones else scene_candidates(doc)
        self.candidates={x["name"]:x for x in rows}
        for label in labels:self.candidates.setdefault(label,mesh_candidate(label))
        self.view.set_source(path,doc,blob,lambda msg,level:print("Review renderer:",level,msg,flush=True))
        from automotive import plan
        try:self.view.rows=plan(doc)
        except Exception:self.view.rows=[{"linear":tuple(m.get("pbrMetallicRoughness",{}).get("baseColorFactor",[.55,.55,.55,1]))} for m in doc.get("materials",[])]
        self.parts.blockSignals(True);self.parts.clear();self.parts.addItem("All • assembled model")
        for n in dict.fromkeys(labels):
            candidate=self.candidates.get(n,mesh_candidate(n));role=candidate["role"];item=QListWidgetItem(f"{role.upper()}  |  {n}");item.setData(Qt.UserRole,n)
            if role!="body":item.setForeground(Qt.GlobalColor.cyan)
            self.parts.addItem(item)
        for c in rows:
            if not c["has_geometry"] and c["role"]!="body":
                item=QListWidgetItem("ANCHOR  |  "+c["name"]);item.setData(Qt.UserRole,c["name"]);self.parts.addItem(item)
        self.parts.setCurrentRow(0);self.parts.blockSignals(False)
        self.info=f"{path.name}\n\nTriangles: {sum(len(p[-1])//3 for p in parts):,}\nMesh batches: {len(parts)}\nMaterials: {len(doc.get('materials',[]))}\nDimensions: "+", ".join(f"{v:.3f}" for v in dims)+"\n\n"+note
        if self.bones:self.info+=f"\n\nNative skeleton: {len(self.bones)} bones. Position values in resource coordinates."
        self.details.setPlainText(self.info);self.view.parts=parts;self.view.review_grid_y=min(float(v[ix,1].min()) for _,_,v,_,ix in parts if len(ix));self.view.focus=None;self.view.reset();self.view.update()
        self.export_btn.setEnabled(kind in (".zft",".glb",".gltf") and get_path("carrier") is not None)
        self.islands_btn.setEnabled(kind in (".glb",".gltf"));self.smart_btn.setEnabled(kind in (".glb",".gltf"))
        self.workflow.setText(f"Loaded: {path.name}  •  Next: review parts, then choose a donor." if kind in (".glb",".gltf") else f"Loaded: {path.name}  •  Inspect native mesh and export test props.")
    def toggle_smart(self,checked):
        self.islands_btn.setChecked(False);self.toggle_islands(checked,True)
    def toggle_raw(self,checked):
        self.smart_btn.setChecked(False);self.toggle_islands(checked,False)
    def toggle_islands(self,checked,smart=False):
        if not checked:
            try:self.load(self.current)
            except Exception as e:self.error(e)
            return
        try:
            QApplication.processEvents()
            key=(self.current,self.door_count.currentText(),smart)
            cached=getattr(self,"review_cache",None)
            if cached is not None and cached[0]==key:
                _,doc,blob,rows,significant,source,dims=cached
            else:
                path=self.current;door_count=self.door_count.currentText()
                def analyse():
                    doc,blob=read_geometry_source(path);rows=geometry_islands(doc,blob)
                    if smart:
                        from geometry_candidates import manual_door_groups
                        significant=manual_door_groups(doc,blob,smart_groups(doc,rows,door_count,blob),self.manual_doors,self.face_overrides)[:-1]
                    else:significant=[x for x in rows if x["area"]>=.03 and max(x["extent"])>=.09][:72]
                    keys=[];source,dims=scene(doc,blob,{},0,keys=keys)
                    return doc,blob,rows,significant,source,dims
                doc,blob,rows,significant,source,dims=load_with_progress(self,"Detecting wheels, doors, steering and component boundaries...",analyse)
                self.review_hover_light_regions=[]
                self.review_cache=(key,doc,blob,rows,significant,source,dims)
            sizes=np.array([len(p[-1])//3 for p in source],dtype="i8")
            ends=np.cumsum(sizes); starts=ends-sizes
            if sum(x["triangles"] for x in rows)!=int(ends[-1]):raise ValueError("geometry island and source face counts disagree")
            owner=np.full(int(ends[-1]),-1,dtype="i4")
            for i,x in enumerate(significant):
                if not x.get("manual_glass"):owner[x["faces"]]=i
            if smart:
                owner=face_ownership(owner,self.face_overrides,[g["name"] for g in significant])
            self.face_owner=owner.copy();self.face_maps=[];self._review_hub_geometry=None
            self.review_glass_owner=np.full(len(owner),-1,dtype=np.int32)
            if smart:
                for i,x in enumerate(significant):
                    if x.get("role")=="sliding-window candidate":self.review_glass_owner[x["faces"]]=i
            self.review_glass_owner[owner==-2]=-1
            parts=Parts();labels=[];palette=[{"name":"Other geometry","pbrMetallicRoughness":{"baseColorFactor":[.31,.31,.35,1.0]}}]
            names=[]
            for i,x in enumerate(significant):
                c=x.get("center",[(a+b)*.5 for a,b in zip(x["lo"],x["hi"])]);e=x.get("extent",[b-a for a,b in zip(x["lo"],x["hi"])]);hue=(i*.61803398875)%1
                rgb=colorsys.hsv_to_rgb(hue,.72,.98)
                # Geometry near the lower side of the body is a positional hint only.
                hint="lower side / possible hinged panel" if abs(c[0])>dims[0]*.27 and e[1]<dims[1]*.10 and e[2]>.13 and c[1]<0 else "connected geometry"
                name=x["name"] if smart else f"Island {i+1:02d} · {hint}"
                names.append(name)
                palette.append({"name":name,"pbrMetallicRoughness":{"baseColorFactor":[*rgb,1.0]}})
            for k,(mesh,mat,v,n,ix) in enumerate(source):
                f=ix.reshape(-1,3);labels_for_faces=owner[starts[k]:ends[k]]
                for tag in np.unique(labels_for_faces):
                    if tag==-2:continue
                    selected=f[labels_for_faces==tag].reshape(-1)
                    used,local=np.unique(selected,return_inverse=True)
                    parts.append((mesh,int(tag)+1,v[used],n[used],local.astype("u4").reshape(-1)))
                    self.face_maps.append(np.flatnonzero(labels_for_faces==tag)+starts[k])
                    labels.append(names[int(tag)] if tag>=0 else "Other geometry")
            self.all_parts=parts;self.labels=labels
            self.display_face_maps=list(self.face_maps)
            self.addon_role_mat={"steering":len(palette)};palette.append({"name":"Added steering review only","pbrMetallicRoughness":{"baseColorFactor":list(review_colour("steering"))}})
            self.hub_lamp_mat=len(palette);palette.append({"name":"Hub lamp preview only","pbrMetallicRoughness":{"baseColorFactor":[.32,.34,.38,1.]}});self.fine_mat=len(palette);palette.append({"name":"Selected - not assigned to this part","pbrMetallicRoughness":{"baseColorFactor":[1.,.82,.05,1.]}});self.fine_owned_mat=len(palette);palette.append({"name":"Selected - already assigned to this part","pbrMetallicRoughness":{"baseColorFactor":[.15,.9,1.,1.]}})
            self.review_group_doc={"materials":palette};self.review_original=(doc,blob,source,starts,names);self.review_original_active=False;self.review_role_cursor={}
            self.view.set_source(self.current,self.review_group_doc,b"")
            self.view.rows=[{"linear":tuple(m["pbrMetallicRoughness"]["baseColorFactor"]),"roughness":.65} for m in palette];self.view.parts=parts
            self.base_palette=[tuple(row["linear"]) for row in self.view.rows];self.smart_mode=smart
            self.view.shading_mode=0;self.view.wire=False;self.mode.setCurrentIndex(0)
            self.candidates={};self.hinge_refs={};self.steering_refs={};self.steering_pivots={}
            model_lo=np.min([x["lo"] for x in rows],0);model_hi=np.max([x["hi"] for x in rows],0)
            model_center=(model_lo+model_hi)/2;model_scale=3.1/max(float(np.max(model_hi-model_lo)),1e-8)
            self.review_model_center=model_center;self.review_model_scale=model_scale;self.review_motion_groups={g["name"]:g for g in significant}
            for name,x in zip(names,significant):
                if x.get("role")=="steering" and "steering_reference" in x:
                    self.steering_refs[name]=((np.asarray(x["steering_reference"])-model_center)*model_scale,np.asarray(x["steering_axis"]),model_scale,x["steering_width"])
                    self.steering_pivots[name]=(np.asarray(x.get("steering_rotation_pivot",x["steering_reference"]))-model_center)*model_scale
                if x.get("role")=="door":
                    # Keep the automatically detected original shell reference,
                    # rather than letting a later trim add/remove change the pivot.
                    shell_lo=(np.asarray(x.get("shell_lo",x["lo"]))-model_center)*model_scale
                    shell_hi=(np.asarray(x.get("shell_hi",x["hi"]))-model_center)*model_scale
                    orig_lo=(np.asarray(x["lo"])-model_center)*model_scale
                    orig_hi=(np.asarray(x["hi"])-model_center)*model_scale
                    self.hinge_refs[name]=(shell_lo,shell_hi,orig_lo,orig_hi)
                self.candidates[name]={"name":name,"role":x.get("role","geometry island / review"),"confidence":x.get("confidence","disconnected geometry only; movement not inferred"),"bounds_min":x["lo"],"bounds_max":x["hi"],"triangles":x["triangles"],"source_nodes":x["nodes"],"island_ids":x.get("island_ids",[x.get("id")])}
            self.info=f"Review groups: {len(significant)+1} / {len(rows)} source islands" if smart else f"Geometry islands: {len(rows)}\nHighlighted regions: {len(significant)}\nTriangles: {int(ends[-1]):,}\n\nColours show exact welded connected components. Neutral grey combines small regions. Select any region to highlight and review."
            if smart:
                wheels=sum(x.get("role")=="wheel" for x in significant)
                doors=sum(x.get("role")=="door" for x in significant)
                self.info+=f"\nTriangles: {int(ends[-1]):,}\n\nWheels found: {wheels}/4\nDoors found: {doors} (review if missing)\n\nClick a coloured part. Mark it movable only if it actually moves. All other geometry stays attached to the body.\n\nNext: Fit donor."
                self.workflow.setText(f"Review: {wheels}/4 wheels detected • {doors} door groups found • All source triangles preserved. Next: Fit donor.")
            if smart:
                for name in names:
                    if self.decisions.get(name) is True and not self.has_review_geometry(name):self.decisions[name]=False;self.motions.pop(name,None)
            self.populate_review_part_picker(names+["Other geometry"],smart)
            self.details.setPlainText(self.info);self.island_mode=True;self.view.lines=[];self.view.pitch=-18;self.view.yaw=-38
            if smart:
                if self.control_mode=="easy":self._show_easy_review()
                else:
                    self.view.parts,self.display_face_maps=review_glass_display(self.all_parts,self.face_maps,self.review_glass_owner)
                    for row,col in zip(self.view.rows,self._review_display_palette()):row["linear"]=col
            self._sync_review_correction_panel();self.view.update();return True
        except Exception as e:self.error(e);return False
    def shade(self,i):
        self.view.shading_mode=i;self.view.wire=i==2;self.view.update()
    def escape_review(self):
        if self.pages.currentWidget() is not self.review_page:return
        if self.cancel_geometry_delete():return
        if getattr(self,"addon_fit_active",False):return self.finish_add_parts()
        if getattr(self,"light_fit_active",False):return self.finish_lights_review(None)
        if self.view.cut_stage:self.view.cancel_cut();return
        if self._correction_pending():return
        self.deselect()
    def deselect(self):
        if self.parts.count():
            self.parts.setCurrentRow(0);self.isolate(self.parts.currentItem(),None)
    def pick_part(self,index,subtract=False,quick=False):
        if getattr(self,"geometry_delete_active",False):self.pick_geometry_delete(subtract);return
        if getattr(self,"_glass_edit_active",False):self.pick_manual_glass(subtract);return
        if getattr(self,"light_fit_active",False) or getattr(self,"addon_fit_active",False):return
        if not (0<=index<len(self.view.parts)):return
        if subtract and (not self.fine_edit.isChecked() or self.fine_selected is None or self.view.cut_stage):return
        if getattr(self,"review_original_active",False):
            hit=getattr(self.view,"last_face",None)
            if hit is not None:
                _,_,_,starts,names=self.review_original
                if hit[0]>=len(self.display_face_maps) or hit[1]>=len(self.display_face_maps[hit[0]]):return
                face=int(self.display_face_maps[hit[0]][hit[1]])
                if 0<=face<len(self.face_owner):
                    tag=int(self.face_owner[face]);label=names[tag] if tag>=0 else "Other geometry"
                    for i in range(self.parts.count()):
                        item=self.parts.item(i)
                        if item.data(Qt.UserRole)==label:item.setHidden(False);self.parts.setCurrentItem(item);self.parts.scrollToItem(item);break
            return
        if self.smart_mode and self.fine_edit.isChecked():
            hit=getattr(self.view,"last_face",None)
            if hit and hit[0]<len(self.display_face_maps) and hit[1]<len(self.display_face_maps[hit[0]]):
                face=int(self.display_face_maps[hit[0]][hit[1]])
                old_selection=self.fine_selected
                self.cut_history=[];self.update_fine_undo()
                if self.fine_granularity.currentIndex()==1:self.fine_selected=np.array([face],dtype=np.int64)
                else:
                    if self.component_cache is None:self.component_cache={}
                    weld=self.fine_granularity.currentIndex() in (0,3)
                    if weld not in self.component_cache:
                        from door_detection import component_map
                        doc,blob=read_geometry_source(self.current);self.component_cache[weld]=component_map(doc,blob,weld=weld)
                    mapping,components=self.component_cache[weld];self.fine_selected=components[mapping[face]]
                    if self.fine_granularity.currentIndex()==3:
                        if self.fine_centroids is None:
                            doc,blob=read_geometry_source(self.current);source,_=scene(doc,blob,{},0)
                            self.fine_centroids=np.concatenate([p[2][p[-1].reshape(-1,3)].mean(axis=1) for p in source])
                        # Limit to the clicked local component, current owner and radius.
                        ids=self.fine_selected;dist=np.linalg.norm(self.fine_centroids[ids]-self.fine_centroids[face],axis=1)
                        self.fine_selected=ids[(dist<=self.fine_radius.value()/1000.) & (self.face_owner[ids]==self.face_owner[face])]
                if self.coincident_cache is None:
                    from door_detection import coincident_map
                    doc,blob=read_geometry_source(self.current);self.coincident_cache=coincident_map(doc,blob)
                self.fine_selected=np.flatnonzero(np.isin(self.coincident_cache,self.coincident_cache[self.fine_selected])&(self.face_owner!=-2))
                if subtract:
                    self.fine_selected=np.setdiff1d(old_selection,self.fine_selected)
                elif self.fine_multiple.isChecked() and old_selection is not None:
                    from mesh_cut import toggle_face_selection
                    self.fine_selected=np.union1d(old_selection,self.fine_selected) if quick else toggle_face_selection(old_selection,self.fine_selected)
                self.record_selection_change(old_selection,self.fine_selected)
                self.update_selection_preview()
                if subtract:self.fine_hint.setText("Right-click removed that highlight only. Add or Remove confirms the remaining selection.")
                elif quick:self.quick_apply_fine()
                return
        target=self.view.parts[index]
        label=next((self.labels[i] for i,p in enumerate(self.all_parts) if p is target),None)
        if self.smart_mode and label is None and 0<=target[1]<len(self.review_original[4])+1:
            label=self.review_original[4][target[1]-1] if target[1] else "Other geometry"
        if not label:return
        for i in range(self.parts.count()):
            item=self.parts.item(i)
            if item.data(Qt.UserRole)==label:
                if item.isHidden():item.setHidden(False)
                self.parts.setCurrentItem(item);self.parts.scrollToItem(item);break
    def start_surface_seams(self):
        if self.fine_selected is None or len(self.fine_selected)<2:return
        from mesh_cut import MeshSeams
        tri=[];faces=[]
        for p,ids in zip(self.view.parts,self.display_face_maps):
            hit=np.isin(ids,self.fine_selected)
            if hit.any():tri.append(p[2][p[-1].reshape(-1,3)[hit]]);faces.append(ids[hit])
        if not tri:return
        self.cut_source=self.fine_selected.copy()
        self.view.seam=MeshSeams(np.concatenate(tri),np.concatenate(faces));self.view.prepare_cut_surface(self.view.seam.triangles)
        self.view.cut_stage=4;self.view.cut_points=[];self.view.cut_line=None;self.view.cut_closed=False;self.view.seam_misses=0;self.view.seam_show_ends=False;self.seam_deleted=[];self.view.seam_delete_hover=None;self.view.seam_delete_mode=False;self.delete_seam_btn.blockSignals(True);self.delete_seam_btn.setChecked(False);self.delete_seam_btn.blockSignals(False);self.delete_seam_btn.show();self.undo_seam_delete.show();self.seam_delete_kind.hide()
        self.draw_cut.hide();self.draw_path.hide();self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False);self.cut_shape.hide()
        self.confirm_path.setText("Confirm all 3D cuts");self.confirm_path.show();self.undo_point.setText("Undo last stroke");self.undo_point.show();self.focus_cut.show();self.cancel_seams.setText("Cancel 3D cut");self.cancel_seams.show()
        self.seams_changed();self.view.setFocus()
    def focus_cut_piece(self):
        if self.view.seam is None:return
        pts=self.view.seam.vertices;lo=pts.min(0);hi=pts.max(0)
        self.view.target=(lo+hi)/2;self.view.distance=max(.006,float(np.linalg.norm(hi-lo))*1.9);self.view.free_look=True
        self.view.keys.clear();self.view.move_timer.stop();self.view.setFocus();self.view.update()
    def seam_delete_kind_changed(self,index):
        self.view.seam_delete_segment_only=index==1;self.view.seam_delete_hover=None;self.view.update()
    def toggle_delete_seam(self,on):
        active=bool(on and self.view.seam is not None and self.view.cut_stage==4)
        self.view.seam_delete_mode=active;self.view.seam_delete_hover=None
        self.delete_seam_btn.setText("Finish deleting" if active else "Delete cut line")
        self.seam_delete_kind.setVisible(active)
        if active:self._seam_original_tracking=self.view.hasMouseTracking();self.view.setMouseTracking(True)
        else:self.view.setMouseTracking(getattr(self,"_seam_original_tracking",False))
        self.seams_changed();self.view.setFocus();self.view.update()
    def delete_seam_line(self,i,j):
        seam=self.view.seam
        if seam is None or self.view.cut_stage!=4 or not (0<=i<len(seam.strokes)):return
        original=seam.strokes[i]
        if not 0<=j<len(original)-1:return
        replacement=[]
        if self.seam_delete_kind.currentIndex()==1:
            replacement=[part for part in (original[:j+1],original[j+1:]) if len(part)>1]
        seam.strokes[i:i+1]=replacement
        self.seam_deleted.append((i,original,replacement))
        self.view.seam_delete_hover=None;self.view.seam_show_ends=False
        self.seams_changed();self.view.update()
    def undo_deleted_seam(self):
        seam=self.view.seam
        if seam is None or self.view.cut_stage!=4 or not self.seam_deleted:return
        i,original,replacement=self.seam_deleted[-1]
        # Locate fragments by identity, not value; newer strokes stay intact.
        if replacement:
            indices=[next((k for k,p in enumerate(seam.strokes) if p is frag),None) for frag in replacement]
            if any(k is None for k in indices):
                self.fine_hint.setText("A later stroke undo changed this line. Draw the missing edge again.");return
            i=min(indices)
            for k in sorted(indices,reverse=True):seam.strokes.pop(k)
        seam.strokes.insert(min(i,len(seam.strokes)),original);self.seam_deleted.pop()
        self.view.seam_delete_hover=None;self.seams_changed();self.view.update()
    def _hide_seam_delete(self):
        self.view.seam_delete_mode=False;self.view.seam_delete_hover=None
        self.delete_seam_btn.blockSignals(True);self.delete_seam_btn.setChecked(False);self.delete_seam_btn.blockSignals(False)
        self.delete_seam_btn.setText("Delete cut line");self.delete_seam_btn.hide();self.seam_delete_kind.hide();self.undo_seam_delete.hide()
        self.view.setMouseTracking(getattr(self,"_seam_original_tracking",self.view.hasMouseTracking()))
    def seams_changed(self):
        if self.view.cut_stage not in (4,5) or self.view.seam is None:return
        n=len(self.view.seam.strokes);self.confirm_path.setEnabled(n>0);self.undo_point.setEnabled(n>0)
        self.delete_seam_btn.setEnabled(n>0 or self.view.seam_delete_mode);self.undo_seam_delete.setEnabled(bool(self.seam_deleted))
        self.fine_hint.setText(f"{n} seam lines. Hover the line to highlight it, then click to delete only that line or edge. Finish deleting to draw again; Undo deleted cut line restores it." if self.view.seam_delete_mode else f"{n} seam strokes. Left-drag draws. Right-drag looks around, WASD moves, wheel zooms. Delete cut line removes one line; Confirm all cuts when surrounded.")
        self.update_fine_undo()
    def undo_surface_stroke(self):
        if self.view.seam is not None and self.view.seam.strokes:
            self.view.seam.strokes.pop();self.view.cut_stage=4;self.confirm_path.show();self.undo_point.show();self.isolate(self.parts.currentItem(),None);self.seams_changed();self.view.update()
    def confirm_surface_seams(self):
        if self.view.cut_stage not in (4,5) or self.view.seam is None:return
        if self.view.seam_delete_mode:self.delete_seam_btn.setChecked(False)
        self.view.seam.end();labels=self.view.seam.split();diag=self.view.seam.diagnostics()
        diag.update(model=self.current.name,door=self.parts.currentItem().data(Qt.UserRole),missed_samples=self.view.seam_misses,result="split" if labels is not None else "no split",time=time.strftime("%Y-%m-%d %H:%M:%S"))
        print("CUT REVIEW",json.dumps(diag),flush=True)
        try:
            with (DATA/"cut-review.log").open("a",encoding="utf-8") as log:log.write(json.dumps(diag)+"\n")
        except OSError:pass
        if labels is None:
            self.view.seam_show_ends=True;self.view.update()
            ends=diag["open_ends"]
            msg=f"The cut is not closed: {ends} open ends highlighted orange. Join the gaps and confirm again." if ends else "These seams did not separate the selected mesh. Check connected layers or extend the cut around the remaining side."
            self.fine_hint.setText(msg);return
        self.view.seam_show_ends=False
        self.seam_labels=labels;self.view.cut_stage=5;self.confirm_path.hide();self.undo_point.hide();self._hide_seam_delete()
        seam=self.view.seam;self.region_bank={}
        # Keep all regions actually divided by the confirmed cuts.
        for g in np.unique(labels):
            mask=labels==g
            if any(np.count_nonzero(seam.base==base)>np.count_nonzero(mask&(seam.base==base)) for base in np.unique(seam.base[mask])):
                self.region_bank[int(g)]=seam.face_ids[mask].copy()
        self.region_selected=set();self.fine_selected=None
        self.cancel_seams.hide();self.finish_regions.show();self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False)
        self.preview_cut_regions()
        self.fine_hint.setText("Click each coloured piece to select or deselect it. Then Add or Remove once. Other pieces are untouched.");self.view.setFocus();self.view.update();self.update_fine_undo()
    def preview_cut_regions(self):
        if not self.region_bank:return
        palette=[i for i in range(1,len(self.base_palette)) if i not in (self.fine_mat,self.fine_owned_mat,self.hub_lamp_mat)]
        if not palette:return
        colours=np.full(len(self.face_owner),-1,dtype=np.int32)
        item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
        owner=next((self.all_parts[i][1]-1 for i,label in enumerate(self.labels) if label==name),None)
        for j,(g,faces) in enumerate(self.region_bank.items()):
            mat=palette[j%len(palette)];colours[faces]=mat
            self.view.rows[mat]["linear"]=self.base_palette[mat]
            if g in self.region_selected:
                on=self.face_owner[faces]==owner
                colours[faces[on]]=self.fine_owned_mat;colours[faces[~on]]=self.fine_mat
        preview=Parts();mapping=[]
        for part,ids in zip(self.view.parts,self.display_face_maps):
            m,mat,v,n,ix=part;tri=ix.reshape(-1,3);tags=colours[ids]
            for tag in np.unique(tags):
                hit=tags==tag;preview.append((m,mat if tag<0 else int(tag),v,n,tri[hit].ravel()));mapping.append(ids[hit])
        self.view.parts=preview;self.display_face_maps=mapping
        self.view.update()
    def choose_seam_region(self,_part_index):
        if self.view.cut_stage!=5 or not self.region_bank:return
        hit=getattr(self.view,"last_face",None)
        if hit is None or hit[0]>=len(self.display_face_maps) or hit[1]>=len(self.display_face_maps[hit[0]]):return
        fid=int(self.display_face_maps[hit[0]][hit[1]])
        region=next((g for g,ids in self.region_bank.items() if fid in ids),None)
        if region is None:
            self.fine_hint.setText("Click one of the coloured cut regions.");return
        if region in self.region_selected:self.region_selected.remove(region)
        else:self.region_selected.add(region)
        self.fine_selected=np.unique(np.concatenate([self.region_bank[g] for g in self.region_selected])) if self.region_selected else None
        if self.fine_selected is not None:
            self.fine_membership_status(False)
            item=self.parts.currentItem();part=review_part_label(self.candidates.get(item.data(Qt.UserRole) if item else None,{}).get("role"))
            self.fine_hint.setText(f"{len(self.region_selected)} pieces selected. Cyan: Remove from {part}. Yellow: Add to {part}.")
        else:
            self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False);self.fine_hint.setText("Select one or more coloured cut pieces.")
        self.preview_cut_regions();self.update_fine_undo()
    def finish_cut_regions(self):
        self.region_bank={};self.region_selected=set();self.fine_selected=None
        self.view.cancel_cut();self.finish_regions.hide();self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False);self.isolate(self.parts.currentItem(),None)
        self.fine_hint.setText("Finished selecting cut pieces. Confirmed door edits are preserved.")
    def prepare_cut_geometry(self):
        triangles=[]
        for p,ids in zip(self.view.parts,self.display_face_maps):
            hit=np.isin(ids,self.fine_selected)
            if hit.any():triangles.append(p[2][p[-1].reshape(-1,3)[hit]])
        if not triangles:return False
        self.view.prepare_cut_surface(np.concatenate(triangles));return True
    def start_cut_path(self):
        if self.fine_selected is None or len(self.fine_selected)<2 or not self.prepare_cut_geometry():return
        self.cut_source=self.fine_selected.copy();self.view.cut_stage=3;self.view.cut_points=[];self.view.cut_line=None;self.view.cut_closed=False
        self.draw_cut.hide();self.draw_path.hide();self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False)
        self.cut_shape.show();self.confirm_path.show();self.undo_point.show();self.cut_points_changed();self.update_fine_undo()
        self.view.keys.clear();self.view.move_timer.stop();self.view.setFocus()
    def cut_points_changed(self):
        if self.view.cut_stage!=3:return
        n=len(self.view.cut_points);minimum=3 if self.cut_shape.currentIndex()==1 else 2
        self.confirm_path.setEnabled(n>=minimum);self.undo_point.setEnabled(n>0);self.update_fine_undo()
        self.fine_hint.setText(f"{n} cut points. Click to place points; WASD / right-drag / wheel move the camera. Confirm cut points when ready.")
    def undo_cut_point(self):
        if self.view.cut_stage==3 and self.view.cut_points:self.view.cut_points.pop();self.cut_points_changed();self.view.update()
    def confirm_cut_points(self):
        pts=self.view.cut_points;closed=self.cut_shape.currentIndex()==1
        if len(pts)<(3 if closed else 2):return
        self.view.cut_closed=closed;self.view.cut_stage=2
        self.confirm_path.hide();self.undo_point.hide();self.cut_shape.hide()
        self.fine_hint.setText("Click inside or outside the outline to choose the section." if closed else "Click either side of the pink seam to separate that section.")
        self.view.setFocus();self.view.update()
    def start_lasso_outline(self):
        if self.fine_selected is None or len(self.fine_selected)<2 or not self.prepare_cut_geometry():return
        self.cut_source=self.fine_selected.copy();self.view.cut_stage=6;self.view.cut_line=None;self.view.cut_points=[];self.view.cut_closed=False;self.view.cut_drag=False;self.view.lasso_xy=[]
        self.draw_cut.hide();self.draw_path.hide();self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False);self.cancel_seams.setText("Cancel cut");self.cancel_seams.show()
        self.view.keys.clear();self.view.move_timer.stop();self.view.setFocus();self.update_fine_undo()
        self.fine_hint.setText("Hold and draw around the visible piece. Hidden surfaces stay untouched. Nothing moves until Add or Remove.")
    def choose_lasso_outline(self,outline):
        if self.view.cut_stage!=6:return
        from mesh_cut import lasso_mask
        m=getattr(self.view,"lasso_matrix",None)
        if m is None or len(outline)<3:
            self.fine_hint.setText("Draw a closed outline around the piece.");return
        # Depth-test every displayed face, even fixed body panels outside the
        # editable piece, so the outline cannot select through the car.
        from mesh_cut import visible_lasso_faces
        triangles=[];face_ids=[]
        for p,ids in zip(self.view.parts,self.display_face_maps):
            triangles.append(p[2][p[-1].reshape(-1,3)]);face_ids.append(ids)
        if not triangles:return
        ids=np.concatenate(face_ids);selected=visible_lasso_faces(np.concatenate(triangles),ids,np.isin(ids,self.cut_source),m,outline,self.view.width(),self.view.height())
        if self.coincident_cache is not None and len(selected):
            selected=np.intersect1d(self.cut_source,np.flatnonzero(np.isin(self.coincident_cache,self.coincident_cache[selected])))
        if not len(selected) or len(selected)>=len(self.cut_source):
            self.view.cut_points=[];self.view.update();self.fine_hint.setText("The outline selected nothing new. Draw around a smaller portion, or Cancel.");return
        self.cut_history.append(self.cut_source.copy());self.fine_selected=selected
        self.view.cut_stage=0;self.view.cut_points=[];self.view.cut_drag=False;self.view.cut_closed=False
        self.cancel_cut_ui();self.fine_hint.setText("Outline selected. Add yellow geometry or remove cyan geometry.")
    def start_cut_line(self):
        if self.fine_selected is None or len(self.fine_selected)<2 or not self.prepare_cut_geometry():return
        self.cut_source=self.fine_selected.copy();self.view.cut_stage=1;self.view.cut_line=None;self.view.cut_points=[];self.view.cut_closed=False;self.update_fine_undo()
        self.draw_cut.hide();self.draw_path.hide();self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False);self.view.keys.clear();self.view.move_timer.stop()
        self.fine_hint.setText("Drag a line across the highlighted piece. WASD / right-drag / wheel move the camera; Escape cancels.");self.view.setFocus()
    def cut_line_ready(self,a,b):
        self.fine_hint.setText("Click the side of the line to separate. Existing edges are preserved. Right-click cancels.")
    def choose_cut_side(self,q):
        path=self.view.cut_coords(self.view.cut_points if self.view.cut_points else self.view.cut_line)
        closed=self.view.cut_closed
        def side(p):
            p=np.asarray(p);shape=p.shape[:-1];p=p.reshape(-1,2)
            if closed:
                inside=np.zeros(len(p),bool)
                for a,b in zip(path,np.roll(path,-1,axis=0)):
                    if abs(b[1]-a[1])<1e-10:continue
                    inside^=((a[1]>p[:,1])!=(b[1]>p[:,1])) & (p[:,0]<(b[0]-a[0])*(p[:,1]-a[1])/(b[1]-a[1])+a[0])
                return np.where(inside,1.,-1.).reshape(shape)
            nearest=np.full(len(p),np.inf);result=np.zeros(len(p))
            for i,(a,b) in enumerate(zip(path[:-1],path[1:])):
                d=b-a;length=float(np.dot(d,d))
                if length<1e-10:continue
                t=(p-a)@d/length
                # First/last segments extend beyond the endpoints, to split a
                # complete selected component even where the stroke is short.
                t=np.maximum(t,0) if i>0 else t
                t=np.minimum(t,1) if i<len(path)-2 else t
                dist=np.sum((p-a-t[:,None]*d)**2,axis=1);better=dist<nearest
                result[better]=(d[0]*(p[better,1]-a[1])-d[1]*(p[better,0]-a[0]))/math.sqrt(length);nearest[better]=dist[better]
            return result.reshape(shape)
        target=side(self.view.cut_coords(q))
        if not closed and abs(target)<2:return
        chosen=[]
        for p,ids in zip(self.view.parts,self.display_face_maps):
            hit=np.isin(ids,self.cut_source)
            if not hit.any():continue
            cent=p[2][p[-1].reshape(-1,3)[hit]].mean(1)
            xy=self.view.cut_coords(cent)
            chosen.extend(ids[hit][side(xy)*target>0])
        if not chosen or len(chosen)>=len(self.cut_source):
            self.fine_hint.setText("That line does not split the selected piece. Right-click to cancel and draw another.");return
        self.cut_history.append(self.cut_source.copy());self.fine_selected=np.asarray(chosen,dtype=np.int64)
        if self.coincident_cache is not None:self.fine_selected=np.intersect1d(self.cut_source,np.flatnonzero(np.isin(self.coincident_cache,self.coincident_cache[self.fine_selected])))
        self.view.cut_stage=0;self.view.cut_line=None;self.view.cut_drag=False;self.view.cut_points=[];self.view.cut_closed=False
        self.cancel_cut_ui()
        self.fine_hint.setText(f"Cut preview: {len(self.fine_selected):,} triangles. Confirm Add or Remove to separate along existing edges.")
    def fine_membership_status(self,show_hint=False):
        item=self.parts.currentItem()
        if item is None or self.fine_selected is None:return
        name=item.data(Qt.UserRole)
        owner=next((self.all_parts[i][1]-1 for i,label in enumerate(self.labels) if label==name),None)
        if owner is None:return
        selected=np.asarray(self.fine_selected,dtype=np.int64)
        assigned=int(np.count_nonzero(self.face_owner[selected]==owner));outside=len(selected)-assigned
        part=review_part_label(self.candidates.get(name,{}).get("role"))
        self.add_piece.setEnabled(bool(np.any(self.face_owner[selected]==-1)));self.remove_piece.setEnabled(assigned>0);self.transfer_piece.setEnabled(bool(np.any((self.face_owner[selected]>=0)&(self.face_owner[selected]!=owner))))
        self.add_piece.show();self.remove_piece.show()
        self.add_piece.setText("Add to "+part+" (yellow)");self.remove_piece.setText("Remove from "+part+" (cyan)")
        if show_hint:
            if np.any((self.face_owner[selected]>=0)&(self.face_owner[selected]!=owner)):hint="Selected geometry includes a different detected group. Use Transfer to move it here explicitly."
            elif assigned and outside:hint="Cyan moves. Yellow stays fixed. Choose Add or Remove, or 3D cut a smaller piece."
            elif assigned:hint="Cyan moves with the "+part+". Remove to leave it fixed."
            else:hint="Yellow stays fixed. Add to make it move with the "+part+"."
            if self.control_mode=="complete":hint+=f" ({assigned:,} assigned / {outside:,} not assigned.)"
            self.fine_hint.setText(hint)
    def cancel_cut_ui(self):
        self.region_bank={};self.region_selected=set();self.finish_regions.hide()
        self._hide_seam_delete();self.seam_deleted=[]
        self.cut_shape.hide();self.confirm_path.hide();self.undo_point.hide();self.focus_cut.hide();self.cancel_seams.hide();self.update_fine_undo()
        if self.fine_selected is None:return
        name=self.parts.currentItem().data(Qt.UserRole);owner=next((self.all_parts[i][1]-1 for i,label in enumerate(self.labels) if label==name),None)
        self.add_piece.setEnabled(bool(np.any(self.face_owner[self.fine_selected]==-1)));self.remove_piece.setEnabled(bool(np.any(self.face_owner[self.fine_selected]==owner)));self.transfer_piece.setEnabled(bool(np.any((self.face_owner[self.fine_selected]>=0)&(self.face_owner[self.fine_selected]!=owner))))
        self.add_piece.show();self.remove_piece.show();self.draw_cut.setVisible(len(self.fine_selected)>1);self.draw_path.setVisible(len(self.fine_selected)>1)
        self.isolate(self.parts.currentItem(),None)
    def record_selection_change(self,previous,selected):
        old=np.asarray(previous if previous is not None else [],dtype=np.int64);new=np.asarray(selected if selected is not None else [],dtype=np.int64)
        if np.array_equal(np.sort(old),np.sort(new)):return
        self.selection_history.append(old.copy());self.selection_history=self.selection_history[-100:]
    def update_selection_preview(self):
        if self.fine_selected is None or not len(self.fine_selected):
            self.fine_selected=None;self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False);self.draw_cut.hide();self.draw_path.hide();self.fine_hint.setText("Click to select; right-click to deselect. Undo selection restores the previous highlight.")
        else:
            self.fine_membership_status(True);self.draw_cut.setVisible(len(self.fine_selected)>1);self.draw_path.setVisible(len(self.fine_selected)>1)
        self.isolate(self.parts.currentItem(),None)
    def undo_selection(self):
        if not self.selection_history or self.view.cut_stage:return
        self.fine_selected=self.selection_history.pop();self.update_selection_preview();self.fine_hint.setText("Previous selection restored. Part membership unchanged.")
    def fine_mode_changed(self,index):
        for mode,button in self.selection_tool_buttons.items():button.setChecked(mode==index)
        cut=index==3;multi=self.fine_multiple.isChecked();self.fine_radius.setVisible(cut);self.fine_accumulate.hide();self.fine_clear.setVisible(cut or multi)
        if multi and not self.view.cut_stage:
            self.update_selection_preview();self.fine_hint.setText("Multiple is on. Click pieces with the active tool; right-click to deselect.");return
        self.clear_fine()
    def fine_multiple_changed(self,checked):
        if not hasattr(self,"fine_clear") or not hasattr(self,"view") or self.view.cut_stage:return
        self.fine_clear.setVisible(bool(checked or self.fine_granularity.currentIndex()==3))
        self.fine_hint.setText("Multiple is on. Click pieces with the active tool; right-click or click a selected piece again to deselect." if checked else "Multiple is off. The next click replaces the highlight.")
    def clear_fine(self):
        self.record_selection_change(self.fine_selected,None)
        self.region_bank={};self.region_selected=set();self.finish_regions.hide()
        self._hide_seam_delete();self.seam_deleted=[]
        self.view.cut_stage=0;self.view.cut_line=None;self.view.cut_drag=False;self.view.cut_points=[];self.view.cut_closed=False;self.draw_cut.hide();self.draw_path.hide();self.cut_shape.hide();self.confirm_path.hide();self.undo_point.hide();self.cut_history=[];self.update_fine_undo()
        self.fine_selected=None;self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False);self.transfer_piece.setEnabled(False)
        self.fine_hint.setText("Multiple is on. Click pieces with the active tool, then Add or Remove together." if self.fine_multiple.isChecked() else "Click a piece to show its Add or Remove action.")
        self.isolate(self.parts.currentItem(),None)
    def begin_fine(self,checked):
        self.selection_history=[];self.fine_selected=None;self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False);self.transfer_piece.setEnabled(False)
        if checked:
            self.isolation.blockSignals(True);self.isolation.setChecked(False);self.isolation.blockSignals(False)
            self.fine_hint.setText("Open the selected panel, then select geometry. Cyan moves; yellow stays fixed. Ctrl-click applies the only valid Add or Remove action. Mixed selections need an explicit choice.")
        self.isolate(self.parts.currentItem(),None)
    def quick_apply_fine(self):
        # A Ctrl-click is never a guess, never steals another moving part, and
        # uses the same reversible membership operation as the visible buttons.
        if not self.fine_edit.isChecked() or self.view.cut_stage or self.fine_selected is None or not len(self.fine_selected):return
        item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
        if self.candidates.get(name,{}).get("role") not in ("door","steering","wheel","bonnet","hatch","boot"):return
        owner=next((self.all_parts[i][1]-1 for i,label in enumerate(self.labels) if label==name),None)
        if owner is None:return
        selected=np.asarray(self.fine_selected,dtype=np.int64);members=self.face_owner[selected]
        if np.all(members==owner):self.apply_fine(False)
        elif np.all(members<0):self.apply_fine(True)
        else:self.fine_hint.setText("Mixed or already assigned pieces: choose Add or Remove explicitly.")
    def apply_fine(self,add):
        item=self.parts.currentItem()
        if item is None or self.fine_selected is None:return
        name=item.data(Qt.UserRole)
        if not name or self.candidates.get(name,{}).get("role") not in ("door","steering","wheel","bonnet","hatch","boot"):return
        # Removing only changes membership of the selected door; other parts are preserved.
        owner=next((self.all_parts[i][1]-1 for i,label in enumerate(self.labels) if label==name),None)
        if owner is None:return
        selected=np.asarray(self.fine_selected,dtype=np.int64)
        panel=self.candidates.get(name,{}).get("role") in ("bonnet","boot","hatch")
        selected=selected[(self.face_owner[selected]==-1) if add else (self.face_owner[selected]==owner)]
        if not len(selected):self.fine_hint.setText("No eligible pieces selected. Remove a piece from its existing moving group first.");return
        if not panel and len(selected)>25000:
            self.fine_hint.setText("This component is too large to change safely. Use Cut region or Single triangle.");return
        self.selection_history=[]
        self.fine_history.append({"overrides":{str(int(f)):self.face_overrides.get(str(int(f))) for f in selected},"door":name,"selection":self.fine_selected.copy(),"changed":selected.copy(),"action":"add" if add else "remove","cuts":[x.copy() for x in self.cut_history],"edit_state":self.edit_snapshot()});self.cut_history=[];self.update_fine_undo()
        if not add:self.detach_emptied_groups(selected)
        for face in selected:self.face_overrides[str(int(face))]=name if add else ""
        save_review(self.current,{"source":str(self.current),"movable":self.decisions,"motions":self.motions,"face_overrides":self.face_overrides})
        bank={g:ids.copy() for g,ids in self.region_bank.items()} if self.view.cut_stage==5 else {}
        self.refresh_fine(name)
        if bank:
            # Face-region membership persists, even when assigned triangles
            # have changed their displayed door-open pose.
            self.region_bank=bank;self.region_selected=set();self.fine_selected=None;self.view.cut_stage=5;self.view.seam=None
            self.finish_regions.show();self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False);self.preview_cut_regions();self.update_fine_undo()
            self.fine_hint.setText("Pieces added." if add else "Pieces removed.")
            self.fine_hint.setText(self.fine_hint.text()+" Select other cut pieces or Finish using these cuts.")
            return
        self.fine_selected=selected.copy();self.cancel_cut_ui()
        self.fine_hint.setText((f"{len(selected):,} triangles " if self.control_mode=="complete" else "")+("Added to moving part." if add else "Removed from moving part.")+" Test it again.")
    def transfer_whole_group(self):
        if not self.fine_edit.isChecked() or self.view.cut_stage:return
        item=self.parts.currentItem();target=item.data(Qt.UserRole) if item else None
        names=[name for name in self.review_original[4] if name!=target and self.candidates.get(name,{}).get("role") not in ("wheel","steering","sliding-window candidate") and self.has_review_geometry(name)]
        if not names:self.fine_hint.setText("No eligible detected groups remain.");return
        labels=[f"{name} ({len(self.geometry_group_faces(name)):,} triangles)" for name in names]
        answer,ok=QInputDialog.getItem(self,"Transfer whole group","Transfer all geometry of this detected group into the selected moving part:",labels,0,False)
        if not ok:return
        self.fine_selected=self.geometry_group_faces(names[labels.index(answer)])
        self.transfer_fine()
    def transfer_fine(self):
        if not self.fine_edit.isChecked() or self.view.cut_stage or self.fine_selected is None:return
        current=self.parts.currentItem();name=current.data(Qt.UserRole) if current else None
        roles=("door","bonnet","boot","hatch","wheel")
        if self.candidates.get(name,{}).get("role") not in roles:return
        names=self.review_original[4];owner=names.index(name)
        selected=np.asarray(self.fine_selected,dtype=np.int64)
        eligible=selected[(self.face_owner[selected]>=0)&(self.face_owner[selected]!=owner)]
        protected={"wheel","steering","sliding-window candidate"}
        source_tags={int(x) for x in np.unique(self.face_owner[eligible]) if self.candidates.get(names[int(x)],{}).get("role") not in protected and (self.candidates[name]["role"]!="wheel" or self.decisions.get(names[int(x)]) is not True)}
        faces=eligible[np.isin(self.face_owner[eligible],list(source_tags))]
        if not len(faces):self.fine_hint.setText("No transferable panel geometry. Wheels, glass and steering are protected.");return
        sources=", ".join(names[i] for i in sorted(source_tags))
        if sav_message(self,"Transfer selected geometry",f"Move {len(faces):,} triangles from {sources} to {name}? The existing owners lose only these faces; Undo restores both groups.",kind="question")!=QMessageBox.Yes:return
        self.fine_history.append({"overrides":{str(int(f)):self.face_overrides.get(str(int(f))) for f in faces},"door":name,"selection":selected.copy(),"changed":faces.copy(),"action":"transfer","cuts":[],"edit_state":self.edit_snapshot()})
        self.detach_emptied_groups(faces,name)
        for f in faces:self.face_overrides[str(int(f))]=name
        self.save_geometry_review();self.refresh_fine(name);self.fine_selected=faces.copy();self.update_selection_preview()
        self.fine_hint.setText(f"Transferred {len(faces):,} triangles to {name}. Test motion and confirm the destination.")
    def refresh_fine(self,name):
        self.draw_cut.hide();self.view.cut_stage=0;self.view.cut_line=None;self.view.cut_drag=False
        angle=self.door_angle.value();view=self.view;camera={k:getattr(view,k) for k in ("pitch","yaw","distance","target","pan","free_look")}
        self.fine_selected=None;self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False);self.transfer_piece.setEnabled(False)
        self.toggle_smart(True)
        for i in range(self.parts.count()):
            if self.parts.item(i).data(Qt.UserRole)==name:self.parts.setCurrentRow(i);break
        self.door_angle.setValue(angle)
        for k,val in camera.items():setattr(view,k,val)
        view.update()
    def update_fine_undo(self):
        pending=bool(self.view.cut_stage);cuts=bool(self.cut_history)
        if self.view.cut_stage==5 and self.region_bank:
            self.undo_piece.setText("Clear selected cut pieces");self.undo_piece.setEnabled(bool(self.region_selected));return
        self.undo_piece.setText("Undo last stroke" if self.view.cut_stage in (4,5) and self.view.seam is not None and self.view.seam.strokes else "Undo last cut point" if self.view.cut_stage==3 and self.view.cut_points else "Cancel current cut" if pending else "Undo last cut" if cuts else f"Undo last {self.fine_history[-1]['action']} ({len(self.fine_history[-1]['changed']):,} triangles)" if self.fine_history else "Undo last piece correction")
        self.undo_piece.setEnabled(pending or cuts or bool(self.fine_history))
    def undo_fine(self):
        if self.view.cut_stage==5 and self.region_bank:
            self.region_selected=set();self.fine_selected=None;self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False);self.preview_cut_regions();self.update_fine_undo();return
        # Undo an in-progress or unconfirmed cut before touching project data.
        if self.view.cut_stage in (4,5) and self.view.seam is not None and self.view.seam.strokes:
            self.undo_surface_stroke();return
        if self.view.cut_stage==3 and self.view.cut_points:
            self.undo_cut_point();return
        if self.view.cut_stage:
            self.view.cancel_cut();self.fine_hint.setText("Cut cancelled; original selection restored.");return
        if self.cut_history:
            self.fine_selected=self.cut_history.pop();self.cancel_cut_ui()
            self.fine_hint.setText("Cut undone; previous selection restored. Door membership unchanged.");return
        if not self.fine_history:return
        entry=self.fine_history.pop();name=entry["door"]
        for face,old in entry["overrides"].items():
            if old is None:self.face_overrides.pop(face,None)
            else:self.face_overrides[face]=old
        if "edit_state" in entry:self.restore_edit_snapshot(entry["edit_state"])
        self.update_fine_undo()
        self.save_geometry_review()
        self.refresh_fine(name)
        if entry["action"]=="delete":
            self.fine_selected=None;self.sync_geometry_edit_controls();self.delete_note.setText("Geometry restored.");return
        self.fine_selected=entry["changed"].copy();self.cut_history=entry["cuts"];self.cancel_cut_ui()
        direction="returned to their previous group" if entry["action"]=="add" else "reattached to the door"
        side="steering wheel" if "steering" in name.lower() else "left door" if "left" in name.lower() else "right door" if "right" in name.lower() else "door"
        self.fine_hint.setText(f"Undo {entry['action'].title()} ({side}): {len(self.fine_selected):,} yellow triangles restored to previous membership.")
    def start_steering_box(self):
        name=self.parts.currentItem().data(Qt.UserRole)
        if name not in getattr(self,"steering_refs",{}):return
        self.door_angle.setValue(0);self.fine_edit.setChecked(True)
        owner=next((self.all_parts[i][1]-1 for i,label in enumerate(self.labels) if label==name),None)
        center,axis,scale,width=self.steering_refs[name];axis=axis/max(np.linalg.norm(axis),1e-9)
        u=np.cross([0.,1.,0.],axis);u=u/max(np.linalg.norm(u),1e-9);v=np.cross(axis,u)
        if v[1]<0:u=-u;v=-v
        self.box_origin=center.copy();self.box_axes=np.stack((u,v,axis));self.box_scale=scale
        pts=[];centroids=[];ids_all=[]
        for p,ids in zip(self.all_parts,self.face_maps):
            tri=p[2][p[-1].reshape(-1,3)]
            eligible=np.isin(self.face_owner[ids],[-1,owner])
            if eligible.any():centroids.append(tri[eligible].mean(1));ids_all.append(ids[eligible])
            own=self.face_owner[ids]==owner
            if own.any():pts.append(tri[own].reshape(-1,3))
        if not pts:return
        self.box_face_ids=np.concatenate(ids_all);self.box_points=(np.concatenate(centroids)-center)@self.box_axes.T
        coords=(np.concatenate(pts)-center)@self.box_axes.T;lo=coords.min(0);hi=coords.max(0)
        self.box_drag_values=np.column_stack((-lo,hi)).ravel()*1000/scale+6
        for i,spin in enumerate(self.box_values):
            spin.blockSignals(True);spin.setValue(float(self.box_drag_values[i]));spin.blockSignals(False)
        self.box_active=True;self.steering_box_panel.show();self.steering_box_btn.hide();self.preview_steering_box()
    def move_box_face(self,index,delta):
        if not self.box_active:return
        spin=self.box_values[index];spin.setValue(spin.value()+delta/self.box_scale*1000.)
    def preview_steering_box(self):
        if not self.box_active:return
        values=np.array([spin.value() for spin in self.box_values])*self.box_scale/1000.;lo=-values[::2];hi=values[1::2]
        if np.any(hi-lo<.001):
            self.box_apply.setEnabled(False);self.fine_hint.setText("The box faces overlap. Expand the box.");return
        axes=self.box_axes;center=self.box_origin;mid=(lo+hi)/2
        corners=np.array([[x,y,z] for x in (lo[0],hi[0]) for y in (lo[1],hi[1]) for z in (lo[2],hi[2])])
        self.view.steering_box=corners@axes+center;handles=[]
        for i in range(3):
            for side in (-1,1):
                position=mid.copy();position[i]=lo[i] if side<0 else hi[i];handles.append((position@axes+center,axes[i]*side))
        self.view.box_handles=handles
        inside=np.all((self.box_points>=lo)&(self.box_points<=hi),axis=1)
        self.box_selected=self.box_face_ids[inside];self.fine_selected=self.box_selected.copy()
        self.isolate(self.parts.currentItem(),None);self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False);self.draw_cut.hide();self.draw_path.hide()
        self.box_apply.setEnabled(0<len(self.box_selected)<max(60000,len(self.face_owner)*.15))
        self.fine_hint.setText(f"Box preview: {len(self.box_selected):,} yellow triangles will become the steering wheel. Other geometry stays fixed.")
        self.view.update()
    def cancel_steering_box(self):
        self.box_active=False;self.view.steering_box=None;self.view.box_handles=[];self.view.box_drag=None;self.steering_box_panel.hide();self.steering_box_btn.show();self.clear_fine()
    def apply_steering_box(self):
        if not self.box_active or not self.box_apply.isEnabled():return
        name=self.parts.currentItem().data(Qt.UserRole);owner=next((self.all_parts[i][1]-1 for i,label in enumerate(self.labels) if label==name),None)
        picked=np.asarray(self.box_selected,int);add=picked[self.face_owner[picked]!=owner];remove=np.setdiff1d(np.flatnonzero(self.face_owner==owner),picked);changed=np.unique(np.r_[add,remove])
        if not len(changed):self.cancel_steering_box();self.fine_hint.setText("Wheel already matches the box.");return
        self.fine_history.append({"overrides":{str(int(f)):self.face_overrides.get(str(int(f))) for f in changed},"door":name,"selection":changed.copy(),"changed":changed.copy(),"action":"box","cuts":[]})
        for f in add:self.face_overrides[str(int(f))]=name
        for f in remove:self.face_overrides[str(int(f))]=""
        save_review(self.current,{"source":str(self.current),"movable":self.decisions,"motions":self.motions,"face_overrides":self.face_overrides})
        self.box_active=False;self.view.steering_box=None;self.view.box_handles=[];self.refresh_fine(name);self.fine_selected=changed;self.cancel_cut_ui()
        self.fine_hint.setText(f"Box confirmed: {len(add):,} faces added, {len(remove):,} returned to fixed cabin.")
    def start_steering_plane(self):
        name=self.parts.currentItem().data(Qt.UserRole)
        if name not in getattr(self,"steering_refs",{}):return
        self.door_angle.setValue(0);self.fine_edit.setChecked(True)
        owner=next((self.all_parts[i][1]-1 for i,label in enumerate(self.labels) if label==name),None)
        self.plane_source=np.asarray(self.fine_selected if self.fine_selected is not None else np.flatnonzero(self.face_owner==owner),dtype=int).copy()
        # The tool only cuts the selected component, never unrelated geometry.
        self.plane_source=self.plane_source[np.isin(self.face_owner[self.plane_source],[-1,owner])]
        if not len(self.plane_source):return
        self.plane_active=True;self.steering_plane_box.show();self.steering_plane_btn.hide();self.preview_steering_plane()
    def preview_steering_plane(self):
        if not self.plane_active:return
        name=self.parts.currentItem().data(Qt.UserRole)
        if name not in self.steering_refs:return
        center,axis,scale,width=self.steering_refs[name];axis=axis/np.linalg.norm(axis)
        u=np.cross([0.,1.,0.],axis);u=u/max(np.linalg.norm(u),1e-9);v=np.cross(axis,u)
        plane=center+axis*(self.plane_depth.value()*scale/1000.);half=self.plane_size.value()*scale/2000.
        self.view.steering_quad=np.array([plane-half*u-half*v,plane+half*u-half*v,plane+half*u+half*v,plane-half*u+half*v])
        front=[];back=[]
        for p,ids in zip(self.all_parts,self.face_maps):
            hit=np.isin(ids,self.plane_source)
            if not hit.any():continue
            c=p[2][p[-1].reshape(-1,3)[hit]].mean(1)-plane
            within=(np.abs(c@u)<=half)&(np.abs(c@v)<=half);keep=(c@axis>=0)
            if self.plane_flip.isChecked():keep=~keep
            front.extend(ids[hit][within&keep]);back.extend(ids[hit][within&~keep])
        self.plane_front=np.asarray(front,int);self.plane_back=np.asarray(back,int)
        self.fine_selected=self.plane_front.copy();self.isolate(self.parts.currentItem(),None)
        self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False);self.draw_cut.hide();self.draw_path.hide()
        self.plane_apply.setEnabled(bool(len(self.plane_front)))
        self.fine_hint.setText(f"Plane preview: {len(front):,} driver-side faces; {len(back):,} dashboard-side faces. Confirm to assign.")
    def cancel_steering_plane(self):
        self.plane_active=False;self.view.steering_quad=None;self.steering_plane_box.hide();self.steering_plane_btn.show();self.clear_fine()
    def apply_steering_plane(self):
        if not self.plane_active:return
        name=self.parts.currentItem().data(Qt.UserRole);owner=next((self.all_parts[i][1]-1 for i,label in enumerate(self.labels) if label==name),None)
        add=self.plane_front[self.face_owner[self.plane_front]!=owner];remove=self.plane_back[self.face_owner[self.plane_back]==owner]
        changed=np.unique(np.r_[add,remove])
        if not len(changed):self.fine_hint.setText("No membership changes needed.");return
        self.fine_history.append({"overrides":{str(int(f)):self.face_overrides.get(str(int(f))) for f in changed},"door":name,"selection":changed.copy(),"changed":changed.copy(),"action":"plane","cuts":[]})
        for f in add:self.face_overrides[str(int(f))]=name
        for f in remove:self.face_overrides[str(int(f))]=""
        save_review(self.current,{"source":str(self.current),"movable":self.decisions,"motions":self.motions,"face_overrides":self.face_overrides})
        self.plane_active=False;self.view.steering_quad=None;self.refresh_fine(name);self.fine_selected=changed;self.cancel_cut_ui()
        self.fine_hint.setText(f"Steering split confirmed: {len(add):,} faces added and {len(remove):,} returned to fixed cabin.")
    def review(self,checked):
        item=self.parts.currentItem()
        if item is None or not item.data(Qt.UserRole):return
        name=item.data(Qt.UserRole)
        if checked and self.candidates.get(name,{}).get("role")=="sliding-window candidate" and not self._rolling_glass_supported(name):
            self.movable.blockSignals(True);self.movable.setChecked(False);self.movable.blockSignals(False);return
        if checked and self.smart_mode and not self.has_review_geometry(name):
            self.movable.blockSignals(True);self.movable.setChecked(False);self.movable.blockSignals(False);self.review_guide.setText("No source geometry in this candidate. It stays fixed.");checked=False
        self.decisions[name]=bool(checked)
        item.setForeground(Qt.GlobalColor.green if checked else Qt.GlobalColor.gray)
        save_review(self.current,{"source":str(self.current),"movable":self.decisions,"motions":self.motions,"face_overrides":self.face_overrides})
        self._review_compact_summary()
    def review_motion(self,kind):
        item=self.parts.currentItem()
        if item is None or not item.data(Qt.UserRole):return
        name=item.data(Qt.UserRole)
        if self.candidates.get(name,{}).get("role")=="sliding-window candidate":return
        self.motions[name]={**self.motions.get(name,{}),"kind":kind,"axis":self.motion_axis.currentText(),"travel":self.travel.value(),"units":"meters" if kind=="Sliding" else "degrees","verified":False}
        if kind not in ("Fixed","Unreviewed") and (not self.smart_mode or self.has_review_geometry(name)):
            self.decisions[name]=True;self.movable.setChecked(True);item.setForeground(Qt.GlobalColor.green)
        elif kind=="Fixed" or (self.smart_mode and not self.has_review_geometry(name)):
            self.decisions[name]=False;self.movable.setChecked(False);item.setForeground(Qt.GlobalColor.gray)
        else:
            self.decisions.pop(name,None);self.movable.blockSignals(True);self.movable.setChecked(False);self.movable.blockSignals(False)
        self.travel.setSuffix(" m" if kind=="Sliding" else " °")
        save_review(self.current,{"source":str(self.current),"movable":self.decisions,"motions":self.motions,"face_overrides":self.face_overrides})
        self._review_compact_summary()
    def save_panel_hinge(self,*_):
        item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
        group=getattr(self,"review_motion_groups",{}).get(name)
        if not group or group.get("role") not in ("door","bonnet","hatch","boot"):return
        motion=self.motions.setdefault(name,{})
        motion["hinge"]={"mode":"gullwing" if self.hinge_mode.currentIndex()==1 else "side","edge":"rear" if self.hinge_edge.currentIndex()==1 else "front","angle":self.hinge_limit.value()}
        save_review(self.current,{"source":str(self.current),"movable":self.decisions,"motions":self.motions,"face_overrides":self.face_overrides})
        self.isolate(item,None)
    def isolate(self,current,previous):
        if self.all_parts is None or current is None:return
        if getattr(self,"trial_door_active",False):self.trial_door_active=False;self.trial_door_undo.hide();self.trial_door_accept.hide()
        name=current.data(Qt.UserRole)
        self._show_review_groups();self.view.lines=[];self.view.focus=None
        role=self.candidates.get(name,{}).get("role");issteer=role=="steering";isdoor=role in ("door","steering","bonnet","hatch","boot")
        self.door_test.setVisible(isdoor);self.door_test.setTitle("STEERING ROTATION PREVIEW" if issteer else "DOOR MOTION PREVIEW")
        advanced=self.control_mode=="complete"
        self.hinge_options.setVisible(not advanced and role=="door")
        hinge_show=advanced or self.hinge_options.isChecked()
        self.hinge_type_label.setVisible(role=="door");self.hinge_mode.setVisible(role=="door");self.hinge_edge.setVisible(role=="door" and hinge_show);self.hinge_limit.setVisible(not issteer and hinge_show)
        self.door_guide.setText("Turn the steering wheel to check what moves." if issteer else "Open the door to check what moves.")
        self.door_test.setTitle(self.review_part_label(name).upper() if isdoor else "DOOR MOTION PREVIEW")
        if isdoor and not issteer:
            from door_motion import settings
            cfg=settings(getattr(self,"review_motion_groups",{}).get(name,{}),self.motions.get(name))
            for control in (self.hinge_mode,self.hinge_edge,self.hinge_limit):control.blockSignals(True)
            self.hinge_mode.setCurrentIndex(int(cfg["mode"]=="gullwing"));self.hinge_edge.setCurrentIndex(int(cfg["edge"]=="rear"));self.hinge_limit.setValue(round(cfg["angle"]))
            for control in (self.hinge_mode,self.hinge_edge,self.hinge_limit):control.blockSignals(False)
        self.test_motion.setText("Test steering rotation" if issteer else "Close door" if self.door_angle.value() else "Open door")
        self.steering_plane_btn.setVisible(issteer and not self.plane_active and not self.box_active);self.steering_plane_box.setVisible(issteer and self.plane_active);self.steering_box_btn.setVisible(issteer and not self.plane_active and not self.box_active);self.steering_box_panel.setVisible(issteer and self.box_active)
        self.add_piece.setText("Add highlighted piece to steering wheel?" if issteer else "Add highlighted piece to door?")
        self.remove_piece.setText("Remove highlighted piece from steering wheel?" if issteer else "Remove highlighted piece from door?")
        if previous is not None and previous is not current:
            self.selection_history=[]
            self.region_bank={};self.region_selected=set();self.finish_regions.hide()
            self._hide_seam_delete();self.seam_deleted=[];self.view.seam=None
            self.plane_active=False;self.view.steering_quad=None;self.steering_plane_box.hide();self.box_active=False;self.view.steering_box=None;self.view.box_handles=[];self.steering_box_panel.hide()
            self.cut_history=[];self.view.cut_stage=0;self.view.cut_line=None;self.view.cut_drag=False;self.view.cut_points=[];self.view.cut_closed=False;self.draw_cut.hide();self.draw_path.hide();self.cut_shape.hide();self.confirm_path.hide();self.undo_point.hide();self.update_fine_undo()
            self.fine_selected=None;self.add_piece.setEnabled(False);self.remove_piece.setEnabled(False);self.transfer_piece.setEnabled(False)
            self.door_angle.blockSignals(True);self.door_angle.setValue(0);self.door_angle.blockSignals(False)
        self.door_angle_label.setText(f"{self.door_angle.value()}% open" if advanced else "Closed" if not self.door_angle.value() else "Open" if self.door_angle.value()==100 else "Partly open")
        if self.smart_mode:
            for row,col in zip(self.view.rows,self._review_display_palette()):row["linear"]=col
        if name=="@glass_all":
            for item in self.glass_children:item.setHidden(False)
        self.movable.blockSignals(True)
        self.movable.setEnabled(name not in (None,"@glass_all","Other geometry") and (not self.smart_mode or self.has_review_geometry(name))); self.movable.setChecked(self.decisions.get(name,False) and name!="Other geometry")
        self.movable.blockSignals(False)
        motion=self.motions.get(name,{})
        for control in (self.motion,self.motion_axis,self.travel):control.blockSignals(True);control.setEnabled(name not in (None,"@glass_all","Other geometry"))
        self.motion.setCurrentText(motion.get("kind","Unreviewed"))
        self.motion_axis.setCurrentText(motion.get("axis","Not set"))
        self.travel.setValue(motion.get("travel",0.))
        self.travel.setSuffix(" m" if motion.get("kind")=="Sliding" else " °")
        for control in (self.motion,self.motion_axis,self.travel):control.blockSignals(False)
        if name is None:
            self.view.parts=self.all_parts;self.details.setPlainText(self.info)
        else:
            parts=Parts()
            glass_view=self.smart_mode and (role=="sliding-window candidate" or name=="@glass_all")
            display_parts,display_maps=review_glass_display(self.all_parts,self.face_maps,self.review_glass_owner) if glass_view else (self.all_parts,self.face_maps)
            display_names=self.review_original[4] if self.smart_mode else []
            for i,p in enumerate(display_parts):
                label=display_names[p[1]-1] if glass_view and p[1]>0 else "Other geometry" if glass_view else self.labels[i]
                if label==name or (name=="@glass_all" and label.startswith("Glass")):
                    parts.append(p)
                    if not glass_view and getattr(self.all_parts,"source",[]):parts.source.append(self.all_parts.source[i])
            if glass_view and role=="sliding-window candidate" and not self._glass_edit_active and self.glass_preview_slider.value():
                drop=(self.review_motion_groups[name]["hi"][1]-self.review_motion_groups[name]["lo"][1])*self.review_model_scale*.95*self.glass_preview_slider.value()/100
                moved=Parts()
                for q in display_parts:
                    if any(q is x for x in parts):
                        mesh,mat,v,n,ix=q;moved.append((mesh,mat,(v-np.array([0,drop,0])).astype("f"),n,ix))
                    else:moved.append(q)
                display_parts=moved;parts=Parts();parts.extend(q for q in moved if q[1]>0 and display_names[q[1]-1]==name)
            self.view.parts=parts if self.isolation.isChecked() and parts else display_parts
            if isdoor and parts and self.door_angle.value():
                side=-1 if "left" in name.lower() else 1
                if issteer and name in getattr(self,"steering_refs",{}):
                    pivot,axis_vector,_,_=self.steering_refs[name];pivot=self.steering_pivots.get(name,pivot)
                    angle=math.radians(self.door_angle.value()*45/100);axis_vector=axis_vector/np.linalg.norm(axis_vector)
                    x,y,z=axis_vector;K=np.array([[0,-z,y],[z,0,-x],[-y,x,0.]])
                    rotation=np.eye(3)+math.sin(angle)*K+(1-math.cos(angle))*(K@K)
                    axis_line=axis_vector
                else:
                    from door_motion import definition,preview_front_sign,rotation as panel_rotation
                    g=self.review_motion_groups[name];groups=list(self.review_motion_groups.values());spec=definition(g,groups,self.motions.get(name),front_override=preview_front_sign(groups))
                    pivot=(np.asarray(spec["pivot"])-self.review_model_center)*self.review_model_scale
                    axis_line=np.asarray(spec["axis"]);rotation=panel_rotation(axis_line,spec["angle"]*self.door_angle.value()/100)
                moving={name}
                # Only the geometry actually exported with this part moves.
                preview=Parts()
                for label,p in zip(self.labels,self.all_parts):
                    if self.isolation.isChecked() and label not in moving:continue
                    m,mat,v,n,ix=p
                    if label in moving:p=(m,mat,((v-pivot)@rotation.T+pivot).astype("f"),(n@rotation.T).astype("f"),ix)
                    preview.append(p)
                self.view.parts=preview
                self.view.lines.append(((1.,.35,.65),pivot-axis_line*.09,pivot+axis_line*.09))
            if self.smart_mode and parts:
                for i in {p[1] for p in parts}:self.view.rows[i]["linear"]=review_colour(role or "sliding-window candidate")
            elif self.island_mode and parts:self.view.focus=("material",parts[0][1])
            candidate=self.candidates.get(name,mesh_candidate(name))
            if name=="@glass_all":candidate={"name":"Glass • all windows","role":"Glass collection","confidence":"All six panes; choose an individual child for separate motion."}
            if parts:
                lo=np.min([p[2].min(0) for p in parts],axis=0);hi=np.max([p[2].max(0) for p in parts],axis=0)
                import itertools
                corners=list(itertools.product(*zip(lo,hi)))
                for a in corners:
                    for b in corners:
                        if sum(x!=y for x,y in zip(a,b))==1 and a<b:self.view.lines.append((review_colour(role or "sliding-window candidate")[:3] if self.smart_mode else (1.0,.22,.75),a,b))
            plain=f"{name}\nRole: {candidate['role']}\nTriangles: {sum(len(p[-1])//3 for p in parts):,}\n\nWhy suggested: {candidate.get('confidence','Review this part visually.')}\n\nMark movable only if this piece actually moves. Leave fixed parts attached to the body."
            if self.technical.isChecked():plain+="\n\n"+json.dumps(candidate,indent=2)
            self.details.setPlainText(plain)
        if self.island_mode and self.face_maps:
            self.display_face_maps=list(self.face_maps)
            if self.smart_mode and name is None:
                self.view.parts,self.display_face_maps=review_glass_display(self.all_parts,self.face_maps,self.review_glass_owner)
            elif self.smart_mode and (role=="sliding-window candidate" or name=="@glass_all"):
                self.display_face_maps=([ids for p,ids in zip(display_parts,display_maps) if any(p is q for q in parts)] if self.isolation.isChecked() and parts else display_maps)
            elif self.smart_mode and not self.fine_edit.isChecked():
                # Recolour glass after any hinge preview, preserving that motion and
                # its actual owner. Isolated groups retain their original source ids.
                maps=([ids for label,ids in zip(self.labels,self.face_maps) if label==name]
                      if self.isolation.isChecked() and parts else self.face_maps)
                if len(maps)==len(self.view.parts):
                    self.view.parts,self.display_face_maps=review_glass_display(self.view.parts,maps,self.review_glass_owner)
            if (isdoor or role=="wheel") and self.fine_edit.isChecked() and self.fine_selected is not None and not self.isolation.isChecked():
                highlight=Parts();mapping=[];selected=np.asarray(self.fine_selected)
                for p,face_ids in zip(self.view.parts,self.face_maps):
                    m,mat,v,n,ix=p;tri=ix.reshape(-1,3);hit=np.isin(face_ids,selected)
                    if (~hit).any():highlight.append((m,mat,v,n,tri[~hit].ravel()));mapping.append(face_ids[~hit])
                    if hit.any():
                        owner=next((self.all_parts[i][1]-1 for i,label in enumerate(self.labels) if label==name),None)
                        on_part=hit&(self.face_owner[face_ids]==owner)
                        off_part=hit&~on_part
                        if off_part.any():highlight.append((m,self.fine_mat,v,n,tri[off_part].ravel()));mapping.append(face_ids[off_part])
                        if on_part.any():highlight.append((m,self.fine_owned_mat,v,n,tri[on_part].ravel()));mapping.append(face_ids[on_part])
                        # True selected-face perimeter, welded by position across UV seams.
                        tv=v[tri[hit]];pts,inv=np.unique(np.round(tv.reshape(-1,3)/.00015).astype(np.int64),axis=0,return_inverse=True)
                        t=inv.reshape(-1,3);edges=np.sort(np.concatenate([t[:,[0,1]],t[:,[1,2]],t[:,[2,0]]]),axis=1)
                        edge,count=np.unique(edges,axis=0,return_counts=True);boundary=edge[count==1]
                        for a,b in boundary:self.view.lines.append(((1.,.92,.22),pts[a]*.00015,pts[b]*.00015))
                self.view.parts=highlight;self.display_face_maps=mapping
                if not self.view.cut_stage:self.fine_membership_status(False)
        if self.smart_mode and role=="wheel" and not self.fine_edit.isChecked() and not self._correction_pending():
            from addon_commit import review_preview,committed
            records=committed(getattr(self,"_addon_placements",[]))
            if self.isolation.isChecked():records=[r for r in records if r.get("target_group",r.get("mount_group"))==name]
            if records and len(self.view.parts)==len(self.display_face_maps):
                try:self.view.parts,self.display_face_maps=review_preview(self,self.view.parts,self.display_face_maps,records)
                except Exception as exc:self.review_guide.setText("Committed add-on needs review: "+str(exc))
        if name is None and self.smart_mode and self.control_mode=="easy" and not self._correction_pending():self._show_easy_review()
        if self.view.cut_stage==5 and self.region_bank:self.preview_cut_regions()
        self.view.update();self._sync_review_correction_panel()
    def export(self):
        try:
            source=self.current
            if source.suffix.lower() in (".glb",".gltf"):
                self.review_guide.setText("Compiling native geometry, materials and three detail levels…")
                QApplication.processEvents()
                name=re.sub(r"[^a-z0-9_]","_",("sav_"+source.stem).lower())[:44]
                proc=subprocess.run(worker_args("compile_glb",str(source),"--name",name),
                                    cwd=HOME,capture_output=True,text=True,timeout=600)
                log=DATA/"last-compile.log";log.write_text(proc.stdout+"\n"+proc.stderr,encoding="utf-8")
                if proc.returncode:raise ValueError("Native compilation refused; see "+str(log)+"\n"+proc.stderr[-650:])
                marker=next((x.split("=",1)[1] for x in proc.stdout.splitlines() if x.startswith("COMPILE_OUTPUT=")),None)
                if not marker:raise ValueError("Compiler did not report a validated output.")
                source=Path(marker)/(name+"_hi.zft")
            if source.suffix.lower()!=".zft":raise ValueError("Native ZFT source required.")
            out=DATA/"exports"/f"{source.stem}-{time.time_ns()}"
            out.parent.mkdir(exist_ok=True)
            native(argparse.Namespace(source=source,carrier=require_path("carrier"),out=out,name=source.stem))
            sav_message(self,"Export complete",f"Verified native parts written to:\n{out}\n\nGame files remain untouched. A catalog/placement mod is separate.",kind="information")
        except Exception as e:self.error(e)
    def error(self,e):
        sav_message(self,"SAV Imports",str(e),kind="warning")

class _GaragePreloadIdle(QObject):
    """Qt-side idle signals only. The daemon never touches a widget."""
    def __init__(self,window,warm):
        super().__init__(window);self.warm=warm
    def eventFilter(self,obj,event):
        kind=event.type()
        if kind in (QEvent.MouseButtonPress,QEvent.MouseButtonRelease,QEvent.KeyPress,QEvent.Wheel):
            self.warm.recently_active()
        elif kind==QEvent.MouseMove and event.buttons():
            self.warm.recently_active()
        return False

def _setup_garage_preload(app,window,attach=False):
    if not attach:
        window._garage_preload=None;window._garage_gpu_preload=None;return
    from garage_warmup import Warmup
    warm=Warmup();window._garage_preload=warm
    window._garage_idle_observer=_GaragePreloadIdle(window,warm)
    app.installEventFilter(window._garage_idle_observer)
    app.aboutToQuit.connect(warm.stop)
    # Start full-workshop preparation only after the user enters Review.
    try:
        from garage_gpu_preload import attach_gpu_preload
        attach_gpu_preload(app,window,warm)
    except Exception as exc:print("Optional startup GPU preload unavailable:",exc,flush=True)

def main():
    app,splash=(_startup_app,_startup_splash) if _startup_app is not None else _startup_application()
    splash.stage(2,"Setting up your workspace")
    w=Studio();w.show()
    splash.stage(3,"Workspace ready")
    splash.finish(w)
    _setup_garage_preload(app,w)
    if len(sys.argv)>1:w.open(Path(sys.argv[1]))
    if "--islands" in sys.argv:
        w.islands_btn.setChecked(True);w.toggle_raw(True)
    if "--groups" in sys.argv:
        w.smart_btn.setChecked(True);w.toggle_smart(True)
    if "--fit" in sys.argv:QTimer.singleShot(50,w.fit_donor)
    if "--smoke" in sys.argv:

        QTimer.singleShot(2000,app.quit)
    return app.exec()
if __name__=="__main__":sys.exit(main())



