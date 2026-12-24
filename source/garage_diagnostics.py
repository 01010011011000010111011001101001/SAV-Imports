"""Wall-mounted real monitor meshes and original automotive diagnostic graphics.

Source screen/chassis: CC0 Tevy desktop monitor (LOD0, display/screen only).
Wall mounting plate: CC0 3DAssets wallmount monitor. Chart data is fictional,
for an offline showroom display. No game process/network access in this module.
"""
from pathlib import Path
from functools import lru_cache
from collections import defaultdict
import math,struct,io,json
import numpy as np
from PIL import Image,ImageDraw,ImageFont
from garage_photoprops import _Append,_access,_affine,_rotation,_unit

ROOT=Path(__file__).resolve().parent/"assets"/"diagnostics"
W,H=1920,1080
BG=(10,17,26);CARD=(15,24,35);CARD2=(18,29,42);LINE=(34,49,65)
TEXT=(204,218,229);MUTED=(111,137,157);SUB=(146,170,190)
CYAN=(95,171,211);BLUE=(64,128,200);GREEN=(99,178,154);AMBER=(208,175,106);WHITE=(227,237,245)
@lru_cache(maxsize=32)
def font(size,bold=False,mono=False):
    n="consola.ttf" if mono else ("segoeuib.ttf" if bold else "segoeui.ttf")
    try:return ImageFont.truetype(str(Path("C:/Windows/Fonts")/n),size)
    except:return ImageFont.load_default()

def text(d,xy,s,size=24,color=TEXT,bold=False,mono=False,anchor=None):
    d.text(xy,str(s),font=font(size,bold,mono),fill=color,anchor=anchor)
def line(d,points,color=LINE,width=2):
    d.line(points,fill=color,width=width,joint="curve")
def panel(d,r,label=None,subtitle=None):
    d.rounded_rectangle(r,9,fill=CARD,outline=LINE,width=2)
    if label:text(d,(r[0]+24,r[1]+16),label,25,WHITE,True)
    if subtitle:text(d,(r[0]+25,r[1]+52),subtitle,18,MUTED)
def dot(d,x,y,color,r=5):
    d.ellipse((x-r,y-r,x+r,y+r),fill=color)
def chip(d,x,y,s,color=GREEN):
    d.rounded_rectangle((x,y,x+152,y+34),6,fill=(21,36,45),outline=(39,67,78),width=1)
    dot(d,x+14,y+17,color,4);text(d,(x+25,y+5),s,16,color,True)
def base(title,section,status):
    im=Image.new("RGB",(W,H),BG);d=ImageDraw.Draw(im)
    d.rectangle((0,0,W,71),fill=(13,22,33))
    d.rectangle((0,70,W,72),fill=(38,63,79))
    d.rounded_rectangle((30,19,92,54),7,fill=(25,48,65))
    text(d,(61,36),"SAV",22,WHITE,True,anchor="mm")
    text(d,(113,15),"Workshop diagnostics",26,WHITE,True)
    text(d,(113,43),"PREVIEW LAB / OFFLINE",15,MUTED,True)
    text(d,(W-30,29),"SESSION 0261   •   BAY 04",20,SUB,mono=True,anchor="ra")
    dot(d,W-42,56,GREEN,4)
    d.rectangle((18,89,220,H-42),fill=CARD,outline=LINE,width=1)
    text(d,(37,109),"WORKSPACE",16,MUTED,True)
    nav=[("01","Overview"),("02","Live telemetry"),("03","Geometry scan"),("04","Alignment"),("05","Systems"),("06","Reports")]
    for i,(n,s) in enumerate(nav):
        y=154+i*58
        if i==section:
            d.rounded_rectangle((29,y-6,208,y+38),5,fill=(28,51,72))
            d.rectangle((29,y-5,33,y+37),fill=CYAN)
        text(d,(42,y),n,18,CYAN if i==section else MUTED,mono=True)
        text(d,(75,y-1),s,19,WHITE if i==section else SUB,bold=i==section)
    line(d,[(35,552),(201,552)])
    text(d,(36,570),"ACQUISITION",15,MUTED,True)
    for i,(s,val) in enumerate([("Interface","VIRTUAL"),("Channels","48 / 48"),("Sample","20 Hz"),("Source","Fixture A"),("Build","0.92.6")]):
        yy=604+i*48;text(d,(36,yy),s,15,MUTED);text(d,(36,yy+21),val,17,TEXT,mono=True)
    line(d,[(35,858),(201,858)])
    text(d,(36,875),"DATA MODE",16,MUTED,True)
    chip(d,35,909,"SIMULATED",CYAN)
    text(d,(251,99),title,39,WHITE,True)
    text(d,(254,148),status,19,SUB)
    d.rectangle((0,H-34,W,H),fill=(12,22,32))
    text(d,(22,H-28),"SAV / engineering preview • simulated demonstration data",16,MUTED)
    text(d,(W-24,H-27),"DISPLAY "+str(section)+"    |    READY",16,SUB,mono=True,anchor="ra")
    return im,d

def stat(d,r,label,value,unit,detail,color=CYAN):
    panel(d,r)
    x,y=r[:2];text(d,(x+19,y+12),label.upper(),16,MUTED,True)
    text(d,(x+18,y+44),value,47,WHITE,True,mono=True)
    dx=d.textlength(value,font=font(47,True,True))
    text(d,(x+24+dx,y+70),unit,19,SUB)
    text(d,(x+20,r[3]-29),detail,17,color)

