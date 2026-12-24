"""Paced shared-context texture residency for the preloaded full workshop.

No draws or vehicle state. One decoded CPU item is queued, then one GPU upload
at most per idle Qt timer tick. Texture adoption waits for its GL fence and
requires real context sharing. Unsupported contexts behave like the old path.
"""
from collections import deque
from io import BytesIO
from queue import Queue,Empty,Full
from threading import Event,Thread
from time import monotonic,perf_counter
import hashlib

_OWNER=None
_FEED=None
MAX_BACKGROUND_BYTES=2304*1024**2
SLICE_MS=80

def _previous_context():
    from PySide6.QtGui import QOpenGLContext
    prior=QOpenGLContext.currentContext()
    return prior,prior.surface() if prior is not None else None

def _unwind_context(current,prior):
    current.doneCurrent()
    ctx,surface=prior
    if ctx is not None and surface is not None and ctx.isValid():
        ctx.makeCurrent(surface)

def active_status():
    return _OWNER.status() if _OWNER is not None else (0,0,"Disabled")

def borrow_texture(key,size):
    owner=_OWNER
    if owner is None:return None
    row=owner.ready.get(key)
    if row is None and not owner.pending:return None
    if not _can_reclaim(owner):return None
    if row is None and owner.pending:
        # If input just paused the timer, inspect pending fences without
        # waiting. A completed upload is reusable immediately in Paint.
        from OpenGL import GL as g
        try:owner._complete(g)
        except Exception as exc:
            print("Workshop background fence check:",exc,flush=True)
            return None
        row=owner.ready.get(key)
    if row is None or max(row[1],row[2])>size:return None
    return row

def _can_reclaim(owner):
    from PySide6.QtGui import QOpenGLContext
    current=QOpenGLContext.currentContext()
    return current is not None and owner.context is not None and QOpenGLContext.areSharing(current,owner.context)

def retain_borrowed(key):
    owner=_OWNER
    if owner is not None and key in owner.ready:
        owner.leases[key]=owner.leases.get(key,0)+1

def _reclaim_unleased(owner,keys):
    if not _can_reclaim(owner):return 0
    from OpenGL import GL as g
    pending=[(key,owner.ready[key]) for key in keys
             if not owner.leases.get(key,0) and key in owner.ready]
    freed=sum(row[3] for _,row in pending)
    if pending:
        try:g.glDeleteTextures([row[0] for _,row in pending])
        except Exception as exc:
            print("Workshop texture release deferred:",exc,flush=True)
            return 0
        for key,_ in pending:owner.ready.pop(key,None)
        owner.charge-=freed
    return freed

def release_borrowed(keys):
    owner=_OWNER
    if owner is None:return
    for key in keys:
        if owner.leases.get(key,0)<=1:owner.leases.pop(key,None)
        else:owner.leases[key]-=1
    if owner.trimmed:_reclaim_unleased(owner,keys)

def trim_unborrowed():
    """After true first Paint, shed exact but unused speculative GL objects."""
    owner=_OWNER
    if owner is None or not _can_reclaim(owner):return 0
    from OpenGL import GL as g
    owner.trimmed=True;owner.cancel.set();owner.timer.stop()
    # These in-flight handles were never visible to any renderer.
    pending_freed=0;pending_handles=[]
    while owner.pending:
        _,handle,_,_,charged,fence=owner.pending.popleft()
        g.glDeleteSync(fence);pending_handles.append(handle);pending_freed+=charged
    if pending_handles:g.glDeleteTextures(pending_handles)
    owner.charge-=pending_freed
    try:
        while True:owner.items.get_nowait()
    except Empty:pass
    return pending_freed+_reclaim_unleased(owner,tuple(owner.ready))

def image_metadata(doc,source):
    owner=_OWNER;origin=doc.get("_savStaticImageOrigin")
    if owner is None or not origin or origin[0]!=owner.template_token:return None
    offset,count=origin[1:]
    return owner.image_metadata.get(source-offset) if offset<=source<offset+count else None

def _material_refs(doc,start=0):
    slots=(("baseColorTexture",True),("normalTexture",False),
           ("metallicRoughnessTexture",False),("emissiveTexture",True))
    for row in doc.get("materials",())[start:]:
        for n,(name,color) in enumerate(slots):
            ref=(row.get("pbrMetallicRoughness",{}) if n in (0,2) else row).get(name)
            if isinstance(ref,dict) and isinstance(ref.get("index"),int):yield ref["index"],color

