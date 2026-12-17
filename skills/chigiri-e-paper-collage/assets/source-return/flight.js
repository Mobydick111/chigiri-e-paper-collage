// Paperlab 0.9.1 sticker behavior and lift deformer, coupled to the collage timeline.
const flightScene = new PaperFlight.Scene();
const flightCamera = new PaperFlight.OrthographicCamera(0, 1, 1, 0, .1, 32000);
flightCamera.position.z = 31000;
const flightRay = new PaperFlight.Raycaster();
const flightMeshes = new Map();
const flightPoint = new PaperFlight.Vector3();
const flightUV = new PaperFlight.Vector2();
let flightRenderer, lastScenePhase;
let flightToArt=true;
function syncFlightDirection(phase){
 if(lastScenePhase!==undefined&&phase!==lastScenePhase){
  const towardArt=phase<lastScenePhase;
  if(towardArt!==flightToArt){
   flightToArt=towardArt;
   // Only in-flight pieces need to carry their displayed shape into a turn.
   for(const r of flightMeshes.values()){
    const {mesh}=r, u=mesh.material.uniforms;
    r.turn=mesh.visible?{phase:r.phase,position:mesh.geometry.attributes.position.array.slice(),
     physical:mesh.geometry.attributes.physical.array.slice(),altitude:u.altitude.value,raw:u.raw.value}:null;
   }
  }
 }
 lastScenePhase=phase;
}
function initFlight() {
 try {
  flightRenderer = new PaperFlight.WebGLRenderer({alpha:true, antialias:true, powerPreference:'low-power'});
  flightRenderer.setClearColor(0,0);
  const gl=flightRenderer.getContext(),info=gl.getExtension('WEBGL_debug_renderer_info');
  if(info&&/swiftshader|llvmpipe|software renderer/i.test(gl.getParameter(info.UNMASKED_RENDERER_WEBGL))){
   flightPixelLimit=1;
  }
  flightRenderer.domElement.addEventListener('webglcontextlost', () => requestDraw());
  flightRenderer.domElement.addEventListener('webglcontextrestored', () => requestDraw());
 } catch { flightRenderer = null; }
}
function flightAvailable(){
 return Boolean(flightRenderer && !flightRenderer.getContext().isContextLost());
}
function flightTexture(image){
 const texture = new PaperFlight.Texture(image);
 texture.minFilter = texture.magFilter = PaperFlight.LinearFilter;
 texture.generateMipmaps = false;
 texture.needsUpdate = true;
 return texture;
}
const flightVertex = `
 varying vec2 cutUV;
 varying vec3 sheetPosition;
 attribute vec3 physical;
 uniform float shadowPass;
 uniform float altitude, restingDepth;
 void main() {
  cutUV=uv; sheetPosition=physical;
  vec3 pt=position;
  if(shadowPass>.5) {
   float gap=altitude+max(0.,physical.z);
   pt.xy+=vec2(.28,-.36)*gap;
   pt.z=restingDepth+.012;
  }
  gl_Position=projectionMatrix*modelViewMatrix*vec4(pt,1.);
 }`;
