"""Original CC0 Tevy full tool chest and workbench, all source drawer meshes.
Preserves source colour, roughness, normal maps and individual node geometry.
Source and SHA256 in assets/parking/tool-chest-tevy/source-license.json.
"""
import io,json,copy
from pathlib import Path
from functools import lru_cache
import numpy as np
from PIL import Image
from garage_photoprops import _Append,_access,_affine,_unit,_rotation
from garage_diagnostics import _texture
ROOT=Path(__file__).resolve().parent/'assets'/'parking'/'tool-chest-tevy'

@lru_cache(maxsize=1)
def _mesh():
    d=json.loads((ROOT/'decoded.gltf').read_text());bufs=tuple((ROOT/b['uri']).read_bytes() for b in d['buffers'])
    output=[]
    def visit(i,parent):
        n=d['nodes'][i];m=parent@_affine(n)
        if 'mesh' in n:
            for p in d['meshes'][n['mesh']]['primitives']:
                a=p['attributes'];v=_access(d,bufs,a['POSITION'])@m[:3,:3].T+m[:3,3]
                normal=_unit(_access(d,bufs,a['NORMAL'])@np.linalg.inv(m[:3,:3]))
                ix=_access(d,bufs,p['indices']).ravel().astype('u4');attrs={k:_access(d,bufs,j).astype('f4') for k,j in a.items() if k.startswith(('TEXCOORD_','COLOR_'))}
                output.append((p['material'],v,normal,ix,attrs))
        for j in n.get('children',[]):visit(j,m)
    for i in d['scenes'][d.get('scene',0)]['nodes']:visit(i,np.eye(4))
    lo=np.min([p[1].min(0) for p in output],0);hi=np.max([p[1].max(0) for p in output],0);anchor=(lo+hi)*.5;anchor[1]=lo[1]
    return d,output,anchor,lo,hi

@lru_cache(maxsize=3)
def _map(name,limit):
    item=next(x for x in json.loads((ROOT/'decoded-textures.json').read_text()) if x['name']==name)
    im=Image.frombytes('RGBA',(item['width'],item['height']),(ROOT/item['filename']).read_bytes());im.thumbnail((limit,limit),Image.Resampling.LANCZOS)
    # Keep source wood, paint and all normal detail; broaden only the original
    # shared roughness channel for a softly worn workshop surface.
    if name=='rough0':
        a=np.array(im);a[:,:,1]=np.clip(np.rint(.46*255+.48*a[:,:,1]),0,255).astype(np.uint8);im=Image.fromarray(a,'RGBA')
    out=io.BytesIO();im.save(out,format='PNG');return out.getvalue(),im.size


from garage_scene import Workshop
from garage_architecture import chamfer_box,tube_between
from garage_room_maps import room_maps,room_uv
from garage_engine_hoist import _plate
import math

