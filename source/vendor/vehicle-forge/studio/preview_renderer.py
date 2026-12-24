"""Source preview only. GPU objects belong to one QOpenGLWidget context."""
import ctypes
from io import BytesIO

import numpy as np
from PIL import Image
from OpenGL import GL as g
from OpenGL.error import GLError
from OpenGL.GL.shaders import compileShader, compileProgram

from glb_geometry import entry, local_asset
from material_sources import image_bytes
from preview_shaders import VERTEX, FRAGMENT

SLOTS = ("baseColorTexture", "normalTexture", "metallicRoughnessTexture", "emissiveTexture")
# Position, normal, RGBA, four UV pairs, tangent with sign.
STRIDE = 22
WRAPS = {10497, 33071, 33648}
FILTERS = {9728, 9729, 9984, 9985, 9986, 9987}


def attribute(doc, data, index, count, dims):
    a = entry(doc["accessors"], index)
    view = entry(doc["bufferViews"], a["bufferView"])
    width = {"VEC2":2,"VEC3":3,"VEC4":4}[a["type"]]
    dtype = np.dtype({5121:"u1",5123:"<u2",5126:"<f4"}[a["componentType"]])
    step = view.get("byteStride", width*dtype.itemsize)
    offset = a.get("byteOffset",0)
    start = view.get("byteOffset",0)
    if (width not in dims or count != a["count"] or view["buffer"] != 0
            or min(start,offset)<0 or step<width*dtype.itemsize or a.get("sparse")
            or offset+(count-1)*step+width*dtype.itemsize>view["byteLength"]):
        raise ValueError("invalid vertex stream")
    values = np.ndarray((count,width), dtype, data, start+offset,
                        strides=(step,dtype.itemsize)).astype("f")
    if dtype.kind=="u" and a.get("normalized"):
        values /= np.iinfo(dtype).max
    if not np.isfinite(values).all():
        raise ValueError("non-finite vertex data")
    return values


def coords(doc, data, attrs, ref, count):
    transform = ref.get("extensions",{}).get("KHR_texture_transform",{})
    channel = transform.get("texCoord",ref.get("texCoord",0))
    key = "TEXCOORD_"+str(channel)
    if key not in attrs:
        raise ValueError("missing "+key)
    uv = attribute(doc,data,attrs[key],count,(2,))
    if transform:
        theta = transform.get("rotation",0)
        c,s = np.cos(theta),np.sin(theta)
        uv *= transform.get("scale",(1,1))
        uv = uv @ np.array([[c,s],[-s,c]],"f")
        uv += transform.get("offset",(0,0))
    return uv


def decode(source, doc, data, image, limit):
    payload, ext = image_bytes(source,doc,data,image)
    if ext=="ktx2":
        raise ValueError("KTX2 preview unavailable. Supply PNG or JPEG")
    with Image.open(BytesIO(payload)) as pixels:
        pixels.thumbnail((limit,limit), Image.Resampling.LANCZOS)
        # glTF uses top-left UV origin. Upload the first row as v=0.
        return pixels.convert("RGBA")


def glass_preview(row, material):
    return row.get("role")=="glass" and (
        "explicit role override" in row.get("notes",())
        or material.get("extensions",{}).get("KHR_materials_transmission",{}).get("transmissionFactor",0)>0)


