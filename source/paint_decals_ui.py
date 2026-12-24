from PySide6.QtWidgets import QPushButton,QComboBox,QDoubleSpinBox,QLabel,QVBoxLayout,QHBoxLayout,QFileDialog,QMessageBox,QWidget
from PySide6.QtCore import Qt,QSignalBlocker
import numpy as np
from paint_decals import read_picture,normalize,eligible,MAX_PICTURES,DEFAULT_SURFACE_MM,MIN_SURFACE_MM,MAX_SURFACE_MM

class PictureControls:
    def create_picture_controls(self,column):
        self.picture_decals=[];self._picture_pending=False
        self.picture_add=QPushButton("Add Picture");self.picture_add.setObjectName("stepButton");column.addWidget(self.picture_add)
        self.picture_add.clicked.connect(self.import_picture)
        self.picture_add.setToolTip("PNG or JPEG; up to 6 pictures and 2 MB combined saved image data. PNG transparent areas cut out; partial transparency becomes opaque or transparent.")
        self.picture_panel=QWidget();column.addWidget(self.picture_panel)
        layout=QVBoxLayout(self.picture_panel);layout.setContentsMargins(0,0,0,0)
        self.picture_select=QComboBox();layout.addWidget(self.picture_select);self.picture_select.currentIndexChanged.connect(self.sync_picture_controls)
        row=QHBoxLayout();layout.addLayout(row)
        row.addWidget(QLabel("Width (m)"));self.picture_width=QDoubleSpinBox();self.picture_width.setDecimals(2);self.picture_width.setRange(.025,3);self.picture_width.setSingleStep(.05);row.addWidget(self.picture_width)
        row.addWidget(QLabel("Angle"));self.picture_angle=QDoubleSpinBox();self.picture_angle.setRange(0,360);self.picture_angle.setSuffix("°");self.picture_angle.setSingleStep(5);row.addWidget(self.picture_angle)
        self.picture_width.editingFinished.connect(self.update_picture);self.picture_angle.editingFinished.connect(self.update_picture)
        row=QHBoxLayout();layout.addLayout(row)
        row.addWidget(QLabel("Surface offset"));self.picture_surface=QDoubleSpinBox()
        self.picture_surface.setRange(MIN_SURFACE_MM,MAX_SURFACE_MM);self.picture_surface.setDecimals(1);self.picture_surface.setSingleStep(.5)
        self.picture_surface.setSuffix(" mm");self.picture_surface.setValue(DEFAULT_SURFACE_MM)
        self.picture_surface.setToolTip("Lift the picture slightly above the paint. Default 8 mm; increase only if the decal is obscured.")
        row.addWidget(self.picture_surface);self.picture_surface.editingFinished.connect(self.update_picture)
        row=QHBoxLayout();layout.addLayout(row)
        self.picture_place=QPushButton("Place / move");self.picture_remove=QPushButton("Remove");row.addWidget(self.picture_place);row.addWidget(self.picture_remove)
        self.picture_place.clicked.connect(self.begin_picture_pick);self.picture_remove.clicked.connect(self.remove_picture)
        self.picture_hint=QLabel("");self.picture_hint.setWordWrap(True);layout.addWidget(self.picture_hint)
        self.picture_panel.hide();self.view.picture_picked.connect(self.place_picture)
    def refresh_picture_list(self,selected=0):
        with QSignalBlocker(self.picture_select):
            self.picture_select.clear();self.picture_select.addItems([r["name"] for r in self.picture_decals])
            self.picture_select.setCurrentIndex(min(selected,len(self.picture_decals)-1))
        self.picture_panel.setVisible(bool(self.picture_decals));self.sync_picture_controls()
    def sync_picture_controls(self,*_):
        self._picture_pending=False;self.view.picture_pick_active=False
        row=self.selected_picture()
        if row is None:return
        with QSignalBlocker(self.picture_width),QSignalBlocker(self.picture_angle),QSignalBlocker(self.picture_surface):
            self.picture_width.setValue(row["width"]);self.picture_angle.setValue(row["angle"]);self.picture_surface.setValue(row.get("surface_mm",DEFAULT_SURFACE_MM))
        self.picture_hint.setText("Click Place / move, then click an opaque car surface." if row["centre"] is None else "Picture applied. Place / move to reposition. PNG uses cutout transparency.")
    def selected_picture(self):
        i=self.picture_select.currentIndex()
        return self.picture_decals[i] if 0<=i<len(self.picture_decals) else None
    def import_picture(self):
        if len(self.picture_decals)>=MAX_PICTURES:
            QMessageBox.warning(self,"Add Picture","A vehicle can contain up to six pictures.");return
        path,_=QFileDialog.getOpenFileName(self,"Add Picture","","Pictures (*.png *.jpg *.jpeg)")
        if not path:return
        try:row=read_picture(path);self.picture_decals=normalize(self.picture_decals+[row])
        except Exception as exc:QMessageBox.warning(self,"Add Picture",str(exc));return
        self.refresh_picture_list(len(self.picture_decals)-1);self.begin_picture_pick()
    def begin_picture_pick(self):
        if self.selected_picture() is None:return
        self._picture_pending=True;self.view.picture_pick_active=True;self.view.setCursor(Qt.CrossCursor)
        self.picture_hint.setText("Left-click a visible opaque car surface. Right-drag to orbit or scroll to zoom.")
    def place_picture(self,index):
        if not self._picture_pending or not self.paint_mode:return
        try:
            _,mat,v,n,ix=self.view.parts[index]
            if index>=getattr(self.view,"picture_base_part_count",0) or not eligible(self.view.doc["materials"][mat] if mat>=0 else {}):raise ValueError("Choose an opaque car body surface, not a wheel, glass, attached part or the showroom.")
            if index not in getattr(self.view,"picture_body_indices",set()):raise ValueError("Choose an opaque car body surface, not a wheel or glass.")
            _,j=self.view.last_face;pts=v[ix.reshape(-1,3)[j]]
            nn=np.cross(pts[1]-pts[0],pts[2]-pts[0]);nn/=np.linalg.norm(nn)
            pos=self.view.last_hit_point
            from garage_turntable import pose_from_view
            pose=pose_from_view(self.view)
            if pose.applies(self.view.parts[index][0]):
                pos=pose.matrix[:3,:3].T@(pos-pose.matrix[:3,3])
            centre=(pos/self.factor+self.center-self.get_values(self.offset))/self.scale.value()
            rotation=np.array([-1.,1.,-1.]) if self.import_yaw==180 else np.ones(3)
            row=self.selected_picture();old=dict(row);row.update(centre=(centre*rotation).tolist(),normal=(nn*rotation).tolist())
            try:
                self.refresh()
                if self.picture_select.currentIndex() not in getattr(self.view,"picture_visible_indices",set()):raise ValueError("No printable picture geometry at this location. Try another car surface.")
            except Exception:
                row.update(old);self.refresh();raise
        except Exception as exc:self.picture_hint.setText(str(exc));return
        self._picture_pending=False;self.view.picture_pick_active=False;self.view.setCursor(Qt.ArrowCursor);self.picture_hint.setText("Picture applied. Place / move to reposition. PNG uses cutout transparency.")
    def update_picture(self):
        row=self.selected_picture()
        if row is None:return
        old=dict(row);row.update(width=self.picture_width.value(),angle=self.picture_angle.value()%360,surface_mm=self.picture_surface.value())
        if row["centre"] is not None:
            try:
                self.refresh()
                if self.picture_select.currentIndex() not in getattr(self.view,"picture_visible_indices",set()):raise ValueError("No visible picture at this size or angle.")
            except Exception as exc:
                row.update(old);self.sync_picture_controls();self.refresh();self.picture_hint.setText(str(exc))
    def remove_picture(self):
        i=self.picture_select.currentIndex()
        if 0<=i<len(self.picture_decals):
            self.picture_decals.pop(i);self.refresh_picture_list(i);self.refresh()
