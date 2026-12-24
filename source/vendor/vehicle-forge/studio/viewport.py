import reference_data
"""Interactive source preview. No game rendering or game process access."""
import numpy as np
from PySide6.QtOpenGLWidgets import QOpenGLWidget
from PySide6.QtCore import Qt
from OpenGL.GL import *
from preview_renderer import Preview
from PySide6.QtCore import QFileSystemWatcher, QTimer
from pathlib import Path
from vehicle_scene import IDENTITY,affine,compose
from complex_drawable import scene_instances
from project import LOCAL,load

OCCUPANT_COLOR=(1,.66,.17)

def array(doc,blob,key):
    a=doc["accessors"][key]
    view=doc["bufferViews"][a["bufferView"]]
    dt=np.dtype({5121:"u1",5123:"<u2",5125:"<u4",5126:"<f4"}[a["componentType"]])
    width={"VEC3":3,"SCALAR":1}[a["type"]]
    return np.ndarray((a["count"],width),dt,blob,view.get("byteOffset",0)+a.get("byteOffset",0),
                      strides=(view.get("byteStride",dt.itemsize*width),dt.itemsize))

class Parts(list):
    """Keep the editor's five-field tuples and record exact per-instance source attributes."""
    def __init__(self):
        super().__init__()
        self.source=[]


def scene(doc,blob,cfg,tier, *, frame=None, keys=None):
    items=[]
    if tier:
        ref=reference_data.reference()[1]
        items=scene_instances(doc,cfg,ref)
    else:
        def visit(i,parent,seen):
            if i in seen:raise ValueError("Cycle in scene graph")
            node=doc["nodes"][i]
            m=compose(parent,affine(node))
            if "mesh" in node:items.append((node["mesh"],m,None,i))
            for j in node.get("children",[]):visit(j,m,seen|{i})
        for i in doc["scenes"][doc.get("scene",0)]["nodes"]:visit(i,IDENTITY,set())
    parts=Parts()
    for idx,transform,wheel,*node_id in items:
        if wheel and cfg["wheel_source"]=="native":continue
        matrix=np.array(transform)
        for j,primitive in enumerate(doc["meshes"][idx]["primitives"]):
            attrs=primitive["attributes"]
            if primitive.get("mode",4)!=4:raise ValueError("Preview requires triangle primitives")
            pts=array(doc,blob,attrs["POSITION"])
            v=pts@matrix[:3,:3].T+matrix[:3,3]
            ix=(array(doc,blob,primitive["indices"]).reshape(-1) if "indices" in primitive else np.arange(len(v))).astype("u4")
            if len(ix)%3 or not len(ix) or ix.max()>=len(v) or not np.isfinite(v).all():
                raise ValueError("Invalid vertex or index buffer")
            if np.linalg.det(matrix[:3,:3])<0:
                ix=ix.reshape(-1,3)[:,[0,2,1]].reshape(-1).copy()
            if "NORMAL" in attrs:
                n=array(doc,blob,attrs["NORMAL"])@np.linalg.inv(matrix[:3,:3])
            else:
                n=np.zeros_like(v)
                faces=ix.reshape(-1,3)
                a,b,c=v[faces].transpose(1,0,2)
                for col in faces.T:np.add.at(n,col,np.cross(b-a,c-a))
            if tier>=2:
                grid=(.025,.08)[tier-2]
                _,first,remap=np.unique(np.rint(v/grid),axis=0,return_index=True,return_inverse=True)
                faces=first[remap.ravel()[ix]].reshape(-1,3)
                ix=faces[np.all(faces!=np.roll(faces,1,axis=1),axis=1)].astype("u4").ravel()
            if ix.size and keys is not None:keys.append((node_id[0],j) if node_id else None)
            if ix.size:
                parts.source.append((attrs,matrix[:3,:3]))
                parts.append((idx,primitive.get("material",-1),v.astype("f"),n.astype("f"),ix))
    if not parts:raise ValueError("No visible triangles")
    low=np.min([x[2].min(0) for x in parts],0)
    high=np.max([x[2].max(0) for x in parts],0)
    if frame is not None:
        frame.extend([low,high])
    for _,_,v,n,_ in parts:
        v-=(high+low)*.5
        v*=3.1/max(max(high-low),1e-8)
    return parts,high-low

