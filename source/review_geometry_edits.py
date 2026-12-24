"""Stable, non-destructive source-face edits. Review and export use the same IDs."""
import numpy as np
from copy import deepcopy
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget,QVBoxLayout,QHBoxLayout,QPushButton,QComboBox,QLabel,QMessageBox

DELETED="@sav-deleted-face"
def deletion_mask(overrides,count):
    mask=np.zeros(int(count),dtype=bool)
    for key,value in overrides.items():
        if value==DELETED:
            face=int(key)
            if 0<=face<count:mask[face]=True
    return mask

def face_ownership(owner,overrides,names):
    owner=owner.copy()
    lookup={name:i for i,name in enumerate(names)}
    for key,value in overrides.items():
        face=int(key)
        if 0<=face<len(owner):
            if value==DELETED:owner[face]=-2
            elif not value or value in lookup:owner[face]=lookup.get(value,-1)
    return owner

def visible_original(source,overrides):
    from viewport import Parts
    parts=Parts();maps=[];total=0
    count=sum(len(p[-1])//3 for p in source)
    gone=deletion_mask(overrides,count)
    for i,(mesh,mat,v,n,ix) in enumerate(source):
        faces=ix.reshape(-1,3);ids=np.arange(total,total+len(faces));total+=len(faces)
        keep=~gone[ids]
        if not keep.any():continue
        parts.append((mesh,mat,v,n,faces[keep].ravel()));maps.append(ids[keep])
        if getattr(source,"source",[]):parts.source.append(source.source[i])
    return parts,maps

def hide_deleted_in_fit(fit,hide):
    lengths=[len(p[-1])//3 for p in fit.source_parts]
    all_gone=deletion_mask(fit.studio.face_overrides,sum(lengths))
    chunks=np.split(all_gone,np.cumsum(lengths)[:-1])
    return [np.asarray(old,dtype=bool)|gone for old,gone in zip(hide,chunks)]

class GeometryEditsMixin:
    def make_geometry_delete_controls(self,layout,save_callback):
        self._geometry_save_review=save_callback
        self.geometry_delete_active=False
        self.geometry_delete_selection=np.empty(0,dtype=np.int64)
        self.geometry_delete_panel=QWidget()
        box=QVBoxLayout(self.geometry_delete_panel);box.setContentsMargins(0,3,0,0);box.setSpacing(5)
        title=QLabel("Edit source geometry");title.setObjectName("showroomEyebrow");box.addWidget(title)
        row=QHBoxLayout();box.addLayout(row)
        self.delete_group_btn=QPushButton("Delete selected part");self.delete_group_btn.clicked.connect(self.delete_selected_group);row.addWidget(self.delete_group_btn)
        self.delete_select_btn=QPushButton("Select pieces");self.delete_select_btn.setCheckable(True);self.delete_select_btn.toggled.connect(self.begin_geometry_delete);row.addWidget(self.delete_select_btn)
        self.delete_granularity=QComboBox();self.delete_granularity.addItems(["Connected piece","Original mesh component","One triangle"]);box.addWidget(self.delete_granularity)
        self.delete_selected_btn=QPushButton("Delete highlighted pieces");self.delete_selected_btn.clicked.connect(self.delete_selected_pieces);box.addWidget(self.delete_selected_btn)
        self.delete_note=QLabel("Original source stays unchanged. Undo restores the last geometry edit.");self.delete_note.setWordWrap(True);box.addWidget(self.delete_note)
        self.delete_undo_btn=QPushButton("Undo geometry edit");self.delete_undo_btn.clicked.connect(self.undo_fine);box.addWidget(self.delete_undo_btn)
        layout.addWidget(self.geometry_delete_panel);self.geometry_delete_panel.hide()
    def geometry_parts_screen(self):
        return bool(getattr(self,"smart_mode",False) and getattr(self,"pages",None) is not None and self.pages.currentWidget() is getattr(self,"review_page",None) and (self.control_mode=="complete" or self.review_hub_task=="all_parts") and not getattr(self,"addon_fit_active",False) and not getattr(self,"light_fit_active",False))
    def geometry_group_faces(self,name):
        if not hasattr(self,"face_owner") or not getattr(self,"review_original",None):return np.empty(0,dtype=np.int64)
        if name=="Other geometry":return np.flatnonzero(self.face_owner==-1)
        if name in (None,"@glass_all"):return np.empty(0,dtype=np.int64)
        names=self.review_original[4]
        if name not in names:return np.empty(0,dtype=np.int64)
        tag=names.index(name)
        if self.candidates.get(name,{}).get("role")=="sliding-window candidate":
            return np.flatnonzero((self.review_glass_owner==tag)&(self.face_owner!=-2))
        return np.flatnonzero(self.face_owner==tag)
    def has_review_geometry(self,name):
        return bool(len(self.geometry_group_faces(name)))
    def sync_geometry_edit_controls(self):
        if not hasattr(self,"geometry_delete_panel"):return
        visible=self.geometry_parts_screen()
        if not visible and self.geometry_delete_active:
            self.geometry_delete_active=False;self.geometry_delete_selection=np.empty(0,dtype=np.int64)
            self.delete_select_btn.blockSignals(True);self.delete_select_btn.setChecked(False);self.delete_select_btn.blockSignals(False)
        self.geometry_delete_panel.setVisible(visible)
        if not visible:return
        item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
        active=self.geometry_delete_active
        locked=self._correction_pending()
        self.delete_group_btn.setEnabled(not active and not locked and name not in (None,"Other geometry","@glass_all") and self.has_review_geometry(name))
        self.delete_select_btn.setEnabled(not locked or active)
        self.delete_granularity.setVisible(active);self.delete_selected_btn.setVisible(active)
        self.delete_selected_btn.setEnabled(active and bool(len(self.geometry_delete_selection)))
        self.delete_undo_btn.setEnabled(not active and bool(self.fine_history) and not locked)
        if active:self.view.selection_edit_active=True
    def begin_geometry_delete(self,checked):
        if checked and (not self.geometry_parts_screen() or self._correction_pending()):
            self.delete_select_btn.blockSignals(True);self.delete_select_btn.setChecked(False);self.delete_select_btn.blockSignals(False);return
        self.geometry_delete_active=bool(checked)
        self.geometry_delete_selection=np.empty(0,dtype=np.int64)
        if checked:
            self.isolation.blockSignals(True);self.isolation.setChecked(False);self.isolation.blockSignals(False)
            self.door_angle.blockSignals(True);self.door_angle.setValue(0);self.door_angle.blockSignals(False)
            self.review_display.blockSignals(True);self.review_display.setCurrentIndex(0);self.review_display.blockSignals(False)
            self._show_review_groups()
            self.delete_note.setText("Click pieces to highlight; right-click removes the highlight. Delete only when ready.")
        else:
            self.delete_note.setText("Original source stays unchanged. Undo restores the last geometry edit.")
            self.view.selection_edit_active=False
        self.isolate(self.parts.currentItem(),None)
        if checked:self.draw_geometry_delete_preview()
        self.sync_geometry_edit_controls()
    def cancel_geometry_delete(self):
        if not getattr(self,"geometry_delete_active",False):return False
        self.delete_select_btn.setChecked(False);return True
    def pick_geometry_delete(self,subtract=False):
        if not self.geometry_parts_screen():return
        hit=getattr(self.view,"last_face",None)
        if hit is None or hit[0]>=len(self.display_face_maps) or hit[1]>=len(self.display_face_maps[hit[0]]):return
        face=int(self.display_face_maps[hit[0]][hit[1]])
        if not 0<=face<len(self.face_owner) or self.face_owner[face]==-2:return
        mode=self.delete_granularity.currentIndex()
        if mode==2:ids=np.array([face],dtype=np.int64)
        else:
            if self.component_cache is None:self.component_cache={}
            weld=mode==0
            if weld not in self.component_cache:
                from door_detection import component_map
                from glb_geometry import read_geometry_source
                doc,blob=read_geometry_source(self.current);self.component_cache[weld]=component_map(doc,blob,weld=weld)
            mapping,components=self.component_cache[weld];ids=components[mapping[face]]
        ids=np.asarray(ids,dtype=np.int64);ids=ids[self.face_owner[ids]!=-2]
        if subtract:selection=np.setdiff1d(self.geometry_delete_selection,ids)
        elif np.all(np.isin(ids,self.geometry_delete_selection)):selection=np.setdiff1d(self.geometry_delete_selection,ids)
        else:selection=np.union1d(self.geometry_delete_selection,ids)
        self.geometry_delete_selection=selection
        self.draw_geometry_delete_preview();self.sync_geometry_edit_controls()
    def draw_geometry_delete_preview(self):
        from viewport import Parts
        selected=self.geometry_delete_selection
        rendered=Parts();maps=[]
        for p,ids in zip(self.all_parts,self.face_maps):
            m,mat,v,n,ix=p;faces=ix.reshape(-1,3);hit=np.isin(ids,selected)
            for mask,slot in ((~hit,mat),(hit,self.fine_mat)):
                if mask.any():rendered.append((m,slot,v,n,faces[mask].ravel()));maps.append(ids[mask])
        self.view.parts=rendered;self.display_face_maps=maps;self.view.lines=[];self.view.focus=None
        self.delete_note.setText(f"{len(selected):,} triangles highlighted. Only confirmed Delete removes them from the edited vehicle.")
        self.view.update()
    def edit_snapshot(self):
        return (dict(self.decisions),deepcopy(self.motions),deepcopy(getattr(self,"_addon_placements",[])),deepcopy(getattr(self,"light_regions",[])))
    def restore_edit_snapshot(self,state):
        self.decisions,self.motions,self._addon_placements,self.light_regions=state
    def save_geometry_review(self):
        # Import lazily to avoid circular imports when Studio is constructed.
        save_review=self._geometry_save_review
        save_review(self.current,{"source":str(self.current),"movable":self.decisions,"motions":self.motions,"face_overrides":self.face_overrides,"manual_doors":self.manual_doors,"light_regions":self.light_regions,"addon_placements":self._addon_placements})
    def detach_emptied_groups(self,faces,destination=None):
        names=self.review_original[4]
        old_tags=np.unique(self.face_owner[faces])
        for tag in old_tags:
            if tag<0:continue
            name=names[tag]
            if name==destination:continue
            owned=self.geometry_group_faces(name)
            if len(owned) and np.all(np.isin(owned,faces)):
                self.decisions[name]=False;self.motions.pop(name,None)
                # An add-on mounted on a wholly transferred/deleted group
                # cannot keep an orphaned motion attachment.
                keep=[]
                for rec in self._addon_placements:
                    if rec.get("mount_group")==name:
                        if destination and self.candidates.get(destination,{}).get("role") in ("door","bonnet","boot","hatch"):
                            rec=deepcopy(rec);rec["mount_group"]=destination
                        else:continue
                    if rec.get("target_group")==name:continue
                    keep.append(rec)
                self._addon_placements=keep
    def delete_selected_group(self):
        if not self.geometry_parts_screen() or self._correction_pending():return
        item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
        if name in (None,"Other geometry","@glass_all"):return
        self._delete_geometry(self.geometry_group_faces(name),name)
    def delete_selected_pieces(self):
        if not self.geometry_parts_screen() or not self.geometry_delete_active:return
        self._delete_geometry(self.geometry_delete_selection,"highlighted pieces")
    def _delete_geometry(self,faces,label):
        from sav_dialogs import message
        faces=np.unique(np.asarray(faces,dtype=np.int64))
        faces=faces[(faces>=0)&(faces<len(self.face_owner))]
        faces=faces[self.face_owner[faces]!=-2]
        if not len(faces):return
        if len(faces)>=np.count_nonzero(self.face_owner!=-2):
            message(self,"Keep a usable vehicle","Cannot delete all vehicle geometry.",kind="information");return
        if message(self,"Delete vehicle geometry",f"Remove {len(faces):,} triangles from {label}? The original model is untouched and Undo restores the edit.",kind="question")!=QMessageBox.Yes:return
        item=self.parts.currentItem();name=item.data(Qt.UserRole) if item else None
        self.fine_history.append({"overrides":{str(int(f)):self.face_overrides.get(str(int(f))) for f in faces},"door":name,"selection":faces.copy(),"changed":faces.copy(),"action":"delete","cuts":[],"edit_state":self.edit_snapshot()})
        self.detach_emptied_groups(faces)
        # Glass candidates have a separate display-owner map.
        for tag in np.unique(self.review_glass_owner[faces]):
            if tag>=0:
                group=self.review_original[4][int(tag)];owned=self.geometry_group_faces(group)
                if len(owned) and np.all(np.isin(owned,faces)):self.decisions[group]=False;self.motions.pop(group,None)
        for f in faces:self.face_overrides[str(int(f))]=DELETED
        gone=set(int(f) for f in faces)
        self.light_regions=[{**region,"faces":[int(f) for f in region["faces"] if int(f) not in gone]} for region in self.light_regions]
        self.light_regions=[region for region in self.light_regions if region["faces"]]
        if self.geometry_delete_active:self.delete_select_btn.setChecked(False)
        self.save_geometry_review();self.refresh_fine(name);self.sync_geometry_edit_controls()
        self.delete_note.setText(f"Deleted {len(faces):,} triangles. Undo restores them.")

def corrected_wheels(groups,parts,overrides):
    """Fit exact reviewed wheel ownership. Recompute each edited wheel's real bounds.

    Missing/deleted groups remain missing and cannot invent a hub.
    """
    count=sum(len(p[-1])//3 for p in parts)
    owner=np.full(count,-1,dtype=np.int8)
    for i,g in enumerate(groups):
        if g is not None:owner[g["faces"]]=i
    names={g["name"]:i for i,g in enumerate(groups) if g is not None}
    updated=owner.copy()
    for key,name in overrides.items():
        f=int(key)
        if 0<=f<count:updated[f]=names.get(name,-1)
    result=list(groups)
    for i,g in enumerate(groups):
        if g is None:continue
        faces=np.flatnonzero(updated==i)
        if not len(faces):
            result[i]=None;continue
        if np.array_equal(updated==i,owner==i):continue
        lo=np.full(3,np.inf);hi=np.full(3,-np.inf);start=0
        for _,_,v,_,ix in parts:
            tri=ix.reshape(-1,3);selected=tri[updated[start:start+len(tri)]==i]
            start+=len(tri)
            if len(selected):
                pts=v[np.unique(selected)]
                lo=np.minimum(lo,pts.min(0));hi=np.maximum(hi,pts.max(0))
        result[i]=dict(g,faces=faces.tolist(),triangles=len(faces),lo=lo.tolist(),hi=hi.tolist())
    return result
