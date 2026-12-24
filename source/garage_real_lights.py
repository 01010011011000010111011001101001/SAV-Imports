"""Actual CC0 Poly Haven fluorescent fixtures for the Paint-only workshop.

Source: Ulan Cabanilla / Mounted Fluorescent Lights
https://polyhaven.com/a/mounted_fluorescent_lights (CC0-1.0).
The source contains seven separately modeled variants. We place only the
reference-appropriate single- and twin-tube battens, preserving original UVs,
PBR maps, mounting housing, glass tube meshes and the baked emission mask.
A second authentic caged hanging model is locally available but deliberately
not placed (bulkier olive cage does not match the reference).
"""
import numpy as np
import io,math
from PIL import Image,ImageDraw,ImageFont
from garage_scene import Workshop
from garage_architecture import chamfer_box,tube_between
from garage_room_maps import room_maps,room_uv
from garage_diagnostics import _texture
from functools import lru_cache
from garage_photoprops import _Append,source_asset,_unit

ASSET="mounted_fluorescent_lights"
HEIGHT=3.38
ROOF_LENGTH=2.15
WALL_LENGTH=1.49
_VARIANT_Z={"single":.3,"twin":.2}

def wall_light_locations(span,side):
    """Between structural columns, never across the roller shutter."""
    if side=="front":return (span*.69,)
    # Clear the -Z cart bay for the full-size stacked TVs. The same
    # placement drives both visible tube geometry and its light source.
    if side=="right":return (-span*.25,span*.74)
    return (-span*.25,span*.25)

def _wall_mount(side,cx,cz,floor,hx,hz,u):
    y=floor+2.38;depth=.125
    if side=="front":
        pos=(cx-u,y,cz-hz+depth);along=(1.,0.,0.);inward=(0.,0.,1.)
    elif side=="back":
        pos=(cx+u,y,cz+hz-depth);along=(-1.,0.,0.);inward=(0.,0.,-1.)
    elif side=="left":
        pos=(cx-hx+depth,y,cz+u);along=(0.,0.,-1.);inward=(1.,0.,0.)
    else:
        pos=(cx+hx-depth,y,cz-u);along=(0.,0.,1.);inward=(-1.,0.,0.)
    # Source sits on underside of mount (negative Y). Rotate that axis onto
    # wall inward normal and source Z onto room vertical.
    rot=np.column_stack((along,-np.asarray(inward),(0.,1.,0.)))
    assert np.linalg.det(rot)>.999
    return np.asarray(pos,float),rot

def light_placements(cx,cz,floor,hx,hz,annex=False,lift_count=4):
    """Actual fixture focal centres and directions for optionally synced lights.

    Positions match real tube geometry. Centre/direction are world space.
    Tube emissive geometry itself is appended separately to the viewport.
    """
    fixtures=[]
    if annex:
        from garage_annex import width
        extension=width(lift_count)
    else:extension=0.
    for z in (cz-2.35,cz,cz+2.35):
        for x in (cx-1.58,cx+1.58):
            p=np.asarray((x,floor+HEIGHT-.465,z),float);r=np.eye(3)
            fixtures.append({"group":"ceiling","variant":"twin","mount":p,"rotation":r,"length":ROOF_LENGTH,
                             "position":p+np.array([0.,-.071,0.]),"direction":(0.,-1.,0.)})
    for s in ("front","back","left","right"):
        span=hx if s in ("front","back") else hz
        for u in wall_light_locations(span,s):
            p,r=_wall_mount(s,cx,cz,floor,hx+extension if s=="left" else hx,hz,u);d=r@np.array([0.,-1.,0.])
            fixtures.append({"group":s,"variant":"single","mount":p,"rotation":r,"length":WALL_LENGTH,
                             "position":p+d*.052,"direction":tuple(d)})
    if annex:
        from garage_annex import lamp_centers,wall_lamp_us
        ac=cx-hx-extension*.5;ah=extension*.5
        for x,z in lamp_centers(cx,cz,hx,lift_count):
            p=np.asarray((x,floor+HEIGHT-.465,z),float);r=np.eye(3)
            fixtures.append({"group":"ceiling","variant":"twin","mount":p,"rotation":r,"length":ROOF_LENGTH,"position":p+np.array([0.,-.071,0.]),"direction":(0.,-1.,0.)})
        for side in ("front","back"):
            for u in wall_lamp_us(side,ah,lift_count):
                p,r=_wall_mount(side,ac,cz,floor,ah,hz,u);d=r@np.array([0.,-1.,0.])
                fixtures.append({"group":side,"variant":"single","mount":p,"rotation":r,"length":WALL_LENGTH,"position":p+d*.052,"direction":tuple(d)})
    return tuple(fixtures)