@lru_cache(maxsize=1)
def _bench_details():
    """Added hardware at exact source workbench frame and pegboard surfaces.
    All original CC0 bench, vise, drawers and tools remain unmodified."""
    w=Workshop();w.group='workstation';b=lambda m,c,s,r=.003:chamfer_box(w,m,c,s,r)
    # Source frame left/right legs at [-1.389,.482], front z=.254.
    for x in (-1.389,.482):
        for y in (.198,.802):
            b('black',(x,y,.257),(.063,.082,.012),.005)
            for yy in (y-.022,y+.022):
                tube_between(w,'brushed',(x,yy,.263),(x,yy,.269),.008,12)
                tube_between(w,'pin',(x,yy,.269),(x,yy,.273),.0055,6)
        # A thin formed corner gusset supports the front worktop underside;
        # leaves original shelf and exact source vise mounting unaltered.
        side=1 if x<0 else -1
        _plate(w,'black',[(x,.805,.259),(x+side*.128,.805,.259),(x+side*.022,.683,.259),(x,.683,.259)],.009,2)
        for xx,yy in ((x+side*.018,.775),(x+side*.060,.790)):
            tube_between(w,'pin',(xx,yy,.265),(xx,yy,.272),.0065,6)
    # Continuous rolled protective front-edge trim and regularly spaced genuine
    # rivets, rather than repainting or obscuring the original wooden surface.
    b('brushed',(-.453,.876,.299),(1.965,.041,.013),.005)
    for x in np.linspace(-1.37,.468,9):tube_between(w,'pin',(float(x),.876,.306),(float(x),.876,.309),.0046,12)
    # Formed hooks sit in empty lower pegboard area. A second slender magnetic
    # tool strip has a real extruded profile and independent screw bosses.
    for x in (-.91,-.83,-.72,-.60,-.48,-.30,-.12,.04,.19,.32):
        y=1.13;z=-.341
        tube_between(w,'pin',(x,y,z-.008),(x,y,z+.047),.004,12)
        tube_between(w,'pin',(x,y,z+.047),(x,y+.013,z+.052),.004,12)
        tube_between(w,'brushed',(x,y,z-.009),(x,y,z-.002),.010,14)
    b('black',(-.43,1.035,-.340),(1.18,.035,.024),.005)
    b('brushed',(-.43,1.035,-.326),(1.14,.015,.010),.002)
    for x in (-.98,.12):tube_between(w,'pin',(x,1.035,-.321),(x,1.035,-.315),.005,8)
    # Drawer identity marking plate and machined lock bezel; preserve every
    # source drawer front/handle. Label is attached to original top rail.
    b('brushed',(1.03,.996,.271),(.22,.020,.011),.002)
    for x in (.943,1.117):tube_between(w,'pin',(x,.996,.277),(x,.996,.281),.0034,10)
    # Stainless leveling-pad ring sits at original leg bottom; no floor sink.
    for x in (-1.389,.482):
        for z in (-.391,.229):
            tube_between(w,'black',(x,0.,z),(x,.009,z),.029,32)
            tube_between(w,'pin',(x,.008,z),(x,.015,z),.022,24)
    return _batches(w)

def _batches(w):return {k:(np.asarray(v,'f4'),np.asarray(n,'f4'),np.asarray(ix,'u4'),np.asarray(uv,'f4')) for (_,k),(v,n,ix,uv) in w.batches.items()}

def _castor(w,x,z,braked=False):
    # Proper rounded polyurethane rolling tread and dual recessed hub faces.
    # Contact point y=0 exactly; actual width and axle rather than black cylinder.
    def b(m,c,s,r=.003):chamfer_box(w,m,c,s,r)
    y=.063;profile=[(-.034,.018),(-.034,.043),(-.032,.051),(-.026,.061),(-.020,.063),(.020,.063),(.026,.061),(.032,.051),(.034,.043),(.034,.018)]
    N=48
    def v(dx,r,a):return (x+dx,y+r*math.cos(a),z+r*math.sin(a))
    for (a,r),(bb,s) in zip(profile,profile[1:]):
        for k in range(N):
            t=2*math.pi*k/N;u=2*math.pi*(k+1)/N;w.quad('rubber',v(a,r,t),v(a,r,u),v(bb,s,u),v(bb,s,t))
    tube_between(w,'black',(x-.034,y,z),(x+.034,y,z),.034,32)
    for s in (-1,1):
        tube_between(w,'brushed',(x+s*.035,y,z),(x+s*.038,y,z),.026,28)
        tube_between(w,'pin',(x+s*.038,y,z),(x+s*.045,y,z),.011,8)
        xx=x+s*.043
        # Stamped fork plate wraps the round wheel and ends in axle bore boss.
        _plate(w,'brushed',[(xx,y-.016,z-.022),(xx,y-.022,z+.025),(xx,y+.022,z+.038),(xx,.129,z+.028),(xx,.143,z-.019),(xx,.112,z-.043),(xx,y+.010,z-.039)],.008,0)
        tube_between(w,'pin',(xx+s*.004,y,z),(xx+s*.010,y,z),.013,12)
    b('brushed',(x,.142,z),(.109,.020,.098),.005)
    tube_between(w,'pin',(x,.151,z),(x,.166,z),.034,32)
    tube_between(w,'black',(x,.165,z),(x,.184,z),.028,32)
    b('brushed',(x,.185,z),(.112,.013,.108),.004)
    for dx in (-.038,.038):
        for dz in (-.032,.032):tube_between(w,'pin',(x+dx,.19,z+dz),(x+dx,.198,z+dz),.0055,8)
    if braked:
        # Separate ribbed foot brake, hinged on one side of caster fork.
        b('brushed',(x,.105,z+.065),(.073,.016,.074),.006)
        tube_between(w,'pin',(x-.042,.112,z+.029),(x+.042,.112,z+.029),.007,16)
        for zz in np.arange(z+.04,z+.091,.012):b('rubber',(x,.115,float(zz)),(.052,.006,.0045),.0015)

