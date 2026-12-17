"""Artwork requests preserve the album and designated-reference prompts."""
import contextlib
import io
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
from current_fixture import reviewed_choice, CurrentRunFixture, FINAL_CHECKS
from album_workflow import check_geometry, fixed_style, review_geometry, validate_prompt
from blind_reading import check_reading
from case_budget import BudgetLimitReached, snapshot, start_call
import joint_workflow as joint
from generate_openai_image import build_request

STYLE = '日式撕纸画，扁平色块，所有物件完整入画，整组居中，沿物件外轮廓四周留白，每张纸片都清晰可辨，无浮雕、渐变或投影。'
DESIGNATED_PROMPT = (
    '提取原图中green pepper的可见部分。若有物件从前方挡住主体，把遮住它的那一段前景也画成裁片，按原位置压在主体前面。'
    '主体轮廓在遮挡边缘止住，原图中从另一侧露出的部分照原样保留。被遮住或被画框截掉的部分都不补画。'
    '去掉其余环境和背景文字，将保留的部分一起等比居中，四周留白。保持原有视角、姿态、轮廓、比例和辨识度高的色斑。\n\n'
    '日式撕纸画，扁平色块，每张纸片都清晰可辨，无浮雕、渐变或投影。画到人脸或动物脸时，按五官的可见形状、位置和主要花色组织裁片。'
    '用眼形、瞳孔位置和嘴形保住视线与表情。决定表情的小细节可以单独成片。正常观看大小下就能沿色块交界看清每片的形状。'
)


