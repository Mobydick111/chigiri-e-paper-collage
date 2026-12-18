// Real-browser check for a generated source-return page (headless Chrome over CDP).
// Usage: node check_source_return.mjs PAGE.html [WIDTHxHEIGHT ...] [--shots DIR] [--edit PIECE] [--strict-grade] [--appearance] [--source-print]
// Prints one JSON line per viewport. No dependencies: Node's built-in WebSocket.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync, writeFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const args = process.argv.slice(2);
const page = resolve(args.shift());
const shotsAt = args.indexOf('--shots');
const shots = shotsAt >= 0 ? resolve(args.splice(shotsAt, 2)[1]) : null;
const editAt = args.indexOf('--edit');
const editPiece = editAt >= 0 ? args.splice(editAt, 2)[1] : null;
const appearanceAt = args.indexOf('--appearance');
const appearance = appearanceAt >= 0;
if(appearance){
  args.splice(appearanceAt,1);
  assert.ok(editPiece, '--appearance requires --edit PIECE');
}
const strictAt = args.indexOf('--strict-grade');
const strictGrade = strictAt >= 0;
if(strictGrade){
  args.splice(strictAt,1);
  assert.ok(editPiece, '--strict-grade requires --edit PIECE');
}
const sourcePrintAt = args.indexOf('--source-print');
const sourcePrint = sourcePrintAt >= 0;
if(sourcePrint)args.splice(sourcePrintAt,1);
const viewports = (args.length ? args : ['1440x900']).map(v => v.split('x').map(Number));
const candidates = ['/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/Applications/Chromium.app/Contents/MacOS/Chromium',
  ...(process.env.PATH || '').split(':').filter(Boolean).flatMap(dir =>
    ['google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser'].map(bin => join(dir, bin)))];
const CHROME = process.env.CHROME || candidates.find(existsSync);
if (!CHROME) throw new Error('Set CHROME to the Chrome or Chromium executable');

const profile = mkdtempSync(join(tmpdir(), 'sr-chrome-'));
// Keep 2D readback deterministic across repeated snapshots and undo.
const chrome = spawn(CHROME, ['--headless=new', '--disable-accelerated-2d-canvas', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--hide-scrollbars', ...(strictGrade||appearance||sourcePrint?[]:['--allow-file-access-from-files']),
  '--remote-debugging-port=0', `--user-data-dir=${profile}`, 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'] });
const wsUrl = await new Promise((ok, fail) => {
  let buf = '';
  const timer = setTimeout(() => fail(new Error('Chrome did not start')), 20000);
  chrome.stderr.on('data', d => { buf += d; const m = buf.match(/DevTools listening on (ws:\/\/\S+)/); if (m) { clearTimeout(timer); ok(m[1]); } });
});
const browser = new WebSocket(wsUrl);
await new Promise(ok => browser.addEventListener('open', ok, { once: true }));
let seq = 0; const pending = new Map();
browser.addEventListener('message', e => { const m = JSON.parse(e.data); if (m.id && pending.has(m.id)) { pending.get(m.id)(m); pending.delete(m.id); } });
const send = (method, params = {}, sessionId) => new Promise(ok => { const id = ++seq; pending.set(id, ok); browser.send(JSON.stringify({ id, method, params, sessionId })); });
const sleep = ms => new Promise(ok => setTimeout(ok, ms));

async function evaluate(sessionId, expression) {
  const r = await send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true }, sessionId);
  if (r.result?.exceptionDetails) throw new Error(r.result.exceptionDetails.text + ' ' + (r.result.exceptionDetails.exception?.description || ''));
  return r.result?.result?.value;
}
async function shot(sessionId, name) {
  if (!shots) return;
  const r = await send('Page.captureScreenshot', { format: 'png' }, sessionId);
  writeFileSync(join(shots, name), Buffer.from(r.result.data, 'base64'));
}
async function mouse(sessionId, type, x, y, held = false) {
  const press = type === 'mousePressed';
  await send('Input.dispatchMouseEvent', { type, x, y, button: type === 'mouseMoved' ? 'none' : 'left',
    buttons: press || held ? 1 : 0, clickCount: type === 'mouseMoved' ? 0 : 1 }, sessionId);
}

function settleScene(sessionId) {
  return evaluate(sessionId, 'new Promise(resolve=>{const wait=()=>sceneMotion?requestAnimationFrame(wait):resolve(true);wait()})');
}

// Observe the actual dashed stroke on the next frame, independently of the counter.
function placeholderStroke(sessionId) {
  return evaluate(sessionId, `new Promise(resolve=>{
    const stroke=ctx.stroke;
    let guide=null;
    ctx.stroke=function(path){
      if(path===silhouette)guide={transform:this.getTransform().toString(),dash:this.getLineDash(),color:this.strokeStyle};
      return stroke.apply(this,arguments);
    };
    requestDraw();
    requestAnimationFrame(()=>{delete ctx.stroke;resolve(guide)});
  })`);
}

async function scrollPhotos(sessionId, deltaY) {
  const {x,y,top,max}=await evaluate(sessionId,`(()=>{
    const r=sourcePanel.getBoundingClientRect();
    return {x:r.left+r.width/2,y:r.top+r.height/2,top:sourcePanel.scrollTop,max:sourcePanel.scrollHeight-sourcePanel.clientHeight};
  })()`);
  const target=Math.min(max,Math.max(0,top+Math.round(deltaY)));
  if(target!==top){
    await send('Input.dispatchMouseEvent',{type:'mouseWheel',x,y,deltaX:0,deltaY:target-top},sessionId);
    for(let i=0;i<60;i++){
      await sleep(50);
      if(Math.abs(await evaluate(sessionId,'sourcePanel.scrollTop')-target)<1)break;
    }
  }
  const state=await evaluate(sessionId,`new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>{
    const area=stage.getBoundingClientRect(),layout=SOURCE_RETURN_LAYOUT;
    const aligned=sources.every(s=>{
      const box=s.mount.getBoundingClientRect(),r=s.rect;
      return Math.abs(box.x+box.width/2-area.x-r.cx)<1 && Math.abs(box.y+box.height/2-area.y-r.cy)<1 &&
        Math.abs(box.width-r.bounds.w)<1 && Math.abs(box.height-r.bounds.h)<1;
    });
    resolve({top:layout.scrollTop,art:layout.art,aligned,reachable:layout.photosReachable,
      endsInside:layout.endsInside,windowY:window.scrollY});
  })))`);
  assert.ok(Math.abs(state.top-target)<1,'the source column accepts wheel input');
  assert.ok(state.aligned&&state.reachable&&state.endsInside,'scrolled photos and flight targets stay aligned');
  assert.equal(state.windowY,0);
  return state;
}

