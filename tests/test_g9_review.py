"""G9 acceptance, immutable evidence and local repair routing; no model calls."""
import contextlib
import copy
import io
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
sys.path.insert(0,str(Path(__file__).resolve().parent))
import test_v16_workflow as fixtures
from current_fixture import reviewed_choice, FINAL_CHECKS
import joint_workflow as j
import iteration_workflow as it
import orchestrate_generation as cli


class G9ReviewTests(fixtures.V16WorkflowTests):
    """Inherit the real-route helpers; load_tests below runs only these methods."""

    def prepare_review(self):
        run=j.read(self.p/'run.json')
        self.put('run.json',run)
        result=self.search()
        chosen=reviewed_choice(self.p,result['report'],self.decisions(result),self.base/'chosen')
        with contextlib.redirect_stderr(io.StringIO()):
            out=Path(j.assemble(self.p,chosen['piece_plan'])['version'])
        review={'version':str(out),'image_sha256':j.sha256(out/'final-collage.png'),
                'layers_sha256':j.sha256(out/'layers.json'),'decision':'ACCEPT',
                'select_as_best':True,'selection_reason':'Actual joined fixture remains coherent.',
                'remaining_issues':[],
                'accepted_variations':['Plane 1 type placement differs; the form remains clear. <script>alert(1)</script>'],
                'checks':{k:{'status':'pass','observation':'Actual fixture detail inspected.'} for k in FINAL_CHECKS},
                'comparison':{'reference_sha256':j.sha256(self.p/'reference-approved.png'),
                              'inspected_scales':['thumbnail','delivery','detail'],
                              'observation':'Two real-source planes compared at delivery and detail scales.'}}
        review['blind_reading'] = self.reading(review['image_sha256'])
        return out,review

    def test_harmless_variations_pass_are_visible_and_are_not_issues(self):
        out,r=self.prepare_review();done=j.finish(self.p,self.put('review.json',r))
        self.assertEqual(done['status'],'PASS')
        self.assertEqual(j.read(self.p/'run.json')['status'],'PASS')
        self.assertNotIn('iteration_checkpoint',j.read(self.p/'run.json'))
        self.assertEqual(done['accepted_variations'],r['accepted_variations'])
        self.assertEqual(j.read(out/'final-review.json')['accepted_variations'],r['accepted_variations'])
        self.assertEqual(j.read(self.p/'delivery-manifest.json')['accepted_variations'],r['accepted_variations'])
        page=(self.p/'index.html').read_text()
        self.assertIn('可接受差异',page)
        self.assertIn('&lt;script&gt;alert(1)&lt;/script&gt;',page)
        self.assertNotIn('<script>alert(1)</script>',page)
        self.assertEqual(cli._summary('review-final',done,self.p)['issue_count'],0)
        self.assertEqual(cli.inspect_run(self.p,'pieces',issues_only=True)['total'],0)

    def test_invalid_variation_types_and_blank_items_do_not_create_acceptance(self):
        out,r=self.prepare_review()
        for value in [None,{},'difference',[1],[' '],[None]]:
            with self.subTest(value=value):
                r['accepted_variations']=value
                with self.assertRaisesRegex(ValueError,'accepted_variations'):
                    j.finish(self.p,self.put('review.json',r))
                self.assertFalse((out/'final-review.json').exists())

    def test_variations_cannot_hide_failed_uncertain_or_remaining_issues(self):
        out,r=self.prepare_review()
        for check in ('overall', 'subject_readability', 'value_structure'):
            for status in ('fail', 'uncertain'):
                with self.subTest(check=check, status=status):
                    r['checks'][check]['status']=status
                    with self.assertRaisesRegex(ValueError,'unresolved visual'):
                        j.finish(self.p,self.put('review.json',r))
            r['checks'][check]['status']='pass'
        r['remaining_issues']=['Actual distracting scene in plane 1.']
        with self.assertRaisesRegex(ValueError,'unresolved visual'):
            j.finish(self.p,self.put('review.json',r))
        self.assertFalse((self.p/'delivery-manifest.json').exists())

    def test_genuine_issue_continues_locally_with_variations_preserved(self):
        out,r=self.prepare_review();r['decision']='ACCEPT_WITH_ISSUES'
        r['checks']['overall']['status']='uncertain';r['remaining_issues']=['Plane 2 motif obscures form.']
        done=j.finish(self.p,self.put('review.json',r))
        self.assertEqual(done['status'],'NEEDS_FINE_REVISION')
        self.assertEqual(j.read(out/'status.json')['status'],'COMPLETED_WITH_ISSUES')
        self.assertIn('repair locally',done['next_step'])
        self.assertEqual(done['accepted_variations'],r['accepted_variations'])
        summary=cli._summary('review-final',done,self.p)
        self.assertEqual(summary['next_step'],done['next_step'])
        inspected=cli._summary('inspect',cli.inspect_run(self.p,'status'),self.p)
        self.assertEqual(inspected['next_step'],done['next_step'])

    def test_revise_and_clarity_failure_route_to_local_repair(self):
        out,r=self.prepare_review();r.update(decision='REVISE',remaining_issues=['Plane 2 distracts.'],
            actions=['Reselect plane 2 native source and compare before/after.'])
        done=j.finish(self.p,self.put('review.json',r))
        self.assertEqual(done['status'],'NEEDS_FINE_REVISION')
        self.assertIn('locked masks',done['next_step'])
        self.assertIn('fresh blind reading',done['next_step'])
        r['decision']='ACCEPT_WITH_ISSUES';r['checks']['material_clarity']['status']='fail'
        done=j.finish(self.p,self.put('review.json',r))
        self.assertEqual(done['qualification_status'],'FAIL')
        self.assertIn('repair locally',done['next_step'])
        self.assertFalse((self.p/'delivery-manifest.json').exists())

    def test_accepted_notes_are_immutable_and_legacy_field_is_optional(self):
        out,r=self.prepare_review();r.pop('accepted_variations')
        done=j.finish(self.p,self.put('review.json',r));self.assertEqual(done['status'],'PASS')
        self.assertEqual(done['accepted_variations'],[])
        # Simulate a pre-field accepted report and retain its exact bytes.
        old=j.read(out/'final-review.json');old.pop('accepted_variations');j.write(out/'final-review.json',old)
        before=(out/'final-review.json').read_bytes()
        j.finish(self.p,self.put('review.json',r))
        self.assertEqual(before,(out/'final-review.json').read_bytes())
        manifest=(self.p/'delivery-manifest.json').read_bytes()
        r['accepted_variations']=['A new claim not in the accepted review.']
        with self.assertRaisesRegex(ValueError,'immutable'):
            j.finish(self.p,self.put('review.json',r))
        self.assertEqual(before,(out/'final-review.json').read_bytes())
        self.assertEqual(manifest,(self.p/'delivery-manifest.json').read_bytes())

    def test_variations_do_not_bypass_existing_qualification_failure(self):
        out,r=self.prepare_review()
        j.write(out/'result-availability.json',{'qualification_status':'FAIL','issues':['source stock conflict']})
        with self.assertRaisesRegex(ValueError,'cannot be certified'):
            j.finish(self.p,self.put('review.json',r))
        self.assertFalse((self.p/'delivery-manifest.json').exists())

    def test_material_checkpoint_preserves_reviewed_v2_artwork(self):
        out,r=self.prepare_review();root,run=j.load(self.p)
        event=it.checkpoint(root,run,'material-allocation',['No complete stock-safe choice.'])
        self.assertEqual(event['status'],'NEEDS_MATERIAL_REVISION')
        self.assertNotIn('next-round',event['next_action'])
        self.assertEqual(cli._summary('checkpoint',event,self.p)['next_step'],event['next_action'])

def load_tests(loader, tests, pattern):
    names=[n for n in G9ReviewTests.__dict__ if n.startswith('test_')]
    return unittest.TestSuite(G9ReviewTests(n) for n in names)


if __name__=='__main__':unittest.main()
