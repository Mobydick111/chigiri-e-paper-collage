"""Make the heading from the selected font's contours and this case's photos."""
from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import re
from functools import lru_cache
from pathlib import Path
from xml.etree import ElementTree as ET

import cv2
import numpy as np
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw, ImageFont, ImageOps

from paper_edges import calibrated_fields, render_masks
from programmatic_render import load_preset

ASSETS = Path(__file__).resolve().parents[1] / 'assets/source-return'
HEIGHT = 192
CHILD_FUN_SANS = ASSETS / 'fonts/ChildFunSans.ttf'
TAPE_FLOW = ASSETS / 'fonts/TapeFlow.ttf'
ENGLISH_RUN = re.compile(r"[A-Za-z]+(?:[ ’'-]+[A-Za-z]+)*")
SVG = 'http://www.w3.org/2000/svg'


def title_font():
    explicit = os.getenv('NEWSPAPER_TITLE_FONT')
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise ValueError(f'NEWSPAPER_TITLE_FONT file does not exist: {path}')
        return path
    return CHILD_FUN_SANS


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def photo_swatches(paths):
    """Keep actual crops. Rank for stable colour fields with visible native texture."""
    palette, inks = [], []
    for i, path in enumerate(paths):
        with Image.open(path) as source:
            photo = source.convert('RGB')
            photo.thumbnail((680, 680), Image.Resampling.LANCZOS)
        w, h = photo.size
        side = max(1, round(min(w, h) * .23))
        options = []
        for y in np.linspace(0, h-side, 6).astype(int):
            for x in np.linspace(0, w-side, 6).astype(int):
                box = (int(x), int(y), int(x+side), int(y+side))
                crop = photo.crop(box)
                pixels = np.asarray(crop.resize((14, 14)), dtype=float)
                color = np.median(pixels, axis=(0, 1))
                variation = np.mean(np.abs(pixels - color))
                quality = np.ptp(color)*.45 - abs(variation-19)*.7 - abs(color.mean()-116)*.18
                options.append((quality, color, crop, i, tuple(round(v/d, 5) for v,d in zip(box,(w,h,w,h)))))
        chosen = [max(options, key=lambda c: c[0])]
        for _ in range(2):
            chosen.append(max(options, key=lambda c: c[0]*.35 + min(np.linalg.norm(c[1]-p[1]) for p in chosen)))
        palette.extend(chosen)
        inks.append(chosen[0][1])
    return palette, inks