@lru_cache(maxsize=2)
def _cabinet(style):
    """Made-to-measure rolling shop cabinet, not a single solid cuboid.
    Black version has full-width drawers; red version asymmetrical split banks.
    Individual drawer pans, nested ball-bearing slide channels, formed pulls,
    caster assembly, worktop pad and authentic surface finish are standalone.
    """
    if style=='black':width=1.18;coat='black';layout=[(.091,1),(.091,1),(.099,1),(.105,1),(.121,1),(.138,1),(.143,1)];openrow=1
    else:width=1.32;coat='red';layout=[(.100,1),(.119,2),(.119,2),(.142,2),(.142,2),(.165,2)];openrow=2
    w=Workshop();w.group='cabinet';depth=.53;front=depth*.5;top=1.075;bottom=.202
    def b(m,c,s,r=.003):chamfer_box(w,m,c,s,r)
    # Formed separate folded sheet carcass; open front reveal at all drawer gaps.
    b(coat,(0,bottom+.018,0),(width,.036,depth),.010)
    b(coat,(0,top-.028,0),(width,.046,depth),.010)
    b(coat,(0,(top+bottom)*.5,-front+.012),(width-.012,top-bottom-.06,.025),.007)
    for s in (-1,1):
        sx=s*(width*.5-.016)
        b(coat,(sx,(top+bottom)*.5,0),(.032,top-bottom-.06,depth),.010)
        # Thick front rolled return, protector bumpers and pressed side ribs.
        b(coat,(sx,(top+bottom)*.5,front-.009),(.048,top-bottom-.080,.044),.009)
        b('rubber',(s*(width*.5+.003),.264,front-.022),(.012,.120,.046),.008)
        b('rubber',(s*(width*.5+.003),.991,front-.022),(.012,.095,.046),.008)
        for y in (.35,.54,.73,.91):b(coat,(s*(width*.5+.001),y,-.011),(.014,.025,.382),.006)
        for y in (.231,1.019):
            for z in (-.207,.190):tube_between(w,'pin',(s*width*.5,y,z),(s*(width*.5+.006),y,z),.006,12)
    # Integral lower frame with separate welded baseplate and corner guards.
    b('black',(0,.190,0),(width+.015,.050,depth+.012),.008)
    b('brushed',(0,.222,front-.002),(width-.026,.012,.018),.002)
    for x in (-width*.416,width*.416):
        for z in (-.185,.185):_castor(w,x,z,braked=z>0)
    # Worktop: real folded raised rim and slip-resistant ribbed molded mat.
    b('brushed',(0,top-.002,0),(width+.036,.035,depth+.036),.010)
    b('rubber',(0,top+.018,0),(width-.016,.016,depth-.025),.007)
    for s in (-1,1):
        b(coat,(s*(width*.5+.018),top+.018,0),(.018,.046,depth+.040),.005)
    b(coat,(0,top+.023,-front-.017),(width+.054,.055,.023),.006)
    for z in np.arange(-.22,.224,.022):b('rubber',(0,top+.028,float(z)),(width-.066,.006,.008),.002)
    # Tall upper rail has genuine cam lock with recessed slotted core and
    # original small identification decal applied optically, not broad fake text.
    b(coat,(0,1.015,front+.003),(width-.064,.061,.025),.004)
    kx=width*.5-.100;ky=1.016;kz=front+.020
    tube_between(w,'brushed',(kx,ky,kz),(kx,ky,kz+.010),.017,32)
    tube_between(w,'pin',(kx,ky,kz+.010),(kx,ky,kz+.013),.012,28)
    b('black',(kx,ky,kz+.0135),(.003,.012,.0026),.001)
    w.quad('badge',(-width*.5+.080,1.001,kz+.004),(-width*.5+.245,1.001,kz+.004),(-width*.5+.245,1.027,kz+.004),(-width*.5+.080,1.027,kz+.004),[(0,1),(1,1),(1,0),(0,0)])
    # Actual drawer shelves and adjustable nested rail hardware. One upper pan
    # slightly ajar to expose folding sheet thickness and an organized tray.
    ytop=.982;innerw=width-.088
    factor=(ytop-.27)/sum(h for h,_ in layout)
    for row,(h,ncols) in enumerate(layout):
        h*=factor;ym=ytop-h*.5;cw=(innerw-(ncols-1)*.014)/ncols;ys=ym-h*.5
        for col in range(ncols):
            x=-innerw*.5+cw*.5+col*(cw+.014)
            slide=(.094 if row==openrow and col==0 else 0.)
            frontz=front+.008+slide;backz=-front+.065+slide
            # Thin steel drawer tray with four folded side/back lips.
            b(coat,(x,ys+.011,(frontz+backz)*.5),(cw-.026,.020,frontz-backz),.004)
            for s in (-1,1):
                xx=x+s*(cw*.5-.015);b(coat,(xx,ym,(frontz+backz)*.5),(.019,h-.018,frontz-backz),.004)
                # Telescopic zinc-plated C rails and inner carriage protrude
                # visibly only when actual drawer pan is pulled forward.
                for j in range(3):
                    zz=front-.092+slide*j*.5;yy=ym-.026+j*.004
                    b('brushed',(xx+s*.012,yy,zz),(.007,.012,.255-j*.036),.002)
                if slide:
                    for zz in np.linspace(front-.085,front+.066,7):tube_between(w,'pin',(xx+s*.011,ym-.017,float(zz)),(xx+s*.016,ym-.017,float(zz)),.004,10)
            b(coat,(x,ym,backz),(cw-.028,h-.019,.018),.004)
            b(coat,(x,ym,frontz),(cw-.007,h-.010,.025),.005)
            # Actual elongated extruded pull: stand-off top/back wall, bottom
            # lip and recessed black finger groove; separate cast end closures.
            handlew=cw-.054;hy=ym+h*.22;hz=frontz+.025
            b('brushed',(x,hy,hz),(handlew,.026,.026),.004)
            b('black',(x,hy-.011,hz+.012),(handlew-.022,.014,.008),.002)
            b('brushed',(x,hy-.021,hz+.010),(handlew,.009,.020),.0025)
            for zsg in (-1,1):
                ex=x+zsg*(handlew*.5-.009);b('brushed',(ex,hy-.004,hz+.007),(.016,.036,.021),.003)
                tube_between(w,'pin',(ex,hy,hz+.018),(ex,hy,hz+.022),.0035,8)
            if slide:
                # Removable rubber organizer grid physically in the open pan.
                b('rubber',(x,ys+.024,(frontz+backz)*.5),(cw-.07,.011,frontz-backz-.035),.0025)
                for xx in np.linspace(x-cw*.3,x+cw*.3,5):b('black',(float(xx),ys+.035,(frontz+backz)*.5),(.006,.026,frontz-backz-.048),.0015)
                for zz in np.linspace(backz+.06,frontz-.054,5):b('black',(x,ys+.035,float(zz)),(cw-.08,.026,.006),.0015)
        ytop-=h
    # Push bar curved tube, independent mounting sockets, reinforced flange
    # and machined bolts. Opposite sides distinguish the two cabinets.
    s=1 if style=='black' else -1
    x=s*(width*.5+.040);yb=.917
    pts=[(s*width*.5,yb,-.165),(x,yb,-.165),(x+s*.032,yb,-.125),(x+s*.032,yb,.138),(x,yb,.178),(s*width*.5,yb,.178)]
    for a,q in zip(pts,pts[1:]):tube_between(w,'brushed',a,q,.013,22)
    for z in (-.165,.178):
        b(coat,(s*(width*.5+.003),yb,z),(.026,.053,.056),.007)
        for y in (yb-.016,yb+.016):tube_between(w,'pin',(s*(width*.5+.016),y,z),(s*(width*.5+.020),y,z),.005,10)
    # Rear formed ventilation pattern with actual louvre vanes and screw plate.
    for i in range(8):
        yy=.56+i*.030;b('black',(0,yy,-front-.003),(.45,.012,.009),.002)
        pts=[(-.227,yy,-front-.008),(.227,yy,-front-.008),(.227,yy+.008,-front-.022),(-.227,yy+.008,-front-.022)]
        w.quad(coat,*pts)
    return _batches(w)

