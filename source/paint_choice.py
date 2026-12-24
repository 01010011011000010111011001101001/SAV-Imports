"""Source-safe independent body/secondary/interior painted-trim materials.

Automatic detection is intentionally conservative: explicit paint/trim names
or metadata are required, on opaque non-emissive independently usable slots.
Ambiguous generic material names/colours are not evidence of paint.

Records preserve the existing flat primary colour/materials/solid/finish
keys so old saved reviews and export consumers remain compatible, plus an
independent optional secondary and interior-trim layers. No source mesh or image bytes are edited.
"""
from collections.abc import Mapping
import re
from paint_gradient import MATERIAL_KEY, PREVIEW_MAPS_KEY, PREVIEW_STOPS_KEY, normalize as normalize_gradient

FINISHES=("Original","Matte","Gloss")
_INTERIOR_CONTEXT={"int","interior","interiors","cabin","cockpit"}
_PAINT_TERMS={"paint","painted","carpaint","bodypaint","colorable","colourable","recolorable","recolourable"}
_EXTERIOR_CONTEXT={"ext","exterior"}
_PROTECTED_GROUPS={"wheel","wheels","tire","tyre","tires","tyres","rim","rims","brake","brakes","rotor","caliper","calliper","glass","windscreen","windshield","headlight","taillight","exhaust","grille","grill","wiper","wipers","engine"}


def _words(label):
    label=str(label or "")
    label=re.sub(r"([A-Z]+)([A-Z][a-z])",r"\1 \2",label)
    label=re.sub(r"([a-z0-9])([A-Z])",r"\1 \2",label)
    return tuple(re.findall(r"[a-z]+|\d+",label.lower()))

# These are explicit non-body materials even if the artist wrote "paint"
# somewhere in their name. INT is a widely used source interior prefix.
_DENY={"int","interior","interiors","seat","seats","dash","dashboard",
       "upholstery","leather","skin","carpet","fabric","cloth","textile","belt","steering",
       "airbag","airbags","instrument","instruments","dial","dials","gauge","gauges","lcd","screen","display","stitch","stitches",
       "glass","glasses","window","windows","windscreen","windshield",
       "tire","tyre","tires","tyres","wheel","wheels","rim","rims","rubber",
       "grille","grill","badge","badges","decal","decals","logo","logos",
       "livery","sticker","stickers","light","lights","lamp","lamps",
       "headlight","headlights","taillight","taillights","emissive",
       "carbon","chrome","chromed","metal","steel","aluminium","aluminum",
       "caliper","calliper","rotor","brake","disc","exhaust","engine",
       "mechanics","mirror","unpainted","raw","bare","uncoated"}
_DENY_PREFIX=("interior","dashboard","seat","glass","window","headlight",
              "taillight","wheel","tyre","tire","carbon","rubber","decal",
              "badge","grille","grill","caliper","calliper")

def _forbidden(words,interior=False):
    allowed_context=_INTERIOR_CONTEXT if interior else set()
    return any(w not in allowed_context and
               (w in _DENY or any(w.startswith(prefix) for prefix in _DENY_PREFIX))
               for w in words)

def _joined(words):
    return "".join(words)