def stroke_regions(mask, guides):
    """Partition connected ink using authored stroke envelopes or native stroke axes."""
    h, w = mask.shape
    ids = np.zeros(mask.shape, np.int32)
    count = 0
    if guides:
        for points in guides:
            poly = np.rint(np.array(points)*[w/100, h/100]).astype(np.int32)
            cover = cv2.fillPoly(np.zeros_like(mask), [poly], 1)
            inside = (mask > 0) & (cover > 0)
            if inside.any():
                count += 1
                ids[inside] = count
    else:
        # Long thick runs provide the stroke axes. Intersections are assigned
        # first; progressively shorter runs pick up hooks and dots.
        remaining = mask.copy()
        for length in (46, 28, 15):
            for deg in (0, 90, 45, 135, 20, 70, 110, 160):
                angle = np.deg2rad(deg)
                delta = np.rint(np.array([np.cos(angle), np.sin(angle)])*(length//2)).astype(int)
                center = np.abs(delta) + 2
                kernel = np.zeros(tuple((center*2+1)[::-1]), np.uint8)
                cv2.line(kernel, tuple(center-delta), tuple(center+delta), 1, 3)
                runs = cv2.morphologyEx(remaining, cv2.MORPH_OPEN, kernel)
                n, labels, stats, _ = cv2.connectedComponentsWithStats(runs)
                for label in range(1, n):
                    if stats[label, cv2.CC_STAT_AREA] < length*3:
                        continue
                    inside = (labels == label) & (remaining > 0)
                    if inside.any():
                        count += 1
                        ids[inside] = count
                        remaining[inside] = 0
    n, components = cv2.connectedComponents(mask)
    for label in range(1, n):
        part = components == label
        if not (ids[part] > 0).any():
            count += 1
            ids[part] = count
        elif (ids[part] == 0).any():
            seeds = (ids > 0) & part
            _, nearest = cv2.distanceTransformWithLabels(np.uint8(~seeds), cv2.DIST_L2, 5,
                                                          labelType=cv2.DIST_LABEL_PIXEL)
            lookup = np.zeros(nearest.max()+1, np.int32)
            lookup[nearest[seeds]] = ids[seeds]
            ids[part] = lookup[nearest[part]]
    return ids


@lru_cache(maxsize=1)
def title_edge_profile():
    return load_preset()['edge']


def torn_title_cut(rgb, silhouette, seed):
    """Expose the core of a single printed stroke, calibrated for a 44 px heading."""
    # A clear margin lets the contour engine see the outside of every cut,
    # including straight edges on the boundary of its tight texture crop.
    cut = np.pad(silhouette.astype(bool), 3)
    base = cut.astype(np.uint8) * 255
    span = HEIGHT * 3.5
    editable, exposure, retreat = calibrated_fields(
        cut, seed, span, title_edge_profile(), {'exposure_scale': .42}, report_execution=False)
    paper, ink, _ = render_masks(
        cut, base, base, editable, exposure, retreat * .24, seed,
        supersample=3, detail_scale=.8, edge_noise_scale=.25,
        hand_tear=True, report_execution=False)
    paper = paper[3:-3, 3:-3]
    ink = ink[3:-3, 3:-3]
    # Keep very thin stems dark, even at a sharp turn or in a tiny dot.
    depth = cv2.distanceTransform(cut.astype(np.uint8), cv2.DIST_L2, 5)
    local_radius = cv2.dilate(depth, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9)))[3:-3, 3:-3]
    exposure_limit = np.clip((local_radius - 1) / 4, 0, 1)
    exposed = (1 - ink / np.maximum(paper, 1)) * exposure_limit
    grain = np.random.default_rng(seed).normal(0, 7, paper.shape)
    pulp = np.clip(np.array([236, 228, 208]) + grain[:, :, None], 0, 255)
    face = Image.fromarray(np.uint8(rgb + exposed[:, :, None] * (pulp - rgb)))
    face.putalpha(Image.fromarray(paper))
    return face


def cut_glyph(root, shape, mask, guides, palette, title_usage, rng, spread):
    defs = ET.SubElement(root, 'defs')
    outline = ET.SubElement(defs, 'mask', id='glyph', maskUnits='userSpaceOnUse',
                            x='0', y='0', width=str(mask.shape[1]), height=str(mask.shape[0]))
    ET.SubElement(outline, 'path', d=shape, fill='white', stroke='white',
                  attrib={'stroke-width':str(2*spread), 'stroke-linejoin':'round'})
    group = ET.SubElement(root, 'g', mask='url(#glyph)')
    regions = stroke_regions(mask, guides)
    used = np.zeros(len(palette), dtype=int)
    previous = None
    for stroke in np.unique(regions[regions > 0]):
        yy, xx = np.where(regions == stroke)
        x, y = int(xx.min()), int(yy.min())
        w, h = int(xx.max())-x+1, int(yy.max())-y+1
        # Recurring dark anchors carry the silhouette; other cuts vary the hue.
        def score(i):
            quality, color, *_ = palette[i]
            separation = np.linalg.norm(color-previous) if previous is not None else 0
            return quality*.25 + separation*.5 - used[i]*55 - title_usage[i]*8 - color.mean()*(.8 if stroke%3==1 else .12) + jitter[i]
        jitter = rng.uniform(0, 15, len(palette))
        pick = max(range(len(palette)), key=score)
        _, previous, photo, source, box = palette[pick]
        used[pick] += 1
        title_usage[pick] += 1
        # Fit a real rectangular crop to the stroke without distorting its marks.
        crop_scale = min(photo.width / w, photo.height / h)
        fx = w * crop_scale / photo.width
        fy = h * crop_scale / photo.height
        left, top, right, bottom = box
        dx, dy = (right-left) * (1-fx)/2, (bottom-top) * (1-fy)/2
        box = tuple(round(v, 6) for v in (left+dx, top+dy, right-dx, bottom-dy))
        tile = ImageOps.fit(photo, (w, h), method=Image.Resampling.LANCZOS)
        rgb = np.asarray(tile, dtype=float)
        lum = rgb @ [0.2126, 0.7152, 0.0722]
        ceiling = 105 if stroke%3==1 else 144
        # Shade the whole patch together so bright wood, sky and paper
        # retain their photographic grain instead of flattening to one value.
        rgb *= min(1, ceiling / max(1, np.percentile(lum, 90)))
        silhouette = regions[y:y+h, x:x+w] == stroke
        seed = int.from_bytes(hashlib.sha256(f'{shape}:{stroke}'.encode()).digest()[:4], 'big')
        tile = torn_title_cut(rgb, silhouette, seed)
        buf = io.BytesIO()
        tile.save(buf, 'PNG')
        ET.SubElement(group, 'image', {'x':str(x), 'y':str(y), 'width':str(w),'height':str(h),
                      'data-stroke':str(stroke),'data-source':str(source+1),'data-crop':','.join(map(str,box)),
                      'href':'data:image/png;base64,'+base64.b64encode(buf.getvalue()).decode('ascii')})