def graph(d,r,series,labels,xlabel="",color=(CYAN,BLUE,GREEN),limits=None):
    x0,y0,x1,y1=r
    a,b=(0.,1.) if limits is None else limits
    for j in range(5):
        yy=y0+(y1-y0)*j/4;line(d,[(x0,yy),(x1,yy)],LINE,1)
        v=b-(b-a)*j/4
        text(d,(x0-14,yy),f"{v:.0f}" if (b-a)>3 else f"{v:.1f}",16,MUTED,mono=True,anchor="rm")
    for i in range(7):
        xx=x0+(x1-x0)*i/6;line(d,[(xx,y0),(xx,y1)],LINE,1)
        text(d,(xx,y1+12),str(i*10),15,MUTED,mono=True,anchor="mt")
    for i,v in enumerate(series):
        t=np.linspace(x0,x1,len(v));yy=y1-(np.clip(v,a,b)-a)/(b-a)*(y1-y0)
        pts=[(int(x),int(y)) for x,y in zip(t,yy)]
        line(d,pts,color[i%len(color)],3 if i==0 else 2)
        dot(d,*pts[-1],color[i%len(color)],4)
    legendx=x0
    for i,s in enumerate(labels):
        line(d,[(legendx,y0-23),(legendx+23,y0-23)],color[i%len(color)],4);text(d,(legendx+31,y0-34),s,16,SUB)
        legendx+=d.textlength(s,font=font(16))+55
    if xlabel:text(d,(x1,y1+37),xlabel,16,MUTED,anchor="ra")

def meter(d,x,y,label,value,unit,ratio,color=CYAN):
    text(d,(x,y),label,20,SUB)
    text(d,(x+380,y),value+" "+unit,22,WHITE,True,mono=True,anchor="ra")
    d.rounded_rectangle((x,y+32,x+380,y+43),5,fill=LINE)
    d.rounded_rectangle((x,y+32,x+380*max(.03,min(1,ratio)),y+43),5,fill=color)

def gauge(d,cx,cy,r,label,value,unit,fraction,color=CYAN):
    box=(cx-r,cy-r,cx+r,cy+r)
    d.arc(box,start=138,end=402,fill=(40,55,68),width=14)
    d.arc(box,start=138,end=138+264*fraction,fill=color,width=14)
    for i in range(13):
        a=math.radians(138+264*i/12);line(d,[(cx+math.cos(a)*(r-22),cy+math.sin(a)*(r-22)),(cx+math.cos(a)*(r-13),cy+math.sin(a)*(r-13))],SUB,2)
    text(d,(cx,cy-13),value,48,WHITE,True,mono=True,anchor="mm")
    text(d,(cx,cy+33),unit,17,MUTED,anchor="mm")
    text(d,(cx,cy+r+15),label,22,SUB,anchor="mm")

def telemetry():
    im,d=base("Live powertrain telemetry",1,"Acquisition window / engine dynamometer bench • 60 second buffer")
    for i,(l,v,u,k,c) in enumerate([("Engine speed","3,482","rpm","+ 186 from idle",CYAN),("Vehicle speed","64.2","km/h","Roller equivalent",CYAN),("Engine load","46.8","%","Closed-loop active",GREEN),("Coolant","88.6","°C","Within target band",GREEN)]):
        x=252+i*407;stat(d,(x,196,x+390,333),l,v,u,k,c)
    panel(d,(252,350,1357,738),"Powertrain signal trace","Sampled channels / 60 s")
    t=np.linspace(0,1,160)
    rpm=1400+1900*t+700*np.sin(t*9)+330*np.sin(t*29)**2+90*np.sin(t*92)
    torque=800+2100*np.maximum(0,np.sin(t*7-.25))+.9*rpm
    throttle=300+1600*np.maximum(0,np.sin(t*8-1.1))+130*np.sin(t*70)
    graph(d,(344,468,1309,665),[rpm,torque,throttle],["Engine RPM","Torque scaled","Throttle scaled"],"sec",limits=(0,6000))
    panel(d,(1374,350,1887,738),"Operating channels","Current measurement / normalized")
    meter(d,1410,441,"Throttle angle","38.7","%",.387)
    meter(d,1410,516,"MAP","118.2","kPa",.66)
    meter(d,1410,591,"Injection","5.24","ms",.52)
    meter(d,1410,666,"Battery voltage","13.8","V",.92,GREEN)
    panel(d,(252,756,1357,1031),"Temperature & pressure history")
    temps=70+16*t+.9*np.sin(t*15);oil=52+24*t+1.2*np.sin(t*18)
    graph(d,(344,841,1309,963),[temps,oil],["Coolant","Oil"],"sec",color=(CYAN,AMBER),limits=(40,100))
    panel(d,(1374,756,1887,1031),"Data integrity")
    for j,(a,b,c) in enumerate([("CAN bus channels","48 / 48",GREEN),("Packet loss","0.00 %",GREEN),("Sampling jitter","± 1.6 ms",CYAN),("Capture state","BUFFERED",CYAN)]):
        yy=820+j*44;dot(d,1405,yy+12,c,5);text(d,(1421,yy),a,19,SUB);text(d,(1850,yy),b,21,WHITE,mono=True,anchor="ra")
    return im

def grid(d,r,step=32):
    for x in range(r[0],r[2],step):line(d,[(x,r[1]),(x,r[3])],(25,40,55),1)
    for y in range(r[1],r[3],step):line(d,[(r[0],y),(r[2],y)],(25,40,55),1)
def circle(d,xy,r,col=CYAN,width=2):
    x,y=xy;d.ellipse((x-r,y-r,x+r,y+r),outline=col,width=width)