def _layer_hint(material):
    words=_words(material.get("name",""));w=set(words);joined=_joined(words)
    p=material.get("pbrMetallicRoughness",{})
    ext=material.get("extensions",{})
    # No alpha masks/transmission/emitted light: decals, glass, LEDs.
    if material.get("alphaMode","OPAQUE")!="OPAQUE":return None
    if (p.get("baseColorFactor",[1,1,1,1])[3]<.999 or
        ext.get("KHR_materials_transmission",{}).get("transmissionFactor",0)>0 or
        ext.get("KHR_materials_transmission",{}).get("transmissionTexture") or
        any(material.get("emissiveFactor",[0,0,0])) or material.get("emissiveTexture")):
        return None
    # Recognize declared paint semantics only, not an arbitrary "secondary"
    # or an RGB swatch. Extras are data labels, with the same safety vetoes.
    extras=material.get("extras",{})
    metadata_layer=None
    if isinstance(extras,Mapping):
        for key in ("paintLayer","paint_layer","automotivePaintLayer"):
            if isinstance(extras.get(key),str):
                value=" ".join(_words(extras[key]))
                if value in ("primary","primary body","body"):metadata_layer="primary"
                elif value in ("secondary","secondary trim","painted trim","secondary paint","secondary colour","secondary color","secondary body"):metadata_layer="secondary"
                elif value in ("interior","interior trim","interior paint","painted interior trim","cabin trim","cockpit trim"):metadata_layer="interior"
    interior_context=bool(w&_INTERIOR_CONTEXT)
    painted_trim=(bool(w&{"trim","accent"}) and bool(w&_PAINT_TERMS)
                  or any(token in joined for token in ("paintedtrim","trimpaint","painttrim","paintedaccent","accentpaint")))
    # A material literally named interior/cabin/cockpit trim or accent is
    # distinct from generic "Interior_09" or a bare "Trim001".
    explicit_cabin_trim=interior_context and bool(w&{"trim","accent"})
    if metadata_layer=="interior" or painted_trim and interior_context or explicit_cabin_trim:
        # Explicitly paintable interior trim only; never generic interior,
        # leather/upholstery, instrument clusters, dashboard or airbag.
        if _forbidden(words,interior=True) or w&_EXTERIOR_CONTEXT:return None
        return "interior"
    if _forbidden(words) or interior_context:return None
    secondary=(
        bool(w&{"secondary","trim","accent","twotone"}) and bool(w&_PAINT_TERMS)
        or any(token in joined for token in ("secondarypaint","paintsecondary",
            "secondarycarpaint","carpaintsecondary","paintedtrim","trimpaint",
            "painttrim","accentpaint","paintaccent","paintedaccent",
            "twotonesecondarypaint","two tone secondary paint".replace(" ","")))
    )
    secondary_colour=bool(w&{"secondary"} and w&{"colour","color"} and w&{"exterior","ext","body","bodywork","trim","accent"})
    if metadata_layer=="secondary" or secondary or secondary_colour:
        return "secondary"
    # A bare 'trim' is never paint, even if it carries a vivid colour.
    if w&{"trim","accent","secondary"}:return None
    # Explicitly named bodywork with scalar clearcoat is a body-paint layer,
    # even when a livery is baked into its original colour texture.
    named_body=bool(w&{"body","bodywork","bodyshell"}) and ext.get("KHR_materials_clearcoat",{}).get("clearcoatFactor",0)>.1
    if metadata_layer=="primary" or named_body or bool(w&{"paint","carpaint","bodypaint"}) or any(
            token in joined for token in ("carpaint","bodypaint","paintbody","primarypaint","paintprimary")):
        return "primary"
    return None

def detect_layers(doc):
    """Return disjoint IDs for confident body and secondary painted trim.

    A material shared by explicitly non-body named meshes or nodes is unsafe
    to recolour as an independent automatic layer. Generic geometry names do
    not positively classify material, and aren't treated as negative evidence.
    """
    materials=doc.get("materials",[])
    use=[[] for _ in materials]
    mesh_labels={}
    nodes=doc.get("nodes",[])
    parents=[[] for _ in nodes]
    for i,node in enumerate(nodes):
        for j in node.get("children",()):
            if type(j) is int and 0<=j<len(nodes):parents[j].append(i)
    def protected_ancestors(i):
        # GLBs sometimes label each leaf only with its material name and put
        # the real part identity on a parent. Use clear group names as a veto,
        # not positive evidence; generic chassis, panels and doors are valid.
        seen={i}; todo=list(parents[i]); result=[]
        while todo:
            j=todo.pop()
            if j in seen:continue
            seen.add(j);todo.extend(parents[j])
            name=nodes[j].get("name","")
            words=set(_words(name))
            if words&(_PROTECTED_GROUPS|_INTERIOR_CONTEXT|_EXTERIOR_CONTEXT):
                result.append(name)
        return result
    for i,node in enumerate(nodes):
        if type(node.get("mesh")) is int:
            mesh_labels.setdefault(node["mesh"],[]).extend([node.get("name",""),*protected_ancestors(i)])
    has_primitives=False
    for mid,mesh in enumerate(doc.get("meshes",[])):
        for prim in mesh.get("primitives",[]):
            has_primitives=True
            slot=prim.get("material",-1)
            if type(slot) is int and 0<=slot<len(use):
                use[slot].extend([mesh.get("name",""),*mesh_labels.get(mid,[])])
    layers={"primary":[],"secondary":[],"interior":[]}
    for i,m in enumerate(materials):
        label=_layer_hint(m)
        if not label:continue
        if has_primitives and not use[i]:continue
        for name in use[i]:
            words=set(_words(name))
            if _forbidden(words,interior=label=="interior") or words&_PROTECTED_GROUPS:break
            if words&(_EXTERIOR_CONTEXT if label=="interior" else _INTERIOR_CONTEXT):break
        else:
            layers[label].append(i)
    return layers