const flightFragment = `
 varying vec2 cutUV;
 varying vec3 sheetPosition;
 uniform sampler2D artwork, sourcePhoto;
 uniform float raw, shadowPass, altitude, highlight, settle;
 void main(){
  vec4 art=texture2D(artwork,cutUV), photo=texture2D(sourcePhoto,cutUV);
  vec4 face=mix(art,photo,raw);
  if(shadowPass>.5){
   float gap=max(0.,altitude+sheetPosition.z);
   float blur=clamp(.55+mix(.035,.058,settle)*gap,.55,4.5);
   vec2 dx=dFdx(cutUV)*blur, dy=dFdy(cutUV)*blur;
   float coverage=face.a*.2;
   coverage+=.12*(texture2D(artwork,cutUV+dx).a+texture2D(artwork,cutUV-dx).a
                  +texture2D(artwork,cutUV+dy).a+texture2D(artwork,cutUV-dy).a);
   coverage+=.08*(texture2D(artwork,cutUV+dx+dy).a+texture2D(artwork,cutUV-dx-dy).a
                  +texture2D(artwork,cutUV+dx-dy).a+texture2D(artwork,cutUV-dx+dy).a);
   gl_FragColor=vec4(.22,.17,.11,coverage*mix(.105,.205,settle)*clamp(gap*.32,0.,1.));
   return;
  }
  if(face.a<.035) discard;
  vec3 n=normalize(cross(dFdx(sheetPosition),dFdy(sheetPosition)));
  float light=dot(n,normalize(vec3(-.48,.55,.8)));
  float shade=clamp(1.+(light-.738)*mix(.33,.47,settle),.64,1.14);
  float grain=fract(sin(dot(floor(cutUV*390.),vec2(35.15,19.61)))*7341.);
  vec3 back=mix(vec3(.91,.865,.77),face.rgb,.12)+(grain-.5)*.028;
  vec3 color=(gl_FrontFacing?face.rgb:back)*shade;
  gl_FragColor=vec4(mix(color,vec3(.98,.82,.51),highlight*.18),face.a);
 }`;