async function checkStrictGrade(sessionId) {
  await sleep(280);
  await evaluate(sessionId, 'zoomButton.click(),true');
  await sleep(100);
  const [x,y] = await evaluate(sessionId, `(()=>{
    const rect=dcanvas.getBoundingClientRect(),center=frameCenter(editor.corners);
    return [rect.left+center[0],rect.top+center[1]];
  })()`);
  await mouse(sessionId, 'mouseMoved', x, y);
  await mouse(sessionId, 'mousePressed', x, y);
  assert.equal(await evaluate(sessionId, 'gesture?.mode'),'move');
  for(const fraction of [.25,.5,.75,1]){
    await mouse(sessionId, 'mouseMoved', x-15*fraction, y-22*fraction, true);
    await sleep(30);
  }
  await mouse(sessionId, 'mouseReleased', x-15, y-22);
  await sleep(100);
  const result = await evaluate(sessionId, `(()=>{
    const piece=pieces[detailIndex];
    return {id:piece.id,changed:edits.has(piece),painted:piece.artSampleMapping===piece.sample,
      graded:piece.grade!==null&&Boolean(gradeTables[piece.grade])};
  })()`);
  assert.deepEqual(result, {id:editPiece,changed:true,painted:true,graded:true});
  return result;
}

async function checkEditor(sessionId, width, height) {
  const evalPage = expression => evaluate(sessionId, expression);
  const frame = () => evalPage('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))');
  const click = async id => {
    await evalPage(`document.getElementById(${JSON.stringify(id)}).click(),true`);
    await frame();
    if(id==='close')await settleScene(sessionId);
  };
  const historyButtons = () => evalPage(`[undoButton,redoButton].map(button=>{
    const {left,top,width,height}=button.getBoundingClientRect();
    return {global:Boolean(button.closest('header'))&&!drawer.contains(button),left,top,width,height};
  })`);
  async function press(key, code, modifiers = 0) {
    await send('Input.dispatchKeyEvent', { type: 'rawKeyDown', key, code, modifiers }, sessionId);
    await send('Input.dispatchKeyEvent', { type: 'keyUp', key, code, modifiers }, sessionId);
    await frame();
  }
  const url = pathToFileURL(page);
  url.searchParams.set('piece', editPiece);
  url.searchParams.set('t', '0.72');
  async function openTrial() {
    await send('Page.navigate', { url: 'about:blank' }, sessionId);
    await send('Page.navigate', { url: url.href }, sessionId);
    for (let attempt = 0; attempt < 100; attempt++) {
      if (await evalPage('document.documentElement?.dataset.ready') === '1') {
        await sleep(280);
        return;
      }
      await sleep(50);
    }
    throw new Error('Trial viewer did not load');
  }
  const snapshot = () => evalPage(`(()=>{
    const piece=pieces[detailIndex],sourceRect=dcanvas.getBoundingClientRect();
    const project=([x,y])=>[x+sourceRect.left,y+sourceRect.top];
    const art=L.art,scale=paperScale*art.scale;
    const at=Math.max(0,Math.floor((art.x+paperX*art.scale+piece.artBox[0]*scale)*DPR));
    const top=Math.max(0,Math.floor((art.y+paperY*art.scale+piece.artBox[1]*scale)*DPR));
    const sw=Math.max(1,Math.ceil((piece.artBox[2]-piece.artBox[0])*scale*DPR));
    const sh=Math.max(1,Math.ceil((piece.artBox[3]-piece.artBox[1])*scale*DPR));
    const pixels=ctx.getImageData(at,top,sw,sh).data;
    let hash=0;for(const value of pixels)hash=(Math.imul(hash,31)+value)|0;
    const texture=artworkTexture(piece),alpha=document.createElement('canvas');
    alpha.width=texture.width;alpha.height=texture.height;
    const alphaCtx=alpha.getContext('2d');alphaCtx.drawImage(texture,0,0);
    const silhouette=alphaCtx.getImageData(0,0,alpha.width,alpha.height).data;
    let alphaHash=0;for(let at=3;at<silhouette.length;at+=4)alphaHash=(Math.imul(alphaHash,31)+silhouette[at])|0;
    return {id:piece.id,corners:editor.corners.map(project),rotations:editor.rotations.map(project),
      matrix:piece.sample.matrix,adjustment:piece.adjustment,inside:fitsSource(piece,piece.sample),
      hash,alphaHash,position:[...piece.xy,...piece.size]};
  })()`);
  const distance = (first, second) => Math.hypot(first[0]-second[0],first[1]-second[1]);
  const midpoint = (first, second) => first.map((coordinate, index) => (coordinate+second[index])/2);
  async function drag(from, to, during) {
    await mouse(sessionId, 'mouseMoved', ...from);
    await mouse(sessionId, 'mousePressed', ...from);
    for (const fraction of [.25,.5,.75,1]) {
      const point = from.map((coordinate, index) => coordinate+(to[index]-coordinate)*fraction);
      await mouse(sessionId, 'mouseMoved', ...point, true);
      await frame();
    }
    if (during) await during();
    await mouse(sessionId, 'mouseReleased', ...to);
    await frame();
  }
  await openTrial();
  assert.equal(await evalPage('pieces[detailIndex].id'), editPiece);
  assert.equal(await evalPage('drawer.querySelector(".detail-body").firstElementChild.className'), 'source-head');
  assert.equal(await evalPage('poses.every(pose=>pose.t===0)'), true);
  const toolbar = await historyButtons();
  assert.ok(toolbar.every(button=>button.global&&button.width>0&&button.height>0
    &&button.left>=0&&button.left+button.width<=width));
  const layout = await evalPage(`(()=>{
    const scene=canvas.getBoundingClientRect(),panel=drawer.getBoundingClientRect(),art=L.art;
    return {scene:[scene.left+art.x+art.w,scene.top+art.y+art.h],panel:[panel.left,panel.top,panel.right,panel.bottom],
      artFits:art.x>=0&&art.y>=0&&art.x+art.w<=scene.width&&art.y+art.h<=scene.height};
  })()`);
  assert.ok(layout.artFits);
  assert.ok(width > 740 ? layout.scene[0] <= layout.panel[0]+1 : layout.scene[1] <= layout.panel[1]+1);
  assert.ok(layout.panel[2] <= width+1 && layout.panel[3] <= height+1);
  await shot(sessionId, `${width}x${height}-drawer.png`);
  await click('zoom-sample');
  const initial = await snapshot();
  assert.equal(await evalPage('undoButton.disabled&&redoButton.disabled'), true);
  const actualShape = await evalPage(`(()=>{
    const corners=editor.corners;
    const point=(along,down)=>[0,1].map(axis=>corners[0][axis]+along*(corners[1][axis]-corners[0][axis])+down*(corners[3][axis]-corners[0][axis]));
    const opacity=point=>hctx.getImageData(Math.round(point[0]*DPR),Math.round(point[1]*DPR),1,1).data[3];
    const values=[];
    for(let along=.1;along<.95;along+=.05)for(let down=.1;down<.95;down+=.05)values.push(opacity(point(along,down)));
    return values.some(value=>value===0)&&values.some(value=>value>=150);
  })()`);
  assert.ok(actualShape, 'the selected test piece must have a non-rectangular mask');
  const center = midpoint(initial.corners[0], initial.corners[2]);
  await mouse(sessionId, 'mouseMoved', ...center);
  assert.equal(await evalPage('dcanvas.style.cursor'), 'grab');
  await mouse(sessionId, 'mousePressed', ...center);
  await mouse(sessionId, 'mouseMoved', center[0]-10, center[1]-10, true);
  await press('Escape', 'Escape');
  await mouse(sessionId, 'mouseReleased', center[0]-10, center[1]-10);
  assert.deepEqual((await snapshot()).matrix, initial.matrix);
  assert.equal(await evalPage('undoButton.disabled'), true, 'canceled drag creates no undo step');
  await drag(center, [center[0]-18,center[1]-24], async () => {
    const live = await snapshot();
    assert.notEqual(live.hash, initial.hash, 'collage updates before pointerup');
    assert.equal(live.alphaHash, initial.alphaHash, 'paper alpha stays identical');
    assert.deepEqual(live.position, initial.position);
    assert.equal(await evalPage('localStorage.getItem(storageKey(pieces[detailIndex]))'), null);
  });
  const moved = await snapshot();
  assert.ok(moved.inside);
  const coloring = await evalPage(`(()=>{
    const piece=pieces[detailIndex];
    if(piece.grade===null)return null;
    const pixels=mappedPixels(piece),sample=artworkTexture(piece),{ink}=edgeMasks(piece);
    const read=surface=>surface.getContext('2d').getImageData(0,0,surface.width,surface.height).data;
    const actual=read(sample),expected=pixels.slice();
    applySampleGrade(expected,piece.grade);
    let altered=0,missed=0;
    for(let offset=0;offset<pixels.length;offset+=4){
      if(ink[offset/4]!==255||actual[offset+3]!==255)continue;
      for(let channel=offset;channel<offset+3;channel++){
        if(Math.abs(expected[channel]-pixels[channel])>3){
          altered++;
          if(Math.abs(expected[channel]-actual[channel])>1)missed++;
        }
      }
    }
    return {altered,missed};
  })()`);
  if(coloring?.altered)assert.equal(coloring.missed,0,'resampling applies the recorded grade to the opaque ink');
  const anchor = moved.corners[2], corner = moved.corners[0];
  await drag(corner, corner.map((value, axis) => value + (value-anchor[axis])*.16));
  const scaled = await snapshot();
  assert.ok(distance(anchor, scaled.corners[2]) < .01, 'opposite corner is fixed');
  assert.ok(distance(scaled.corners[0], scaled.corners[2]) > distance(corner, anchor));
  const centerAfterScale = midpoint(scaled.corners[0], scaled.corners[2]), rotation = scaled.rotations[0];
  const dx = rotation[0]-centerAfterScale[0], dy = rotation[1]-centerAfterScale[1];
  const angle = .3;
  await drag(rotation, [centerAfterScale[0]+dx*Math.cos(angle)-dy*Math.sin(angle),
    centerAfterScale[1]+dx*Math.sin(angle)+dy*Math.cos(angle)]);
  const turned = await snapshot();
  assert.ok(turned.inside && distance(turned.adjustment, scaled.adjustment) > .05);
  assert.ok(distance(midpoint(turned.corners[0], turned.corners[2]), centerAfterScale) < .01);
  assert.equal(turned.alphaHash, initial.alphaHash);
  await press('z', 'KeyZ', 2);
  const unturned = await snapshot();
  assert.deepEqual(unturned.matrix, scaled.matrix, 'one undo rolls back the whole rotation');
  assert.equal(unturned.hash, scaled.hash);
  await click('undo-sample');
  assert.deepEqual((await snapshot()).matrix, moved.matrix, 'scaling is one undo step');
  await press('Z', 'KeyZ', 12);
  assert.deepEqual((await snapshot()).matrix, scaled.matrix);
  await click('redo-sample');
  assert.deepEqual((await snapshot()).matrix, turned.matrix);
  assert.equal(await evalPage('redoButton.disabled'), true);
  await shot(sessionId, `${width}x${height}-edited.png`);
  await click('next');
  await click('zoom-sample');
  const second = await snapshot(), secondCenter = midpoint(second.corners[0], second.corners[2]);
  await drag(secondCenter, [secondCenter[0]+12,secondCenter[1]+14]);
  const changedSecond = await snapshot();
  assert.notDeepEqual(changedSecond.matrix, second.matrix);
  assert.match(await evalPage('document.getElementById("storage-status").textContent'), /已保存/);
  await click('prev');
  await click('undo-sample');
  assert.equal((await snapshot()).id, second.id, 'undo selects the affected paper');
  assert.deepEqual((await snapshot()).matrix, second.matrix);
  assert.equal(await evalPage('localStorage.getItem(storageKey(pieces[detailIndex]))'), null, 'undo saves the original mapping');
  await press('y', 'KeyY', 2);
  assert.deepEqual((await snapshot()).matrix, changedSecond.matrix);
  await click('close');
  assert.deepEqual(await historyButtons(), toolbar, 'the toolbar stays in the same place with the drawer closed');
  const {left,top,width:buttonWidth,height:buttonHeight} = toolbar[0];
  const buttonPoint = [left+buttonWidth/2, top+buttonHeight/2];
  await mouse(sessionId, 'mousePressed', ...buttonPoint);
  await mouse(sessionId, 'mouseReleased', ...buttonPoint);
  await frame();
  assert.equal(await evalPage('drawer.hidden&&progress===.72'), true, 'global undo leaves the drawer closed and keeps progress');
  assert.deepEqual(await evalPage('pieces[detailIndex].sample.matrix'), second.matrix);
  await press('Z', 'KeyZ', 10);
  assert.equal(await evalPage('drawer.hidden'), true, 'global redo leaves the drawer closed');
  assert.deepEqual(await evalPage('pieces[detailIndex].sample.matrix'), changedSecond.matrix);
  await openTrial();
  assert.deepEqual((await snapshot()).matrix, turned.matrix, 'first edit survives reload');
  assert.equal(await evalPage('undoButton.disabled&&redoButton.disabled'), true, 'a reload starts fresh history');
  await click('next');
  assert.deepEqual((await snapshot()).matrix, changedSecond.matrix, 'second edit survives reload');
  await click('prev');
  await click('close');
  assert.equal(await evalPage('SOURCE_RETURN_CHECK.progress()'), .72);
  const landing = await evalPage(`(()=>{
    const piece=pieces[detailIndex],rect=sources[piece.source].rect,end=pose(piece,1);
    const local=frameCorners(piece)[0],mapped=mapPoint(piece.sample.matrix,local);
    const [x,y]=local.map((value,axis)=>value-piece.size[axis]/2);
    const target=rect.transform.transformPoint({x:mapped[0],y:mapped[1]});
    return {matches:Math.hypot(end.x+end.matrix[0]*x+end.matrix[2]*y-target.x,
      end.y+end.matrix[1]*x+end.matrix[3]*y-target.y)<.001,
      moved:Math.hypot(...piece.sample.center.map((value,axis)=>value-piece.original.center[axis]))>1};
  })()`);
  assert.deepEqual(landing, {matches:true,moved:true});
  const holeAlpha = () => evalPage(`(()=>{
    const piece=pieces[detailIndex],grid=piece.pick,source=sources[piece.source],buffer=source.buffer;
    const target=buffer.getContext('2d'),pixels=target.getImageData(0,0,buffer.width,buffer.height).data;
    const values=[];
    for(let index=0;index<grid.bits.length;index++){
      if(grid.bits[index]!=='1')continue;
      const local=[(index%grid.w+.5)*piece.size[0]/grid.w,(Math.floor(index/grid.w)+.5)*piece.size[1]/grid.h];
      const [px,py]=mapPoint(piece.sample.matrix,local);
      const bx=Math.floor(px*buffer.width/source.size[0]),by=Math.floor(py*buffer.height/source.size[1]);
      values.push(pixels[(by*buffer.width+bx)*4+3]);
    }
    return Math.min(...values);
  })()`);
  await evalPage('SOURCE_RETURN_CHECK.setProgress(1),true');await frame();
  assert.ok(await holeAlpha() < 220, 'edited sample punches a hole at the new location');
  await evalPage('SOURCE_RETURN_CHECK.setProgress(0),true');await frame();
  assert.equal(await holeAlpha(), 255, 'new hole fills when paper returns');
  await openTrial();
  await evalPage(`(()=>{
    const selected=pieces[detailIndex],neighbor=pieces[ordered[(selected.rank+1)%pieces.length]];
    for(const piece of [selected,neighbor])localStorage.removeItem(storageKey(piece));
  })()`);
  await openTrial();
  await evalPage(`Storage.prototype.setItem=()=>{throw new DOMException('Storage is disabled','SecurityError')},true`);
  async function moveAcrossPhoto() {
    // The storage warning can resize the mobile drawer after the first edit.
    // Measure each drag afresh and use the far side of the actual photograph.
    const before = await snapshot(), start = midpoint(before.corners[0], before.corners[2]);
    const [top, height] = await evalPage(`[dcanvas.getBoundingClientRect().top+editor.y,
      sources[pieces[detailIndex].source].size[1]*editor.scale]`);
    const endY = top + height * (start[1] > top + height / 2 ? .2 : .8);
    await drag(start, [start[0],endY]);
    const after = await snapshot(), end = midpoint(after.corners[0],after.corners[2]);
    assert.ok(after.inside && (end[1]-start[1])*Math.sign(endY-start[1]) > 50);
  }
  await moveAcrossPhoto();
  assert.equal(await evalPage('document.getElementById("storage-status").textContent'), '仅本次有效');
  await click('undo-sample');
  assert.deepEqual((await snapshot()).matrix, initial.matrix);
  assert.equal(await evalPage('redoButton.disabled'), false);
  await moveAcrossPhoto();
  assert.equal(await evalPage('redoButton.disabled'), true, 'a new edit discards the redo branch');
  await openTrial();
  assert.deepEqual((await snapshot()).matrix, initial.matrix, 'blocked writes do not survive reload');
  await click('close');
  await evalPage('SOURCE_RETURN_CHECK.setProgress(1),true');await frame();
  const piecePoint = () => evalPage(`(()=>{
    const piece=pieces[detailIndex],grid=piece.pick,pose=poses[detailIndex],rect=canvas.getBoundingClientRect();
    for(let index=0;index<grid.bits.length;index++){
      if(grid.bits[index]!=='1')continue;
      const localX=((index%grid.w+.5)/grid.w-.5)*piece.size[0],localY=((Math.floor(index/grid.w)+.5)/grid.h-.5)*piece.size[1];
      const x=pose.x+pose.matrix[0]*localX+pose.matrix[2]*localY,y=pose.y+pose.matrix[1]*localX+pose.matrix[3]*localY;
      if(pickExact(x,y)===piece.index&&pickExact(x+.9,y+.9)===piece.index&&pickExact(x-.9,y-.9)===piece.index)return [x+rect.left,y+rect.top];
    }
    return null;
  })()`);
  const checkRaggedOutline = async point => {
    assert.ok(point, 'chosen paper has a visible face on the collage');
    await mouse(sessionId, 'mouseMoved', ...point);
    await frame();
    const drawn = await evalPage(`(()=>{
      const width=hoverMask.width,height=hoverMask.height;
      const mask=hoverMaskCtx.getImageData(0,0,width,height).data;
      const line=hoverOutlineCtx.getImageData(0,0,width,height).data;
      let core=0,insideEdge=0;
      for(let row=Math.floor(height*.22);row<height*.78;row++)for(let col=Math.floor(width*.23);col<width*.77;col++){
        const offset=(row*width+col)*4;
        if(mask[offset+3]>230&&line[offset+3]<15)core++;
        if(mask[offset+3]<48&&line[offset+3]>85&&line[offset]===229)insideEdge++;
      }
      return {id:pieces[hover]?.id,core,insideEdge};
    })()`);
    assert.equal(drawn.id, editPiece);
    assert.ok(drawn.core>0&&drawn.insideEdge>0, 'the highlight follows the ragged paper edge rather than its box');
  };
  const point = await piecePoint();
  await checkRaggedOutline(point);
  await shot(sessionId, `${width}x${height}-paper-outline.png`);
  const transition = await evalPage(`new Promise(resolve=>{
    const previous={...shownScene.art},frames=[];
    canvas.dispatchEvent(new MouseEvent('click',{clientX:${point[0]},clientY:${point[1]}}));
    const origin={...sceneMotion?.from.art};
    const inspect=()=>{
      const {art,shownProgress}=shownScene;
      const pixel=ctx.getImageData(Math.round((art.x+art.w*.08)*DPR),Math.round((art.y+art.h*.08)*DPR),1,1).data;
      frames.push({scale:art.scale,progress:shownProgress,paper:pixel[0]!==245||pixel[1]!==246||pixel[2]!==240});
      if(sceneMotion)requestAnimationFrame(inspect);
      else resolve({previous,origin,next:L.art,frames});
    };
    requestAnimationFrame(inspect);
  })`);
  assert.deepEqual(transition.origin, transition.previous, 'opening starts at the actual overview position');
  if(width>740){
    for(const key of ['x','y','w','h','scale'])
      assert.ok(Math.abs(transition.next[key]-transition.previous[key])<.01,
        'the desktop drawer occupies the photo board and preserves the collage position');
  }else{
    assert.ok(transition.next.scale<transition.previous.scale);
    assert.ok(transition.frames.some(frame=>frame.scale>transition.next.scale&&frame.scale<transition.previous.scale),
      'the narrow drawer animates the collage into the available space');
  }
  assert.ok(transition.frames.every(frame=>frame.progress===0&&frame.paper), 'the complete collage stays visible throughout');
  await checkRaggedOutline(await piecePoint());
  return {passed:true,piece:editPiece,second:second.id,layout,coloring,transitionFrames:transition.frames.length};
}

