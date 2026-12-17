"""Automatic allocation and local reuse through the real geometry/material route."""
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import case_budget
import joint_workflow as j
import material_candidates as candidates
from material_selection import plan_materials
from current_fixture import reviewed_choice, trial_reply, CurrentRunFixture
from source_workflow import resolve_source


class IncrementalAllocationTests(CurrentRunFixture, unittest.TestCase):
    recording = 'full'

    def setUp(self):
        super().setUp()
        with contextlib.redirect_stdout(io.StringIO()):
            self.plan, self.roles = self.ready_for_materials()
        self.initial = self.base/'geometry-built/material-precheck/material-search.json'

    def search(self, name='search', plan=None, roles=None):
        with contextlib.redirect_stdout(io.StringIO()):
            return j.search(self.root, plan or self.plan, self.base/name, roles or self.roles)

    def selected_plan(self):
        report = j.read(self.initial)
        allocation = j.read(report['allocation_precheck']['path'])
        self.assertEqual(set(allocation['candidate_ids']), {'1', '2'})
        decisions = self.put('selected.json', dict(report_sha256=j.sha256(self.initial),
            reviewer='fixture', native_size_inspected=True, decision='SELECT',
            pieces={key: dict(candidate_id=cid, evidence='Native fixture marks inspected.')
                    for key, cid in allocation['candidate_ids'].items()}))
        return reviewed_choice(self.root, self.initial, decisions, self.base/'chosen')['piece_plan']

    def test_geometry_import_performs_precheck_and_default_planning_reuses_it(self):
        self.assertTrue(self.initial.is_file())
        report = j.read(self.initial)
        allocation = j.read(report['allocation_precheck']['path'])
        self.assertEqual(allocation['status'], 'NEEDS_VISUAL_REVIEW')
        self.assertEqual(set(allocation['candidate_ids']), {'1', '2'})
        self.assertNotIn('material_candidate_review', j.read(self.plan))
        with patch('material_planning.plan_candidates', side_effect=AssertionError('precheck was recomputed')), \
             patch('material_selection.index_sources', side_effect=AssertionError('source index rebuilt')), \
             patch('material_selection._geometry', side_effect=AssertionError('geometry rebuilt')), \
             patch('material_selection.Image.open', side_effect=AssertionError('image decoded')):
            result = plan_materials(self.root, self.initial, self.base/'reuse-plan')
        self.assertTrue(result['reused_precheck'])
        self.assertEqual(result['status'], 'NEEDS_VISUAL_REVIEW')

    def test_default_search_reuses_candidates_without_another_quota_charge(self):
        import material_cache
        before = case_budget.snapshot(j.read(self.root/'run.json'))['material_searches']['used']
        arrays=[];binding=material_cache.piece_binding;opened=Image.open
        def bind(**kwargs):
            arrays.append(kwargs['reference'])
            return binding(**kwargs)
        def open_image(path,*args,**kwargs):
            if str(path).endswith(('-raw.png','-graded.png')):
                raise AssertionError('cached candidate image decoded')
            return opened(path,*args,**kwargs)
        with patch.object(candidates, 'search_candidates', wraps=candidates.search_candidates) as searched, \
             patch('material_selection.ImageDraw.Draw', side_effect=AssertionError('context image redrawn')), \
             patch('guide_spec.guide_lines',side_effect=AssertionError('cached guide detected')), \
             patch.object(material_cache,'piece_binding',side_effect=bind), \
             patch.object(Image,'open',side_effect=open_image):
            result = self.search()
        self.assertEqual(searched.call_count, 0)
        self.assertEqual(result['cache_hits'], 2)
        self.assertEqual(len(arrays),2)
        self.assertIsInstance(arrays[0],np.ndarray)
        self.assertIs(arrays[0],arrays[1])
        self.assertEqual(case_budget.snapshot(j.read(self.root/'run.json'))['material_searches']['used'], before)
        original=j.read(self.initial);cached=j.read(result['report'])
        old_preview = j.read(original['selection_preview']['path'])
        new_preview = j.read(cached['selection_preview']['path'])
        self.assertEqual(new_preview['canvas_image'], old_preview['canvas_image'])
        self.assertEqual(set(new_preview['canvas_binding']['pieces']), {'1', '2'})
        with Image.open(new_preview['canvas_image']['path']) as image:
            self.assertEqual(image.size, tuple(new_preview['canvas_binding']['canvas']))
            for key, row in new_preview['canvas_binding']['pieces'].items():
                left, top, right, bottom = row['box']
                # Fixture papers have occupied centres away from finishing edges.
                with Image.open(new_preview['pieces'][key]['evidence']['graded']['path']) as graded:
                    x, y = (right-left)//2, (bottom-top)//2
                    self.assertEqual(image.getpixel((left+x, top+y)), graded.getpixel((x, y)))

        for key in original['proposals']:
            self.assertEqual(j.read(original['proposals'][key]['path'])['candidates'],
                             j.read(cached['proposals'][key]['path'])['candidates'])
        allocation=j.read(cached['allocation_precheck']['path'])['candidate_ids']
        expected=[]
        for key,cid in allocation.items():
            candidate=next(row for row in j.read(cached['proposals'][key]['path'])['candidates'] if row['id']==cid)
            expected.extend(candidate['evidence'][name]['path'] for name in ('raw','graded'))
        decodes=[]
        def selected_open(path,*args,**kwargs):
            if str(path).endswith(('-raw.png','-graded.png')):decodes.append(str(path))
            return opened(path,*args,**kwargs)
        decision=self.put('cached-decision.json',dict(report_sha256=j.sha256(result['report']),
            reviewer='fixture',native_size_inspected=True,decision='SELECT',pieces={key:dict(
                candidate_id=cid,evidence='Inspected cached native evidence.') for key,cid in allocation.items()}))
        with patch.object(Image,'open',side_effect=selected_open):
            pending=j.choose_materials(self.root,result['report'],decision,self.base/'cached-chosen')
        self.assertEqual(sorted(decodes),sorted(expected))
        decodes.clear()
        j.review_trial(self.root, self.put('critique.json', trial_reply(pending)), 'fixture-critic')
        with patch.object(Image,'open',side_effect=selected_open):
            selected=j.choose_materials(self.root,result['report'],decision,self.base/'cached-chosen')
        self.assertEqual(selected['status'],'READY_FOR_ASSEMBLY')
        self.assertEqual(sorted(decodes),sorted(expected))

    def test_assembly_decodes_shared_source_once_and_samples_without_mutation(self):
        import assembly_core
        import material_evidence
        chosen=self.selected_plan()
        source_records=j.read(j.read(chosen)['source_records']['path'])
        source_path=Path(next(iter(source_records.values()))['path']).resolve()
        render=assembly_core._render_pieces;evidence=material_evidence.prepare
        opened=Image.open;source_opens=[]
        def open_image(path,*args,**kwargs):
            if isinstance(path,(str,Path)) and Path(path).resolve()==source_path:
                source_opens.append(path)
            return opened(path,*args,**kwargs)
        def shared_render(*args,**kwargs):
            images=args[6];first=next(iter(images.values()))
            self.assertEqual(len(images),2)
            self.assertTrue(all(image is first for image in images.values()))
            self.assertEqual(len(source_opens),1)
            before=first.tobytes()
            result=render(*args,**kwargs)
            self.assertEqual(first.tobytes(),before)
            return result
        def evidence_copies(*args,**kwargs):
            pool=kwargs['image_pool'];before={path:image.tobytes() for path,image in pool.items()}
            result=evidence(*args,**kwargs)
            self.assertEqual(before,{path:image.tobytes() for path,image in pool.items()})
            return result
        with patch.object(Image,'open',side_effect=open_image), \
             patch.object(assembly_core,'_render_pieces',side_effect=shared_render) as rendered, \
             patch.object(material_evidence,'prepare',side_effect=evidence_copies) as prepared:
            result=j.assemble(self.root,chosen)
        self.assertEqual(rendered.call_count,1)
        self.assertEqual(prepared.call_count,1)
        self.assertEqual(len(source_opens),1)
        self.assertTrue((Path(result['version'])/'final-collage.png').is_file())
        # Standalone evidence generation also decodes one shared source once,
        # and produces the same sheets as the assembly's shared-image path.
        source_opens.clear()
        doc=j.read(Path(result['version'])/'layers.json')
        with patch.object(Image,'open',side_effect=open_image):
            rebuilt=evidence(doc,self.base/'standalone-evidence')
        self.assertEqual(len(source_opens),1)
        original=j.read(Path(result['version'])/'source-evidence/index.json')
        for key,row in rebuilt['pieces'].items():
            self.assertEqual(row['sheet_sha256'],original['pieces'][key]['sheet_sha256'])
            self.assertEqual(row['fingerprint'],original['pieces'][key]['fingerprint'])

    def test_direct_api_search_records_timing_once_and_nested_cli_scope_does_not_duplicate_it(self):
        from workflow_metrics import collect
        log=self.root/'performance.jsonl'
        before=len(log.read_text().splitlines())
        self.search('direct-timed')
        rows=[json.loads(line) for line in log.read_text().splitlines()[before:]]
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['command'],'search-materials')
        self.assertIn('search_allocation',rows[0]['seconds'])
        before=len(log.read_text().splitlines())
        with collect('search-materials',self.root):
            self.search('nested-timed')
        self.assertEqual(len(log.read_text().splitlines())-before,1)

    def test_reason_only_role_edit_reuses_candidates_and_preserves_current_explanation(self):
        roles=j.read(self.roles)
        roles['pieces']['1']['reason']='Clarifies the same material intent without changing computation.'
        path=self.put('reason-only-roles.json',roles)
        with patch.object(candidates,'search_candidates',wraps=candidates.search_candidates) as searched:
            result=self.search('reason-only',roles=path)
        self.assertEqual(searched.call_count,0)
        record=j.read(j.read(result['report'])['proposals']['1']['path'])
        self.assertEqual(record['role']['reason'],roles['pieces']['1']['reason'])
        self.assertEqual(record['candidates'][0]['role']['reason'],roles['pieces']['1']['reason'])

    def test_standard_search_repairs_shared_positions_without_external_scripts(self):
        roles=j.read(self.roles)
        for role in roles['pieces'].values():
            role['candidate_positions']=[dict(source_crop_id='sheet',scale=1.,rotation_degrees=0.,x=32.,y=32.)]
        roles['stock_packing']=dict(seconds=3.,trials_per_piece=4)
        import guide_spec
        with patch.object(guide_spec,'guide_lines',wraps=guide_spec.guide_lines) as detected:
            result=self.search('stock-repair',roles=self.put('shared-position-roles.json',roles))
        self.assertEqual(detected.call_count,1)
        self.assertEqual(result['status'],'AWAITING_MATERIAL_SELECTION')
        packing=j.read(result['stock_packing']['path'])
        self.assertEqual(packing['initial_candidate_precheck']['solution_count'],0)
        self.assertEqual(packing['status'],'COMPLETE_PROPOSAL')
        report=j.read(result['report'])
        allocation=j.read(report['allocation_precheck']['path'])
        self.assertEqual(set(allocation['candidate_ids']),{'1','2'})
        decisions=self.put('stock-selection.json',dict(report_sha256=j.sha256(result['report']),
            reviewer='fixture',native_size_inspected=True,decision='SELECT',pieces={key:dict(candidate_id=cid,
                evidence='Repaired native stock inspected at delivery size.') for key,cid in allocation['candidate_ids'].items()}))
        chosen=reviewed_choice(self.root,result['report'],decisions,self.base/'stock-chosen')
        self.assertEqual(chosen['status'],'READY_FOR_ASSEMBLY')
        rendered=j.assemble(self.root,chosen['piece_plan'])
        self.assertTrue((Path(rendered['version'])/'final-collage.png').is_file())
        timings=[json.loads(line) for line in (self.root/'performance.jsonl').read_text().splitlines()]
        assembly=[row for row in timings if row.get('command')=='assemble']
        self.assertEqual(len(assembly),1)
        self.assertGreater(assembly[0]['seconds']['assembly_checks'],0.)
        with patch.object(candidates,'search_candidates',side_effect=AssertionError('repaired candidates were searched again')):
            cached=self.search('stock-repair-cached',roles=self.put('cached-shared-roles.json',
                {key:value for key,value in roles.items() if key!='stock_packing'}))
        self.assertEqual(cached['status'],'AWAITING_MATERIAL_SELECTION')
        self.assertEqual(cached['searched_piece_count'],0)
        self.assertEqual(cached['cache_hits'],2)

    def test_cached_stock_repairs_bind_candidate_ids_to_the_actual_cut(self):
        from material_planning import plan_candidates

        roles = j.read(self.roles)
        roles['stock_packing'] = {'seconds': 3.}
        path = self.put('forced-stock-repair-roles.json', roles)

        def retry_stock(key, x):
            def expand(jobs, index, evaluate_position, *, existing, **kwargs):
                found, = evaluate_position(key, dict(source_crop_id='sheet', scale=1.,
                    rotation_degrees=0., x=x, y=64.))
                return {'added': {key: found}, 'selected': {},
                        'report': {'status': 'INCOMPLETE', 'unresolved_piece_ids': [key]}}
            return expand

        def repair(label, x):
            def require_stock_repair(pool, **kwargs):
                return {**plan_candidates(pool, **kwargs), 'selected': {}, 'alternatives': []}
            with patch('material_planning.plan_candidates', side_effect=require_stock_repair), \
                    patch('stock_packing.expand_stock', side_effect=retry_stock('1', x)):
                result = self.search(label, roles=path)
            report = j.read(result['report'])
            return j.read(report['proposals']['1']['path'])

        first = repair('repack-first', 64.)
        second = repair('repack-second', 106.)
        repeated = repair('repack-repeat', 106.)
        self.assertTrue(second['diagnostics']['cache_hit'])
        self.assertEqual(first['diagnostics']['packing_evaluations'], 1)
        self.assertEqual(second['diagnostics']['packing_evaluations'], 1)
        cut_a, cut_b = first['raw_candidates'][-1], second['raw_candidates'][-1]
        self.assertNotEqual(cut_a['source_from_local_affine'], cut_b['source_from_local_affine'])
        self.assertNotEqual(cut_a['id'], cut_b['id'])
        self.assertEqual(len(second['raw_candidates']), len(first['raw_candidates']) + 1)
        def retained_cuts(record):
            return {row['id']: (row['source_from_local_affine'], row['evidence']['raw'])
                    for row in record['raw_candidates']}
        self.assertEqual(retained_cuts(repeated), retained_cuts(second))
        for cut in (cut_a, cut_b):
            self.assertEqual(j.sha256(cut['evidence']['raw']['path']), cut['evidence']['raw']['sha256'])
        with self.assertRaisesRegex(ValueError, 'duplicate material candidate ID'):
            candidates.index_candidate_ids([cut_a, {**cut_b, 'id': cut_a['id']}])

    def test_locked_reason_only_change_does_not_require_unlocking_or_resampling(self):
        plan=self.selected_plan()
        roles=j.read(self.roles);roles['locked_piece_ids']=['1']
        roles['pieces']['1']['reason']='Same fixed cut, clearer explanation.'
        with patch.object(candidates,'search_candidates',side_effect=AssertionError('unchanged fixed material resampled')):
            result=self.search('locked-reason-only',plan=plan,roles=self.put('locked-reason-roles.json',roles))
        self.assertEqual(result['status'],'AWAITING_MATERIAL_SELECTION')

    def test_reference_change_cannot_replace_a_locked_reference(self):
        path = self.root/'reference-approved.png'
        with Image.open(path) as opened:
            image = opened.convert('RGB')
        image.putpixel((400, 280), (20, 60, 80)); image.save(path)
        plan = j.read(self.plan); plan['reference'] = j.asset(path)
        revised = self.put('locally-changed-plan.json', plan)
        with self.assertRaisesRegex(ValueError, 'reviewed geometry|reference .*changed|reference differs'):
            self.search('local-change', plan=revised)

    def test_locking_one_piece_does_not_invalidate_other_piece_candidates(self):
        plan = self.selected_plan()
        roles = j.read(self.roles); roles['locked_piece_ids'] = ['1']
        locked = self.put('locked-roles.json', roles)
        with patch.object(candidates, 'search_candidates', wraps=candidates.search_candidates) as searched:
            result = self.search('lock-change', plan=plan, roles=locked)
        self.assertEqual(searched.call_count, 0)
        self.assertEqual(result['cache_hits'], 1)
        report = j.read(result['report'])
        self.assertEqual(report['locked_piece_ids'], ['1'])
        self.assertEqual(j.read(report['allocation_precheck']['path'])['status'], 'NEEDS_VISUAL_REVIEW')

    def test_moving_a_locked_cut_reuses_other_raw_candidates_with_current_occupancy(self):
        plan = self.selected_plan()
        report = j.read(self.initial)
        allocation = j.read(report['allocation_precheck']['path'])['candidate_ids']
        pool = {key: j.read(row['path'])['candidates'] for key, row in report['proposals'].items()}
        second = next(c for c in pool['2'] if c['id'] == allocation['2'])
        def disjoint(first, second):
            a,b,c,d = first['native_sample_bbox']; e,f,g,h = second['native_sample_bbox']
            return c<=e or g<=a or d<=f or h<=b
        alternate = next(c for c in pool['1'] if c['id'] != allocation['1'] and disjoint(c, second))
        roles = j.read(self.roles); roles['locked_piece_ids'] = ['1']
        locked = self.put('locked-roles.json', roles)
        self.search('before-lock-move', plan=plan, roles=locked)
        decisions = self.put('moved-cut-selection.json', dict(report_sha256=j.sha256(self.initial),
            reviewer='fixture', native_size_inspected=True, decision='SELECT',
            pieces={'1':dict(candidate_id=alternate['id'],evidence='Alternative native patch inspected.'),
                    '2':dict(candidate_id=second['id'],evidence='Unaffected native patch retained.')}))
        moved = reviewed_choice(self.root, self.initial, decisions, self.base/'moved-selected')['piece_plan']
        with patch.object(candidates, 'search_candidates', wraps=candidates.search_candidates) as searched:
            result = self.search('after-lock-move', plan=moved, roles=locked)
        self.assertEqual(searched.call_count, 0)
        self.assertEqual(result['cache_hits'], 1)
        current = j.read(result['report'])
        self.assertEqual(j.read(current['proposals']['1']['path'])['candidates'][0]['id'], alternate['id'])

    def test_cached_planning_rejects_changed_current_reference_and_actual_source(self):
        path = self.root/'reference-approved.png'
        original = path.read_bytes()
        with Image.open(path) as opened:
            image = opened.convert('RGB')
        image.putpixel((400, 280), (1, 2, 3)); image.save(path)
        with self.assertRaisesRegex(ValueError, 'reference'):
            plan_materials(self.root, self.initial, self.base/'changed-reference')
        path.write_bytes(original)
        manifest_path = j.read(self.root/'run.json')['material_manifest']
        manifest = j.read(manifest_path)
        original_path = resolve_source(manifest['source_images'][0], manifest_path, manifest)
        with Image.open(original_path) as opened:
            image = opened.convert('RGB')
        image.putpixel((10, 10), (0, 0, 0)); image.save(original_path)
        with self.assertRaisesRegex(ValueError, 'source|hash'):
            plan_materials(self.root, self.initial, self.base/'changed-source')

    def test_cached_planning_rejects_changed_hidden_underlap_mask(self):
        plan = j.read(self.plan)
        path = Path(plan['pieces'][0]['full_mask'])
        with Image.open(path) as opened:
            image = opened.convert('L')
        image.putpixel((390, 280), 0); image.save(path)
        with self.assertRaisesRegex(ValueError, 'mask|geometry|changed'):
            plan_materials(self.root, self.initial, self.base/'changed-full-mask')

    def test_cached_allocation_cannot_be_attached_to_another_search_with_same_ids(self):
        later = self.search('later-search')
        report = j.read(self.initial)
        report['allocation_precheck'] = later['allocation_precheck']
        misbound = self.put('wrong-precheck-binding.json', report)
        with self.assertRaisesRegex(ValueError, 'precheck|binding|search|changed'):
            plan_materials(self.root, misbound, self.base/'wrong-precheck')

    def test_tampered_cached_evidence_never_becomes_a_new_visual_approval(self):
        report = j.read(self.initial)
        proposal = j.read(report['proposals']['1']['path'])
        raw = Path(proposal['raw_candidates'][0]['evidence']['raw']['path'])
        with raw.open('ab') as stream:
            stream.write(b'changed')
        with self.assertRaisesRegex(ValueError, 'changed'):
            self.search('tampered')
        self.assertNotEqual(j.read(self.root/'run.json')['status'], 'READY_FOR_ASSEMBLY')

    def test_changed_candidate_json_cannot_be_laundered_as_a_verified_cache_hit(self):
        report = j.read(self.initial)
        path = Path(report['proposals']['1']['path'])
        proposal = j.read(path)
        proposal['raw_candidates'][0]['source_from_local_affine'][2] += 1
        j.write(path, proposal)
        with self.assertRaisesRegex(ValueError, 'proposal record changed'):
            self.search('changed-proposal')


if __name__ == '__main__':
    unittest.main()