def tape_title_run(text, path, palette, title_usage, rng):
    # Shape the whole phrase so the tape flourishes retain their spacing and overhangs.
    face = ImageFont.truetype(str(TAPE_FLOW), HEIGHT)
    left, top, right, bottom = face.getbbox(text, anchor='ls')
    width = right-left+4
    height = max(HEIGHT, bottom-top+4)
    baseline = min(height-bottom-2, max(2-top, round(height*.85)))
    ink = Image.new('L', (width, height))
    ImageDraw.Draw(ink).text((2-left, baseline), text, font=face, anchor='ls', fill=255)
    with TTFont(TAPE_FLOW) as font:
        glyphs = font.getGlyphSet()
        cmap = font.getBestCmap()
        pen = SVGPathPen(glyphs)
        scale = HEIGHT/font['head'].unitsPerEm
        for i, char in enumerate(text):
            x = 2-left + face.getlength(text[:i+1])-face.getlength(char)
            glyphs[cmap[ord(char)]].draw(TransformPen(pen, (scale, 0, 0, -scale, x, baseline)))
    root = ET.Element('svg', xmlns=SVG, width=str(width), height=str(height), viewBox=f'0 0 {width} {height}')
    ET.SubElement(root, 'title').text = text
    group = ET.SubElement(root, 'g', {'data-font-sha256':digest(TAPE_FLOW)})
    cut_glyph(group, pen.getCommands(), np.uint8(np.asarray(ink)>=96), None, palette, title_usage, rng, 0)
    ET.ElementTree(root).write(path, encoding='utf-8')
    return dict(text=text, lang='en', width=width, height=height, image='images/'+path.name)


