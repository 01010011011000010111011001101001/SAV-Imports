"""Shared loose am_electronics archetype registration; no original archive modifications."""
import sys,struct,math,hashlib
from pathlib import Path
from portable_native import meta_tool_root,archetype_data
meta_tool_root()
from map_types import Meta,_archetypes,_find,_rename,resource,BASE
from rhash import mm3_64
def aligned(n,unit=16):return (n+unit-1)//unit*unit
def rec(m,p):
    size=m.structs[m.blocks[(p&4095)-1][0]][0];at=m.where(p);return bytes(m.s[at:at+size])
def header(original):return struct.unpack_from("<4I",original)
def pack(m,vs,ps):
    m.s.extend(bytes(aligned(len(m.s),65536)-len(m.s)));return resource(bytes(m.s),vs,ps)
def stock(root=None):
    data,vs,ps,original=archetype_data(root=root)
    m=Meta(data);_,refs=_archetypes(m)
    if len(refs)!=295 or _find(m,refs,"prop_am_camera_action_01a") is None:
        raise ValueError("Expected the original build 1.0.2.1 am_electronics catalogue, not an already modified copy.")
    return original if original is not None else resource(data,vs,ps)
def merge(original,addon,names):
    _,_,vs,ps=header(original);m=Meta(original[16:]);a,refs=_archetypes(m)
    new=Meta(addon[16:]);_,newrefs=_archetypes(new)
    if len(newrefs)!=len(names):raise ValueError("Unexpected new archetype count.")
    template="sav_v59_fixed_body_and_engine_bay_1";ptr=_find(m,refs,template)
    if ptr is None:template="prop_am_camera_action_01a";ptr=_find(m,refs,template)
    if ptr is None:raise ValueError("No proven static prop template in mounted catalogue.")
    previous={p:rec(m,p) for p in refs};block=ptr&4095;typ,length,at=m.blocks[block-1]
    listblock=m.u64(a)&4095;lt,ll,la=m.blocks[listblock-1]
    if block==listblock:raise ValueError("Unexpected shared meta blocks.")
    itemsize=m.structs[typ][0];assert length%itemsize==0
    base_item=rec(m,ptr);old_block=bytes(m.s[at:at+length])
    existing=[name for name in names if _find(m,refs,name) is not None]
    if existing:raise ValueError("Already registered overlay asset: "+existing[0])
    pos=aligned(len(m.s));m.s.extend(bytes(pos-len(m.s)));m.s.extend(old_block+base_item*len(names))
    nt=length+itemsize*len(names);table=m.u64(0x38)-BASE
    struct.pack_into("<IIQ",m.s,table+(block-1)*16,typ,nt,BASE+pos);m.blocks[block-1]=(typ,nt,pos)
    added=[block|((length+i*itemsize)<<20) for i in range(len(names))]
    for name,p in zip(names,added):
        r=_find(new,newrefs,name);assert r is not None
        d=m.where(p);ss=new.where(r);_rename(m,d,template,name)
        for field,fmt in (("bbMin","<3f"),("bbMax","<3f"),("bsCentre","<3f"),("bsRadius","<f")):
            vals=struct.unpack_from(fmt,new.s,ss+new.field("CBaseArchetypeDef",field))
            struct.pack_into(fmt,m.s,d+m.field("CBaseArchetypeDef",field),*vals)
    # Rebuild only the pointer-list block and keep every existing reference.
    old_list=bytes(m.s[la:la+ll]);loc=aligned(len(m.s));m.s.extend(bytes(loc-len(m.s)));m.s.extend(old_list)
    off=aligned(len(old_list));m.s.extend(bytes(off-len(old_list)))
    rr=refs+added;m.s.extend(struct.pack("<"+"Q"*len(rr),*rr))
    struct.pack_into("<IIQ",m.s,table+(listblock-1)*16,lt,len(m.s)-loc,BASE+loc)
    struct.pack_into("<QHH",m.s,a,listblock|(off<<20),len(rr),len(rr))
    result=pack(m,vs,ps);verify=Meta(result[16:]);_,vr=_archetypes(verify)
    assert vr[:len(refs)]==refs and len(vr)==len(rr)
    assert all(rec(verify,p)==previous[p] for p in refs)
    assert all(_find(verify,vr,name) is not None for name in names)
    for name in names:
        p=_find(verify,vr,name);at=verify.where(p)
        assert verify.u64(at+8)==mm3_64(name) and verify.u64(at+32)==mm3_64(name)
    return result,len(refs),len(vr)
def remove(original,names):
    _,_,vs,ps=header(original);m=Meta(original[16:]);a,refs=_archetypes(m)
    gone={_find(m,refs,name) for name in names}
    if None in gone:raise ValueError("Shared catalogue entry missing; preserving catalogue.")
    keep=[p for p in refs if p not in gone];snapshot={p:rec(m,p) for p in keep}
    loc=m.where(m.u64(a))
    struct.pack_into("<"+"Q"*len(keep),m.s,loc,*keep)
    struct.pack_into("<HH",m.s,a+8,len(keep),len(keep))
    result=pack(m,vs,ps);v=Meta(result[16:]);_,rr=_archetypes(v)
    assert rr==keep and all(rec(v,p)==snapshot[p] for p in keep)
    return result