@lru_cache(maxsize=2)
def _variant(name):
    """Extract component pair from source scene by measured variant centre."""
    asset=source_asset(ASSET);z=_VARIANT_Z[name]
    rows=tuple(p for p in asset.prims if abs(float((p.xyz[:,2].max()+p.xyz[:,2].min())*.5)-z)<.045)
    assert len(rows)==2 and {p.mat for p in rows}=={0,1},"Expected source fixture housing + glass"
    lo=np.min([p.xyz.min(0) for p in rows],0);hi=np.max([p.xyz.max(0) for p in rows],0)
    anchor=(hi+lo)*.5;anchor[1]=hi[1]
    assert .89<float(hi[0]-lo[0])<.94 and hi[1]-lo[1]<.05
    return asset,rows,anchor,float(hi[0]-lo[0])

def _hex(w,mat,x,y,z,r,length):
    tube_between(w,mat,(x,y,z),(x,y+length,z),r,6)

def _cyl(w,mat,x,y,z,r,length,n=24):
    tube_between(w,mat,(x,y,z),(x,y+length,z),r,n)

def _bolt(w,x,y,z,r=.005,up=True):
    s=1 if up else -1
    tube_between(w,'machined',(x,y,z),(x,y+s*.002,z),r*1.48,20)
    tube_between(w,'galvanized',(x,y+s*.002,z),(x,y+s*.006,z),r,6)
    # Real stamped cross slot on the head, thin dark recessed insert.
    yy=y+s*.0061
    chamfer_box(w,'recess',(x,yy,z),(r*1.30,.0003,r*.21),.0001)
    chamfer_box(w,'recess',(x,yy,z),(r*.21,.0003,r*1.30),.0001)

def _thread_end(w,x,z,a,b,root=.0068,major=.0087,pitch=.0042):
    """Actual continuous helical thread surface on the exposed suspension rod."""
    turns=max(1,int((b-a)/pitch));steps=turns*14
    def pt(k,r,d):
        t=k*2*math.pi/14;return (x+r*math.cos(t),a+(b-a)*k/steps+d,z+r*math.sin(t))
    for k in range(steps):
        for (r0,d0),(r1,d1) in [((root,-pitch*.35),(major,-pitch*.08)),((major,-pitch*.08),(major,pitch*.08)),((major,pitch*.08),(root,pitch*.35))]:
            w.quad('machined',pt(k,r0,d0),pt(k+1,r0,d0),pt(k+1,r1,d1),pt(k,r1,d1))

def _line(w,mat,points,r,segments=16):
    for a,b in zip(points,points[1:]):tube_between(w,mat,a,b,r,segments,False)

def _curve(start,c1,c2,end,n=28):
    a,b,c,d=map(np.asarray,(start,c1,c2,end));return [(1-t)**3*a+3*(1-t)**2*t*b+3*(1-t)*t*t*c+t*t*t*d for t in np.linspace(0,1,n)]

def _gland(w,p,q,r=.009):
    p=np.asarray(p,float);q=np.asarray(q,float);axis=(q-p)/np.linalg.norm(q-p)
    tube_between(w,'galvanized',p,p+axis*.009,r*1.28,8)
    tube_between(w,'machined',p+axis*.009,p+axis*.015,r,18)
    tube_between(w,'insulator',p+axis*.015,p+axis*.021,r*.81,18)

