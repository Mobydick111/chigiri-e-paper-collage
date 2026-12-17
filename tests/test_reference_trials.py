"""Real sampling, immutable evidence and finite stock in focused reference trials."""
import copy
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from assembly_core import asset
from source_workflow import read_json as read, write_json as write
import reference_trials as trials


class ReferenceTrialTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        y, x = np.indices((256, 256))
        v = np.uint8(125+20*np.sin(x*.4)+12*np.cos(y*.6))
        rgb = np.stack([v, np.uint8(v*.93), np.uint8(v*.85)], axis=2)
        source = self.root/'source.png'
        Image.fromarray(rgb).save(source)
        record = dict(id='sheet', source_id='original', path=str(source),
                      sha256=asset(source)['sha256'], original_path=str(source),
                      original_sha256=asset(source)['sha256'], source_bbox=[0, 0, 1, 1],
                      source_resolution=dict(file_kind='original', file_size=[256, 256],
                                             original_size=[256, 256], detail_size=[256, 256]))
        write(self.root/'ledger.json', {'sheet': record})
        self.ledger = asset(self.root/'ledger.json')
        art = self.root/'art.png'
        Image.fromarray(rgb[:48, :64]).save(art)
        write(self.root/'brief.json', {'material_regions': [dict(id='body', source_crop_id='sheet',
              reference_risks=dict(large_plane=True, identity_detail=False, surface_risk=True,
                                   reason='The broad printed plane must retain actual line spacing.'))]})
        self.item = {'image': asset(art), 'request': {'reference_source_ledger': self.ledger,
                     'composition_contract': {'canvas': [64, 48], 'brief': asset(self.root/'brief.json')}}}
        self.regions = [dict(group='main body', material_region_id='body', source_crop_id='sheet',
                             artwork_bbox=[.25, .25, .5, .5], source_bbox=[.1, .1, .5, .5],
                             risk=dict(large_plane=True, identity_detail=False,
                                       surface_risk=True, reason='The broad printed plane must retain actual line spacing.'))]
        self.plan = {'trials': [dict(material_region_id='body', artwork_bbox=[.25, .25, .5, .5],
                        pieces=[dict(id='broad', z=0, source_crop_id='sheet',
                                     polygon=[[0, 0], [32, 0], [32, 24], [0, 24]],
                                     source_from_local_affine=[1, 0, 40, 0, 1, 40])])]}

    def render(self, plan=None, name='evidence'):
        path = self.root/(name+'-plan.json')
        write(path, self.plan if plan is None else plan)
        return trials.render_trials(self.root, self.item, self.ledger, self.regions,
                                    path, self.root/name)

    def validate(self, evidence, observations=None):
        return trials.validate_trials(self.item, self.ledger, self.regions, evidence, observations)

    def test_real_cut_pixels_and_permitted_rotation_scale_and_grading(self):
        for name, affine in [('crop', [1, 0, 40, 0, 1, 40]),
                             ('rotate', [0, -1, 100, 1, 0, 50]),
                             ('scale', [2, 0, 40, 0, 2, 40])]:
            with self.subTest(transform=name):
                plan = copy.deepcopy(self.plan)
                plan['trials'][0]['pieces'][0]['source_from_local_affine'] = affine
                plan['trials'][0]['pieces'][0]['grading'] = {'target_lab': [140, 130, 134]}
                evidence = self.render(plan, name)
                self.assertTrue(self.validate(evidence))
                row = read(evidence['path'])['trials'][0]
                with Image.open(row['raw_trial']['path']) as raw, Image.open(row['graded_trial']['path']) as graded:
                    self.assertEqual(raw.size, (32, 24))
                    self.assertFalse(np.array_equal(np.asarray(raw), np.asarray(graded)))
                self.assertGreater(row['pieces'][0]['footprint']['occupied_pixels'], 0)

    def test_no_model_pixels_can_be_substituted_for_real_trial_pixels(self):
        evidence = self.render()
        record = read(evidence['path'])
        target = Path(record['trials'][0]['raw_trial']['path'])
        Image.new('RGBA', (32, 24), (240, 0, 0, 255)).save(target)
        # Even a newly hashed record is not sufficient: replay samples the stock.
        record['trials'][0]['raw_trial'] = asset(target)
        write(evidence['path'], record)
        with self.assertRaisesRegex(ValueError, 'pixels differ'):
            self.validate(asset(evidence['path']))

    def test_rebound_comparison_or_source_context_must_match_actual_replay(self):
        for field in ('comparison', 'source_context'):
            with self.subTest(viewed_evidence=field):
                evidence = self.render(name='tampered-'+field)
                record = read(evidence['path'])
                trial = record['trials'][0]
                owner = trial if field == 'comparison' else trial['pieces'][0]
                target = Path(owner[field]['path'])
                with Image.open(target) as original:
                    replacement = Image.new(original.mode, original.size, '#ff0000')
                replacement.save(target)
                owner[field] = asset(target)
                write(evidence['path'], record)
                with self.assertRaisesRegex(ValueError, 'pixels differ'):
                    self.validate(asset(evidence['path']))

    def test_missing_trials_can_record_failure_but_cannot_qualify(self):
        evidence = trials.render_trials(self.root, self.item, self.ledger, self.regions,
                                        None, self.root/'missing')
        self.assertEqual(read(evidence['path'])['missing_trial_groups'], ['body'])
        self.assertFalse(self.validate(evidence, [dict(group='main body', status='fail')]))
        self.assertFalse(self.validate(evidence, [dict(group='main body', status='pass')]))

    def test_standalone_helper_cannot_downgrade_frozen_risks(self):
        self.regions[0]['risk'].update(large_plane=False, surface_risk=False)
        with self.assertRaisesRegex(ValueError, 'cannot downgrade frozen material risks'):
            self.render()

    def test_standalone_helper_requires_trials_for_protected_detail_groups(self):
        brief = read(self.root/'brief.json')
        brief['visual_plan'] = {'composition_development': {'detail_realisation': [
            dict(detail='A defining bend', region_ids=['body'], method='cut_shape')]}}
        write(self.root/'brief.json', brief)
        self.item['request']['composition_contract']['brief'] = asset(self.root/'brief.json')
        with self.assertRaisesRegex(ValueError, 'protected detail regions'):
            self.render()

    def test_review_can_escalate_a_frozen_protected_risk_without_skipping_trial(self):
        brief = read(self.root/'brief.json')
        brief['visual_plan'] = {'composition_development': {'detail_realisation': [
            dict(detail='A defining bend', region_ids=['body'], method='cut_shape')]}}
        self.assertFalse(brief['material_regions'][0]['reference_risks']['identity_detail'])
        write(self.root/'brief.json', brief)
        self.item['request']['composition_contract']['brief'] = asset(self.root/'brief.json')
        frozen_before = (self.root/'brief.json').read_bytes()
        self.regions[0]['risk']['identity_detail'] = True
        missing = trials.render_trials(self.root, self.item, self.ledger, self.regions,
                                       None, self.root/'escalated-missing')
        self.assertFalse(self.validate(missing))
        self.assertEqual(read(missing['path'])['missing_trial_groups'], ['body'])
        self.assertTrue(self.validate(self.render(name='escalated-real-trial')))
        self.assertEqual((self.root/'brief.json').read_bytes(), frozen_before)

    def test_low_risk_groups_need_explicit_reason_but_not_a_trial(self):
        self.regions[0]['risk'] = dict(large_plane=False, identity_detail=False,
                                       surface_risk=False, reason='A small plain connector; no surface detail is claimed.')
        brief = read(self.root/'brief.json')
        brief['material_regions'][0]['reference_risks'] = copy.deepcopy(self.regions[0]['risk'])
        write(self.root/'brief.json', brief)
        self.item['request']['composition_contract']['brief'] = asset(self.root/'brief.json')
        evidence = trials.render_trials(self.root, self.item, self.ledger, self.regions,
                                        None, self.root/'low-risk')
        self.assertTrue(self.validate(evidence))
        self.regions[0]['risk']['reason'] = ''
        with self.assertRaisesRegex(ValueError, 'risk flags'):
            trials.required_groups(self.regions)

    def test_passing_trial_requires_inspection_not_colour_similarity_only(self):
        evidence = self.render()
        with self.assertRaisesRegex(ValueError, 'actual trial inspection'):
            self.validate(evidence, [dict(group='main body', status='pass',
                                          observation='Similar warm paper colour.')])
        self.assertTrue(self.validate(evidence, [dict(group='main body', status='pass',
                                trial_inspected=True,
                                trial_observation='The actual cut retains the same wavy ink spacing at delivery scale.')]))

    def test_source_substitution_and_nonphysical_texture_warps_are_rejected(self):
        for name, change in [('source', {'source_crop_id': 'another-sheet'}),
                             ('shear', {'source_from_local_affine': [1, .2, 40, 0, 1, 40]}),
                             ('reflection', {'source_from_local_affine': [-1, 0, 100, 0, 1, 40]}),
                             ('outside', {'source_from_local_affine': [1, 0, -5, 0, 1, 40]})]:
            with self.subTest(failure=name):
                plan = copy.deepcopy(self.plan)
                plan['trials'][0]['pieces'][0].update(change)
                with self.assertRaises(ValueError):
                    self.render(plan, name)
                self.assertFalse((self.root/name).exists())

    def test_trial_cannot_select_only_an_easy_corner(self):
        plan = copy.deepcopy(self.plan)
        plan['trials'][0]['artwork_bbox'] = [.25, .25, .1, .1]
        with self.assertRaisesRegex(ValueError, 'not an easy corner'):
            self.render(plan)
        plan = copy.deepcopy(self.plan)
        plan['trials'][0]['pieces'][0]['polygon'] = [[0, 0], [8, 0], [8, 8], [0, 8]]
        with self.assertRaisesRegex(ValueError, 'do not cover'):
            self.render(plan)

    def test_target_mask_supports_a_real_nonrectangular_detail_and_is_frozen(self):
        mask = Image.new('L', (32, 24))
        from PIL import ImageDraw
        ImageDraw.Draw(mask).ellipse((0, 0, 31, 23), fill=255)
        path = self.root/'target.png'; mask.save(path)
        self.regions[0]['target_mask'] = asset(path)
        plan = copy.deepcopy(self.plan)
        plan['trials'][0]['pieces'][0].pop('polygon')
        plan['trials'][0]['pieces'][0]['mask'] = asset(path)
        evidence = self.render(plan)
        self.assertTrue(self.validate(evidence))
        # The source input is allowed to disappear after a real frozen copy exists.
        path.unlink()
        self.assertTrue(self.validate(evidence))
        record = read(evidence['path'])
        frozen = read(record['trial_plan']['path'])
        Image.new('L', (32, 24), 255).save(frozen['regions'][0]['target_mask']['path'])
        with self.assertRaisesRegex(ValueError, 'asset changed'):
            self.validate(evidence)

    def test_target_mask_cannot_shrink_a_large_risk_to_one_easy_mark(self):
        mask = Image.new('L', (32, 24))
        mask.putpixel((3, 3), 255)
        path = self.root/'tiny-target.png'; mask.save(path)
        self.regions[0]['target_mask'] = asset(path)
        with self.assertRaisesRegex(ValueError, 'tightly fill'):
            self.render()

    def test_full_physical_cuts_cannot_reuse_stock_even_under_overlap(self):
        plan = copy.deepcopy(self.plan)
        extra = copy.deepcopy(plan['trials'][0]['pieces'][0])
        extra.update(id='hidden', z=1)
        plan['trials'][0]['pieces'].append(extra)
        with self.assertRaisesRegex(ValueError, 'source area reused'):
            self.render(plan)

    def test_duplicate_crops_in_separate_groups_share_original_inventory(self):
        sources = read(self.ledger['path'])
        sources['alias'] = dict(sources['sheet'], id='alias', source_id='duplicate-upload')
        write(self.ledger['path'], sources); self.ledger = asset(self.ledger['path'])
        self.item['request']['reference_source_ledger'] = self.ledger
        brief = read(self.root/'brief.json')
        brief['material_regions'].append(dict(id='head', source_crop_id='alias',
                                             reference_risks=copy.deepcopy(brief['material_regions'][0]['reference_risks'])))
        write(self.root/'brief.json', brief)
        self.item['request']['composition_contract']['brief'] = asset(self.root/'brief.json')
        head = copy.deepcopy(self.regions[0]); head.update(group='head', material_region_id='head', source_crop_id='alias')
        self.regions.append(head)
        plan = copy.deepcopy(self.plan)
        extra = copy.deepcopy(plan['trials'][0]); extra['material_region_id'] = 'head'
        extra['pieces'][0]['source_crop_id'] = 'alias'
        plan['trials'].append(extra)
        with self.assertRaisesRegex(ValueError, 'source area reused'):
            self.render(plan)
        # A different original area really is another available cut.
        plan['trials'][1]['pieces'][0]['source_from_local_affine'] = [1, 0, 120, 0, 1, 120]
        self.assertTrue(self.validate(self.render(plan, 'disjoint')))

    def test_identity_focus_can_combine_its_bound_constituent_papers(self):
        # Ochre eye paper may contain real charcoal pupils; that does not make
        # the ochre region's assigned source replaceable by charcoal.
        source = self.root/'charcoal.png'
        y, x = np.indices((256, 256))
        v = np.uint8(65+8*np.sin(x*.4)+6*np.cos(y*.5))
        Image.fromarray(np.stack([v, v, v], axis=2)).save(source)
        ledger = read(self.ledger['path'])
        ledger['ink'] = dict(ledger['sheet'], id='ink', source_id='charcoal', path=str(source),
                             sha256=asset(source)['sha256'], original_path=str(source),
                             original_sha256=asset(source)['sha256'])
        write(self.ledger['path'], ledger); self.ledger = asset(self.ledger['path'])
        self.item['request']['reference_source_ledger'] = self.ledger
        brief = read(self.root/'brief.json')
        ink_risk = dict(large_plane=False, identity_detail=True, surface_risk=False,
                        reason='The ink region supplies a separate defining charcoal feature.')
        brief['material_regions'].append(dict(id='pupils', source_crop_id='ink', reference_risks=ink_risk))
        write(self.root/'brief.json', brief)
        self.item['request']['composition_contract']['brief'] = asset(self.root/'brief.json')
        self.regions.append(dict(group='charcoal details', material_region_id='pupils', source_crop_id='ink',
                                  artwork_bbox=[.5, .5, .125, .125], source_bbox=[.5, .5, .125, .125], risk=ink_risk))
        plan = copy.deepcopy(self.plan)
        plan['trials'][0]['pieces'].append(dict(id='pupil-in-eye', z=1, material_region_id='pupils',
                    source_crop_id='ink', polygon=[[10, 8], [18, 8], [18, 14], [10, 14]],
                    source_from_local_affine=[1, 0, 100, 0, 1, 100]))
        evidence = self.render(plan, 'combined-eye')
        record = read(evidence['path'])
        self.assertEqual([p['material_region_id'] for p in record['trials'][0]['pieces']], ['body', 'pupils'])
        self.assertEqual(record['missing_trial_groups'], ['pupils'])
        self.assertFalse(self.validate(evidence))
        # A constituent group remains incomplete until its own extent is tested.
        plan['trials'].append(dict(material_region_id='pupils', artwork_bbox=self.regions[1]['artwork_bbox'],
             pieces=[dict(id='charcoal-feature', z=0, source_crop_id='ink',
                          polygon=[[0, 0], [8, 0], [8, 6], [0, 6]],
                          source_from_local_affine=[1, 0, 180, 0, 1, 180])]))
        self.assertTrue(self.validate(self.render(plan, 'complete-focuses')))
        wrong_source = copy.deepcopy(plan)
        wrong_source['trials'][0]['pieces'][1]['source_crop_id'] = 'sheet'
        with self.assertRaisesRegex(ValueError, 'cannot replace its assigned source'):
            self.render(wrong_source, 'constituent-source-swap')
        missing_focus = copy.deepcopy(plan)
        missing_focus['trials'][0]['pieces'] = [dict(plan['trials'][0]['pieces'][1],
                      polygon=[[0, 0], [32, 0], [32, 24], [0, 24]])]
        with self.assertRaisesRegex(ValueError, 'focus must contain a cut'):
            self.render(missing_focus, 'missing-focus-source')

    def test_changed_source_or_attempt_cannot_inherit_trial_approval(self):
        evidence = self.render()
        before = copy.deepcopy(self.item)
        art = self.root/'another-art.png'; Image.new('RGB', (64, 48), '#aaa').save(art)
        self.item['image'] = asset(art)
        with self.assertRaisesRegex(ValueError, 'another attempt'):
            self.validate(evidence)
        self.item = before
        Image.new('RGB', (256, 256), '#aaa').save(self.root/'source.png')
        with self.assertRaisesRegex(ValueError, 'original source hash'):
            self.validate(evidence)

    def test_unbounded_or_spatial_grading_is_not_an_input_option(self):
        for bad in ({'target_lab': [260, 128, 128]}, {'luminance_lut': [0]*256},
                    {'target_lab': [float('nan'), 128, 128]}):
            with self.subTest(grading=bad):
                plan = copy.deepcopy(self.plan)
                plan['trials'][0]['pieces'][0]['grading'] = bad
                with self.assertRaisesRegex(ValueError, 'target_lab'):
                    self.render(plan)


if __name__ == '__main__':
    unittest.main()
