"""Oriented source-space lamp candidates and rigid joint assignment."""
import re
import numpy as np
from vehicle_scene import affine, compose
from glb_geometry import rows


def array(doc, blob, key):
    kind = doc["accessors"][key]["type"]
    return np.asarray(rows(doc, blob, key, kind, (5126,) if kind=="VEC3" else (5121,5123,5125)))

ROLES = ("review", "ignore", "low", "high", "daytime", "tail", "brake",
         "reverse", "indicator", "fog")
HINTS = (
    ("indicator", r"indicator|turn(?:ing)? ?(?:light|signal)|blinker"),
    ("reverse", r"revers(?:e|ing)|back ?up"),
    ("brake", r"(?:brake|stop) ?(?:light|lamp)|(?:light|lamp) ?brake"),
    ("high", r"high ?beam|headlight hi\b"),
    ("daytime", r"\bdrl\b|daytime"),
    ("fog", r"fog ?(?:light|lamp)"),
    ("tail", r"tail ?(?:light|lamp)|rear ?(?:light|lamp)"),
    ("low", r"head ?(?:light|lamp)|low ?beam"),
)
EXCLUDE = re.compile(r"reflector|logo|interior|dashboard|display|ambient|trim|badge|neon|decor|license|caliper|rotor|brake disc|light ?bar")
GENERIC = re.compile(r"light|lamp|glow|\bled\b")


def islands(indices):
    """Vertex-connected triangles. Never split a continuous cross-car strip."""
    parent = {}

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for triangle in indices.reshape(-1, 3):
        a, b, c = triangle.tolist()
        for i in (a, b, c):
            parent.setdefault(i, i)
        for i in (b, c):
            x, y = root(a), root(i)
            if x != y:
                parent[max(x, y)] = min(x, y)
    groups = {}
    for i in parent:
        groups.setdefault(root(i), []).append(i)
    return groups