async function checkAppearance(sessionId, width, height) {
  const evalPage = expression => evaluate(sessionId, expression);
  const frame = () => evalPage('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))');
  const click = async id => {
    await evalPage(`document.getElementById(${JSON.stringify(id)}).click(),true`);
    await frame();
  };
  const selected = 'pieces[detailIndex]';
  const settleDrawer = () => evalPage('Promise.all(drawer.getAnimations().map(animation=>animation.finished)).then(()=>true)');
  const read = () => evalPage(`(()=>{
    const piece=${selected},{paper,ink}=edgeMasks(piece);
    const hash=values=>values.reduce((value,pixel)=>(Math.imul(value,31)+pixel)|0,0);
    return {id:piece.id,look:piece.look,original:piece.originalLook,sample:piece.adjustment,
      paper:hash(paper),ink:hash(ink),baked:artworkTexture(piece)===piece.pieceImg,
      artwork:piece.artPixels&&hash(piece.artPixels.data),history:undoHistory.length,
      tab:tabs.findIndex(tab=>tab.getAttribute('aria-selected')==='true')};
  })()`);
  const slider = async (key,fraction,{drag=false,beforeRelease}={}) => {
    const [left,right,y,position] = await evalPage(`(()=>{
      const input=document.getElementById('look-'+${JSON.stringify(key)});
      input.scrollIntoView({block:'nearest'});
      const box=input.getBoundingClientRect();
      return [box.left+9,box.right-9,box.top+box.height/2,(input.valueAsNumber-input.min)/(input.max-input.min)];
    })()`);
    const x = left+(right-left)*fraction;
    const start=drag?left+(right-left)*position:x;
    await mouse(sessionId,'mouseMoved',start,y);
    await mouse(sessionId,'mousePressed',start,y);
    if(drag){
      for(const step of [.25,.5,.75,1]){
        await send('Input.dispatchMouseEvent',{type:'mouseMoved',x:start+(x-start)*step,y,
          button:'left',buttons:1},sessionId);
        await frame();
      }
    }
    if(beforeRelease)await beforeRelease();
    await mouse(sessionId,'mouseReleased',x,y);
    await frame();
  };
  async function reload() {
    await send('Page.reload',{},sessionId);
    await sleep(200);
    for(let i=0;i<100;i++){
      if(await evalPage('document.documentElement?.dataset.ready')==='1'){
        await settleScene(sessionId);await settleDrawer();return;
      }
      await sleep(50);
    }
    throw new Error('Appearance trial did not reload');
  }
  await settleScene(sessionId);await settleDrawer();
  await evalPage(`(()=>{
    const selected=${selected},neighbor=pieces[ordered[(selected.rank+1)%pieces.length]];
    for(const piece of [selected,neighbor])for(const kind of ['sample','appearance'])localStorage.removeItem(storageKey(piece,kind));
  })()`);
  await reload();
  const initial=await read();
  assert.equal(initial.id,editPiece);
  assert.ok(initial.baked && initial.tab===0);
  const readControls=()=>evalPage('Object.fromEntries(controls.map(c=>[c.key,c.input.valueAsNumber]))');
  const baseline=await evalPage('gradeReadings(pieces[detailIndex])');
  const displayed=await readControls();
  for(const [key,value] of Object.entries(baseline))assert.equal(displayed[key],value);
  await click('appearance-tab');
  assert.ok(await evalPage(`(()=>{
    const scene=canvas.getBoundingClientRect(),panel=drawer.getBoundingClientRect();
    return ${width}>740?scene.left+L.art.x+L.art.w<=panel.left+1:scene.top+L.art.y+L.art.h<=panel.top+1;
  })()`));
  await shot(sessionId,`${width}x${height}-appearance-initial.png`);
  await slider('saturation',.12,{drag:true,beforeRelease:async()=>{
    const live=await read();
    assert.ok(live.look.saturation<0 && !live.baked,JSON.stringify(live));
    assert.equal(live.history,0);
    assert.ok(await evalPage('pieces[detailIndex].artSampleLook===pieces[detailIndex].look'));
  }});
  const colored=await read();
  assert.equal(colored.history,1,'one drag records one edit');
  assert.equal(colored.paper,initial.paper);
  assert.equal(colored.ink,initial.ink);
  await click('sample-tab');
  await click('zoom-sample');
  const [x,y]=await evalPage(`(()=>{
    const rect=dcanvas.getBoundingClientRect(),center=frameCenter(editor.corners);
    return [rect.left+center[0],rect.top+center[1]];
  })()`);
  await mouse(sessionId,'mousePressed',x,y);
  await mouse(sessionId,'mouseMoved',x-15,y-22,true);
  await frame();
  await mouse(sessionId,'mouseReleased',x-15,y-22);
  await frame();
  const moved=await read();
  assert.notDeepEqual(moved.sample,initial.sample);
  assert.deepEqual(moved.look,colored.look);
  assert.notEqual(moved.artwork,colored.artwork);
  assert.equal(moved.history,2);
  await click('edge-tab');
  await slider('roughness',.1);
  const rough=await read();
  assert.notEqual(rough.paper,initial.paper,'roughness changes the thin torn outline');
  await slider('white',0);
  const first=await read();
  assert.equal(first.paper,rough.paper,'white adjusts ink, leaving the paper mask alone');
  assert.notEqual(first.ink,rough.ink);
  assert.equal(first.ink,first.paper,'zero white prints to the edge');
  assert.equal(first.history,4);
  await shot(sessionId,`${width}x${height}-appearance.png`);
  await click('next');
  const other=await read();
  assert.equal(other.tab,2);
  await click('appearance-tab');
  assert.deepEqual(other.look,other.original);
  await slider('brightness',.63);
  const second=await read();
  assert.notDeepEqual(second.look,other.look);
  await click('prev');
  await click('undo-sample');
  const undoOther=await read();
  assert.equal(undoOther.id,other.id);
  assert.deepEqual(undoOther.look,other.look);
  await click('undo-sample');
  assert.equal((await read()).ink,rough.ink);
  await click('redo-sample');
  await click('redo-sample');
  assert.deepEqual((await read()).look,second.look);
  await reload();
  const loaded=await read();
  assert.deepEqual(loaded.look,first.look);
  assert.deepEqual(loaded.sample,moved.sample);
  assert.equal(loaded.tab,0);
  await click('appearance-tab');
  await click('next');
  assert.deepEqual((await read()).look,second.look);
  await click('prev');
  await click('reset-appearance');
  const restored=await read();
  assert.deepEqual(restored.look,initial.look);
  assert.deepEqual(restored.sample,moved.sample);
  await click('next');
  assert.deepEqual((await read()).look,second.look);
  await click('close');
  assert.ok(await evalPage(`(()=>{
    const piece=${selected},source=sources[piece.source],end=pose(piece,1);
    const center=source.rect.transform.transformPoint({x:piece.sample.center[0],y:piece.sample.center[1]});
    return Math.hypot(end.x-center.x,end.y-center.y)<.001;
  })()`));
  await click('undo-sample');
  assert.ok(await evalPage('drawer.hidden'));
  await reload();
  await click('appearance-tab');
  await evalPage(`Storage.prototype.setItem=()=>{throw new DOMException('Storage is disabled','SecurityError')},true`);
  await slider('contrast',.22);
  assert.equal(await evalPage('document.getElementById("appearance-storage-status").textContent'),'仅本次有效');
  await reload();
  assert.deepEqual((await read()).look,first.look,'blocked writes do not replace saved edits');
  await click('appearance-tab');
  await evalPage("document.getElementById('look-strength').focus(),true");
  await send('Input.dispatchKeyEvent',{type:'rawKeyDown',key:'Home',code:'Home'},sessionId);
  await send('Input.dispatchKeyEvent',{type:'keyUp',key:'Home',code:'Home'},sessionId);
  await frame();
  const ungraded=await read();
  assert.equal(ungraded.id,first.id);
  assert.equal(ungraded.look.strength,0,'keyboard reaches the ungraded setting');
  assert.equal(ungraded.history,1);
  return {passed:true,first:first.id,second:second.id};
}