def candidates(doc):
    """Legacy primary paint selection API."""
    return detect_layers(doc)["primary"]

def linear(c):
    return c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4

def _default(ids=()):
    return {"colour":None,"materials":list(ids),"solid":False,"finish":"Original","gradient":None}

def default_record(doc):
    detected=detect_layers(doc)
    return {**_default(detected["primary"]),"secondary":_default(detected["secondary"]),"interior":_default(detected["interior"])}

def _normalize_layer(layer,default=None,material_count=None):
    if not isinstance(layer,Mapping):raise ValueError("Invalid paint layer.")
    default=_default() if default is None else default
    colour=layer.get("colour",default["colour"])
    if colour is not None:
        if not isinstance(colour,str) or not re.fullmatch("#?[0-9a-fA-F]{6}",colour):
            raise ValueError("Invalid paint color.")
        colour="#"+colour.lstrip("#").lower()
    ids=layer.get("materials",default["materials"])
    if not isinstance(ids,(tuple,list,set)):raise ValueError("Invalid paint materials.")
    if any(type(i) is not int or i<0 or (material_count is not None and i>=material_count) for i in ids):
        raise ValueError("Invalid paint material index.")
    finish=layer.get("finish",default["finish"])
    if finish not in FINISHES:raise ValueError("Invalid paint finish.")
    solid=layer.get("solid",default["solid"])
    if type(solid) is not bool:raise ValueError("Invalid solid paint choice.")
    gradient=normalize_gradient(layer.get("gradient"))
    if gradient and colour is not None:raise ValueError("Choose either solid colour or a gradient on each paint layer.")
    return {"colour":colour,"materials":sorted(set(ids)),"solid":solid,"finish":finish,"gradient":gradient}

def normalize_record(record,doc=None):
    """Read old flat paint records and optional secondary/interior trim data.

    Legacy saves never implicitly recolour new slots. Secondary/interior layers
    use detected IDs (when the document is available) but start Original.
    If old primary was assigned manually, its IDs take precedence over new
    auto detection. Explicit new overlapping assignment is an error.
    """
    defaults=default_record(doc) if doc is not None else {**_default(),"secondary":_default(),"interior":_default()}
    count=len(doc.get("materials",[])) if doc is not None else None
    if record is None:return defaults
    if not isinstance(record,Mapping):raise ValueError("Invalid paint record.")
    primary=_normalize_layer(record,defaults,count)
    explicit={"primary":primary}
    for name in ("secondary","interior"):
        if name in record:explicit[name]=_normalize_layer(record[name],defaults[name],count)
    if explicit.get("interior",{}).get("gradient"):raise ValueError("Gradient paint is available on exterior paint layers only.")
    owned=set()
    for name,layer in explicit.items():
        ids=set(layer["materials"])
        if ids&owned:raise ValueError("A material cannot belong to two paint layers.")
        owned.update(ids)
    for name in ("secondary","interior"):
        if name not in explicit:
            explicit[name]=_default(i for i in defaults[name]["materials"] if i not in owned)
            owned.update(explicit[name]["materials"])
    return {**primary,"secondary":explicit["secondary"],"interior":explicit["interior"]}