class AlbumRoutes(CurrentRunFixture, unittest.TestCase):
    def command(self, name, *args):
        from orchestrate_generation import main

        argv = ['orchestrate_generation.py', name, '--run', str(self.root), '--output', 'full', *map(str, args)]
        with patch('sys.argv', argv), contextlib.redirect_stdout(io.StringIO()) as output:
            result = main()
        self.assertEqual(result, 0, output.getvalue())
        return json.loads(output.getvalue())

    def test_cli_imports_existing_art_and_replays_geometry_fixes_through_final_review(self):
        original = self.artwork('finished-reference.png')
        manifest = joint.read(self.manifest)
        manifest['source_images'].append(dict(id='finished', path=str(original), sha256=joint.sha256(original)))
        self.put('manifest.json', manifest)
        self.root = self.base / 'imported-run'
        joint.init(self.manifest, self.root, backend='chatgpt-imagegen', orientation='portrait')
        self.put('imported-run/subject-brief.json', dict(self.brief, reference_image={'source_id': 'finished'}))
        imported = self.command('register-reference')
        self.assertEqual(imported['status'], 'READY_FOR_GUIDE')
        self.assertEqual(joint.read(self.root / 'generation-record.json')['attempts'], [])
        self.assertEqual(snapshot(joint.load(self.root)[1])['artwork_calls']['used'], 0)
        with Image.open(original) as supplied, Image.open(imported['image']['path']) as frozen:
            np.testing.assert_array_equal(supplied, frozen)
        guide = self.command('prepare-guide')
        self.assertEqual(guide['images'][0]['sha256'], imported['image']['sha256'])
        traced = self.guide_edit(guide)
        with Image.open(traced) as image:
            draw = ImageDraw.Draw(image)
            colour = tuple(guide['guide_spec']['rgb'])
            draw.rectangle((400, 271, 418, 288), outline=colour, width=2)
            draw.rectangle((447, 271, 465, 288), outline=colour, width=2)
            image.save(traced)
        start_call(self.root / 'guide-request.json')
        self.command('record-guide', '--image', traced, '--attempt', 1)
        handoff = self.command('review-guide', '--assessment', self.put('guide.json', self.guide_review()))
        self.assertIn('薄结构厚度', ''.join(handoff['quick_reference']))
        self.assertNotIn('薄结构厚度', Path(guide['prompt']).read_text())
        subject = self.subject_mask()
        extracted = self.command('outline-extract', '--subject-mask', subject, '--output-dir', self.base / 'extracted')
        self.assertTrue(Path(extracted['reference_overlay']['path']).is_file())
        with Image.open(extracted['labels']['path']) as image:
            raw = np.array(image)
        left, right, inner_left, inner_right = map(int, (raw[302, 402], raw[302, 458], raw[280, 409], raw[280, 456]))
        self.assertEqual((left, right), (1, 2))
        self.assertEqual(len({0, left, right, inner_left, inner_right}), 5)
        local = Image.new('L', tuple(self.canvas))
        ImageDraw.Draw(local).rectangle((430, 295, 433, 299), fill=255)
        local_path = self.base / 'local-mask.png'
        local.save(local_path)
        edits = dict(extraction_sha256=joint.sha256(extracted['report']), reason='Remove two false tracing islands and correct a short seam.',
                     discard=[inner_right], merge=[{'from': inner_left, 'into': left}],
                     assign=[dict(id=right, mask=joint.asset(local_path)),
                             dict(id=left, polygon=[[430, 306], [433, 306], [433, 310], [430, 310]])],
                     fill_gaps=[list(self.PATCH_BOX)])
        with self.assertRaisesRegex(ValueError, 'current extraction SHA-256'):
            joint.fix_geometry(self.root, self.put('stale.json', dict(edits, extraction_sha256='old')), self.base / 'stale')
        result = self.command('geometry-fix', '--edits', self.put('edits.json', edits), '--output-dir', self.base / 'fixed')
        self.assertEqual(result['unassigned_subject_pixels'], 0)
        self.assertGreater(result['filled_gap_pixels'], 0)
        self.assertEqual(joint.sha256(extracted['labels']['path']), extracted['labels']['sha256'])
        with Image.open(result['labels']['path']) as image, Image.open(subject) as mask:
            fixed = np.array(image)
            np.testing.assert_array_equal(fixed > 0, np.asarray(mask) > 0)
        self.assertEqual(set(np.unique(fixed)), {0, left, right})
        self.assertEqual((fixed[280, 409], fixed[280, 456], fixed[297, 431], fixed[308, 433]), (left, right, right, left))
        outline = self.put('outline.json', dict(version=1, canvas=list(self.canvas), reference=result['reference'],
            labels=result['labels'], subject_mask=result['subject_mask'], regions=self.geometry_regions(),
            critical_features=[dict(id='join', kind='connection', ids=[left, right], bbox=list(self.PATCH_BOX),
                                    points=[[401, 302], [459, 302]], status='PASS',
                                    evidence='Both papers meet on the corrected seam.')],
            review=dict(status='PASS', evidence='Both repaired islands belong to their surrounding paper.')))
        built = self.command('outline-import', '--plan', outline, '--output-dir', self.base / 'built')
        for key in ('reference_overlay', 'numbered_regions', 'stacked_masks'):
            with Image.open(built['review_images'][key]['path']) as image:
                self.assertEqual(image.size, tuple(self.canvas))
        self.finish_reviewed_geometry(self.root, {'remaining_issues': []}, guide, Path(built['piece_plan']),
                                      delivery_canvas=(1024, 1536), reframe=True)
        usage = snapshot(joint.load(self.root)[1])
        self.assertEqual([usage[k]['used'] for k in ('artwork_calls', 'guide_calls', 'assemblies')], [0, 1, 1])

    def test_actual_backend_body_matches_displayed_prompt(self):
        displayed = '一只螃蟹侧过身。\n两只螯之间留着空隙。\n\n' + STYLE
        self.assertEqual(fixed_style(), STYLE)
        for mode in ('agent_selected', 'user_subject'):
            with self.subTest(mode=mode):
                root = self.base / mode
                joint.init(self.manifest, root, self.user_subject if mode == 'user_subject' else None)
                brief = dict(selection_mode=mode, artwork_prompt=displayed,
                             user_request_quote=self.user_subject, candidates=['观察甲', '观察乙'], selected_candidate='观察乙')
                joint.write(root/'subject-brief.json',brief)
                req = joint.prepare(root)
                endpoint, _, body = build_request(req, 'test')
                self.assertEqual(endpoint, '/images/generations')
                self.assertEqual(json.loads(body)['prompt'], displayed)
                self.assertEqual(req['images'], [])
                self.assertFalse((root/'raw-reference-atlases').exists())
                Path(req['prompt']).write_text(displayed + ' ')
                with self.assertRaisesRegex(ValueError, 'prompt changed'):
                    build_request(req, 'test')

    def test_style_must_not_change(self):
        for altered in ('场景。\n'+STYLE, '场景。\n\n'+STYLE+' 加强轮廓。', '场景。\n\n\n'+STYLE):
            with self.assertRaises(ValueError):
                validate_prompt(altered)

    def test_designated_first_edit_sends_only_original_and_exact_two_paragraphs(self):
        self.put('run/subject-brief.json', dict(self.brief, artwork_prompt=DESIGNATED_PROMPT + ' '))
        with self.assertRaisesRegex(ValueError, 'exact designated-reference prompt'):
            joint.prepare(self.root)
        self.put('run/subject-brief.json', self.brief)
        req = joint.prepare(self.root)
        self.assertEqual(req['route'], 'album-v2')
        self.assertEqual(req['model_operation'], 'edit')
        self.assertEqual(req['images'], [req['subject_original']])
        original = (self.base / 'blueprint.png').read_bytes()
        self.assertEqual(Path(req['images'][0]['path']).read_bytes(), original)
        self.assertEqual(Path(req['prompt']).read_bytes(), DESIGNATED_PROMPT.encode('utf-8'))
        endpoint, _, body = build_request(req, 'test')
        self.assertEqual(endpoint, '/images/edits')
        self.assertEqual(body.count(b'name="image[]"'), 1)
        self.assertIn(original, body)
        self.assertIn(DESIGNATED_PROMPT.encode('utf-8'), body)
        self.assertEqual(joint.read(self.root / 'sources.json'), {})

    def test_designated_retry_uses_original_for_shape_and_artwork_for_local_fix(self):
        import reference_guides

        first = joint.prepare(self.root)
        joint.record(self.root, self.artwork(), 1)
        self.assertEqual(self.assess(self.root, 1, False, 'one', retry_from='original')['status'], 'RETRY_REFERENCE')
        second = joint.prepare(self.root)
        self.assertEqual(second['images'], first['images'])
        self.assertEqual(Path(second['prompt']).read_text(), DESIGNATED_PROMPT)
        joint.record(self.root, self.artwork(), 2)
        correction = '合并鼻侧的碎色片，保留眼形和嘴角。'
        self.assertEqual(self.assess(self.root, 2, False, 'two', retry_from='artwork',
                                     correction=correction)['status'], 'RETRY_REFERENCE')
        third = joint.prepare(self.root)
        self.assertEqual(third['images'], [joint.asset(self.root / 'reference-attempt-2.png')])
        self.assertEqual(Path(third['prompt']).read_text(), correction)
        joint.record(self.root, self.artwork(), 3)
        with self.assertRaisesRegex(ValueError, 'fresh independent reader'):
            self.assess(self.root, 3, True, 'two')
        self.assertEqual(self.assess(self.root, 3, False, 'three', retry_from='original')['status'], 'RETRY_REFERENCE')
        fourth = joint.prepare(self.root)
        self.assertEqual(fourth['images'], first['images'])
        joint.record(self.root, self.artwork(), 4)
        self.assertEqual(self.assess(self.root, 4, True, 'four')['status'], 'SELECT_BEST_AVAILABLE')
        choice = self.select_at_quota(self.root, 4)
        self.assertEqual(choice['status'], 'READY_FOR_GUIDE')
        guide = reference_guides.prepare(self.root, joint.load(self.root)[1])
        self.assertEqual([row['sha256'] for row in guide['images']],
                         [joint.sha256(self.root / 'reference-approved.png')])
        self.finish_with_materials(self.root, choice, guide)

    def test_local_artwork_retry_keeps_scene_and_edits_only_the_rejected_image(self):
        root = self.base / 'retry'
        joint.init(self.manifest, root, self.user_subject)
        brief = dict(selection_mode='user_subject', user_request_quote=self.user_subject,
                     artwork_prompt='一件完整的物品。\n\n' + STYLE)
        joint.write(root/'subject-brief.json', brief)
        first = joint.prepare(root)
        joint.record(root, self.artwork(), first['attempt'])
        correction = '只补全右侧缺失的柄端，保留其余部分。'
        image_hash = joint.sha256(root/'reference-attempt-1.png')
        assessment = self.put('correction.json', dict(image_sha256=image_hash, blind_reading=self.reading(image_hash),
            decision='REVISE', observation='柄端被截断。', correction=correction))
        joint.review_reference(root, assessment)
        joint.write(root/'subject-brief.json', dict(brief, artwork_prompt='换个主体。\n\n' + STYLE))
        with self.assertRaisesRegex(ValueError, 'brief changed'):
            joint.prepare(root)
        joint.write(root/'subject-brief.json', brief)
        retry = joint.prepare(root)
        self.assertEqual(retry['model_operation'], 'edit')
        self.assertEqual(retry['images'], [joint.asset(root/'reference-attempt-1.png')])
        self.assertEqual(Path(retry['prompt']).read_text(), correction)
        self.assertEqual(Path(first['prompt']).read_text(), brief['artwork_prompt'])

    def start_scene(self, mode='agent_selected'):
        root = self.base / mode
        brief = dict(selection_mode=mode, artwork_prompt='一只捏拢的纸扇。\n\n' + STYLE,
                     candidates=['收拢的纸扇', '折起的雨伞'], selected_candidate='收拢的纸扇')
        if mode == 'user_subject':
            brief['user_request_quote'] = self.user_subject
        joint.init(self.manifest, root, brief.get('user_request_quote'))
        joint.write(root / 'subject-brief.json', brief)
        joint.prepare(root)
        joint.record(root, self.artwork(), 1)
        return root, brief

    def assess(self, root, attempt, identified, reader, **changes):
        image_hash = joint.sha256(root / f'reference-attempt-{attempt}.png')
        review = dict(image_sha256=image_hash, blind_reading=self.reading(image_hash, identified, reader),
                      observation='The tip and handle overlap.', decision='ACCEPT' if identified else 'REVISE')
        review.update(changes)
        return joint.review_reference(root, self.put(f'{reader}-{attempt}.json', review))

    def test_reference_acceptance_requires_an_image_bound_independent_reading(self):
        root, _ = self.start_scene()
        for invalid in (None, dict(independent=False, unavailable_reason='no reader'),
                        self.reading('another-image'), dict(self.reading(''), first_impression='')):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.assess(root, 1, True, 'reader', blind_reading=invalid)
        with self.assertRaisesRegex(ValueError, 'did not identify'):
            self.assess(root, 1, False, 'reader', decision='ACCEPT')
        self.assertFalse((root / 'reference-approved.png').exists())
        self.assertEqual(self.assess(root, 1, True, 'reader')['status'], 'READY_FOR_GUIDE')

    def test_readable_correction_uses_fresh_reader_and_keeps_topic(self):
        root, _ = self.start_scene()
        correction = 'Separate the tip from the handle.'
        self.assertEqual(self.assess(root, 1, False, 'one', correction=correction)['status'], 'RETRY_REFERENCE')
        edit = joint.prepare(root)
        self.assertEqual(edit['images'], [joint.asset(root / 'reference-attempt-1.png')])
        self.assertEqual(Path(edit['prompt']).read_text(), correction)
        joint.record(root, self.artwork(), 2)
        with self.assertRaisesRegex(ValueError, 'fresh independent reader'):
            self.assess(root, 2, True, 'one')
        self.assertEqual(self.assess(root, 2, True, 'two')['status'], 'READY_FOR_GUIDE')

    def test_two_misses_require_fresh_text_only_topic_and_its_own_reading(self):
        for mode in ('agent_selected', 'user_subject'):
            with self.subTest(mode=mode):
                root, brief = self.start_scene(mode)
                self.assess(root, 1, False, 'one', correction='Separate the two shapes.')
                joint.prepare(root)
                joint.record(root, self.artwork(), 2)
                self.assertEqual(self.assess(root, 2, False, 'two')['status'], 'RESELECT_SUBJECT')
                with self.assertRaisesRegex(ValueError, 'subject or scene'):
                    joint.prepare(root)
                replacement = dict(brief, artwork_prompt='展开的物件露出几根细骨。\n\n' + STYLE)
                if mode == 'agent_selected':
                    joint.write(root / 'subject-brief.json', replacement)
                    with self.assertRaisesRegex(ValueError, 'different subject'):
                        joint.prepare(root)
                    replacement['selected_candidate'] = brief['candidates'][1]
                else:
                    joint.write(root / 'subject-brief.json', dict(replacement, user_request_quote='another subject'))
                    with self.assertRaisesRegex(ValueError, 'original user request'):
                        joint.prepare(root)
                joint.write(root / 'subject-brief.json', replacement)
                req = joint.prepare(root)
                self.assertEqual((req['model_operation'], req['images']), ('generate', []))
                self.assertEqual(Path(req['prompt']).read_text(), replacement['artwork_prompt'])
                self.assertNotIn('recognition_repair_of', req)
                self.assertFalse((root / 'reference-approved.png').exists())
                joint.record(root, self.artwork(), 3)
                self.assertEqual(self.assess(root, 3, True, 'three')['status'], 'READY_FOR_GUIDE')

    def select_at_quota(self, root, attempt):
        from best_available import select_best
        choice = self.put('quota.json', dict(field='artwork_calls', inspected=True,
            inspected_scales=['thumbnail', 'normal', 'detail'], selection_reason='Strongest silhouette of the available versions.',
            actions=['Use value separation at the handle and recheck the final image.'],
            selected=joint.asset(root / f'reference-attempt-{attempt}.png')))
        return select_best(root, choice)

    def test_quota_restores_earlier_topic_and_advances_even_if_every_reader_missed(self):
        import reference_guides
        root, first = self.start_scene()
        self.assess(root, 1, False, 'one', correction='Open the gap.')
        joint.prepare(root)
        joint.record(root, self.artwork(), 2)
        self.assess(root, 2, False, 'two')
        replacement = dict(first, selected_candidate=first['candidates'][1], artwork_prompt='撑开的雨伞。\n\n' + STYLE)
        joint.write(root / 'subject-brief.json', replacement)
        joint.prepare(root)
        last = self.base / 'replacement.png'
        Image.new('RGB', self.canvas, 'gray').save(last)
        joint.record(root, last, 3)
        correction = 'Separate the umbrella tip from the handle.'
        self.assertEqual(self.assess(root, 3, False, 'three', correction=correction)['status'], 'RETRY_REFERENCE')
        edit = joint.prepare(root)
        self.assertEqual((edit['attempt'], edit['model_operation']), (4, 'edit'))
        self.assertEqual(edit['images'], [joint.asset(root / 'reference-attempt-3.png')])
        self.assertEqual(Path(edit['prompt']).read_text(), correction)
        start_call(root / 'generation-request.json')
        joint.record(root, last, 4)
        self.assertEqual(self.assess(root, 4, False, 'four')['status'], 'SELECT_BEST_AVAILABLE')
        with self.assertRaises(BudgetLimitReached):
            joint.prepare(root)
        choice = self.select_at_quota(root, 2)
        self.assertEqual(choice['status'], 'READY_FOR_GUIDE')
        self.assertEqual(choice['reference_qualification'], 'BUDGET_SELECTED_WITH_ISSUES')
        self.assertIn('A closed fan.', ' '.join(choice['remaining_issues']))
        self.assertEqual(joint.read(root / 'subject-brief.json'), first)
        run = joint.read(root / 'run.json')
        self.assertEqual(run['current_attempt'], 2)
        self.assertEqual(joint.read(root / 'generation-request.json')['attempt'], 2)
        guide = reference_guides.prepare(root, run)
        self.assertEqual(guide['artwork']['sha256'], joint.sha256(root / 'reference-attempt-2.png'))
        self.finish_with_materials(root, choice, guide)

    def finish_with_materials(self, root, choice, guide):
        import reference_guides

        self.root = root
        reference_guides.record(root, joint.load(root)[1], self.guide_edit(guide), 1)
        reference_guides.review(root, joint.load(root)[1], self.put('guide-review.json', self.guide_review()))
        plan = self.import_geometry(expected_status='AWAITING_V2_MASK_REVIEW')
        self.finish_reviewed_geometry(root, choice, guide, plan)

    def finish_reviewed_geometry(self, root, choice, guide, plan, *, delivery_canvas=None, reframe=False):
        review_geometry(root, joint.load(root)[1], self.put('masks.json', dict(
            piece_plan_sha256=joint.sha256(plan), decision='ACCEPT',
            thin_structures={'rim': dict(mode='separate', front=[402, 302, 1], side=[458, 302, 2],
                                         observation='The exposed right face reaches the lower joint.')},
            reference_overlay='Both regions align with the drawn seam.', stacked_masks='Both ends remain visible.')))
        from material_sources import extend_sources
        if 'subject_original' in joint.read(root / 'generation-request.json'):
            source_id = joint.read(root / 'subject-brief.json')['reference_image']['source_id']
            with self.assertRaisesRegex(ValueError, 'outside the authorized material sources'):
                extend_sources(root, self.put('subject-crop.json', [dict(id='subject-only', source_id=source_id,
                    bbox=[0, 0, 1, 1], purpose='This image must stay a reference.')]), self.base / 'subject-crops')
        extend_sources(root, self.put('crop.json', [dict(id='sheet', source_id='sheet', bbox=[0, 0, 1, 1],
            purpose='Match both fixture planes to their printed source.')]), self.base / 'sources')
        roles = joint.read(self.search_roles())
        roles['material_groups'] = dict(planes=dict(piece_ids=['1','2'], accent_piece_ids=['1'],
            primary_source_crop_ids=['sheet'],reason='A common light from the left.'))
        trial = joint.search(root, plan, self.base/'search', self.put('grouped.json',roles))
        self.assertTrue(Path(trial['trial_board']['path']).is_file())
        self.assertNotIn('material_lock',joint.read(root/'run.json'))
        ids = joint.read(trial['allocation_precheck']['path'])['candidate_ids']
        decisions = self.put('pieces.json', dict(report_sha256=joint.sha256(trial['report']), reviewer='fixture',
            native_size_inspected=True, decision='SELECT', pieces={k: dict(candidate_id=v,
            evidence='The source grain follows the paper.') for k, v in ids.items()}))
        with self.assertRaisesRegex(ValueError, 'thin_structures rim'):
            joint.choose_materials(root, trial['report'], decisions, self.base / 'chosen')
        joint.write(decisions, dict(joint.read(decisions), thin_structures={
            'rim': dict(status='pass', observation='The right trial cut holds a darker band beside the front.')}))
        chosen = reviewed_choice(root, trial['report'], decisions, self.base / 'chosen')
        version = Path(joint.assemble(root, chosen['piece_plan'])['version'])
        if delivery_canvas:
            with Image.open(version / 'final-collage.png') as final_image:
                self.assertEqual(final_image.size, delivery_canvas)
        if reframe:
            original = joint.read(version / 'layers.json')
            self.assertEqual(original['placement']['working_canvas'], list(self.canvas))
            revised = Path(self.command('reframe', '--scale', .75, '--offset', 12, -24)['version'])
            layers = joint.read(revised / 'layers.json')
            self.assertEqual(layers['layers'], original['layers'])
            self.assertEqual(layers['placement']['scale'], .75)
            self.assertEqual(layers['canvas'], list(delivery_canvas))
            with Image.open(revised / 'subject-no-shadow.png') as subject:
                left, top, right, bottom = subject.getchannel('A').getbbox()
                self.assertAlmostEqual((left + right) / 2, delivery_canvas[0] / 2 + 12, delta=2)
                self.assertAlmostEqual((top + bottom) / 2, delivery_canvas[1] / 2 - 24, delta=2)
            from source_return import collect
            data, audit = collect(revised, self.base / 'reframed-page')
            self.assertEqual(data['canvas'], list(delivery_canvas))
            self.assertEqual(data['placement']['scale'], .75)
            self.assertTrue(all(row['affine_round_trip_error'] < 1e-6 for row in audit['mapping']))
            self.assertEqual(joint.read(version / 'layers.json'), original)
            changed_orientation = self.command('reframe', '--orientation', 'landscape', '--scale', .75)
            self.assertEqual(changed_orientation['canvas'], [1536, 1024])
            self.assertEqual(changed_orientation['placement']['working_canvas'], list(self.canvas))
            version = Path(changed_orientation['version'])
        final_hash = joint.sha256(version / 'final-collage.png')
        final = self.put('final.json', dict(version=str(version), image_sha256=final_hash,
            layers_sha256=joint.sha256(version / 'layers.json'), blind_reading=self.reading(final_hash),
            reference_issue_resolution=[dict(issue=x, status='resolved', observation='The handle separates in the final cuts.')
                                        for x in choice['remaining_issues']],
            checks={k: dict(status='pass', observation='Fixture source planes and seam checked.')
                    for k in FINAL_CHECKS},
            comparison=dict(reference_sha256=guide['artwork']['sha256'], inspected_scales=['thumbnail', 'delivery', 'detail'],
                            observation='Both source planes preserve the selected reference seam.'),
            decision='ACCEPT', select_as_best=True, selection_reason='Both fixture cuts remain visible.'))
        with self.assertRaisesRegex(ValueError, 'thin_structures rim'):
            joint.finish(root, final)
        joint.write(final, dict(joint.read(final), thin_structures={
            'rim': dict(status='pass', observation='Right plane remains distinct and joins the lower rim.')}))
        delivery = joint.finish(root, final)
        self.assertEqual(delivery['status'], 'PASS')
        self.assertEqual(delivery['final_image']['sha256'], final_hash)

    def test_provider_failure_preserves_recognition_edit_and_quota_allows_a_miss(self):
        root, _ = self.start_scene()
        self.assess(root, 1, False, 'one', correction='Expose the handle.')
        edit = joint.prepare(root)
        failure = self.put('error.json', dict(model_call_started=True, error='provider'))
        joint.record_failure(root, failure, 2)
        joint.prepare(root)
        self.assertEqual(joint.record_failure(root, failure, 3)['status'], 'RETRY_REFERENCE')
        retry = joint.prepare(root)
        self.assertEqual(retry['images'], edit['images'])
        self.assertEqual(retry['recognition_repair_of'], edit['recognition_repair_of'])
        joint.record(root, self.artwork(), 4)
        self.assertEqual(self.assess(root, 4, False, 'two')['status'], 'SELECT_BEST_AVAILABLE')
        self.assertEqual(joint.read(root / 'run.json')['budget_resume_status'], 'RESELECT_SUBJECT')
        self.assertEqual(self.select_at_quota(root, 1)['status'], 'READY_FOR_GUIDE')
        self.assertEqual(joint.read(root / 'run.json')['current_attempt'], 1)

    def test_masks_require_both_visual_observations(self):
        plan = self.put('plan.json', {})
        candidate = joint.asset(plan)
        run = dict(status='AWAITING_V2_MASK_REVIEW', geometry_candidate=candidate)
        for missing in ('reference_overlay', 'stacked_masks'):
            review = dict(piece_plan_sha256=candidate['sha256'], decision='ACCEPT',
                          reference_overlay='细脚的外沿连贯。', stacked_masks='叠放后圈心露底。')
            del review[missing]
            with self.assertRaisesRegex(ValueError, missing):
                review_geometry(self.root, run, self.put('mask-review.json', review))
        with self.assertRaisesRegex(ValueError, 'unchanged reviewed geometry'):
            check_geometry(dict(artwork_route='album-v2'), {}, plan)
        with self.assertRaisesRegex(ValueError, 'ordered underlap'):
            check_geometry(dict(artwork_route='album-v2'), dict(refine_seams=True), plan, production=True)

    def test_blind_reader_misidentification_returns_to_material_repair(self):
        reading = dict(image_sha256='same-image', independent=True, identified_as_intended=False,
                       first_impression='像扇子。', uncertainty='柄端看不清。')
        review = dict(image_sha256='same-image', blind_reading=reading, decision='REVISE')
        check_reading(review)
        for decision in ('ACCEPT', 'ACCEPT_WITH_ISSUES'):
            with self.assertRaisesRegex(ValueError, 'repair and read again'):
                check_reading(dict(review, decision=decision))
        with self.assertRaisesRegex(ValueError, 'bind the visual reading'):
            check_reading(dict(review, image_sha256='later-image'))
