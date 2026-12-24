"""Private text-table candidate for 1.0.2.1. Not a mounted dictionary."""
import hashlib
import struct
import zlib
from late_vehicle_package import address,directory,system,u,hash32

def lookup(body,key):
    blocks=directory(body)
    kind,root=address(u("I",body,32),blocks,16)
    if kind!=0x99331089:raise ValueError("Not a text table")
    count,used,ref=struct.unpack_from("<IIQ",body,root)
    kind,start=address(ref,blocks,272*count)
    if kind!=0x101 or not count or count&(count-1):raise ValueError("Unsupported text buckets")
    group=start+272*((key>>7)&(count-1))
    for j in range(16):
        slot=group+16+j*16
        if body[group+j]!=key&127 or u("I",body,slot)!=key:continue
        kind,entry=address(u("Q",body,slot+8),blocks,16)
        if kind!=0xa8478889:raise ValueError("Non-literal text")
        kind,word=address(u("Q",body,entry+8),blocks,1)
        if kind!=16:raise ValueError("Invalid text pointer")
        return body[word:body.index(0,word)].decode("utf8")
    return None

def labels(model,identity):
    make=identity["manufacturer"].strip()
    label=identity["name"].strip()
    if make and label.casefold().startswith(make.casefold()+" "):label=label[len(make):].strip()
    year=identity.get("modelYear","")
    if year and not label.endswith("("+year+")"):label+=" ("+year+")"
    out={}
    for tag,value in (("make",make),("name",label)):
        key=hash32("vsdk_"+tag+"_"+model)
        if not key or key in out or key in (hash32("phoenix"),hash32("imponte")):
            raise ValueError("Conflicting localization key")
        if len(value.encode("utf8"))>255 or any(ord(c)<32 or ord(c)==127 or c=="~" for c in value):
            raise ValueError("Invalid vehicle text: use plain UTF-8 within 255 bytes without control codes or ~")
        out[key]=value
    return out

def candidate(archive,entries):
    with archive.with_name("data.rpf").open("rb") as f:
        f.seek(28499984)
        body=bytearray(zlib.decompress(f.read(82589)))
    if hashlib.sha256(body).hexdigest()!="152ca2718f360cd7eff3fc851cf6cdd91e6bd51adfe0b642782df2d6452d90e9":
        raise ValueError("Unsupported local text schema")
    blocks=directory(body)
    # Keep layout and native schema. Clear ALL original buckets, literals and strings.
    for index in (0,2,3):
        kind,size,ptr=blocks[index]
        start=system(ptr)
        body[start:start+size]=bytes(size)
    root=system(blocks[1][2])
    capacity=u("I",body,root)
    start=system(blocks[2][2])
    for i in range(capacity):body[start+272*i:start+272*i+16]=bytes([128])*16
    words=system(blocks[3][2])
    cursor=0
    for i,(key,value) in enumerate(sorted(entries.items())):
        blob=value.encode("utf8")+b"\0"
        if b"\0" in blob[:-1] or cursor+len(blob)>blocks[3][1] or 16*(i+1)>blocks[0][1]:
            raise ValueError("Invalid text or insufficient local table capacity")
        group=start+272*((key>>7)&(capacity-1))
        slot=body.index(128,group,group+16)-group
        body[group+slot]=key&127
        struct.pack_into("<IIQ",body,group+16+16*slot,key,0,1|((16*i)<<20))
        struct.pack_into("<Q",body,system(blocks[0][2])+16*i+8,4|(cursor<<20))
        body[words+cursor:words+cursor+len(blob)]=blob
        cursor+=len(blob)
    struct.pack_into("<I",body,root+4,len(entries))
    if any(lookup(body,k)!=v for k,v in entries.items()):raise ValueError("Text readback failed")
    return body
