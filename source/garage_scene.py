"""Paint-only 3D workshop. Procedural textured surfaces and modeled equipment."""
import io,math
from collections import defaultdict
from functools import lru_cache
import numpy as np
from PIL import Image,ImageFilter
from math import sin,cos,pi

# Palette: sRGB colors, roughness, metallic, emissive intensity.
MATS={
 "concrete":((.24,.26,.28),.72,.05,0),
 "wall":((.22,.25,.28),.86,.02,0),
 "wall_worn":((.22,.25,.28),.86,.02,0),
 "wall_pitted":((.22,.25,.28),.86,.02,0),
 "wall_scuffed":((.22,.25,.28),.86,.02,0),
 "warehouse_wall":((.66,.67,.67),.68,.11,0),
 "steel":((.24,.27,.30),.62,.12,0),
 "blacksteel":((.065,.079,.09),.69,.10,0),
 "silver":((.55,.60,.63),.52,.82,0),
 "rubber":((.028,.032,.036),.89,.0,0),
 "red":((.45,.055,.062),.42,.42,0),
 "yellow":((.76,.42,.045),.48,.45,0),
 "white":((.88,.94,1.),.16,.1,2.7),
 "monitor":((.035,.13,.20),.35,.25,.28),
 "screenline":((.18,.68,.91),.5,.0,1.1),
 "platform":((.065,.075,.088),.54,.24,0),
 "grate":((.06,.074,.08),.64,.6,0),
 "plastic":((.095,.125,.14),.62,.1,0),
 "wood":((.23,.17,.11),.86,0,0),
 "blue":((.045,.21,.34),.42,.45,0),
 "marking":((.57,.43,.12),.65,.0,0),
}
WALL_IDS={"front":210000,"back":220000,"left":230000,"right":240000,"ceiling":250000,"floor":260000}
@lru_cache(maxsize=4)
def texture(kind):
    rng=np.random.default_rng(428)
    n=768
    a=rng.normal(0,1,(n,n));large=np.array(Image.fromarray(np.uint8(np.clip(rng.normal(128,24,(48,48)),0,255))).resize((n,n),Image.Resampling.BICUBIC).filter(ImageFilter.GaussianBlur(5)),dtype=float)
    mid=np.array(Image.fromarray(np.uint8(np.clip(rng.normal(128,17,(192,192)),0,255))).resize((n,n),Image.Resampling.BILINEAR),dtype=float)
    if kind=="concrete":
        gray=120+(large-128)*.67+(mid-128)*.32+a*6
        # Small specks, dark weathered fissures, and mottled aggregate.
        yy,xx=np.mgrid[:n,:n];gray-=8*np.exp(-((xx-230)**2+(yy-510)**2)/(85**2))
        rgb=np.stack([gray*.95,gray,gray*1.02],-1)
    elif kind=="wall":
        gray=139+(large-128)*.40+(mid-128)*.25+a*4;rgb=np.stack([gray*.96,gray,gray*1.03],-1)
    else:
        streak=np.array(Image.fromarray(np.uint8(np.clip(rng.normal(145,19,(n,18)),0,255))).resize((n,n),Image.Resampling.BILINEAR),dtype=float)
        gray=145+(streak-145)*.7+a*3;rgb=np.stack([gray*.94,gray*.98,gray*1.025],-1)
    out=io.BytesIO();Image.fromarray(np.uint8(np.clip(rgb,0,255)),"RGB").save(out,format="PNG");return out.getvalue()

