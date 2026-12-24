"""Bounded first-Paint GPU work. Workers only pack/hash; GUI owns all GL."""
from collections import OrderedDict,deque
from queue import Queue,Empty,Full
from threading import Event,Thread
from types import SimpleNamespace
from time import perf_counter
import numpy as np

CHUNK=4*1024*1024
CPU_MAT_BUDGET=.005

def _background():
    from garage_warmup import _background_priority
    try:_background_priority()
    except OSError:pass

class GeometryStream:
    """Stream exact stock packed vectors and indices, with three bounded queued chunks."""
    def __init__(self,view,fill,stride):
        self.parts=view.parts;self.doc=view.doc;self.cancel=Event()
        self.vbytes=sum(len(x[2]) for x in self.parts)*stride*4
        self.ibytes=sum(np.asarray(x[-1]).size for x in self.parts)*4
        self.done=0;self.total=self.vbytes+self.ibytes
        self.queue=Queue(3);self.warnings=[]
        proxy=SimpleNamespace(doc=self.doc,blob=view.blob,warn=self.warnings.append)
        self.worker=Thread(target=self._pack,args=(proxy,fill,stride),daemon=True,name="sav-workshop-vertex-pack")
        self.worker.start()

    def _send(self,item):
        while not self.cancel.is_set():
            try:self.queue.put(item,timeout=.2);return True
            except Full:pass
        return False

    def _pack(self,view,fill,stride):
        _background()
        source=getattr(self.parts,"source",[])
        low,high=np.full(3,np.inf),np.full(3,-np.inf)
        draws=[];vertex=offset=0
        buffers=[bytearray(),bytearray()];starts=[0,0]
        def flush(which):
            buf=buffers[which]
            if not buf:return True
            length=len(buf)
            if not self._send(("data",which,starts[which],bytes(buf))):return False
            starts[which]+=length;buf.clear();return True
        def pack(which,array):
            data=memoryview(np.ascontiguousarray(array)).cast("B");pos=0
            while pos<len(data):
                count=min(CHUNK-len(buffers[which]),len(data)-pos)
                buffers[which].extend(data[pos:pos+count]);pos+=count
                if len(buffers[which])==CHUNK and not flush(which):return False
            return True
        try:
            for k,(mesh,idx,v,n,ix) in enumerate(self.parts):
                if self.cancel.is_set():return
                arr=np.zeros((len(v),stride),dtype=np.float32)
                arr[:,:3],arr[:,3:6],arr[:,6:10]=v,n,1.
                refs=[None]*4
                if source and view.doc:
                    attrs,matrix=source[k];refs=fill(view,arr,attrs,matrix,idx)
                lo,hi=v.min(0),v.max(0)
                low,high=np.minimum(low,lo),np.maximum(high,hi)
                idx_data=np.ascontiguousarray(ix+vertex,dtype=np.uint32)
                draws.append((mesh,idx,offset,idx_data.size,tuple(refs),(lo+hi)*.5))
                if not pack(0,arr) or not pack(1,idx_data):return
                vertex+=len(v);offset+=idx_data.nbytes
            if flush(0) and flush(1):self._send(("done",draws,(low,high)))
        except Exception as exc:self._send(("error",exc))

    def take(self):
        try:return self.queue.get_nowait()
        except Empty:return None

class MaterialStream:
    """CPU-only texture preflight; GUI processes bounded material uploads."""
    def __init__(self,view,draws,limit,planner):
        self.parts=view.parts;self.doc=view.doc;self.cancel=Event()
        self.done=Event();self.error=None;self.result=None
        ids=OrderedDict()
        for _,idx,_,_,refs,_ in draws:
            ids.setdefault((idx,tuple(bool(x) for x in refs)),refs)
        self.handles={key:[0]*4 for key in ids}
        self.jobs=deque((key,i,ref) for key,refs in ids.items() for i,ref in enumerate(refs) if ref)
        self.total=len(self.jobs);self.completed=0
        proxy=SimpleNamespace(doc=view.doc,blob=view.blob,source=view.source)
        self.worker=Thread(target=self._preflight,args=(proxy,draws,limit,planner),daemon=True,
                           name="sav-workshop-map-plan")
        self.worker.start()

    def _preflight(self,proxy,draws,limit,planner):
        _background()
        try:
            if not self.cancel.is_set():self.result=planner(proxy,draws,limit)
        except Exception as exc:self.error=exc
        finally:self.done.set()

    def tick(self,fetch,warn,budget=CPU_MAT_BUDGET,max_refs=32):
        start=perf_counter();processed=0
        while self.jobs:
            key,i,ref=self.jobs.popleft()
            try:self.handles[key][i]=fetch(ref,i in (0,3))
            except Exception as exc:warn(f"Workshop material {key[0]} map {i}: {exc}")
            self.completed+=1;processed+=1
            if processed>=max_refs or perf_counter()-start>=budget:return not self.jobs
        return True