def detect(doc, blob, cfg, include=(), *, regions=None, front_emitters=None, led_regions=None, rear_regions=None, midline=None, vehicle_bounds=None):
    nodes = doc["nodes"]
    seen, pieces = set(), []
    emitters = []
    lower, upper = np.full(3, np.inf), np.full(3, -np.inf)

    def visit(i, parent, ancestor=""):
        if i in seen:
            raise ValueError("Repeated lighting scene node")
        seen.add(i)
        node = nodes[i]
        matrix = np.asarray(compose(parent, affine(node)))
        name = node.get("name", "")
        if "mesh" in node and i not in cfg.get("ground_planes", []):
            mesh = doc["meshes"][node["mesh"]]
            for j, prim in enumerate(mesh["primitives"]):
                v = array(doc, blob, prim["attributes"]["POSITION"])
                if not len(v):
                    continue
                pts = v @ matrix[:3, :3].T + matrix[:3, 3]
                if not np.isfinite(pts).all():
                    raise ValueError("Invalid source position")
                np.minimum(lower, pts.min(0), out=lower)
                np.maximum(upper, pts.max(0), out=upper)
                mat = doc["materials"][prim["material"]] if "material" in prim else {}
                label = " ".join((name, mesh.get("name", ""), mat.get("name", "")))
                text = re.sub("[^a-z0-9]+", " ", label.lower())
                if not GENERIC.search(text) and GENERIC.search(ancestor):
                    text += " " + ancestor
                roles = [r for r, pattern in HINTS if re.search(pattern, text)]
                emission = any(mat.get("emissiveFactor", ())) or "emissiveTexture" in mat
                if emission and front_emitters is not None:
                    emitters.append((prim["material"], pts.min(0), pts.max(0)))
                key = f"{i}:{j}"
                atlas = (led_regions is not None and "baseColorTexture" in mat.get("pbrMetallicRoughness", {})
                         and not EXCLUDE.search(text) and not re.sub(r"node vf [0-9]+", "", text).strip())
                rear_scan = (rear_regions is not None and "material" in prim and
                             not EXCLUDE.search(text.replace("light bar","lamp")) and
                             (emission or roles or GENERIC.search(text) or
                              "baseColorTexture" in mat.get("pbrMetallicRoughness",{}) or
                              mat.get("pbrMetallicRoughness",{}).get("baseColorFactor",[0])[0] > .1))
                if key not in include and not rear_scan and not atlas and (EXCLUDE.search(text) or not (
                        roles or GENERIC.search(text) or emission)):
                    continue
                ix = (array(doc, blob, prim["indices"]).reshape(-1)
                      if "indices" in prim else np.arange(len(v)))
                if not len(ix) or ix.size % 3 or ix.max() >= len(v) or prim.get("mode", 4) != 4:
                    raise ValueError(f"Invalid lamp triangles at {key}")
                for first, ids in islands(ix).items():
                    group = pts[ids]
                    if rear_scan:
                        rear_regions[f"{key}:{first}"] = (prim["material"],roles,group.min(0),group.max(0),list(ids),
                                                          bool(roles or GENERIC.search(text)))
                    if key not in include and not atlas and (EXCLUDE.search(text) or not (roles or GENERIC.search(text) or emission)):
                        continue
                    pieces.append((f"{key}:{first}", label.strip(), roles, emission,
                                   group.min(0), group.max(0), prim.get("material", -1), ids))
        for child in node.get("children", []):
            visit(child, matrix, name.lower() or ancestor)

    for i in doc["scenes"][doc.get("scene", 0)]["nodes"]:
        visit(i, affine({"rotation": cfg["orientation"]}))
    span = upper - lower
    if not np.isfinite(span).all() or min(span) <= 0:
        return {}
    if rear_regions is not None:
        for key in list(rear_regions):
            idx,roles,lo,hi,ids,hint=rear_regions.pop(key)
            x,y,z=((lo+hi)*.5-lower)/span
            w,h,d=(hi-lo)/span
            if ((z>.76 or ("brake" in roles and z>.62 and y>.65)) and .25<y<.97 and h<.26 and d<.24 and
                    not set(roles)-{"tail","brake"} and (hint or any(doc["materials"][idx].get("emissiveFactor",())) or
                    (w>.02 and w>h and h<.12 and d<.1))):
                rear_regions[key]=(idx,roles,ids,x,y,z,w,h,hint)
    if front_emitters is not None:
        # Use the same oriented vehicle space as joint detection. A strip
        # spanning both sides is valid. Never retint a shared rear/interior slot.
        for idx, lo, hi in emitters:
            center = ((lo + hi) / 2 - lower) / span
            front = center[2] < .25 and .16 < center[1] < .89 and (hi-lo)[2] < .35*span[2]
            front_emitters[idx] = front_emitters.get(idx, True) and bool(front)
    # Split by connected region before clustering LED pieces and UV seams
    # within the same primitive, side and end. Keep continuous strips intact.
    clusters = {}
    middle = (upper + lower) / 2
    if vehicle_bounds is not None:
        vehicle_bounds.extend((lower,upper))
    if midline is not None:
        midline.append(float(middle[0]))
    for key, label, roles, emission, lo, hi, material, ids in pieces:
        side = -1 if hi[0]<middle[0] else 1 if lo[0]>middle[0] else 0
        # Classify disconnected islands before clustering. A side repeater
        # on the same atlas can stretch the aggregate past the front fascia.
        if led_regions is not None and material >= 0:
            x,y,z = ((lo+hi)/2-lower)/span
            if (z < .25 and .16 < y < .89 and (hi-lo)[2] < .35*span[2]
                    and not set(roles)-{"low","high","daytime"}):
                led_regions[key] = (material, {-1:"left",0:"center",1:"right"}[side], list(ids))
        region = (key.rsplit(":",1)[0], side, (lo[2]+hi[2])/2 < middle[2])
        if region in clusters:
            old, a, b, *_, prev = clusters[region]
            prev.extend(ids)
            ids = prev
            key, lo, hi = min(key, old), np.minimum(lo,a), np.maximum(hi,b)
        clusters[region] = key, lo, hi, label, roles, emission, material, ids
    result = {}
    for key, lo, hi, label, roles, emission, material, ids in clusters.values():
        center = (lo + hi) / 2
        x, y, z = (center - lower) / span - .5
        front = z < 0
        side = "center" if lo[0] <= (upper[0]+lower[0])/2 <= hi[0] else "left" if x < 0 else "right"
        role = roles[0] if len(roles) == 1 else "review"
        plausible = (abs(z) > .25 and -.34 < y < .39 and
                     ((hi-lo)/span)[2] < .35 and
                     (role in ("fog", "indicator") or front == (role in ("low","high","daytime"))))
        if not plausible or role == "review":
            if not roles and not plausible and key.rsplit(":",1)[0] not in include and abs(z)<.25:
                continue
            role = "review"
        if regions is not None:
            regions[key] = ids
        result[key] = dict(label=label, role=role, side=side, position=center.tolist(),
                           yaw=0. if front else 180., material=material,
                           confidence="low" if role=="review" else "high" if emission else "medium")
    return result


