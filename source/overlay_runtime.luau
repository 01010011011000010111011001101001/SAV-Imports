-- SAV Imports generic Story Mode overlay. No weapons, handling edits or stock replacements.
local PI=math.pi
local ATAN2=math.atan2 or function(y,x) return math.atan(y,x) end
local function C(n,s,...)
 local ok,a,b,c=pcall(vise.native.call,n,s,...);if ok then return a,b,c end
end
local function note(s) vise.log("SAV Imports: "..s) end
-- Verbose input/hinge telemetry is opt-in. It must not change any native
-- sampling, fallback state, pose interpolation, or light behavior.
local TRACE_DIAGNOSTICS=DIAGNOSTICS==true or type(DIAG_BONES)=="table"
local function exists(h) return type(h)=="string" and vise.native.handle_valid(h) and C("ENTITY::DOES_ENTITY_EXIST","h->b",h)==true end
local function same(h,id) return exists(h) and tostring(C("ENTITY::GET_ENTITY_MODEL","h->u64",h)):upper()==id:upper() end
local function alpha(h,a) C("ENTITY::SET_ENTITY_ALPHA","h,i32,b->",h,a,false) end
local function visible(h,v) C("ENTITY::SET_ENTITY_VISIBLE","h,b->",h,v) end
local function freeze(h,v) C("ENTITY::FREEZE_ENTITY_POSITION","h,b->",h,v) end
local function move(h,x,y,z) C("ENTITY::SET_ENTITY_COORDS_NO_OFFSET","h,v3,b,b,b,f32->",h,x,y,z,false,false,false,0) end
local function request(id) C("STREAMING::REQUEST_MODEL","u64->",id) end
local function release(id) C("STREAMING::SET_MODEL_AS_NO_LONGER_NEEDED","u64->",id) end
local function clean(h,id)
 if same(h,id) then C("ENTITY::DETACH_ENTITY","h,b,b->",h,false,false);C("OBJECT::DELETE_OBJECT","buf->",buffer.fromstring(h)) end
end
-- CALIBRATION_HELPERS
-- NATIVE_ATTACHMENT_HELPER
local function transpose(m) return {m[1],m[4],m[7],m[2],m[5],m[8],m[3],m[6],m[9]} end
local I=R(0,0,0)
local function localPoint(a,o,p)
 local dx,dy,dz=p[1]-o[1],p[2]-o[2],p[3]-o[3]
 return {dx*a[1]+dy*a[4]+dz*a[7],dx*a[2]+dy*a[5]+dz*a[8],dx*a[3]+dy*a[6]+dz*a[9]}
end
local function transformAround(a,o,p,delta,travel)
 -- Mesh vertices retain the fitted car's origin. Cancel the rotation's pivot displacement.
 local target=mul(a,delta)
 local hub=framePoint(o,a,p[1],p[2],p[3]+(travel or 0))
 return {hub[1]-target[1]*p[1]-target[2]*p[2]-target[3]*p[3],
         hub[2]-target[4]*p[1]-target[5]*p[2]-target[6]*p[3],
         hub[3]-target[7]*p[1]-target[8]*p[2]-target[9]*p[3]},target
end
local function sampled(q,i,a,o)
 local p=q.probes[i]
 if not p or not same(p.h,PROBE_ID) then return nil end
 local b=basis(C,p.h);if not b then return nil end
 local relative=mul(transpose(a),b)
 if not p.neutral then p.neutral=relative end
 local delta=mul(relative,transpose(p.neutral))
 local x,y,z=C("ENTITY::GET_WORLD_POSITION_OF_ENTITY_BONE","h,i32->v3",q.car,p.index)
 local dz=0
 if finite(x) and finite(y) and finite(z) then
  local v=localPoint(a,o,{x,y,z})
  if not p.rest then p.rest=v end
  dz=math.max(-.19,math.min(.19,v[3]-p.rest[3]))
 end
 return delta,dz
end
local function hingeRotation(axis,degrees)
 local x,y,z=axis[1],axis[2],axis[3]
 local a=math.rad(degrees);local c,s=math.cos(a),math.sin(a);local t=1-c
 return {t*x*x+c,t*x*y-s*z,t*x*z+s*y,t*y*x+s*z,t*y*y+c,t*y*z-s*x,t*z*x-s*y,t*z*y+s*x,t*z*z+c}
end
-- Same independent rear-slip visual model used by the Deluxo.
local function rearBurnoutVelocity(q,longitudinal,dt,active)
 local excess=q.burnoutVisualSlip or 0
 local target=active and math.max(0,18-math.abs(longitudinal)) or 0
 local step=math.max(0,math.min(.08,dt))*(active and 48 or 65)
 excess=excess+math.max(-step,math.min(step,target-excess))
 q.burnoutVisualSlip=excess
 if active and math.abs(longitudinal)>.8 then q.burnoutDirection=longitudinal<0 and -1 or 1
 elseif active and not q.burnoutWasActive then q.burnoutDirection=1 end
 q.burnoutWasActive=active
 return longitudinal+(q.burnoutDirection or 1)*excess
end
-- Frame generation cannot infer spoke motion when a wheel advances through
-- a large angle between true game frames. Keep exact low-speed rolling,
-- then smoothly compress visual speed; never modify donor physics.
local function visibleWheelStep(velocity,radius,dt)
 if not finite(radius) or radius<=.01 or not finite(velocity) or not finite(dt) or dt<=0 then return 0 end
 local desired=math.deg(velocity*dt/radius)
 local limit=math.min(22,720*dt)
 local magnitude=math.abs(desired);local knee=limit*.60
 if magnitude>knee then
  local remaining=limit-knee
  magnitude=knee+remaining*(1-math.exp(-(magnitude-knee)/remaining))
 end
 return desired<0 and -magnitude or magnitude
end
local HAS_LAMPS=false
for _,part in ipairs(PARTS) do if part.role=="light" then HAS_LAMPS=true end end
local function hazardPulse(q,dt)
 local left=C("VEHICLE::_GET_LIGHTS_STATE","h,u32->b",q.car,0xE91D4563)==true
 local right=C("VEHICLE::_GET_LIGHTS_STATE","h,u32->b",q.car,0xF9C8D7FC)==true
 local active=left and right
 local flags=C("VEHICLE::_GET_LIGHTS_FLAG","h,u32->b",q.car,0xE91D4563)==true
         and C("VEHICLE::_GET_LIGHTS_FLAG","h,u32->b",q.car,0xF9C8D7FC)==true
 if not (active or flags) then q.hazardAge=nil;q.hazardNativePhase=nil;return false end
 q.hazardAge=(q.hazardAge or 0)+dt
 if flags and not active then q.hazardNativePhase=true end
 if q.hazardNativePhase then return active end
 return q.hazardAge%0.80<.44
