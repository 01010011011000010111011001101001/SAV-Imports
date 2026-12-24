"""Standalone visual four-post storage lift, original CC0 hydraulic lift detail
meshes plus individually modeled storage platform, mechanical fittings and
photo-based steel maps. Render-only artwork, not engineered lifting equipment.
All coordinates in real model metres; append scales uniformly to studio units.
"""
import io,json,math
from pathlib import Path
from functools import lru_cache
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from garage_photoprops import _Append,_access,_affine,_unit,_rotation
from garage_diagnostics import _texture
from garage_scene import Workshop,MATS
from garage_architecture import chamfer_box,tube_between,tapered_bar
from garage_room_maps import room_maps,room_uv

ROOT=Path(__file__).resolve().parent/'assets'/'parking'/'two-post-tevy'
SCALE=3.05/4.5
POST_X=1.62
POST_Z=2.44
DECK_Y=1.94
DECK_LENGTH=5.20
DECK_WIDTH=2.90
# Visual slot envelope including rear ramps and all four feet. Lower lane is
# clear 2.90m between inward posts. Upper tyre contact at same deck y.
SLOT={'scale':SCALE,'deck_y':DECK_Y*SCALE,'deck_width':DECK_WIDTH*SCALE,'deck_length':DECK_LENGTH*SCALE,'post_height':3.612*SCALE,'lower_clearance':1.72*SCALE,'body_width':4.02*SCALE,'body_length':6.0*SCALE}

@lru_cache(maxsize=1)
def _hydraulic_components():
    d=json.loads((ROOT/'decoded.gltf').read_text());bufs=tuple((ROOT/b['uri']).read_bytes() for b in d['buffers'])
    output=[]
    for node in d['nodes']:
        if node.get('name') not in ('body','fittings'):continue
        for pr in d['meshes'][node['mesh']]['primitives']:
            a=pr['attributes'];M=_affine(node);v=_access(d,bufs,a['POSITION'])@M[:3,:3].T+M[:3,3];n=_unit(_access(d,bufs,a['NORMAL'])@np.linalg.inv(M[:3,:3]));ix=_access(d,bufs,pr['indices']).ravel().reshape(-1,3)
            uv=_access(d,bufs,a['TEXCOORD_0']) if 'TEXCOORD_0' in a else None
            # Real floor bolted bases, upright shells, sliding rails, ladder locks,
            # cylinder, fasteners, hydraulic hose/power pack: no floor bridge.
            # Use the plain left post copied and rotated to make three posts;
            # preserve the loaded source right post/control machinery once only.
            for side in (-1,1):
                sel=ix[np.all(v[ix,0]*side>=1.30,axis=1)]
                if not len(sel):continue
                used,inv=np.unique(sel.ravel(),return_inverse=True)
                output.append((side,pr['material'],v[used]-[side*POST_X,0,0],n[used],inv.astype('u4'),uv[used] if uv is not None else None))
    return output

@lru_cache(maxsize=4)
def _source_map(name,limit=2048):
    item=next(x for x in json.loads((ROOT/'decoded-textures.json').read_text()) if x['name']==name)
    im=Image.frombytes('RGBA',(item['width'],item['height']),(ROOT/item['filename']).read_bytes());im.thumbnail((limit,limit),Image.Resampling.LANCZOS);out=io.BytesIO();im.save(out,format='PNG');return out.getvalue(),im.size

