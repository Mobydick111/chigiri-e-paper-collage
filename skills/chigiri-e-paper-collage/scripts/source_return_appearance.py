"""Compile original paper and ink masks for interactive appearance edits."""
from base64 import b64encode
from io import BytesIO
from zlib import compress

import cv2
import numpy as np
from PIL import Image

from paper_edges import calibrated_fields, context_fields, render_masks
from programmatic_render import apply_grade, edge_masks, paper_core


def _sampled_edges(cut, layer, canvas, preset, record):
    x, y = layer['destination_xy']
    h, w = cut.shape
    span = record['subject_span_px']
    seed = layer['edge_seed']
    config = record['effective_edge']
    context = context_fields(record['edge_options'], canvas, (x, y, x + w, y + h), span)
    hand_tear = config['algorithm'] == 'torn-fiber-v6'
    if hand_tear:
        context['exposure_scale'] = 1.
    cut = cut > 0
    editable, width, retreat = calibrated_fields(cut, seed, span, config, context)
    base = np.uint8(cut) * 255

    def masks(roughness, white):
        paper, ink, _ = render_masks(
            cut, base, base, editable, width * white, retreat, seed,
            preset['supersample'], max(span / 1000, .2), hand_tear=hand_tear,
            edge_noise_scale=roughness, expose_core=white > 0, report_execution=False,
        )
        return paper, ink

    return masks


def _older_edges(cut, layer, canvas, preset, record, lower_alpha):
    """Drive the older renderer's noise amplitudes and ink recession."""
    config = record['effective_edge']
    scale = record['spatial_scale']
    context = None
    if config.get('algorithm') == 'coupled-tear-v4':
        from coupled_edges import region_fields
        x, y = layer['destination_xy']
        h, w = cut.shape
        context = region_fields(record.get('edge_options'), canvas, (x, y, x + w, y + h), scale)
        context['lower_alpha'] = lower_alpha[y:y+h, x:x+w]

    def masks(roughness, white):
        edge = dict(config)
        if context is not None:
            edge['tooth_depth_px'] *= roughness
            for key in ('quiet_core_px', 'quiet_core_variation_px', 'core_per_retreat'):
                edge[key] *= white
        else:
            edge['noise_gain'] = [gain * roughness for gain in edge['noise_gain']]
            for key in ('width_base_px', 'width_variation_px'):
                edge[key] *= white
        paper, ink = edge_masks(cut, layer['edge_seed'], layer['family'],
                                dict(preset, edge=edge), scale, context=context)
        return np.asarray(paper), np.asarray(ink)

    return masks


def _edge_samples(cut, paper, ink, layer, canvas, preset, lower_alpha):
    record = layer['edge_render']
    if record['algorithm'] in {'sampled-dual-boundary-v5', 'torn-fiber-v6'}:
        masks = _sampled_edges(cut, layer, canvas, preset, record)
    else:
        masks = _older_edges(cut, layer, canvas, preset, record, lower_alpha)
    default = [record.get('edge_noise_scale', 1.), record.get('exposure_scale', 1.)]
    roughness, white = [sorted({0., .25, .5, .75, 1., value}) for value in default]
    paper_samples, ink_samples = [], []
    ink = np.minimum(paper, ink)
    for rough in roughness:
        row = [masks(rough, width) if [rough, width] != default else (paper, ink) for width in white]
        # Outer paper is independent of ink recession. Use the exact original
        # outer mask at its recorded roughness, including topology corrections.
        outer = paper if rough == default[0] else row[0][0]
        paper_samples.append(outer)
        ink_samples.extend(outer if width == 0 else np.minimum(outer, inner)
                           for width, (_, inner) in zip(white, row))

    paper_samples = np.stack(paper_samples).reshape(len(roughness), -1)
    ink_samples = np.stack(ink_samples).reshape(len(roughness) * len(white), -1)
    change = ((paper_samples != paper.ravel()).any(axis=0)
              | (ink_samples != ink.ravel()).any(axis=0))
    indexes = np.flatnonzero(change).astype('<u4')
    # Full original masks, then sparse indexes and row-major variant values.
    payload = b''.join(array.tobytes() for array in (
        paper, ink, indexes, paper_samples[:, change], ink_samples[:, change],
    ))
    return dict(roughness=roughness, white=white, default=default, count=len(indexes)), payload


def grade_reference(profile, raw_rgb, ink):
    """Summarize the actual Lab transfer at the piece's original source colour."""
    source = profile.get('source_lab_median')
    gain = profile.get('luminance_gain')
    curve = np.asarray(profile['luminance_lut'], dtype=float)
    if source is None or gain is None:
        pixels = cv2.cvtColor(np.asarray(raw_rgb), cv2.COLOR_RGB2LAB)[np.asarray(ink) > 0]
        if not len(pixels):
            pixels = np.asarray([[128, 128, 128]])
        if source is None:
            source = np.median(pixels, axis=0)
        if gain is None:
            # A quantile curve has no single slope. Use its gain across the
            # source's central tonal range, or the local slope on flat ink.
            low, high = np.percentile(pixels[:, 0], [10, 90])
            if high - low < 1:
                low = np.clip(round(source[0]) - 1, 0, 253)
                high = low + 2
            start, end = np.interp([low, high], np.arange(256), curve)
            gain = (end - start) / (high - low)
    source = np.asarray(source, dtype=float)
    chroma = ((source[1:] - profile['source_chroma_mean']) * profile['chroma_scale']
              + profile['target_chroma_mean'])
    target = np.clip([np.interp(source[0], np.arange(256), curve), *chroma], 0, 255)
    def lab(point):
        return [round(float(point[0]) / 2.55, 3),
                round(float(point[1]) - 128, 3), round(float(point[2]) - 128, 3)]
    return dict(source=lab(source), target=lab(target), gain=round(float(gain), 5))


def encode_appearance(cut, raw, profile, layer, canvas, preset, support, lower_alpha):
    """Keep pixel-readable assets available to pages opened directly from disk."""
    with Image.open(layer['paper_mask']) as image:
        paper = np.array(image.convert('L'))
    ink = np.asarray(raw.getchannel('A'))
    data, edges = _edge_samples(cut, paper, ink, layer, canvas, preset, lower_alpha)
    raw_rgb = raw.convert('RGB')
    data['gradeReference'] = grade_reference(profile, raw_rgb, ink)
    stock, _ = paper_core(raw_rgb.size, layer['paper_seed'], support, preset)
    textures = Image.new('RGB', (raw.width, raw.height * 3))
    for row, texture in enumerate((raw_rgb, apply_grade(raw_rgb, profile), stock)):
        textures.paste(texture, (0, row * raw.height))
    with BytesIO() as buffer:
        textures.save(buffer, 'PNG')
        texture = b64encode(buffer.getvalue()).decode('ascii')
    encoded_edges = b64encode(compress(edges)).decode('ascii')
    x, y = layer['destination_xy']
    lower = lower_alpha[y:y+raw.height, x:x+raw.width]
    alpha = paper.astype(np.float32) / 255
    lower[:] = alpha + lower * (1 - alpha)
    return dict(data, texture='data:image/png;base64,' + texture, edges=encoded_edges)
