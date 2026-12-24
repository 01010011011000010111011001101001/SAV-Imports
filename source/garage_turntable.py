"""Paint-only scene transform. Never mutates or uploads source geometry.
Draw path mirrors the locally installed Preview.render; the only changes
are a per-draw world transform and transformed transparency sorting.
"""
import ctypes,math
from dataclasses import dataclass
import numpy as np
from OpenGL import GL as g
from preview_renderer import STRIDE,PRESETS,glass_preview
from paint_gradient import preview_stops,linear_stops,preview_suppression

IDENTITY=np.eye(4,dtype=np.float32).T.copy().reshape(16)

@dataclass(frozen=True)
class TurntablePose:
    angle:float
    ids:frozenset
    center:tuple
    matrix:np.ndarray
    glmatrix:np.ndarray
    @property
    def active(self):return bool(self.ids) and abs(self.angle)>1e-8
    @property
    def key(self):return (self.angle,self.center,self.ids) if self.active else ()
    def applies(self,mesh):return self.active and mesh in self.ids
    def point(self,mesh,position):
        if not self.applies(mesh):return position
        return self.matrix[:3,:3]@np.asarray(position)+self.matrix[:3,3]
    def uniform(self,location,active):
        if location>=0:g.glUniformMatrix4fv(location,1,g.GL_FALSE,self.glmatrix if active else IDENTITY)

def pose_from_view(view):
    """Explicit hero whitelist + only the inner floor_deck primitive.
    Outer rim, seals, lights, architecture and parked cars remain static.
    """
    groups=getattr(view,'garage_groups',{}) or {}
    center=(0.,0.)
    ids=frozenset()
    angle=0.
    if getattr(view,'paint_turntable_enabled',False) and groups and getattr(view,'garage_annex',False):
        try:
            center=tuple(map(float,view.garage_center))
            raw=float(getattr(view,'paint_turntable_angle',0.))
            if len(center)!=2 or not all(map(math.isfinite,center)) or not math.isfinite(raw):raise ValueError()
            angle=(raw+180.)%360.-180.
            hero=frozenset(getattr(view,'paint_turntable_ids',()) or ())
            # Defensive exclusion: no garage/installed mesh can ever be a hero.
            env=frozenset().union(*(frozenset(v) for v in groups.values()))
            floors=frozenset(groups.get('floor',()))
            mats=view.doc.get('materials',())
            deck={mesh for mesh,mat,*_ in view.parts if mesh in floors and 0<=mat<len(mats) and mats[mat].get('name')=='Garage floor_deck'}
            present={mesh for mesh,*_ in view.parts}
            ids=(hero&present)-env
            # Fail closed if hero whitelist was not explicitly supplied.
            if ids:ids=ids|frozenset(deck)
        except (TypeError,ValueError,AttributeError,IndexError):
            angle=0.;ids=frozenset();center=(0.,0.)
    M=np.eye(4,dtype=np.float32)
    if ids and abs(angle)>1e-8:
        r=math.radians(angle);c,s=math.cos(r),math.sin(r)
        M[:3,:3]=[[c,0,s],[0,1,0],[-s,0,c]]
        pivot=np.array([center[0],0.,center[1]],dtype=np.float32)
        M[:3,3]=pivot-M[:3,:3]@pivot
    return TurntablePose(angle,ids,center,M,M.T.copy().reshape(16))