def silhouette_side(d,r):
    x0,y0,x1,y1=r;w=x1-x0;h=y1-y0
    def p(a,b):return (int(x0+a*w),int(y0+b*h))
    # Original conceptual grand-touring coupe. Multiple construction lines
    # show the outer body, cabin, rocker, belt line, wheel arch and vents.
    profiles=[
    [(0.04,.74),(.055,.60),(.10,.56),(.24,.48),(.31,.46),(.39,.19),(.53,.12),(.65,.16),(.74,.38),(.85,.45),(.93,.54),(.97,.68),(.95,.77),(.82,.79),(.75,.69),(.69,.64),(.63,.79),(.35,.79),(.29,.64),(.20,.64),(.14,.79),(.05,.77),(.04,.74)],
    [(.30,.45),(.40,.23),(.53,.18),(.63,.21),(.69,.37),(.62,.40),(.30,.45)],
    [(.40,.23),(.43,.43),(.62,.40),(.58,.19)],
    [(.10,.57),(.37,.51),(.57,.49),(.72,.45),(.90,.54)],
    [(.05,.69),(.35,.72),(.60,.73),(.93,.66)],
    [(.36,.51),(.34,.73),(.58,.75),(.62,.60),(.63,.50)],
    [(.66,.50),(.61,.59),(.65,.65),(.76,.51)],
    [(.42,.47),(.52,.47)],[(.17,.78),(.19,.65),(.23,.62),(.28,.63),(.32,.78)],
    [(.65,.79),(.67,.68),(.72,.62),(.77,.65),(.80,.79)]]
    for i,q in enumerate(profiles):line(d,[p(*a) for a in q],CYAN if i==0 else (65,120,157),4 if i==0 else 2)
    for xx in (.235,.725):
        cx,cy=p(xx,.75);rr=int(h*.19)
        circle(d,(cx,cy),rr,CYAN,3);circle(d,(cx,cy),int(rr*.72),SUB,3);circle(d,(cx,cy),int(rr*.18),CYAN,2)
        for j in range(10):
            a=math.tau*j/10;line(d,[(cx+math.cos(a)*rr*.25,cy+math.sin(a)*rr*.25),(cx+math.cos(a)*rr*.71,cy+math.sin(a)*rr*.71)],(64,118,154),2)
    # Axle and projected reference dimensions.
    ya=y0+h*.98;left=p(.235,.98)[0];right=p(.725,.98)[0]
    for x in (left,right):line(d,[(x,y0+h*.80),(x,ya+8)],SUB,1)
    line(d,[(left,ya),(right,ya)],SUB,2)
    d.polygon([(left,ya),(left+11,ya-5),(left+11,ya+5)],fill=SUB);d.polygon([(right,ya),(right-11,ya-5),(right-11,ya+5)],fill=SUB)
    text(d,((left+right)/2,ya-5),"2,735 mm wheelbase",17,WHITE,mono=True,anchor="mb")
def silhouette_top(d,r):
    x0,y0,x1,y1=r;w=x1-x0;h=y1-y0
    def p(a,b):return (int(x0+a*w),int(y0+b*h))
    q=[(.03,.50),(.05,.28),(.13,.18),(.32,.18),(.42,.23),(.61,.23),(.71,.16),(.88,.15),(.96,.28),(.98,.50),(.96,.72),(.88,.85),(.71,.84),(.61,.77),(.42,.77),(.32,.82),(.13,.82),(.05,.72),(.03,.50)]
    line(d,[p(*a) for a in q],CYAN,3)
    for q in [[(.36,.50),(.40,.29),(.62,.27),(.70,.50),(.62,.73),(.40,.71),(.36,.50)],[(.42,.30),(.44,.70)],[(.63,.28),(.61,.72)],[(.11,.29),(.26,.30),(.32,.42),(.32,.58),(.26,.70),(.11,.71)],[(.72,.32),(.87,.29),(.93,.43),(.93,.57),(.87,.71),(.72,.68)]]:
        line(d,[p(*a) for a in q],(65,120,157),2)
    line(d,[p(.02,.50),p(.99,.50)],MUTED,1)
    for x in (.18,.83):
        for y in (.18,.82):
            a,b=p(x,y);d.rounded_rectangle((a-w*.042,b-h*.083,a+w*.042,b+h*.083),7,outline=CYAN,width=2)
def geometry():
    im,d=base("Body geometry & scan",2,"Fixture GT-04 / visual alignment and coordinate verification")
    panel(d,(252,196,1442,690),"Body side projection","Illustrative CAD body / XY reference")
    grid(d,(283,283,1413,656),42)
    silhouette_side(d,(303,307,1392,642))
    panel(d,(252,708,1442,1031),"Plan projection","Illustrative CAD body / YZ reference")
    grid(d,(283,794,1413,1005),36)
    silhouette_top(d,(320,815,1377,992))
    panel(d,(1460,196,1887,690),"Scan properties","Virtual body inspection")
    vals=[("Frame ID","GT-04"),("Coord system","LOCAL"),("Units","mm"),("Body length","4,710"),("Body width","1,942"),("Body height","1,218"),("Wheelbase","2,735"),("Scan coverage","98.6 %")]
    for i,(a,b) in enumerate(vals):
        yy=292+i*46;line(d,[(1482,yy+33),(1865,yy+33)],LINE,1);text(d,(1485,yy),a,19,SUB);text(d,(1855,yy),b,21,WHITE,mono=True,anchor="ra")
    panel(d,(1460,708,1887,1031),"Inspection checks")
    for i,(a,b) in enumerate([("Centerline","PASS"),("Axle reference","PASS"),("Door pivots","PASS"),("Bounds verified","PASS"),("Scale reference","PASS")]):
        yy=778+i*43;dot(d,1492,yy+11,GREEN,5);text(d,(1507,yy),a,18,TEXT);text(d,(1855,yy),b,18,GREEN,True,anchor="ra")
    return im