@lru_cache(maxsize=4)
def _mount_mesh(variant,length,kind):
    """Separate detailed mounting hardware in fixture-local *studio metres*.
    Source authentic housing and emissive glass are untouched; positive local
    Y is toward ceiling or wall. No supplementary hardware descends into tubes.
    """
    w=Workshop();w.group='fixture';half=length*.5
    asset,rows,anchor,srcwidth=_variant(variant);s=length/srcwidth
    zhalf=max(abs(float((p.xyz[:,2]-anchor[2]).min())) for p in rows)*s
    # Two continuous short rolled upper stiffener strips, real end termination
    # folded lip, blind-riveted endcap extensions, screws and warning badge.
    for end in (-1,1):
        xx=end*(half-.025)
        chamfer_box(w,'painted',(xx,.004,0),(.036,.016,zhalf*1.82),.004)
        for zz in (-zhalf*.67,zhalf*.67):_bolt(w,xx,.012,zz,.0038)
        # Genuine fixing clips on outside shell upper edge, avoid tube envelope.
        for zz in (-zhalf*.98,zhalf*.98):
            chamfer_box(w,'painted',(xx,-.008,zz),(.037,.033,.005),.0018)
            tube_between(w,'machined',(xx,-.009,zz),(xx,-.009,zz+math.copysign(.007,zz)),.0045,14)
    # Slim formed central ballast spine occupies housing top; vents are side
    # recessed apertures with raised louvers and an independent service lid.
    chamfer_box(w,'painted',(0,.014,0),(.51,.028,zhalf*1.43),.006)
    chamfer_box(w,'painted',(0,.029,0),(.475,.011,zhalf*1.22),.003)
    for x in (-.204,.204):
        for z in (-zhalf*.44,zhalf*.44):_bolt(w,x,.035,z,.004)
    # Ventilated molded ballast housing at both side walls. Small lips retain
    # true geometry, but no holes into fixture glass/emission region.
    for side in (-1,1):
        z=side*zhalf*.735
        for x in np.linspace(-.135,.135,8):
            chamfer_box(w,'recess',(float(x),.016,z),(.017,.007,.0018),.0005)
            chamfer_box(w,'galvanized',(float(x),.020,z+side*.0035),(.019,.005,.008),.001)
    # Tiny safety/maintenance label plane on non-luminous ballast cover.
    w.quad('label',(-.08,.0349,-zhalf*.25),(.08,.0349,-zhalf*.25),(.08,.0349,zhalf*.25),(-.08,.0349,zhalf*.25),[(0,1),(1,1),(1,0),(0,0)])
    if kind=='ceiling':
        # Pendant supports end exactly at the roof underside. Real hex nuts,
        # spring washer, threaded rod, reinforced clevis and mounting plates.
        for sign in (-1,1):
            x=sign*length*.42
            chamfer_box(w,'galvanized',(x,.014,0),(.087,.024,zhalf*1.55),.004)
            for dx in (-.027,.027):
                for z in (-zhalf*.53,zhalf*.53):_bolt(w,x+dx,.025,z,.0044)
            # Folded upturned ears with through-pin and cotter, separate from
            # the photographed fixture body.
            for z in (-.024,.024):
                chamfer_box(w,'painted',(x,.048,z),(.044,.050,.010),.004)
            tube_between(w,'machined',(x,.052,-.034),(x,.052,.034),.0067,18)
            tube_between(w,'galvanized',(x,.052,.034),(x,.052,.039),.009,6)
            tube_between(w,'galvanized',(x,.052,-.038),(x,.052,-.034),.009,6)
            # Stud welded to square saddle: roof sits y=.465 above the mount.
            chamfer_box(w,'galvanized',(x,.077,0),(.049,.020,.049),.004)
            _cyl(w,'machined',x,.086,0,.0067,.352,28)
            _thread_end(w,x,0,.086,.148);_thread_end(w,x,0,.374,.438)
            _cyl(w,'galvanized',x,.088,0,.016,.003,24)
            _hex(w,'machined',x,.091,0,.0115,.012)
            _hex(w,'galvanized',x,.427,0,.0115,.012)
            _cyl(w,'galvanized',x,.439,0,.018,.003,24)
            # Rectangular roof plate screw flanges and genuine steel anchors.
            chamfer_box(w,'galvanized',(x,.457,0),(.126,.016,.108),.005)
            for dx in (-.045,.045):
                for z in (-.035,.035):_bolt(w,x+dx,.449,z,.005,up=False)
            _cyl(w,'machined',x,.440,0,.022,.009,24)
        # Separate junction box at roof underside, lid seam and strain relief
        # cable connected to ballast. Flexible cable follows smooth curved path.
        x=-length*.42+.14;z=.10
        chamfer_box(w,'insulator',(x,.425,z),(.116,.070,.100),.008)
        chamfer_box(w,'painted',(x,.388,z),(.120,.011,.103),.004)
        for dx in (-.045,.045):
            for dz in (-.035,.035):_bolt(w,x+dx,.382,z+dz,.0035,up=False)
        p=np.array([-.175,.043,zhalf*.35]);q=np.array([x,.388,z]);bend=np.array([x,.103,z*.58])
        # Route protected cable flat along fixture, then upward beside actual
        # support; clips fasten into housing, never float midway along cable.
        curve1=_curve(p,(-.38,.043,.025),(x,.045,.044),bend,30)
        curve2=_curve(bend,(x,.15,.068),(x,.32,.09),q,28)
        _line(w,'insulator',curve1+curve2[1:],.0051,16);_gland(w,p,curve1[2],.008);_gland(w,q,curve2[-3],.008)
        for xx in (-.34,-.49,-.64):
            chamfer_box(w,'galvanized',(xx,.012,.032),(.043,.024,.025),.003)
            chamfer_box(w,'galvanized',(xx,.039,.028),(.019,.018,.017),.003)
            _bolt(w,xx,.024,.044,.0038)
        # Box top mounting plate joins roof plane.
        chamfer_box(w,'galvanized',(x,.459,z),(.130,.012,.119),.005)
    else:
        # Wall plane is .09m in local +Y behind the photographed mounting body.
        # Rolled brackets attach to the real concrete face without floating.
        for sign in (-1,1):
            x=sign*length*.39
            chamfer_box(w,'galvanized',(x,.081,0),(.102,.016,.104),.005)
            chamfer_box(w,'painted',(x,.041,0),(.064,.080,.051),.006)
            # Actual diagonal gussets form a little cantilevered shelf bracket.
            from garage_engine_hoist import _plate
            for dx in (-.029,.029):
                xx=x+dx;_plate(w,'galvanized',[(xx,.010,-.024),(xx,.076,-.024),(xx,.076,.045),(xx,.010,.024)],.006,0)
            for dx in (-.035,.035):
                for z in (-.033,.033):_bolt(w,x+dx,.073,z,.005,up=False)
            for dx in (-.021,.021):_bolt(w,x+dx,.008,0,.004,up=False)
        # Wall junction box and galvanized conduit run up toward high wall
        # services; visible metal couplers and genuine gland attachment.
        jc=np.array([0,.052,.345]);chamfer_box(w,'insulator',jc,(.103,.072,.115),.009)
        chamfer_box(w,'painted',jc+(0,-.04,0),(.111,.012,.122),.004)
        for x in (-.037,.037):
            for z in (.303,.387):_bolt(w,x,.006,z,.004,up=False)
        pts=[(0,.034,zhalf*.62),(0,.046,.08),(0,.048,.159),(0,.048,.225),(0,.052,.288)]
        _line(w,'galvanized',pts,.0075,16)
        for z in (.13,.23):
            tube_between(w,'machined',(0,.048,z-.010),(0,.048,z+.010),.010,18)
            chamfer_box(w,'painted',(0,.068,z),(.052,.034,.016),.004)
            for x in (-.019,.019):_bolt(w,x,.050,z,.0034,up=False)
        _gland(w,np.array(pts[-1]),np.array(pts[-2]),.009)
        _line(w,'galvanized',[(0,.052,.402),(0,.052,.472)],.0075,16)
        _gland(w,np.array([0,.052,.408]),np.array([0,.052,.472]),.010)
    return {key:(np.asarray(v,'f4'),np.asarray(n,'f4'),np.asarray(ix,'u4'),np.asarray(uv,'f4')) for (_,key),(v,n,ix,uv) in w.batches.items()}