def _describe(doc,blob,metadata=None):
    from PIL import Image
    from preview_renderer import image_bytes,WRAPS,FILTERS
    names=list(dict.fromkeys(_material_refs(doc)))
    imgs={}; seen=set()
    for idx,color in names:
        try:
            t=doc["textures"][idx];source=t["source"];image=doc["images"][source]
            uri=image.get("uri","")
            if (uri and not uri.startswith("data:")) or image.get("extras",{}).get("motionLayout"):
                continue
            sampler=doc["samplers"][t["sampler"]] if "sampler" in t else {}
            params=(sampler.get("wrapS",10497),sampler.get("wrapT",10497),sampler.get("minFilter",9987),sampler.get("magFilter",9729))
            if params[0] not in WRAPS or params[1] not in WRAPS or params[2] not in FILTERS or params[3] not in (9728,9729):continue
            if source not in imgs:
                payload,ext=image_bytes(None,doc,blob,image)
                with Image.open(BytesIO(payload)) as im:dims=im.size
                imgs[source]=((hashlib.sha256(payload).digest(),ext),dims)
                if metadata is not None:metadata[source]=imgs[source]
            digest,dims=imgs[source]
            key=("embedded",digest,color,params,None)
            if key in seen:continue
            seen.add(key)
            yield key,image,params,dims
        except (OSError,ValueError,TypeError,KeyError,IndexError,Image.DecompressionBombError):
            continue

class TextureFeed:
    """Small immutable, best-effort mailbox from the CPU scene builder."""
    def __init__(self,token):
        self.token=token;self.closed=Event();self.template=None
        self.pending=Queue(maxsize=12);self._cursor=0;self._seen=set()
    def offer(self,doc,blob):
        from preview_renderer import image_bytes,WRAPS,FILTERS
        materials=doc.get("materials",())
        while self._cursor<len(materials) and not self.pending.full():
            current=self._cursor
            for idx,color in _material_refs({"materials":(materials[current],)}):
                try:
                    t=doc["textures"][idx];source=t["source"];image=doc["images"][source]
                    sample=doc["samplers"][t["sampler"]] if "sampler" in t else {}
                    params=(sample.get("wrapS",10497),sample.get("wrapT",10497),
                            sample.get("minFilter",9987),sample.get("magFilter",9729))
                    if params[0] not in WRAPS or params[1] not in WRAPS or params[2] not in FILTERS or params[3] not in (9728,9729):continue
                    uri=image.get("uri","")
                    if (uri and not uri.startswith("data:")) or image.get("extras",{}).get("motionLayout"):continue
                    key=(source,color,params)
                    if key in self._seen:continue
                    payload,ext=image_bytes(None,doc,blob,image)
                    # Some large images are quicker to handle in the final
                    # scanner than to queue during active CPU assembly.
                    if len(payload)>6*1024**2:self._seen.add(key);continue
                    self.pending.put_nowait((key,bytes(payload),ext))
                    self._seen.add(key)
                except Full:return # revisit the unfinished material next checkpoint
                except (OSError,ValueError,TypeError,KeyError,IndexError):continue
            self._cursor+=1

def begin_texture_feed(token):
    global _FEED
    _FEED=TextureFeed(token)
    return _FEED

