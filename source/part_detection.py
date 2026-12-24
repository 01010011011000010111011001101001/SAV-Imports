"""Conservative semantic articulation detection; evidence is not a guarantee."""
import re
from collections import defaultdict

def tokens(name):
    return re.sub(r"[^a-z0-9]+","_",re.sub(r"([a-z0-9])([A-Z])",r"\1_\2",name).lower()).strip("_")

RULES=(
    ("door",r"(^|_)(door|gullwing|scissor_door)(_|$)"),
    ("bonnet",r"(^|_)(hood|bonnet|engine_cover)(_|$)"),
    ("hatch",r"(^|_)(boot|trunk|tailgate|hatch|decklid)(_|$)"),
    ("wheel",r"(^|_)(wheel|3_d_?wheel|tire|tyre|rim)(_|$)"),
    ("sun visor",r"(^|_)(sun_visor|sunvisor|visor)(_|$)"),
    ("mirror",r"(^|_)(mirror|wing_mirror)(_|$)"),
    ("wiper",r"(^|_)(wiper|windshield_wiper)(_|$)"),
    ("steering",r"(^|_)(steeringwheel|steering_wheel|yoke)(_|$)"),
    ("seat",r"(^|_)(seat|headrest|seatback|recline)(_|$)"),
    ("pedal",r"(^|_)(pedal|accelerator|clutch_pedal|brake_pedal)(_|$)"),
    ("window",r"(^|_)(window|sunroof|convertible_roof)(_|$)"),
    ("light bar",r"(^|_)(light_bar|brake_bar|rear_bar|lightbar)(_|$)"),
    ("lights",r"(^|_)(head_?lights?|tail_?lights?|brake_?lights?|lights?|lamps?)(_|$)"),
    ("aero panel",r"(^|_)(wing|spoiler|airbrake|flap|deployable|retractable)(_|$)"),
    ("moving mechanism",r"(^|_)(hinge|pivot|slider|slide|joint|actuator|lever|handle|latch)(_|$)")
)
def detect(name):
    n=tokens(name)
    for role,p in RULES:
        if re.search(p,n):return role
    return "body"

def mesh_candidate(name, ancestors=(), transform=None, native=False, has_geometry=True):
    role=detect(name); provenance="node/bone name"
    if role=="body":
        for parent in ancestors:
            candidate=detect(parent)
            if candidate!="body":
                role=candidate;provenance=f"named parent: {parent}";break
    markers=bool(re.search(r"(^|_)(attach|marker|helper|lookat|target|locator|anchor)(_|$)",tokens(name)))
    if not has_geometry: confidence="anchor only; no bound triangles"
    elif role=="body":confidence="unassigned/static; no motion evidence"
    elif markers:confidence="review helper; not automatically separated"
    elif role in ("light bar","lights"):confidence="fixed accessory candidate (not assumed articulated)"
    else:confidence="native rigid binding" if native else "named geometry candidate; verify hinge/axis"
    return {"name":name,"role":role,"evidence":provenance,"confidence":confidence,"has_geometry":has_geometry,"transform":transform}

def scene_candidates(doc):
    nodes=doc.get("nodes",[]);parents={}
    for i,node in enumerate(nodes):
        for j in node.get("children",[]):
            if j not in parents:parents[j]=i
    rows=[]
    for i,node in enumerate(nodes):
        name=node.get("name",f"node_{i}"); lineage=[];cursor=i;seen={i}
        while cursor in parents and parents[cursor] not in seen:
            cursor=parents[cursor];seen.add(cursor);lineage.append(nodes[cursor].get("name",f"node_{cursor}"))
        row=mesh_candidate(name,lineage,node.get("matrix",node.get("translation")),has_geometry="mesh" in node)
        row.update(index=i,parent=parents.get(i))
        if row["has_geometry"] or row["role"]!="body":rows.append(row)
    return rows

def native_candidates(bones, labels):
    bound=set(labels)
    return [mesh_candidate(b["name"],transform={"translation":b.get("translation"),"rotation":b.get("rotation"),"parent":b.get("parent")},native=True,has_geometry=b["name"] in bound) for b in bones]