end
local function liveLampState(q,assembly,speed)
 if assembly or not HAS_LAMPS then return false,false end
 local head=C("VEHICLE::_GET_LIGHTS_STATE","h,u32->b",q.car,0xE3A0BAC9)==true or C("VEHICLE::_GET_LIGHTS_STATE","h,u32->b",q.car,0xC6A2C4F2)==true
 local nativeBrake=C("VEHICLE::_GET_LIGHTS_STATE","h,u32->b",q.car,0x6D5BC0DC)==true
 local driver=C("VEHICLE::GET_PED_IN_VEHICLE_SEAT","h,i32,b->h",q.car,-1,false)
 local ped=C("PLAYER::PLAYER_PED_ID","->h")
 local playerDriving=exists(ped) and driver==ped
 local amount=nil
 local brake=false
 if playerDriving then
  amount=C("PAD::GET_CONTROL_NORMAL","i32,u32->f32",0,0x6E1F639B)
  -- Player pedal wins over a sticky donor flag; reversing also lights the rear brake surfaces.
  brake=(finite(amount) and amount>.045) or (finite(speed) and speed<-.30)
 elseif exists(driver) then
  brake=nativeBrake or (finite(speed) and speed<-.30)
 end
 if TRACE_DIAGNOSTICS then
  local signal=tostring(head)..":"..tostring(nativeBrake)..":"..tostring(playerDriving)..":"..tostring(brake)
  if q.lastLampSignal~=signal then
   note("Lamp trace: head="..tostring(head).." donorBrake="..tostring(nativeBrake).." player="..tostring(playerDriving).." pedal="..tostring(amount).." brake="..tostring(brake))
   q.lastLampSignal=signal
  end
 end
 return head,brake
end
-- Only the actual right-side passenger entry or exit may drive a synthetic
-- passenger door. Manual control is independent of the driver's door.
local function passengerFallback(q,dt)
 local ped=C("PLAYER::PLAYER_PED_ID","->h")
 if not exists(ped) then return q.passengerManual==true end
 local entering=C("PED::GET_VEHICLE_PED_IS_ENTERING","h->h",ped)
 local seat=C("PED::GET_SEAT_PED_IS_TRYING_TO_ENTER","h->i32",ped)
 local passenger=C("VEHICLE::GET_PED_IN_VEHICLE_SEAT","h,i32,b->h",q.car,0,false)==ped
 local attempt=entering==q.car and seat==0
 q.passengerHold=math.max(0,(q.passengerHold or 0)-dt)
 if attempt or (q.wasPassenger and not passenger) then q.passengerHold=.95 end
 q.wasPassenger=passenger
 local auto=attempt or q.passengerHold>0
 if TRACE_DIAGNOSTICS then
  local signal=tostring(attempt)..":"..tostring(passenger)..":"..tostring(auto)..":"..tostring(q.passengerManual)
  if q.entrySignal~=signal then
   note("Passenger entry trace: target="..tostring(entering==q.car).." seat="..tostring(seat).." seated="..tostring(passenger).." auto="..tostring(auto).." manual="..tostring(q.passengerManual))
   q.entrySignal=signal
  end
 end
 return auto or q.passengerManual==true
end
-- Independent door angle and glass travel from a verified window-mover joint.
-- Subtract vertical glass travel before solving the planar hinge angle.
local function solveWindowMotion(rest,slide,v)
 local f=math.max(0,math.min(1,(v[3]-rest[3])/slide[3]))
 local rx,ry=rest[1]+slide[1]*f,rest[2]+slide[2]*f
 local length=math.sqrt(rx*rx+ry*ry)
 local actual=math.sqrt(v[1]*v[1]+v[2]*v[2])
 if length<.1 or math.abs(actual-length)>.10 then return nil end
 local angle=math.abs(math.deg(ATAN2(rx*v[2]-ry*v[1],rx*v[1]+ry*v[2])))
 if angle>100 then return nil end
 return angle,f
end
local function donorWindowMotion(q,a,o,index)
 local conf=WINDOW_MOTION and WINDOW_MOTION[index+1]
 if not conf then return nil end
 -- render() clears this instance-local cache every pose evaluation. The
 -- hinge, its own pane and mirrored slider share one sample per side.
 -- Cache even unavailable readings for consistency within that frame only.
 local cache=q.windowFrame
 local cached=cache and cache[index]
 if cached~=nil then
  if cached==false then return nil end
  return cached[1],cached[2]
 end
 local hx,hy,hz=C("ENTITY::GET_WORLD_POSITION_OF_ENTITY_BONE","h,i32->v3",q.car,conf[1])
 local wx,wy,wz=C("ENTITY::GET_WORLD_POSITION_OF_ENTITY_BONE","h,i32->v3",q.car,conf[2])
 if not (finite(hx) and finite(hy) and finite(hz) and finite(wx) and finite(wy) and finite(wz)) then
  if cache then cache[index]=false end
  return nil
 end
 local v=localPoint(a,{hx,hy,hz},{wx,wy,wz})
 local angle,fraction=solveWindowMotion(conf[3],conf[4],v)
 if cache then cache[index]=angle~=nil and {angle,fraction} or false end
 return angle,fraction
