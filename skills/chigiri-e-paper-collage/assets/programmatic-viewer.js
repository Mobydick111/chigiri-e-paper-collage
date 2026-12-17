const canvas=document.querySelector('#canvas'),ctx=canvas.getContext('2d');
const source=document.querySelector('#source'),sc=source.getContext('2d');
const slider=document.querySelector('#explode'),select=document.querySelector('#select');
const images=new Map(); let selected='',native=false;
const placement=DATA.placement;
const size=placement?placement.canvas:DATA.canvas;
canvas.width=size[0];canvas.height=size[1];
const scale=placement?placement.scale:1;
const shift=placement?placement.translation_pixels:[0,0];
function padding(amount){return Math.ceil(Math.max(...size)*amount*.25)}
function origin(layer,amount){const pad=padding(amount);return [pad+layer.destination_xy[0]*scale+shift[0]+(layer.destination_xy[0]-DATA.canvas[0]/2)*amount*.4*scale,pad+layer.destination_xy[1]*scale+shift[1]+(layer.destination_xy[1]-DATA.canvas[1]/2)*amount*.4*scale];}
function load(url){if(images.has(url))return Promise.resolve();return new Promise((ok,fail)=>{const im=new Image();im.onload=()=>{images.set(url,im);ok()};im.onerror=fail;im.src=url})}
function focus(id){selected=id;select.value=id;const layer=DATA.layers.find(l=>l.id===id);if(!layer){document.querySelector('#name').textContent='点击纸片，查看素材来源';document.querySelector('#detail').textContent='使用成品的独立纸片与投影图层，可拆开查看叠压关系。';sc.clearRect(0,0,source.width,source.height);draw();return;}
 document.querySelector('#name').textContent=`纸片 ${id} · ${layer.family}`;
 document.querySelector('#detail').textContent=`来源：${layer.source.source_id} / ${layer.source.id}。${layer.source.treatment==='none'?'原素材经可复现调色':'已审核的哑光处理素材，经可复现调色'}。红线标示裁片资产外接框在该素材中的采样范围，包含透明边距。`;
 const im=images.get(layer.source_url);source.width=im.width;source.height=im.height;sc.drawImage(im,0,0);
 const m=layer.source_from_local_affine;sc.strokeStyle='#e54030';sc.lineWidth=Math.max(2,im.width/300);sc.beginPath();
 const corners=[[0,0],[layer.size[0],0],[layer.size[0],layer.size[1]],[0,layer.size[1]]];corners.forEach(([x,y],i)=>{const sx=m[0]*x+m[1]*y+m[2],sy=m[3]*x+m[4]*y+m[5];if(i===0)sc.moveTo(sx,sy);else sc.lineTo(sx,sy)});sc.closePath();sc.stroke();draw();}
function draw(){const amount=+slider.value,pad=padding(amount);canvas.width=size[0]+pad*2;canvas.height=size[1]+pad*2;
 if(native)canvas.style.width=`${canvas.width}px`;ctx.clearRect(0,0,canvas.width,canvas.height);ctx.drawImage(images.get(DATA.support_url),0,0,canvas.width,canvas.height);
 for(const l of DATA.layers){const [x,y]=origin(l,amount);ctx.globalAlpha=selected&&selected!==l.id?.2:1;
 const sh=images.get(l.shadow_url),im=images.get(l.piece_url),off=l.shadow.relative_offset_xy;
 ctx.drawImage(sh,x+off[0]*scale,y+off[1]*scale,sh.width*scale,sh.height*scale);ctx.drawImage(im,x,y,im.width*scale,im.height*scale);}
 ctx.globalAlpha=1;const st=images.get(DATA.stamp_url);const xy=placement?placement.stamp_destination_xy:DATA.stamp.destination_xy;ctx.drawImage(st,xy[0]+pad,xy[1]+pad);
}
for(const l of DATA.layers){const o=document.createElement('option');o.value=l.id;o.textContent=`纸片 ${l.id} · ${l.family}`;select.append(o)}
select.onchange=()=>focus(select.value);slider.oninput=draw;
document.querySelector('#reset').onclick=()=>{slider.value='0';focus('')};
document.querySelector('#sizing').onclick=()=>{native=!native;canvas.style.maxWidth=native?'none':'100%';canvas.style.width=native?`${canvas.width}px`:'';document.querySelector('#sizing').textContent=native?'适应窗口':'原始尺寸'};
canvas.onclick=e=>{const r=canvas.getBoundingClientRect(),x=(e.clientX-r.left)*canvas.width/r.width,y=(e.clientY-r.top)*canvas.height/r.height;for(const l of [...DATA.layers].reverse()){const [ox,oy]=origin(l,+slider.value),px=Math.floor((x-ox)/scale),py=Math.floor((y-oy)/scale);if(px<0||py<0||px>=l.size[0]||py>=l.size[1])continue;const test=document.createElement('canvas');test.width=l.size[0];test.height=l.size[1];const c=test.getContext('2d');c.drawImage(images.get(l.piece_url),0,0);if(c.getImageData(px,py,1,1).data[3]>20){focus(l.id);return}}focus('')};
Promise.all([load(DATA.support_url),load(DATA.stamp_url),...DATA.layers.flatMap(l=>[load(l.piece_url),load(l.shadow_url),load(l.source_url)])]).then(()=>{document.querySelector('#status').textContent=`${DATA.layers.length} 张独立纸片`;draw()}).catch(()=>{document.querySelector('#status').textContent='图层加载失败，请检查导出文件'});