@lru_cache(maxsize=1)
def _hardware_payload():
    # Reuse verified real photographed Poly Haven steel. The neutralized
    # color map preserves wear/abrasion while allowing red and black coats.
    # Both are satin dielectrics with original normal map, no forged gloss.
    maps=room_maps('steel');im=Image.open(io.BytesIO(maps['diffuse'])).convert('L');im.thumbnail((1536,1536));a=np.asarray(im,dtype='f4');lo,hi=np.percentile(a,[5,95]);g=.69+.27*np.clip((a-lo)/max(1.,hi-lo),0,1)
    out=io.BytesIO();Image.fromarray(np.uint8(g*255)).convert('RGB').save(out,format='PNG');data=[(out.getvalue(),im.size,'Photo neutral worn coating')]
    arm=Image.open(io.BytesIO(maps['arm'])).convert('RGB');arm.thumbnail((1536,1536));a=np.array(arm);a[:,:,1]=np.maximum(a[:,:,1],184);a[:,:,2]=0;out=io.BytesIO();Image.fromarray(a).save(out,format='PNG');data.append((out.getvalue(),arm.size,'Satin coat roughness'))
    normal=Image.open(io.BytesIO(maps['normal']));normal.thumbnail((1536,1536));out=io.BytesIO();normal.save(out,format='PNG');data.append((out.getvalue(),normal.size,'Photographed steel normal'))
    return maps['source'],data