class Residency:
    def __init__(self,app,window,warm):
        from PySide6.QtCore import QTimer
        self.warm=warm;self.context=None;self.surface=None
        self.ready={};self.pending=deque();self.charge=0
        self.leases={};self.trimmed=False
        self.template_token=None;self.image_metadata={}
        self.items=Queue(maxsize=1);self.cancel=Event();self.mode_paused=Event();self.worker=None
        self.total=0;self.dispatched=0;self.done=False;self.state="Waiting for CPU workshop"
        self.timer=QTimer(window);self.timer.setInterval(SLICE_MS);self.timer.timeout.connect(self.tick)
        app.aboutToQuit.connect(self.close)

    def status(self):return len(self.ready),self.total,self.state

    def _wait_put(self,row):
        while not self.cancel.is_set():
            try:self.items.put(row,timeout=.2);return True
            except Full:pass
        return False

    def _chosen_complex(self):
        paused=getattr(self,"mode_paused",None)
        while paused is not None and paused.is_set():
            if self.cancel.wait(.10):return False
        return not self.cancel.is_set()

    def _decode_cpu(self,initial,limit):
        try:
            from garage_warmup import _background_priority
            try:_background_priority()
            except OSError:pass
            from preview_renderer import decode
            from PIL import Image
            feed=initial if isinstance(initial,TextureFeed) else None
            seen=set();reserved=0
            def queue_map(key,params,decoded):
                nonlocal reserved
                w,h=decoded.size;charged=6*w*h
                if key in seen or reserved+charged>MAX_BACKGROUND_BYTES:return True
                if not self._wait_put((key,params,w,h,charged,decoded.tobytes())):return False
                reserved+=charged;seen.add(key);return True
            if feed is not None:
                while self._chosen_complex():
                    try:(source,color,params),payload,ext=feed.pending.get(timeout=.13)
                    except Empty:
                        if feed.closed.is_set():break
                        continue
                    try:
                        with Image.open(BytesIO(payload)) as img:
                            content=(hashlib.sha256(payload).digest(),ext)
                            self.image_metadata[source]=(content,img.size)
                            key=("embedded",content,color,params,None)
                            if key in seen:continue
                            img.thumbnail((limit,limit),Image.Resampling.LANCZOS)
                            if not queue_map(key,params,img.convert("RGBA")):return
                    except (OSError,ValueError,TypeError,Image.DecompressionBombError):continue
            template=feed.template if feed is not None else initial
            if template is None or self.cancel.is_set():return
            tasks=list(_describe(template.doc,template.blob,self.image_metadata))
            self.total=len(tasks)
            for key,image,params,dims in tasks:
                if not self._chosen_complex():return
                if key in seen or reserved+6*dims[0]*dims[1]>MAX_BACKGROUND_BYTES:continue
                try:
                    if not queue_map(key,params,decode(None,template.doc,template.blob,image,limit)):return
                except (OSError,ValueError,TypeError,KeyError,IndexError):continue
        finally:self.done=True

    def _create_context(self):
        from PySide6.QtGui import QOpenGLContext,QOffscreenSurface
        from OpenGL import GL as g
        shared=QOpenGLContext.globalShareContext()
        if shared is None or not shared.isValid():return False
        ctx=QOpenGLContext();ctx.setFormat(shared.format());ctx.setShareContext(shared)
        if not ctx.create() or not QOpenGLContext.areSharing(ctx,shared):return False
        surface=QOffscreenSurface();surface.setFormat(ctx.format());surface.create()
        prior=_previous_context()
        if not surface.isValid() or not ctx.makeCurrent(surface):return False
        try:
            if not (bool(g.glFenceSync) and bool(g.glClientWaitSync) and bool(g.glDeleteSync)):return False
            limit=min(4096,int(g.glGetIntegerv(g.GL_MAX_TEXTURE_SIZE)))
            if limit<256:return False
            self._limit=limit
        finally:_unwind_context(ctx,prior)
        self.context=ctx;self.surface=surface
        return True

    def _complete(self,g):
        remaining=deque()
        while self.pending:
            key,handle,w,h,charged,fence=self.pending.popleft()
            result=g.glClientWaitSync(fence,0,0)
            if result in (g.GL_ALREADY_SIGNALED,g.GL_CONDITION_SATISFIED):
                g.glDeleteSync(fence);self.ready[key]=(handle,w,h,charged)
            elif result==g.GL_WAIT_FAILED:
                g.glDeleteSync(fence);g.glDeleteTextures([handle]);self.charge-=charged
            else:remaining.append((key,handle,w,h,charged,fence))
        self.pending=remaining

    def _upload(self,g,row):
        key,params,w,h,charged,pixels=row
        if key in self.ready or self.charge+charged>MAX_BACKGROUND_BYTES:return
        handle=int(g.glGenTextures(1))
        try:
            g.glBindTexture(g.GL_TEXTURE_2D,handle)
            for pname,value in zip((g.GL_TEXTURE_WRAP_S,g.GL_TEXTURE_WRAP_T,g.GL_TEXTURE_MIN_FILTER,g.GL_TEXTURE_MAG_FILTER),params):
                g.glTexParameteri(g.GL_TEXTURE_2D,pname,value)
            g.glTexImage2D(g.GL_TEXTURE_2D,0,g.GL_SRGB8_ALPHA8 if key[2] else g.GL_RGBA8,
                           w,h,0,g.GL_RGBA,g.GL_UNSIGNED_BYTE,pixels)
            if params[2]>=9984:g.glGenerateMipmap(g.GL_TEXTURE_2D)
            fence=g.glFenceSync(g.GL_SYNC_GPU_COMMANDS_COMPLETE,0);g.glFlush()
            if not fence:raise RuntimeError("Texture upload fence unavailable")
            self.pending.append((key,handle,w,h,charged,fence));self.charge+=charged
            self.dispatched+=1
        except Exception:
            g.glDeleteTextures([handle])
            raise
        finally:g.glBindTexture(g.GL_TEXTURE_2D,0)

    def tick(self):
        from OpenGL import GL as g
        # User input/foreground model workers take priority; no render().
        with self.warm.cv:
            closed=self.warm.closed
            idle=not self.warm.foreground and self.warm.until<=monotonic()
        if closed:
            self.cancel.set()
            if not self.pending:self.timer.stop();self.state="Paused for Paint";return
        if not idle:return
        if self.worker is None and not closed:
            from garage_full_cache import active_template
            template=active_template()
            if template is None and (_FEED is None or _FEED.pending.empty()):return
            source=template if template is not None else _FEED
            try:
                if not self._create_context():raise RuntimeError("No compatible shared OpenGL context")
                self.template_token=source.token if isinstance(source,TextureFeed) else source.cache_token
                self.worker=Thread(target=self._decode_cpu,args=(source,self._limit),daemon=True,name="sav-workshop-texture-decode")
                self.worker.start();self.state="Uploading background textures"
            except (RuntimeError,ValueError) as exc:
                self.state=str(exc);self.timer.stop();print("Workshop background GL unavailable:",exc,flush=True)
            return
        prior=_previous_context()
        if self.context is None or not self.context.makeCurrent(self.surface):return
        try:
            self._complete(g)
            # Do not enqueue an unbounded driver queue under load.
            if not closed and len(self.pending)<2:
                try:row=self.items.get_nowait()
                except Empty:row=None
                if row is not None:
                    start=perf_counter();self._upload(g,row)
                    elapsed=(perf_counter()-start)*1000
                    cadence=55 if elapsed<3.5 else 85 if elapsed<8. else 135
                    if cadence!=self.timer.interval():self.timer.setInterval(cadence)
            if (self.done or closed) and not self.pending and (self.items.empty() or closed):
                self.state="Ready for Paint";self.timer.stop()
        except Exception as exc:
            self.state="Background upload stopped; Paint will upload remaining textures"
            print("Workshop GPU preload paused:",exc,flush=True)
            self.cancel.set();self.timer.stop()
        finally:_unwind_context(self.context,prior)

    def close(self):
        global _OWNER
        self.cancel.set();self.timer.stop()
        prior=_previous_context()
        if self.context is not None and self.context.makeCurrent(self.surface):
            from OpenGL import GL as g
            try:
                handles=[row[0] for row in self.ready.values()]
                for _,handle,_,_,_,fence in self.pending:
                    handles.append(handle);g.glDeleteSync(fence)
                if handles:g.glDeleteTextures(handles)
            finally:_unwind_context(self.context,prior)
        self.ready.clear();self.pending.clear();self.leases.clear()
        if _OWNER is self:_OWNER=None
_FEED=None

def pause_complex_workshop(window,paused=True):
    paused=bool(paused)
    warm=getattr(window,"_garage_preload",None)
    previous=getattr(window,"_complex_preload_pause",None)
    if paused and warm is not None and previous is not warm:
        warm.pause();window._complex_preload_pause=warm
    elif not paused and previous is not None:
        previous.resume();window._complex_preload_pause=None
    owner=getattr(window,"_garage_gpu_preload",None)
    if owner is not None:
        if paused:
            owner.mode_paused.set();owner.timer.stop()
        else:
            owner.mode_paused.clear();arm_gpu_preload(window)

def arm_gpu_preload(window):
    owner=getattr(window,"_garage_gpu_preload",None)
    if owner is not None and not owner.cancel.is_set() and not owner.mode_paused.is_set() and not owner.timer.isActive():owner.timer.start()

def attach_gpu_preload(app,window,warm):
    global _OWNER
    if (_OWNER is not None and _OWNER.cancel.is_set() and not _OWNER.leases and
            (_OWNER.worker is None or not _OWNER.worker.is_alive())):_OWNER.close()
    if _OWNER is None:_OWNER=Residency(app,window,warm)
    window._garage_gpu_preload=_OWNER
    return _OWNER