def build_title(title, folder, palette, guide_file=None):
    path = title_font()
    font_hash = digest(path)
    # Extend each edge by about 0.7 CSS px at the 44 px heading size.
    spread = 3 if path.resolve() == CHILD_FUN_SANS.resolve() else 0
    plans = json.loads((ASSETS/'stroke-guides.json').read_text())
    guides = plans.get(font_hash, {})
    if guide_file is not None and guide_file.is_file():
        override = json.loads(guide_file.read_text(encoding='utf-8'))
        if override.get('font_sha256') != font_hash:
            raise ValueError(f'{guide_file}: stroke guides require the matching title font')
        for char, polygons in override['glyphs'].items():
            if len(char) != 1 or not isinstance(polygons, list) or not polygons:
                raise ValueError(f'{guide_file}: expected stroke polygons for one character')
            for polygon in polygons:
                points = np.asarray(polygon, dtype=float)
                if (points.ndim != 2 or points.shape[1] != 2 or len(points) < 3
                        or not np.isfinite(points).all() or np.abs(points).max() > 200):
                    raise ValueError(f'{guide_file}: invalid stroke polygon for {char}')
            guides[char] = polygons
    result = []
    with TTFont(path, fontNumber=0) as font:
        cmap = font.getBestCmap()
        glyphs = font.getGlyphSet()
        units = font['head'].unitsPerEm
        raster = ImageFont.truetype(str(path), HEIGHT, index=0)
        rng = np.random.default_rng(int(hashlib.sha256(title.encode()).hexdigest()[:16],16))
        title_usage = np.zeros(len(palette), dtype=int)
        use_tape = not os.getenv('NEWSPAPER_TITLE_FONT')
        parts = re.findall(ENGLISH_RUN.pattern + '|.', title) if use_tape else list(title)
        for i, ch in enumerate(parts):
            if use_tape and ENGLISH_RUN.fullmatch(ch):
                result.append(tape_title_run(ch, folder/f'title-{i+1:02}.svg', palette, title_usage, rng))
                continue
            if ch.isspace():
                result.append(dict(text=ch, width=48, height=HEIGHT))
                continue
            name = cmap.get(ord(ch))
            if not name:
                raise ValueError(f'Title character {ch!r} absent in {path.name}; select a covering font file with NEWSPAPER_TITLE_FONT')
            glyph = glyphs[name]
            bounds = BoundsPen(glyphs)
            glyph.draw(bounds)
            if not bounds.bounds:
                raise ValueError(f'Empty title glyph for {ch!r} in {path.name}')
            x0,y0,x1,y1 = bounds.bounds
            scale = min((HEIGHT-4)/units,(HEIGHT-4-2*spread)/(y1-y0))
            w = max(1,round((x1-x0)*scale));h = max(1,round((y1-y0)*scale))
            pen = SVGPathPen(glyphs)
            glyph.draw(TransformPen(pen,(w/(x1-x0),0,0,-h/(y1-y0),spread-x0*w/(x1-x0),spread+y1*h/(y1-y0))))
            bitmap = raster.getmask(ch,mode='L')
            ink = Image.frombytes('L',bitmap.size,bytes(bitmap))
            ink = ink.crop(ink.getbbox()).resize((w,h),Image.Resampling.LANCZOS)
            mask = np.uint8(np.asarray(ink)>=96)
            if spread:
                diameter = 2*spread+1
                kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (diameter, diameter))
                mask = cv2.dilate(np.pad(mask, spread), kernel)
                h, w = mask.shape
            root = ET.Element('svg',xmlns=SVG,width=str(w),height=str(HEIGHT),viewBox=f'0 0 {w} {HEIGHT}')
            ET.SubElement(root,'title').text=ch
            # Keep punctuation and the smaller components on the font's baseline.
            top = int(np.clip(HEIGHT*.85-y1*scale-spread,0,HEIGHT-h))
            group = ET.SubElement(root,'g',transform=f'translate(0 {top})',attrib={'data-glyph':name, 'data-font-sha256':font_hash})
            cut_glyph(group,pen.getCommands(),mask,guides.get(ch),palette,title_usage,rng,spread)
            filename=f'title-{i+1:02}.svg'
            ET.ElementTree(root).write(folder/filename,encoding='utf-8')
            result.append(dict(text=ch,width=w,height=HEIGHT,image='images/'+filename))
    return result


def make_tapes(folder, inks):
    with Image.open(ASSETS/'tape-edges.png') as edges, Image.open(ASSETS/'images/action-paper.png') as stock:
        h = edges.height
        w = edges.width // 6
        digit_face = ASSETS/'fonts/ZCOOLKuaiLe-Regular.ttf'
        stock = stock.convert('RGB')
        for index, color in enumerate(inks):
            text = f'{index+1:02}'
            font = ImageFont.truetype(str(digit_face), min(83, 230//len(text)))
            x = index*83 % max(1,stock.width-w)
            y = index*71 % max(1,stock.height-h)
            label = stock.crop((x,y,x+w,y+h)).convert('RGBA')
            # Darken bright photo inks until the small number reads on warm paper.
            ink = color.copy()
            while np.power((ink/255+.055)/1.055,2.4) @ [0.2126,0.7152,0.0722] > .16:
                ink *= .96
            pen = ImageDraw.Draw(label)
            left,top,right,bottom = pen.textbbox((0,0),text,font=font,stroke_width=1)
            pen.text(((w-left-right)/2,(h-top-bottom)/2),text,fill=tuple(ink.astype(int)),font=font,stroke_width=1)
            col = index % 6
            label.putalpha(edges.crop((col*w,0,(col+1)*w,h)))
            label.save(folder/f'tape-{index+1:02}.png')