class Preview:
    def __init__(self):
        self.bound = None
        self.program = compileProgram(compileShader(VERTEX,g.GL_VERTEX_SHADER),
                                      compileShader(FRAGMENT,g.GL_FRAGMENT_SHADER))
        self.locations = {}
        self.textures = {}
        self.buffers = []
        self.draws = []
        self.parts = self.document = None
        self.limit = min(4096, int(g.glGetIntegerv(g.GL_MAX_TEXTURE_SIZE)))
        self.bytes = 0
        self.external = {}
        self.sizes = {}
        self.uploads = 0
        g.glUseProgram(self.program)
        for i,name in enumerate(("albedoMap","normalMap","packedMap","glowMap")):
            g.glUniform1i(self.loc(name),i)
        g.glUseProgram(0)

    def loc(self,name):
        if name not in self.locations:
            self.locations[name] = g.glGetUniformLocation(self.program,name)
        return self.locations[name]

    def clear_geometry(self):
        if self.buffers:
            g.glDeleteBuffers(len(self.buffers),self.buffers)
        self.buffers = []
        self.draws.clear()
        self.parts = self.bound = None

    def clear_textures(self):
        handles = [t for t in self.textures.values() if t]
        if handles:
            g.glDeleteTextures(handles)
        self.external.clear()
        self.sizes.clear()
        self.textures.clear()
        self.bytes = 0
        self.document = self.bound = None
        self.handles = {}

    def invalidate(self, paths):
        for path in paths:
            for key in self.external.pop(path, ()):
                handle = self.textures.pop(key,0)
                if handle:
                    g.glDeleteTextures([handle])
                    self.bytes -= self.sizes.pop(key)
        self.bound = None

    def destroy(self):
        self.clear_geometry()
        self.clear_textures()
        g.glDeleteProgram(self.program)

    def texture(self, view, ref, color):
        doc = view.doc
        tex = entry(doc["textures"],ref["index"])
        image = entry(doc["images"],tex["source"])
        sampler = entry(doc["samplers"],tex["sampler"]) if "sampler" in tex else {}
        params = (sampler.get("wrapS",10497), sampler.get("wrapT",10497),
                  sampler.get("minFilter",9987),sampler.get("magFilter",9729))
        if params[0] not in WRAPS or params[1] not in WRAPS or params[2] not in FILTERS or params[3] not in (9728,9729):
            raise ValueError("invalid sampler")
        key = (tex["source"],color,params)
        if key in self.textures:
            return self.textures[key]
        self.textures[key] = 0
        uri = image.get("uri","")
        if uri and not uri.startswith("data:"):
            path = str(local_asset(view.source.parent,uri))
            self.external.setdefault(path,set()).add(key)
            if path not in view.watcher.files():
                view.watcher.addPath(path)
        # Bound decoded preview storage including mipmaps, independently of export.
        remaining = (512<<20)-self.bytes
        size = min(self.limit,int((remaining//6)**.5))
        if size<16:
            raise ValueError("preview texture budget reached")
        img = decode(view.source,doc,view.blob,image,size)
        handle = int(g.glGenTextures(1))
        try:
            g.glBindTexture(g.GL_TEXTURE_2D,handle)
            for pname,value in zip((g.GL_TEXTURE_WRAP_S,g.GL_TEXTURE_WRAP_T,
                                    g.GL_TEXTURE_MIN_FILTER,g.GL_TEXTURE_MAG_FILTER),params):
                g.glTexParameteri(g.GL_TEXTURE_2D,pname,value)
            g.glTexImage2D(g.GL_TEXTURE_2D,0,g.GL_SRGB8_ALPHA8 if color else g.GL_RGBA8,
                           img.width,img.height,0,g.GL_RGBA,g.GL_UNSIGNED_BYTE,img.tobytes())
            if params[2]>=9984:
                g.glGenerateMipmap(g.GL_TEXTURE_2D)
        except Exception:
            g.glDeleteTextures([handle])
            raise
        self.sizes[key] = img.width*img.height*6
        self.bytes += self.sizes[key]
        self.uploads += 1
        self.textures[key] = handle
        return handle

    def prepare(self, view):
        if self.document is not view.doc:
            self.clear_textures()
            self.document = view.doc
        if self.parts is view.parts:
            return
        self.clear_geometry()
        if not view.parts:
            return
        self.buffers = list(g.glGenBuffers(2))
        g.glBindBuffer(g.GL_ARRAY_BUFFER,self.buffers[0])
        g.glBindBuffer(g.GL_ELEMENT_ARRAY_BUFFER,self.buffers[1])
        g.glBufferData(g.GL_ARRAY_BUFFER,sum(len(x[2]) for x in view.parts)*STRIDE*4,None,g.GL_STATIC_DRAW)
        g.glBufferData(g.GL_ELEMENT_ARRAY_BUFFER,sum(x[-1].nbytes for x in view.parts),None,g.GL_STATIC_DRAW)
        start = offset = 0
        source = getattr(view.parts,"source",[])
        low,high = np.full(3,np.inf),np.full(3,-np.inf)
        for k,(mesh,idx,v,n,ix) in enumerate(view.parts):
            stream = np.zeros((len(v),STRIDE),"f")
            stream[:,:3],stream[:,3:6],stream[:,6:10] = v,n,1.
            masks = [None]*4
            if source and view.doc:
                attrs,matrix = source[k]
                masks = self.fill(view,stream,attrs,matrix,idx)
            lo,hi = v.min(0),v.max(0)
            low,high = np.minimum(low,lo),np.maximum(high,hi)
            self.draws.append((mesh,idx,offset,ix.size,tuple(masks),(lo+hi)*.5))
            g.glBufferSubData(g.GL_ARRAY_BUFFER,start*STRIDE*4,stream.nbytes,stream)
            g.glBufferSubData(g.GL_ELEMENT_ARRAY_BUFFER,offset,ix.nbytes,np.ascontiguousarray(ix+start,dtype="u4"))
            offset += ix.nbytes
            start += len(v)
        self.bounds = low,high
        self.parts = view.parts
        g.glBindBuffer(g.GL_ARRAY_BUFFER,0)
        g.glBindBuffer(g.GL_ELEMENT_ARRAY_BUFFER,0)

    def fill(self,view,stream,attrs,matrix,idx):
        doc,data = view.doc,view.blob
        mat = doc["materials"][idx] if idx>=0 else {}
        pbr = mat.get("pbrMetallicRoughness",{})
        refs = []
        for i,slot in enumerate(SLOTS):
            ref = (pbr if i in (0,2) else mat).get(slot)
            if ref:
                try:
                    stream[:,10+i*2:12+i*2] = coords(doc,data,attrs,ref,len(stream))
                except (KeyError,ValueError,TypeError,IndexError,OverflowError) as exc:
                    view.warn(f"Material {idx} · {slot}: {exc}. Using factors only.")
                    ref = None
            refs.append(ref)
        if "COLOR_0" in attrs:
            try:
                colors = attribute(doc,data,attrs["COLOR_0"],len(stream),(3,4))
                stream[:,6:6+colors.shape[1]] = colors
            except (KeyError,ValueError,TypeError,IndexError) as exc:
                view.warn(f"Material {idx} · vertex colors: {exc}")
        if "TANGENT" in attrs and refs[1] and not refs[1].get("extensions"):
            try:
                t = attribute(doc,data,attrs["TANGENT"],len(stream),(4,))
                stream[:,18:21] = t[:,:3] @ matrix.T
                stream[:,21] = t[:,3]*np.sign(np.linalg.det(matrix))
            except (KeyError,ValueError,TypeError,IndexError) as exc:
                view.warn(f"Material {idx} · deriving tangents from UVs: {exc}")
        return refs

    def bind_materials(self,view):
        self.handles = {}
        g.glActiveTexture(g.GL_TEXTURE0)
        for _,idx,_,_,refs,_ in self.draws:
            key = idx,tuple(bool(x) for x in refs)
            if key in self.handles:
                continue
            handles = [0]*4
            for i,ref in enumerate(refs):
                if not ref:
                    continue
                try:
                    handles[i] = self.texture(view,ref,i in (0,3))
                except (KeyError,IndexError,ValueError,OSError,TypeError,GLError,Image.DecompressionBombError) as exc:
                    view.warn(f"Material {idx} · {SLOTS[i]}: {exc}. Check the source image. Using factors only.")
            self.handles[key] = handles
        g.glBindTexture(g.GL_TEXTURE_2D,0)
        self.bound = self.parts

    def floor(self):
        low,high = self.bounds
        y = float(low[1])-.012
        g.glDepthMask(False)
        g.glBegin(g.GL_QUADS)
        for x,z in ((-6,-6),(-6,6),(6,6),(6,-6)):
            g.glColor4f(.21,.24,.28,.46)
            g.glVertex3f(x,y,z)
        g.glEnd()
        g.glBegin(g.GL_LINES)
        g.glColor4f(.42,.47,.52,.13)
        for i in range(-12,13):
            for x,z in ((i*.5,-6),(i*.5,6),(-6,i*.5),(6,i*.5)):
                g.glVertex3f(x,y,z)
        g.glEnd()
        # Feathered contact shadow fitted to the displayed vehicle footprint.
        g.glBegin(g.GL_TRIANGLE_FAN)
        g.glColor4f(.012,.017,.022,.86)
        g.glVertex3f(0,y,0)
        g.glColor4f(.012,.017,.022,0)
        for x,z in CIRCLE:
            g.glVertex3f(x*float(high[0]-low[0])*.77,y,z*float(high[2]-low[2])*.71)
        g.glEnd()
        g.glDepthMask(True)

    def render(self,view):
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
            transparent.sort(key=lambda d: d[5]@axis)
        opaque.sort(key=lambda d: d[1])
        if mode==2:
            if not xray:
                # Reject hidden edges, even for double-sided and interleaved meshes.
                g.glColorMask(False,False,False,False)
                g.glDepthMask(True)
                g.glEnable(g.GL_POLYGON_OFFSET_FILL)
                g.glPolygonOffset(1.,1.)
                for _,_,offset,count,_,_ in opaque:
                    g.glDrawElements(g.GL_TRIANGLES,count,g.GL_UNSIGNED_INT,ptr(offset))
                g.glDisable(g.GL_POLYGON_OFFSET_FILL)
                g.glColorMask(True,True,True,True)
                g.glDepthFunc(g.GL_LEQUAL)
            g.glPolygonMode(g.GL_FRONT_AND_BACK,g.GL_LINE)
        previous = None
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
                g.glUniform4f(self.loc("maps"),*(float(bool(t)) for t in handles))
                for slot,handle in enumerate(handles):
                    g.glActiveTexture(g.GL_TEXTURE0+slot)
                    g.glBindTexture(g.GL_TEXTURE_2D,handle)
                previous = key,selected
            g.glDrawElements(g.GL_TRIANGLES,count,g.GL_UNSIGNED_INT,ptr(offset))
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
            for verts,normals,indices,rgb in view.lighting.overlay:
                g.glUniform4f(self.loc("tint"),*rgb,1.)
                g.glVertexPointerf(verts)
                g.glNormalPointerf(normals)
                g.glDrawElements(g.GL_TRIANGLES,indices.size,g.GL_UNSIGNED_INT,indices)
            g.glDepthFunc(g.GL_LESS)
        g.glDepthMask(True)
        g.glDisableClientState(g.GL_VERTEX_ARRAY)
        g.glDisableClientState(g.GL_NORMAL_ARRAY)
        g.glUseProgram(0)


CIRCLE = tuple(zip(np.cos(np.linspace(0,2*np.pi,49)),np.sin(np.linspace(0,2*np.pi,49))))
PRESETS = {"chrome":(1.,.1),"rubber":(0.,.85),"metal":(.9,.38),"glass":(0.,.08),
           "matte":(0.,.85),"gloss":(0.,.15),"paint":(0.,.26),"metallic_paint":(.55,.25),
           "interior":(0.,.76),"carbon":(.15,.38),"clearcoat":(.1,.18)}