class Workshop:
    def __init__(self):self.batches=defaultdict(lambda:[[],[],[],[]]);self.group="floor";self.transform=lambda p:np.asarray(p,dtype=float)
    def quad(self,mat,a,b,c,d,uv=None):
        pts=np.array([self.transform(x) for x in (a,b,c,d)],dtype=float);normal=np.cross(pts[1]-pts[0],pts[2]-pts[0])
        length=np.linalg.norm(normal)
        first=length>=1e-8
        second_normal=np.cross(pts[2]-pts[0],pts[3]-pts[0]);second=np.linalg.norm(second_normal)>=1e-8
        if not first and not second:return
        if not first:normal=second_normal;length=np.linalg.norm(normal)
        normal/=length
        p,n,i,t=self.batches[(self.group,mat)];k=len(p);p.extend(pts.tolist());n.extend([normal.tolist()]*4)
        if first:i.extend([k,k+1,k+2])
        if second:i.extend([k,k+2,k+3])
        t.extend(uv or [(0,0),(1,0),(1,1),(0,1)])
    def box(self,mat,c,size,tile=False):
        x,y,z=c;w,h,d=np.array(size)*.5
        a,b,c,d1=(x-w,y-h,z-d),(x+w,y-h,z-d),(x+w,y+h,z-d),(x-w,y+h,z-d)
        e,f,g,h1=(x-w,y-h,z+d),(x+w,y-h,z+d),(x+w,y+h,z+d),(x-w,y+h,z+d)
        for face in ((a,d1,c,b),(e,f,g,h1),(a,e,h1,d1),(b,c,g,f),(d1,h1,g,c),(a,b,f,e)):
            if tile:
                u=np.linalg.norm(np.asarray(face[1])-face[0])*1.7;v=np.linalg.norm(np.asarray(face[3])-face[0])*1.7
                uv=[(0,0),(u,0),(u,v),(0,v)]
            else:uv=None
            self.quad(mat,*face,uv=uv)
    def ring(self,mat,x,z,y,inner,outer,segments=96):
        for i in range(segments):
            a=2*pi*i/segments;b=2*pi*(i+1)/segments
            def p(r,t):return (x+r*cos(t),y,z+r*sin(t))
            pts=[p(inner,a),p(inner,b),p(outer,b),p(outer,a)]
            uv=[((q[0]-x)/(2*outer)+.5,(q[2]-z)/(2*outer)+.5) for q in pts] if mat=="platform" else [(i/segments,0),((i+1)/segments,0),((i+1)/segments,1),(i/segments,1)]
            self.quad(mat,*pts,uv)
    def cylinder(self,mat,x,z,y,r,h,segments=18,cap=True):
        for i in range(segments):
            a=2*pi*i/segments;b=2*pi*(i+1)/segments
            p=(x+r*cos(a),z+r*sin(a));q=(x+r*cos(b),z+r*sin(b))
            self.quad(mat,(p[0],y,p[1]),(p[0],y+h,p[1]),(q[0],y+h,q[1]),(q[0],y,q[1]))
        if cap:self.ring(mat,x,z,y+h,0,r,segments)
    def bolt(self,x,z,y,r=.016):self.cylinder("silver",x,z,y,r,.015,6)
    def tyre(self,x,z,y,r=.22,h=.13):
        self.cylinder("rubber",x,z,y,r,h,32,False)
        self.ring("rubber",x,z,y+h,r*.55,r,32)
        self.cylinder("rubber",x,z,y,r*.55,h,32,False)
        for i in range(32):
            t=2*pi*i/32;self.box("blacksteel",(x+(r-.005)*cos(t),y+h*.48,z+(r-.005)*sin(t)),(.016,.045,.016))
    def wall(self,side,x0,z0,floor,half_x,half_z):
        self.group=side
        if side=="back":self.transform=lambda p:np.asarray((x0+p[0],floor+p[1],z0+half_z-p[2]))
        elif side=="front":self.transform=lambda p:np.asarray((x0-p[0],floor+p[1],z0-half_z+p[2]))
        elif side=="left":self.transform=lambda p:np.asarray((x0-half_x+p[2],floor+p[1],z0+p[0]))
        else:self.transform=lambda p:np.asarray((x0+half_x-p[2],floor+p[1],z0-p[0]))
        span=half_x if side in ("back","front") else half_z
        self.box("wall",(0,1.35,-.08),(span*2,2.70,.14),True)
        self.box("blacksteel",(0,.06,.025),(span*2,.12,.08))
        # Precast slab seams, panel studs, steel I beams and upper air duct.
        for u in np.arange(-span,span+.01,.9):
            self.box("steel",(u,1.34,.04),(.045,2.64,.08))
            for y in (.15,.85,1.6,2.4):
                self.box("silver",(u,y,.091),(.034,.03,.015))
        for y in (.75,1.52,2.28):self.box("blacksteel",(0,y,.004),(2*span,.013,.02))
        self.box("steel",(0,2.57,.17),(2*span,.13,.35))
        self.box("blacksteel",(0,2.36,.085),(2*span,.04,.13))
        # Wall strip lighting fixtures, with hardware and diffusers.
        for u in (-span*.58,span*.58):
            self.box("blacksteel",(u,2.05,.145),(1.35,.105,.17))
            self.box("white",(u,2.025,.238),(1.22,.048,.018))
            for dx in (-.61,.61):self.box("silver",(u+dx,2.05,.22),(.035,.045,.016))
        # A roller shutter on the front wall, with track, ribs, fasteners and control.
        if side=="front":
            self.box("blacksteel",(0,1.12,.08),(2.95,2.24,.13))
            for y in np.arange(.10,2.22,.074):
                self.box("steel",(0,y,.16),(2.76,.058,.045))
                self.box("blacksteel",(0,y-.033,.19),(2.76,.008,.012))
            for u in (-1.47,1.47):self.box("silver",(u,1.12,.20),(.07,2.24,.10))
            self.box("yellow",(1.68,1.0,.15),(.13,.24,.10))
            for y in (.94,1.04):self.box("blacksteel",(1.68,y,.21),(.05,.04,.018))
            return
        # Work benches, cabinets, drawers and detailed pegboard.
        u=-span*.52
        self.box("blacksteel",(u,.42,.54),(1.55,.73,.67))
        self.box("wood",(u,.82,.54),(1.66,.065,.75))
        for dx in (-.72,.72):
            for zz in (.22,.85):self.box("steel",(u+dx,.4,zz),(.06,.79,.06))
        for row in range(7):
            self.box("red",(u+.30,.13+row*.095,.905),(.68,.082,.08))
            self.box("silver",(u+.30,.13+row*.095,.962),(.47,.018,.04))
        # Tools on a visible dark peg board, perforations and individual tool silhouettes.
        self.box("blacksteel",(u,1.28,.13),(1.66,.72,.045))
        for xx in np.arange(u-.77,u+.8,.10):
            for yy in np.arange(.96,1.60,.10):self.box("steel",(xx,yy,.158),(.014,.014,.006))
        for i in range(9):
            xx=u-.70+i*.16;yy=1.20+(i%2)*.12
            self.box("silver",(xx,yy,.186),(.025,.30,.025))
            self.box("silver",(xx,yy+.16,.186),(.072,.042,.034))
            self.box("blacksteel",(xx,yy-.16,.186),(.064,.05,.038))
        self.box("blue",(u-.4,.91,.45),(.34,.13,.30))
        self.box("silver",(u-.4,.99,.45),(.22,.025,.065))
        self.box("yellow",(u+.5,.9,.4),(.19,.14,.20))
        # Socket fasteners, rubber wheels and vise on bench.
        for i in range(9):self.cylinder("silver",u-.64+i*.052,.76,.855,.017+(i%3)*.003,.045,8)
        for dx in (-.64,.64):self.bolt(u+dx,.23,.855)
        # Shelving: welded frames, bolts, stored tyres, trays and stacked boxes.
        r=span*.53
        for x in (r-.70,r+.70):
            for z in (.24,.83):self.box("steel",(x,1.06,z),(.06,2.1,.06))
        for y in (.11,.78,1.47,2.07):
            self.box("blacksteel",(r,y,.54),(1.48,.055,.69))
            for dx in (-.66,.66):self.bolt(r+dx,.79,y+.03)
        for tier in (0,1):
            yy=.14+tier*.67
            for x in (r-.43,r+.02,r+.46):
                self.tyre(x,.52,yy,.19,.13);self.tyre(x,.52,yy+.14,.19,.13)
        for x in (r-.45,r,r+.45):self.box("plastic",(x,1.65,.47),(.36,.30,.44))
        for x in (r-.42,r+.1):
            self.box("wood",(x,2.17,.50),(.38,.18,.40))
            self.box("marking",(x,2.19,.71),(.20,.05,.005))
        # A rolling service trolley, heavy fasteners, wall power and a diagnostic display.
        if side in ("back","right"):
            self.box("blacksteel",(0,.46,.63),(.62,.7,.49))
            self.box("red",(0,.49,.90),(.56,.53,.045))
            self.box("silver",(0,.60,.949),(.39,.026,.035))
            for dx in (-.23,.23):
                for z in (.45,.80):self.cylinder("rubber",dx,z,.02,.075,.09,16)
            self.box("steel",(0,.87,.65),(.77,.065,.57))
            self.box("blacksteel",(0,1.61,.12),(1.20,.69,.07))
            self.box("monitor",(0,1.61,.165),(1.11,.61,.018))
            for xx in np.linspace(-.47,.47,12):
                self.box("screenline",(xx,1.38,.18),(.008,.45,.008))
            for i in range(12):
                self.box("screenline",(-.48+i*.082,1.43+.03*(i%5),.182),(.064,.035+.04*(i%5),.008))
            self.box("blacksteel",(0,1.17,.19),(.17,.18,.12))
        else:
            self.box("yellow",(0,.95,.52),(.15,1.87,.17))
            self.box("blacksteel",(0,.08,.6),(.65,.12,.42))
            for i in range(6):self.box("blacksteel",(0,.22+i*.23,.62),(.18,.06,.04))
            self.box("yellow",(0,1.88,.74),(.24,.17,.46))
            for y in (.13,1.84):self.box("silver",(0,y,.63),(.08,.06,.04))
    def build(self,cx,cz,top,annex=False,lift_count=4,warehouse_walls=True,*,checkpoint=None):
        # Individually authored 3D assets, assembled in one coordinate system.
        from garage_floor import build_floor,FLOOR_DROP
        from garage_architecture import build_architecture
        floor=top-FLOOR_DROP;hx,hz=3.65,4.25
        if checkpoint is not None:checkpoint("Assembling the main floor")
        build_floor(self,cx,cz,top,hx,hz,checkpoint=checkpoint)
        build_architecture(self,cx,cz,floor,hx,hz,annex=annex,lift_count=lift_count,warehouse_walls=warehouse_walls,checkpoint=checkpoint)
        if annex:
            from garage_annex import build_annex_floor
            if checkpoint is not None:checkpoint("Assembling the parking floor")
            build_annex_floor(self,cx,cz,top,hx,hz,lift_count)
        return self.batches