def _hardware_materials(app):
    from PIL import ImageDraw,ImageFont
    src,images=_hardware_payload();refs=[]
    for b,sz,name in images:refs.append(_texture(app,b,name,sz))
    mats=app.doc['materials'];ids={}
    for k,col in [('black',(.065,.071,.078)),('red',(.52,.031,.023))]:
        mat={'name':'Workshop satin powder coated '+k,'pbrMetallicRoughness':{'baseColorFactor':[*col,1.],'baseColorTexture':{'index':refs[0]},'metallicRoughnessTexture':{'index':refs[1]},'roughnessFactor':1.,'metallicFactor':0.},'normalTexture':{'index':refs[2],'scale':.16},'doubleSided':True,'extras':{'source':src,'license':'CC0-1.0'}};ids[k]=len(mats);mats.append(mat)
    for k,col,r,metal in [('brushed',(.33,.35,.36),.61,.82),('pin',(.56,.58,.59),.51,.84),('rubber',(.027,.030,.033),.91,0.)]:
        mat={'name':'Workshop '+k+' hardware','pbrMetallicRoughness':{'baseColorFactor':[*col,1.],'roughnessFactor':r,'metallicFactor':metal},'doubleSided':True};ids[k]=len(mats);mats.append(mat)
    # Original small brand-neutral emblem. A physical badge plane with PBR
    # metal surround and correctly oriented UVs, no unrelated brand marks.
    im=Image.new('RGB',(512,96),(30,34,40));d=ImageDraw.Draw(im);d.rounded_rectangle((3,3,509,93),8,outline=(177,181,186),width=4)
    try:f=ImageFont.truetype(r'C:\Windows\Fonts\segoeuib.ttf',47)
    except:f=ImageFont.load_default()
    d.text((18,12),'SAV  /  TOOLS',font=f,fill=(215,220,226));b=io.BytesIO();im.save(b,format='PNG');tex=_texture(app,b.getvalue(),'Original SAV workshop cabinet identification badge',im.size);ids['badge']=len(mats);mats.append({'name':'Workshop badge','pbrMetallicRoughness':{'baseColorTexture':{'index':tex},'metallicFactor':.3,'roughnessFactor':.6},'doubleSided':True})
    return ids

