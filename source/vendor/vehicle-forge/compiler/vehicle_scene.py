"""Read static glTF scene instances into world-space triangle primitives."""
import math
from glb_geometry import rows

IDENTITY = ((1,0,0,0),(0,1,0,0),(0,0,1,0),(0,0,0,1))

def compose(a,b):
    return tuple(tuple(sum(x*y for x,y in zip(row,col)) for col in zip(*b)) for row in a)

def affine(node):
    if "matrix" in node:
        m=node["matrix"]
        if len(m)!=16 or any(k in node for k in ("rotation","scale","translation")):
            raise ValueError("invalid glTF matrix")
        result=tuple(tuple(m[4*c+r] for c in range(4)) for r in range(4))
        if result[3]!=(0,0,0,1): raise ValueError("expected affine matrix")
        return result
    x,y,z,w=node.get("rotation",(0,0,0,1))
    if not math.isclose(math.hypot(x,y,z,w),1,abs_tol=1e-5): raise ValueError("invalid quaternion")
    sx,sy,sz=node.get("scale",(1,1,1)); a,b,c=node.get("translation",(0,0,0))
    return (((1-2*(y*y+z*z))*sx,2*(x*y-z*w)*sy,2*(x*z+y*w)*sz,a),
            (2*(x*y+z*w)*sx,(1-2*(x*x+z*z))*sy,2*(y*z-x*w)*sz,b),
            (2*(x*z-y*w)*sx,2*(y*z+x*w)*sy,(1-2*(x*x+y*y))*sz,c),(0,0,0,1))

def point(m,p):
    return tuple(sum(a*b for a,b in zip(row,(*p,1))) for row in m[:3])

def cross(a,b):
    return tuple(a[(i+1)%3]*b[(i+2)%3]-a[(i+2)%3]*b[(i+1)%3] for i in range(3))

def collect(doc,data,config):
    transforms={}
    node_roles={}
    configured_roles=config.get("nodes",{})
    orientation=affine({"rotation":config.get("orientation",[0,0,0,1])})
    def visit(i,parent,inherited_role=None):
        if i in transforms: raise ValueError("ambiguous scene node")
        n=doc["nodes"][i]; matrix=compose(parent,affine(n)); transforms[i]=matrix
        node_roles[i]=configured_roles.get(n.get("name",""),inherited_role)
        for child in n.get("children",[]): visit(child,matrix,node_roles[i])
    for i in doc["scenes"][doc.get("scene",0)]["nodes"]: visit(i,orientation)
    corners={"fl":"lf","fr":"rf","rl":"lr","rr":"rr","lf":"lf","rf":"rf","lr":"lr"}
    wheelmap=config.get("wheels"); wheels={}; bodies=[]; excluded=set()
    def exclude(i):
        excluded.add(i)
        for child in doc["nodes"][i].get("children",[]): exclude(child)
    if wheelmap is not None:
        if set(wheelmap)!={"lf","rf","lr","rr"}: raise ValueError("four wheel mappings required")
        for corner,spec in wheelmap.items():
            if isinstance(spec,str): spec={"node":spec}
            i,=(i for i in transforms if doc["nodes"][i].get("name")==spec["node"])
            wheels[corner]=point(transforms[i],spec.get("point",(0,0,0)));exclude(i)
    for i,matrix in transforms.items():
        n=doc["nodes"][i]; name=n.get("name","").lower().replace("-","_")
        if wheelmap is None and name.startswith("wheel_") and name[6:] in corners:
            corner=corners[name[6:]]
            if corner in wheels: raise ValueError("duplicate wheel")
            wheels[corner]=point(matrix,(0,0,0));exclude(i)
    for i in transforms:
        if doc["nodes"][i].get("name") in config.get("exclude_nodes",[]):exclude(i)
    for i,matrix in transforms.items():
        n=doc["nodes"][i]
        if i in excluded or "mesh" not in n or n.get("name") in config.get("exclude_nodes",[]):continue
        if "skin" in n:raise ValueError("body must be static")
        cols=list(zip(*matrix[:3]))[:3]; co=[cross(cols[(j+1)%3],cols[(j+2)%3]) for j in range(3)]
        det=sum(x*y for x,y in zip(cols[0],co[0]))
        if abs(det)<1e-12:raise ValueError("singular body transform")
        for p in doc["meshes"][n["mesh"]]["primitives"]:
            if p.get("mode",4)!=4 or p.get("targets"):raise ValueError("expected static triangles")
            attrs=p["attributes"]
            pts=[point(matrix,v) for v in rows(doc,data,attrs["POSITION"],"VEC3",(5126,))]
            ns=[tuple(sum(v[j]*co[j][k] for j in range(3))/det for k in range(3)) for v in rows(doc,data,attrs["NORMAL"],"VEC3",(5126,))]
            uv=rows(doc,data,attrs["TEXCOORD_0"],"VEC2",(5126,)) if "TEXCOORD_0" in attrs else [(0.,0.)]*len(pts)
            ix=[v for v, in rows(doc,data,p["indices"],"SCALAR",(5121,5123,5125))] if "indices" in p else list(range(len(pts)))
            if len(ns)!=len(pts) or len(uv)!=len(pts) or len(ix)%3 or any(v>=len(pts) for v in ix):raise ValueError("invalid body primitive")
            if det<0:ix[1::3],ix[2::3]=ix[2::3],ix[1::3]
            material=doc["materials"][p["material"]] if "material" in p else {}
            roles=config.get("materials",{})
            material_name=material.get("name","")
            default="glass" if material.get("alphaMode")=="BLEND" and any(
                word in material_name.lower() for word in ("glass","window","windscreen")) else "body"
            role=roles.get(material_name,node_roles[i] or default)
            if role not in ("body","glass","lamp","interior"):
                raise ValueError(f"unsupported native material role: {role}")
            bodies.append((pts,ns,uv,ix,material,role))
    if len(wheels)!=4 or not bodies:raise ValueError("expected four wheel anchors and body geometry")
    return wheels,bodies
