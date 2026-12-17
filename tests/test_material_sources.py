"""Broaden an unsuitable search crop without adding sources or physical stock."""
import copy
import contextlib
import io
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
from material_sources import extend_sources
from inspect_sources import main as inspect_sources
from source_workflow import write_json as write, read_json as read, sha256
from material_candidates import index_sources, conservative_footprint, footprints_overlap


class MaterialSourcesTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.run = self.root / 'run'
        self.run.mkdir()
        self.sources = []
        self.images = {}
        for key, colour in [('blue', [30, 80, 160]), ('ochre', [160, 125, 40]), ('blueprint', [180, 180, 180])]:
            yy, xx = np.indices((80, 120))
            pixels = np.uint8(np.clip(np.array(colour)+((xx+yy) % 19)[..., None], 0, 255))
            self.images[key] = pixels
            path = self.root / (key+'.png')
            Image.fromarray(pixels).save(path)
            self.sources.append({'id': key, 'path': str(path), 'width': 120, 'height': 80,
                                 'sha256': sha256(path), 'physical_sheet_id': key+'-stock',
                                 'source_resolution': {'file_kind': 'user_original', 'original_size': [120, 80]}})
        self.manifest = self.root / 'materials.json'
        write(self.manifest, {'source_images': self.sources})
        initial = self.run / 'initial.png'
        Image.fromarray(self.images['ochre'][:20]).save(initial)
        parent = self.sources[1]
        old = {'id': 'initial', 'path': str(initial), 'sha256': sha256(initial), 'source_id': 'ochre',
               'original_path': parent['path'], 'original_sha256': parent['sha256'],
               'source_bbox': [0, 0, 1, .25], 'physical_sheet_id': 'ochre-stock',
               'inventory_size': [120, 80], 'source_resolution': parent['source_resolution'],
               'sampling_algorithm': 'area-lanczos-v1'}
        write(self.run / 'sources.json', {'initial': old})
        write(self.run / 'subject-brief.json', {'selection_mode': 'user_subject',
              'excluded_sources': [{'source_id': 'blueprint'}]})
        write(self.run / 'run.json', {'rules_version': 16, 'workflow': 'joint-outline-programmatic',
              'status': 'READY_FOR_MATERIAL_SEARCH', 'material_manifest': str(self.manifest),
              'material_manifest_sha256': sha256(self.manifest), 'sampling_algorithm': 'area-lanczos-v1'})
        write(self.run / 'generation-request.json', {'subject_original': {'sha256': self.sources[2]['sha256']}})
        self.spec = self.root / 'crops.json'

    def extend(self, crops, folder='extended'):
        write(self.spec, crops)
        return extend_sources(self.run, self.spec, self.root / folder)

    def crop(self, **kwargs):
        return {'id': 'broader-ochre', 'source_id': 'ochre', 'bbox': [0, 0, 1, 1],
                'purpose': 'Broader original region permits better motif and directional choices.', **kwargs}

    def scan(self, *options):
        args = ['inspect_sources.py', '--input', str(self.root), '--output', str(self.manifest),
                *options, 'blue.png']
        with patch.object(sys, 'argv', args), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(inspect_sources(), 0)
        return read(self.manifest)['source_images'][0]

    def test_scan_preserves_explicit_origin_and_measures_dimensions(self):
        self.assertNotIn('source_resolution', self.scan())
        source = self.scan('--file-kind', 'preview')
        self.assertEqual(source['source_resolution'], {'file_kind': 'preview', 'file_size': [120, 80]})

    def test_scanned_original_registers_with_normalized_window(self):
        source = self.scan('--file-kind', 'user_original')
        run = read(self.run / 'run.json')
        run['material_manifest_sha256'] = sha256(self.manifest)
        write(self.run / 'run.json', run)
        crop = self.crop(id='blue-full', source_id=source['id'])
        with self.assertRaisesRegex(ValueError, 'outside the original photograph'):
            self.extend([dict(crop, bbox=[0, 0, 120, 80])])
        result = self.extend([crop])
        record = read(result['source_records'])['blue-full']
        self.assertEqual(record['source_resolution']['file_kind'], 'user_original')
        self.assertEqual(record['source_pixel_bbox'], [0, 0, 120, 80])
        self.assertEqual(record['original_sha256'], sha256(self.root / 'blue.png'))

    def test_broader_native_crop_preserves_old_ledger_request_and_original_stock(self):
        old_bytes = (self.run / 'sources.json').read_bytes()
        request_bytes = (self.run / 'generation-request.json').read_bytes()
        run_before = read(self.run / 'run.json')
        result = self.extend([self.crop()])
        self.assertEqual(result['status'], 'MATERIAL_SOURCES_EXTENDED')
        self.assertEqual((self.run / 'sources.json').read_bytes(), old_bytes)
        self.assertEqual((self.run / 'generation-request.json').read_bytes(), request_bytes)
        new_run = read(self.run / 'run.json')
        self.assertEqual({k: v for k, v in new_run.items() if k != 'material_sources'}, run_before)
        ledger = read(result['source_records'])
        np.testing.assert_array_equal(np.asarray(Image.open(ledger['broader-ochre']['path'])), self.images['ochre'])
        self.assertEqual(ledger['initial'], json.loads(old_bytes)['initial'])
        self.assertEqual(ledger['broader-ochre']['physical_sheet_id'], 'ochre-stock')
        self.assertEqual(ledger['broader-ochre']['inventory_size'], [120, 80])
        index = index_sources(ledger, require_resolution_metadata=True)
        old = conservative_footprint(index['initial'], np.ones((8, 8)), [1, 0, 4, 0, 1, 4])
        new = conservative_footprint(index['broader-ochre'], np.ones((8, 8)), [1, 0, 4, 0, 1, 4])
        self.assertTrue(footprints_overlap(old, new), 'A new crop cannot mint duplicate physical stock.')

    def test_successive_extensions_use_current_bound_ledger(self):
        self.extend([self.crop()])
        result = self.extend({'source_crops': [self.crop(id='blue-new', source_id='blue')]}, 'second')
        self.assertEqual(set(read(result['source_records'])), {'initial', 'broader-ochre', 'blue-new'})
        old_ledger = Path(result['source_records'])
        old_ledger.write_text(old_ledger.read_text()+' ')
        with self.assertRaisesRegex(ValueError, 'changed or unbound'):
            self.extend([self.crop(id='third')], 'third')

    def test_excluded_blueprint_and_brief_whitelist_cannot_be_bypassed(self):
        for selection_mode, excluded in [('user_subject', [{'source_id': 'blueprint'}]),
                                         ('reference_subject', [])]:
            with self.subTest(mode=selection_mode):
                write(self.run / 'subject-brief.json', {'selection_mode': selection_mode,
                      'excluded_sources': excluded, 'reference_image': {'source_id': 'blueprint'}})
                with self.assertRaisesRegex(ValueError, 'authorized'):
                    self.extend([self.crop(source_id='blueprint')])
        write(self.run / 'subject-brief.json', {'allowed_source_ids': ['ochre']})
        with self.assertRaisesRegex(ValueError, 'authorized'):
            self.extend([self.crop(source_id='blue')])
        self.extend([self.crop()])

    def test_new_crop_does_not_change_required_piece_source_constraints(self):
        piece_plan = self.run / 'required-piece-plan.json'
        write(piece_plan, {'pieces': [{'id': '1', 'source_constraint': 'required', 'source_crop_id': 'initial'}]})
        before = piece_plan.read_bytes()
        self.extend([self.crop(source_id='blue')])
        self.assertEqual(piece_plan.read_bytes(), before)
        self.assertEqual(read(piece_plan)['pieces'][0]['source_crop_id'], 'initial')

    def test_duplicate_ids_bad_bbox_missing_reason_and_unknown_source_are_rejected_preflight(self):
        for crop in [self.crop(id='initial'), self.crop(id='../escape'), self.crop(bbox=[0, 0, 2, 1]),
                     self.crop(bbox=[0, 0, float('nan'), 1]), self.crop(purpose=''),
                     self.crop(source_id='external'), self.crop(source_id=['ochre'])]:
            with self.subTest(crop=crop):
                with self.assertRaises(ValueError):
                    self.extend([crop])
                self.assertFalse((self.root / 'extended').exists())
        with self.assertRaisesRegex(ValueError, 'fresh id'):
            self.extend([self.crop(), self.crop()])

    def test_masks_are_native_bound_binary_and_copied(self):
        mask = np.full((40, 60), 255, np.uint8)
        mask[:, :10] = 0
        path = self.root / 'mask.png'
        Image.fromarray(mask).save(path)
        result = self.extend([self.crop(bbox=[.25, .25, .5, .5], valid_mask='mask.png'),
                              self.crop(id='broader-ochre-valid', bbox=[0, 0, .1, .1])])
        record = read(result['source_records'])['broader-ochre']
        np.testing.assert_array_equal(np.asarray(Image.open(record['path'])), self.images['ochre'][20:60, 30:90])
        np.testing.assert_array_equal(np.asarray(Image.open(record['valid_mask']['path'])), mask)
        self.assertNotEqual(record['valid_mask']['path'], read(result['source_records'])['broader-ochre-valid']['path'])
        Image.fromarray(np.full((40, 60), 128, np.uint8)).save(path)
        with self.assertRaisesRegex(ValueError, 'binary'):
            self.extend([self.crop(id='bad-mask', bbox=[.25, .25, .5, .5], valid_mask='mask.png')], 'bad-mask')

    def test_rounded_pixel_coordinates_are_recorded_exactly(self):
        result = self.extend([self.crop(bbox=[.123, .111, .201, .305])])
        record = read(result['source_records'])['broader-ochre']
        x0, y0, x1, y1 = record['source_pixel_bbox']
        np.testing.assert_array_equal(np.asarray(Image.open(record['path'])), self.images['ochre'][y0:y1, x0:x1])
        self.assertEqual(record['source_bbox'], [x0/120, y0/80, (x1-x0)/120, (y1-y0)/80])
        self.assertEqual(record['requested_source_bbox'], [.123, .111, .201, .305])
        self.assertFalse(record['exif_transposed'])

    def test_legacy_changed_manifest_original_or_dimensions_cannot_publish_ledger(self):
        run_before = read(self.run / 'run.json')
        legacy = copy.deepcopy(run_before)
        legacy['rules_version'] = 15
        write(self.run / 'run.json', legacy)
        with self.assertRaisesRegex(ValueError, 'v16'):
            self.extend([self.crop()])
        write(self.run / 'run.json', run_before)
        self.manifest.write_text(self.manifest.read_text()+' ')
        with self.assertRaisesRegex(ValueError, 'manifest changed'):
            self.extend([self.crop()])
        run_before['material_manifest_sha256'] = sha256(self.manifest)
        write(self.run / 'run.json', run_before)
        Image.new('RGB', (120, 80), 'white').save(self.sources[1]['path'])
        with self.assertRaisesRegex(ValueError, 'hash changed'):
            self.extend([self.crop()])
        self.assertNotIn('material_sources', read(self.run / 'run.json'))
        changed = read(self.manifest)
        changed['source_images'][1].update(sha256=sha256(self.sources[1]['path']), width=121)
        write(self.manifest, changed)
        run_before['material_manifest_sha256'] = sha256(self.manifest)
        write(self.run / 'run.json', run_before)
        with self.assertRaisesRegex(ValueError, 'dimensions changed'):
            self.extend([self.crop()])
        self.assertFalse((self.root / 'extended').exists())


if __name__ == '__main__':
    unittest.main()
