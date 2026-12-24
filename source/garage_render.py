"""SAV paint studio lighting: world-space overhead fixtures, soft shadow map.
The original fit/inspection shading remains unchanged outside Paint."""
import ctypes, math, re, hashlib, json
from io import BytesIO
from time import perf_counter,monotonic
from PIL import Image
from pathlib import Path
from functools import lru_cache
import numpy as np
from OpenGL import GL as g
from OpenGL.GL.shaders import compileProgram,compileShader
from PySide6.QtGui import QMatrix4x4,QVector3D
from preview_renderer import Preview,STRIDE,entry,local_asset,decode,image_bytes,WRAPS,FILTERS
from preview_shaders import VERTEX,FRAGMENT
from garage_turntable import pose_from_view,render_turntable,IDENTITY

# Preview-only world transform is identical in main, mirror and depth passes.
VS=(VERTEX.replace("varying vec3 N, P;","varying vec3 N, P;\nvarying vec3 W;\nuniform mat4 objectWorld;")
    .replace("gl_Position=ftransform();","vec4 worldVertex=objectWorld*gl_Vertex; gl_Position=gl_ModelViewProjectionMatrix*worldVertex;")
    .replace("N=gl_NormalMatrix*gl_Normal;","N=gl_NormalMatrix*vec3(objectWorld*vec4(gl_Normal,0.)); W=worldVertex.xyz;")
    .replace("P=vec3(gl_ModelViewMatrix*gl_Vertex);","P=vec3(gl_ModelViewMatrix*worldVertex);")
    .replace("gl_NormalMatrix*gl_MultiTexCoord4.xyz","gl_NormalMatrix*vec3(objectWorld*vec4(gl_MultiTexCoord4.xyz,0.))"))
FS=FRAGMENT.replace("varying vec3 N, P;","varying vec3 N, P;\nvarying vec3 W;\nuniform bool garageLighting;\nuniform vec3 roomCenter, worldEye;\nuniform float roomFloor;\nuniform mat3 toWorld;\nuniform mat4 lightMatrix;\nuniform sampler2D shadowMap;\nuniform bool shadowValid;")
FS=FS.replace("void main(){", """
float visibility(vec3 w,vec3 nw){
    if(!shadowValid) return 1.;
    vec4 lc=lightMatrix*vec4(w,1.);
    vec3 q=lc.xyz/lc.w*.5+.5;
    if(q.x<.002||q.x>.998||q.y<.002||q.y>.998||q.z<0.||q.z>1.) return 1.;
    float result=0.;
    float bias=.0016+.0025*(1.-max(nw.y,0.));
    for(int x=-2;x<=2;x++) for(int y=-2;y<=2;y++){
        float z=texture2D(shadowMap,q.xy+vec2(float(x),float(y))/2048.*2.).r;
        result+=step(q.z-bias,z);
    }
    return result/25.;
}
vec3 shopReflection(vec3 r,float rough){
    // Dark floor and walls with broad physical overhead strip fixtures.
    float up=smoothstep(-.11,.35,r.y);
    vec3 env=mix(vec3(.018,.024,.032),vec3(.15,.19,.23),up);
    float blur=.016+.34*rough*rough;
    float strips=0.;
    for(int k=0;k<3;k++){
        float x=(float(k)-1.)*.58;
        strips+=exp(-pow((r.x-x)/blur,2.))*smoothstep(.10,.38,r.y);
    }
    float wallLights=exp(-pow((abs(r.z)-.87)/(.025+.22*rough),2.))*smoothstep(-.15,.20,r.y);
    return env+vec3(1.45,1.61,1.78)*(strips+.45*wallLights);
}
void main(){""")
needle="vec3 c=lit*daylight+glow;"
FS=FS.replace(needle,"""if(garageLighting && mode==0 && !unlit){
        vec3 nw=normalize(toWorld*n);
        vec3 ew=normalize(worldEye-W);
        vec3 rw=reflect(-ew,nw);
        float ndv=max(0.,dot(nw,ew));
        float fres=pow(1.-ndv,5.);
        vec3 ff=mix(f0,max(f0,vec3(1.-rough)),fres);
        vec3 illumination=vec3(.085,.100,.125);
        float sh=visibility(W,nw);
        float floorBlend=1.-smoothstep(.025,.08,min(abs(W.y-roomFloor),abs(W.y-platformY)));
        sh=mix(sh,mix(.62,1.,sh),floorBlend);
        for(int k=0;k<48;k++){
            if(lampData[k].w<=0.) continue;
            vec3 lp=lampData[k].xyz;
            vec3 L=lp-W;
            float dist=max(.03,dot(L,L));
            vec3 dir=normalize(L);
            float ndl=max(dot(nw,dir),0.);
            float spread=length(lampDirection[k])>.1?(.45+.55*max(dot(-dir,lampDirection[k]),0.)):1.;
            float wing=k>=13?1.-smoothstep(roomCenter.x-4.5,roomCenter.x-2.7,W.x):1.;
            illumination+=vec3(.93,1.0,1.08)*ndl*spread*wing*(lampData[k].w/(.85+dist))*(.38+.62*sh);
        }
        // Soft wall bounce, not ambient-occlusion culling. The car and every
        // garage object are drawn at all camera positions.
        lit=base.rgb*illumination*(1.-metal)*(1.-ff)
           + shopReflection(rw,rough)*ff*(.50+.50*sh);
        lit+=surface.w*(.032+.13*fres)*shopReflection(rw,.12);
    }
    """+needle)
FS=FS.replace("uniform bool shadowValid;","uniform bool shadowValid;\nuniform bool reflectionValid;\nuniform sampler2D roomReflection;\nuniform sampler2D lowerFloorReflection;\nuniform float platformY;\nuniform vec2 screenSize;")
FS=FS.replace("lit+=surface.w*(.032+.13*fres)*shopReflection(rw,.12);", """lit+=surface.w*(.032+.13*fres)*shopReflection(rw,.12);
        // Real planar room reflections from a mirrored scene render.
        if(reflectionValid && (abs(W.y-roomFloor)<.030 || abs(W.y-platformY)<.032) && nw.y>.72){
            vec2 uv=gl_FragCoord.xy/screenSize;
            bool onPodium=abs(W.y-platformY)<abs(W.y-roomFloor);
            vec4 reflected=onPodium?texture2D(roomReflection,uv,2.0*rough):texture2D(lowerFloorReflection,uv,2.0*rough);
            vec3 rlin=pow(max(reflected.rgb,vec3(0.)),vec3(2.2));
            float amount=.90*clamp(.12+.32*(1.-rough)+.28*fres,0.,.62)*reflected.a;
            if(!onPodium) amount*=.45;
            lit=mix(lit,rlin,amount);
        }""")