@lru_cache(maxsize=4)
def make_scene(cx,cz,top,annex=False,lift_count=4,warehouse_walls=True):
    return Workshop().build(cx,cz,top,annex=annex,lift_count=lift_count,warehouse_walls=warehouse_walls)

_WORKSHOP_START=("Preparing verified floor and wall materials",
                 "Assembling room, floor and parking structure",
                 "Placing workshop tools, furniture and equipment",
                 "Preparing wall diagnostics from the fitted vehicle",
                 "Mounting workshop lighting")
_WORKSHOP_ANNEX=("Preparing parking lifts",
                  "Building workstations and cabinets",
                  "Preparing workstation diagnostic displays",
                  "Assembling the engine and hoist",
                  "Preparing service equipment")
_WORKSHOP_FINAL=("Finalizing the workshop geometry and texture data",)

def workshop_stage_count(annex=False,alignment_main=False,garage_mode="complex"):
    """Number of observable CPU stages for the requested room."""
    if garage_mode=="performance":
        from garage_performance import performance_stage_count
        return performance_stage_count()
    return len(_WORKSHOP_START)+len(_WORKSHOP_FINAL)+(len(_WORKSHOP_ANNEX) if annex else len(_WORKSHOP_ANNEX)-1 if alignment_main else 0)

