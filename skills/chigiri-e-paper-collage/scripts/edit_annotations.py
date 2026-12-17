"""Draw revision circles on a copy of the artwork; never clip model output."""
from pathlib import Path
import math

from PIL import Image, ImageDraw

from assembly_core import asset
from artistic_reference import checked
from source_workflow import read_json as read, write_json as write


def load(path, canvas):
    data = read(path)
    regions = data.get('regions')
    if not isinstance(regions, list) or not regions:
        raise ValueError('edit annotations need nonempty regions with an instruction and bbox or points')
    if data.get('canvas', canvas) != list(canvas):
        raise ValueError('edit annotation canvas differs from the artwork')
    result = []
    for index, row in enumerate(regions, 1):
        instruction = row.get('instruction')
        if not isinstance(instruction, str) or not instruction.strip():
            raise ValueError('each circled region needs a concrete instruction')
        if 'bbox' in row:
            bounds = row['bbox']
            if (not isinstance(bounds, list) or len(bounds) != 4
                    or any(type(v) not in (int, float) or not math.isfinite(v) for v in bounds)
                    or not (0 <= bounds[0] < bounds[2] <= canvas[0]
                            and 0 <= bounds[1] < bounds[3] <= canvas[1])):
                raise ValueError('annotation bbox must lie inside the artwork in pixel coordinates')
            shape = dict(bbox=bounds)
        else:
            points = row.get('points')
            if (not isinstance(points, list) or len(points) < 3
                    or any(not isinstance(p, list) or len(p) != 2
                           or any(type(v) not in (int, float) or not math.isfinite(v) for v in p)
                           or not (0 <= p[0] < canvas[0] and 0 <= p[1] < canvas[1]) for p in points)):
                raise ValueError('annotation points need at least three positions inside the artwork')
            shape = dict(points=points)
        result.append(dict(id=str(index), instruction=instruction.strip(), **shape))
    return dict(canvas=list(canvas), regions=result)


def draw(original, annotations):
    image = original.convert('RGB').copy()
    if list(image.size) != annotations['canvas']:
        raise ValueError('edit annotation canvas differs from the artwork')
    ink = ImageDraw.Draw(image)
    width = max(2, round(min(image.size) / 256))
    for row in annotations['regions']:
        if 'bbox' in row:
            ink.ellipse(row['bbox'], outline='#ff00ff', width=width)
            x, y = row['bbox'][:2]
        else:
            points = [tuple(p) for p in row['points']]
            ink.line(points + points[:1], fill='#ff00ff', width=width, joint='curve')
            x, y = points[0]
        ink.text((max(0, x), max(0, y)), row['id'], fill='#ff00ff', stroke_width=1)
    return image


def freeze(path, original, canvas, folder):
    annotations = load(path, canvas)
    folder = Path(folder)
    write(folder/'edit-annotations.json', annotations)
    with Image.open(original) as image:
        draw(image, annotations).save(folder/'annotated-artwork.png')
    return dict(edit_annotations=asset(folder/'edit-annotations.json'),
                annotated_image=asset(folder/'annotated-artwork.png'))


def validate(continuation):
    """Bind visible marks to the clean original and replay their exact pixels."""
    annotations_path = checked(continuation['edit_annotations'])
    with Image.open(checked(continuation['image'])) as original:
        annotations = load(annotations_path, list(original.size))
        expected = draw(original, annotations)
    with Image.open(checked(continuation['annotated_image'])) as actual:
        if actual.mode != 'RGB' or actual.size != expected.size or actual.tobytes() != expected.tobytes():
            raise ValueError('annotated artwork differs from the frozen circles and original')
    return annotations