FS=FS.replace("uniform bool shadowValid;","uniform bool shadowValid;\nuniform sampler2D photoEnv;\nuniform bool photoEnvValid;")
FS=FS.replace("uniform bool shadowValid;","uniform bool shadowValid;\nuniform vec4 lampData[48];\nuniform vec3 lampDirection[48];")
FS=FS.replace("return env+vec3(1.45,1.61,1.78)*(strips+.45*wallLights);", """vec3 synthetic=env+vec3(1.45,1.61,1.78)*(strips+.45*wallLights);
    if(photoEnvValid){
        vec2 uv=vec2(atan(r.z,r.x)/6.2831853+.5,acos(clamp(r.y,-1.,1.))/3.14159265);
        vec3 photo=texture2D(photoEnv,uv,rough*rough*6.).rgb;
        return mix(synthetic,photo,.75);
    }
    return synthetic;""")
# Gradient coordinates stay on the unrotated car, including reflections.
VS=VS.replace("varying vec3 N, P;","varying vec3 N, P;\nvarying float fittedZ;").replace(
    "vec4 worldVertex=objectWorld*gl_Vertex;","fittedZ=gl_Vertex.z; vec4 worldVertex=objectWorld*gl_Vertex;")
FS=FS.replace("varying vec3 N, P;","varying vec3 N, P;\nvarying float fittedZ;").replace(
    "uniform bool shadowValid;","uniform bool shadowValid;\nuniform int paintGradientCount;\nuniform vec2 paintGradientAxis;\nuniform vec4 paintGradientStops[8];")
FS=FS.replace("void main(){", """
vec3 gradientColour(float t) {
    vec4 before=paintGradientStops[0];
    vec3 rgb=before.rgb;
    for(int i=1;i<8;i++){
        if(i<paintGradientCount){
            vec4 after=paintGradientStops[i];
            rgb=mix(rgb, after.rgb, clamp((t-before.w)/max(after.w-before.w,.00000001),0.,1.));
            before=after;
        }
    }
    return rgb;
}
void main(){""").replace("if(maps.x>.5) base*=texture2D(albedoMap,uv0);",
    "if(paintGradientCount>1) base.rgb=gradientColour(clamp((fittedZ-paintGradientAxis.x)/(paintGradientAxis.y-paintGradientAxis.x),0.,1.))*colour.rgb;\n        else if(maps.x>.5) base*=texture2D(albedoMap,uv0);")
# Correct literal escaped newlines used for incremental shader edits.
VS=VS.replace("\\\n","\n");FS=FS.replace("\\\n","\n")
DEPTH_VS="#version 120\nuniform mat4 objectWorld;\nvoid main(){gl_Position=gl_ModelViewProjectionMatrix*objectWorld*gl_Vertex;}"
DEPTH_FS="#version 120\nvoid main(){gl_FragColor=vec4(1.);}"

@lru_cache(maxsize=1)
def workshop_environment():
    """Read the verified local CC0 Radiance HDR map, preserving linear light."""
    path=Path(__file__).parent/"assets"/"polyhaven"/"workshop"/"workshop_1k.hdr"
    with path.open("rb") as f:
        while True:
            line=f.readline()
            if not line:raise ValueError("HDR header incomplete")
            if not line.strip():break
        desc=f.readline().decode("ascii").strip()
        m=re.fullmatch(r"-Y (\d+) \+X (\d+)",desc)
        if not m:raise ValueError("Unsupported panorama orientation "+desc)
        h,w=map(int,m.groups())
        rgbe=np.empty((h,w,4),np.uint8)
        for y in range(h):
            hdr=f.read(4)
            if len(hdr)!=4 or hdr[:2]!=b"\x02\x02" or (hdr[2]<<8|hdr[3])!=w:raise ValueError("Bad HDR scanline")
            for c in range(4):
                row=np.empty(w,np.uint8);i=0
                while i<w:
                    code=f.read(1)
                    if not code:raise ValueError("Truncated HDR")
                    n=code[0]
                    if n>128:
                        n-=128;value=f.read(1)
                        if not value or i+n>w:raise ValueError("Bad HDR run")
                        row[i:i+n]=value[0]
                    else:
                        if n==0 or i+n>w:raise ValueError("Bad HDR literal")
                        data=f.read(n)
                        if len(data)!=n:raise ValueError("Truncated HDR")
                        row[i:i+n]=np.frombuffer(data,np.uint8)
                    i+=n
                rgbe[y,:,c]=row
    rgb=np.ldexp(rgbe[:,:,:3].astype(np.float32)+.5,rgbe[:,:,3,None].astype(np.int32)-136)
    rgb[rgbe[:,:,3]==0]=0
    scale=.50/max(.001,float(np.percentile(rgb,90)))
    return np.ascontiguousarray(np.clip(rgb*scale,0,24),dtype=np.float32)