def texture_state_key(record):
    """Cache key for texture-affecting changes, not mere colour or gloss value."""
    p=normalize_record(record)
    def key(layer):
        active=bool(layer["colour"]) or layer["finish"]!="Original"
        return (tuple(layer["materials"]),bool(layer["gradient"] or (layer["solid"] and active)),
                layer["finish"]!="Original")
    return (key(p),key(p["secondary"]),key(p["interior"]))

def apply(doc,record,*,preview=False):
    """Apply each independent layer in place to a preview/export document.

    Validates all layers and their disjoint IDs before changing any material.
    Legacy explicit solid selection and finish replacement retain the original
    UI behavior. Colour alone multiplies the original diffuse; UVs, geometry,
    source image bytes, normals and untouched material slots remain unchanged.
    Matte/Gloss explicitly replace only the selected layer's MR texture binding
    (not the original image resource) to produce consistent uniform finish.
    """
    record=normalize_record(record,doc)
    for layer in (record,record["secondary"],record["interior"]):
        colour=layer["colour"];finish=layer["finish"];gradient=layer["gradient"]
        if not colour and not gradient and finish=="Original":continue
        rgb=None if colour is None else [linear(int(colour[i:i+2],16)/255) for i in (1,3,5)]
        for i in layer["materials"]:
            mat=doc["materials"][i]
            p=mat.setdefault("pbrMetallicRoughness",{})
            if rgb is not None:p["baseColorFactor"]=rgb+[p.get("baseColorFactor",[1,1,1,1])[3]]
            if gradient:
                extras=mat.get("extras");extras=dict(extras) if isinstance(extras,Mapping) else {}
                extras[PREVIEW_STOPS_KEY if preview else MATERIAL_KEY]=gradient;mat["extras"]=extras
                p["baseColorFactor"]=[1.,1.,1.,p.get("baseColorFactor",[1,1,1,1])[3]]
            suppress_albedo=bool((gradient or layer["solid"]) and p.get("baseColorTexture"))
            suppress_mr=bool(finish!="Original" and p.get("metallicRoughnessTexture"))
            if finish in ("Matte","Gloss"):
                p["roughnessFactor"]=.90 if finish=="Matte" else .075
            if preview:
                # Retain every source UV and resource binding so even a preview
                # opened directly in Gradient can switch to Original instantly.
                if suppress_albedo or suppress_mr:
                    extras=mat.get("extras")
                    extras=dict(extras) if isinstance(extras,Mapping) else {}
                    extras[PREVIEW_MAPS_KEY]=(suppress_albedo,suppress_mr)
                    mat["extras"]=extras
            else:
                if suppress_albedo:p.pop("baseColorTexture",None)
                if suppress_mr:p.pop("metallicRoughnessTexture",None)

def geometric_body_candidates(doc,parts,bounds,wheels,steering):
    """Conservative fallback for unnamed, distinct opaque solid body materials.
    Never guess at textures/liveries or a material shared with wheels/steering.
    Require a dominant coloured surface with full body extent and exterior coverage.
    """
    import numpy as np
    lo,hi=np.asarray(bounds);span=np.maximum(hi-lo,1e-8)
    found=detect_layers(doc);occupied=set(sum(found.values(),[]))
    if found["primary"]:return found
    evidence={}
    for (_,slot,verts,_,indices),wheel,steer in zip(parts,wheels,steering):
        if slot<0 or slot>=len(doc["materials"]) or slot in occupied or not len(indices):continue
        m=doc["materials"][slot];p=m.get("pbrMetallicRoughness",{})
        name=m.get("name","")
        if _forbidden(_words(name)) or m.get("alphaMode","OPAQUE")!="OPAQUE" or any(m.get("emissiveFactor",[0,0,0])) or m.get("emissiveTexture") or m.get("extensions",{}).get("KHR_materials_transmission"):continue
        if p.get("baseColorTexture") or p.get("metallicRoughnessTexture"):continue
        rgb=p.get("baseColorFactor",[1,1,1,1])
        # An unnamed grey/chrome/black/white slot is ambiguous; manual pick instead.
        if len(rgb)!=4 or rgb[3]<.999 or max(rgb[:3])-min(rgb[:3])<.16 or max(rgb[:3])<.22:continue
        if np.any(wheel>=0) or np.any(steer):
            evidence[slot]=None;continue
        if slot in evidence and evidence[slot] is None:continue
        t=np.asarray(verts)[indices].reshape(-1,3,3)
        centers=(t.mean(1)-lo)/span
        a=np.linalg.norm(np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]),axis=1)*.5
        outer=(centers[:,0]<.16)|(centers[:,0]>.84)|(centers[:,2]<.12)|(centers[:,2]>.88)|(centers[:,1]>.78)
        b0=t.min((0,1));b1=t.max((0,1))
        if slot in evidence:
            old=evidence[slot];b0=np.minimum(b0,old[0]);b1=np.maximum(b1,old[1]);area=float(a.sum())+old[2];outside=float(a[outer].sum())+old[3]
        else:area=float(a.sum());outside=float(a[outer].sum())
        evidence[slot]=(b0,b1,area,outside)
    viable=[]
    for slot,row in evidence.items():
        if row is None:continue
        a,b,total,outer=row;extent=(b-a)/span
        if extent[0]>.80 and extent[1]>.55 and extent[2]>.88 and total>span[0]*span[2]*.55 and outer/max(total,1e-8)>.73:
            viable.append((total,slot))
    viable.sort(reverse=True)
    if viable and (len(viable)==1 or viable[0][0]>1.6*viable[1][0]):found["primary"]=[viable[0][1]]
    return found

