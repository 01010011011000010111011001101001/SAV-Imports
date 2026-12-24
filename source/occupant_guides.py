"""Offline donor occupant and wheel-face guides (never change vehicle geometry)."""
import numpy as np
from math import sin,cos,pi
GREEN=(.50,.85,.38)
AMBER=(1.,.74,.23)

def guide_lines(anchors,parts,masks,grip,width,floor):
    lines=[]
    def line(c,a,b):
        lines.append((c,np.asarray(a,dtype=float),np.asarray(b,dtype=float)))
    def ring(c,p,u,v,r,steps=28):
        p=np.asarray(p);u=np.asarray(u);v=np.asarray(v)
        for i in range(steps):
            a=2*pi*i/steps;b=2*pi*(i+1)/steps
            line(c,p+r*(cos(a)*u+sin(a)*v),p+r*(cos(b)*u+sin(b)*v))
    x,y,z=np.eye(3)
    for name,p in anchors.items():
        if name.startswith("wheel_"):
            ring(GREEN,p,y,z,.055);line(GREEN,p-.055*y,p+.055*y);line(GREEN,p-.055*z,p+.055*z)
    if not all(k in anchors for k in ("wheel_lf","wheel_rf","wheel_lr","wheel_rr")):
        return lines,None
    front=(np.asarray(anchors["wheel_lf"])+anchors["wheel_rf"])/2
    rear=(np.asarray(anchors["wheel_lr"])+anchors["wheel_rr"])/2
    forward=front-rear;forward[1]=0.;forward/=max(np.linalg.norm(forward),1e-10)
    floor_y=float(np.median(floor))
    hands=None
    if grip is not None and width>0:
        # Each hand is snapped to a real rim surface sample, rather than the hub.
        vertices=[]
        for (_,_,v,_,ix),mask in zip(parts,masks):
            if np.any(mask):vertices.append(v[np.unique(ix.reshape(-1,3)[mask])])
        if vertices:
            points=np.unique(np.round(np.vstack(vertices),5),axis=0)
            lo,hi=points.min(0),points.max(0);span=hi[0]-lo[0]
            if span>1e-4:
                hands=[]
                for sign in (-1,1):
                    side=points[points[:,0]<lo[0]+.18*span] if sign<0 else points[points[:,0]>hi[0]-.18*span]
                    target=np.median(side,0)
                    hands.append(side[np.argmin(np.linalg.norm(side-target,axis=1))])
                hands=np.asarray(hands)
    for name,p in anchors.items():
        if not name.startswith("seat_"):continue
        hip=np.asarray(p,dtype=float)
        chest=hip+.46*y-.07*forward;neck=chest+.13*y
        head=neck+.12*y
        line(AMBER,hip,chest);line(AMBER,chest,neck);line(AMBER,neck,head-.085*y)
        # Three orthogonal head rings stay recognizable from any camera.
        for u,v in ((x,y),(z,y),(x,z)):ring(AMBER,head,u,v,.09,20)
        for side,sign in enumerate((-1,1)):
            shoulder=chest+sign*.175*x
            thigh=hip+sign*.09*x; knee=thigh+.36*forward-.05*y
            foot=knee+.24*forward-.29*y;foot[1]=max(foot[1],floor_y+.06)
            line(AMBER,hip,thigh);line(AMBER,thigh,knee);line(AMBER,knee,foot)
            line(AMBER,foot,foot+.13*forward)
            hand=hands[side] if name=="seat_dside_f" and hands is not None else knee+.06*y
            elbow=(shoulder+hand)*.5-.09*y-.07*forward
            line(AMBER,chest,shoulder);line(AMBER,shoulder,elbow);line(AMBER,elbow,hand)
            ring(AMBER,hand,y,z,.018,12)
    return lines,hands