def alignment():
    im,d=base("Suspension & alignment",3,"Corner measurements / static geometry • tyre pressure simulation")
    panel(d,(252,196,1021,1031),"Corner geometry","Top view / static camber and toe reference")
    grid(d,(279,290,990,986),38)
    # Top-down chassis view and wheel contact points.
    silhouette_top(d,(310,400,960,811))
    for i,(x,y,l,v,c) in enumerate([(365,326,"FRONT L","−0.80°",GREEN),(884,326,"REAR L","−1.10°",GREEN),(365,872,"FRONT R","−0.82°",GREEN),(884,872,"REAR R","−1.08°",GREEN)]):
        d.rounded_rectangle((x-103,y-30,x+103,y+59),5,fill=CARD2,outline=LINE)
        text(d,(x,y-10),l,17,MUTED,True,anchor="mm");text(d,(x,y+23),v,29,WHITE,mono=True,anchor="mm")
        line(d,[(x,y+60 if y<500 else y-30),(x,y+94 if y<500 else y-94)],c,2)
    for yy in (408,822):
        line(d,[(320,yy),(950,yy)],MUTED,1)
    text(d,(636,947),"THRUST ANGLE +0.02°    /    FRAME LEVEL",18,SUB,mono=True,anchor="mt")
    panel(d,(1038,196,1887,625),"Alignment report","Nominal values and tolerance bands")
    columns=(1064,1355,1538,1703,1860)
    for x,s in zip(columns,("PARAMETER","LEFT","RIGHT","TARGET","STATE")):text(d,(x,290),s,16,MUTED,True,anchor="la" if x in (1064,1355,1538,1703) else "ra")
    rows=[("Front camber","−0.80°","−0.82°","−0.85°","OK"),("Rear camber","−1.10°","−1.08°","−1.10°","OK"),("Front toe","+0.03°","+0.04°","+0.05°","OK"),("Rear toe","+0.08°","+0.07°","+0.08°","OK"),("Caster","+6.20°","+6.18°","+6.20°","OK"),("Pressure","2.35 bar","2.34 bar","2.35 bar","OK")]
    for i,row in enumerate(rows):
        yy=332+i*45
        if i%2==0:d.rectangle((1056,yy-6,1870,yy+34),fill=CARD2)
        for j,(x,s) in enumerate(zip(columns,row)):
            text(d,(x,yy),s,19,GREEN if j==4 else TEXT,mono=j>0,anchor="ra" if j==4 else "la")
    panel(d,(1038,643,1887,1031),"Corner weight distribution")
    vals=[("FL",27.1),("FR",26.8),("RL",23.2),("RR",22.9)]
    for j,(a,v) in enumerate(vals):
        x=1105+j*191;h=195*v/30
        d.rounded_rectangle((x,943-h,x+116,943),5,fill=(45,96,137),outline=CYAN,width=2)
        text(d,(x+58,942-h-13),f"{v:.1f}%",25,WHITE,mono=True,anchor="mb")
        text(d,(x+58,956),a,20,SUB,True,anchor="mt")
    return im

def systems():
    im,d=base("System health & fault analysis",4,"Controller overview / fictional readout values • offline display")
    for i,(l,v,u,k,c) in enumerate([("ECUs online","12/12","","Bus operational",GREEN),("Fault codes","00","","No current alerts",GREEN),("Battery","13.8","V","Stable supply",CYAN),("Engine temp","88.6","°C","Nominal",GREEN)]):
        x=252+i*407;stat(d,(x,196,x+390,333),l,v,u,k,c)
    panel(d,(252,350,1083,723),"Realtime overview")
    gauge(d,443,513,98,"OIL PRESSURE","3.7","bar",.62,CYAN)
    gauge(d,665,513,98,"COOLANT","88.6","°C",.75,AMBER)
    gauge(d,887,513,98,"VOLTAGE","13.8","V",.86,GREEN)
    text(d,(668,673),"CONTROL MODULES NOMINAL",19,GREEN,True,anchor="mm")
    panel(d,(1101,350,1887,723),"Control module status","Last response / synthetic CAN frame data")
    data=[("PCM","Powertrain","8 ms","OK"),("ABS","Brake control","10 ms","OK"),("TCM","Transmission","12 ms","OK"),("BCM","Body electronics","9 ms","OK"),("EPS","Steering","11 ms","OK"),("SRS","Restraints","14 ms","OK")]
    for i,(a,b,c,e) in enumerate(data):
        yy=445+i*40
        if i%2==0:d.rectangle((1118,yy-4,1869,yy+32),fill=CARD2)
        text(d,(1132,yy),a,20,WHITE,True,mono=True);text(d,(1245,yy),b,19,SUB);text(d,(1660,yy),c,19,TEXT,mono=True);text(d,(1848,yy),e,19,GREEN,True,anchor="ra")
    panel(d,(252,740,1083,1031),"Network load history")
    t=np.linspace(0,1,120);a=31+4*np.cos(t*12)+6*np.sin(t*24)**2+3*np.sin(t*67)
    graph(d,(338,830,1032,952),[a,17+3*np.sin(t*23)],["Primary bus","Diagnostic bus"],"sec",limits=(0,60),color=(CYAN,GREEN))
    panel(d,(1101,740,1887,1031),"Recorded events")
    rows=[("14:22:18.402","Session initialized","INFO"),("14:22:18.611","Module scan complete","OK"),("14:22:19.005","Signal buffer enabled","INFO"),("14:22:21.940","Validation fixture loaded","OK"),("14:22:23.128","Display channels ready","OK")]
    for i,(a,b,c) in enumerate(rows):
        yy=800+i*42;text(d,(1123,yy),a,18,MUTED,mono=True);text(d,(1345,yy),b,19,TEXT);text(d,(1856,yy),c,18,GREEN if c=="OK" else CYAN,True,anchor="ra");line(d,[(1120,yy+31),(1861,yy+31)],LINE,1)
    return im

@lru_cache(maxsize=8)
def diagnostic_image(i):
    return (telemetry,geometry,alignment,systems)[i]()

@lru_cache(maxsize=16)
def image_payload(i,width=1536):
    im=diagnostic_image(i)
    if im.width!=width:im=im.resize((width,round(width*H/W)),Image.Resampling.LANCZOS)
    buffer=io.BytesIO();im.save(buffer,format="PNG",compress_level=4)
    return buffer.getvalue(),im.size