RIM_FINISHES=("Original","Matte","Satin","Gloss")

def rim_material_candidate(material):
    """Conservative appearance-only selection, applied only on wheel-owned faces."""
    name=str(material.get("name",""))
    if re.search(r"tyre|tire|rubber|sidewall|tread|thread|rotor|disc|caliper|brake|hub|glass|light|body|interior|seat",name,re.I):return False
    p=material.get("pbrMetallicRoughness",{})
    if material.get("alphaMode","OPAQUE")!="OPAQUE" or any(material.get("emissiveFactor",())) or material.get("emissiveTexture"):return False
    return bool(re.search(r"rim|alloy|spoke|wheel|chrome|metal",name,re.I) or p.get("metallicFactor",0)>=.75)

def rim_finish_material(material,finish):
    from copy import deepcopy
    m=deepcopy(material)
    if finish not in RIM_FINISHES or finish=="Original":return m
    m["name"]="SAV rim "+finish.lower()+" "+m.get("name","metal")
    p=m.setdefault("pbrMetallicRoughness",{})
    p.pop("metallicRoughnessTexture",None)
    p["roughnessFactor"]={"Matte":.82,"Satin":.45,"Gloss":.14}[finish]
    p["metallicFactor"]=.82
    ext=m.get("extensions",{})
    ext.pop("KHR_materials_clearcoat",None);ext.pop("KHR_materials_specular",None)
    if not ext:m.pop("extensions",None)
    return m


def rubber_material_candidate(material):
    """Only explicit opaque tyre material; callers also verify wheel ownership."""
    w=set(_words(material.get("name","")))
    if not w&{"tyre","tyres","tire","tires","rubber","sidewall","tread"}:return False
    if w&{"rim","spoke","rotor","disc","caliper","calliper","brake","hub","glass","light","lettering","decal","sticker","grille","body","trim","seal"}:return False
    p=material.get("pbrMetallicRoughness",{})
    ext=material.get("extensions",{})
    return (material.get("alphaMode","OPAQUE")=="OPAQUE"
            and p.get("baseColorFactor",[1,1,1,1])[3]>=.999
            and not any(material.get("emissiveFactor",())) and not material.get("emissiveTexture")
            and not ext.get("KHR_materials_transmission") and not ext.get("KHR_materials_unlit"))

RUBBER_ROUGHNESS=.88

