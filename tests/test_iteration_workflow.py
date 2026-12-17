"""Observable continuation, shared budgets and unqualified real renders; no API calls."""
import contextlib
import io
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from current_fixture import reviewed_choice, CurrentRunFixture, FINAL_CHECKS
import test_v16_workflow as workflow_fixtures
import joint_workflow as j
import reference_guides as g
import iteration_workflow as it
import case_budget as budget


class RoundTests(CurrentRunFixture, unittest.TestCase):
    recording = 'full'

    def approve_art(self):
        return self.approve_artwork()

    def test_default_new_run_has_shared_art_guide_and_assembly_budgets(self):
        out = self.base/'new-default'
        r = j.init(self.base/'manifest.json', out, backend='chatgpt-imagegen')
        self.assertNotIn('iteration_policy_version', r)
        self.assertEqual(r['recording_mode'], 'compact')
        self.assertFalse((out/'learning').exists())
        self.assertEqual(r['case_budget'],budget.DEFAULTS)
        self.assertNotEqual(r['case_id'],j.read(self.root/'run.json')['case_id'])

    def test_four_failed_art_calls_exhaust_budget_and_keep_exact_inputs(self):
        fail = self.put('fail.json', {'model_call_started':True,'error':'synthetic provider failure'})
        for attempt in range(1,5):
            req = j.prepare(self.root)
            before = Path(req['prompt']).read_bytes()
            self.assertEqual(req['attempt'], attempt)
            self.assertEqual(j.record_failure(self.root, fail, attempt)['status'], 'RETRY_REFERENCE' if attempt<4 else 'SELECT_BEST_AVAILABLE')
            self.assertEqual(Path(req['prompt']).read_bytes(), before)
        self.assertEqual(len(j.read(self.root/'generation-record.json')['attempts']),4)
        with self.assertRaisesRegex(ValueError,'budget exhausted'):j.prepare(self.root)

    def test_two_guide_failures_exhaust_only_the_guide_budget(self):
        self.approve_art()
        fail = self.put('fail.json', {'model_call_started':True,'error':'synthetic guide failure'})
        for attempt in range(1,3):
            root, run = j.load(self.root)
            g.prepare(root,run)
            result = g.record(root,j.read(root/'run.json'),None,attempt,fail)
            self.assertEqual(result['status'],'RETRY_GUIDE' if attempt<2 else 'SELECT_BEST_AVAILABLE')
        self.assertEqual(len(j.read(self.root/'generation-record.json')['attempts']),1)


class DiagnosticTests(workflow_fixtures.V16WorkflowTests):
    """Diagnostic and imperfect assemblies on a real current-route run."""

    def test_real_unapproved_assembly_is_saved_but_cannot_be_certified(self):
        result=self.search()
        with contextlib.redirect_stderr(io.StringIO()):
            rendered=it.assemble_diagnostic(self.p,result['report'],self.base/'diagnostic')
        self.assertEqual(rendered['status'],'DIAGNOSTIC_UNVERIFIED')
        out=Path(rendered['version'])
        self.assertTrue((out/'final-collage.png').is_file())
        validation=j.read(out/'validation.json')
        self.assertTrue(validation['exact_layer_recomposition'])
        self.assertTrue(validation['v6_execution_records'])
        self.assertEqual(j.read(out/'result-availability.json')['qualification_status'],'FAIL')
        record=j.read(out/'diagnostic-candidates.json')
        self.assertEqual(record['status'],'DIAGNOSTIC_UNVERIFIED')
        self.assertNotIn('selection_decision',record)
        self.assertIsNone(j.read(self.p/'run.json')['best_valid_version'])
        self.assertFalse((self.p/'delivery-manifest.json').exists())
        with self.assertRaises(ValueError):
            j.finish(self.p,self.put('fake-accept.json',{'version':str(out)}))

    def test_missing_real_material_keeps_art_and_requests_material_repair(self):
        result=self.search();report=j.read(result['report'])
        row=Path(report['proposals']['1']['path']);data=j.read(row);data['candidates']=[];j.write(row,data)
        report['proposals']['1']=j.asset(row);j.write(Path(result['report']),report)
        before=(self.p/'reference-approved.png').read_bytes()
        rendered=it.assemble_diagnostic(self.p,result['report'],self.base/'missing')
        self.assertEqual(rendered['status'],'NEEDS_MATERIAL_REVISION')
        self.assertEqual((self.p/'reference-approved.png').read_bytes(),before)
        self.assertFalse((self.p/'missing/final-collage.png').exists())
        self.assertEqual(rendered['image']['sha256'],j.sha256(self.p/'reference-approved.png'))

    def test_budgeted_fine_versions_and_imperfect_acceptance_require_local_repair(self):
        result=self.search();chosen=reviewed_choice(self.p,result['report'],self.decisions(result),self.base/'chosen')
        with contextlib.redirect_stderr(io.StringIO()):
            for _ in range(3):rendered=j.assemble(self.p,chosen['piece_plan'])
        out=Path(rendered['version']);self.assertEqual(out.name,'v03')
        with self.assertRaisesRegex(ValueError,'assemblies budget exhausted'):
            j.assemble(self.p,chosen['piece_plan'])
        self.assertFalse((self.p/'versions/v04').exists())
        review={'version':str(out),'image_sha256':j.sha256(out/'final-collage.png'),
            'layers_sha256':j.sha256(out/'layers.json'),'decision':'ACCEPT_WITH_ISSUES',
            'select_as_best':True,'selection_reason':'Only fixture; retain the imperfect result for repair.',
            'remaining_issues':['Front plane motif remains too busy.'],
            'checks':{k:{'status':'pass','observation':'Two actual joined fixture planes inspected.'}
                      for k in FINAL_CHECKS},
            'comparison':{'reference_sha256':j.sha256(self.p/'reference-approved.png'),
                'inspected_scales':['thumbnail','delivery','detail'],'observation':'Actual fixture compared.'}}
        review['checks']['overall']['status']='uncertain'
        review['blind_reading'] = self.reading(review['image_sha256'])
        done=j.finish(self.p,self.put('review.json',review))
        self.assertEqual(done['status'],'NEEDS_FINE_REVISION')
        self.assertEqual(j.read(out/'status.json')['status'],'COMPLETED_WITH_ISSUES')
        self.assertEqual(j.read(self.p/'run.json')['status'],'NEEDS_FINE_REVISION')
        self.assertTrue((self.p/'delivery-manifest.json').exists())