class GaragePreview(Preview):
    def __init__(self):
        super().__init__()
        old=self.program
        self.program=compileProgram(compileShader(VS,g.GL_VERTEX_SHADER),compileShader(FS,g.GL_FRAGMENT_SHADER))
        g.glDeleteProgram(old);self.locations={}
        g.glUseProgram(self.program)
        for i,n in enumerate(("albedoMap","normalMap","packedMap","glowMap","shadowMap")):
            g.glUniform1i(self.loc(n),i if i<4 else 5)
        g.glUniform1i(self.loc("roomReflection"),6);g.glUniform1i(self.loc("photoEnv"),7);g.glUniform1i(self.loc("lowerFloorReflection"),8)
        g.glUseProgram(0)
        self.depth_program=compileProgram(compileShader(DEPTH_VS,g.GL_VERTEX_SHADER),compileShader(DEPTH_FS,g.GL_FRAGMENT_SHADER))
        self.depth_world_location=g.glGetUniformLocation(self.depth_program,"objectWorld")
        self.shadow_fbo=0;self.shadow_tex=0;self.shadow_key=None;self.shadow_matrix=None;self.garage=False;self.reflect_fbo=0;self.reflect_tex=0;self.floor_reflect_tex=0;self.reflect_depth=0;self.reflect_size=None;self._reflect_key=None;self.env_tex=0
    _PAINT_BUDGET=4<<30
    _PAINT_HEADROOM=128<<20

    def clear_geometry(self):
        self._cancel_workshop_upload()
        self._visible_parts=None
        self._reflect_key=None
        self._clip_parts=None;self._clip_candidates=None;self._clip_bounds=None
        super().clear_geometry()

    def clear_textures(self):
        # The offscreen owner retains the sole delete responsibility.
        borrowed=getattr(self,"_borrowed_textures",())
        if borrowed:
            from garage_gpu_preload import release_borrowed
            release_borrowed(borrowed)
            for key in borrowed:self.textures.pop(key,None)
        self._borrowed_textures=set();self.background_adopted=0
        self._reflect_key=None
        super().clear_textures()
        # Preview clears this only when the document changes or GL context
        # dies. A paint swatch edit leaves the binary image table unchanged.
        self._paint_images={}
        self._motion_sizes={};self._motion_uploaded={}
        self._motion_epoch=0
        self._paint_size=self.limit

    def _cancel_workshop_upload(self):
        for field in ("_geometry_upload","_material_upload"):
            job=getattr(self,field,None)
            if job is not None:job.cancel.set();setattr(self,field,None)

    def workshop_ready(self,view):
        return getattr(self,"_visible_parts",None) is view.parts

    def workshop_upload_status(self):
        return getattr(self,"_upload_status",(0,0,"Preparing first showroom frame"))

    @staticmethod
    def _upload_policy(view):
        try:
            warm=getattr(view.window(),"_garage_preload",None)
            if warm is not None:
                with warm.cv:
                    if warm.foreground or warm.until>monotonic():return 1,.0035,13,4
        except (AttributeError,RuntimeError):pass
        return 4,.007,4,32

    def _continue_upload(self,view):
        if getattr(self,"_upload_scheduled",False):return
        from PySide6.QtCore import QTimer
        def wake():
            self._upload_scheduled=False
            view.update()
        self._upload_scheduled=True;QTimer.singleShot(self._upload_policy(view)[2],wake)

    def _is_paced_workshop(self,view):
        return (self.garage and getattr(view,"garage_annex",False) and
                getattr(view,"progressive_workshop_upload",False))

    def _replace_picture_tail(self,view):
        """Update decal vertices and indices without reloading static GPU buffers."""
        count=getattr(view,"picture_scene_base_count",0)
        if not count or self.parts is None or self.parts is view.parts or self.bound is not self.parts:
            return False
        if not self.garage or not self.buffers or getattr(self,"_visible_parts",None) is not self.parts:
            return False
        if len(self.parts)<count or len(view.parts)<count or len(self.draws)<count:
            return False
        if not all(a is b for a,b in zip(self.parts[:count],view.parts[:count])):
            return False
        vertex=sum(len(p[2]) for p in view.parts[:count])
        off=sum(p[-1].size*4 for p in view.parts[:count])
        base=(vertex*STRIDE*4,off)
        tail=[];draws=list(self.draws[:count])
        for k,(mesh,idx,v,n,ix) in enumerate(view.parts[count:],count):
            stream=np.zeros((len(v),STRIDE),"f")
            stream[:,:3],stream[:,3:6],stream[:,6:10]=v,n,1.
            attrs,matrix=view.parts.source[k];refs=self.fill(view,stream,attrs,matrix,idx)
            indices=np.ascontiguousarray(ix+vertex,dtype=np.uint32)
            lo,hi=v.min(0),v.max(0)
            draws.append((mesh,idx,off,indices.size,tuple(refs),(lo+hi)*.5))
            tail.append((vertex*STRIDE*4,stream,off,indices))
            vertex+=len(v);off+=indices.nbytes
        needed=(vertex*STRIDE*4,off)
        for j,(target,required,prefix) in enumerate(zip((g.GL_ARRAY_BUFFER,g.GL_ELEMENT_ARRAY_BUFFER),needed,base)):
            old=self.buffers[j];g.glBindBuffer(target,old)
            capacity=int(g.glGetBufferParameteriv(target,g.GL_BUFFER_SIZE))
            if required>capacity:
                new=int(g.glGenBuffers(1))
                try:
                    g.glBindBuffer(g.GL_COPY_READ_BUFFER,old);g.glBindBuffer(g.GL_COPY_WRITE_BUFFER,new)
                    reserve=(4<<20) if j==0 else (1<<20)
                    g.glBufferData(g.GL_COPY_WRITE_BUFFER,max(required,prefix+reserve),None,g.GL_DYNAMIC_DRAW)
                    if prefix:g.glCopyBufferSubData(g.GL_COPY_READ_BUFFER,g.GL_COPY_WRITE_BUFFER,0,0,prefix)
                except Exception:
                    g.glDeleteBuffers(1,[new]);raise
                finally:
                    g.glBindBuffer(g.GL_COPY_READ_BUFFER,0);g.glBindBuffer(g.GL_COPY_WRITE_BUFFER,0)
                self.buffers[j]=new;g.glDeleteBuffers(1,[old])
        g.glBindBuffer(g.GL_ARRAY_BUFFER,self.buffers[0]);g.glBindBuffer(g.GL_ELEMENT_ARRAY_BUFFER,self.buffers[1])
        try:
            for vpos,stream,ipos,indices in tail:
                g.glBufferSubData(g.GL_ARRAY_BUFFER,vpos,stream.nbytes,stream)
                g.glBufferSubData(g.GL_ELEMENT_ARRAY_BUFFER,ipos,indices.nbytes,indices)
        finally:
            g.glBindBuffer(g.GL_ARRAY_BUFFER,0);g.glBindBuffer(g.GL_ELEMENT_ARRAY_BUFFER,0)
        first=getattr(view,"picture_scene_base_images",0)
        self._paint_images={k:v for k,v in getattr(self,"_paint_images",{}).items() if k<first}
        self.document=view.doc;self.parts=view.parts;self.draws=draws;self.bound=None
        self._visible_parts=view.parts;self._reflect_key=None;self.shadow_key=None
        self.bind_materials(view)
        return True

    def prepare(self,view):
        try:
            if self._replace_picture_tail(view):return
        except Exception as exc:
            print("Picture-only GPU refresh fallback:",exc,flush=True)
            self.clear_geometry();self.clear_textures()
        if not self._is_paced_workshop(view):
            return super().prepare(view)
        if self.document is not view.doc:
            self.clear_textures();self.document=view.doc
        if self.parts is view.parts:return
        job=getattr(self,"_geometry_upload",None)
        try:
            if job is None or job.parts is not view.parts:
                from garage_gpu_upload import GeometryStream
                self.clear_geometry()
                if not view.parts:return
                job=GeometryStream(view,self.fill,STRIDE)
                self._geometry_upload=job
                self.buffers=list(g.glGenBuffers(2))
                job.allocations=[(g.GL_ARRAY_BUFFER,self.buffers[0],job.vbytes),
                                 (g.GL_ELEMENT_ARRAY_BUFFER,self.buffers[1],job.ibytes)]
                self._gpu_start=perf_counter();self._gpu_geometry_ms=0.;self._gpu_material_ms=0.;self._gpu_geometry_bytes=job.total
                self._upload_status=(0,max(1,job.total//(1024*1024)),"Packing workshop geometry")
                self._continue_upload(view);return
            started=perf_counter()
            if job.allocations:
                token,handle,size=job.allocations.pop(0)
                g.glBindBuffer(token,handle)
                try:g.glBufferData(token,size,None,g.GL_STATIC_DRAW)
                finally:g.glBindBuffer(token,0)
            else:
                count,budget,_,_=self._upload_policy(view)
                for _ in range(count):
                    item=job.take()
                    if item is None:break
                    if item[0]=="error":raise item[1]
                    if item[0]=="done":
                        _,self.draws,self.bounds=item
                        self.parts=view.parts;self._geometry_upload=None
                        self._gpu_geometry_wall=perf_counter()-self._gpu_start
                        for msg in job.warnings:view.warn(msg)
                        return
                    _,which,offset,data=item
                    token=(g.GL_ARRAY_BUFFER,g.GL_ELEMENT_ARRAY_BUFFER)[which]
                    g.glBindBuffer(token,self.buffers[which])
                    try:g.glBufferSubData(token,offset,len(data),data)
                    finally:g.glBindBuffer(token,0)
                    job.done+=len(data)
                    self._upload_status=(job.done//(1024*1024),max(1,job.total//(1024*1024)),"Uploading vertex and index buffers")
                    if perf_counter()-started>=budget:break
            self._gpu_geometry_ms+=1000*(perf_counter()-started)
            self._continue_upload(view)
        except Exception as exc:
            print("Paced geometry fallback:",exc,flush=True)
            view.progressive_workshop_upload=False
            self.clear_geometry()
            return super().prepare(view)

    @staticmethod
    def _plan_maps_cpu(view,draws,limit):
        temp=object.__new__(GaragePreview)
        temp.draws=draws;temp._paint_images={};temp.limit=limit
        size=temp._paint_texture_limit(view)
        return size,temp._paint_images,temp.paint_unique_maps

    def _paced_materials(self,view):
        if not self._is_paced_workshop(view) or self.bound is self.parts:return True
        # Only pace a new scene. An ordinary watched texture edit on an
        # already-present scene uses the previous single-update path.
        if self.workshop_ready(view):return True
        if view.dirty_images:
            self.invalidate(view.dirty_images);view.dirty_images.clear()
            old=getattr(self,"_material_upload",None)
            if old is not None:old.cancel.set();self._material_upload=None
        job=getattr(self,"_material_upload",None)
        if job is None or job.parts is not view.parts:
            from garage_gpu_upload import MaterialStream
            self._material_upload=MaterialStream(view,tuple(self.draws),self.limit,self._plan_maps_cpu)
            self._upload_status=(0,0,"Checking remaining material textures")
            self._continue_upload(view);return False
        if not job.done.is_set():
            self._continue_upload(view);return False
        if job.error is not None or job.result is None:
            self._material_upload=None;return True
        self._paint_size,self._paint_images,self.paint_unique_maps=job.result
        g.glActiveTexture(g.GL_TEXTURE0)
        _,budget,_,max_refs=self._upload_policy(view);started=perf_counter()
        try:finished=job.tick(lambda ref,color:self.texture(view,ref,color),view.warn,budget,max_refs)
        finally:g.glBindTexture(g.GL_TEXTURE_2D,0)
        self._gpu_material_ms=getattr(self,"_gpu_material_ms",0.)+1000*(perf_counter()-started)
        self._upload_status=(job.completed,job.total,"Uploading remaining materials")
        if not finished:
            self._continue_upload(view);return False
        self.handles=job.handles;self.bound=self.parts;self._material_upload=None
        return True

    def _paint_texture(self,view,ref,color):
        doc=view.doc;tex=entry(doc["textures"],ref["index"])
        source=tex["source"];image=entry(doc["images"],source)
        sampler=entry(doc["samplers"],tex["sampler"]) if "sampler" in tex else {}
        params=(sampler.get("wrapS",10497),sampler.get("wrapT",10497),sampler.get("minFilter",9987),sampler.get("magFilter",9729))
        if params[0] not in WRAPS or params[1] not in WRAPS or params[2] not in FILTERS or params[3] not in (9728,9729):
            raise ValueError("invalid sampler")
        uri=image.get("uri","")
        if uri and not uri.startswith("data:"):
            # Keep external paths independently invalidatable and watched.
            path=str(local_asset(view.source.parent,uri))
            return (source,color,params),image,params,path
        if source not in self._paint_images:
            from garage_gpu_preload import image_metadata
            warmed=image_metadata(doc,source)
            if warmed is not None:self._paint_images[source]=warmed
            else:
                payload,ext=image_bytes(view.source,doc,view.blob,image)
                key=(hashlib.sha256(payload).digest(),ext)
                try:
                    with Image.open(BytesIO(payload)) as opened:dims=opened.size
                except (OSError,ValueError,Image.DecompressionBombError):dims=None
                self._paint_images[source]=(key,dims)
        content,_=self._paint_images[source]
        # Do not share an sRGB upload with a normal or roughness map, or
        # merge glTF samplers whose wrap/filter state differs.
        return ("embedded",content,color,params,image.get("extras",{}).get("motionLayout")),image,params,None

    def _paint_texture_limit(self,view):
        # Demand-based rather than a fixed low ceiling: one parked car keeps
        # 4K maps if they fit, while many unique cars lower resolution fairly.
        # Repeated installed assets count once after content deduplication.
        dims={}
        for _,_,_,_,refs,_ in self.draws:
            for i,ref in enumerate(refs):
                if not ref:continue
                try:
                    key,image,_,path=self._paint_texture(view,ref,i in (0,3))
                    if key in dims:continue
                    if path:
                        payload,_=image_bytes(view.source,view.doc,view.blob,image)
                        with Image.open(BytesIO(payload)) as opened:dims[key]=opened.size
                    else:
                        source=entry(view.doc["textures"],ref["index"])["source"]
                        stored=self._paint_images[source][1]
                        if stored:dims[key]=stored
                except (KeyError,IndexError,ValueError,OSError,TypeError,Image.DecompressionBombError):
                    continue
        self.paint_unique_maps=len(dims)
        def cost(cap):
            total=0
            for w,h in dims.values():
                edge=max(w,h)
                if edge>cap:
                    w=(w*cap+edge-1)//edge;h=(h*cap+edge-1)//edge
                total+=6*w*h
            return total
        # Reserve room for an external image changing size between binds.
        budget=self._PAINT_BUDGET-self._PAINT_HEADROOM
        low,high=16,self.limit
        while low<high:
            mid=(low+high+1)//2
            if cost(mid)<=budget:low=mid
            else:high=mid-1
        return low

    def bind_materials(self,view):
        if self.garage and not self.textures:self._paint_size=self._paint_texture_limit(view)
        return super().bind_materials(view)

    def texture(self,view,ref,color):
        # Fit/review uses the stock 512 MiB cache and image policy.
        if not self.garage:return super().texture(view,ref,color)
        key,image,params,path=self._paint_texture(view,ref,color)
        if key in self.textures:return self.textures[key]
        if path:
            self.external.setdefault(path,set()).add(key)
            if path not in view.watcher.files():view.watcher.addPath(path)
        remaining=self._PAINT_BUDGET-self.bytes
        size=self._paint_size
        if remaining<6*size*size:
            size=min(size,math.isqrt(max(0,remaining)//6))
        if size<16:raise ValueError("Paint texture budget reached")
        if path is None and key[-1] is None:
            from garage_gpu_preload import borrow_texture,retain_borrowed
            warmed=borrow_texture(key,size)
            source=entry(view.doc["textures"],ref["index"])["source"]
            dims=self._paint_images[source][1]
            if warmed and dims and max(warmed[1:3])==min(max(dims),size) and warmed[3]<=remaining:
                handle,w,h,charged=warmed
                self.textures[key]=handle;self.sizes[key]=charged;self.bytes+=charged
                retain_borrowed(key);self._borrowed_textures.add(key);self.background_adopted+=1
                return handle
        img=decode(view.source,view.doc,view.blob,image,size)
        handle=int(g.glGenTextures(1))
        try:
            g.glBindTexture(g.GL_TEXTURE_2D,handle)
            for pname,value in zip((g.GL_TEXTURE_WRAP_S,g.GL_TEXTURE_WRAP_T,g.GL_TEXTURE_MIN_FILTER,g.GL_TEXTURE_MAG_FILTER),params):g.glTexParameteri(g.GL_TEXTURE_2D,pname,value)
            g.glTexImage2D(g.GL_TEXTURE_2D,0,g.GL_SRGB8_ALPHA8 if color else g.GL_RGBA8,img.width,img.height,0,g.GL_RGBA,g.GL_UNSIGNED_BYTE,img.tobytes())
            if params[2]>=9984:g.glGenerateMipmap(g.GL_TEXTURE_2D)
        except Exception:
            g.glDeleteTextures([handle]);raise
        if image.get("extras",{}).get("motionLayout"):self._motion_sizes[handle]=img.size
        self.sizes[key]=img.width*img.height*6;self.bytes+=self.sizes[key];self.uploads+=1;self.textures[key]=handle
        return handle
    def environment(self):
        if self.env_tex:return True
        try:
            im=workshop_environment();h,w=im.shape[:2]
            self.env_tex=int(g.glGenTextures(1));g.glActiveTexture(g.GL_TEXTURE7);g.glBindTexture(g.GL_TEXTURE_2D,self.env_tex)
            g.glTexImage2D(g.GL_TEXTURE_2D,0,g.GL_RGB16F,w,h,0,g.GL_RGB,g.GL_FLOAT,im)
            g.glTexParameteri(g.GL_TEXTURE_2D,g.GL_TEXTURE_MIN_FILTER,g.GL_LINEAR_MIPMAP_LINEAR)
            g.glTexParameteri(g.GL_TEXTURE_2D,g.GL_TEXTURE_MAG_FILTER,g.GL_LINEAR)
            g.glTexParameteri(g.GL_TEXTURE_2D,g.GL_TEXTURE_WRAP_S,g.GL_REPEAT);g.glTexParameteri(g.GL_TEXTURE_2D,g.GL_TEXTURE_WRAP_T,g.GL_CLAMP_TO_EDGE)
            g.glGenerateMipmap(g.GL_TEXTURE_2D);g.glActiveTexture(g.GL_TEXTURE0)
            return True
        except Exception as exc:
            if not getattr(self,"photo_warning",False):print("Photographic environment fallback:",exc,flush=True);self.photo_warning=True
            return False
    def _shadow_buffer(self):
        if self.shadow_fbo:return
        self.shadow_fbo=int(g.glGenFramebuffers(1));self.shadow_tex=int(g.glGenTextures(1))
        previous=int(g.glGetIntegerv(g.GL_FRAMEBUFFER_BINDING))
        g.glActiveTexture(g.GL_TEXTURE5);g.glBindTexture(g.GL_TEXTURE_2D,self.shadow_tex)
        g.glTexImage2D(g.GL_TEXTURE_2D,0,g.GL_DEPTH_COMPONENT24,2048,2048,0,g.GL_DEPTH_COMPONENT,g.GL_UNSIGNED_INT,None)
        for key in (g.GL_TEXTURE_MIN_FILTER,g.GL_TEXTURE_MAG_FILTER):g.glTexParameteri(g.GL_TEXTURE_2D,key,g.GL_NEAREST)
        for key in (g.GL_TEXTURE_WRAP_S,g.GL_TEXTURE_WRAP_T):g.glTexParameteri(g.GL_TEXTURE_2D,key,g.GL_CLAMP_TO_EDGE)
        g.glBindFramebuffer(g.GL_FRAMEBUFFER,self.shadow_fbo)
        g.glFramebufferTexture2D(g.GL_FRAMEBUFFER,g.GL_DEPTH_ATTACHMENT,g.GL_TEXTURE_2D,self.shadow_tex,0)
        g.glDrawBuffer(g.GL_NONE);g.glReadBuffer(g.GL_NONE)
        status=g.glCheckFramebufferStatus(g.GL_FRAMEBUFFER)
        g.glBindFramebuffer(g.GL_FRAMEBUFFER,previous);g.glBindTexture(g.GL_TEXTURE_2D,0);g.glActiveTexture(g.GL_TEXTURE0)
        if status!=g.GL_FRAMEBUFFER_COMPLETE:raise RuntimeError("Workshop shadow framebuffer unavailable: "+hex(status))
    def floor(self):
        if not self.garage:super().floor()
    def fixtures(self,view,cx,cz,floor):
        # Match the actual 3D light models when installed. The older array
        # remains a fallback for isolated material-asset review.
        actual=any(m.get("extras",{}).get("fixtureTube") for m in view.doc.get("materials",[]))
        if actual:
            from garage_real_lights import light_placements
            rows=light_placements(cx,cz,floor,3.65,4.25,annex=bool(getattr(view,"garage_annex",False)),lift_count=getattr(view,"garage_lift_count",4))
            pos=[(*a["position"],1.65 if a["group"]=="ceiling" else .28) for a in rows]
            dirs=[a["direction"] for a in rows]
        else:
            pos=[(cx+s*1.35,floor+2.31,cz+r*1.65,1.15) for r in (-1,0,1) for s in (-1,1)]
            dirs=[(0.,0.,0.)]*6
        pos=(pos+[(0.,0.,0.,0.)]*48)[:48];dirs=(dirs+[(0.,0.,0.)]*48)[:48]
        return np.asarray(pos,np.float32),np.asarray(dirs,np.float32)
    def shadow(self,view,cx,cz,floor):
        self._shadow_buffer()
        key=(id(self.parts),round(cx,4),round(cz,4),round(floor,4),self._turntable_pose.key,frozenset(view.hidden))
        if key==self.shadow_key:return
        light=QMatrix4x4();lights,_=self.fixtures(view,cx,cz,floor);position=lights[2,:3];light.lookAt(QVector3D(*map(float,position)),QVector3D(cx,floor+.10,cz),QVector3D(0,0,1))
        proj=QMatrix4x4();proj.ortho(-3.7,3.7,-3.7,3.7,.05,8.)
        matrix=proj*light
        previous=int(g.glGetIntegerv(g.GL_FRAMEBUFFER_BINDING));vp=g.glGetIntegerv(g.GL_VIEWPORT)
        g.glBindFramebuffer(g.GL_FRAMEBUFFER,self.shadow_fbo);g.glViewport(0,0,2048,2048)
        g.glClear(g.GL_DEPTH_BUFFER_BIT);g.glDepthMask(True);g.glEnable(g.GL_DEPTH_TEST);g.glDisable(g.GL_BLEND)
        g.glMatrixMode(g.GL_PROJECTION);g.glPushMatrix();g.glLoadMatrixf(proj.data())
        g.glMatrixMode(g.GL_MODELVIEW);g.glPushMatrix();g.glLoadMatrixf(light.data())
        g.glUseProgram(self.depth_program)
        g.glBindBuffer(g.GL_ARRAY_BUFFER,self.buffers[0]);g.glBindBuffer(g.GL_ELEMENT_ARRAY_BUFFER,self.buffers[1])
        g.glEnableClientState(g.GL_VERTEX_ARRAY);g.glVertexPointer(3,g.GL_FLOAT,STRIDE*4,ctypes.c_void_p(0))
        # Only car geometry casts this light's shadow; the light is inside
        # the room. This is a lighting pass only, never a visibility rule.
        groups=view.garage_groups;env=set(groups.get("floor",()))|set(groups.get("ceiling",()))
        pose=self._turntable_pose
        current=False;pose.uniform(self.depth_world_location,False)
        for mesh,i,offset,count,*_ in self.draws:
            if mesh in env or mesh in view.hidden:continue
            active=pose.applies(mesh)
            if active!=current:pose.uniform(self.depth_world_location,active);current=active
            g.glDrawElements(g.GL_TRIANGLES,count,g.GL_UNSIGNED_INT,ctypes.c_void_p(offset))
        pose.uniform(self.depth_world_location,False)
        g.glDisableClientState(g.GL_VERTEX_ARRAY)
        g.glBindBuffer(g.GL_ARRAY_BUFFER,0);g.glBindBuffer(g.GL_ELEMENT_ARRAY_BUFFER,0);g.glUseProgram(0)
        g.glMatrixMode(g.GL_MODELVIEW);g.glPopMatrix();g.glMatrixMode(g.GL_PROJECTION);g.glPopMatrix();g.glMatrixMode(g.GL_MODELVIEW)
        g.glBindFramebuffer(g.GL_FRAMEBUFFER,previous);g.glViewport(*vp);g.glEnable(g.GL_BLEND)
        self.shadow_matrix=matrix;self.shadow_key=key
    def _reflection_buffer(self,width,height):
        size=(max(256,int(width*.75)),max(144,int(height*.75)))
        if self.reflect_fbo and self.reflect_size==size:return
        if self.reflect_fbo:
            g.glDeleteFramebuffers(1,[self.reflect_fbo]);g.glDeleteRenderbuffers(1,[self.reflect_depth]);g.glDeleteTextures([self.reflect_tex,self.floor_reflect_tex])
        self._reflect_key=None
        self.reflect_size=size;w,h=size
        self.reflect_fbo=int(g.glGenFramebuffers(1));self.reflect_tex=int(g.glGenTextures(1));self.floor_reflect_tex=int(g.glGenTextures(1));self.reflect_depth=int(g.glGenRenderbuffers(1))
        previous=int(g.glGetIntegerv(g.GL_FRAMEBUFFER_BINDING))
        g.glActiveTexture(g.GL_TEXTURE6)
        for texture in (self.reflect_tex,self.floor_reflect_tex):
            g.glBindTexture(g.GL_TEXTURE_2D,texture)
            g.glTexImage2D(g.GL_TEXTURE_2D,0,g.GL_RGBA8,w,h,0,g.GL_RGBA,g.GL_UNSIGNED_BYTE,None)
            g.glTexParameteri(g.GL_TEXTURE_2D,g.GL_TEXTURE_MIN_FILTER,g.GL_LINEAR_MIPMAP_LINEAR);g.glTexParameteri(g.GL_TEXTURE_2D,g.GL_TEXTURE_MAG_FILTER,g.GL_LINEAR)
            for key in (g.GL_TEXTURE_WRAP_S,g.GL_TEXTURE_WRAP_T):g.glTexParameteri(g.GL_TEXTURE_2D,key,g.GL_CLAMP_TO_EDGE)
        g.glBindFramebuffer(g.GL_FRAMEBUFFER,self.reflect_fbo);g.glFramebufferTexture2D(g.GL_FRAMEBUFFER,g.GL_COLOR_ATTACHMENT0,g.GL_TEXTURE_2D,self.reflect_tex,0)
        g.glBindRenderbuffer(g.GL_RENDERBUFFER,self.reflect_depth);g.glRenderbufferStorage(g.GL_RENDERBUFFER,g.GL_DEPTH_COMPONENT24,w,h)
        g.glFramebufferRenderbuffer(g.GL_FRAMEBUFFER,g.GL_DEPTH_ATTACHMENT,g.GL_RENDERBUFFER,self.reflect_depth)
        g.glDrawBuffer(g.GL_COLOR_ATTACHMENT0);g.glReadBuffer(g.GL_COLOR_ATTACHMENT0)
        checked=g.glCheckFramebufferStatus(g.GL_FRAMEBUFFER)
        g.glBindRenderbuffer(g.GL_RENDERBUFFER,0);g.glBindFramebuffer(g.GL_FRAMEBUFFER,previous);g.glBindTexture(g.GL_TEXTURE_2D,0);g.glActiveTexture(g.GL_TEXTURE0)
        if checked!=g.GL_FRAMEBUFFER_COMPLETE:raise RuntimeError("Room reflection framebuffer incomplete")
    def _render_color(self,view,pass_name):
        # Leave the shadow pass and all architecture alone. Use the caller's
        # actual fixed-function matrices, including both mirrored floor planes.
        pose=self._turntable_pose
        draw=lambda: render_turntable(self,view,pose) if pose.active or self._has_paint_override else Preview.render(self,view)
        groups=view.garage_groups
        candidates=frozenset(groups.get("photo_cull",()))|frozenset(groups.get("installed",()))
        if not candidates or getattr(view,"wire",False) or getattr(view,"xray",False):
            return draw()
        old=view.hidden
        try:
            from garage_frustum import extents,outside
            if (getattr(self,"_clip_parts",None) is not view.parts or
                getattr(self,"_clip_candidates",None)!=candidates):
                self._clip_bounds=extents(view.parts,candidates)
                self._clip_parts=view.parts;self._clip_candidates=candidates
            omitted=outside(*self._clip_bounds,g.glGetDoublev(g.GL_MODELVIEW_MATRIX),g.glGetDoublev(g.GL_PROJECTION_MATRIX))
        except Exception:
            omitted=set() # fail open, never risk hiding geometry
        if not hasattr(self,"clip_submission_counts"):self.clip_submission_counts={}
        self.clip_submission_counts[pass_name]=len(omitted)
        view.hidden=set(old)|omitted
        try:return draw()
        finally:view.hidden=old

    def reflect_room(self,view,plane,texture,unit):
        # Render the actual walls, props and vehicle reflected across the
        # platform's horizontal surface. Floor geometry is excluded only
        # from this secondary optical pass to avoid reflecting itself.
        vp=g.glGetIntegerv(g.GL_VIEWPORT);previous=int(g.glGetIntegerv(g.GL_FRAMEBUFFER_BINDING))
        oldhidden=view.hidden
        clear=g.glGetFloatv(g.GL_COLOR_CLEAR_VALUE)
        front=int(g.glGetIntegerv(g.GL_FRONT_FACE))
        try:
            g.glBindFramebuffer(g.GL_FRAMEBUFFER,self.reflect_fbo);g.glFramebufferTexture2D(g.GL_FRAMEBUFFER,g.GL_COLOR_ATTACHMENT0,g.GL_TEXTURE_2D,texture,0);g.glViewport(0,0,*self.reflect_size)
            g.glClearColor(0.,0.,0.,0.);g.glDepthMask(True);g.glClear(g.GL_COLOR_BUFFER_BIT|g.GL_DEPTH_BUFFER_BIT)
            g.glUseProgram(self.program);g.glUniform1i(self.loc("reflectionValid"),False);g.glUseProgram(0)
            view.hidden=set(oldhidden)|set(view.garage_groups.get("floor",()))
            g.glMatrixMode(g.GL_MODELVIEW);g.glPushMatrix()
            try:
                g.glTranslatef(0.,2*plane,0.);g.glScalef(1.,-1.,1.);g.glFrontFace(g.GL_CW if front==g.GL_CCW else g.GL_CCW)
                self._render_color(view,"podium reflection" if unit==6 else "floor reflection")
            finally:
                g.glMatrixMode(g.GL_MODELVIEW);g.glPopMatrix();g.glFrontFace(front)
        finally:
            view.hidden=oldhidden
            g.glBindFramebuffer(g.GL_FRAMEBUFFER,previous);g.glViewport(*vp);g.glClearColor(*clear)
        g.glActiveTexture(g.GL_TEXTURE0+unit);g.glBindTexture(g.GL_TEXTURE_2D,texture);g.glGenerateMipmap(g.GL_TEXTURE_2D);g.glActiveTexture(g.GL_TEXTURE0)
        return True
    def _animate_screens(self,view):
        state=getattr(view,"garage_motion_state",None)
        if not state or state[0] is not view.parts or self.bound is not self.parts or view.dirty_images:
            return
        _,frames,index=state
        if not frames:return
        from garage_scan_motion import patch_pixels
        motions=[]
        for mat in view.doc.get("materials",()):
            layout=mat.get("extras",{}).get("motionLayout")
            ref=mat.get("emissiveTexture")
            if layout not in frames or not ref:continue
            key,_,params,_=self._paint_texture(view,ref,True)
            handle=self.textures.get(key)
            if not handle or handle not in self._motion_sizes or self._motion_uploaded.get(handle)==index:
                continue
            motions.append((handle,layout,params[2]>=9984))
        if not motions:return
        alignment=int(g.glGetIntegerv(g.GL_UNPACK_ALIGNMENT))
        g.glActiveTexture(g.GL_TEXTURE0);g.glPixelStorei(g.GL_UNPACK_ALIGNMENT,1)
        self._motion_epoch+=1
        try:
            for handle,layout,mips in motions:
                x,y,w,h,pixels=patch_pixels(frames[layout],index,self._motion_sizes[handle])
                g.glBindTexture(g.GL_TEXTURE_2D,handle)
                g.glTexSubImage2D(g.GL_TEXTURE_2D,0,x,y,w,h,g.GL_RGB,g.GL_UNSIGNED_BYTE,pixels)
                if mips:g.glGenerateMipmap(g.GL_TEXTURE_2D)
                self._motion_uploaded[handle]=index
        finally:
            g.glBindTexture(g.GL_TEXTURE_2D,0);g.glPixelStorei(g.GL_UNPACK_ALIGNMENT,alignment)

    def _reflection_key(self,view,vp,platform,floor,center,eye,rotation,lamps,directions,shadow_ok,env_ok):
        # Dynamic overlays and a pending texture reload must always render.
        if view.dirty_images or (view.emissive and getattr(view,"lighting",None)):
            return None
        try:
            # Paint edits can mutate the material list without replacing
            # geometry. Compare data, not object ids or rounded angles.
            materials=json.dumps((view.doc.get("materials",()),view.rows),
                                 separators=(",",":"),allow_nan=False)
        except (TypeError,ValueError,OverflowError):
            return None
        gl_values=lambda token: np.asarray(g.glGetFloatv(token),dtype=np.float32).tobytes()
        return (tuple(vp),self.reflect_size,self._motion_epoch,self._turntable_pose.key,platform,floor,center,tuple(eye),rotation.tobytes(),
                lamps.tobytes(),directions.tobytes(),
                tuple(self.shadow_matrix.data()) if shadow_ok else None,
                self.env_tex if env_ok else 0,
                gl_values(g.GL_MODELVIEW_MATRIX),gl_values(g.GL_PROJECTION_MATRIX),
                int(g.glGetIntegerv(g.GL_FRONT_FACE)),
                frozenset(view.garage_groups.get("floor",())),frozenset(view.hidden),
                view.yaw,view.pitch,view.focus,view.shading_mode,view.emissive,
                tuple(bool(getattr(view,k,False)) for k in ("perspective","night","xray","wire")),
                getattr(view,"paint_gradient_axis",None),materials)

    def _planar_reflections(self,view,vp,platform,floor,center,eye,rotation,lamps,directions,shadow_ok,env_ok):
        self._reflection_buffer(vp[2],vp[3])
        key=self._reflection_key(view,vp,platform,floor,center,eye,rotation,lamps,directions,shadow_ok,env_ok)
        if key is not None and key==self._reflect_key:
            # Last frame unbound these units. Bind existing mip chains
            # without re-rendering either mirrored copy of the scene.
            for unit,texture in ((6,self.reflect_tex),(8,self.floor_reflect_tex)):
                g.glActiveTexture(g.GL_TEXTURE0+unit);g.glBindTexture(g.GL_TEXTURE_2D,texture)
            g.glActiveTexture(g.GL_TEXTURE0)
            g.glDepthFunc(g.GL_LESS);g.glDepthMask(True)
            return True
        self._reflect_key=None
        valid=self.reflect_room(view,platform,self.reflect_tex,6) and self.reflect_room(view,floor,self.floor_reflect_tex,8)
        if valid:self._reflect_key=key
        return valid
    def _drop_optical_targets(self):
        """Performance never retains buffers for the Complex optical passes."""
        if self.shadow_tex:g.glDeleteTextures([self.shadow_tex])
        if self.shadow_fbo:g.glDeleteFramebuffers(1,[self.shadow_fbo])
        if self.reflect_fbo:g.glDeleteFramebuffers(1,[self.reflect_fbo])
        if self.reflect_depth:g.glDeleteRenderbuffers(1,[self.reflect_depth])
        mirrors=[t for t in (self.reflect_tex,self.floor_reflect_tex) if t]
        if mirrors:g.glDeleteTextures(mirrors)
        self.shadow_tex=self.shadow_fbo=self.reflect_fbo=self.reflect_depth=0
        self.reflect_tex=self.floor_reflect_tex=0
        self.shadow_key=self.shadow_matrix=self._reflect_key=self.reflect_size=None

    def render(self,view):
        groups=getattr(view,"garage_groups",{})
        self.garage=bool(groups);performance="performance" in groups
        if performance and (self.shadow_fbo or self.reflect_fbo or self.shadow_tex or self.reflect_tex):self._drop_optical_targets()
        self._turntable_pose=pose_from_view(view)
        from paint_gradient import preview_stops,preview_suppression
        axis=getattr(view,"paint_gradient_axis",None)
        mats=(view.doc or {}).get("materials",())
        self._has_gradient=axis is not None and any(preview_stops(m) for m in mats)
        self._has_paint_override=self._has_gradient or any(any(preview_suppression(m)) for m in mats)
        self.prepare(view)
        if not self.draws:return
        if not self._paced_materials(view):return
        success=False
        if self.garage:
            cx,cz=view.garage_center;floor=getattr(view,"garage_floor_y",-.45)
            if not performance:
                try:self._animate_screens(view)
                except Exception as ex:
                    if not getattr(self,"reported_screen_motion",False):print("Diagnostic animation unavailable:",ex,flush=True);self.reported_screen_motion=True
                try:
                    self.shadow(view,cx,cz,floor);success=self.shadow_matrix is not None
                except Exception as ex:
                    if not getattr(self,"reported_shadow",False):
                        print("Workshop shadow unavailable:",ex,flush=True);self.reported_shadow=True
        g.glUseProgram(self.program)
        self._turntable_pose.uniform(self.loc("objectWorld"),False)
        g.glUniform1i(self.loc("paintGradientCount"),0)
        if self._has_gradient:g.glUniform2f(self.loc("paintGradientAxis"),*axis)
        g.glUniform1i(self.loc("garageLighting"),self.garage);g.glUniform1i(self.loc("shadowValid"),success)
        env_ok=self.garage and self.environment();g.glUniform1i(self.loc("photoEnvValid"),env_ok)
        if env_ok:g.glActiveTexture(g.GL_TEXTURE7);g.glBindTexture(g.GL_TEXTURE_2D,self.env_tex);g.glActiveTexture(g.GL_TEXTURE0)
        if self.garage:
            g.glUniform3f(self.loc("roomCenter"),cx,floor,cz);g.glUniform1f(self.loc("roomFloor"),floor)
            platform=getattr(view,"garage_platform_y",floor+.043);g.glUniform1f(self.loc("platformY"),platform)
            eye=view.eye();g.glUniform3f(self.loc("worldEye"),*eye)
            lightpos,lightdirs=self.fixtures(view,cx,cz,floor)
            g.glUniform4fv(self.loc("lampData[0]"),48,lightpos);g.glUniform3fv(self.loc("lampDirection[0]"),48,lightdirs)
            rotation=np.asarray(view.rotation(),dtype=np.float32).reshape(9)
            g.glUniformMatrix3fv(self.loc("toWorld"),1,g.GL_FALSE,rotation)
            if success:
                g.glUniformMatrix4fv(self.loc("lightMatrix"),1,g.GL_FALSE,self.shadow_matrix.data())
                g.glActiveTexture(g.GL_TEXTURE5);g.glBindTexture(g.GL_TEXTURE_2D,self.shadow_tex);g.glActiveTexture(g.GL_TEXTURE0)
        g.glUniform1i(self.loc("reflectionValid"),False);g.glUseProgram(0)
        if self.garage and not performance:
            try:
                vp=g.glGetIntegerv(g.GL_VIEWPORT)
                reflected=self._planar_reflections(view,vp,platform,floor,(cx,cz),eye,rotation,lightpos,lightdirs,success,env_ok)
            except Exception as ex:
                self._reflect_key=None;reflected=False
                if not getattr(self,"reported_reflection",False):print("Workshop reflection unavailable:",ex,flush=True);self.reported_reflection=True
            g.glUseProgram(self.program)
            vp=g.glGetIntegerv(g.GL_VIEWPORT);g.glUniform2f(self.loc("screenSize"),float(vp[2]),float(vp[3]));g.glUniform1i(self.loc("reflectionValid"),reflected)
            g.glUseProgram(0)
        if self.garage:self._render_color(view,"main")
        elif self._has_paint_override:render_turntable(self,view,self._turntable_pose)
        else:super().render(view)
        freed=0;prewarm=(0,0,"Unavailable")
        if self.garage and getattr(view,"garage_annex",False) and not self.workshop_ready(view):
            try:
                from garage_gpu_preload import trim_unborrowed,active_status
                prewarm=active_status()
                freed=trim_unborrowed()
            except Exception as exc:print("Workshop preload trim unavailable:",exc,flush=True)
        if self._is_paced_workshop(view) and not self.workshop_ready(view) and hasattr(self,"_gpu_start"):
            print(f"Paint first frame: {perf_counter()-self._gpu_start:.2f}s paced; "
                  f"geometry {getattr(self,'_gpu_geometry_wall',0.):.2f}s "
                  f"({self._gpu_geometry_ms:.1f}ms GUI batches), "
                  f"material batches {self._gpu_material_ms:.1f}ms, "
                  f"{self.background_adopted} preloaded maps adopted from {prewarm[0]} ready / {prewarm[1]} planned ({prewarm[2]}), "
                  f"{self._paint_size}px texture cap, "
                  f"{self.bytes/1048576:.0f} MiB texture estimate, "
                  f"{self._gpu_geometry_bytes/1048576:.0f} MiB vertex/index buffers, "
                  f"{freed/1048576:.0f} MiB speculative resources released (estimate).",flush=True)
        self._visible_parts=view.parts;self._upload_status=(1,1,"Showroom rendered")
        if self.garage:
            g.glActiveTexture(g.GL_TEXTURE5);g.glBindTexture(g.GL_TEXTURE_2D,0);g.glActiveTexture(g.GL_TEXTURE6);g.glBindTexture(g.GL_TEXTURE_2D,0);g.glActiveTexture(g.GL_TEXTURE7);g.glBindTexture(g.GL_TEXTURE_2D,0);g.glActiveTexture(g.GL_TEXTURE8);g.glBindTexture(g.GL_TEXTURE_2D,0);g.glActiveTexture(g.GL_TEXTURE0)
    def destroy(self):
        super().destroy();g.glDeleteProgram(self.depth_program)
        if self.shadow_tex:g.glDeleteTextures([self.shadow_tex])
        if self.env_tex:g.glDeleteTextures([self.env_tex])
        if self.shadow_fbo:g.glDeleteFramebuffers(1,[self.shadow_fbo])
        if self.reflect_fbo:g.glDeleteFramebuffers(1,[self.reflect_fbo]);g.glDeleteRenderbuffers(1,[self.reflect_depth]);g.glDeleteTextures([self.reflect_tex,self.floor_reflect_tex])