def summary(lamps):
    from collections import Counter
    counts = Counter(l["role"] for l in lamps.values())
    detail = ", ".join(f"{r}: {n}" for r, n in sorted(counts.items())) or "no candidates"
    return f"Lamp candidates ({detail}). Check Vehicle > Lighting for missing or ambiguous groups."


def diagnostics(lamps):
    from collections import Counter
    counts = Counter(joint_name(lamp) for lamp in lamps.values())
    notes = []
    for side in ("l","r"):
        for stem in ("headlight","taillight","headlight_hi","brakelight","reversinglight","indicator"):
            for end in (("f","r") if stem=="indicator" else ("",)):
                name = stem+"_"+side+end
                if counts[name]==0:
                    notes.append(f"{name}: no candidate. Inspect source groups or include a mesh.")
                elif counts[name]>1:
                    notes.append(f"{name}: multiple candidates. Check covers and shared materials.")
    if any(l["role"] in ("fog","daytime") for l in lamps.values()):
        notes.append("No verified daytime or fog binding. Preview only.")
    return [summary(lamps), *notes, "Light projection and switching require native validation."]


def joint_name(lamp):
    """Match the named primary skeleton, never a fixed donor joint number."""
    suffix = {"left":"l", "right":"r"}.get(lamp["side"])
    prefix = {"low":"headlight", "high":"headlight_hi", "brake":"brakelight",
              "tail":"taillight", "reverse":"reversinglight", "indicator":"indicator"}.get(lamp["role"])
    if not suffix or not prefix:
        return None
    if prefix == "indicator":
        suffix += "f" if lamp["yaw"] == 0 else "r"
    return prefix+"_"+suffix


def prefer_source_channels(doc, lamps, regions, manual, overrides):
    """Rank competing GTA V emitters only. Leave manual or uncertain groups alone."""
    if doc.get("asset",{}).get("generator") != "Vehicle Forge":
        return lamps
    expected = {"low":(1,2), "tail":(3,4), "indicator":(5,6,7,8),
                "brake":(9,10), "reverse":(12,13)}
    groups = {}
    edited = {pair for pair,_,_,_ in manual.values()}
    for key, lamp in lamps.items():
        joint = joint_name(lamp)
        if joint and lamp["role"] in expected:
            groups.setdefault(joint,[]).append(key)
    selected = lamps.copy()
    for keys in groups.values():
        if len(keys)<2:
            continue
        scores = {}
        for key in keys:
            i,j,_ = map(int,key.split(":"))
            if (i,j) in edited:
                scores.clear()
                break
            prim = doc["meshes"][doc["nodes"][i]["mesh"]]["primitives"][j]
            info = prim.get("extras")
            channel = info.get("gta5LightChannel") if isinstance(info,dict) else None
            if doc["materials"][prim["material"]].get("name") in overrides:
                scores.clear()
                break
            lamp = lamps[key]
            if channel in expected[lamp["role"]]:
                mat = doc["materials"][lamp["material"]]
                scores[key] = ("emissiveTexture" in mat, len(regions[key]))
        if scores:
            best = max(scores.values())
            winners = [k for k in scores if scores[k]==best]
            if len(winners)==1:
                for key in keys:
                    if key!=winners[0] and lamps[key]["material"]>=0:
                        # Keep covers available for their separate glass joint.
                        if doc["materials"][lamps[key]["material"]].get("alphaMode")!="BLEND":
                            selected.pop(key)
    return selected


