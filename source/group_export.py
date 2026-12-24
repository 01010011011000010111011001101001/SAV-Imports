"""Prepare a reviewed GLB without discarding faces, UVs or source materials."""
from pathlib import Path
from copy import deepcopy
import json,struct,sys,re
import numpy as np
ROOT=Path(__file__).resolve().parent
from portable_native import forge_root
FORGE=forge_root()
sys.path.insert(0,str(FORGE/"compiler"))
from glb_geometry import read_geometry_source
from geometry_candidates import geometry_islands,smart_groups,accessor

def append_indices(doc,blob,indices):
    blob.extend(b"\0"*((-len(blob))%4));start=len(blob)
    payload=np.asarray(indices,dtype="<u4").reshape(-1).tobytes();blob.extend(payload)
    views=doc.setdefault("bufferViews",[]);accessors=doc.setdefault("accessors",[])
    views.append({"buffer":0,"byteOffset":start,"byteLength":len(payload),"target":34963})
    accessors.append({"bufferView":len(views)-1,"componentType":5125,"count":len(indices),"type":"SCALAR","min":[int(np.min(indices))],"max":[int(np.max(indices))]})
    return len(accessors)-1

def write_glb(path,doc,blob):
    doc["buffers"][0]["byteLength"]=len(blob)
    j=json.dumps(doc,separators=(",",":"),ensure_ascii=False).encode("utf-8");j+=b" "*((-len(j))%4)
    b=bytes(blob)+b"\0"*((-len(blob))%4)
    path.write_bytes(struct.pack("<4sII",b"glTF",2,28+len(j)+len(b))+struct.pack("<I4s",len(j),b"JSON")+j+struct.pack("<I4s",len(b),b"BIN\0")+b)

def prepare(source,out,decisions,door_count="Auto"):
    doc,raw=read_geometry_source(source);original=deepcopy(doc);blob=bytearray(raw)
    if len(doc.get("buffers",[]))!=1 or any("uri" in i for i in doc.get("images",[]) if not str(i.get("uri","")).startswith("data:")):
        raise ValueError("Use a self-contained GLB with embedded images before native conversion.")
    islands=geometry_islands(original,raw);groups=smart_groups(original,islands,door_count)
    owner=np.full(sum(x["triangles"] for x in islands),-1,dtype="i4")
    for i,g in enumerate(groups):
        if g["role"]=="wheel" or decisions.get(g["name"]) is True:
            owner[g["faces"]]=i
    materials=doc["materials"];group_for_material={};names={};total=0
    def mat_for(group,slot):
        if group<0:return slot
        key=(group,slot)
        if key in names:return names[key]
        m=deepcopy(materials[slot]);m["name"]=f"SAV:{groups[group]['name']} / "+m.get("name",f"material {slot}")
        n=len(materials);materials.append(m);names[key]=n;group_for_material[str(n)]=groups[group]["name"];return n
    def walk(i):
        nonlocal total
        n=doc["nodes"][i];orig=original["nodes"][i]
        if "mesh" in n:
            origmesh=original["meshes"][orig["mesh"]];prims=[]
            for p in origmesh["primitives"]:
                if p.get("mode",4)!=4:raise ValueError("unsupported non-triangle source")
                ix=(accessor(original,raw,p["indices"]).reshape(-1) if "indices" in p else np.arange(original["accessors"][p["attributes"]["POSITION"]]["count"])).reshape(-1,3)
                labels=owner[total:total+len(ix)];total+=len(ix)
                for group in np.unique(labels):
                    selected=ix[labels==group].reshape(-1);q=deepcopy(p)
                    q["indices"]=append_indices(doc,blob,selected);q["material"]=mat_for(int(group),p.get("material",0));prims.append(q)
            new=deepcopy(origmesh);new["primitives"]=prims;n["mesh"]=len(doc["meshes"]);doc["meshes"].append(new)
        for c in orig.get("children",[]):walk(c)
    for i in original["scenes"][original.get("scene",0)]["nodes"]:walk(i)
    if total!=len(owner):raise ValueError("face ownership mismatch")
    # Merge sibling wheel primitives under one wheel node when their source transforms
    # are identical. No geometry is transformed or dropped.
    for corner in ("lf","rf","lr","rr"):
        idx=[i for i,n in enumerate(doc["nodes"]) if re.match(rf"wheel[_ -]?{corner}(?:[_ -]|$)",n.get("name","").lower()) and "mesh" in n]
        if len(idx)<2:continue
        parents=[i for i,n in enumerate(doc["nodes"]) if all(k in n.get("children",[]) for k in idx)]
        if len(parents)!=1:raise ValueError(f"wheel {corner} has multiple parents; manual grouping required")
        baseline={k:doc["nodes"][idx[0]].get(k) for k in ("matrix","translation","rotation","scale")}
        if any({k:doc["nodes"][j].get(k) for k in baseline}!=baseline for j in idx):raise ValueError("wheel components use differing transforms")
        first=doc["nodes"][idx[0]]
        first["name"]="wheel_"+corner
        mesh={"name":first["name"],"primitives":[primitive for j in idx for primitive in doc["meshes"][doc["nodes"][j]["mesh"]]["primitives"]]}
        first["mesh"]=len(doc["meshes"]);doc["meshes"].append(mesh)
        parent=doc["nodes"][parents[0]];parent["children"]=[j for j in parent["children"] if j not in idx[1:]]
        for j in idx[1:]:doc["nodes"][j]={"name":"unused_merged_node_"+str(j)}
    out.mkdir(parents=True,exist_ok=False);target=out/"reviewed.glb";write_glb(target,doc,blob)
    manifest={"source":str(source),"triangles":total,"door_count":door_count,"review":decisions,"group_materials":group_for_material,"groups":[{k:v for k,v in g.items() if k!="faces"} for g in groups]}
    (out/"assembly-review.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
    print("Reviewed source",target,"triangles",total,"tagged material groups",len(set(group_for_material.values())))
    return target,manifest

if __name__=="__main__":
    src=Path(sys.argv[1]);out=Path(sys.argv[2]);d,b=read_geometry_source(src);groups=smart_groups(d,geometry_islands(d,b))
    prepare(src,out,{g["name"]:True for g in groups if g["role"]!="fixed/unreviewed"})

