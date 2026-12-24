"""Isolated single-EXE entry point; no implicit game installs or provider probing."""
from __future__ import annotations
import multiprocessing,os,runpy,sys,tempfile
from pathlib import Path
from portable_runtime import _WORKER_MODULES,add_module_paths,cleanup_session,data_root,resource_root

def _regular_log(stream,fd,name):
    if stream is not None:return stream
    try:
        os.fstat(fd)
        return os.fdopen(os.dup(fd),'w',encoding='utf-8',errors='replace',buffering=1)
    except OSError:
        return (data_root()/'logs'/name).open('a',encoding='utf-8',errors='replace',buffering=1)

def main():
    multiprocessing.freeze_support()
    add_module_paths()
    session=data_root()
    prior_temp=tempfile.tempdir
    tempfile.tempdir=str(session/'temp')
    previous_out,previous_err=sys.stdout,sys.stderr
    try:
        # Windowed builds may have no inherited console streams.
        sys.stdout=_regular_log(previous_out,1,'stdout.log')
        sys.stderr=_regular_log(previous_err,2,'stderr.log')
        _dispatch()
    finally:
        opened=(sys.stdout,sys.stderr)
        sys.stdout,sys.stderr=previous_out,previous_err
        for current,previous in zip(opened,(previous_out,previous_err)):
            if current is not None and current is not previous:
                current.close()
        tempfile.tempdir=prior_temp
        cleanup_session()

def _dispatch():
    if len(sys.argv)>1 and sys.argv[1]=='--sav-worker':
        if len(sys.argv)<3 or sys.argv[2] not in _WORKER_MODULES:raise SystemExit('Unknown helper')
        operation=sys.argv[2]
        sys.argv=[str(resource_root()/(operation+'.py')),*sys.argv[3:]]
        runpy.run_module(operation,run_name='__main__',alter_sys=True)
        return
    if len(sys.argv)>1 and sys.argv[1]=='--portable-self-test':
        import studio
        from PySide6.QtCore import qVersion
        assert studio is not None and qVersion()
        return
    if len(sys.argv)==3 and sys.argv[1]=='--portable-donor-self-test':
        import portable_donor_cache as cache
        archive=Path(sys.argv[2]).absolute()
        cache.cache_path=lambda: data_root()/'external-cache-check'/cache.CACHE_NAME
        models,refs,n=cache.restore_prepared(archive)
        assert n==129 and len(list(models.glob('*.glb')))==129 and len(list(refs.glob('*.zft')))==3
        assert cache.cache_path().stat().st_size==cache.SIZE
        return
    # Keep Qt's own compiled GL shader cache off persistent AppData.
    # Set the application attribute before Studio can construct QApplication.
    from PySide6.QtCore import QCoreApplication, Qt
    QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_DisableShaderDiskCache, True)
    runpy.run_module('studio',run_name='__main__',alter_sys=True)

if __name__=='__main__':main()