def bindings(lamps, rows, skeleton, regions, *, offline=False):
    """Match unique emitters and covers separately, preserving ambiguous geometry."""
    from collections import Counter, defaultdict
    joints = None if offline else Counter(b["name"] for b in skeleton)
    candidates = defaultdict(list)
    for key, lamp in lamps.items():
        name = joint_name(lamp)
        if not name or lamp["material"] < 0:
            continue
        surface = rows[lamp["material"]]["role"]
        if lamp.get("manual"):
            surface="light"
        if surface == "glass":
            name += "_glass"
        elif surface not in ("light","matte","gloss","accent") or re.search(
                "glass|cover|housing|case|lens|carbon|plastic",lamp["label"],re.I):
            continue
        if offline or joints[name] == 1:
            candidates[name].append((surface=="light",key))
    result = {}
    for name, options in candidates.items():
        best = max(priority for priority,_ in options)
        keys = [k for priority,k in options if priority==best]
        if len(keys) != 1:
            continue
        key = keys[0]
        node, primitive, _ = map(int,key.split(":"))
        target = result.setdefault((node,primitive),{})
        for vertex in regions[key]:
            if vertex in target:
                raise ValueError("Overlapping lamp regions")
            target[vertex] = name
    return result


def partition(indices, mapping, default):
    if not mapping:
        return {default:indices}
    groups = {}
    for i in range(0,len(indices),3):
        triangle = indices[i:i+3]
        names = {mapping.get(v,default) for v in triangle}
        if len(names)!=1:
            raise ValueError("Triangle crosses lamp joint boundaries")
        groups.setdefault(names.pop(),[]).extend(triangle)
    return groups


def check_lamp_sections(v, group, materials, joints, layout):
    import struct
    from vehicle_glass import is_glass
    active = set()
    for slot, bone in enumerate(joints):
        name, parent, _ = layout[bone]
        if not re.fullmatch(r"(?:(?:headlight(?:_hi)?|taillight|brakelight|reversinglight)_[lr]|indicator_[lr][fr])(?:_glass)?",name):
            continue
        cover = name.endswith("_glass")
        if cover and (parent >= len(layout) or layout[parent][0] != name[:-6]):
            raise ValueError(f"Invalid lamp cover parent for {name}")
        material, = struct.unpack_from("<H",v,materials+2*slot)
        if cover != is_glass(v,group,material):
            raise ValueError(f"Incorrect lamp cover shader for {name}")
        active.add(name)
    return active

def fit_emitters(doc, blob, cfg, lamps, regions):
    """Use projected triangle area, independent of vertex density and winding."""
    grouped = {}
    for key in lamps:
        grouped.setdefault(tuple(map(int,key.split(":")[:2])), []).append(key)

    def visit(i, parent):
        node = doc["nodes"][i]
        matrix = np.asarray(compose(parent, affine(node)))
        if "mesh" in node:
            for j, prim in enumerate(doc["meshes"][node["mesh"]]["primitives"]):
                keys = grouped.get((i,j))
                if not keys:
                    continue
                vertices = array(doc, blob, prim["attributes"]["POSITION"])
                points = vertices @ matrix[:3,:3].T + matrix[:3,3]
                ix = array(doc,blob,prim["indices"]) if "indices" in prim else np.arange(len(points))
                faces = ix.reshape(-1,3)
                owner = np.full(len(points), -1)
                for k, key in enumerate(keys):
                    owner[regions[key]] = k
                tags = owner[faces]
                valid = (tags[:,0]>=0) & (tags==tags[:,:1]).all(axis=1)
                triangles = points[faces[valid]]
                normals = np.cross(triangles[:,1]-triangles[:,0],triangles[:,2]-triangles[:,0])
                normals *= np.sign(normals[:,2,None])
                centers = triangles.mean(axis=1)
                groups = tags[valid,0]
                weights = np.bincount(groups,weights=normals[:,2],minlength=len(keys))
                def sums(values):
                    return np.column_stack([np.bincount(groups,weights=v,minlength=len(keys))
                                            for v in values.T])
                totals = sums(centers * normals[:,2,None])
                directions = sums(normals)
                for k,key in enumerate(keys):
                    lamp = lamps[key]
                    if not joint_name(lamp) and lamp["role"] not in ("daytime","fog","brake","tail"):
                        continue
                    if not weights[k]:
                        continue
                    lamp["position"] = (totals[k]/weights[k]).tolist()
                    rear = lamp["role"] in ("tail","brake","reverse") or lamp["yaw"]==180.
                    x,y,z = directions[k] * (1 if rear else -1)
                    lamp["aim"] = float(np.degrees(np.arctan2(x,-z)))
                    lamp["pitch"] = float(np.degrees(np.arctan2(y,np.hypot(x,z))))
        for child in node.get("children",()):
            visit(child,matrix)

    for i in doc["scenes"][doc.get("scene",0)]["nodes"]:
        visit(i,affine({"rotation":cfg["orientation"]}))