class View(QOpenGLWidget):
    def __init__(self):
        super().__init__()
        self.renderer=None
        self.shading_mode=0
        self.emissive=True
        self.doc=None
        self.warnings=set()
        self.report=None
        self.watcher=QFileSystemWatcher(self)
        self.reload_timer=QTimer(self)
        self.reload_timer.setSingleShot(True)
        self.reload_timer.timeout.connect(self.reload_images)
        self.dirty_images=set()
        self.watcher.fileChanged.connect(self.image_changed)
        self.parts=[]
        self.lines=[]
        self.rows=[]
        self.focus=None
        self.reset()
        self.setMinimumSize(360,270)
        self.setCursor(Qt.OpenHandCursor)
    def reset(self):
        self.zoom=1.
        self.yaw=-32
        self.pitch=16
        self.update()
    def set_source(self,source,doc,blob,report=None):
        self.reload_timer.stop()
        self.dirty_images.clear()
        if self.watcher.files():
            self.watcher.removePaths(self.watcher.files())
        self.source=Path(source)
        self.doc,self.blob,self.report=doc,blob,report
        self.warnings.clear()
        if self.renderer:
            self.makeCurrent()
            try:
                self.renderer.clear_geometry()
                self.renderer.clear_textures()
            finally:
                self.doneCurrent()
        self.parts=[]

    def warn(self,message):
        if message not in self.warnings:
            self.warnings.add(message)
            if self.report:
                self.report("Preview: "+message,"warning")

    def image_changed(self,path):
        self.dirty_images.add(path)
        self.reload_timer.start(180)

    def reload_images(self):
        self.warnings.clear()
        self.update()

    def initializeGL(self):
        self.occupant_width=min(3.,float(glGetFloatv(GL_ALIASED_LINE_WIDTH_RANGE)[1]))
        self.renderer=Preview()
        self.context().aboutToBeDestroyed.connect(self.cleanup)

    def cleanup(self):
        if self.renderer:
            self.makeCurrent()
            try:
                self.renderer.destroy()
                self.renderer=None
            finally:
                self.doneCurrent()

    def paintGL(self):
        glEnable(GL_DEPTH_TEST)
        glEnable(GL_BLEND)
        glBlendFunc(GL_SRC_ALPHA,GL_ONE_MINUS_SRC_ALPHA)
        glClearColor(*((.008,.012,.025,1) if getattr(self,"night",False) else (.095,.111,.14,1)))
        glClear(GL_COLOR_BUFFER_BIT|GL_DEPTH_BUFFER_BIT)
        a=self.width()/max(self.height(),1)
        glMatrixMode(GL_PROJECTION)
        glLoadIdentity()
        size=max(1.16,1.9/a)/self.zoom
        from PySide6.QtGui import QMatrix4x4
        self.span=size
        self.matrix=QMatrix4x4()
        if getattr(self,"perspective",False):
            self.matrix.frustum(-size*a/6,size*a/6,-size/6,size/6,1,55)
            self.matrix.translate(0,0,-6)
        else:self.matrix.ortho(-size*a,size*a,-size,size,-25,25)
        pan=getattr(self,"pan",(0,0))
        self.matrix.translate(*pan,0)
        glLoadMatrixf(self.matrix.data())
        self.matrix.rotate(self.pitch,1,0,0)
        self.matrix.rotate(self.yaw,0,1,0)
        glMatrixMode(GL_MODELVIEW)
        glLoadIdentity()
        glRotatef(self.pitch,1,0,0)
        glRotatef(self.yaw,0,1,0)
        self.renderer.render(self)
        if self.lines:
            glDisable(GL_DEPTH_TEST)
            thick=False
            glBegin(GL_LINES)
            for color,a,b in self.lines:
                if (color==OCCUPANT_COLOR)!=thick:
                    glEnd()
                    thick=color==OCCUPANT_COLOR
                    glLineWidth(self.occupant_width if thick else 1.)
                    glBegin(GL_LINES)
                glColor3f(*color)
                glVertex3f(*a)
                glVertex3f(*b)
            glEnd()
            if thick:glLineWidth(1.)
            glEnable(GL_DEPTH_TEST)
    def mousePressEvent(self,e):self.prev=e.position()
    def mouseMoveEvent(self,e):
        delta=e.position()-self.prev
        self.prev=e.position()
        self.yaw+=delta.x()*.55
        self.pitch=min(89,max(-89,self.pitch+delta.y()*.55))
        self.update()
    def wheelEvent(self,e):
        self.zoom=min(9,max(.4,self.zoom*1.001**e.angleDelta().y()))
        self.update()
    def mouseDoubleClickEvent(self,e):self.reset()