def rubber_finish_material(material,*,rename=True,custom=False):
    """Satin, dielectric rubber; retain albedo, normals, UV and original RGB."""
    from copy import deepcopy
    m=deepcopy(material)
    if not custom and not rubber_material_candidate(m):return m
    if rename:m["name"]="SAV satin rubber "+m.get("name","tyre")
    p=m.setdefault("pbrMetallicRoughness",{})
    p.pop("metallicRoughnessTexture",None)
    p["roughnessFactor"]=RUBBER_ROUGHNESS
    p["metallicFactor"]=0.
    ext=m.get("extensions",{})
    for key in ("KHR_materials_clearcoat","KHR_materials_specular","KHR_materials_iridescence","KHR_materials_sheen"):
        ext.pop(key,None)
    if not ext:m.pop("extensions",None)
    return m

def sidewall_tint_material(material,rgba):
    m=rubber_finish_material(material,rename=False,custom=True)
    m["name"]="SAV custom sidewall "+m.get("name","rubber")
    p=m.setdefault("pbrMetallicRoughness",{})
    # A deliberate solid sidewall color must remain visible over black rubber.
    # Keep UVs and normal/detail maps, but do not multiply its RGB by black albedo.
    p.pop("baseColorTexture",None)
    p["baseColorFactor"]=list(rgba)
    return m

def fitted_rubber_material(materials,index):
    material=materials[index]
    name=material.get("name","")
    prefix="SAV custom sidewall "
    if name.startswith(prefix):
        original=next((m for m in materials if m.get("name")==name[len(prefix):] and rubber_material_candidate(m)),None)
        rgba=material.get("pbrMetallicRoughness",{}).get("baseColorFactor",[1.,1.,1.,1.])
        if original is not None:return sidewall_tint_material(original,rgba)
    return rubber_finish_material(material,rename=False,custom=name.startswith(prefix))

def fitted_rubber_slots(doc):
    """For a fitted GLB snapshot, only slots exclusively under named wheel nodes."""
    nodes=doc.get("nodes",[])
    uses={}
    for n in nodes:
        i=n.get("mesh")
        if type(i) is int and 0<=i<len(doc.get("meshes",[])):
            is_wheel=n.get("name","").casefold() in {"wheel_lf","wheel_rf","wheel_lr","wheel_rr"}
            for p in doc["meshes"][i].get("primitives",()):
                if type(p.get("material")) is int:
                    uses.setdefault(p["material"],[]).append(is_wheel)
    return [i for i,uses_wheel in sorted(uses.items())
            if 0<=i<len(doc.get("materials",[])) and all(uses_wheel)
            and (rubber_material_candidate(doc["materials"][i])
                 or doc["materials"][i].get("name","").startswith("SAV custom sidewall "))]


def independently_named_rubber(doc):
    """Brake/body sharing is evidence of a mixed atlas, even named Tyre.

    Leave its metallic/roughness texture untouched unless a later verified
    geometry split gives real rubber its own material slot.
    """
    protected=set()
    for i,mesh in enumerate(doc.get("meshes",())):
        names=[mesh.get("name","")]
        names.extend(n.get("name","") for n in doc.get("nodes",()) if n.get("mesh")==i)
        words={w for name in names for w in _words(name)}
        if words & {"body","chassis","brake","brakes","interior","seat","caliper","calliper","rotor","bumper","exhaust","engine","badge","glass"}:
            protected.update(p.get("material",-1) for p in mesh.get("primitives",()))
    return frozenset(i for i,m in enumerate(doc.get("materials",())) if i not in protected and rubber_material_candidate(m))

def native_black_gloss_fallback(doc):
    """A lightness floor only for proven, textureless, literal-zero glossy body paint.

    Do not override intentionally matte black, linework, shared protection
    materials, or any texture/material family. Return replacement material
    data for native compilation, leaving the authored document unchanged.
    """
    from copy import deepcopy
    repaired={}
    for i in detect_layers(doc)["primary"]:
        source=doc["materials"][i]
        p=source.get("pbrMetallicRoughness",{})
        ext=source.get("extensions",{})
        c=p.get("baseColorFactor")
        if not (c and list(c)==[0,0,0,1] and p.get("roughnessFactor",1.)<=.25):
            continue
        if any(k.endswith("Texture") for k in (*source.keys(),*p.keys())) or ext:
            continue
        material=deepcopy(source)
        # sRGB 24/255 remains black in shadow but no longer bakes a zero
        # diffuse texture in the native material. The authored gloss stays.
        material["pbrMetallicRoughness"]["baseColorFactor"]=[linear(24/255)]*3+[1.]
        repaired[i]=material
    return repaired


