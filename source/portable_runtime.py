"""One-file SAV Imports session isolation and allowlisted helper dispatch."""
from __future__ import annotations
import os
import sys
import tempfile
from pathlib import Path

_WORKER_MODULES=frozenset({'native_fit_export','overlay_package','build_installer','compile_glb','runner_install'})
_SESSION_ENV='SAV_IMPORTS_PORTABLE_SESSION'
_session=None
_session_dir=None

def frozen():
    return bool(getattr(sys,'frozen',False))

def resource_root():
    embedded=getattr(sys,'_MEIPASS',None)
    return Path(embedded).resolve() if embedded else Path(__file__).resolve().parent

def data_root():
    global _session,_session_dir
    if _session_dir is None:
        inherited=os.environ.get(_SESSION_ENV) if '--sav-worker' in sys.argv else None
        if inherited:
            p=Path(inherited).resolve(strict=True)
            if not p.is_dir() or p.is_symlink() or not p.name.startswith('SAV-Imports-Session-') or not (p/'.sav-session').is_file():
                raise RuntimeError('Invalid SAV Imports worker session')
            _session_dir=p
        else:
            _session=tempfile.TemporaryDirectory(prefix='SAV-Imports-Session-')
            _session_dir=Path(_session.name)
            (_session_dir/'.sav-session').write_text('SAV Imports portable session\n',encoding='utf-8')
            os.environ[_SESSION_ENV]=str(_session_dir)
        for name in ('state','temp','exports','builds','reviews','logs'):
            (_session_dir/name).mkdir(exist_ok=True)
    return _session_dir

def worker_args(name,*args):
    if name not in _WORKER_MODULES:
        raise ValueError(f'Unknown SAV Imports worker: {name!r}')
    data_root()
    cmd=[sys.executable]
    if not frozen():
        cmd+=['-B',str(resource_root()/'sav_portable.py')]
    return [*cmd,'--sav-worker',name,*(str(x) for x in args)]

def add_module_paths():
    r=resource_root(); v=r/'vendor'/'vehicle-forge'
    for d in reversed((r,r/'vendor',v,v/'compiler',v/'research',v/'studio')):
        if str(d) not in sys.path:sys.path.insert(0,str(d))
    return r


def cleanup_session():
    """Delete only the TemporaryDirectory owned by this app, never an inherited worker root."""
    global _session,_session_dir
    if _session is not None:
        _session.cleanup()
        _session=None
        _session_dir=None