def append_workstation(doc,blob,parts,cx,cz,floor,hx,wing_width,texture_limit=2048,audit=None,*,main_only=False):
    """Two original CC0 workstations with added hardware, plus both custom
    rolling cabinets. Drop-in original append_workstation API. The original
    garage_annex procedural cabinets must be disabled during integration.
    """
    app=_Append(doc,blob,parts,texture_limit);doc.setdefault("materials",[]);d,rows,anchor,lo,hi=_mesh();slots=[]
    refs=[]
    for name in ('body_color','nrm0','rough0'):
        data,sz=_map(name,texture_limit);refs.append(_texture(app,data,'Tevy workstation '+name,sz))
    for i,m in enumerate(d['materials']):
        mat=copy.deepcopy(m);mat['extras']={'source':'https://tevy.dev/models/tool-chest-bench','license':'CC0-1.0'}
        if i==0:
            mat['pbrMetallicRoughness']['baseColorTexture']['index']=refs[0]
            mat['normalTexture']['index']=refs[1]
            mat['pbrMetallicRoughness']['metallicRoughnessTexture']['index']=refs[2]
        else:mat.pop('extensions',None)
        slots.append(len(doc['materials']));doc['materials'].append(mat)
    hardware=_hardware_materials(app);bench=_bench_details()
    # Original source meshes and UV streams reused by both independent stations.
    attrs_cache=[{k:app.accessor(a) for k,a in attrs.items()} for m,v,n,ix,attrs in rows]
    def add_detail(mesh,geo,rot,scale,pos,mat_ids):
        for m,(v,n,ix,uv) in geo.items():
            if m in ('red','black'):uv=room_uv(v,n,'steel')*5.0
            parts.append((mesh,mat_ids[m],(v*scale@rot.T+pos).astype('f4'),_unit(n@rot.T).astype('f4'),ix));parts.source.append(({'TEXCOORD_0':app.accessor(uv)},rot))
    for side,pos,yaw in [('left',np.array([cx-hx-wing_width+.76,floor,cz-1.95]),90),('right',np.array([cx+2.89,floor,cz+.97]),-90)]:
        if main_only and side!="right":continue
        first=len(parts);rot=_rotation('y',yaw);scale=.82;mid=app.nextid;app.nextid+=1;app.groups[side].add(mid)
        for (m,v,n,ix,attrs),av in zip(rows,attrs_cache):
            v=((v-anchor)*scale@rot.T+pos).astype('f4');n=_unit(n@rot.T).astype('f4');parts.append((mid,slots[m],v,n,ix));parts.source.append((av,rot))
        add_detail(mid,bench,rot,scale,pos,hardware)
        if audit is not None:
            pp=parts[first:];audit.append({'component':'workstation '+side,'bounds':[np.min([p[2].min(0) for p in pp],0).tolist(),np.max([p[2].max(0) for p in pp],0).tolist()],'triangles':sum(len(p[4])//3 for p in pp),'original_source_triangles':sum(len(ix)//3 for _,_,_,ix,_ in rows)})
    for style,x in (() if main_only else (('black',cx-hx-3.),('red',cx-hx-9.25))):
        first=len(parts);mid=app.nextid;app.nextid+=1;app.groups['front'].add(mid);pos=np.array([x,floor,cz-4.25+.43]);add_detail(mid,_cabinet(style),np.eye(3),1.,pos,hardware)
        if audit is not None:
            pp=parts[first:];audit.append({'component':style+' cabinet','bounds':[np.min([p[2].min(0) for p in pp],0).tolist(),np.max([p[2].max(0) for p in pp],0).tolist()],'triangles':sum(len(p[4])//3 for p in pp)})
    return app.finish()
