"""Share an inspected collage without equating availability with qualification."""
import html
import json
import shutil
from pathlib import Path

import numpy as np
from PIL import Image
from assembly_core import asset, _compose
from source_workflow import read_json as read, write_json as write


KINDS = ('real_material_assembly', 'model_artwork', 'diagnostic_recomposition')


def share_result(image, assessment, output_dir):
    """Copy actual pixels and bind a truthful stage/issue label, never a PASS.

    This export is separate from delivery-manifest.json and best_valid_version.
    Historical run state and strict checks are preserved unchanged.
    """
    image, assessment = Path(image).resolve(), Path(assessment).resolve()
    out = Path(output_dir).resolve()
    review = read(assessment)
    if review.get('artifact_kind') not in KINDS:
        raise ValueError('label the actual artifact kind')
    if review.get('image_sha256') != asset(image)['sha256']:
        raise ValueError('result assessment is stale')
    if review.get('inspected') is not True or review.get('related_to_request') is not True:
        raise ValueError('inspect the actual image and confirm its relation to the request')
    if not review.get('observation') or not isinstance(review.get('issues'), list):
        raise ValueError('describe the actual result and disclose its issues')
    if out.exists() and any(out.iterdir()):
        raise ValueError('use a fresh result export folder')
    with Image.open(image) as im:
        im.load()
        if im.width < 1 or im.height < 1:
            raise ValueError('no decodable image')
        canvas = list(im.size)
    # Existing machine evidence is reported, never converted into approval.
    checks = {}
    for name in ('status.json', 'coverage.json', 'validation.json'):
        path = image.parent / name
        if path.is_file():
            checks[name] = {'record': asset(path), 'result': read(path)}
    layers = image.parent / 'layers.json'
    if layers.is_file():
        try:
            with Image.open(image) as im:
                equal = np.array_equal(np.asarray(im.convert('RGB')), np.asarray(_compose(read(layers))[0]))
            checks['current_exact_recomposition'] = {'status': 'PASS' if equal else 'FAIL'}
        except Exception as exc:
            checks['current_exact_recomposition'] = {'status': 'ERROR', 'error': str(exc)}
    out.mkdir(parents=True, exist_ok=True)
    result = out / ('result' + image.suffix.lower())
    shutil.copyfile(image, result)
    shutil.copyfile(assessment, out / 'assessment.json')
    manifest = {'status': 'RESULT_SHARED', 'qualification_status': 'NOT_CERTIFIED_BY_THIS_EXPORT',
                'artifact_kind': review['artifact_kind'], 'image': asset(result),
                'original_image': asset(image), 'assessment': asset(out / 'assessment.json'),
                'canvas': canvas, 'observation': review['observation'], 'issues': review['issues'],
                'recorded_checks': checks,
                'note': 'Result availability is separate from quality and integrity acceptance.'}
    write(out / 'result-manifest.json', manifest)
    labels = {'real_material_assembly': '真实素材拼装结果', 'model_artwork': '模型原画 · 未完成真实素材拼装',
              'diagnostic_recomposition': '由保存纸片重组的结果 · 原核验未通过'}
    issues = ''.join('<li>' + html.escape(str(x)) + '</li>' for x in review['issues'])
    page = ('<!doctype html><meta charset="utf-8"><title>拼贴结果</title>'
            '<style>body{max-width:1100px;margin:30px auto;padding:20px;font:17px/1.7 system-ui;background:#f5f1e8}img{max-width:100%}</style>'
            '<h1>' + labels[review['artifact_kind']] + '</h1><p>' + html.escape(review['observation']) + '</p>'
            '<a href="' + result.name + '"><img src="' + result.name + '"></a><ul>' + issues + '</ul>'
            '<p><a href="result-manifest.json">检查与结果记录</a></p>')
    (out / 'index.html').write_text(page)
    return {'status': 'RESULT_SHARED', 'image': str(result), 'viewer': str(out / 'index.html'),
            'report': str(out / 'result-manifest.json')}