end
-- Read each hinge once per frame, share its animation with all child light surfaces.
-- Use the opposite-side fitted axis, never the driver door's open/closed state.
local function panelRatio(q,i,k,a,o,dt)
 q.panelRatios=q.panelRatios or {};q.panelFrame=q.panelFrame or {}
 local index=k.doorIndex
 if q.panelFrame[index]~=nil then return q.panelFrame[index] end
 local raw=C("VEHICLE::GET_VEHICLE_DOOR_ANGLE_RATIO","h,i32->f32",q.car,index)
 local ratio=finite(raw) and math.min(1,math.abs(raw)) or 0
 local fully=C("VEHICLE::IS_VEHICLE_DOOR_FULLY_OPEN","h,i32->b",q.car,index)
 local prev=q.panelRatios[index] or 0
 local bone=sampled(q,i,a,o)
 -- A genuine independent animated hinge may be usable even when the ratio is zero.
 if bone and k.motionAngle>0 then
  local cosine=math.max(-1,math.min(1,(bone[1]+bone[5]+bone[9]-1)*.5))
  local measured=math.min(1,math.deg(math.acos(cosine))/k.motionAngle)
  if measured>.015 then ratio=math.max(ratio,measured) end
 end
 -- Native continuous angles take precedence. If only an open flag is available,
 -- animate using a smooth mirrored hinge swing, with separate state per side.
 local measured=donorWindowMotion(q,a,o,index)
 -- Direct calibrated motion is authoritative when the native ratio is dead.
 -- Preserve an independent explicit manual toggle.
 if measured~=nil and k.motionAngle>0 and index==1 then
  ratio=math.max(ratio,math.min(1,measured/72.5))
  if ratio<.025 then ratio=0 end
  if q.passengerManual then ratio=1 end
 end
 local value=ratio
 if ratio<=.005 and not (measured~=nil and index==1) then
  local target=(fully==true or (index==1 and passengerFallback(q,dt))) and 1 or 0
  local step=dt*(target>prev and 3.5 or 4.5)
  value=prev+math.max(-step,math.min(step,target-prev))
 end
 -- Passenger-side trace is deliberately throttled: state changes plus a two-second heartbeat.
 -- This distinguishes a failed native signal from a failed visual animation during the next live test.
 if TRACE_DIAGNOSTICS and index==1 then
  local probe=q.probes[i];local signal=tostring(fully)..":"..tostring(finite(raw) and math.floor(raw*20+.5) or "unavailable")
  q.passengerTraceTime=(q.passengerTraceTime or 0)+dt
  if q.passengerTrace~=signal or q.passengerTraceTime>=2 then
   note("Passenger hinge trace: ratio="..tostring(raw).." full="..tostring(fully).." bone="..tostring(probe and probe.index).." visual="..string.format("%.3f",value))
   q.passengerTrace=signal;q.passengerTraceTime=0
  end
 end
 q.panelRatios[index]=value;q.panelFrame[index]=value
 if (prev<=.01 and value>.01) or (prev>.01 and value<=.01) then
  note("Panel "..index.." motion: "..(value>.01 and "opening" or "closed").."; native ratio="..tostring(raw).." fully open="..tostring(fully))
 end
 return value
end
-- Damage alignment is deliberately limited to a measured displacement of the
-- native chassis. Permanent deformation is a scalar, NOT a dent vector.
-- Never invent offsets, alter driver physics, or guess skeleton indexes.
local function damageLocalPoint(q,index,a,o)
 local x,y,z=C("ENTITY::GET_WORLD_POSITION_OF_ENTITY_BONE","h,i32->v3",q.car,index)
 if not (finite(x) and finite(y) and finite(z)) then return nil end
 return localPoint(a,o,{x,y,z})
