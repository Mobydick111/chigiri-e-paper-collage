"""A signed export keeps the delivered collage, its review, and its sources intact."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
from assembly_core import _compose, asset
from programmatic_render import load_preset
from learning_workflow import initialize_run, save_report
from source_workflow import read_json as read, sha256, write_json as write
from stamp_delivery import apply_stamp
from stamp_generation import prepare_stamp


class StampDeliveryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        version = self.root / 'versions' / 'v01'
        version.mkdir(parents=True)
        size = (160, 100)
        support = self.root / 'support.png'
        paper = self.root / 'versions/v01/pieces/piece.png'
        paper.parent.mkdir()
        preset = load_preset()
        write(version / 'render-preset.json', preset)
        grade = dict(luminance_lut=list(range(256)), chroma_scale=[1, 1],
                     source_chroma_mean=[128, 128], target_chroma_mean=[128, 128])
        write(version / 'color-grading.json', {'candidate-1': grade})
        cut = self.root / 'cut.png'
        shadow = self.root / 'shadow.png'
        Image.new('RGB', size, (219, 212, 195)).save(support)
        Image.new('RGBA', (8, 6), (20, 92, 74, 255)).save(paper)
        Image.new('L', (8, 6), 255).save(cut)
        Image.new('RGBA', (8, 6)).save(shadow)
        src = dict(path=str(paper), original_path=str(paper), original_sha256=sha256(paper),
                   source_id='sheet', source_bbox=[0, 0, 1, 1])
        layer = dict(id='1', z=1, destination_xy=[11, 8], size=[8, 6], piece=str(paper),
                     ungraded_piece=str(paper), cut_mask=str(cut), source=src,
                     paper_mask=str(cut), paper_seed=21, edge_seed=34,
                     edge_render=dict(algorithm=preset['edge']['algorithm'], effective_edge=preset['edge'],
                                      edge_options={}, subject_span_px=8),
                     source_from_local_affine=[1, 0, 0, 0, 1, 0],
                     shadow=dict(file=str(shadow), destination_xy=[12, 9]))
        self.base = version / 'final-collage.png'
        layers = version / 'layers.json'
        assembly = dict(canvas=list(size), support=asset(support), layers=[layer], stamp=None)
        _compose(assembly)[0].save(self.base)
        write(layers, assembly)
        write(version / 'status.json', dict(status='PASS'))
        integrity = version / 'validation.json'
        review = version / 'final-review.json'
        selection = self.root / 'version-selection.json'
        write(integrity, dict(coverage=dict(status='PASS'), exact_layer_recomposition=True, source_issues=[]))
        write(review, dict(decision='ACCEPT', image_sha256=sha256(self.base), layers_sha256=sha256(layers)))
        write(selection, dict(selected=str(version), versions=[
            dict(version=str(version), status='PASS', review=asset(review))]))
        self.original_viewer = self.root / 'index.html'
        self.original_viewer.write_text('original production record')
        self.manifest = self.root / 'delivery-manifest.json'
        qualified = dict(status='PASS', rules_version=16, workflow='joint-outline-programmatic')
        write(self.manifest, dict(**qualified, final_image=asset(self.base), layers=asset(layers),
                                  integrity=asset(integrity), visual_review=asset(review),
                                  selection=asset(selection), viewer=str(self.original_viewer)))
        write(self.root / 'run.json', dict(**qualified, run_id='fixture',
                                           backend='chatgpt-imagegen', best_valid_version=str(version)))
        self.story = self.root / 'story-text.json'
        write(self.story, dict(title='纸片', lede='一片纸的来处。', start='拼贴', middle='归位', end='原纸'))
        initialize_run(self.root)
        draft = self.root / 'learning' / 'draft.md'
        draft.write_text('Fixture collage delivered.')
        save_report(self.root, draft, 'completed')
        self.request = Path(prepare_stamp(self.root, '林', '2026.11.23', 'chatgpt-imagegen')['request'])
        self.raw = self.root / 'model-response.png'
        date = '2026.11.23'
        font = ImageFont.load_default()
        left, top, right, bottom = font.getbbox(date)
        height = bottom - top
        date_x = 4 + height + height // 3
        ink = Image.new('RGBA', (date_x + right - left + 4, height + 8))
        draw = ImageDraw.Draw(ink)
        draw.rectangle((4, 4, 3 + height, 3 + height), fill=(173, 40, 31, 255))
        draw.text((date_x - left, 4 - top), date, font=font, fill=(43, 43, 43, 255))
        ink.save(self.raw)

    def stamp(self, xy=(37, 33), width=80):
        return apply_stamp(self.root, self.request, self.raw, xy, width)

    def test_fixed_overlay_recomposes_and_is_not_source_paper(self):
        before = {p: sha256(p) for p in (self.base, self.manifest, self.root / 'run.json',
                                          self.base.parent / 'layers.json', self.root / 'learning' / 'report.md')}
        command = Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts' / 'orchestrate_generation.py'
        proc = subprocess.run([sys.executable, str(command), 'apply-stamp', '--output', 'full',
                               '--run', str(self.root), '--request', str(self.request),
                               '--image', str(self.raw), '--xy', '37', '33', '--width', '80'],
                              capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        result = json.loads(proc.stdout)
        self.assertEqual(result['source_return'], 'signed')
        version = Path(result['version'])
        record = read(result['report'])
        assembly = read(version / 'layers.json')
        self.assertEqual(assembly['layers'], read(self.base.parent / 'layers.json')['layers'])
        self.assertEqual(assembly['stamp']['destination_xy'], [37, 33])
        self.assertEqual(assembly['stamp']['sha256'], sha256(assembly['stamp']['path']))
        self.assertEqual(record['base_image'], asset(self.base))
        with Image.open(result['image']) as signed, Image.open(self.base) as original, Image.open(
                assembly['stamp']['path']) as stamp:
            pixels = np.asarray(stamp)
            strong = pixels[:, :, 3] > 128
            seal_y, seal_x = np.where(strong & (pixels[:, :, 0] > 110))
            date_y, date_x = np.where(strong & (pixels[:, :, 0] < 75))
            self.assertLess(seal_x.max(), date_x.min())
            self.assertLessEqual(abs(np.ptp(seal_y) - np.ptp(date_y)), 2)
            np.testing.assert_array_equal(np.asarray(signed), np.asarray(_compose(assembly)[0]))
            mask = Image.new('L', signed.size)
            mask.paste(stamp.getchannel('A'), (37, 33))
            outside = np.asarray(mask) == 0
            np.testing.assert_array_equal(np.asarray(signed)[outside], np.asarray(original)[outside])
            self.assertTrue(np.any(np.asarray(signed)[~outside] != np.asarray(original)[~outside]))
        page = Path(result['viewer']).read_text()
        row = next(line for line in page.splitlines() if line.startswith('const DATA='))
        page_data = json.loads(row[len('const DATA='):-1])
        self.assertEqual(len(page_data['pieces']), 1)
        self.assertEqual(page_data['stamp']['xy'], [37, 33])
        self.assertEqual(self.stamp(), result)
        moved = self.stamp(xy=(45, 42), width=70)
        self.assertNotEqual(moved['image'], result['image'])
        self.assertTrue(Path(result['image']).is_file())
        self.assertEqual(before, {p: sha256(p) for p in before})

    def test_invalid_placement_does_not_publish_and_missing_page_can_be_retried(self):
        with self.assertRaisesRegex(ValueError, 'fit inside'):
            self.stamp(xy=(150, 95))
        self.assertFalse(list(self.request.parent.glob('signed-*')))
        story = self.story.read_bytes()
        self.story.unlink()
        fallback = self.stamp()
        self.assertEqual(fallback['source_return'], 'original')
        self.assertEqual(fallback['viewer'], str(self.original_viewer))
        self.assertIn('source_return_error', fallback)
        self.assertTrue(Path(fallback['image']).is_file())
        self.story.write_bytes(story)
        recovered = self.stamp()
        self.assertEqual(recovered['image'], fallback['image'])
        self.assertEqual(recovered['source_return'], 'signed')

    def test_changed_base_and_changed_cached_derivative_are_rejected(self):
        result = self.stamp()
        paper = self.root / 'versions/v01/pieces/piece.png'
        original_paper = paper.read_bytes()
        Image.new('RGBA', (8, 6), 'black').save(paper)
        with self.assertRaisesRegex(ValueError, 'no longer reproduces'):
            self.stamp()
        paper.write_bytes(original_paper)
        Path(result['image']).write_bytes(b'altered export')
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.stamp()
        Image.new('RGB', (160, 100), 'red').save(self.base)
        with self.assertRaises(ValueError):
            self.stamp(xy=(29, 42))
        self.assertEqual(len(list(self.request.parent.glob('signed-*'))), 1)


if __name__ == '__main__':
    unittest.main()
