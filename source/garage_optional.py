"""Recoverable showroom artwork, never a blocker for editing or vehicle export."""
from copy import deepcopy
ASSET_ERRORS=(OSError,ValueError,KeyError,IndexError,TypeError,RuntimeError,MemoryError,OverflowError)
def optional_append(fn,doc,blob,parts,*args,**kwargs):
    before=deepcopy(doc);n=len(parts);m=len(parts.source)
    try:return fn(doc,blob,parts,*args,**kwargs)
    except ASSET_ERRORS as exc:
        doc.clear();doc.update(before)
        del parts[n:];del parts.source[m:]
        print("Showroom artwork skipped:",fn.__name__,str(exc),flush=True)
        return blob,{}
