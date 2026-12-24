"""One retained Paint renderer on the Fit widget's existing OpenGL context.

The editable view switches renderer/data bundles before Fit refresh. Paint's
buffer/texture state is not passed through View.set_source on an unchanged
return, so it stays resident without a hidden draw or second GL surface.
"""
from dataclasses import dataclass,field
from pathlib import Path

_PAINT_FIELDS=("source","doc","blob","report","parts","rows","garage_groups",
    "garage_center","garage_floor_y","garage_platform_y","garage_lift_count",
    "garage_annex","hidden","lines","gizmo","reference_points","focus",
    "paint_turntable_ids","paint_turntable_angle")
_EMPTY_GARAGE=("garage_center","garage_floor_y","garage_platform_y","garage_lift_count")

@dataclass
class Slots:
    active:bool=False
    fit_renderer:object=None
    paint_renderer:object=None
    paint_scene:dict=field(default_factory=dict)
    paint_watch:dict=field(default_factory=dict)
    paint_dirty:set=field(default_factory=set)
    paint_warnings:set=field(default_factory=set)

def _stamp(filename):
    try:
        st=Path(filename).stat()
        return st.st_mtime_ns,st.st_size
    except OSError:return None

def _in_context(view,action):
    from PySide6.QtGui import QOpenGLContext
    own=view.context()
    if own is None or not own.isValid():return None
    prior=QOpenGLContext.currentContext()
    old_surface=prior.surface() if prior is not None else None
    change=prior!=own
    if change:view.makeCurrent()
    try:
        if QOpenGLContext.currentContext()!=own:return None
        return action()
    finally:
        if change:
            view.doneCurrent()
            if prior is not None and old_surface is not None and prior.isValid():
                prior.makeCurrent(old_surface)

def _create(view):
    def construct():
        try:
            from garage_render import GaragePreview
            return GaragePreview()
        except Exception as exc:
            print("Resident Paint renderer fallback:",exc,flush=True)
            from preview_renderer import Preview
            return Preview()
    return _in_context(view,construct)

def _take_paint_scene(view,slots):
    slots.paint_scene={k:getattr(view,k) for k in _PAINT_FIELDS if hasattr(view,k)}
    slots.paint_watch={path:_stamp(path) for path in view.watcher.files()}
    slots.paint_dirty=set(view.dirty_images)
    slots.paint_warnings=set(view.warnings)

def _restore_paint_scene(view,slots):
    if not slots.paint_scene:return
    for field,value in slots.paint_scene.items():setattr(view,field,value)
    before=view.watcher.files()
    if before:view.watcher.removePaths(before)
    paths=[path for path in slots.paint_watch if _stamp(path) is not None]
    if paths:view.watcher.addPaths(paths)
    view.dirty_images=set(slots.paint_dirty)
    view.dirty_images.update(path for path,stamp in slots.paint_watch.items() if _stamp(path)!=stamp)
    view.warnings=set(slots.paint_warnings)

def switch_paint_view(view,active):
    """Swap on the GUI thread, before mode flags and refresh operations."""
    slots=getattr(view,"_paint_residency",None)
    if slots is None:slots=view._paint_residency=Slots()
    active=bool(active)
    if slots.active==active:return
    if active:
        slots.fit_renderer=view.renderer
        view.renderer=slots.paint_renderer
        if view.renderer is None:view.renderer=_create(view)
        _restore_paint_scene(view,slots)
    else:
        slots.paint_renderer=view.renderer
        _take_paint_scene(view,slots)
        view.renderer=slots.fit_renderer
        if view.renderer is None:view.renderer=_create(view)
        # Suppress all showroom pose/floor decisions before the original
        # technical Fit refresh can publish its own camera and render data.
        view.garage_groups={};view.garage_annex=False;view.hidden=set()
        for k in _EMPTY_GARAGE:
            if hasattr(view,k):delattr(view,k)
        view.garage_motion_state=None
        if hasattr(view,"_motion_timer"):view._motion_timer.stop()
        view.parts=[];view.rows=[]
    slots.active=active

def release_paint_view(view):
    """Destroy parked GL resources; the original widget cleans the live one."""
    slots=getattr(view,"_paint_residency",None)
    if slots is None:return
    retained=[]
    for r in (slots.fit_renderer,slots.paint_renderer):
        if r is not None and r is not view.renderer and all(r is not q for q in retained):
            retained.append(r)
    def dispose():
        for renderer in retained:renderer.destroy()
    if retained:
        try:_in_context(view,dispose)
        except Exception as exc:print("Resident Paint cleanup:",exc,flush=True)
    view._paint_residency=None