def save_screen_proofs(folder):
    f=Path(folder);f.mkdir(parents=True,exist_ok=True)
    names=("telemetry","geometry","alignment","systems")
    combo=Image.new("RGB",(2*W,2*H),BG)
    paths=[]
    for i,n in enumerate(names):
        im=diagnostic_image(i);p=f/("diagnostic-"+n+".png");im.save(p);paths.append(p);combo.paste(im,((i%2)*W,(i//2)*H))
    proof=f/"diagnostic-screen-wall-textures.png";combo.save(proof)
    return paths,proof

# Mesh adapter is appended below; display art intentionally independent.


@lru_cache(maxsize=1)
def monitor_source():
    # Decode is an offline preparation step performed once with official
    # MeshoptDecoder. Runtime uses only the resulting original streams.
    folder=ROOT/"desktop_monitor_tevy"
    p=folder/"decoded.gltf";d=json.loads(p.read_text(encoding="utf-8"))
    bufs=tuple((folder/b["uri"]).read_bytes() for b in d["buffers"])
    nodes={n.get("name"):n for n in d["nodes"] if "mesh" in n}
    out={}
    for name in ("display","screen"):
        n=nodes[name];m=_affine(n);pr=d["meshes"][n["mesh"]]["primitives"][0]
        a=pr["attributes"]
        v=_access(d,bufs,a["POSITION"])@m[:3,:3].T+m[:3,3]
        normal=_unit(_access(d,bufs,a["NORMAL"])@np.linalg.inv(m[:3,:3]))
        ix=_access(d,bufs,pr["indices"]).ravel().astype("u4")
        if name=="screen":
            # Original screen is one separate planar quad, no UVs. Project
            # its exact four source corners to one image, top-left origin.
            lo=v.min(0);hi=v.max(0)
            uv=np.stack([(v[:,0]-lo[0])/(hi[0]-lo[0]),(hi[1]-v[:,1])/(hi[1]-lo[1])],axis=-1).astype("<f4")
            # Source casing's two screen-backing triangles sit only ~0.11 mm
            # behind the LCD. At oblique garage distance they depth-fight.
            # Project 1.45 mm toward the user along the actual measured plane
            # normal. This remains recessed by ~0.45 mm behind the front bezel,
            # and preserves the unmodified source casing and screen UVs.
            plane=np.cross(v[ix[1]]-v[ix[0]],v[ix[2]]-v[ix[0]])
            plane=_unit(plane)
            if plane[2]<0:plane=-plane
            v+=plane*.00145
        else:uv=_access(d,bufs,a["TEXCOORD_0"]).astype("<f4")
        out[name]=(v,normal,ix,uv)
    box=out["display"][0]
    center=(box.min(0)+box.max(0))*.5
    # x/y centered, z=0 at the monitor's real back surface.
    center[2]=box.min(0)[2]
    for name,(v,n,ix,uv) in out.items():out[name]=((v-center).astype("<f4"),n.astype("<f4"),ix,uv)
    # Original VESA plate and rear bolt barrels from the separate CC0
    # wallmount model. Keep them, not its low-detail front casing.
    path=ROOT/"wallmonitor_3dassets"/"model.glb";data=path.read_bytes()
    js=struct.unpack_from("<I",data,12)[0]
    doc=json.loads(data[20:20+js]);blob=data[28+js:]
    node=next(n for n in doc["nodes"] if n.get("mesh")==2)
    m=_affine(node);pr=doc["meshes"][node["mesh"]]["primitives"][0];a=pr["attributes"]
    v=_access(doc,(blob,),a["POSITION"])@m[:3,:3].T+m[:3,3]
    norm=_unit(_access(doc,(blob,),a["NORMAL"])@np.linalg.inv(m[:3,:3]))
    v[:,1]-=(v[:,1].min()+v[:,1].max())*.5
    v[:,2]-=v[:,2].max()-.002 # front 2 mm overlap with display back
    out["vesa"]=(v.astype("<f4"),norm.astype("<f4"),_access(doc,(blob,),pr["indices"]).ravel().astype("u4"),None)
    return out

@lru_cache(maxsize=8)
def casing_payload(name,limit=1024):
    # Official source maps, transcoded from KTX2 to RGBA offline; only preview
    # resizing here. Lossless PNG preserves the transcode (original GLB kept).
    folder=ROOT/"desktop_monitor_tevy"
    info=next(r for r in json.loads((folder/"decoded-textures.json").read_text()) if name in r["name"])
    raw=(folder/info["filename"]).read_bytes()
    assert len(raw)==info["width"]*info["height"]*4
    im=Image.frombytes("RGBA",(info["width"],info["height"]),raw)
    im.thumbnail((limit,limit),Image.Resampling.LANCZOS)
    out=io.BytesIO();im.save(out,format="PNG",compress_level=3)
    return out.getvalue(),im.size

def _texture(app,payload,name,size):
    doc=app.doc
    images=doc.setdefault("images",[]);idx=len(images)
    images.append({"name":name,"mimeType":"image/png","bufferView":app.view(payload),"extras":{"previewSize":list(size)}})
    textures=doc.setdefault("textures",[]);j=len(textures);textures.append({"source":idx})
    return j

def append_diagnostics(doc,blob,parts,cx,cz,floor,hx,hz):
    """Place the 2x2 27-inch diagnostic array above the right-wall workcart.

    No stands or desk cable loops. Real high-resolution display casing and
    source screen face use the original scene transforms, and a source
    VESA plate is attached behind every panel. All chart textures are emitted.
    """
    scan=current_car_scan(parts,doc)
    app=_Append(doc,blob,parts,1024);app.nextid=max(280001,app.nextid)
    out=monitor_source()
    ca,ca_size=casing_payload("color")
    no,no_size=casing_payload("normal")
    arm,arm_size=casing_payload("orm")
    tc=_texture(app,ca,"Tevy monitor / original color",ca_size)
    tn=_texture(app,no,"Tevy monitor / original normal",no_size)
    tm=_texture(app,arm,"Tevy monitor / original roughness metal",arm_size)
    mats=doc.setdefault("materials",[])
    casing=len(mats);mats.append({"name":"Diagnostics / original powder-coated monitor housing",
      "pbrMetallicRoughness":{"baseColorTexture":{"index":tc},"metallicRoughnessTexture":{"index":tm},"baseColorFactor":[1,1,1,1],"metallicFactor":1.,"roughnessFactor":1.},
      "normalTexture":{"index":tn},"doubleSided":True,
      "extras":{"source":"https://tevy.dev/models/desktop-monitor","license":"CC0-1.0"}})
    plate=len(mats);mats.append({"name":"Diagnostics / rear VESA mounting plate","pbrMetallicRoughness":{"baseColorFactor":[.032,.038,.045,1.],"metallicFactor":.78,"roughnessFactor":.53},"doubleSided":True,
      "extras":{"source":"https://3dassets.dev/assets/computers-and-desk-gadgets-monitor-24-flat-wallmount-cf32a962","license":"CC0-1.0"}})
    streams={}
    for name,(v,n,ix,uv) in out.items():
        streams[name]={"TEXCOORD_0":app.accessor(uv)} if uv is not None else {}
    # Faces point toward the room (-X), preserving readable text.
    R=_rotation("y",-90)
    scale=1.08
    width=(out["display"][0][:,0].max()-out["display"][0][:,0].min())*scale
    height=(out["display"][0][:,1].max()-out["display"][0][:,1].min())*scale
    gap=.043
    # Concrete front plane is .035m inside wall axis; VESA plate's
    # 10mm source depth (scaled by 1.08) mounts directly against it.
    bank_x=cx+hx-.0458
    bank_y=floor+1.80
    bank_z=cz-hz*.26 # vertically above the far-left rendered green toolcart
    for i in range(4):
        payload,size=current_diagnostic_payload(i,scan,1536)
        tx=_texture(app,payload,"SAV diagnostics / "+("telemetry","geometry","alignment","systems")[i],size)
        mi=len(mats);mats.append({"name":"Diagnostics / active LCD "+str(i+1),
          "pbrMetallicRoughness":{"baseColorTexture":{"index":tx},"baseColorFactor":[.10,.10,.10,1.],"roughnessFactor":.72,"metallicFactor":0.},
          "emissiveTexture":{"index":tx},"emissiveFactor":[1.,1.,1.],
          "extensions":{"KHR_materials_unlit":{},"KHR_materials_emissive_strength":{"emissiveStrength":1.55}},
          "doubleSided":True,"extras":{"data":"fictional static showroom diagnostic texture","resolution":[1920,1080]}})
        # Viewer stands inside bay looking +X; image right corresponds +world Z.
        zz=bank_z+((i%2)-0.5)*(width+gap)
        yy=bank_y+(0.5-(i//2))*(height+gap)
        delta=np.array([bank_x,yy,zz])
        mesh=app.nextid;app.nextid+=1;app.groups["right"].add(mesh)
        for name,slot in (("vesa",plate),("display",casing),("screen",mi)):
            v,n,ix,uv=out[name]
            xyz=(v*scale@R.T+delta).astype("<f4")
            normal=_unit(n@R.T).astype("<f4")
            parts.append((mesh,slot,xyz,normal,ix))
            parts.source.append((streams[name],R))
    return app.finish()



# Imported mesh orthographic CAD scan (no camera-dependent schematic).
import hashlib
from collections import OrderedDict
from PIL import ImageFilter
_CAR_SCANS=OrderedDict()

def _car_parts(parts,doc):
    """The host paint viewport uses <200000 for fitted visual car meshes.
    Exclude optional generated lettering only; body, wheels, trim and glass
    all contribute to the physical silhouette. Use *indexed* vertices only.
    """
    mats=doc.get("materials",[]);out=[]
    for mid,slot,v,n,ix in parts:
        if not isinstance(mid,(int,np.integer)) or mid<0 or mid>=200000:continue
        name=mats[slot].get("name","").lower() if 0<=slot<len(mats) else ""
        if "tyre lettering" in name or "tire lettering" in name or name.startswith("garage "):continue
        v=np.asarray(v);n=np.asarray(n);ix=np.asarray(ix)
        if v.ndim!=2 or v.shape[1]!=3 or len(n)!=len(v) or not len(ix) or len(ix)%3 or int(ix.min())<0 or int(ix.max())>=len(v):continue
        out.append((mid,slot,v,n,ix.astype(np.uint32,copy=False),name))
    return out

def _car_geo(eligible):
    """Original fit coordinates and face normals. Separate arrays preserve
    material roles but never renormalize individual source components."""
    tri=[];norm=[];slots=[];actual_slots=set();lo=np.full(3,np.inf);hi=-lo
    for mid,slot,v,n,ix,name in eligible:
        f=ix.reshape(-1,3)
        pts=v[f].astype(np.float32,copy=False)
        if not np.isfinite(pts).all():continue
        normal=n[f].mean(axis=1).astype(np.float32,copy=False)
        cross=np.cross(pts[:,1]-pts[:,0],pts[:,2]-pts[:,0])
        deg=np.linalg.norm(cross,axis=1)<1e-10
        # Source averaged vertex normals may vanish at a hard edge.
        bad=np.linalg.norm(normal,axis=1)<1e-8
        normal[bad]=cross[bad]
        normal=_unit(normal)
        if np.any(deg):
            pts=pts[~deg];normal=normal[~deg]
        if not len(pts):continue
        tri.append(pts);norm.append(normal)
        # Material roles remain distinguishable in monochrome scan shading.
        # Glass and rubber become darker, exposing cabin/wheels and accents.
        mode=0
        if any(k in name for k in ("tyre","tire","rubber")):mode=1
        elif any(k in name for k in ("glass","window","windscreen")):mode=2
        elif any(k in name for k in ("trim","carbon","grille","interior")):mode=3
        elif any(k in name for k in ("rim","chrome","metal")):mode=4
        slots.append(np.full(len(pts),mode*32+((int(slot)%13)+1),np.uint8))
        actual_slots.add(slot)
        lo=np.minimum(lo,pts.reshape(-1,3).min(0));hi=np.maximum(hi,pts.reshape(-1,3).max(0))
    if not tri:return None
    return np.concatenate(tri),np.concatenate(norm),np.concatenate(slots),lo,hi,len(actual_slots)

def _view_projection(tri,normal,slot,lo,hi,kind,long_axis,maxsize=(1180,470)):
    """Fast orthographic visible-surface painter.
    
    Correct silhouette derives from projected source triangles. Sorting
    by depth over the full car avoids displaying rear/interior wireframes
    through the near-side body. Depth/normal/material discontinuities identify
    real view-visible seams; neither stock sports-car drawings nor a bounding
    rectangle are used. Preserve projection aspect ratio across every import.
    """
    cross_axis=2 if long_axis==0 else 0
    u_axis=long_axis
    v_axis=1 if kind=="side" else cross_axis
    d_axis=cross_axis if kind=="side" else 1
    spanx=float(hi[u_axis]-lo[u_axis]);spany=float(hi[v_axis]-lo[v_axis])
    if spanx<1e-6 or spany<1e-6:return None
    pad=10
    # Render at full drawing panel pixel density, then fit aspect-correctly.
    scale=min((maxsize[0]-2*pad)/spanx,(maxsize[1]-2*pad)/spany)
    width=max(32,math.ceil(spanx*scale)+2*pad)
    height=max(32,math.ceil(spany*scale)+2*pad)
    px=(tri[:,:,u_axis]-lo[u_axis])*scale+pad
    py=(hi[v_axis]-tri[:,:,v_axis])*scale+pad
    xy=np.rint(np.stack([px,py],axis=2)).astype(np.int32)
    # Draw far to near. Degenerate edge-on triangles aren't filled, but
    # wheel/body cutouts, source panel lines and actual outer boundaries remain.
    depth=tri[:,:,d_axis].mean(axis=1)
    depthrange=max(float(hi[d_axis]-lo[d_axis]),1e-9)
    z=np.clip(15+(depth-lo[d_axis])/depthrange*226,1,250).astype(np.uint8)
    visible_sign=np.sign(normal[:,d_axis]);face_n=normal*visible_sign[:,None]
    # Soft blue studio direction for legible shape and glazing differences.
    light=np.zeros(3,np.float32);light[d_axis]=.73;light[v_axis]=.58;light[u_axis]=-.36
    light=_unit(light)
    lum=np.clip(.27+.73*np.abs(face_n@light),0,1)
    role=slot//32
    factors=np.choose(role,[1.,.53,.64,.74,1.08])
    tone=np.clip(24+220*lum*factors,1,250).astype(np.uint8)
    area=(xy[:,1,0]-xy[:,0,0])*(xy[:,2,1]-xy[:,0,1])-(xy[:,1,1]-xy[:,0,1])*(xy[:,2,0]-xy[:,0,0])
    order=np.argsort(depth,kind="stable")
    order=order[area[order]!=0]
    # Packed contour channels in one raster pass: lum, normalized visible depth,
    # material role. PIL's polygons are native and inexpensive per triangle.
    im=Image.new("RGB",(width,height),(0,0,0));d=ImageDraw.Draw(im)
    polys=xy[order].reshape(-1,6).tolist()
    colors=np.stack([tone[order],z[order],slot[order]],axis=-1).tolist()
    for p,c in zip(polys,colors):d.polygon(p,fill=tuple(c))
    a=np.asarray(im)
    mask=a[:,:,0]>0
    if not np.any(mask):return None
    gray=a[:,:,0].astype(np.float32)/255
    dep=a[:,:,1].astype(np.int16);tag=a[:,:,2].astype(np.int16);shade=a[:,:,0].astype(np.int16)
    edge=np.zeros_like(mask)
    # Threshold neighboring Z/normal/material differences; normal-only edges
    # are deliberately subdued to avoid every tessellation triangle glowing.
    for dy,dx in ((0,1),(1,0)):
        bmask=np.roll(mask,(dy,dx),axis=(0,1))
        dz=np.abs(dep-np.roll(dep,(dy,dx),axis=(0,1)))
        ds=np.abs(shade-np.roll(shade,(dy,dx),axis=(0,1)))
        dt=np.abs(tag-np.roll(tag,(dy,dx),axis=(0,1)))
        edge|=mask&bmask&((dz>=12)|(ds>=48)|(dt>=14))
    mask_img=Image.fromarray(np.uint8(mask)*255)
    outer=(np.asarray(mask_img.filter(ImageFilter.MaxFilter(3)))>0)&~mask
    contour=mask&~(np.asarray(mask_img.filter(ImageFilter.MinFilter(3)))>0)
    rgb=np.stack([12+gray*40,28+gray*77,47+gray*105],axis=2)
    rgb[edge]=.42*rgb[edge]+.58*np.array([84,151,193])
    rgb[contour]=[109,192,234];rgb[outer]=[68,129,169]
    alpha=np.where(mask,255,np.where(outer,150,0)).astype(np.uint8)
    out=np.dstack([np.uint8(np.clip(rgb,0,255)),alpha])
    return Image.fromarray(out,"RGBA")

def current_car_scan(parts,doc):
    """Return cached orthographic scan image set for the currently loaded car.
    Shape key hashes original preview coordinates, normals and index buffers;
    mere changes to paint factors do not rerasterize a scan.
    """
    eligible=_car_parts(parts,doc)
    if not eligible:return None
    key=hashlib.blake2b(digest_size=16)
    for mid,slot,v,n,ix,name in eligible:
        key.update(struct.pack("<qqii",int(mid),int(slot),len(v),len(ix)))
        key.update(np.ascontiguousarray(v,dtype="<f4").tobytes())
        key.update(np.ascontiguousarray(n,dtype="<f4").tobytes())
        key.update(np.ascontiguousarray(ix,dtype="<u4").tobytes())
    digest=key.hexdigest()
    if digest in _CAR_SCANS:
        value=_CAR_SCANS.pop(digest);_CAR_SCANS[digest]=value
        return value
    source=_car_geo(eligible)
    if source is None:return None
    tri,norm,slots,lo,hi,nmaterials=source
    dim=hi-lo;long_axis=0 if dim[0]>=dim[2] else 2
    side=_view_projection(tri,norm,slots,lo,hi,"side",long_axis,(1110,340))
    top=_view_projection(tri,norm,slots,lo,hi,"top",long_axis,(1110,425))
    if side is None or top is None:return None
    value={"key":digest,"side":side,"top":top,"triangles":len(tri),"materials":nmaterials,
           "axes":"X/Y" if long_axis==0 else "Z/Y"}
    _CAR_SCANS[digest]=value
    while len(_CAR_SCANS)>4:_CAR_SCANS.popitem(last=False)
    return value

def paste_scan(im,scan_image,r):
    """Place orthographic image centered in a panel without distortion."""
    x0,y0,x1,y1=r
    target=scan_image.copy();target.thumbnail((int(x1-x0),int(y1-y0)),Image.Resampling.LANCZOS)
    x=int((x0+x1-target.width)/2);y=int((y0+y1-target.height)/2)
    im.paste(target,(x,y),target)

def _current_geometry(scan):
    im,d=base("Body geometry & scan",2,"Current imported vehicle / actual orthographic visual scan")
    panel(d,(252,196,1442,624),"Body side projection","Imported geometry / true scale proportions")
    grid(d,(283,283,1413,602),42)
    paste_scan(im,scan["side"],(299,292,1397,603))
    panel(d,(252,642,1442,1031),"Plan projection","Imported geometry / orthographic roof view")
    grid(d,(283,728,1413,1005),36)
    paste_scan(im,scan["top"],(303,737,1393,996))
    panel(d,(1460,196,1887,690),"Scan properties","Current fitted visual mesh")
    vals=[("Source","IMPORTED"),("Scan triangles",f"{scan['triangles']:,}"),("Material slots",str(scan["materials"])),("Projection","ORTHO"),("Side axes",scan["axes"]),("Scale","PREVIEW"),("Pose","FITTED"),("Telemetry","SIMULATED")]
    for i,(a,b) in enumerate(vals):
        yy=292+i*46;line(d,[(1482,yy+33),(1865,yy+33)],LINE,1);text(d,(1485,yy),a,19,SUB);text(d,(1855,yy),b,21,WHITE,mono=True,anchor="ra")
    panel(d,(1460,708,1887,1031),"Visual scan state")
    for i,(a,b,c) in enumerate([("Geometry input","IMPORTED",GREEN),("Side scan","PROJECTED",CYAN),("Top scan","PROJECTED",CYAN),("Outline","TRUE MESH",GREEN),("Vehicle data","VIRTUAL",MUTED)]):
        yy=778+i*43;dot(d,1492,yy+11,c,5);text(d,(1507,yy),a,18,TEXT);text(d,(1855,yy),b,18,c,True,anchor="ra")
    return im

def _current_alignment(scan):
    im=alignment();d=ImageDraw.Draw(im)
    # Replace fictional shape on left with the actual same source top scan.
    # Numerical values remain explicitly illustrative; no live suspension
    # calculations are asserted. Four callouts sit outside the panel drawing.
    # Source orientation may be 180 degrees or swapped X/Z. Never put
    # invented FL/FR/RL/RR callouts on an unverified physical corner.
    # Keep the separate, explicitly synthetic report at right.
    drawbox=(263,290,1008,1001)
    d.rectangle(drawbox,fill=CARD)
    grid(d,(279,311,990,980),38)
    text(d,(306,323),"TRUE IMPORTED PLAN VIEW",19,CYAN,True)
    text(d,(306,354),"Orientation preserved from current fitted mesh",17,SUB)
    paste_scan(im,scan["top"],(298,405,973,840))
    d.rounded_rectangle((304,872,966,964),7,fill=CARD2,outline=LINE)
    text(d,(325,887),"VISUAL MODEL",17,CYAN,True)
    text(d,(325,914),"Corner values at right are simulated examples.",20,TEXT)
    text(d,(325,940),"No wheel-angle or weight measurements inferred.",16,MUTED)
    d.rectangle((270,246,995,282),fill=CARD)
    text(d,(277,248),"Current imported silhouette / illustrative report",18,MUTED)
    return im

@lru_cache(maxsize=12)
def _dynamic_screen_payload(key,i,width):
    scan=_CAR_SCANS[key]
    im=_current_geometry(scan) if i==1 else _current_alignment(scan)
    if im.width!=width:im=im.resize((width,round(width*H/W)),Image.Resampling.LANCZOS)
    b=io.BytesIO();im.save(b,format="PNG",compress_level=4)
    return b.getvalue(),im.size

def current_diagnostic_payload(i,scan,width=1536):
    if scan is not None and i in (1,2):
        return _dynamic_screen_payload(scan["key"],i,width)
    return image_payload(i,width)

def save_current_screen_proofs(folder,scan):
    path=Path(folder);path.mkdir(parents=True,exist_ok=True)
    names=("telemetry","geometry","alignment","systems")
    combo=Image.new("RGB",(2*W,2*H),BG)
    for i,name in enumerate(names):
        im=(_current_geometry(scan) if i==1 else _current_alignment(scan) if i==2 else diagnostic_image(i)) if scan else diagnostic_image(i)
        im.save(path/("diagnostic-current-"+name+".png"))
        combo.paste(im,((i%2)*W,(i//2)*H))
    dst=path/"diagnostic-current-car-textures.png";combo.save(dst);return dst


