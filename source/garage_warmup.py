"""Best-effort immutable Paint source warmup. No Qt, OpenGL or live fit state."""
import ctypes
import os
from importlib import import_module
from threading import Condition, Thread
from time import monotonic

MIB=1024**2
STARTUP_DELAY_MS=2300
FULL_ROOM_BUDGET=850*MIB
FULL_ROOM_TASK=("garage_full_cache","prepare_startup",(),FULL_ROOM_BUDGET//MIB)
MIN_AVAILABLE=3*1024**3
WARM_BUDGET=232*MIB
# Prefer caches with exact argument keys used by append_workshop.
# Estimates bound what is retained; placement and renderer uploads stay demand-driven.
TASKS=(
 FULL_ROOM_TASK,
 ("garage_room_maps","room_maps",("warehouse_wall",),17),
 ("garage_room_maps","room_maps",("floor_slab",),15),
 ("garage_room_maps","room_maps",("steel",),12),
 ("garage_room_maps","room_maps",("blacksteel",),12),
 ("garage_floor","floor_maps",("floor_deck",),10),
 ("garage_floor","floor_maps",("floor_rim",),10),
 ("garage_scene","texture",("steel",),3),
 ("garage_warehouse_wall","_source",(),11),
 ("garage_real_lights","_variant",("single",),3),
 ("garage_real_lights","_variant",("twin",),3),
 ("garage_engine_hoist","_leveler_cached_mesh",(),13),
 ("garage_hoist_lod","preview_crane",(),30),
 ("garage_hoist_lod","preview_v8",(),28),
 ("garage_workstation","_mesh",(),8),
 ("garage_parking_lift","_hydraulic_components",(),4),
 ("garage_parking_lift","_detail_mesh",(),3),
 ("garage_photoprops","source_asset",("lg_tv_oled77g6wua",),3),
 ("garage_photoprops","source_asset",("lg_monitor_45gx950a",),4),
 ("garage_photoprops","source_asset",("lg_laptop_16z90tl",),3),
 ("garage_display_lod","display_source_asset",("tool_cart_clean_green","optimized"),6),
)

def _available():
    if os.name!="nt":return MIN_AVAILABLE+WARM_BUDGET
    class Memory(ctypes.Structure):
        _fields_=[("size",ctypes.c_uint32),("load",ctypes.c_uint32)]+[(n,ctypes.c_uint64) for n in ("total","avail","page_total","page_avail","v_total","v_avail","v_extended")]
    info=Memory();info.size=ctypes.sizeof(info)
    if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(info)):
        return info.avail
    return 0

def _background_priority():
    if os.name!="nt":return
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    kernel.GetCurrentThread.restype=ctypes.c_void_p
    kernel.SetThreadPriority.argtypes=[ctypes.c_void_p,ctypes.c_int]
    # Windows background mode lowers CPU, I/O and memory scheduling for
    # this worker only. Leave the Qt thread and the fit worker untouched.
    current=kernel.GetCurrentThread()
    if not kernel.SetThreadPriority(current,0x10000):
        kernel.SetThreadPriority(current,-1)

class _PreloadInterrupted(BaseException):pass

class Warmup:
    def __init__(self,tasks=TASKS,memory=_available,delay_scale=1.):
        self.cv=Condition()
        self.tasks=tasks;self.memory=memory;self.delay_scale=delay_scale
        self.thread=None;self.closed=False;self.foreground=0;self.until=0.
        self.completed=0;self.used=0;self.active=None;self.finished=False
        self.skipped=[];self.failures=[];self.promote_full=False

    def start(self):
        with self.cv:
            if self.thread is None and not self.closed:
                self.thread=Thread(target=self._run,name="sav-paint-idle-warmup",daemon=True)
                self.thread.start()

    def recently_active(self,seconds=1.15):
        with self.cv:
            self.until=max(self.until,monotonic()+seconds*self.delay_scale)
            self.cv.notify()

    def pause(self):
        with self.cv:self.foreground+=1

    def resume(self):
        with self.cv:
            self.foreground=max(0,self.foreground-1)
            self.until=max(self.until,monotonic()+.8*self.delay_scale)
            self.cv.notify()

    def stop(self):
        with self.cv:self.closed=True;self.cv.notify_all()

    def wait_running_slice(self,timeout=None):
        # Called by Paint's CPU loader after pause(), never by the Qt thread.
        with self.cv:
            if self.active==("prepare_startup",()):
                self.promote_full=True;self.cv.notify_all()
            self.cv.wait_for(lambda:self.active is None or self.closed,timeout)

    def summary(self):
        with self.cv:return self.completed,len(self.tasks),self.finished

    def _room_checkpoint(self,done,total,label):
        with self.cv:
            # Yield between authentic assembly stages. Never block a Paint
            # takeover behind a low-priority backdrop waiting on the UI.
            if done and done<total:
                self.until=max(self.until,monotonic()+.22*self.delay_scale)
            while not self.closed:
                if self.promote_full:return
                delay=self.until-monotonic()
                if not self.foreground and delay<=0:return
                self.cv.wait(None if self.foreground else delay)
            raise _PreloadInterrupted()

    def _run(self):
        try:
            try:_background_priority()
            except OSError:pass
            for module,name,args,estimate in self.tasks:
                full=(module,name)==("garage_full_cache","prepare_startup")
                room=full
                with self.cv:
                    while not self.closed:
                        delay=self.until-monotonic()
                        if not self.foreground and delay<=0:break
                        self.cv.wait(None if self.foreground else delay)
                    if self.closed:return
                    charge=estimate*MIB
                    if ((not room and self.used+charge>WARM_BUDGET) or
                          self.memory()<MIN_AVAILABLE+3*charge):
                        self.skipped.append((name,args));continue
                    self.active=(name,args)
                started=monotonic()
                try:
                    func=getattr(import_module(module),name)
                    if room:func(*args,progress=self._room_checkpoint)
                    else:func(*args)
                except Exception as exc:
                    with self.cv:self.failures.append((name,args,str(exc)))
                except _PreloadInterrupted:
                    with self.cv:self.skipped.append((name,args))
                else:
                    with self.cv:self.completed+=1;self.used+=0 if room else charge
                finally:
                    with self.cv:
                        self.active=None
                        # At most one asset per slice; about 33% duty cycle
                        # over time for ordinary warm items.
                        self.until=max(self.until,monotonic()+(1. if room else max(.3,2*(monotonic()-started)))*self.delay_scale)
                        self.cv.notify_all()
        finally:
            with self.cv:self.finished=True;self.active=None;self.cv.notify_all()