def render_turntable(self,view,pose):
    self.prepare(view)
    if not self.draws:
        return
    mode = 2 if getattr(view,"wire",False) else view.shading_mode
    if view.dirty_images:
        self.invalidate(view.dirty_images)
        view.dirty_images.clear()
    if mode==0 and self.bound is not self.parts:
        self.bind_materials(view)
    if view.pitch>=0:
        self.floor()
    g.glUseProgram(self.program)
    world_location=self.loc("objectWorld")
    current=False
    pose.uniform(world_location,False)
    def draw_world(mesh,count,indices):
        nonlocal current
        active=pose.applies(mesh)
        if active!=current:pose.uniform(world_location,active);current=active
        g.glDrawElements(g.GL_TRIANGLES,count,g.GL_UNSIGNED_INT,indices)
    g.glUniform1i(self.loc("mode"),mode)
    g.glUniform1i(self.loc("perspective"),getattr(view,"perspective",False))
    g.glUniform1f(self.loc("daylight"),.18 if getattr(view,"night",False) else 1.)
    g.glBindBuffer(g.GL_ARRAY_BUFFER,self.buffers[0])
    g.glBindBuffer(g.GL_ELEMENT_ARRAY_BUFFER,self.buffers[1])
    stride = STRIDE*4
    ptr = ctypes.c_void_p
    for channel in (g.GL_VERTEX_ARRAY,g.GL_NORMAL_ARRAY,g.GL_COLOR_ARRAY):
        g.glEnableClientState(channel)
    g.glVertexPointer(3,g.GL_FLOAT,stride,ptr(0))
    g.glNormalPointer(g.GL_FLOAT,stride,ptr(12))
    g.glColorPointer(4,g.GL_FLOAT,stride,ptr(24))
    for i in range(5):
        g.glClientActiveTexture(g.GL_TEXTURE0+i)
        g.glEnableClientState(g.GL_TEXTURE_COORD_ARRAY)
        g.glTexCoordPointer(4 if i==4 else 2,g.GL_FLOAT,stride,ptr(40+i*8))

    mats = view.doc.get("materials",[]) if view.doc else []
    xray = getattr(view,"xray",False)
    def material(i):
        return mats[i] if 0<=i<len(mats) else {}
    opaque,transparent = [],[]
    for draw in self.draws:
        mesh,i = draw[:2]
        if mesh in getattr(view,"hidden",()):
            continue
        alpha = material(i).get("alphaMode","OPAQUE")
        glass = i>=0 and i<len(view.rows) and glass_preview(view.rows[i],material(i))
        blend = mode==0 and (alpha=="BLEND" or (glass and alpha!="MASK"))
        (transparent if blend or xray else opaque).append(draw)
    if transparent:
        yaw,pitch = np.radians([view.yaw,view.pitch])
        axis = [-np.sin(yaw)*np.cos(pitch),np.sin(pitch),np.cos(yaw)*np.cos(pitch)]
        transparent.sort(key=lambda d: pose.point(d[0],d[5])@axis)
    opaque.sort(key=lambda d: d[1])
    if mode==2:
        if not xray:
            # Reject hidden edges, even for double-sided and interleaved meshes.
            g.glColorMask(False,False,False,False)
            g.glDepthMask(True)
            g.glEnable(g.GL_POLYGON_OFFSET_FILL)
            g.glPolygonOffset(1.,1.)
            for mesh,_,offset,count,_,_ in opaque:
                draw_world(mesh,count,ptr(offset))
            g.glDisable(g.GL_POLYGON_OFFSET_FILL)
            g.glColorMask(True,True,True,True)
            g.glDepthFunc(g.GL_LEQUAL)
        g.glPolygonMode(g.GL_FRONT_AND_BACK,g.GL_LINE)
    previous = None
    gradient_active=bool(getattr(self,"_has_gradient",False))
    gradient_slots={}
    for mesh,i,offset,count,refs,_ in opaque+transparent:
        selected = view.focus in (("mesh",mesh),("material",i))
        key = i,tuple(bool(x) for x in refs)
        if (key,selected)!=previous:
            mat = material(i)
            row = view.rows[i] if 0<=i<len(view.rows) else {}
            role = row.get("role","")
            alpha = mat.get("alphaMode","OPAQUE")
            blend = mode==0 and (alpha=="BLEND" or (glass_preview(row,mat) and alpha!="MASK"))
            opacity = -1. if blend else 1.
            if blend and alpha!="BLEND":
                opacity = 1.-.84*mat.get("extensions",{}).get("KHR_materials_transmission",{}).get("transmissionFactor",.8)
            g.glDepthMask(not (blend or xray))
            g.glUniform1f(self.loc("opacity"),.14 if xray else opacity)
            g.glUniform1i(self.loc("selected"),selected)
            g.glUniform1f(self.loc("cutoff"),mat.get("alphaCutoff",.5) if alpha=="MASK" else -1.)
            g.glUniform1i(self.loc("unlit"),"KHR_materials_unlit" in mat.get("extensions",{}))
            g.glUniform4f(self.loc("tint"),*row.get("linear",(.55,.55,.55,1.)))
            if gradient_active:
                if i not in gradient_slots:
                    stops=preview_stops(mat)
                    gradient_slots[i]=linear_stops(stops) if stops else None
                data=gradient_slots[i]
                g.glUniform1i(self.loc("paintGradientCount"),0 if data is None else len(data))
                if data is not None:g.glUniform4fv(self.loc("paintGradientStops[0]"),len(data),data)
            metal = row.get("metallic",0.)
            rough = row.get("roughness",.65)
            coat = row.get("coat",0.)
            if "explicit role override" in row.get("notes",()):
                metal,rough = PRESETS.get(role,(metal,rough))
                if role in ("paint","metallic_paint","clearcoat"):
                    coat = 1.
            g.glUniform4f(self.loc("surface"),metal,rough,row.get("specular",1.),coat)
            g.glUniform1f(self.loc("normalScale"),mat.get("normalTexture",{}).get("scale",1.))
            glow = row.get("emission",(0.,0.,0.))
            if not view.emissive or ("explicit role override" in row.get("notes",()) and role!="light"):
                glow = (0.,0.,0.)
            g.glUniform3f(self.loc("emission"),*glow)
            handles = self.handles[key] if mode==0 else (0,0,0,0)
            mute_albedo,mute_mr=preview_suppression(mat)
            g.glUniform4f(self.loc("maps"),float(bool(handles[0]) and not mute_albedo),
                          float(bool(handles[1])),float(bool(handles[2]) and not mute_mr),
                          float(bool(handles[3])))
            for slot,handle in enumerate(handles):
                g.glActiveTexture(g.GL_TEXTURE0+slot)
                g.glBindTexture(g.GL_TEXTURE_2D,handle)
            previous = key,selected
        draw_world(mesh,count,ptr(offset))
    for i in reversed(range(5)):
        g.glClientActiveTexture(g.GL_TEXTURE0+i)
        g.glDisableClientState(g.GL_TEXTURE_COORD_ARRAY)
        g.glActiveTexture(g.GL_TEXTURE0+i)
        g.glBindTexture(g.GL_TEXTURE_2D,0)
    g.glBindBuffer(g.GL_ARRAY_BUFFER,0)
    g.glBindBuffer(g.GL_ELEMENT_ARRAY_BUFFER,0)
    g.glDisableClientState(g.GL_COLOR_ARRAY)
    g.glPolygonMode(g.GL_FRONT_AND_BACK,g.GL_FILL)
    g.glDepthFunc(g.GL_LESS)
    if mode==0 and view.emissive and getattr(view,"lighting",None) and not getattr(view,"drawing_lights",False):
        g.glDepthFunc(g.GL_LEQUAL)
        g.glDepthMask(False)
        g.glUniform1i(self.loc("mode"),3)
        # Optional hero-specific overlay follows the same preview-only transform.
        pose.uniform(world_location,True)
        for verts,normals,indices,rgb in view.lighting.overlay:
            g.glUniform4f(self.loc("tint"),*rgb,1.)
            g.glVertexPointerf(verts)
            g.glNormalPointerf(normals)
            g.glDrawElements(g.GL_TRIANGLES,indices.size,g.GL_UNSIGNED_INT,indices)
        g.glDepthFunc(g.GL_LESS)
    g.glDepthMask(True)
    g.glDisableClientState(g.GL_VERTEX_ARRAY)
    g.glDisableClientState(g.GL_NORMAL_ARRAY)
    pose.uniform(world_location,False)
    if gradient_active:g.glUniform1i(self.loc("paintGradientCount"),0)
    g.glUseProgram(0)
