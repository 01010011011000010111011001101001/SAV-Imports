"""LG showroom displays with exact housing, physical mount and native aspect."""
from functools import lru_cache
from pathlib import Path
import io
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from garage_photoprops import _Append, _rotation, _unit, source_asset
from garage_diagnostics import _texture, current_car_scan, current_diagnostic_payload
from garage_scene import Workshop
from garage_architecture import chamfer_box,tube_between

OLED="lg_tv_oled77g6wua"
CURVED="lg_monitor_45gx950a"
LAPTOP="lg_laptop_16z90tl"
MODELS={"oled":OLED,"curved":CURVED,"laptop":LAPTOP,"flat":"lg_monitor_27gx790a"}
BANK_LABELS=("Geometry","Alignment","Body shell","Inspection")
_ASPECTS={OLED:1.7722841511816594,CURVED:21/9,LAPTOP:16/10}
_BG=(12,18,27)

@lru_cache(maxsize=8)
def _font(size,bold=False):
    return ImageFont.truetype(r"C:\Windows\Fonts\segoeui"+("b" if bold else "")+".ttf",int(size))

def _fit(image,w,h):
    q=image.copy()
    q.thumbnail((int(w),int(h)),Image.Resampling.LANCZOS)
    return q

def _panel(dst,img,rect,title,detail=None):
    d=ImageDraw.Draw(dst);x0,y0,x1,y1=map(int,rect)
    d.rounded_rectangle((x0,y0,x1,y1),radius=12,fill=(19,29,41),outline=(43,60,77),width=2)
    d.text((x0+23,y0+16),title,font=_font(30,True),fill=(226,234,240))
    if detail:d.text((x0+24,y0+57),detail,font=_font(20),fill=(132,170,195))
    if img is not None:
        q=_fit(img,x1-x0-46,y1-y0-97)
        dst.paste(q,(x0+(x1-x0-q.width)//2,y0+77+(y1-y0-97-q.height)//2),q if q.mode=="RGBA" else None)
        # source projections are generated from the imported/fit mesh,
        # and fit() never stretches them to the viewport.

def _laptop_workflow(canvas,scan):
    """Parts and import queue, deliberately not another scope/diagram."""
    d=ImageDraw.Draw(canvas);W,H=canvas.size
    bg=(22,18,29);rail=(34,25,47);paper=(44,35,58);accent=(222,180,255)
    d.rectangle((0,0,W,H),fill=bg);d.rectangle((0,0,297,H),fill=rail)
    d.text((29,34),"SAV",font=_font(57,True),fill=accent)
    d.text((29,105),"WORKSHOP DESK",font=_font(25,True),fill=(194,181,210))
    for j,item in enumerate(('Import review','Parts inventory','Material slots','Fit notes')):
        y=201+j*74
        if not j:d.rounded_rectangle((17,y-10,280,y+49),radius=8,fill=(88,52,114))
        d.text((30,y),item,font=_font(29,not j),fill=(245,233,255) if not j else (176,160,191))
    d.text((29,H-75),"LOCAL  /  PREVIEW",font=_font(23,True),fill=(180,151,207))
    d.text((334,33),"Import review",font=_font(62,True),fill=(249,239,255))
    d.text((338,116),"PARTS INVENTORY   /   CURRENT FIT SESSION",font=_font(24,True),fill=accent)
    badge=(W-359,60,W-35,116)
    d.rounded_rectangle(badge,radius=11,fill=(74,48,94))
    d.text((W-197,88),"FIT "+scan["key"][:10].upper() if scan else "NO ACTIVE MODEL",
           anchor="mm",font=_font(24,True),fill=accent)
    count=lambda key: f"{scan[key]:,}" if scan and key in scan else "—"
    cells=(("INDEXED TRIANGLES",count("triangles")),("MATERIAL SLOTS",count("materials")))
    for i,(caption,val) in enumerate(cells):
        x=334+i*534
        d.rounded_rectangle((x,184,x+500,321),radius=12,fill=paper)
        d.text((x+23,203),caption,font=_font(25,True),fill=(200,176,220))
        d.text((x+22,235),val,font=_font(56,True),fill=(247,235,253))
    d.text((337,366),"Inspection checklist",font=_font(39,True),fill=(247,235,253))
    rows=(("Read mesh index","FOUND" if scan else "WAITING"),
          ("Count material slots","COUNTED" if scan and "materials" in scan else "WAITING"),
          ("Review wheel and body fit","MANUAL CHECK"),
          ("Approve application","NOT SUBMITTED"))
    for i,(caption,status) in enumerate(rows):
        y=447+i*83;done=status in ("FOUND","COUNTED")
        d.rounded_rectangle((334,y,1405,y+69),radius=9,fill=paper)
        d.rectangle((356,y+24,375,y+43),outline=(175,219,192) if done else (220,188,126),width=3)
        if done:d.line((360,y+32,365,y+37,373,y+27),fill=(175,219,192),width=3)
        d.text((395,y+16),caption,font=_font(29),fill=(240,226,249))
        d.text((1379,y+36),status,anchor="rm",font=_font(22,True),fill=(175,219,192) if done else (235,199,137))
    d.text((337,824),"Preview data only. Manual checks and approval are not inferred.",font=_font(22),fill=(184,167,204))

def _payload(label,key,scan):
    W=2048 if key!=LAPTOP else 1440;H=round(W/_ASPECTS[key])
    canvas=Image.new("RGB",(W,H),_BG)
    if key==LAPTOP:
        _laptop_workflow(canvas,scan)
    elif key==OLED and label in ("Geometry","Alignment"):
        img,_=current_diagnostic_payload(1 if label=="Geometry" else 2,scan,W)
        with Image.open(io.BytesIO(img)) as src:q=_fit(src,W,H)
        canvas.paste(q,((W-q.width)//2,(H-q.height)//2))
    else:
        d=ImageDraw.Draw(canvas)
        d.rectangle((0,0,W,110),fill=(16,27,41))
        d.text((35,22),"SAV  /  IMPORTED VEHICLE",font=_font(44,True),fill=(235,246,255))
        d.text((W-43,26),label.upper(),anchor="ra",font=_font(35,True),fill=(71,210,225))
        d.text((38,76),"Current fitted model  •  geometry inspection",font=_font(20),fill=(137,176,199))
        margin=35;gap=25;end=H-85
        side,top=(scan.get("side"),scan.get("top")) if scan else (None,None)
        if key==CURVED:
            # Dedicated ultrawide layout, not a stretched 1920x1080 image.
            a=round(W*.49);b=round(W*.80)
            left=side if label=="Workshop / fit" else top
            right=top if label=="Workshop / fit" else side
            _panel(canvas,left,(margin,138,a-gap,end),"Body projection","Actual source mesh")
            _panel(canvas,right,(a,138,b-gap,end),"Complementary view","Current mesh, original aspect")
            _panel(canvas,None,(b,138,W-margin,end),"Fit data")
            stats=ImageDraw.Draw(canvas)
            for i,(name,val) in enumerate((("TRIANGLES",f"{scan['triangles']:,}" if scan else "—"),("MATERIALS",str(scan["materials"]) if scan and "materials" in scan else "—"),("AXES",scan.get("axes","—") if scan else "—"),("MODE","MESH SCAN"))):
                y=223+i*126
                stats.text((b+24,y),name,font=_font(24,True),fill=(122,163,192))
                stats.text((b+24,y+40),val,font=_font(41,True),fill=(222,238,250))
        else:
            left=top if label in ("Body shell",) else side
            right=side if left is top else top
            split=int(W*.56)
            _panel(canvas,left,(margin,138,split-gap,end),"Source projection","Orthographic, measured from current preview")
            _panel(canvas,right,(split,138,W-margin,end),"Confirmation view","Uses indexed imported mesh geometry")
        d=ImageDraw.Draw(canvas)
        footer="Virtual workshop diagnostic  /  no live game or manufacturer telemetry"
        d.line((35,H-65,W-35,H-65),fill=(51,75,99),width=2)
        d.text((35,H-50),footer,font=_font(23),fill=(139,165,185))
        if scan:d.text((W-35,H-50),"FIT "+scan["key"][:10].upper(),anchor="ra",font=_font(23,True),fill=(97,214,202))
    f=io.BytesIO();canvas.save(f,format="PNG",compress_level=3)
    return f.getvalue(),canvas.size

def _screen_slot(app,key,label,scan):
    data,size=_payload(label,key,scan)
    ref=_texture(app,data,"SAV imported car / "+label,size)
    mats=app.doc.setdefault("materials",[]);idx=len(mats)
    mats.append({"name":("OLED active screen / " if key==OLED else "LG active screen / ")+label,
            "pbrMetallicRoughness":{"baseColorTexture":{"index":ref},"baseColorFactor":[.065,.065,.065,1.],"roughnessFactor":.68,"metallicFactor":0.},
            "emissiveTexture":{"index":ref},"emissiveFactor":[1.,1.,1.],
            "extensions":{"KHR_materials_unlit":{},"KHR_materials_emissive_strength":{"emissiveStrength":1.48}},
            "doubleSided":True,"extras":{"model":key,"fitScan":scan["key"] if scan else None,"data":"Recomputed from current fitted mesh. No simulated live game telemetry.","resolution":list(size),"aspect":_ASPECTS[key]}})
    if scan:
        from garage_scan_motion import layout_for
        layout=layout_for(key,label)
        if layout:
            mats[idx]["extras"]["motionLayout"]=layout
            app.doc["images"][app.doc["textures"][ref]["source"]]["extras"]["motionLayout"]=layout
    return idx,size

def _instance(app,key,label,group,R,scale,delta,scan,proof=None):
    asset,prims=app.prepared(key)
    mi,size=_screen_slot(app,key,label,scan)
    mid=app.nextid;app.nextid+=1;app.groups[group].add(mid)
    seen=[];screen_v=None
    for p,slot,attrs in prims:
        is_screen=asset.doc["materials"][p.mat].get("extras",{}).get("liveScreen",False)
        xyz=(p.xyz@R.T*scale+delta).astype("<f4")
        normal=_unit(p.normal@R.T).astype("<f4")
        app.parts.append((mid,mi if is_screen else slot,xyz,normal,p.index))
        app.parts.source.append((attrs,R))
        seen.append(xyz)
        if is_screen: screen_v=xyz
    assert screen_v is not None
    if proof is not None:
        v=np.concatenate(seen,axis=0)
        proof.update({"model":key,"screen":label,"min":v.min(0).tolist(),"max":v.max(0).tolist(),
                "active_min":screen_v.min(0).tolist(),"active_max":screen_v.max(0).tolist(),
                "fit_scan":scan["key"] if scan else None,"image_size":size,"material_id":mi,"drawable_id":mid})
    return mid

def _bank(hz,width,height):
    """Keep both full-size TVs centered above the green diagnostic cart."""
    center=-hz*.26
    bottom=.915;ygap=.016
    edge=width*.5
    # Bay between main right-wall columns at -hz/2 and zero.
    if center-edge<=-hz*.5+.075 or center+edge>=-.075 or bottom+2*height+ygap>3.10:
        raise ValueError("Full-size OLED stack exceeds the diagnostic cart wall bay")
    return 2,center,bottom,1.,.115,ygap
def append_oled_diagnostics(doc,blob,parts,cx,cz,floor,hx,hz,audit=None):
    scan=current_car_scan(parts,doc)
    app=_Append(doc,blob,parts,2048);app.nextid=max(282001,app.nextid)
    ext=np.ptp(np.concatenate([p.xyz for p in source_asset(OLED).prims],axis=0),axis=0)
    count,zc,bottom,scale,gap,vertical=_bank(hz,ext[0],ext[1])
    beam_face=cx+hx-.234;screenback=beam_face-.027
    R=_rotation("y",-90)
    m=len(doc.setdefault("materials",[]));doc["materials"].append({"name":"OLED load rail and wall flange brackets","pbrMetallicRoughness":{"baseColorFactor":[.063,.071,.080,1],"metallicFactor":.65,"roughnessFactor":.69},"doubleSided":True})
    bolt=len(doc["materials"]);doc["materials"].append({"name":"OLED VESA zinc bolts and spacers","pbrMetallicRoughness":{"baseColorFactor":[.30,.33,.35,1],"metallicFactor":.82,"roughnessFactor":.53},"doubleSided":True})
    for k in range(count):
        row=k//2 if count==4 else k
        col=k%2 if count==4 else 0
        zz=cz+zc+((col-.5)*(ext[0]*scale+gap) if count==4 else 0)
        yy=floor+bottom+(1-row)*(ext[1]*scale+vertical)
        label=BANK_LABELS[k]
        desc={}
        mid=_instance(app,OLED,label,"right",R,scale,np.array([screenback,yy,zz]),scan,desc)
        anchor=zz+.40;mount=Workshop()
        wallface=cx+hx-.035
        plate_z=zz-.46
        rail_x=screenback+.008
        center_y=yy+.466
        # Recognizable low-profile VESA arrangement: shaped wall plates,
        # exposed offset tubes, two crossbars and two TV-side vertical rails.
        for x,z,height in ((wallface,anchor,.335),(wallface,plate_z,.335)):
            chamfer_box(mount,"bracket",(x-.009,center_y,z),(.023,height,.144),.006)
            for y in (yy+.337,yy+.594):
                tube_between(mount,"bolt",(x-.021,y,z),(x-.030,y,z),.014,6)
                tube_between(mount,"bracket",(rail_x+.009,y,z),(x-.018,y,z),.013,12)
                tube_between(mount,"bolt",(rail_x-.012,y,z),(rail_x+.016,y,z),.016,12)
        for y in (yy+.337,yy+.594):
            chamfer_box(mount,"bracket",(rail_x,y,(anchor+plate_z)*.5),(.026,.042,abs(anchor-plate_z)+.10),.006)
            for z in (zz-.221,zz+.221):
                tube_between(mount,"bolt",(rail_x-.016,y,z),(rail_x-.023,y,z),.010,6)
        for z in (zz-.221,zz+.221):
            chamfer_box(mount,"bracket",(screenback+.004,center_y,z),(.018,.385,.055),.004)
            for dy in (-.161,.161):
                tube_between(mount,"bolt",(screenback+.015,center_y+dy,z),(screenback+.022,center_y+dy,z),.009,6)
        for (_,kind),(v,n,ix,uv) in mount.batches.items():
            parts.append((mid,bolt if kind=="bolt" else m,np.asarray(v,dtype="<f4"),np.asarray(n,dtype="<f4"),np.asarray(ix,dtype="<u4")))
            parts.source.append(({},np.eye(3)))
        desc.update({"beam_mount_x":beam_face,"beam_mount_z":anchor,"casing_beam_clearance":beam_face-desc["max"][0],"layout":"2x2" if count==4 else "2x1 stacked"})
        if audit is not None:audit.append(desc)
    return app.finish()

@lru_cache(maxsize=1)
def _bench_geometry():
    """Source tabletop/support polygon and per-triangle obstacle extrema."""
    from garage_workstation import _mesh,_bench_details
    _,rows,anchor,_,_=_mesh()
    tri=[(v-anchor)[ix.reshape(-1,3)] for _,v,_,ix,_ in rows]
    tri.extend(np.asarray(v)[np.asarray(ix).reshape(-1,3)] for v,n,ix,uv in _bench_details().values())
    t=np.concatenate(tri)
    vmin=t.min(1);vmax=t.max(1)
    top=.90092426
    keep=(vmax[:,1]>top+.007)&(vmin[:,1]<1.75)
    return top,vmin[keep],vmax[keep]

@lru_cache(maxsize=8)
def _model_shell(key,scale,yaw):
    asset=source_asset(key)
    R=_rotation("y",yaw)
    tri=np.concatenate([(p.xyz@R.T*scale/.82)[p.index.reshape(-1,3)] for p in asset.prims])
    vmin=tri.min(1);vmax=tri.max(1)
    ground=np.concatenate([vmin[vmin[:,1]<.025],vmax[vmin[:,1]<.025]])
    footprint=(ground.min(0),ground.max(0))
    bands=[]
    for y in np.arange(0,vmax[:,1].max()+.02,.035):
        include=(vmin[:,1]<y+.035)&(vmax[:,1]>=y)
        if not include.any():continue
        # Fine depth bins let monitor wings/stand and low keyboard occupy
        # the same room without approximating either as one giant box.
        il=vmin[include];ih=vmax[include]
        for z in np.arange(il[:,2].min(),ih[:,2].max()+.02,.05):
            k=(il[:,2]<z+.05)&(ih[:,2]>=z)
            if not k.any():continue
            bands.append((np.array([il[k,0].min(),y,z]),np.array([ih[k,0].max(),y+.035,z+.05])))
    return footprint,np.array([a for a,b in bands]),np.array([b for a,b in bands])

def _fits(key,size,yaw,x,z):
    base,lo,hi=_bench_geometry()
    fp,a,b=_model_shell(key,size,yaw);delta=np.array([x,base+.003,z])
    p,q=np.array(fp)+delta
    # Cabinet's physical top, not its full wall/shroud bounding box.
    if p[0]<-1.425 or q[0]>.515 or p[2]<-.43 or q[2]>.268:return None
    aa=a+delta;bb=b+delta
    for f,g in zip(aa,bb):
        if np.any(np.all((hi>f+.004)&(lo<g-.004),axis=1)):return None
    return delta,aa,bb

def _pair_ok(A,B):
    a,b=A[1:];c,d=B[1:]
    return not any(np.any(np.all((d>u-.014)&(c<v+.014),axis=1)) for u,v in zip(a,b))

@lru_cache(maxsize=1)
def _bench_plan():
    curved=[];laptops=[]
    def options(key,scales,yaws,xs,zs):
        out=[]
        for size in scales:
            for yaw in yaws:
                for z in zs:
                    for x in xs:
                        got=_fits(key,size,yaw,float(x),float(z))
                        if got is not None:out.append((size,yaw,got))
            if len(out)>8:break
        return out
    curved=options(CURVED,(.72,.66,.59),(0,-10,10),(-.60,-.48,-.74,-.33,-.93,.05,-.16),(.02,.07,-.035,.13))
    laptops=options(LAPTOP,(.93,.84),(+12,-12,0),(-.98,-.80,.31,.11,-.13,-.34),(.07,.12,-.005,-.08))
    if not curved or not laptops:raise ValueError("No supported LG worktop footprint clear of original tools")
    paired=next(((m,l) for m in curved for l in laptops if _pair_ok(m[2],l[2])),None)
    if paired is None:raise ValueError("No nonoverlapping laptop/ultrawide placement")
    monitor,laptop=paired
    return monitor,laptop,curved[0]

def append_workshop_displays(doc,blob,parts,cx,cz,floor,hx,wing_width,audit=None,*,main_only=False):
    """Two reserved Tevy benches; one paired unit and one stand-alone monitor."""
    scan=current_car_scan(parts,doc)
    app=_Append(doc,blob,parts,1600);app.nextid=max(286001,app.nextid)
    m,l,other=_bench_plan()
    for key,label,side,ori,pos,c in (
            (CURVED,"Workshop / fit","right",-90,np.array([cx+2.89,floor,cz+.97]),m),
            (LAPTOP,"Laptop / import review","right",-90,np.array([cx+2.89,floor,cz+.97]),l),
            (CURVED,"Annex / inspection","left",90,np.array([cx-hx-wing_width+.76,floor,cz-1.95]),other)):
        if main_only and side!="right":continue
        size,localyaw,chosen=c
        y=_rotation("y",ori)
        R=y@_rotation("y",localyaw)
        delta=chosen[0]*.82@y.T+pos
        desc={}
        _instance(app,key,label,side,R,size,delta,scan,desc)
        desc.update({"bench":side,"worktop_y":float(pos[1]+_bench_geometry()[0]*.82),"stand_gap":float(desc["min"][1]-pos[1]-_bench_geometry()[0]*.82),"local":chosen[0].tolist()})
        if audit is not None:audit.append(desc)
    return app.finish()