@lru_cache(maxsize=1)
def _hardware_payload():
    # Genuine photographed steel (Poly Haven), neutral luminance derivative
    # used only for satin galvanized/painted fixture hardware. Original maps
    # remain intact in their CC0 source folder.
    maps=room_maps('steel');im=Image.open(io.BytesIO(maps['diffuse'])).convert('L');im.thumbnail((1024,1024));a=np.asarray(im,dtype='f4');lo,hi=np.percentile(a,[5,95]);g=np.uint8((.72+.24*np.clip((a-lo)/max(1.,hi-lo),0,1))*255)
    rgb=Image.fromarray(g).convert('RGB');b=io.BytesIO();rgb.save(b,format='PNG');base=(b.getvalue(),rgb.size)
    im=Image.open(io.BytesIO(maps['normal']));im.thumbnail((1024,1024));b=io.BytesIO();im.save(b,format='PNG');norm=(b.getvalue(),im.size)
    # Original high-detail readable maintenance label, not a branded/claimed
    # electrical specification. Real UV-mapped geometry on ballast cover.
    im=Image.new('RGB',(768,180),(221,223,217));draw=ImageDraw.Draw(im)
    try:f=ImageFont.truetype(r'C:\Windows\Fonts\segoeuib.ttf',55);f2=ImageFont.truetype(r'C:\Windows\Fonts\segoeui.ttf',31)
    except:f=f2=ImageFont.load_default()
    draw.rectangle((3,3,765,177),outline=(40,43,44),width=4);draw.text((18,8),'WORKSHOP LIGHTING',font=f,fill=(39,41,44));draw.text((22,81),'SERVICE ACCESS  /  VISUAL ASSET',font=f2,fill=(65,66,66))
    for x in range(25,740,11):draw.rectangle((x,130,x+4,157),fill=(35,35,35))
    b=io.BytesIO();im.save(b,format='PNG');label=(b.getvalue(),im.size)
    return maps['source'],base,norm,label