def append_contact_shadow(doc,blob,parts,cx,cz,top,car_extent,ids):
    """Add only the fitted car's small dynamic backdrop decal."""
    if car_extent is None:return blob
    binary=bytearray(blob)
    def view(data):
        binary.extend(b"\0"*((-len(binary))%4));off=len(binary);binary.extend(data)
        views=doc.setdefault("bufferViews",[]);i=len(views)
        views.append({"buffer":0,"byteOffset":off,"byteLength":len(data)});return i
    # Preview-only soft contact shadow. No occlusion culling: the complete
    # car and every room mesh remain visible. A physically anchored floor decal.
    if car_extent is not None:
        sx,sz=map(float,car_extent);sx=max(.15,min(2.8,sx));sz=max(.20,min(3.5,sz))
        n=256; yy,xx=np.mgrid[-1:1:complex(n),-1:1:complex(n)]
        field=(np.abs(xx)**2.8+np.abs(yy)**3.6)
        a=np.maximum(0.,1.-field)**1.65*.25
        rgba=np.zeros((n,n,4),dtype=np.uint8);rgba[:,:,3]=np.uint8(255*a)
        img=io.BytesIO();Image.fromarray(rgba,"RGBA").save(img,format="PNG")
        im=len(doc.setdefault("images",[]));doc["images"].append({"bufferView":view(img.getvalue()),"mimeType":"image/png"})
        tx=len(doc.setdefault("textures",[]));doc["textures"].append({"source":im})
        slot=len(doc["materials"]);doc["materials"].append({"name":"Showroom contact shadow","pbrMetallicRoughness":{"baseColorTexture":{"index":tx},"baseColorFactor":[1.,1.,1.,1.],"roughnessFactor":1.,"metallicFactor":0.},"alphaMode":"BLEND","doubleSided":True,"extensions":{"KHR_materials_unlit":{}}})
        x=sx*.50;z=sz*.49;y=top+.005
        verts=np.array([(cx-x,y,cz-z),(cx+x,y,cz-z),(cx+x,y,cz+z),(cx-x,y,cz+z)],dtype="f")
        nr=np.tile(np.array([0,1,0],dtype="f"),(4,1));ix=np.array([0,2,1,0,3,2],dtype="u4")
        uv=np.array([(0,0),(1,0),(1,1),(0,1)],dtype="<f4")
        acc=len(doc.setdefault("accessors",[]));doc["accessors"].append({"bufferView":view(uv.tobytes()),"componentType":5126,"count":4,"type":"VEC2"})
        parts.append((269999,slot,verts,nr,ix));parts.source.append(({"TEXCOORD_0":acc},np.eye(3)))
        ids["floor"].add(269999)
    doc["buffers"][0]["byteLength"]=len(binary)
    return binary