@lru_cache(maxsize=1)
def _detail_mesh():
    w=Workshop();w.group='parking';box=lambda m,c,s,b=.006:chamfer_box(w,m,c,s,b)
    # Raised platform: left/right full-length anti-slip steel channels, separate
    # underside support, outer extrusion lips, drip trays and bolted crossbeams.
    for side in (-1,1):
        x=side*.95
        box('steel',(x,DECK_Y-.075,0),(.99,.15,DECK_LENGTH),.013)
        box('blacksteel',(x,DECK_Y-.14,0),(.81,.11,DECK_LENGTH-.12),.012)
        for dx in (-.47,.47):
            box('steel',(x+dx,DECK_Y-.039,0),(.045,.115,DECK_LENGTH),.007)
        # Real raised 3D diamond/chequer treads in staggered rows. The material
        # stays photographic metal, the highlights use actual traction shapes.
        for iz,z in enumerate(np.arange(-2.49,2.50,.104)):
            for j,x0 in enumerate(np.linspace(x-.395,x+.395,10)):
                a=math.pi/4 if (iz+j)%2==0 else -math.pi/4
                uu=np.array([math.cos(a),0,math.sin(a)])*.037;vv=np.array([-math.sin(a),0,math.cos(a)])*.012
                center=np.array([x0+(iz%2)*.006,DECK_Y,z]); b=center-.001*np.array([0,1,0]); t=center+.006*np.array([0,1,0]);
                bot=[b-uu-vv,b+uu-vv,b+uu+vv,b-uu+vv];top=[t-.78*uu-.70*vv,t+.78*uu-.70*vv,t+.78*uu+.70*vv,t-.78*uu+.70*vv]
                w.quad('steel',top[3],top[2],top[1],top[0])
                for i in range(4):w.quad('steel',bot[i],bot[(i+1)%4],top[(i+1)%4],top[i])
        # Solid removable drive-on ramps stay raised with upper platform.
        z=-DECK_LENGTH/2-.26
        a=(x-.49,DECK_Y-.03,z-.27);b=(x+.49,DECK_Y-.03,z-.27);c=(x+.49,DECK_Y+.004,z+.27);d=(x-.49,DECK_Y+.004,z+.27)
        w.quad('steel',d,c,b,a);w.quad('blacksteel',a,b,(b[0],b[1]-.035,b[2]),(a[0],a[1]-.035,a[2]));
        tube_between(w,'silver',(x-.49,DECK_Y-.04,z+.27),(x+.49,DECK_Y-.04,z+.27),.028,20)
        for j in range(5):
            xx=x-.42+j*.21;box('blacksteel',(xx,DECK_Y-.04,z+.27),(.072,.07,.077),.006)
        # Front end wheel stops are separate bent steel caps with fixing screws.
        box('yellow',(x,DECK_Y+.065,2.53),(.87,.13,.13),.019)
        for xx in (x-.35,x+.35):w.cylinder('silver',xx,2.53,DECK_Y+.13,.014,.012,8)
    # Drip trays between wheel runways; removable segmented pans have formed
    # edge return and drain, no fake crosshatch or oversized painted stripe.
    for z in (-1.78,-.60,.59,1.78):
        box('blacksteel',(0,DECK_Y-.028,z),(.90,.04,1.16),.012)
        for x in (-.438,.438):box('steel',(x,DECK_Y+.002,z),(.025,.046,1.15),.005)
        for zz in (z-.56,z+.56):box('steel',(0,DECK_Y+.002,zz),(.88,.046,.025),.005)
        w.cylinder('silver',0,z,DECK_Y-.004,.018,.007,16);w.cylinder('rubber',0,z,DECK_Y+.004,.008,.004,12)
    for z in (-2.25,-.87,.87,2.25):
        box('blacksteel',(0,DECK_Y-.17,z),(3.15,.22,.20),.014)
        # Flanged structural steel sections with multiple bolted connections.
        for y in (DECK_Y-.065,DECK_Y-.275):box('steel',(0,y,z),(3.18,.035,.245),.005)
        for x in (-1.43,1.43):
            box('steel',(x,DECK_Y-.17,z),(.12,.24,.32),.008)
            for dz in (-.10,.10):
                tube_between(w,'silver',(x,DECK_Y-.17,z+dz),(x+(0.08 if x>0 else -.08),DECK_Y-.17,z+dz),.024,12)
    # Compact sliding attachment saddles physically surround each existing
    # column. Positive-lock mechanism and cable wheels are intentionally visible.
    for x in (-POST_X,POST_X):
        s=1 if x>0 else -1
        for z in (-POST_Z,POST_Z):
            box('blacksteel',(x-s*.06,DECK_Y-.15,z),(.42,.36,.43),.014)
            box('steel',(x-s*.22,DECK_Y-.15,z),(.10,.26,.28),.008)
            for dy in (-.115,.115):
                for dz in (-.14,.14):tube_between(w,'silver',(x-s*.22,DECK_Y-.15+dy,z+dz),(x-s*.285,DECK_Y-.15+dy,z+dz),.021,12)
            # Cable path along inside face; source guide/locks already present.
            tube_between(w,'blacksteel',(x-s*.12,.12,z+.105),(x-s*.12,3.45,z+.105),.008,10)
            tube_between(w,'silver',(x-s*.12,.12,z+.125),(x-s*.12,3.45,z+.125),.005,12)
            # Ladder lock strips with actual open rectangular gaps between bars.
            for dz in (-.052,.052):box('steel',(x-s*.171,1.79,z+dz),(.024,3.30,.018),.003)
            for y in np.arange(.20,3.42,.115):box('steel',(x-s*.171,float(y),z),(.024,.038,.091),.004)
            # Pulleys and pins at raised saddles: concentric rim, hub, side bolts.
            for y in (DECK_Y-.18,3.42):
                tube_between(w,'blacksteel',(x-s*.10,y,z-.075),(x-s*.10,y,z+.075),.085,32)
                tube_between(w,'steel',(x-s*.10,y,z-.083),(x-s*.10,y,z+.083),.065,32)
                tube_between(w,'silver',(x-s*.10,y,z-.10),(x-s*.10,y,z+.10),.020,24)
            # Slender emergency lock release bar alongside visible hardware.
            tube_between(w,'silver',(x-s*.20,DECK_Y-.15,z+.16),(x-s*.33,DECK_Y-.15,z+.16),.013,12)
            tube_between(w,'rubber',(x-s*.33,DECK_Y-.15,z+.16),(x-s*.43,DECK_Y-.15,z+.16),.019,16)
    # Under-deck cylinder and hydraulic fittings; visible from ground level.
    tube_between(w,'blacksteel',(.51,DECK_Y-.31,-1.55),(.51,DECK_Y-.31,-.18),.067,32)
    tube_between(w,'steel',(.51,DECK_Y-.31,-1.60),(.51,DECK_Y-.31,-1.53),.084,32)
    tube_between(w,'silver',(.51,DECK_Y-.31,-.18),(.51,DECK_Y-.31,1.35),.033,32)
    for z in (-1.55,1.35):
        box('blacksteel',(.51,DECK_Y-.27,z),(.22,.19,.22),.013)
        tube_between(w,'silver',(.38,DECK_Y-.31,z),(.64,DECK_Y-.31,z),.029,24)
    # Independent hose curves, clamps, fitting collars and suspension pulley leads.
    points=[(1.79,1.0,POST_Z),(1.75,1.22,POST_Z-.17),(1.63,1.60,POST_Z-.19),(1.36,DECK_Y-.30,POST_Z-.3),(.80,DECK_Y-.31,1.66),(.63,DECK_Y-.31,1.15),(.51,DECK_Y-.31,-.2)]
    for a,b in zip(points,points[1:]):tube_between(w,'rubber',a,b,.012,14)
    for x in (-1.05,1.05):
        tube_between(w,'blacksteel',(x,DECK_Y-.29,-2.32),(x,DECK_Y-.29,2.32),.007,12)
        for z in np.arange(-2.,2.1,.5):box('silver',(x,DECK_Y-.28,float(z)),(.045,.028,.035),.003)
    return {k:(np.array(v,'f4'),np.array(n,'f4'),np.array(ix,'u4'),np.array(uv,'f4')) for (_,k),(v,n,ix,uv) in w.batches.items()}


