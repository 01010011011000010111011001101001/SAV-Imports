"""Classify glTF inputs in linear space. Native part numbers belong to a donor profile."""
import math
import re

ROLES = {"glass", "light", "accent", "rubber", "carbon", "interior", "metal",
         "paint", "clearcoat", "metallic_paint", "gloss", "matte", "chrome"}


def unit(x):
    if not isinstance(x, (float, int)) or not 0 <= x <= 1:
        raise ValueError("invalid glTF unit factor")
    return x


def classify(m, meshes=(), override=None):
    p = m.get("pbrMetallicRoughness", {})
    ext = m.get("extensions", {})
    rgb = list(map(unit, p.get("baseColorFactor", [1]*4)))
    if len(rgb) != 4:
        raise ValueError("expected RGBA")
    metallic = unit(p.get("metallicFactor", 1))
    rough = unit(p.get("roughnessFactor", 1))
    coat = unit(ext.get("KHR_materials_clearcoat", {}).get("clearcoatFactor", 0))
    transmission = unit(ext.get("KHR_materials_transmission", {}).get("transmissionFactor", 0))
    spec = unit(ext.get("KHR_materials_specular", {}).get("specularFactor", 1))
    strength = ext.get("KHR_materials_emissive_strength", {}).get("emissiveStrength", 1)
    if not math.isfinite(strength) or strength < 0:
        raise ValueError("invalid emission strength")
    emission = [unit(x)*strength for x in m.get("emissiveFactor", [0]*3)]
    if len(emission) != 3:
        raise ValueError("expected emissive RGB")
    names = [m.get("name", ""), *meshes]
    words = set(re.findall("[a-z]+", " ".join(names).lower()))
    textures = {k:v.get("texCoord", 0) for src in (m,p,*ext.values()) if isinstance(src,dict)
                for k,v in src.items() if k.endswith("Texture") and isinstance(v,dict)}
    notes = []
    alpha = m.get("alphaMode","OPAQUE")
    if alpha == "BLEND" or transmission:
        role = "glass"
    elif any(emission):
        role = "light"
        if not words & {"light","lights","headlight","taillight","lamp","led"}:
            notes.append("explicit emission without a lamp hint; check decorative intent")
    elif coat:
        role = "clearcoat"
    elif words & {"rubber","tire","tyre"} and metallic < .5:
        role = "rubber"
    elif "carbon" in words and metallic < .9:
        role = "carbon"
    elif words & {"seat","interior","dashboard"} and rough > .35:
        role = "interior"
    elif rough < .65 and (words & {"paint","carpaint","body","bodywork"} or
                          (.1 < metallic < .5 and .2 < rough < .5 and max(rgb[:3]) > 0)):
        role = "metallic_paint" if metallic > .1 else "paint"
    elif metallic >= .75:
        role = "chrome" if rough < .2 else "metal"
    elif max(rgb[:3])-min(rgb[:3]) > .2:
        role = "accent"
    else:
        role = "gloss" if rough < .4 else "matte"
    if override is not None:
        if override not in ROLES or (override=="light" and not any(emission)):
            raise ValueError("invalid automotive override")
        role = override
        notes.append("explicit role override")
    if any(emission) and role != "light":
        notes.append("emission omitted for "+role)
    if alpha == "MASK" or m.get("doubleSided"):
        notes.append("cutout/culling uses native template")
    for key in textures:
        if key not in ("baseColorTexture","metallicRoughnessTexture","emissiveTexture"):
            notes.append(key+" not bound by reference material profile")
    for key in ext:
        if key != "KHR_materials_emissive_strength":
            notes.append(key+" has no exact native scalar mapping")
    return dict(name=names[0], meshes=list(meshes), role=role, linear=rgb, metallic=metallic,
                roughness=rough, specular=spec, coat=coat, emission=emission, textures=textures,
                shader={"glass":"fa9cc069","light":"5a693bbe"}.get(role,"412da645"), notes=notes)


def plan(doc, overrides=None):
    overrides = overrides or {}
    materials = doc.get("materials", [])
    used = [[] for _ in materials]
    for i, mesh in enumerate(doc.get("meshes", [])):
        for prim in mesh["primitives"]:
            if "material" in prim:
                used[prim["material"]].append(str(i)+" "+mesh.get("name",""))
    names = [m.get("name","") for m in materials]
    if any(not k or names.count(k)!=1 for k in overrides):
        raise ValueError("unresolved or ambiguous material override")
    return [classify(m, used[i], overrides.get(names[i])) for i,m in enumerate(materials)]


def graphite_profile(rows):
    """Select only measured paint matches. Other colours retain the imported diffuse."""
    from native_materials import srgb
    slots=[i for i,r in enumerate(rows) if r["role"] in ("paint","metallic_paint","clearcoat")
           and not r["textures"] and max(abs(srgb(c)-38) for c in r["linear"][:3])<=3]
    if not slots:
        return None
    return dict(profile="graphite_1_0_2_1",material_count=len(rows),
                material_indices=slots,linear_rgb=rows[slots[0]]["linear"][:3])


def relative_parts(rows):
    # Profile 1.0.2.1. Stable across all 17 reference palettes.
    parts = {}
    for i,r in enumerate(rows):
        if r["textures"] or max(r["linear"][:3]) != 0:
            continue
        if r["role"] in ("gloss","carbon") and r["roughness"] <= .12 and r["specular"] > 0:
            parts[i] = 65
    return parts