// A blank cutout must visibly change the detail view even with a screened photo.
async function checkDetailMask(sessionId) {
  const clip = await evaluate(sessionId, `(()=>{
    const rect=dcanvas.getBoundingClientRect();
    return {x:Math.ceil(rect.left),y:Math.ceil(rect.top),
      width:Math.floor(rect.width)-1,height:Math.floor(rect.height)-1,scale:1};
  })()`);
  const capture = async () => (await send('Page.captureScreenshot',{format:'png',clip},sessionId)).result.data;
  const actual = await capture();
  // Restore the real asset immediately. Only the pixels from this draw are compared.
  await evaluate(sessionId, `(()=>{
    const piece=pieces[detailIndex],raw=piece.rawImg;
    try {
      piece.rawImg=document.createElement('canvas');
      drawDetail();
    } finally { piece.rawImg=raw; }
  })()`);
  const empty = await capture();
  await evaluate(sessionId,'drawDetail()');
  assert.ok(actual!==empty,'the paper cutout must remain visible over the source preview');
}

async function checkCollagePrint(sessionId, width, height) {
  const page = expression => evaluate(sessionId, expression);
  const pending = () => page(`new Promise((resolve,reject)=>{
    const start=performance.now();
    function wait(){
      if(collagePrintOverlay&&!exportButton.disabled)resolve(true);
      else if(performance.now()-start>25000)reject(Error(collagePrintStatus.textContent||'Missing collage screen'));
      else setTimeout(wait,40);
    }
    wait();
  })`);
  assert.deepEqual(await page(`[
    collagePrintToggle.closest('.controls')!==null,
    collagePrintToggle.getAttribute('aria-pressed'),
    ['frequency','dpi','angle','size','gamma','white','black','mix'].map(key=>Number(collagePrintControls[key].value))
  ]`),[true,'false',[126,300,0,1600,1,8,100,60]]);

  const frame = () => page('new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(true))))');
  const artwork = async () => {
    await frame();
    const clip = await page(`(()=>{
      const {x,y,w,h}=shownScene.art,box=canvas.getBoundingClientRect();
      return {x:Math.ceil(box.left+x)+1,y:Math.ceil(box.top+y)+1,
        width:Math.floor(w)-2,height:Math.floor(h)-2,scale:1};
    })()`);
    const {result} = await send('Page.captureScreenshot',{format:'png',clip},sessionId);
    return createHash('sha256').update(result.data).digest('hex');
  };
  const change = (key,value) => page(`collagePrintControls.${key}.value=${value},
    collagePrintControls.${key}.dispatchEvent(new Event('input')),true`);

  // Capture the actual export while leaving the browser's downloads folder alone.
  await page(`window.capturePrintExport=()=>new Promise((resolve,reject)=>{
    const click=HTMLAnchorElement.prototype.click;
    const timeout=setTimeout(()=>{
      HTMLAnchorElement.prototype.click=click;
      reject(Error('No PNG export'));
    },5000);
    HTMLAnchorElement.prototype.click=function(){
      clearTimeout(timeout);
      HTMLAnchorElement.prototype.click=click;
      const image=new Image();
      image.onload=()=>{
        if(image.width!==CW||image.height!==CH){reject(Error('Wrong PNG dimensions'));return;}
        const surface=blankCanvas(CW,CH),paint=surface.getContext('2d');
        paint.drawImage(image,0,0);
        resolve(paint.getImageData(0,0,CW,CH).data);
      };
      image.onerror=reject;
      image.src=this.href;
    };
    exportButton.click();
  }),true`);
  const originalArt = await artwork();
  await shot(sessionId,`${width}x${height}-collage-print-off.png`);
  await page(`capturePrintExport().then(data=>{window.originalPrintExport=data;return true})`);
  await page(`window.originalBoard=sources[0].boardPhoto.toDataURL();collagePrintToggle.click(),true`);
  await pending();
  assert.notEqual(await artwork(),originalArt,'the completed collage displays the screen');
  assert.ok(await page(`sources[0].boardPhoto.toDataURL()===window.originalBoard`),'the source board keeps its pixels');
  assert.ok(await page(`pieces.every(piece=>artworkTexture(piece)===piece.pieceImg&&rawTexture(piece)===piece.rawImg)`),
    'piece and flight textures are independent of the screen');
  const pixels = await page(`capturePrintExport().then(after=>{
    const before=window.originalPrintExport;
    const {mask}=composeForCollagePrint();
    const coverage=mask.getContext('2d').getImageData(0,0,CW,CH).data;
    const overlay=collagePrintOverlay.getContext('2d').getImageData(0,0,CW,CH).data;
    let changed=0,protectedPixels=0,modifiedProtected=0,unexpected=0;
    for(let i=0;i<before.length;i+=4){
      const differs=before[i]!==after[i]||before[i+1]!==after[i+1]||before[i+2]!==after[i+2]||before[i+3]!==after[i+3];
      if(differs)changed++;
      if(coverage[i]!==255||coverage[i+3]!==255){
        protectedPixels++;
        if(differs||overlay[i+3])modifiedProtected++;
      }
      if(!overlay[i+3]&&differs)unexpected++;
    }
    return {changed,protectedPixels,modifiedProtected,unexpected};
  })`);
  assert.ok(pixels.changed>0&&pixels.protectedPixels>0);
  assert.equal(pixels.modifiedProtected,0,'protected paper, shadow and background pixels stay identical in the PNG');
  assert.equal(pixels.unexpected,0,'export uses the same screen overlay as the viewer');
  await shot(sessionId,`${width}x${height}-collage-print.png`);
  await page('collagePrintToggle.click(),true');
  assert.ok(await page(`capturePrintExport().then(data=>!collagePrintOverlay&&
    data.every((value,index)=>value===window.originalPrintExport[index]))`),
    'disabling the screen clears the preview overlay and restores the original PNG');

  await page('showDetail(0),true');
  await settleScene(sessionId);
  await frame();
  await page('window.originalDetail=dcanvas.toDataURL();collagePrintToggle.click(),true');
  await pending();
  await frame();
  assert.ok(await page('dcanvas.toDataURL()===window.originalDetail'),'the editor uses the original photo');
  await checkDetailMask(sessionId);
  const detailArt = await artwork();
  const overlay = () => page(`collagePrintOverlay.toDataURL()`);
  const before = await overlay();
  await change('frequency',90);
  await pending();
  const frequencyOverlay = await overlay();
  assert.notEqual(frequencyOverlay,before,'frequency changes the canvas screen');
  assert.notEqual(await artwork(),detailArt);
  await change('white',35);
  await pending();
  assert.notEqual(await overlay(),frequencyOverlay,'white point changes ink coverage');
  await change('mix',45);
  await page(`document.getElementById('source-print-reset').click(),true`);
  await pending();
  assert.equal(await page('collagePrintSettings.mix'),60,'reset restores the default strength');
  assert.equal(await overlay(),before,'reset restores the canvas screen');

  const edit = await page(`(()=>{
    const p=pieces[detailIndex],original=p.look;
    const mask=printableInkMask(p).toDataURL();
    useLook(p,{...original,white:original.white===0?100:0,roughness:original.roughness===0?100:0});
    return {invalidated:!collagePrintOverlay,maskChanged:printableInkMask(p).toDataURL()!==mask};
  })()`);
  assert.ok(edit.invalidated,'edge changes invalidate the screen');
  assert.ok(edit.maskChanged,'edge changes update the printable interior');
  await pending();
  await page('useLook(pieces[detailIndex],pieces[detailIndex].originalLook),true');
  await pending();
  await change('mix',0);
  assert.deepEqual(await page('[collagePrintOverlay,exportButton.disabled]'),[null,false]);
  return {passed:true,...pixels,edgeMaskChanged:edit.maskChanged};
}