def append_parking_lifts(doc,blob,parts,placements,scale=SCALE,texture_limit=2048,*,performance=False):
    """Placements are (x, floor, z, yaw degrees). No room integration here.
    Returns preview geometry only, groups named parking. Car placement slots
    can use SLOT dimensions and the same local yaw/translation.
    """
    app=_Append(doc,blob,parts,texture_limit);app.nextid=max(app.nextid,290001)
    mats=doc.setdefault('materials',[]);src=[]
    base={'baseColorFactor':[.10,.19,.25,1.],'metallicFactor':0.,'roughnessFactor':.62}
    first={'name':'Lift original blue-grey hydraulic columns','pbrMetallicRoughness':base,
           'doubleSided':True,'extras':{'source':'https://tevy.dev/models/two-post-lift','license':'CC0-1.0'}}
    if not performance:
        for kind in ('body_color','nrm0','rough0'):
            b,sz=_source_map(kind,texture_limit);src.append(_texture(app,b,'Parking lift original '+kind,sz))
        first['pbrMetallicRoughness']={'baseColorTexture':{'index':src[0]},'metallicRoughnessTexture':{'index':src[2]},'metallicFactor':0.,'roughnessFactor':1.}
        first['normalTexture']={'index':src[1]}
    source_slots=[len(mats)];mats.append(first)
    for name,color,metal,rough in [('Lift machined chrome',(.80,.80,.78),1.,.18),('Lift hydraulic tank',(.78,.76,.70),0.,.35)]:
        source_slots.append(len(mats));mats.append({'name':name,'pbrMetallicRoughness':{'baseColorFactor':[*color,1.],'metallicFactor':metal,'roughnessFactor':rough},'doubleSided':True})
    detail_slots={}
    for key,(v,n,ix,uv) in _detail_mesh().items():
        rgb,rough,metal,emit=MATS[key];mat={'name':'Parking lift '+key,'pbrMetallicRoughness':{'baseColorFactor':[*(np.array(rgb)**2.2).tolist(),1.],'metallicFactor':metal,'roughnessFactor':rough},'doubleSided':True}
        maps=None if performance else room_maps(key)
        if maps:
            refs={}
            for k in ('diffuse','arm','normal'):
                img=Image.open(io.BytesIO(maps[k]));img.thumbnail((1024,1024));buf=io.BytesIO();img.save(buf,format='PNG');refs[k]=_texture(app,buf.getvalue(),'Parking photo metal '+k,img.size)
            mat['pbrMetallicRoughness'].update({'baseColorTexture':{'index':refs['diffuse']},'metallicRoughnessTexture':{'index':refs['arm']},'baseColorFactor':maps['base_color_factor'],'metallicFactor':maps['metallic_factor'],'roughnessFactor':maps['roughness_factor']});mat['normalTexture']={'index':refs['normal'],'scale':maps['normal_scale']};uv=room_uv(v,n,key)*1.75
        detail_slots[key]=(len(mats),None if performance else app.accessor(uv));mats.append(mat)
    for x,y,z,yaw in placements:
        R=_rotation('y',yaw);offset=np.array([x,y,z]);mesh=app.nextid;app.nextid+=1;app.groups['parking'].add(mesh)
        def emit(slot,v,n,ix,attrs,local=np.eye(3),pos=np.zeros(3)):
            vv=((v@local.T+pos)*scale@R.T+offset).astype('f4');nn=_unit(n@local.T@R.T).astype('f4');parts.append((mesh,slot,vv,nn,ix));parts.source.append((attrs,R@local))
        for zz in (-POST_Z,POST_Z):
            for xx in (-POST_X,POST_X):
                special=xx>0 and zz>0
                for side,mat,v,n,ix,uv in _hydraulic_components():
                    if side!=(1 if special else -1):continue
                    local=_rotation('y',180) if xx>0 and not special else np.eye(3)
                    attrs={'TEXCOORD_0':app.accessor(uv)} if uv is not None and not performance else {}
                    emit(source_slots[mat],v,n,ix,attrs,local,np.array([xx,0.,zz]))
        for key,(v,n,ix,uv) in _detail_mesh().items():
            slot,acc=detail_slots[key];emit(slot,v,n,ix,{'TEXCOORD_0':acc} if acc is not None else {})
    return app.finish()