function createFlightMesh(p){
 const [w,h]=p.size, span=Math.max(w,h);
 // Keep the long dimension smooth and avoid a dense square grid on narrow cuts.
 const segments=Math.max(24,Math.min(40,Math.ceil(span/7)));
 const geometry=new PaperFlight.PlaneGeometry(w/span,h/span,Math.max(6,Math.ceil(segments*w/span)),Math.max(6,Math.ceil(segments*h/span)));
 const base=geometry.attributes.position.clone();
 geometry.setAttribute('physical',base.clone());
 const uniforms={artwork:{value:null},sourcePhoto:{value:null},raw:{value:0},settle:{value:0},shadowPass:{value:0},altitude:{value:0},restingDepth:{value:p.index*.2},highlight:{value:0}};
 const material=new PaperFlight.ShaderMaterial({uniforms,vertexShader:flightVertex,fragmentShader:flightFragment,
  side:PaperFlight.DoubleSide,transparent:true,depthWrite:true});
 material.forceSinglePass=true;
 const mesh=new PaperFlight.Mesh(geometry,material);
 const shadowMat=material.clone(); shadowMat.uniforms={...uniforms,shadowPass:{value:1}};
 shadowMat.depthWrite=false;shadowMat.forceSinglePass=true;
 const shadow=new PaperFlight.Mesh(geometry,shadowMat);
 mesh.frustumCulled=shadow.frustumCulled=false;
 mesh.renderOrder=p.index*2+1;shadow.renderOrder=p.index*2;
 flightScene.add(mesh,shadow);
 return {mesh,shadow,base,span};
}
// Bend in material space along one axis for the whole journey. x is distance
// across the visible cut, scaled to a unit sheet; the transverse direction is rigid.
const unitSheet={width:1,height:1};
const liftContext={sheet:unitSheet,t:0};
function flightShape(travel){
 const take=clamp(travel/.31),contact=clamp((travel-.61)/.39);
 const opts=PaperFlight.sticker.stack({progress:.8*take,corner:'top-left',skew:0,tack:.42,radius:.075,flap:137},unitSheet)[0].options;
 const soften=smooth((travel-.17)/.21);
 const pressed=.13*smooth(contact/.23)+.66*smooth((contact-.15)/.65)+.21*smooth((contact-.74)/.26);
 // On release the bend is still inside the cut. At first contact its radius,
 // angle and location match the airborne shape; only then does the crease advance.
 const carriedFront=.92;
 opts.angle=180;
 opts.front*=carriedFront*(1-pressed);
 opts.flap=lerp(137,74,soften)-4*smooth((travel-.38)/.23);
 opts.radius=lerp(.075,.36,soften)*lerp(1,.40,smooth(contact));
 opts.tension*=1-soften;
 opts.release=0;
 return opts;
}
// Project the occupied cut (not the rectangular texture) onto the lay-down direction.
function landingAxis(p,a,record){
 const sign=a.toArt?1:-1,dx=sign*(a.end.x-a.start.x),dy=sign*(a.end.y-a.start.y);
 const length=Math.hypot(dx,dy),nx=length?dx/length:sign,ny=length?dy/length:0;
 const [xx,yx,xy,yy]=a.toArt?[a.artScale,0,0,a.artScale]:a.photoMatrix;
 const scale=Math.sqrt(Math.abs(xx*yy-xy*yx));
 // Express distance along the receiving edge in the cut's own coordinates.
 const px=(nx*xx+ny*yx)/scale,py=(nx*xy+ny*yy)/scale;
 const cached=record.axis;
 if(cached?.px===px&&cached.py===py&&cached.xx===xx&&cached.yx===yx&&cached.xy===xy&&cached.yy===yy&&cached.nx===nx&&cached.ny===ny)return cached;
 const [w,h]=p.size,g=p.pick,margin=(Math.abs(px)*w/g.w+Math.abs(py)*h/g.h)*.5;
 let lo=Infinity,hi=-Infinity;
 for(let y=0;y<g.h;y++)for(let x=0;x<g.w;x++){
  if(g.bits[y*g.w+x]!=='1')continue;
  const along=px*((x+.5)/g.w-.5)*w+py*((y+.5)/g.h-.5)*h;
  lo=Math.min(lo,along-margin);hi=Math.max(hi,along+margin);
 }
 if(!Number.isFinite(lo)){lo=-Math.hypot(w,h)/2;hi=-lo;}
 return record.axis={nx,ny,px,py,lo,hi,xx,yx,xy,yy,scale};
}
function drawLandingShadow(p,a){
 const shadowTime=a.toArt?.39:.28;
 if(!p.shadowImg||!flightAvailable()||a.t>=shadowTime)return;
 const alpha=smooth((shadowTime-a.t)/shadowTime);
 ctx.save();ctx.globalAlpha=alpha;ctx.translate(a.start.x,a.start.y);ctx.scale(a.artScale,a.artScale);
 ctx.drawImage(p.shadowImg,p.shadowXY[0]-p.xy[0]-p.size[0]/2,p.shadowXY[1]-p.xy[1]-p.size[1]/2);
 ctx.restore();
}
function updateFlightMesh(p,a,record){
 const {mesh,shadow,base,span}=record, geo=mesh.geometry, uniforms=mesh.material.uniforms;
 const opts=flightShape(a.travel);
 const positions=geo.attributes.position,physical=geo.attributes.physical;
 const [xx,yx,xy,yy]=a.matrix;
 const scaleZ=span*Math.sqrt(Math.abs(xx*yy-xy*yx));
 const textures=[['artwork',artworkTexture(p)],['sourcePhoto',rawTexture(p)]];
 for(const [key,img] of textures){
  const slot=uniforms[key];
  if(slot.value?.image!==img){
   slot.value?.dispose();slot.value=flightTexture(img);
  }else if(record.look!==p.look||record.sample!==p.sample)slot.value.needsUpdate=true;
 }
 record.look=p.look;record.sample=p.sample;
 const axis=landingAxis(p,a,record),extent=axis.hi-axis.lo;
 const zBase=p.index*.2,travel=a.travel,approach=smooth((travel-.44)/.17);
 const clearance=24*smooth((travel-.16)/.16)*(1-smooth((travel-.41)/.20));
 const skewCorrection=Math.max(0,-.15-(.12*axis.nx-.48*axis.ny));
 const liftX=.12+skewCorrection*axis.nx,liftY=-.48+skewCorrection*axis.ny;
 // Convert the receiver's roll and viewing directions back into texture
 // coordinates. The cut's current transform carries that curve through the air.
 const rollX=(axis.yy*axis.nx-axis.xy*axis.ny)/axis.scale;
 const rollY=(axis.xx*axis.ny-axis.yx*axis.nx)/axis.scale;
 const viewX=(axis.yy*liftX-axis.xy*liftY)/axis.scale;
 const viewY=(axis.xx*liftY-axis.yx*liftX)/axis.scale;
 for(let j=0;j<base.count;j++){
  const x=base.getX(j)*span,y=-base.getY(j)*span;
  const along=(axis.px*x+axis.py*y-axis.lo)/extent-.5;
  flightPoint.set(along,0,0);
  if(travel>0&&travel<1)PaperFlight.lift.displace(flightPoint,flightUV,opts,liftContext);
  const shift=(flightPoint.x-along)*extent,rise=flightPoint.z*extent;
  const lx=x+rollX*shift+viewX*rise,ly=y+rollY*shift+viewY*rise;
  const sx=xx*lx+xy*ly,sy=yx*lx+yy*ly,height=rise*scaleZ/span;
  positions.setXYZ(j,a.x+sx,-a.y-sy,zBase+height+clearance);
  physical.setXYZ(j,sx,-sy,height);
 }
 record.phase=a.t;
 positions.needsUpdate=true;physical.needsUpdate=true;
 geo.boundingSphere=null;geo.boundingBox=null;
 uniforms.settle.value=approach;uniforms.raw.value=a.raw;uniforms.highlight.value=hover===p.index?1:0;
 uniforms.altitude.value=clearance;
 if(record.turn){
  const turn=record.turn;
  const remaining=a.toArt?turn.phase:1-turn.phase;
  const mix=smooth(Math.abs(a.t-turn.phase)/Math.max(1e-9,Math.min(.18,remaining)));
  if(mix<1){
   for(const [attr,previous] of [[positions,turn.position],[physical,turn.physical]]){
    const values=attr.array;
    for(let i=0;i<values.length;i++)values[i]=lerp(previous[i],values[i],mix);
   }
   uniforms.altitude.value=lerp(turn.altitude,clearance,mix);
   uniforms.raw.value=lerp(turn.raw,a.raw,mix);
  }else record.turn=null;
 }
 mesh.visible=shadow.visible=true;
}
const restingMasks=new Map();
const maskQuad=new PaperFlight.PlaneGeometry(1,1);
function updateRestingMasks(){
 for(const p of pieces){
  const a=poses[p.index];let mask=restingMasks.get(p.index);
  if(a.t!==0){if(mask)mask.visible=false;continue;}
  if(!mask){
   const mat=new PaperFlight.ShaderMaterial({
    uniforms:{cut:{value:null}},colorWrite:false,
    vertexShader:'varying vec2 v;void main(){v=uv;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}',
    fragmentShader:'varying vec2 v;uniform sampler2D cut;void main(){if(texture2D(cut,v).a<.5)discard;gl_FragColor=vec4(0.);}'
   });
   mask=new PaperFlight.Mesh(maskQuad,mat);flightScene.add(mask);restingMasks.set(p.index,mask);
  }
  const cut=artworkTexture(p),slot=mask.material.uniforms.cut;
  if(slot.value?.image!==cut){slot.value?.dispose();slot.value=flightTexture(cut);}
  else if(mask.paperLook!==p.look)slot.value.needsUpdate=true;
  mask.paperLook=p.look;mask.visible=true;
  mask.scale.set(p.size[0]*a.artScale,p.size[1]*a.artScale,1);
  mask.position.set(a.start.x,-a.start.y,p.index*.2);
 }
}
// Let the browser composite the transparent WebGL layer. Copying its full
// backing store into the 2D scene makes software renderers wait on every frame.
function mountFlightLayer(surface){
 surface.style.cssText='position:absolute;left:0;top:0;pointer-events:none';
 surface.setAttribute('aria-hidden','true');
 stage.insertBefore(surface,loupe);
}
let hoverSurface;
function flightHoverContext(needed){
 if(!needed){if(hoverSurface)hoverSurface.hidden=true;return null;}
 if(!hoverSurface){hoverSurface=document.createElement('canvas');mountFlightLayer(hoverSurface);}
 hoverSurface.hidden=false;
 if(hoverSurface.width!==canvas.width)hoverSurface.width=canvas.width;
 if(hoverSurface.height!==canvas.height)hoverSurface.height=canvas.height;
 hoverSurface.style.width=canvas.width/DPR+'px';hoverSurface.style.height=canvas.height/DPR+'px';
 const paint=hoverSurface.getContext('2d');
 paint.setTransform(DPR,0,0,DPR,0,0);paint.clearRect(0,0,canvas.width/DPR,canvas.height/DPR);
 return paint;
}
let flightPixelLimit=Infinity,lastFlightFrame=0,lateFrames=0;
function flightResolution(now){
 if(animation!==null&&lastFlightFrame){
  const elapsed=now-lastFlightFrame;
  lateFrames=elapsed>30?lateFrames+1:0;
  if(lateFrames>=3){
   flightPixelLimit=Math.max(.75,Math.min(DPR,flightPixelLimit)*.5);
   lateFrames=0;
  }
 }else lateFrames=0;
 lastFlightFrame=animation!==null?now:0;
 return Math.min(DPR,flightPixelLimit);
}
function prepareFirstFlight(){
 if(!flightAvailable())return;
 // Submit a tiny offscreen draw to upload both faces, depth masks and mesh
 // buffers, and compile the same three materials used during playback.
 const renderer=flightRenderer,w=canvas.width/DPR,h=canvas.height/DPR;
 const density=Math.min(DPR,flightPixelLimit);
 renderer.setSize(Math.max(1,Math.round(w*density)),Math.max(1,Math.round(h*density)),false);
 flightCamera.right=w;flightCamera.top=0;flightCamera.bottom=-h;
 flightCamera.updateProjectionMatrix();
 const initialPoses=poses;
 poses=pieces.map(p=>pose(p,0));
 updateRestingMasks();
 for(const p of pieces){
  const record=createFlightMesh(p);
  flightMeshes.set(p.index,record);
  updateFlightMesh(p,poses[p.index],record);
 }
 renderer.setScissor(0,0,1,1);renderer.setScissorTest(true);
 renderer.render(flightScene,flightCamera);
 renderer.setScissorTest(false);
 poses=initialPoses;
 for(const record of flightMeshes.values())record.mesh.visible=record.shadow.visible=false;
}
function drawFlight(moving,now){
 for(const record of flightMeshes.values())record.mesh.visible=record.shadow.visible=false;
 const surface=flightRenderer?.domElement;
 if(!moving.length||!flightAvailable()){
  if(surface)surface.hidden=true;
  lastFlightFrame=0;
  for(const i of moving)drawPiece(pieces[i],poses[i]);
  return;
 }
 if(!surface.isConnected)mountFlightLayer(surface);
 surface.hidden=false;
 updateRestingMasks();
 const w=canvas.width/DPR,h=canvas.height/DPR;
 flightCamera.right=w;flightCamera.top=0;flightCamera.bottom=-h;
 flightCamera.updateProjectionMatrix();flightCamera.updateMatrixWorld();
 const density=flightResolution(now);
 const sw=Math.max(1,Math.round(w*density)),sh=Math.max(1,Math.round(h*density));
 if(surface.width!==sw||surface.height!==sh)flightRenderer.setSize(sw,sh,false);
 surface.style.width=w+'px';surface.style.height=h+'px';
 for(const i of moving){
  const p=pieces[i];
  if(!flightMeshes.has(i))flightMeshes.set(i,createFlightMesh(p));
  updateFlightMesh(p,poses[i],flightMeshes.get(i));
 }
 flightRenderer.render(flightScene,flightCamera);
}
function hitFlight(p,x,y){
 const record=flightMeshes.get(p.index);if(!record?.mesh.visible)return false;
 flightUV.set(2*x/(canvas.width/DPR)-1,1-2*y/(canvas.height/DPR));
 flightRay.setFromCamera(flightUV,flightCamera);
 for(const hit of flightRay.intersectObject(record.mesh,false)){
  const g=p.pick;
  const gx=Math.min(g.w-1,Math.floor(hit.uv.x*g.w)),gy=Math.min(g.h-1,Math.floor((1-hit.uv.y)*g.h));
  if(g.bits[gy*g.w+gx]==='1')return true;
 }
 return false;
}
initFlight();