const results = [];
try {
  for (const [w, h] of viewports) {
    const { result: { targetId } } = await send('Target.createTarget', { url: 'about:blank' });
    const { result: { sessionId } } = await send('Target.attachToTarget', { targetId, flatten: true });
    await send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: false }, sessionId);
    await send('Page.enable', {}, sessionId); await send('Runtime.enable', {}, sessionId);
    const errors = [];
    browser.addEventListener('message', e => { const m = JSON.parse(e.data); if (m.sessionId === sessionId && m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails.text); });
    const url=pathToFileURL(page);
    if(strictGrade||appearance)url.searchParams.set('piece',editPiece);
    if(sourcePrint)url.searchParams.set('t','1');
    if(!sourcePrint&&!strictGrade&&!appearance){
      await send('Page.addScriptToEvaluateOnNewDocument',{source:`
        new MutationObserver((records,observer)=>{
          if(document.documentElement?.dataset.ready==='1'){
            window.entryProgress=Number(document.getElementById('progress').value);
            window.entryCount=document.getElementById('status').value;
            observer.disconnect();
          }
        }).observe(document,{subtree:true,attributes:true,attributeFilter:['data-ready']});
      `},sessionId);
    }
    await send('Page.navigate', { url:url.href }, sessionId);
    let ready = '';
    for (let i = 0; i < 240 && !ready; i++) { await sleep(250); ready = await evaluate(sessionId, 'document.documentElement?.dataset.ready||""'); }
    const out = { viewport: [w, h], ready, errors };
    if(strictGrade||appearance||sourcePrint){
      assert.equal(ready,'1');
      if(sourcePrint)out.sourcePrint=await checkCollagePrint(sessionId,w,h);
      else if(appearance)out.appearance=await checkAppearance(sessionId,w,h);
      else out.grade=await checkStrictGrade(sessionId);
      assert.deepEqual(errors,[]);
      await send('Target.closeTarget',{targetId});
      results.push(out);
      continue;
    }
    if (ready !== '1') { results.push(out); continue; }
    out.paperTexture = await evaluate(sessionId, `(async()=>{
      const background = getComputedStyle(document.body).backgroundImage;
      if (!background.startsWith('url(')) return null;
      const image = new Image();
      image.src = background.slice(4, -1).replace(/^"|"$/g, '');
      await image.decode();
      return [image.naturalWidth, image.naturalHeight];
    })()`);
    assert.ok(out.paperTexture?.every(size => size > 0), 'page background paper must render');
    const doc = await evaluate(sessionId, '({sw:document.documentElement.scrollWidth,sh:document.documentElement.scrollHeight})');
    out.noScroll = doc.sw <= w && doc.sh <= h;
    out.layout = await evaluate(sessionId, 'window.SOURCE_RETURN_LAYOUT');
    if (shots) out.canvasOrigin = await evaluate(sessionId,
      '(()=>{const r=document.getElementById("scene").getBoundingClientRect();return [r.left,r.top]})()');
    const checkEntry = async () => {
      assert.equal(await evaluate(sessionId,'window.entryProgress'),0);
      assert.equal(await evaluate(sessionId,'window.entryCount'),'0/'+out.layout.pieces);
      for(let i=0;i<120 && await evaluate(sessionId,'SOURCE_RETURN_CHECK.progress()')<1;i++)await sleep(100);
      assert.deepEqual(await evaluate(sessionId,"[progress,Number(slider.value),document.getElementById('status').value,play.title]"),
        [1,1000,out.layout.pieces+'/'+out.layout.pieces,'归位']);
    };
    await checkEntry();
    const origin=await evaluate(sessionId,'performance.timeOrigin');
    await send('Page.reload',{},sessionId);
    for(let i=0;i<240;i++){
      await sleep(100);
      if(await evaluate(sessionId,`performance.timeOrigin!==${origin} && window.entryProgress===0`))break;
    }
    assert.notEqual(await evaluate(sessionId,'performance.timeOrigin'),origin);
    await checkEntry();
    // Each visit selects a new arrangement. Measure and probe the same visit.
    out.layout = await evaluate(sessionId, 'window.SOURCE_RETURN_LAYOUT');
    await shot(sessionId,`${w}x${h}-overview.png`);
    if(w>740&&out.layout.maxScroll>0){
      assert.ok(Math.abs(out.layout.photoScale-.9)<1e-6);
      const {art}=await evaluate(sessionId,'SOURCE_RETURN_CHECK.probeSmallest()');
      await mouse(sessionId,'mouseMoved',...art);
      out.hoverBeforeScroll=await evaluate(sessionId,`new Promise(resolve=>requestAnimationFrame(()=>{
        const {x,y,h}=L.panel;
        // The gutter between the artwork and source column is transparent except for the hover line.
        const gutter=ctx.getImageData(Math.floor((x-19)*DPR),0,Math.ceil(14*DPR),canvas.height).data;
        resolve({below:poses[hover]?.end.y>y+h,connected:gutter.some((value,i)=>i%4===3&&value>0)});
      }))`);
      const bottom=await scrollPhotos(sessionId,out.layout.maxScroll);
      assert.deepEqual(bottom.art,out.layout.art);
      out.scrolledTo=bottom.top;
      await shot(sessionId,`${w}x${h}-bottom.png`);
    }
    // Hit-test the assembled paper first, then the same paper on its source photo.
    let probe = await evaluate(sessionId, 'SOURCE_RETURN_CHECK.probeSmallest()');
    await mouse(sessionId, 'mouseMoved', ...probe.art); await sleep(400);
    out.hoverStart = await evaluate(sessionId, `({hover:SOURCE_RETURN_CHECK.hover(),expected:${probe.artTop>=0?probe.artTop:probe.index}})`);
    if(out.scrolledTo)assert.equal(await evaluate(sessionId,'sourcePanel.scrollTop'),out.scrolledTo,'hover must not scroll');
    await evaluate(sessionId, 'SOURCE_RETURN_CHECK.setProgress(0),true'); await sleep(150);
    const guide=await placeholderStroke(sessionId);
    assert.ok(guide?.dash.length>=2 && guide.dash.every(n=>n>0),'empty collage shows a dashed silhouette');
    const frameColor=await evaluate(sessionId,`(()=>{
      const sample=document.createElement('canvas').getContext('2d');
      sample.strokeStyle=getComputedStyle(document.querySelector('.paper-frame')).borderTopColor;
      return sample.strokeStyle;
    })()`);
    assert.equal(guide.color,frameColor,'the silhouette matches the paper frame');
    await shot(sessionId, `${w}x${h}-0.png`);
    if(out.scrolledTo){
      const middle=await evaluate(sessionId,'sourcePanel.getBoundingClientRect().top+sourcePanel.clientHeight/2');
      await scrollPhotos(sessionId,probe.end[1]-middle);
    }else if(w<=740){
      await evaluate(sessionId,`window.scrollBy(0,${probe.end[1]}-innerHeight*.6),true`);
      await sleep(150);
    }
    probe=await evaluate(sessionId,'SOURCE_RETURN_CHECK.probeSmallest()');
    const scrollBeforeDetail=await evaluate(sessionId,'sourcePanel.scrollTop');
    await mouse(sessionId, 'mouseMoved', ...probe.end); await sleep(150);
    out.hoverEnd = await evaluate(sessionId, `({hover:SOURCE_RETURN_CHECK.hover(),expected:${probe.index},loupe:getComputedStyle(document.getElementById('loupe')).display})`);
    await shot(sessionId, `${w}x${h}-hover-end.png`);
    await mouse(sessionId, 'mousePressed', ...probe.end); await mouse(sessionId, 'mouseReleased', ...probe.end); await sleep(200);
    out.detail = await evaluate(sessionId, `({open:!document.getElementById('detail').hidden,count:document.getElementById('detail-count').textContent})`);
    await evaluate(sessionId, `document.getElementById('next').click(),true`); await sleep(100);
    out.detailNext = await evaluate(sessionId, `document.getElementById('detail-count').textContent`);
    await evaluate(sessionId, `document.getElementById('close').click(),true`);
    await settleScene(sessionId);
    assert.equal(await evaluate(sessionId,'sourcePanel.scrollTop'),scrollBeforeDetail,'detail preserves scroll');
    // Establish the forward direction, then drag to the midpoint.
    await evaluate(sessionId, 'SOURCE_RETURN_CHECK.setProgress(0),true');
    await evaluate(sessionId, `(()=>{const s=document.getElementById('progress');s.value=500;s.dispatchEvent(new Event('input'));return true})()`); await sleep(120);
    out.slider = await evaluate(sessionId, `({progress:SOURCE_RETURN_CHECK.progress(),status:document.getElementById('status').textContent})`);
    assert.deepEqual(await placeholderStroke(sessionId),guide,'the silhouette stays fixed during assembly');
    await shot(sessionId, `${w}x${h}-50.png`);
    // The same button plays forward and backward. Sample each direction in motion.
    const progressNow = () => evaluate(sessionId, 'SOURCE_RETURN_CHECK.progress()');
    await evaluate(sessionId, `document.getElementById('play').click(),true`); await sleep(1200);
    const completeMid = await progressNow();
    for(let i=0;i<120 && await progressNow()<1;i++)await sleep(100);
    out.complete = await evaluate(sessionId, `({progress:SOURCE_RETURN_CHECK.progress(),status:document.getElementById('status').textContent})`);
    out.complete.mid = completeMid;
    assert.equal(await placeholderStroke(sessionId),null,'the completed collage has no guide');
    await shot(sessionId, `${w}x${h}-100.png`);
    await evaluate(sessionId, `document.getElementById('play').click(),true`); await sleep(800);
    const resetMid = await progressNow();
    for(let i=0;i<120 && await progressNow()>0;i++)await sleep(100);
    out.reset = { mid: resetMid, progress: await progressNow() };
    assert.deepEqual(await placeholderStroke(sessionId),guide,'reverse playback restores the silhouette');
    assert.equal(await evaluate(sessionId,'sourcePanel.scrollTop'),scrollBeforeDetail,'slider and playback preserve scroll');
    if (editPiece) out.editor = await checkEditor(sessionId, w, h);
    await send('Target.closeTarget', { targetId });
    results.push(out);
  }
} finally {
  browser.close(); chrome.kill(); await sleep(300); rmSync(profile, { recursive: true, force: true });
}
for (const r of results) console.log(JSON.stringify(r));