class SharedSheetDiagnosticTests(DiagnosticTests):
    shared_sheet = '1'

    def test_stock_conflicts_checkpoint_and_render_without_fake_approval(self):
        import assembly_core as core
        import material_candidates as mc
        import numpy as np
        from PIL import Image
        from material_selection import plan_materials
        # Both papers are assigned to sheet '1' in the original design (shared_sheet).
        result=self.search();report=j.read(result['report'])
        plan=j.read(report['inputs']['piece_plan']['path'])
        ref=Image.open(report['inputs']['reference']['path']).convert('RGB')
        preset=j.read(report['inputs']['preset']['path'])
        sources=mc.index_sources(j.read(report['inputs']['source_ledger']['path']),require_resolution_metadata=True)
        pieces,_,visible,full=core._geometry(self.p,plan,ref,preset)
        margin=max(1,round(preset['geometry']['asset_margin_px']*plan['spatial_scale']))
        candidates={};footprints={}
        for piece in pieces:
            k=str(piece['id']);ys,xs=np.where(full[k]);a=max(0,int(xs.min())-margin);b=max(0,int(ys.min())-margin)
            c=min(ref.width,int(xs.max())+margin+1);d=min(ref.height,int(ys.max())+margin+1)
            candidates[k]=j.read(report['proposals'][k]['path'])['candidates']
            for row in candidates[k]:
                footprints[row['id']]=mc.conservative_footprint(sources[row['source_crop_id']],full[k][b:d,a:c],row['source_from_local_affine'],row['sampling_algorithm'])
        pair=next((a,b) for a in candidates['1'] for b in candidates['2'] if mc.footprints_overlap(footprints[a['id']],footprints[b['id']]))
        for key,candidate in zip(('1','2'),pair):
            path=Path(report['proposals'][key]['path']);data=j.read(path);data['candidates']=[candidate];j.write(path,data);report['proposals'][key]=j.asset(path)
        j.write(Path(result['report']),report)
        proposed=plan_materials(self.p,result['report'],self.base/'conflicting-plan',seconds=.1)
        self.assertFalse(j.read(proposed['report'])['candidate_ids'])
        self.assertEqual(j.read(self.p/'run.json')['status'],'NEEDS_MATERIAL_REVISION')
        with contextlib.redirect_stderr(io.StringIO()):
            rendered=it.assemble_diagnostic(self.p,result['report'],self.base/'conflicting-image')
        self.assertTrue(j.read(Path(rendered['version'])/'validation.json')['source_issues'])
        self.assertEqual(rendered['qualification_status'],'FAIL')
        self.assertTrue(Path(rendered['final']).is_file())
        self.assertFalse((self.p/'delivery-manifest.json').exists())


def load_tests(loader, tests, pattern):
    """Run each class's own tests; inherited fixture classes would otherwise repeat V16 tests."""
    suite=unittest.TestSuite()
    for cls in (RoundTests, DiagnosticTests, SharedSheetDiagnosticTests):
        suite.addTests(cls(n) for n in cls.__dict__ if n.startswith('test_'))
    return suite