def mixed_tyre_atlas_slots(doc):
    """A named textured rubber slot with non-wheel uses needs a topology test."""
    pure=independently_named_rubber(doc)
    return {i for i,m in enumerate(doc.get("materials",()))
            if i not in pure and rubber_material_candidate(m)
            and m.get("pbrMetallicRoughness",{}).get("baseColorTexture")}

def wheel_rubber_masks(doc,parts,owners,islands=None):
    """Match four isolated closed-looking outer tyre rings, or leave mixed atlases unchanged.

    Returns a source-face mask per primitive. A material-level name is never
    enough to label wheel hardware or a rotor as rubber when a slot is shared.
    """
    import numpy as np
    pure=independently_named_rubber(doc)
    mixed=mixed_tyre_atlas_slots(doc)
    by_part=[np.asarray(owner)>=0 if p[1] in pure else np.zeros_like(owner,dtype=bool)
             for p,owner in zip(parts,owners)]
    if not islands or not mixed:return by_part
    owner=np.concatenate(owners)
    all_mats=np.concatenate([np.full(len(o),part[1],dtype=np.int32) for part,o in zip(parts,owners)])
    if not np.any((owner>=0)&np.isin(all_mats,list(mixed))):return by_part
    candidate=[[] for _ in range(4)]
    for item in islands:
        ids=np.asarray(item["faces"],dtype=np.int64)
        if not len(ids) or ids.min()<0 or ids.max()>=len(owner):continue
        corner=int(owner[ids[0]])
        if corner in range(4) and np.all(owner[ids]==corner):candidate[corner].append((item,ids))
    exact=[]
    for corner,group in enumerate(candidate):
        if not group:return by_part
        part_mats=all_mats[owner==corner]
        slots=set(part_mats.tolist())
        if len(slots)!=1 or not slots<=mixed:return by_part
        volume=lambda item:max(item["extent"][1:])*min(item["extent"][1:])
        group.sort(key=lambda entry:volume(entry[0]),reverse=True)
        outer,ids=group[0]
        width,y,z=outer["extent"];width,y,z=abs(width),abs(y),abs(z)
        dia=max(y,z)
        if not (len(group)>=3 and dia>1e-8 and min(y,z)>=.93*dia and .15*dia<width<.60*dia
                and 96<len(ids) and .22<len(ids)/len(part_mats)<.90):
            return by_part
        inner=[x for x,part in group[1:] if min(x["extent"][1:])>=.32*dia and len(part)>=32]
        if not inner or any(max(x["extent"][1:])>.88*dia for x in inner):return by_part
        center=np.asarray(outer["center"])
        if not any(np.linalg.norm(np.asarray(x["center"])[1:]-center[1:])<.12*dia for x in inner):return by_part
        exact.append((ids,dia,outer["triangles"]))
    if max(e[1] for e in exact)>1.35*min(e[1] for e in exact):return by_part
    # Bounds alone could select a filled decorative disk: require a genuine
    # empty centre in the selected welded ring and complete angular coverage.
    faces=np.concatenate([v[np.asarray(ix).reshape(-1,3)] for _,_,v,_,ix in parts])
    measured=[]
    for ids,dia,_ in exact:
        wall=faces[ids]
        lo=wall.min((0,1));hi=wall.max((0,1));middle=(lo+hi)*.5
        radial=wall[:,:,1:]-middle[1:]
        magnitude=np.linalg.norm(radial,axis=2)
        radius=np.quantile(magnitude,.99)
        az=np.arctan2(radial[:,0,0],radial[:,0,1])
        dirs=np.unique(((az+np.pi)/(2*np.pi)*24).astype(int)%24)
        if radius<=0 or np.quantile(magnitude,.01)<.50*radius or len(dirs)<23:return by_part
        measured.append(ids)
    full=np.concatenate(by_part)
    for ids in measured:full[ids]=True
    return np.split(full,np.cumsum([len(a) for a in by_part])[:-1])