end
local function captureDamageBaseline(q,a,o)
 if q.damageAnchors~=nil then return end
 q.damageAnchors={};q.damageShift={0,0,0};q.damageGoal={0,0,0};q.damageTime=0
 local value=C("VEHICLE::_GET_VEHICLE_PERMANENT_DEFORMATION","h->f32",q.car)
 if finite(value) then q.damageBaseline=value end
 local known={}
 for _,name in ipairs({"chassis","chassis_dummy"}) do
  local index=C("ENTITY::GET_ENTITY_BONE_INDEX_BY_NAME","h,str->i32",q.car,name)
  if finite(index) and index>=0 and index%1==0 and not known[index] then
   local rest=damageLocalPoint(q,index,a,o)
   if rest and math.sqrt(rest[1]^2+rest[2]^2+rest[3]^2)<.75 then
    known[index]=true;table.insert(q.damageAnchors,{name=name,index=index,rest=rest})
   end
  end
 end
 note("Damage alignment: baseline="..tostring(q.damageBaseline).."; measured root anchors="..#q.damageAnchors.." (no anchor means unchanged alignment)")
end
local function damageChassisShift(q,a,o,dt,assembly)
 if assembly then return {0,0,0} end
 if not q.damageAnchors or not finite(q.damageBaseline) then return {0,0,0} end
 q.damageTime=q.damageTime+dt
 if q.damageTime>=.20 then
  q.damageTime=0
  local value=C("VEHICLE::_GET_VEHICLE_PERMANENT_DEFORMATION","h->f32",q.car)
  if finite(value) then
   local changed=math.abs(value-q.damageBaseline)>.001
   local goal={0,0,0};local count=0;local valid=true;local first=nil
   if changed then
    for _,anchor in ipairs(q.damageAnchors) do
     local v=damageLocalPoint(q,anchor.index,a,o)
     if not v then valid=false;break end
     local d={v[1]-anchor.rest[1],v[2]-anchor.rest[2],v[3]-anchor.rest[3]}
     if math.sqrt(d[1]^2+d[2]^2+d[3]^2)>.35 then valid=false;break end
     if first and math.sqrt((first[1]-d[1])^2+(first[2]-d[2])^2+(first[3]-d[3])^2)>.035 then valid=false;break end
     first=first or d;count=count+1;for j=1,3 do goal[j]=goal[j]+d[j] end
    end
   end
   -- A damaged scalar without coherent movement is telemetry only.
   if valid and count>0 then for j=1,3 do goal[j]=goal[j]/count end
   else goal={0,0,0} end
   q.damageGoal=goal
   if q.damageLast==nil or math.abs(value-q.damageLast)>.005 or math.sqrt((goal[1]-(q.damageLoggedX or 0))^2+(goal[2]-(q.damageLoggedY or 0))^2+(goal[3]-(q.damageLoggedZ or 0))^2)>.01 then
    note(string.format("Damage trace: %.4f; chassis correction %.3f, %.3f, %.3f m; anchors=%d; coherent=%s",value,goal[1],goal[2],goal[3],count,tostring(valid)))
    q.damageLast=value;q.damageLoggedX=goal[1];q.damageLoggedY=goal[2];q.damageLoggedZ=goal[3]
   end
  end
 end
 local blend=math.min(1,dt*12)
 for j=1,3 do q.damageShift[j]=q.damageShift[j]+(q.damageGoal[j]-q.damageShift[j])*blend end
 return q.damageShift
end
-- Diagnostic only. Use the exact reviewed donor skin joint order, not
-- arbitrary index scans. Reject invalid/out-of-car positions. No bone writes.
local function traceWindowBones(q,a,o,dt,assembly)
 if assembly or not DIAG_BONES then return end
 q.windowTraceTime=(q.windowTraceTime or 0)+dt
 if q.windowTraceTime<.20 then return end
 q.windowTraceTime=0;q.windowTraceRest=q.windowTraceRest or {};q.windowTraceLast=q.windowTraceLast or {}
 for _,rec in ipairs(DIAG_BONES) do
  local name,index=rec[1],rec[2]
  local x,y,z=C("ENTITY::GET_WORLD_POSITION_OF_ENTITY_BONE","h,i32->v3",q.car,index)
  if finite(x) and finite(y) and finite(z) then
   local v=localPoint(a,o,{x,y,z})
   if math.abs(v[1])<4 and math.abs(v[2])<6 and math.abs(v[3])<4 then
    if not q.windowTraceRest[name] then
     q.windowTraceRest[name]=v;q.windowTraceLast[name]=v
     note(string.format("Window bone baseline: %s index=%d local=%.3f,%.3f,%.3f",name,index,v[1],v[2],v[3]))
    else
     local old=q.windowTraceLast[name]
     local dx,dy,dz=v[1]-old[1],v[2]-old[2],v[3]-old[3]
     if dx*dx+dy*dy+dz*dz>.000025 then
      local base=q.windowTraceRest[name];q.windowTraceLast[name]=v
      note(string.format("Window bone motion: %s index=%d delta=%.3f,%.3f,%.3f m",name,index,v[1]-base[1],v[2]-base[2],v[3]-base[3]))
     end
    end
   elseif not q.windowTraceRest[name] then
    q.windowTraceRest[name]=false
    if not q.windowTraceLast[name] then note("Window bone invalid position: "..name.." index="..index);q.windowTraceLast[name]=true end
   end
  elseif not q.windowTraceLast[name] then note("Window bone unavailable: "..name.." index="..index);q.windowTraceLast[name]=true end
 end
end
local function steeringMotionAngle(k,steer,bone)
 if not bone then return math.max(-115,math.min(115,steer*(k.steeringDirection or -1)*115/55)) end
 local axis=k.motionAxis
 local sx,sy,sz=bone[8]-bone[6],bone[3]-bone[7],bone[4]-bone[2]
 local sine=math.sqrt(sx*sx+sy*sy+sz*sz)*.5
 local cosine=math.max(-1,math.min(1,(bone[1]+bone[5]+bone[9]-1)*.5))
 local direction=sx*axis[1]+sy*axis[2]+sz*axis[3]>=0 and 1 or -1
 local angle=direction*math.deg(ATAN2(sine,cosine))
 if k.steeringDirectionInferred then
  -- Use measured donor twist magnitude, but sign follows actual front steer.
  if math.abs(steer)>.5 then angle=(steer>0 and 1 or -1)*k.steeringDirection*math.abs(angle)
  else angle=steer*k.steeringDirection*115/55 end
 elseif k.steeringDirection==1 then angle=-angle end
 return angle
end
local function render(q,dt,assembly)
 if not same(q.car,DONOR) then return false end
 local a,o=basis(C,q.car);if not a then return false end
 -- Distance-integrated phase, not aliased bone orientation at high speed.
 local _,speed=C("ENTITY::GET_ENTITY_SPEED_VECTOR","h,b->v3",q.car,true)
 if not finite(speed) or math.abs(speed)>200 then
  local x,y,z=C("ENTITY::GET_ENTITY_VELOCITY","h->v3",q.car)
  speed=finite(x) and finite(y) and finite(z) and math.max(-200,math.min(200,x*a[2]+y*a[5]+z*a[8])) or 0
 end
 dt=math.max(0,math.min(.10,dt))
 local burnout=not assembly and C("VEHICLE::IS_VEHICLE_IN_BURNOUT","h->b",q.car)==true
 local rearSpeed=rearBurnoutVelocity(q,speed,dt,burnout)
 local steer=C("VEHICLE::_GET_VEHICLE_STEERING_ANGLE","h->f32",q.car)
 steer=finite(steer) and (math.abs(steer)<1.2 and math.deg(steer) or steer) or 0
 steer=math.max(-70,math.min(70,steer))
 q.roadCheck=true
 local headOn,braking=liveLampState(q,assembly,speed)
 local hazards=not assembly and HAS_LAMPS and hazardPulse(q,dt)
 traceWindowBones(q,a,o,dt,assembly)
 local chassisShift=damageChassisShift(q,a,o,dt,assembly)
 local worldShift=framePoint({0,0,0},a,chassisShift[1],chassisShift[2],chassisShift[3])
 q.lightOn=q.lightOn or {};q.panelFrame={};q.windowFrame=WINDOW_MOTION and {} or nil;q.freeMotion=q.freeMotion or {};q.motionMiss=q.motionMiss or {}
 local parentFrame,wheelStep={},{};q.spinAccessory=q.spinAccessory or {}
 for i,k in ipairs(PARTS) do
  local h=q.parts[i];if not same(h,k.id) then return false end
  local delta,dz=I,0
  local glassShift=nil
  if not assembly and k.role~="body" and k.role~="spin" then
   if k.role=="door" or k.role=="panel" or (k.role=="light" and k.doorIndex>=0) then
    local ratio=panelRatio(q,i,k,a,o,dt)
    delta=hingeRotation(k.motionAxis,ratio*k.motionAngle)
   elseif k.role=="window" then
    local ratio=q.panelFrame[k.doorIndex] or 0
    local _,fraction=donorWindowMotion(q,a,o,k.doorIndex)
    -- Coquette exposes the driver window control. Mirror its slider travel
    -- to the passenger pane, while its separately opening door may lower the glass.
    if k.doorIndex==1 and WINDOW_MOTION then
     local _,leftFraction=donorWindowMotion(q,a,o,0)
     if leftFraction~=nil then fraction=ratio>.05 and math.max(leftFraction,fraction or 0) or leftFraction end
    end
    delta=hingeRotation(k.motionAxis,ratio*k.motionAngle)
    if fraction then
     local d=k.windowTravel
     glassShift=mul(a,delta)
     local t=math.max(0,math.min(1,(fraction-.5)*2))
     local curve=t*t*(3-2*t)
     glassShift=framePoint({0,0,0},glassShift,d[1]*curve,d[2]*fraction,d[3]*fraction)
    end
   elseif k.role~="light" then
   local bone,travel=sampled(q,i,a,o)
   if bone then
    delta=bone;dz=k.role=="wheel" and travel or 0
    if rotError(bone,I)>.0003 then q.probes[i].animated=true end
   end
   -- Keep native suspension travel, but integrate rolling from signed velocity.
   -- This avoids wrap/alias jumps when animated wheel bones sample sparsely.
   local animated=q.probes[i] and q.probes[i].animated and bone
   if k.role=="wheel" then
    local velocity=k.front and speed or rearSpeed
    wheelStep[i]=-visibleWheelStep(velocity,k.radius,dt)
    q.spin[i]=((q.spin[i] or 0)+wheelStep[i])%360
    -- Fitted mesh already has its static camber. Spin around its
    -- actual tilted axle, then steer the complete assembly, not around
    -- the donor's upright X axis (which would cause cyclic wobble).
    local spinRotation=k.wheelSpinAxis and hingeRotation(k.wheelSpinAxis,q.spin[i]) or R(q.spin[i],0,0)
    delta=mul(R(0,0,k.front and steer or 0),spinRotation)
   elseif k.role=="steering" then
    delta=hingeRotation(k.motionAxis,steeringMotionAngle(k,steer,animated and bone or nil))
   end
   end
  end
  local xyz,target
  if k.role=="spin" then
   -- Compose the independent spin in its confirmed parent's already-sampled
   -- pose. Its own pivot remains attached even when a door/hatch/wheel moves.
   local parent=parentFrame[k.spinParentIndex];if not parent then return false end
   local step=0
   if not assembly then
    if k.spinMode=="continuous" then step=k.spinRPM*6*dt
    elseif k.spinMode=="wheel" then step=(wheelStep[k.spinWheelIndex] or 0)*k.spinRatio end
   end
   q.spinAccessory[i]=((q.spinAccessory[i] or 0)+step*k.spinDirection)%360
   xyz,target=transformAround(parent[2],parent[1],k.pivot,hingeRotation(k.spinAxis,q.spinAccessory[i]),0)
  else
   xyz,target=transformAround(a,o,k.pivot,delta,dz)
   if glassShift then for j=1,3 do xyz[j]=xyz[j]+glassShift[j] end end
   -- Keep all chassis-mounted rigid parts coherent. Wheels stay on their own donor wheel fit.
   if k.role~="wheel" then for j=1,3 do xyz[j]=xyz[j]+worldShift[j] end end
  end
  parentFrame[i]={xyz,target}
  local continuous=FG_WHEEL_MODE and not assembly and (k.role=="wheel" or k.role=="spin")
  if continuous then
   -- Experimental A/B route: detach once and never renew the attachment
   -- at each roll sample. Preserve exactly the same fitted wheel pose,
   -- speed phase, steering, suspension and burnout mathematics.
   local stuck=nativeRoadPart(q,h,a,o,xyz,target,false)
   if not stuck then
    if not q.freeMotion[i] then freeze(h,true);q.freeMotion[i]=true end
    move(h,xyz[1],xyz[2],xyz[3]);local rx,ry,rz=toNative(q.calibration,target)
    C("ENTITY::SET_ENTITY_ROTATION","h,v3,i32,b->",h,rx,ry,rz,2,true)
   elseif not nativeRoadPart(q,h,a,o,xyz,target,true) then return false end
  elseif not nativeRoadPart(q,h,a,o,xyz,target,true) then
   -- A single missed attachment sample must not dismantle the whole car at speed.
   -- Keep all parts on the same sampled chassis pose while retrying their native mounts.
   q.motionMiss[i]=(q.motionMiss[i] or 0)+1
   if not assembly and q.motionMiss[i]>12 then return false end
   move(h,xyz[1],xyz[2],xyz[3]);local rx,ry,rz=toNative(q.calibration,target)
   C("ENTITY::SET_ENTITY_ROTATION","h,v3,i32,b->",h,rx,ry,rz,2,true)
  else q.motionMiss[i]=0 end
  if assembly then q.targets[i]={xyz,target}
  elseif k.role=="light" then
   local on=(k.lightMode=="head" and headOn) or (k.lightMode=="tail" and headOn) or (k.lightMode=="brake" and (braking or hazards))
   if q.lightOn[i]~=on then visible(h,on);alpha(h,on and 255 or 0);q.lightOn[i]=on end
  end
 end
 return true
end
-- Separate queue and live FIFO for every installed vehicle script. Never
-- share animation, attachment, or ownership state between fitted copies.
local job,late=nil,nil
local garage={cars={},queue=0,limit=4,wait=0,blocked=nil,blockedAge=0}
local stageLane=tonumber((SAV_IMPORT_ID or "000"):sub(-3),16) or 0
local otherAssemblies={}
local claimTime=0
local function emitSpawn(state,message)
 if SAV_IMPORT_ID and vise.events and type(vise.events.emit)=="function" then
  pcall(vise.events.emit,"sav.imports.spawn_status.v1",{id=SAV_IMPORT_ID,state=state,message=message})
 end
end
-- Serialize subsurface assembly only, not live vehicles or model queues.
-- Different models may share a donor hash; never compete for one staged
-- native handle. Expiring heartbeats and separate staging lanes add safety.
local function announceAssembly(active)
 if SAV_IMPORT_ID and vise.events and type(vise.events.emit)=="function" then
  pcall(vise.events.emit,"sav.imports.assembly.v1",{id=SAV_IMPORT_ID,active=active})
 end
end
if vise.events and type(vise.events.on)=="function" then
 vise.events.on("sav.imports.assembly.v1",function(data)
  if type(data)~="table" or type(data.id)~="string" or data.id==SAV_IMPORT_ID then return end
  if data.active==true then otherAssemblies[data.id]=5
  elseif data.active==false then otherAssemblies[data.id]=nil end
 end)
end
local function occupiedByPlayer(q)
 local p=C("PLAYER::PLAYER_PED_ID","->h")
 return exists(p) and C("PED::GET_VEHICLE_PED_IS_USING","h,b->h",p,false)==q.car
end
local function canEvict(q)
 if not q or not q.deployed or not q.ownedDonor then return false end
 if not same(q.car,DONOR) then return true end
 if occupiedByPlayer(q) then return false end
 -- Use the exact native passenger count when available, with reviewed
 -- donor seat bones as fallback; do not assume every car is a two-seater.
 local nativeCount=C("VEHICLE::GET_VEHICLE_MAX_NUMBER_OF_PASSENGERS","h->i32",q.car)
 local seats=DONOR_SEATS or 0
 if finite(nativeCount) and nativeCount>=0 and nativeCount<=64 and nativeCount%1==0 then
  seats=math.max(seats,nativeCount+1)
 end
 if seats<1 or seats>65 then return false end
 for seat=-1,seats-2 do
  local ok,ped=pcall(vise.native.call,"VEHICLE::GET_PED_IN_VEHICLE_SEAT","h,i32,b->h",q.car,seat,false)
  if not ok or exists(ped) then return false end
 end
 return true
end
local function selectedLive()
 for i=#garage.cars,1,-1 do
  local q=garage.cars[i]
  if same(q.car,DONOR) and occupiedByPlayer(q) then return q,i end
 end
 return garage.cars[#garage.cars],#garage.cars
end
local function getStaging(q,i)
 return q.sx+((i-1)%4-1.5)*6,q.sy+math.floor((i-1)/4)*6,q.under
end
local function findObject(q,i,id)
 local x,y,z=getStaging(q,i)
 local center=nil
 for _,k in ipairs(PARTS) do if k.id==id then center=k.lookupCenter;break end end
 local function at(px,py,pz,r,checkOrigin)
  for _,mission in ipairs({false,true}) do
   local h=C("OBJECT::GET_CLOSEST_OBJECT_OF_TYPE","v3,f32,u64,u64,b->h",px,py,pz,r,id,0,mission)
   if same(h,id) then
    if not checkOrigin then return h end
    local o=coordinates(C,h,0,0,0)
    if o and (o[1]-x)^2+(o[2]-y)^2+(o[3]-z)^2<=2.25 then return h end
   end
  end
 end
 -- Some native object searches use drawable bounds rather than entity
 -- origin. Query both while requiring the widened hit's exact staging origin.
 local h=at(x,y,z,2.5,false)
 if h then return h end
 if center then
  local cx,cy,cz=center[1],center[2],center[3]
  local distance=math.sqrt(cx*cx+cy*cy+cz*cz)
  if distance>0.1 then
   h=at(x+cx,y+cy,z+cz,2.5,true)
   if h then return h end
   return at(x,y,z,math.min(25,math.max(2.5,distance+1.5)),true)
  end
 end
end
local function findCar(q,z)
 for _,flag in ipairs({70,0}) do
  local h=C("VEHICLE::GET_CLOSEST_VEHICLE","v3,f32,u64,i32->h",q.sx,q.sy,z,1.1,DONOR,flag)
  if same(h,DONOR) then return h end
 end
end
local function restoreDonor(q)
 if not same(q.car,DONOR) then return end
 alpha(q.car,255);visible(q.car,true);freeze(q.car,false)
 if not q.deployed then move(q.car,q.x,q.y,q.z+.35) end
end
local function releaseIdleModels()
 -- A parked-copy cleanup must not release models another job is loading.
 if not garage.requests or job or late or #garage.cars>0 or next(otherAssemblies) then return end
 for _,k in ipairs(PARTS) do release(k.id) end
 release(DONOR);release(PROBE_ID);garage.requests=false
end
local function reset(q,failed,evict)
 if not q then return end
 for i,k in ipairs(PARTS) do clean(q.parts[i],k.id) end
 for _,p in pairs(q.probes) do clean(p.h,PROBE_ID) end
 if same(q.car,DONOR) then
  -- Exact-build Deluxo pointer ABI. Delete only a donor created and claimed
  -- by this script; never an occupied vehicle or unrelated native entity.
  if evict and q.deployed and q.ownedDonor and canEvict(q) and #q.car==16 then
   local ok=pcall(vise.native.call,"VEHICLE::DELETE_VEHICLE","buf->",buffer.fromstring(q.car))
   if not ok or same(q.car,DONOR) then
    restoreDonor(q);note("Oldest fitted copy removed; donor deletion unavailable, restored stock donor.")
   end
  else restoreDonor(q) end
 end
 if failed then
  -- Only requests we queued but have not yet claimed can arrive late.
  -- Never scan the former bay of an already assembled or evicted car.
  local pending={}
  for i in pairs(q.queued) do if not q.claimed[i] then pending[i]=true end end
  local pendingCar=q.carQueued and not q.car
  if next(pending) or pendingCar then late={q=q,ttl=15,pending=pending,pendingCar=pendingCar} end
 end
end
local function releaseAssembly()
 announceAssembly(false);claimTime=0
end
local function fail(s)
 note("Stopped safely: "..s);emitSpawn("failed",s)
 reset(job,true,false);job=nil
 if not late then releaseAssembly() end
 releaseIdleModels()
end
local function start()
 if job or late then return nil,"Waiting for previous assembly." end
 if next(otherAssemblies) then return nil,"Waiting for another model to finish assembly." end
 local p=C("PLAYER::PLAYER_PED_ID","->h")
 if not exists(p) or exists(C("PED::GET_VEHICLE_PED_IS_USING","h,b->h",p,false)) then return nil,"Stand on foot near clear ground." end
 if #garage.cars>=garage.limit and not canEvict(garage.cars[1]) then
  return nil,"Oldest copy is occupied; move its occupants before replacing it."
 end
 local heading=C("ENTITY::GET_ENTITY_HEADING","h->f32",p)
 if not finite(heading) then return nil,"Player position unavailable." end
 local x,y,g=nil,nil,nil
 -- Multiple copies should not require manually moving between spawn presses.
 -- Pick another clear bay, never stack new cars onto an existing donor.
 for _,slot in ipairs({{0,6},{6,6},{-6,6},{0,12},{6,12},{-6,12},{0,18},{6,18},{-6,18},{12,6},{-12,6}}) do
  local px,py,pz=C("ENTITY::GET_OFFSET_FROM_ENTITY_IN_WORLD_COORDS","h,v3->v3",p,slot[1],slot[2],0)
  if finite(px) and finite(py) and finite(pz) then
   local buf=buffer.create(4)
   if C("MISC::GET_GROUND_Z_AND_NORMAL_FOR_3D_COORD","v3,buf,u64->b",px,py,pz+2,buf,0)==true then
    local ground=buffer.readf32(buf,0)
    if finite(ground) and math.abs(ground-pz)<=2 then
     local open=true
     for _,q in ipairs(garage.cars) do
      if same(q.car,DONOR) then
       local cx,cy,cz=C("ENTITY::GET_OFFSET_FROM_ENTITY_IN_WORLD_COORDS","h,v3->v3",q.car,0,0,0)
       if finite(cx) and finite(cy) and finite(cz) and math.abs(cz-ground)<3 and (px-cx)^2+(py-cy)^2<25 then open=false;break end
      end
     end
     if open and not exists(C("VEHICLE::GET_CLOSEST_VEHICLE","v3,f32,u64,i32->h",px,py,ground+.6,4,0,70)) then
      x,y,g=px,py,ground;break
     end
    end
   end
  end
 end
 if not g then return nil,"Find clear level ground." end
 for _,k in ipairs(PARTS) do if C("STREAMING::IS_MODEL_VALID","u64->b",k.id)==false then return false,"Unregistered native prop: "..k.name end end
 if C("STREAMING::IS_MODEL_VALID","u64->b",DONOR)~=true then return false,"Donor unavailable." end
 local sx=x+((stageLane%16)-7.5)*3
 local sy=y+((math.floor(stageLane/16)%16)-7.5)*3
 local under=g-20-(math.floor(stageLane/256)%4)*5
 job={x=x,y=y,z=g+.35,sx=sx,sy=sy,under=under,h=heading,phase="load",t=0,i=1,parts={},probes={},queued={},claimed={},spin={},targets={}}
 announceAssembly(true);claimTime=0;garage.requests=true
 for _,k in ipairs(PARTS) do request(k.id) end;request(DONOR);request(PROBE_ID)
 note("Loading fitted vehicle... ("..#garage.cars.."/"..garage.limit.." active)")
 emitSpawn("spawning","Loading fitted vehicle...")
 return true
end
local function queueSpawn()
 if garage.queue>=garage.limit then
  note("Spawn queue full; wait for pending copies.");emitSpawn("spawning","Queue full; existing requests are still assembling.");return
 end
 garage.queue=garage.queue+1
 note("Spawn queued ("..garage.queue.." waiting)")
 emitSpawn("spawning","Vehicle queued for assembly.")
end
local function clearBlocked()
 garage.blocked=nil;garage.blockedAge=0
end
local function advanceQueue(dt)
 if job or late or garage.queue==0 then return end
 garage.wait=math.max(0,garage.wait-dt)
 if garage.blocked then garage.blockedAge=garage.blockedAge+dt end
 if garage.wait>0 then return end
 local started,why=start()
 if started~=nil then
  garage.queue=garage.queue-1;clearBlocked()
  if not started then note("Spawn cancelled: "..why);emitSpawn("failed",why) end
 else
  garage.wait=.75
  if garage.blocked~=why then note("Spawn waiting: "..why);emitSpawn("spawning",why);garage.blocked=why;garage.blockedAge=0 end
  if garage.blockedAge>45 then
   garage.queue=garage.queue-1;emitSpawn("failed",why);note("Spawn request expired: "..why);clearBlocked()
  end
 end
end
local function restoreSelected()
 local hadQueued=garage.queue>0;garage.queue=0;clearBlocked()
 if hadQueued and not job then emitSpawn("failed","Pending spawn cancelled.") end
 local q,i=selectedLive()
 if job then
  fail("Spawn cancelled.")
  if not q or not occupiedByPlayer(q) then return end
 end
 if q then
  reset(q,false,false);table.remove(garage.cars,i);releaseIdleModels()
  note("Restored selected donor ("..#garage.cars.."/"..garage.limit.." fitted copies remain).")
 else note("No fitted copy to restore.") end
end
local function reapLate(dt)
 if not late then return end
 late.ttl=late.ttl-dt;local q=late.q
 for i in pairs(late.pending) do
  local id=i<=#PARTS and PARTS[i].id or PROBE_ID
  local h=findObject(q,i,id)
  if h then clean(h,id);late.pending[i]=nil end
 end
 if late.pendingCar then
  local h=findCar(q,q.under)
  if h then alpha(h,255);visible(h,true);freeze(h,false);move(h,q.x,q.y,q.z+.35);late.pendingCar=false end
 end
 if late.ttl<=0 or (not next(late.pending) and not late.pendingCar) then
  late=nil;releaseAssembly();releaseIdleModels()
 end
end
local function update(q,dt)
 q.t=q.t+dt
 if q.t>120 then fail("assembly timeout");return end
 if q.phase=="load" then
  if C("STREAMING::HAS_MODEL_LOADED","u64->b",DONOR)~=true then return end
  for _,k in ipairs(PARTS) do if C("STREAMING::HAS_MODEL_LOADED","u64->b",k.id)~=true then return end end
  q.phase="objects"
 elseif q.phase=="objects" then
  local count=#PARTS
  if q.i>count*2-1 then q.phase="calibrate";return end
  local i=q.i
  if i>count and (PARTS[i-count+1].role=="light" or PARTS[i-count+1].role=="spin") then
   q.probes[i-count+1]={fallback=true};q.i=i+1;return
  end
  local id=i<=count and PARTS[i].id or PROBE_ID
  local h=findObject(q,i,id)
  if h then
   if not q.queued[i] then fail("unexpected staging object");return end
   q.claimed[i]=true
   visible(h,false);alpha(h,0);freeze(h,true);C("ENTITY::SET_ENTITY_COLLISION","h,b,b,b->",h,false,false,false)
   if i<=count then q.parts[i]=h else q.probes[i-count+1]={h=h} end
   q.i=i+1
  elseif not q.queued[i] then
   local x,y,z=getStaging(q,i);local s=C("VISE::_CREATE_OBJECT","u64,v3,b->i32",id,x,y,z,false)
   if s==1 then q.queued[i]=true elseif s~=0 then fail("prop spawn unavailable");return end
  end
 elseif q.phase=="calibrate" then
  local result=calibrate(C,q,q.parts[1]);if result==false then fail("rotation calibration failed") elseif result==true then q.phase="spawncar" end
 elseif q.phase=="spawncar" then
  -- Another vehicle could have entered the chosen visible bay while the
  -- props were loading. Do not create a donor if that bay is no longer clear.
  if exists(C("VEHICLE::GET_CLOSEST_VEHICLE","v3,f32,u64,i32->h",q.x,q.y,q.z+.25,4,0,70)) then
   fail("Spawn bay became occupied during assembly.");return
  end
  if findCar(q,q.under) then fail("donor staging occupied");return end
  local s=C("VISE::_CREATE_VEHICLE","u64,v3,f32->i32",DONOR,q.sx,q.sy,q.under,q.h)
  if s==1 then q.carQueued=true;q.phase="car" elseif s~=0 then fail("donor spawn unavailable") end
 elseif q.phase=="car" then
  local h=findCar(q,q.under);if not h then return end
  q.car=h;q.ownedDonor=true;freeze(h,true)
  move(h,q.x,q.y,q.z+.35);q.deployed=true;q.bindAfter=q.t+.25;q.phase="bind"
 elseif q.phase=="bind" then
  if q.t<q.bindAfter then return end
  local h=q.car
  local aliases={door_dside_f={"door_left","door_lf"},door_pside_f={"door_right","door_rf"},door_dside_r={"door_lr"},door_pside_r={"door_rr"}}
  for i,k in ipairs(PARTS) do
   if i>1 and k.role~="light" and k.role~="spin" then
    local b=C("ENTITY::GET_ENTITY_BONE_INDEX_BY_NAME","h,str->i32",h,k.bone)
    local actual=k.bone
    if not finite(b) or b<0 then
     for _,name in ipairs(aliases[k.bone] or {}) do
      b=C("ENTITY::GET_ENTITY_BONE_INDEX_BY_NAME","h,str->i32",h,name)
      if finite(b) and b>=0 and b%1==0 then actual=name;break end
     end
    end
    local p=q.probes[i]
    if finite(b) and b>=0 and b%1==0 then
     p.index=b;freeze(p.h,false)
     C("ENTITY::ATTACH_ENTITY_TO_ENTITY","h,h,i32,v3,v3,b,b,b,b,i32->",p.h,h,b,0,0,0,0,0,0,false,false,false,false,2)
     note("Motion source "..k.bone..": donor bone "..actual)
    else
     p.fallback=true;clean(p.h,PROBE_ID);p.h=nil
     note("Motion source "..k.bone..": native motion fallback")
    end
   end
  end
  q.phase="neutral"
 elseif q.phase=="neutral" then
  local a,o=basis(C,q.car);if not a then return end
  captureDamageBaseline(q,a,o)
  for i=2,#PARTS do
   local p=q.probes[i]
   if not p.fallback then
    if C("ENTITY::IS_ENTITY_ATTACHED_TO_ENTITY","h,h->b",p.h,q.car)~=true then
     p.fallback=true;clean(p.h,PROBE_ID);p.h=nil
     note("Motion source "..PARTS[i].bone..": bone attachment unavailable; native motion fallback")
    elseif not sampled(q,i,a,o) then return end
   end
  end
  if not render(q,0,true) then fail("could not place all props");return end
  q.phase="verify"
 elseif q.phase=="verify" then
  for i,h in ipairs(q.parts) do
   local a,o=basis(C,h);local target=q.targets[i]
   if not a or math.sqrt((o[1]-target[1][1])^2+(o[2]-target[1][2])^2+(o[3]-target[1][3])^2)>.03 or rotError(a,target[2])>.005 then
    if not render(q,0,true) then fail("placement failed") end;return
   end
  end
  -- Re-check the oldest at the last safe point, in case another
  -- occupant entered during this assembly. Never sacrifice existing cars
  -- just because a new assembly failed.
  if #garage.cars>=garage.limit and not canEvict(garage.cars[1]) then
   fail("Oldest copy became occupied; kept all four existing fitted cars.");return
  end
  alpha(q.car,0)
  if C("ENTITY::GET_ENTITY_ALPHA","h->i32",q.car)~=0 then fail("could not hide donor");return end
  if #garage.cars>=garage.limit then
   local oldest=table.remove(garage.cars,1)
   reset(oldest,false,true)
   note("Oldest fitted copy retired for this model.")
  end
  for i,h in ipairs(q.parts) do local on=PARTS[i].role~="light";alpha(h,on and 255 or 0);visible(h,on);freeze(h,false) end
  freeze(q.car,false);table.insert(garage.cars,q);job=nil;releaseAssembly()
  note("Driveable fitted vehicle ready. All prop poses verified. ("..#garage.cars.."/"..garage.limit.." active)")
  emitSpawn("complete","Vehicle spawned ("..#garage.cars.."/"..garage.limit..").")
 end
end
local held=false;local heldRemove=false
vise.on_tick(function(dt)
 if not finite(dt) or dt<=0 or dt>.5 then dt=.016 end
 for id,ttl in pairs(otherAssemblies) do
  ttl=ttl-dt;if ttl<=0 then otherAssemblies[id]=nil else otherAssemblies[id]=ttl end
 end
 local mods=vise.input.is_key_down(0x11) and vise.input.is_key_down(0x10)
 local spawn=mods and vise.input.is_key_down(0x78)
 local remove=mods and vise.input.is_key_down(0x79)
 if spawn and not held then queueSpawn() end;held=spawn
 if remove and not heldRemove then restoreSelected() end;heldRemove=remove
 if job or late then
  claimTime=claimTime+dt
  if claimTime>=1 then announceAssembly(true);claimTime=0 end
 end
 if job then update(job,dt) else advanceQueue(dt) end
 local player=C("PLAYER::PLAYER_PED_ID","->h")
 local used=exists(player) and C("PED::GET_VEHICLE_PED_IS_USING","h,b->h",player,false) or nil
 local entering=exists(player) and C("PED::GET_VEHICLE_PED_IS_ENTERING","h->h",player) or nil
 for i=#garage.cars,1,-1 do
  local q=garage.cars[i]
  local elapsed=(q.parkedTime or 0)+dt
  local active=q.car==used or q.car==entering
  if not active and same(q.car,DONOR) then
   local driver=C("VEHICLE::GET_PED_IN_VEHICLE_SEAT","h,i32,b->h",q.car,-1,false)
   local speed=C("ENTITY::GET_ENTITY_SPEED","h->f32",q.car)
   active=exists(driver) or (finite(speed) and speed>.05)
  end
  -- Parked copies still update their own poses. Moving cars and the
  -- player's current/entering instance keep full per-frame animation.
  if active or elapsed>=.10 then
   q.parkedTime=0
   if not render(q,elapsed,false) then
    note("Attachment lost on one fitted copy; restoring only its donor.")
    reset(q,false,false);table.remove(garage.cars,i);releaseIdleModels()
   end
  else q.parkedTime=elapsed end
 end
 reapLate(dt);releaseIdleModels()
end)
if type(vise.on_unload)=="function" then
 vise.on_unload(function()
  garage.queue=0
  if job then reset(job,true,false);job=nil end
  for i=#garage.cars,1,-1 do reset(table.remove(garage.cars,i),false,false) end
  reapLate(15);releaseAssembly();releaseIdleModels()
 end)
end
note("Ctrl+Shift+F9 spawn | Ctrl+Shift+F10 restore donor")
