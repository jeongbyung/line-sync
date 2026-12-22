// Metres, Y up. Static architecture and equipment share a vertex buffer.
const PI=Math.PI, sin=Math.sin, cos=Math.cos
const white=0xe4eaf1,metal=0x9eafc2,ink=0x20344d,blue=0x1453b5,led=0x68dfff
const sub=(a,b)=>a.map((v,i)=>v-b[i])
const cross=([x,y,z],[a,b,c])=>[y*c-z*b,z*a-x*c,x*b-y*a]
const unit=a=>a.map(v=>v/(Math.hypot(...a)||1))
const add=(a,b,k=1)=>a.map((v,i)=>v+k*b[i])
function model(){
 let data=[],parts=[],walls=[]
 function flush(move){
  parts.push({vertices:new Float32Array(data),move})
  data=[]
 }
 function quad(a,b,c,d,color,kind=0){
  const n=unit(cross(sub(b,a),sub(c,a)))
  const col=[color>>16,(color>>8)&255,color&255].map(v=>v/255)
  for(const p of [a,b,c,a,c,d]) data.push(...p,...n,...col,kind)
 }
 function box(x,y,z,w,h,d,col,k=0,angle=0){
  const p=[]
  for(let i=0;i<8;i++){
   const a=(i&1?w:-w)/2,b=(i&4?d:-d)/2
   p.push([x+a*cos(angle)-b*sin(angle),y+(i&2?h:-h)/2,z+b*cos(angle)+a*sin(angle)])
  }
  for(const [a,b,c,d] of [[0,2,3,1],[4,5,7,6],[0,4,6,2],[1,3,7,5],[0,1,5,4],[2,6,7,3]])quad(p[a],p[b],p[c],p[d],col,k)
 }
 function rod(a,b,r,col,s=r,k=0,N=18){
  const axis=unit(sub(b,a)),u=unit(cross(axis,Math.abs(axis[1])>.95?[1,0,0]:[0,1,0])),v=cross(axis,u)
  const at=(p,r,t)=>add(add(p,u,r*cos(t)),v,r*sin(t))
  for(let i=0;i<N;i++){
   const t=i*2*PI/N,q=(i+1)*2*PI/N,A=at(a,r,t),B=at(a,r,q),C=at(b,s,q),D=at(b,s,t)
   quad(A,B,C,D,col,k);quad(a,B,A,a,col,k);quad(b,D,C,b,col,k)
  }
 }
 const cyl=(x,y,z,r,h,c,k=0)=>rod([x,y,z],[x,y+h,z],r,c,r,k,32)
 function block(x,z,w,d,h){walls.push({x,z,w,d,h})}
 // Skylights, continuous vault ribs and illuminated glazing.
 box(0,7.15,0,32,.3,38,0xd5e0ed)
 for(let x=-12;x<=12;x+=4){
  box(x,6.96,0,1.75,.1,36,0xf7fdff,1)
  for(let s of [-1,1])box(x+s*.94,6.93,0,.08,.12,36,metal)
 }
 for(let s of [-1,1]){
  box(s*15.12,3.5,0,.22,7,36,0xc7e4ff,2)
  box(0,3.5,s*18.13,31,7,.22,0xc7e4ff,2)
  for(const y of [.4,5.98]){
   box(s*14.92,y,0,.3,1,36,white)
   box(0,y,s*17.9,30,1,.3,white)
  }
  for(let x=-14;x<=14;x+=3.5)box(x,3.6,s*17.95,.13,6,.19,metal)
  for(let z=-18;z<=18;z+=3)box(s*14.9,3.6,z,.15,6,.12,metal)
  for(let x of [4.7,10.3,14.4])box(s*x,.008,0,.065,.014,36,x===4.7?blue:metal)
 }
 for(let z=-18;z<=18;z+=6){
  box(0,6.73,z,26,.4,.65,white)
  box(0,6.51,z,26,.045,.15,0xe4faff,1)
  for(let s of [-1,1]){
   box(s*14.35,2.3,z,.54,4.6,.65,white)
   box(s*14.065,2.3,z,.04,4.6,.12,led,1)
   for(let i=0;i<16;i++){
    const point=(j,r,d)=>[s*(12.35+r*cos(j*PI/32)),4.6+r*sin(j*PI/32),z+d]
    for(const [r,a,b] of [[1.92,-.33,.33],[1.905,-.075,.075]])quad(point(i,r,a),point(i+1,r,a),point(i+1,r,b),point(i,r,b),r===1.92?white:0xe4faff,1)
    for(let d of [-.33,.33])quad(point(i,1.92,d),point(i+1,1.92,d),point(i+1,2.35,d),point(i,2.35,d),white)
   }
  }
 }
 // Door frame with stamped panel, service apertures, beltline and bolt heads.
 function door(x,y,z){
  box(x,y+.58,z,2.5,1.16,.17,blue,3)
  box(x,y+.61,z,2.24,.83,.205,0x0a397c,3)
  box(x,y+.61,z,2.14,.72,.225,blue,3)
  box(x,y+1.13,z,2.57,.09,.25,ink)
  box(x,y+1.23,z,2.5,.09,.18,blue,3)
  for(let s of [-1,1]){
   rod([x+s*1.18,y+1.21,z],[x+s*(s===1?1.11:.73),y+2.14,z],.069,blue,.06,3)
   for(let t of [-1,1]){
    rod([x+s*.68,y+.59,z],[x+s*.68,y+.59,z+t*.13],.215,ink)
    box(x+s*.4,y+.62,z+t*.13,.07,.88,.04,metal)
    for(let i=0;i<5;i++)rod([x-.96+i*.48,y+(s>0?1:.15),z],[x-.96+i*.48,y+(s>0?1:.15),z+t*.14],.034,metal,.034,0,8)
   }
  }
  rod([x-.73,y+2.14,z],[x+1.11,y+2.14,z],.065,blue,.065,3)
  box(x+.36,y+1.68,z,.07,.9,.1,ink)
 }
 function cell(z){
  block(0,z,7.8,3.2,4.4)
  box(0,.12,z,7.8,.24,3.2,ink);box(0,.29,z,7.7,.12,3.12,white)
  box(0,.24,z,7.76,.05,3.18,led,1)
  box(0,.61,z,3.66,.54,1.6,metal)
  for(let i=-8;i<=8;i++)rod([i*.21,.89,z-.82],[i*.21,.89,z+.82],.09,white,.09,0,10)
  for(let i of [-1,1]){
   box(i*1.34,1.28,z,.13,1.1,.42,ink)
   box(i*1.34,1.71,z,.17,.19,.45,0xffa74e)
  }
  door(0,1.03,z)
 }
 cell(0);cell(-11)
 for(let s of [-1,1]){
  for(let z of [-12,-5,3,11]){
   let x=s*12.48
   block(x,z,2.65,4.5,3.35)
   box(x,.22,z,2.65,.44,4.5,ink)
   for(let d of [-2.1,0,2.1]){
    for(let a of [-1.18,1.18])box(x+a,1.76,z+d,.13,3.1,.13,metal)
   }
   for(let y of [.48,1.88,3.25]){
    box(x,y,z,2.65,.13,4.5,white)
    box(x-s*1.33,y,z,.035,.06,4.44,led,1)
    if(y<3)for(let a of [-1.04,1.04]){
     box(x,y+.55,z+a,2.2,.95,1.77,0x8299b4)
     box(x,y+1.05,z+a,2.27,.12,1.85,ink)
     box(x-s*1.11,y+.65,z+a,.05,.23,.6,white)
    }
   }
  }
  for(let x of [6.2,8.75])box(s*x,.012,0,.07,.02,35,0x348eea)
  for(let z=-16;z<17;z+=2)for(let t of [-1,1])box(s*7.5+t*.2,.02,z,.1,.02,.66,0x579ce2,0,t*s*.75)
 }
 flush()
 for(let z of [0,-11])for(let s of [-1,1]){
  const joint=(x,y,r)=>{
   rod([x,y,-.32],[x,y,.32],r,white,r,0,32)
   for(let t of [-1,1]){
    rod([x,y,t*.32],[x,y,t*.36],r*.76,ink)
    rod([x,y,t*.36],[x,y,t*.37],r*.55,metal)
    rod([x,y,t*.37],[x,y,t*.38],r*.32,blue)
   }
  }
  cyl(0,.35,0,.72,.14,metal);cyl(0,.49,0,.56,.7,white);cyl(0,.94,0,.57,.08,ink);cyl(0,1.02,0,.575,.04,led,1)
  rod([0,1.18,0],[.24*s,3.45,0],.41,white,.28)
  rod([.24*s,3.45,0],[-1.19*s,2.88,.41],.31,white,.21)
  joint(0,1.4,.47);joint(.24*s,3.45,.39)
  rod([-1.19*s,2.88,.41],[-1.65*s,2.52,.44],.23,ink,.16)
  rod([-1.63*s,2.53,.44],[-1.98*s,2.26,.31],.165,metal,.13)
  rod([-1.98*s,2.26,.31],[-2.28*s,2.03,.16],.064,ink,.04)
  for(let i=0;i<12;i++){
   const cable=t=>[s*(.27-1.66*t),3.56+.52*sin(t*PI)-.66*t,.16+.23*t]
   rod(cable(i/12),cable((i+1)/12),.054,ink,.054,0,8)
  }
  flush(t=>[s*3.12,0,z,s*(.07+.12*sin(t*1.25+z+s))])
 }
 for(let s of [-1,1]){
  box(0,.29,0,2.7,.45,1.39,ink);box(0,.49,0,2.75,.26,1.44,white)
  box(0,.34,0,2.71,.04,1.42,led,1)
  for(let i of [-1,1]){
   box(i*1.23,.87,0,.12,.6,1.13,metal)
   for(let j of [-1,1])rod([i*.9,.21,j*.61],[i*.9,.21,j*.72],.21,ink)
  }
  door(0,.7,0)
  flush(t=>[s*7.5,0,s*13*sin(t*.16+.47),0])
 }
 quad([-16,0,-19],[-16,0,19],[16,0,19],[16,0,-19],white,4)
 flush()
 return {parts,walls}
}
const vertex=`#version 300 es
layout(location=0) in vec3 a;
layout(location=1) in vec3 n;
layout(location=2) in vec3 color;
layout(location=3) in float k;
uniform vec4 obj;
uniform vec3 eye;
uniform vec4 view;
uniform float flip;
out vec3 N,P,C;
flat out float K;
vec2 rot(vec2 v,float t){return mat2(cos(t),sin(t),-sin(t),cos(t))*v;}
void main(){
 P=a;P.xz=rot(a.xz,obj.w);P+=obj.xyz;
 N=n;N.xz=rot(n.xz,obj.w);C=color;K=k;
 vec3 q=P;q.y*=flip;q-=eye;q.xz=rot(q.xz,-view.x);q.yz=rot(q.yz,-view.y);
 gl_Position=vec4(q.x*view.z,q.y*view.w,-q.z*1.002-.1,-q.z);
}`
const fragment=`#version 300 es
precision highp float;
in vec3 N,P,C;
flat in float K;
uniform vec3 eye;
uniform float travel;
out vec4 pixel;
float shade(vec2 p,vec2 size){return exp(-1.65*length(max(abs(p)-size,vec2(0))));}
void main(){
 vec3 V=normalize(eye-P),n=normalize(N);
 if(dot(n,V)<0.)n=-n;
 float a=1.;
 vec3 light=normalize(vec3(-.45,.86,.32));
 vec3 r=reflect(-V,n);
 float shine=pow(max(dot(r,light),0.),25.);
 vec3 c=C*(.72+.22*n.y+.19*max(0.,dot(n,light))+.07*n.x)+shine*.28;
 if(K==1.)c=C*1.15;
 if(K==2.){
  float f=P.x+P.z;
  float ridge=2.3+.46*sin(f*.64)+.19*sin(f*1.7)+.07*cos(f*4.);
  c=mix(vec3(.95,.99,1.),vec3(.48,.76,1.),smoothstep(1.5,7.,P.y));
  if(P.y<ridge)c=vec3(.62,.76,.85)+.08*sin(f*.8);
  if(P.y<ridge-.6)c=vec3(.39,.58,.68)+.06*cos(f*3.);
 }
 if(K==3.)c+=vec3(.29,.39,.49)*pow(1.-abs(dot(n,V)),3.)+vec3(.3)*pow(abs(sin(r.y*7.)),22.);
 if(K==4.){
  vec2 p=P.xz;
  vec2 grid=abs(fract(p/2.+.5)-.5)/max(fwidth(p/2.),vec2(.0001));
  float line=1.-smoothstep(.1,.95,min(grid.x,grid.y));
  float ao=shade(p,vec2(3.9,1.6))+shade(p+vec2(0,11),vec2(3.9,1.6));
  ao+=shade(p-vec2(7.5,travel),vec2(1.34,.68))+shade(p+vec2(7.5,travel),vec2(1.34,.68));
  ao+=smoothstep(10.,12.,abs(p.x))*.4;
  c=vec3(.78,.84,.91)-line*.13-.48*ao+shine*.28;
  a=.85-.2*pow(1.-V.y,3.)+.12*ao;
 }
 pixel=vec4(mix(c,vec3(.81,.9,1.),min(.3,length(P-eye)*.007)),a);
}`
export function createFactory(canvas,map,notify){
 const gl=canvas.getContext('webgl2',{antialias:true,alpha:false})
 if(!gl)throw Error('WebGL 2를 사용할 수 없습니다. 브라우저의 그래픽 가속 설정을 확인하세요.')
 const program=gl.createProgram()
 for(const [type,source] of [[gl.VERTEX_SHADER,vertex],[gl.FRAGMENT_SHADER,fragment]]){
  const shader=gl.createShader(type);gl.shaderSource(shader,source);gl.compileShader(shader)
  if(!gl.getShaderParameter(shader,gl.COMPILE_STATUS))throw Error(gl.getShaderInfoLog(shader))
  gl.attachShader(program,shader);gl.deleteShader(shader)
 }
 gl.linkProgram(program)
 if(!gl.getProgramParameter(program,gl.LINK_STATUS))throw Error(gl.getProgramInfoLog(program))
 gl.useProgram(program)
 const uniform=Object.fromEntries(['obj','eye','view','flip','travel'].map(key=>[key,gl.getUniformLocation(program,key)]))
 const {parts,walls}=model()
 let count=0
 const buffer=gl.createBuffer()
 gl.bindBuffer(gl.ARRAY_BUFFER,buffer)
 gl.bufferData(gl.ARRAY_BUFFER,parts.reduce((s,p)=>s+p.vertices.byteLength,0),gl.STATIC_DRAW)
 for(const p of parts){
  gl.bufferSubData(gl.ARRAY_BUFFER,count*40,p.vertices)
  p.start=count;p.count=p.vertices.length/10;count+=p.count;delete p.vertices
 }
 for(let i=0;i<4;i++){gl.enableVertexAttribArray(i);gl.vertexAttribPointer(i,i===3?1:3,gl.FLOAT,false,40,i*12)}
 gl.enable(gl.DEPTH_TEST);gl.clearColor(.82,.91,1,1)
 gl.blendFunc(gl.SRC_ALPHA,gl.ONE_MINUS_SRC_ALPHA)
 const ctx=map.getContext('2d'),keys=new Set(),events=new AbortController()
 const listen=(el,name,fn)=>el.addEventListener(name,fn,{signal:events.signal})
 const clamp=(x,a,b)=>Math.min(b,Math.max(a,x))
 let x=0,y=1.78,z=8,yaw=0,pitch=0,drag=null,prev=0,t=0,frame,paused=false,zoom=1
 function teleport(i){
  ;[x,y,z,yaw,pitch]=[[0,1.78,8,0,0],[4.6,1.7,5,1.57,0],[1.9,1.7,3.3,-.55,.06],[0,5.85,12,0,-.52]][i]
  zoom=1;keys.clear()
 }
 listen(window,'keydown',e=>{
  if(['KeyW','KeyS','KeyA','KeyD','KeyQ','KeyE','ShiftLeft','ShiftRight','ArrowUp','ArrowDown','ArrowLeft','ArrowRight'].includes(e.code)){
   e.preventDefault();keys.add(e.code)
  }
  if(e.code==='KeyR')teleport(0)
 })
 listen(window,'keyup',e=>keys.delete(e.code))
 listen(window,'blur',()=>{keys.clear();drag=null})
 listen(canvas,'pointerdown',e=>{canvas.setPointerCapture(e.pointerId);drag=e})
 listen(canvas,'lostpointercapture',()=>drag=null)
 listen(canvas,'pointermove',e=>{
  if(drag && drag.pointerId===e.pointerId){
   yaw+=(e.clientX-drag.clientX)*.004;pitch=clamp(pitch-(e.clientY-drag.clientY)*.004,-1.5,1.5);drag=e
  }
 })
 listen(canvas,'wheel',e=>{e.preventDefault();zoom=clamp(zoom*Math.exp(-e.deltaY*.001),.72,2.4)})
 function drawMap(travel){
  ctx.clearRect(0,0,160,190)
  ctx.save();ctx.translate(80,95);ctx.scale(5,5)
  ctx.fillStyle='#d7e5f4'
  for(const b of walls)ctx.fillRect(b.x-b.w/2,b.z-b.d/2,b.w,b.d)
  for(let s of [-1,1]){
   ctx.fillStyle='#7296bf';ctx.fillRect(7.5*s-.12,-17,.24,34)
   ctx.fillStyle='#ffbc56';ctx.fillRect(7.5*s-1.25,s*travel-.75,2.5,1.5)
  }
  ctx.translate(x,z);ctx.rotate(yaw);ctx.fillStyle='#64e9ff55';ctx.beginPath();ctx.moveTo(0,0);ctx.lineTo(-4,-7);ctx.lineTo(4,-7);ctx.fill()
  ctx.beginPath();ctx.arc(0,0,1.15,0,2*PI);ctx.fillStyle='#59eaff';ctx.fill();ctx.restore()
 }
 const held=(a,b)=>Number(keys.has(a))-Number(keys.has(b))
 function tick(now){
  const dt=Math.min(.06,(now-prev)/1000);prev=now
  if(!paused)t+=dt
  const travel=13*sin(t*.16+.47)
  yaw+=held('ArrowRight','ArrowLeft')*dt*1.65
  pitch=clamp(pitch+held('ArrowUp','ArrowDown')*dt*1.25,-1.5,1.5)
  const f=held('KeyW','KeyS'),r=held('KeyD','KeyA'),speed=dt*(keys.has('ShiftLeft')||keys.has('ShiftRight')?7:3.6)/Math.max(1,Math.hypot(f,r))
  const free=(a,b,c)=>!walls.some(o=>b<o.h+.26&&Math.abs(a-o.x)<o.w/2+.34&&Math.abs(c-o.z)<o.d/2+.34)
  let nx=clamp(x+(f*sin(yaw)+r*cos(yaw))*speed,-13.5,13.5),nz=clamp(z+(-f*cos(yaw)+r*sin(yaw))*speed,-17.2,17.2),ny=clamp(y+held('KeyE','KeyQ')*dt*2.7,.58,5.98)
  if(free(nx,y,z))x=nx
  if(free(x,y,nz))z=nz
  if(free(x,ny,z))y=ny
  for(let s of [-1,1])if(y<3.1&&Math.abs(x-s*7.5)<1.68&&Math.abs(z-s*travel)<1.05)z=s*travel+(z>=s*travel?1.06:-1.06)
  const scale=Math.min(devicePixelRatio,1.6,1750/canvas.clientWidth)
  const w=Math.max(1,Math.round(canvas.clientWidth*scale)),h=Math.max(1,Math.round(canvas.clientHeight*scale))
  if(canvas.width!==w||canvas.height!==h){canvas.width=w;canvas.height=h}
  gl.viewport(0,0,w,h);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT)
  gl.uniform3f(uniform.eye,x,y,z)
  const focal=zoom*Math.min(1.55,1.15*w/h)
  gl.uniform4f(uniform.view,yaw,pitch,focal*h/w,focal)
  gl.uniform1f(uniform.travel,travel)
  function draw(p){gl.uniform4fv(uniform.obj,p.move?p.move(t):[0,0,0,0]);gl.drawArrays(gl.TRIANGLES,p.start,p.count)}
  gl.uniform1f(uniform.flip,-1)
  for(let i=0;i<parts.length-1;i++)draw(parts[i])
  gl.clear(gl.DEPTH_BUFFER_BIT);gl.uniform1f(uniform.flip,1)
  gl.enable(gl.BLEND);draw(parts.at(-1));gl.disable(gl.BLEND)
  for(let i=0;i<parts.length-1;i++)draw(parts[i])
  drawMap(travel)
  notify({x:x.toFixed(1),z:z.toFixed(1),y:y.toFixed(1),zone:Math.abs(x)>5?1:z< -5?2:0})
  frame=requestAnimationFrame(tick)
 }
 tick(performance.now())
 return {teleport,hold:(key,on)=>on?keys.add(key):keys.delete(key),pause:v=>paused=v,
 destroy(){cancelAnimationFrame(frame);events.abort();gl.deleteBuffer(buffer);gl.deleteProgram(program)}}
}
