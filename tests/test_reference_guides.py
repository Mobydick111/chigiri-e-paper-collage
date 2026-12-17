"""Two-stage reference contract, real preparation/extraction with local images."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import joint_workflow as j
import reference_guides as g
from current_fixture import CurrentRunFixture, CANVAS


class ReferenceGuideTests(CurrentRunFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        run=j.read(self.root/'run.json')
        j.write(self.root/'run.json',run)
        self.art=self.artwork('art.png')

    def approve_art(self):
        req=self.approve_artwork()
        self.assertEqual(req['stage'],'artwork')
        self.assertNotIn('guide_spec',req)
        self.assertNotIn('TECHNICAL',Path(req['prompt']).read_text())
        return req

    def edited(self, req, size=None):
        im=Image.open(self.art).convert('RGB');d=ImageDraw.Draw(im)
        colour=tuple(req['guide_spec']['rgb'])
        d.rectangle((384,256,479,319),outline=colour,width=2);d.line((432,256,432,319),fill=colour,width=2)
        if size:im=im.resize(size)
        path=self.base/'edit.png';im.save(path);return path

    def approve_guide(self, size=None):
        self.approve_art();root,run=j.load(self.root);req=g.prepare(root,run)
        g.record(root,j.read(root/'run.json'),self.edited(req,size),1)
        review=self.put('guide-review.json',dict(image_sha256=j.sha256(root/'guide-attempt-1.png'),
            artwork_sha256=j.sha256(root/'reference-approved.png'),inspected_scales=['thumbnail','normal','detail'],
            checks={k:dict(status='pass',observation='Fixture: original rectangle layout, exact shared and outer edges inspected.')
                for k in ('art_preservation','physical_boundaries','guide_readability','critical_details')}))
        return g.review(root,j.read(root/'run.json'),review)

    def prepare_extraction_review(self, failed=False):
        self.approve_guide()
        mask=self.base/'subject.png';arr=np.zeros((CANVAS[1],CANVAS[0]),np.uint8);arr[256:320,384:480]=255
        Image.fromarray(arr).save(mask)
        root,run=j.load(self.root)
        j.extract(root,self.base/'extraction',mask)
        extraction=self.base/'extraction'/'outline-extraction.json'
        run=j.read(root/'run.json')
        self.assertEqual(run['current_extraction'],j.asset(extraction))
        attempt=j.read(root/'guide-record.json')['attempts'][-1]
        checks={k:dict(status='pass',observation='Guide and extracted boundaries inspected at thumbnail, normal and detail scales.')
            for k in ('art_preservation','physical_boundaries','guide_readability','critical_details')}
        if failed:
            checks['physical_boundaries']=dict(status='fail',observation='The bound extraction has unassigned subject pixels and open line endpoints; regions are incomplete.')
        assessment=self.put('post-extraction-guide-review.json',dict(
            image_sha256=attempt['image']['sha256'],artwork_sha256=attempt['request']['artwork']['sha256'],
            extraction=j.asset(extraction), inspected_scales=['thumbnail','normal','detail'],checks=checks))
        return assessment

    def test_new_runs_use_the_art_then_guide_route(self):
        self.assertEqual(j.read(self.root/'run.json')['reference_mode'],g.MODE)
        self.assertTrue((self.root/'guide-record.json').exists())

    def test_art_approval_cannot_skip_guide_or_regenerate_art(self):
        self.approve_art()
        with self.assertRaisesRegex(ValueError,'pass first'):j.extract(self.root,self.base/'extraction')
        with self.assertRaisesRegex(ValueError,'prepare artwork only'):j.prepare(self.root)
        with self.assertRaisesRegex(ValueError,'extract and review'):j.import_plan(self.root,self.base/'missing.json',self.base/'geometry')

    def test_roundtrip_extracts_edit_and_preserves_original(self):
        result=self.approve_guide();self.assertEqual(result['status'],'READY_FOR_OUTLINE')
        from orchestrate_generation import _summary
        summary = _summary('review-guide', result, self.root)
        self.assertEqual(summary['quick_reference'], result['quick_reference'])
        self.assertIn('沿窄部件', ''.join(summary['quick_reference']))
        self.assertNotIn('quick_reference', j.read(self.root / 'run.json'))
        root,run=j.load(self.root)
        self.assertEqual(j.sha256(root/'reference-approved.png'),j.sha256(self.art))
        self.assertNotEqual(run['approved_artwork']['sha256'],run['approved_guide_reference']['sha256'])
        mask=self.base/'subject.png';arr=np.zeros((CANVAS[1],CANVAS[0]),np.uint8);arr[256:320,384:480]=255;Image.fromarray(arr).save(mask)
        from outline_workflow import extract
        with patch('outline_workflow.extract',wraps=extract) as spy:
            j.extract(root,self.base/'extraction',mask)
        self.assertEqual(spy.call_args.args[0],root/'guide-reference-approved.png')
        run=j.read(root/'run.json')
        self.assertEqual(run['current_extraction'],j.asset(self.base/'extraction'/'outline-extraction.json'))
        self.assertEqual(j.sha256(root/'reference-approved.png'),j.sha256(self.art))

    def test_guide_budget_is_independent(self):
        self.approve_art();before=j.sha256(self.root/'reference-approved.png')
        fail=self.put('failure.json',dict(model_call_started=True,error='fixture: model returned no image'))
        for attempt,status in ((1,'RETRY_GUIDE'),(2,'SELECT_BEST_AVAILABLE')):
            root,run=j.load(self.root);g.prepare(root,run)
            result=g.record(root,j.read(root/'run.json'),None,attempt,fail)
            self.assertEqual(result['status'],status)
        self.assertEqual(len(j.read(self.root/'generation-record.json')['attempts']),1)
        self.assertEqual(j.sha256(self.root/'reference-approved.png'),before)

    def test_topology_retry_supplement_is_limited_to_attempt_two(self):
        self.approve_art();root,run=j.load(self.root);first=g.prepare(root,run)
        brief=j.read(root/'subject-brief.json');w,h=map(int,first['size'].split('x'))
        expected=g.GUIDE_PROMPT.format(hex=first['guide_spec']['hex'],
            width=first['guide_spec']['width_px_at_reference_width'],w=w,h=h,
            details='\n'.join(brief.get('fine_detail_requirements',[])))
        self.assertEqual(Path(first['prompt']).read_text(),expected)
        self.assertNotIn('SECOND-PASS TOPOLOGY CHECK',expected)
        g.record(root,j.read(root/'run.json'),self.edited(first),1)
        assessment=self.put('first-guide-boundary-failure.json',dict(
            image_sha256=j.sha256(root/'guide-attempt-1.png'),
            artwork_sha256=j.sha256(root/'reference-approved.png'),
            inspected_scales=['thumbnail','normal','detail'],
            corrections={'physical_boundaries':'Join the inner handle seam from (420, 280) to (420, 292); keep the hole open and the outer edge unchanged.'},
            checks={k:dict(status=('fail' if k=='physical_boundaries' else 'pass'),
                observation=('Inner handle at (420, 280) has a missing seam segment.' if k=='physical_boundaries'
                    else 'Located fixture review of the unchanged artwork and traced physical boundaries.'))
                for k in ('art_preservation','physical_boundaries','guide_readability','critical_details')}))
        self.assertEqual(g.review(root,j.read(root/'run.json'),assessment)['status'],'RETRY_GUIDE')
        second=g.prepare(root,j.read(root/'run.json'))
        retry=Path(second['prompt']).read_text()
        self.assertTrue(retry.startswith(expected+'\n\n'))
        self.assertIn('Inner handle at (420, 280) has a missing seam segment.', retry)
        correction=j.read(assessment)['corrections']['physical_boundaries']
        self.assertIn(correction,retry)
        feedback=j.read(second['retry_feedback']['path'])
        self.assertEqual(feedback['review'],j.asset(assessment))
        self.assertEqual(len(feedback['failed_checks']),1)
        self.assertEqual(feedback['failed_checks'][0]['correction'],correction)
        self.assertEqual(len(feedback['preserved_checks']),3)
        # Frozen retries must not silently accept changed feedback evidence.
        Path(assessment).write_text('{}')
        with self.assertRaisesRegex(ValueError,'input changed'):
            g._request(root,j.read(root/'run.json'))
        for requirement in (
                'do not add, invent, split or extend cuts',
                'Close the existing outside boundary of each separate object independently',
                'Every existing internal boundary must meet an existing outside boundary or another existing internal boundary at both ends',
                'Keep separate object contours separate',
                'Preserve intentional open holes',
                'keep all planned inter-object gaps open',
                'unchanged preset background'):
            self.assertIn(requirement,retry)

    def test_canvas_mismatch_cannot_be_approved(self):
        result=self.approve_guide(size=(768,512))
        self.assertEqual(result['status'],'RETRY_GUIDE')
        self.assertFalse(result['comparison']['canvas_match'])
        self.assertFalse((self.root/'guide-reference-approved.png').exists())
        request=g.prepare(self.root,j.read(self.root/'run.json'))
        self.assertIn('previous guide canvas differed',Path(request['prompt']).read_text())

    def test_post_extraction_guide_failure_preserves_history_and_retries(self):
        assessment=self.prepare_extraction_review(failed=True)
        root,run=j.load(self.root);art_sha=run['approved_artwork']['sha256']
        extraction=run['current_extraction']['path']
        result=g.review(root,run,assessment)
        self.assertEqual(result['status'],'RETRY_GUIDE')
        ledger=j.read(root/'guide-record.json');item=ledger['attempts'][0]
        self.assertEqual(item['status'],'REVISE')
        self.assertEqual([row['status'] for row in item['review_history']],['PASS','REVISE'])
        self.assertNotEqual(item['review_history'][0]['review'],item['review_history'][1]['review'])
        old_comparison=item['review_history'][0]['comparison']
        new_comparison=item['review_history'][1]['comparison']
        self.assertNotEqual(old_comparison['path'],new_comparison['path'])
        self.assertEqual(j.sha256(old_comparison['path']),old_comparison['sha256'])
        updated=j.read(root/'run.json')
        self.assertNotIn('current_extraction',updated)
        self.assertTrue(Path(extraction).exists())
        self.assertEqual(updated['approved_artwork']['sha256'],art_sha)
        next_request=g.prepare(root,updated)
        self.assertEqual(next_request['attempt'],2)
        self.assertEqual(next_request['artwork']['sha256'],art_sha)
        self.assertIn('unassigned subject pixels and open line endpoints',Path(next_request['prompt']).read_text())

    def test_post_extraction_guide_reapproval_returns_to_outline(self):
        assessment=self.prepare_extraction_review(failed=False)
        root,run=j.load(self.root)
        result=g.review(root,run,assessment)
        self.assertEqual(result['status'],'READY_FOR_OUTLINE')
        self.assertNotIn('quick_reference', result)
        updated=j.read(root/'run.json')
        item=j.read(root/'guide-record.json')['attempts'][-1]
        self.assertEqual(item['status'],'PASS')
        self.assertEqual(item['review'],updated['guide_review'])
        g.extraction_reference(root,updated)

    def test_guide_recheck_cannot_reopen_after_geometry_import(self):
        assessment=self.prepare_extraction_review(failed=True)
        root,run=j.load(self.root)
        prior_history=j.read(root/'guide-record.json')['attempts'][-1]['review_history']
        run.update(status='READY_FOR_MATERIAL_SEARCH',geometry_plan={'path':'imported-plan.json','sha256':'bound'})
        j.write(root/'run.json',run)
        with self.assertRaisesRegex(ValueError,'record a guide image'):
            g.review(root,run,assessment)
        item=j.read(root/'guide-record.json')['attempts'][-1]
        self.assertEqual(item['status'],'PASS')
        self.assertEqual(item['review_history'],prior_history)

    def test_stale_original_or_frozen_prompt_is_rejected(self):
        self.approve_art();root,run=j.load(self.root);req=g.prepare(root,run)
        prompt=Path(req['prompt']);prompt.write_text(prompt.read_text()+'changed')
        with self.assertRaisesRegex(ValueError,'prompt changed'):
            g.record(root,j.read(root/'run.json'),self.edited(req),1)
        self.assertEqual(j.read(root/'guide-record.json')['attempts'],[])

    def test_approved_guide_spec_and_image_remain_bound(self):
        self.approve_guide();root,run=j.load(self.root)
        changed=dict(run);changed['approved_guide_spec']={**run['approved_guide_spec'],'hex':'#112233'}
        with self.assertRaisesRegex(ValueError,'reviewed attempt'):g.extraction_reference(root,changed)
        Image.new('RGB',CANVAS,'white').save(root/'reference-approved.png')
        with self.assertRaisesRegex(ValueError,'changed'):g.extraction_reference(root,run)


if __name__=='__main__':unittest.main()