def _materials(app):
    source,base,norm,label=_hardware_payload();baseid=_texture(app,*base[:1],'Fixture hardware photographed neutral steel',base[1]);normid=_texture(app,*norm[:1],'Fixture hardware photo normal',norm[1]);labelid=_texture(app,*label[:1],'Fixture maintenance label',label[1]);ids={};mats=app.doc.setdefault('materials',[])
    for key,rgb,r,metal in [('painted',(.61,.63,.64),.68,0.),('galvanized',(.35,.37,.40),.57,.74),('machined',(.49,.51,.52),.43,.82),('insulator',(.038,.040,.045),.85,0.),('recess',(.017,.019,.021),.82,0.)]:
        pbr={'baseColorFactor':[*rgb,1.],'roughnessFactor':r,'metallicFactor':metal};mat={'name':'Fixture detail '+key,'pbrMetallicRoughness':pbr,'doubleSided':True}
        if key in ('painted','galvanized','machined'):
            pbr['baseColorTexture']={'index':baseid};mat['normalTexture']={'index':normid,'scale':.15};mat['extras']={'source':source,'license':'CC0-1.0'}
        ids[key]=len(mats);mats.append(mat)
    ids['label']=len(mats);mats.append({'name':'Fixture maintenance label','pbrMetallicRoughness':{'baseColorTexture':{'index':labelid},'roughnessFactor':.84,'metallicFactor':0.},'doubleSided':True})
    return ids

def append_real_lights(doc,blob,parts,cx,cz,floor,hx,hz,texture_limit=1024,annex=False,lift_count=4,*,checkpoint=None):
    """Append independent authentic roof+wall lamps, return (bytes, groups).

    parts uses the same five-tuple and source attribute conventions as
    garage_photoprops._Append. 2K original maps remain on disk; default 1K
    preview textures are sampled with all UVs, normals and indices intact.
    """
    app=_Append(doc,blob,parts,texture_limit)
    cache={};hardware=_materials(app);detail_cache={}
    for j,fixture in enumerate(light_placements(cx,cz,floor,hx,hz,annex,lift_count)):
        if j and j%2==0 and checkpoint is not None:checkpoint(j)
        v=fixture["variant"]
        if v not in cache:
            asset,rows,anchor,width=_variant(v);prepared=[]
            for p in rows:
                attr={k:app.accessor(a) for k,a in p.attrs.items()}
                material=app.material(asset,p.mat)
                dst=doc["materials"][material]
                if p.mat==1:
                    # glTF source emission mask is genuine but the downloaded
                    # glTF omits emissiveFactor (default zero under spec).
                    # Enable only its original designated glass tube material.
                    assert "emissiveTexture" in dst
                    dst["emissiveFactor"]=[.92,.96,1.]
                    dst.setdefault("extras",{})["fixtureTube"]=True
                else:
                    assert "emissiveTexture" not in dst
                    dst.setdefault("extras",{})["fixtureHousing"]=True
                prepared.append((p,material,attr))
            cache[v]=(prepared,anchor,width)
        rows,anchor,width=cache[v]
        scale=fixture["length"]/width;r=fixture["rotation"];mt=fixture["mount"]
        mid=app.nextid;app.nextid+=1;app.groups[fixture["group"]].add(mid)
        for p,mat,attr in rows:
            xyz=((p.xyz-anchor)*scale@r.T+mt).astype("<f4")
            normal=_unit(p.normal@r.T).astype("<f4")
            parts.append((mid,mat,xyz,normal,p.index))
            parts.source.append((attr,r))
        k=(v,fixture['length'], 'ceiling' if fixture['group']=='ceiling' else 'wall')
        if k not in detail_cache:
            batches=_mount_mesh(*k);detail_cache[k]=[]
            for key,(v0,n0,ix,uv) in batches.items():
                if key in ('painted','galvanized','machined'):uv=room_uv(v0,n0,'steel')*9.
                detail_cache[k].append((hardware[key],v0,n0,ix,{'TEXCOORD_0':app.accessor(uv)}))
        for mat,v0,n0,ix,attrs in detail_cache[k]:
            xyz=(v0@r.T+mt).astype('f4');normal=_unit(n0@r.T).astype('f4')
            parts.append((mid,mat,xyz,normal,ix));parts.source.append((attrs,r))
    return app.finish()