def append_workshop(doc,blob,parts,cx,cz,top,car_extent=None,annex=False,lift_count=4,warehouse_walls=True,*,progress=None,alignment_main=False,display_quality="optimized",static_template=False,texture_feed=None):
    """Append immutable room sources; optionally report CPU stage progress."""
    from garage_progress import Progress
    reporter=Progress(progress)
    if display_quality not in ("optimized","original"):raise ValueError("Invalid workshop display quality")
    if alignment_main and annex:raise ValueError("Alignment room cannot include the parking annex")
    if static_template and (not annex or alignment_main):raise ValueError("Static full workshop requires the annex")
    stages=_WORKSHOP_START+(_WORKSHOP_ANNEX if annex else _WORKSHOP_ANNEX[1:] if alignment_main else ()) + _WORKSHOP_FINAL
    if static_template:stages=tuple({"Preparing wall diagnostics from the fitted vehicle":"Reserving dynamic wall diagnostic displays","Preparing workstation diagnostic displays":"Reserving dynamic workstation displays"}.get(v,v) for v in stages)
    step=0
    reporter.emit(step,len(stages),stages[step])
    def advance():
        nonlocal step
        step+=1
        reporter.emit(step,len(stages),stages[step] if step<len(stages) else "Workshop CPU data prepared")
    # Procedural mesh data is appended only to the preview document, never exported.
    binary=bytearray(blob)
    def view(data):
        binary.extend(b"\0"*((-len(binary))%4));off=len(binary);binary.extend(data);i=len(doc.setdefault("bufferViews",[]));doc["bufferViews"].append({"buffer":0,"byteOffset":off,"byteLength":len(data)});return i
    def srgb(x):return x/12.92 if x<=.04045 else ((x+.055)/1.055)**2.4
    from garage_floor import FLOOR_MATS,floor_maps,FLOOR_DROP
    from garage_room_maps import room_maps,room_uv,PRESERVE_UV_MATERIALS
    materials={**MATS,**FLOOR_MATS}
    if warehouse_walls:
        for k in ("wall","wall_worn","wall_pitted","wall_scuffed"):materials.pop(k,None)
    else:materials.pop("warehouse_wall",None)
    slots={};physical_maps={}
    for key,(rgb,rough,metal,emit) in materials.items():
        mat={"name":"Garage "+key,"pbrMetallicRoughness":{"baseColorFactor":[*(srgb(c) for c in rgb),1.],"roughnessFactor":rough,"metallicFactor":metal},"doubleSided":True}
        if emit:mat["emissiveFactor"]=[min(1.,emit*c) for c in rgb]
        if key in ("platform",):
            im=len(doc.setdefault("images",[]));doc["images"].append({"bufferView":view(texture(key if key in ("concrete","wall") else "steel")),"mimeType":"image/png"})
            tx=len(doc.setdefault("textures",[]));doc["textures"].append({"source":im});mat["pbrMetallicRoughness"]["baseColorTexture"]={"index":tx}
            mat["pbrMetallicRoughness"]["baseColorFactor"]={"concrete":[.18,.20,.23,1.],"wall":[.14,.16,.19,1.],"steel":[.22,.24,.27,1.],"platform":[.085,.095,.11,1.]}[key]
        photo=room_maps(key)
        if photo:
            physical_maps[key]=photo
            if photo.get("attribution"):mat["extras"]={"assetSource":photo["source"],"license":photo["license"],"attribution":photo["attribution"]}
            for kind in ("diffuse","normal","arm"):
                # Full-resolution original 2K photographic map, no upscaling
                # and no PNG transcoding/remapping of source texture pixels.
                im=len(doc.setdefault("images",[]));doc["images"].append({"bufferView":view(photo[kind]),"mimeType":photo["mime_types"][kind]})
                tx=len(doc.setdefault("textures",[]));doc["textures"].append({"source":im})
                if kind=="diffuse":mat["pbrMetallicRoughness"]["baseColorTexture"]={"index":tx}
                elif kind=="normal":mat["normalTexture"]={"index":tx,"scale":photo["normal_scale"]}
                else:mat["pbrMetallicRoughness"]["metallicRoughnessTexture"]={"index":tx}
            mat["pbrMetallicRoughness"].update(baseColorFactor=photo["base_color_factor"],roughnessFactor=photo["roughness_factor"],metallicFactor=photo["metallic_factor"])
        maps=floor_maps(key) if not photo else {}
        if maps:
            fields={"baseColor":("pbrMetallicRoughness","baseColorTexture"),"metallicRoughness":("pbrMetallicRoughness","metallicRoughnessTexture")}
            for kind,payload in maps.items():
                im=len(doc.setdefault("images",[]));doc["images"].append({"bufferView":view(payload),"mimeType":"image/png"})
                tx=len(doc.setdefault("textures",[]));doc["textures"].append({"source":im})
                if kind=="normal":mat["normalTexture"]={"index":tx,"scale":.65}
                else:
                    group,field=fields[kind];mat[group][field]={"index":tx}
            mat["pbrMetallicRoughness"].update(baseColorFactor=[1.,1.,1.,1.],roughnessFactor=1.,metallicFactor=1.)
        slots[key]=len(doc["materials"]);doc["materials"].append(mat)
        if texture_feed is not None and (photo or maps or key=="platform"):texture_feed(doc,binary)
    advance()
    ids=defaultdict(set)
    args=(round(cx,4),round(cz,4),round(top,4),annex,lift_count,warehouse_walls)
    if static_template and progress is not None:
        room=Workshop().build(*args,checkpoint=lambda label:reporter.emit(step,len(stages),label))
    else:room=make_scene(*args)
    for i,((group,key),(v,n,ix,uv)) in enumerate(room.items()):
        mid=WALL_IDS[group]+i;ids[group].add(mid)
        v=np.asarray(v,dtype="f");n=np.asarray(n,dtype="f");ix=np.asarray(ix,dtype="u4");uv=np.asarray(uv,dtype="<f4")
        if key in physical_maps and key not in PRESERVE_UV_MATERIALS:uv=room_uv(v,n,key,(cx,top-FLOOR_DROP,cz)).astype("<f4")
        acc=len(doc.setdefault("accessors",[]));doc["accessors"].append({"bufferView":view(uv.tobytes()),"componentType":5126,"count":len(uv),"type":"VEC2"})
        parts.append((mid,slots[key],v,n,ix));parts.source.append(({"TEXCOORD_0":acc},np.eye(3)))
    doc["buffers"][0]["byteLength"]=len(binary)
    binary=append_contact_shadow(doc,binary,parts,cx,cz,top,car_extent,ids)
    advance()
    from garage_photoprops import append_photoprops
    from garage_optional import optional_append
    combined,photo_groups=optional_append(append_photoprops,doc,bytes(binary),parts,cx,cz,top-FLOOR_DROP,3.65,4.25,texture_limit=2048,annex=annex or alignment_main,lift_count=lift_count,main_only=alignment_main,display_quality=display_quality,
        checkpoint=(lambda checked: reporter.emit(step,len(stages),f"Placing workshop props: {checked} positions checked")) if progress is not None else None, checkpoint_stride=4 if static_template else 12,texture_feed=texture_feed)
    if texture_feed is not None:texture_feed(doc,combined)
    for side,identifiers in photo_groups.items():ids[side].update(identifiers);ids["photo_cull"].update(identifiers)
    advance()
    if not static_template:
        from garage_lg_diagnostics import OLED,append_oled_diagnostics
        from garage_photoprops import source_asset
        try:
            source_asset(OLED)
        except (FileNotFoundError,OSError,KeyError,ValueError) as exc:
            # Older asset bundles keep the complete original monitor array.
            print("OLED diagnostics unavailable; using original monitors:",exc,flush=True)
            from garage_diagnostics import append_diagnostics
            screen_appender=append_diagnostics
        else:
            screen_appender=append_oled_diagnostics
        from garage_optional import optional_append
        combined,screen_groups=optional_append(screen_appender,doc,combined,parts,cx,cz,top-FLOOR_DROP,3.65,4.25)
        for side,identifiers in screen_groups.items():ids[side].update(identifiers)
    advance()
    from garage_real_lights import append_real_lights
    from garage_optional import optional_append
    combined,light_groups=optional_append(append_real_lights,doc,combined,parts,cx,cz,top-FLOOR_DROP,3.65,4.25,texture_limit=2048,annex=annex,lift_count=lift_count,
        checkpoint=(lambda n:reporter.emit(step,len(stages),f"Mounted {n} workshop fixtures")) if static_template and progress is not None else None)
    if texture_feed is not None:texture_feed(doc,combined)
    for side,identifiers in light_groups.items():ids[side].update(identifiers)
    if annex:
        advance()
        from garage_annex import lift_placements
        from garage_parking_lift import append_parking_lifts
        from garage_optional import optional_append
        combined,lift_groups=optional_append(append_parking_lifts,doc,combined,parts,lift_placements(cx,cz,top-FLOOR_DROP,lift_count=lift_count),texture_limit=2048)
        for side,identifiers in lift_groups.items():ids[side].update(identifiers)
    if annex or alignment_main:
        advance()
        from garage_annex import width
        from garage_workstation import append_workstation
        from garage_optional import optional_append
        combined,station_groups=optional_append(append_workstation,doc,combined,parts,cx,cz,top-FLOOR_DROP,3.65,width(lift_count),texture_limit=2048,main_only=alignment_main)
        if texture_feed is not None:texture_feed(doc,combined)
        for side,identifiers in station_groups.items():ids[side].update(identifiers)
        advance()
        if not static_template:
            from garage_lg_diagnostics import CURVED,LAPTOP,append_workshop_displays
            try:
                source_asset(CURVED);source_asset(LAPTOP)
            except (FileNotFoundError,OSError,KeyError,ValueError) as exc:
                print("LG bench screens unavailable:",exc,flush=True)
            else:
                from garage_optional import optional_append
                combined,display_groups=optional_append(append_workshop_displays,doc,combined,parts,cx,cz,top-FLOOR_DROP,3.65,width(lift_count),main_only=alignment_main)
                for side,identifiers in display_groups.items():ids[side].update(identifiers)
        advance()
        from garage_engine_hoist import append_engine_hoist
        from garage_optional import optional_append
        combined,hoist_groups=optional_append(append_engine_hoist,doc,combined,parts,(cx+1.70645,top-FLOOR_DROP,cz+2.73958),yaw=192,detail="source" if display_quality=="original" else None)
        if texture_feed is not None:texture_feed(doc,combined)
        for side,identifiers in hoist_groups.items():ids[side].update(identifiers)
        advance()
        from garage_coilover import append_coilovers
        from garage_optional import optional_append
        combined,coil_groups=optional_append(append_coilovers,doc,combined,parts,cx,cz,top-FLOOR_DROP)
        if texture_feed is not None:texture_feed(doc,combined)
        for side,identifiers in coil_groups.items():ids[side].update(identifiers)
    advance()
    finished=(combined,dict(ids))
    advance()
    return finished


