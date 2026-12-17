"""The completion fallback must trade preferences, never physical integrity."""
import sys
import unittest
from unittest.mock import patch
from pathlib import Path
import numpy as np
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
from material_planning import plan_candidates
from material_candidates import footprints_overlap
from material_selection import _photo_comparisons


def cut(name, x, score=0):
    return dict(id=name, score=score, footprint=dict(
        identity='one-sheet', bbox=[x, 0, x + 10, 10], _mask=np.ones((10, 10), bool)))


class CompletionPlanningTests(unittest.TestCase):
    def test_photo_planner_avoids_tiny_free_windows_but_preserves_colour(self):
        def photo(name, score, area, risk):
            return dict(cut(name, 0, score), features=dict(
                photo_colour_risk=risk, visible_source_fraction=area))
        pool = {'wing': [photo('pinpoint', 1., .00001, 0.),
                         photo('readable', .5, .0003, .5),
                         photo('red-mark', 10., .004, 2.)]}
        result = plan_candidates(pool)
        self.assertEqual(result['selected']['wing']['id'], 'readable')
        self.assertNotIn('red-mark', [v['selected']['wing']['id'] for v in result['alternatives']])

    def test_photo_planner_trades_a_shared_window_for_two_good_cuts(self):
        def photo(name,x,score,risk=.25):
            return dict(cut(name,x,score),features=dict(photo_colour_risk=risk))
        pool={'head':[photo('blue',0,1),photo('brown',20,100,3.)],
              'wing':[photo('preferred',0,5),photo('next',40,4)],
              'belly':[photo('warm',20,1),photo('dark',60,100,4.)]}
        for focus in ([],['head']):
            plan=plan_candidates(pool,focus=focus)
            self.assertEqual(plan['algorithm'],'photo-conflict-graph-v1')
            self.assertEqual({k:r['id'] for k,r in plan['selected'].items()},
                             dict(head='blue',wing='next',belly='warm'))
            self.assertLessEqual(plan['steps'],plan['step_budget'])
        lock=pool['wing'][0]
        plan=plan_candidates(pool,locked={'wing':lock})
        self.assertIs(plan['selected']['wing'],lock)
        self.assertEqual(plan['selected']['head']['id'],'brown')
        self.assertEqual(plan['selected']['belly']['id'],'dark')

    def test_joint_exchange_moves_both_blockers_without_changing_a_lock(self):
        def photo(name,x,score):
            return dict(cut(name,x,score),features=dict(photo_colour_risk=0.))
        pool={'body':[photo('small',60,1),photo('large',5,9)],
              'edge1':[photo('left',0,3),photo('moved-left',25,2)],
              'edge2':[photo('right',10,3),photo('moved-right',40,2)]}
        # Force the initial complete plan to be a single-move local optimum.
        with patch('photo_planning._assign', side_effect=lambda domains,*args:
                   {k:v[-1 if k=='body' else 0] for k,v in domains.items()}):
            result=plan_candidates(pool,locked={'locked':cut('fixed',80)})
        self.assertEqual({r['id'] for r in result['selected'].values()},
                         {'large','moved-left','moved-right','fixed'})

    def test_wider_photo_alternatives_respect_occupied_stock_fit_motif_and_locks(self):
        def photo(name,x,score,scale=2.,detail=3.,error=1.,motif=.6):
            return dict(cut(name,x,score),source_crop_id='album',scale=scale,
                        role={'texture_class':'photo'},motif_coverage=motif,
                        grading_diagnostics={'graded_highpass_mean':detail},
                        grade_fit={'delta_e76':error},evidence={'sheet':name})
        base=photo('base',0,1,scale=1.,detail=1.)
        selected={'wing':base,'branch':cut('reserved',20)}
        pool={'wing':[base,photo('overlap',20,9),photo('flat',40,8,detail=.8),
                      photo('off-colour',40,7,error=5.),photo('lost-mark',40,6,motif=.2),
                      photo('wider',0,2)]}
        match=_photo_comparisons(selected,pool,{})['wing']
        self.assertEqual(match['candidate_id'],'wider')
        self.assertEqual(match['area_ratio'],4.)
        self.assertFalse(_photo_comparisons(selected,pool,{'wing':base}))

    def test_focus_prefers_legal_main_stock_and_marks_without_repeating_pixels(self):
        def choice(name, x, score, source, pixels, motif=0.):
            return dict(cut(name,x,score),source_crop_id=source,motif_coverage=motif,
                        role={'preferred_source_crop_ids':['main']},
                        evidence={'graded':{'sha256':pixels}})
        pool = {'seed':[choice('back',0,5,'backup','a'),choice('main',20,3,'main','b'),
                        choice('alias',40,4,'main','b'),choice('flower',60,1,'accent','c',1),
                        choice('blocked',80,6,'main','d',1)],
                'fixed':[cut('reserved',80)]}
        result = plan_candidates(pool, focus=['seed'])
        alternatives = result['alternatives']
        self.assertEqual([v['selected']['seed']['id'] for v in alternatives],['alias','flower','back'])
        self.assertTrue(all(v['selected']['fixed']['id']=='reserved' for v in alternatives))
        self.assertLessEqual(result['steps'],result['step_budget'])
        pool['seed'] = pool['seed'][1:3]
        self.assertEqual(plan_candidates(pool,focus=['seed'])['solution_count'],1)

    def test_focused_baseline_improves_fit_after_packing_without_displacing_a_neighbour(self):
        def window(name, x, score):
            return dict(cut(name,x,score),source_crop_id='main',role={'preferred_source_crop_ids':['main']})
        initial=window('fits-stock',0,1)
        fixed=cut('fixed',60)
        pool={'body':[initial,window('closer',30,2),window('overlaps',60,3)],'eye':[fixed]}
        with patch('material_planning.allocate_candidates',
                   return_value=dict(selected={'body':initial,'eye':fixed},steps=1)):
            result=plan_candidates(pool,focus=['body'])
        self.assertEqual(result['selected']['body']['id'],'closer')
        self.assertIs(result['selected']['eye'],fixed)
        self.assertEqual(result['selected'],result['alternatives'][0]['selected'])

    def test_a_better_window_can_be_freed_late_in_the_baseline_pass(self):
        pool={'a':[cut('a-original',0),cut('a-better',20,1)],
              'b':[cut('b-original',20),cut('b-better',40,1)]}
        initial={key:rows[0] for key,rows in pool.items()}
        with patch('material_planning.allocate_candidates',return_value=dict(selected=initial,steps=1)):
            result=plan_candidates(pool,focus=['a'],steps=10)
            short=plan_candidates(pool,focus=['a'],steps=3)
        self.assertEqual([row['id'] for row in result['selected'].values()],['a-better','b-better'])
        self.assertEqual([row['id'] for row in short['selected'].values()],['a-original','b-better'])
        self.assertEqual(short['steps'],3)

    def test_preprocessing_uses_deadline_and_never_starts_a_late_quick_search(self):
        clock=[0.]
        def slow_overlap(*args):
            clock[0]=2.
            return False
        with patch('material_planning.time.monotonic',side_effect=lambda:clock[0]), \
             patch('material_planning.footprints_overlap',side_effect=slow_overlap), \
             patch('material_planning.allocate_candidates') as quick:
            result=plan_candidates({'free':[cut('free',40)]},locked={'fixed':cut('fixed',0)},seconds=1)
        quick.assert_not_called()
        self.assertEqual(result['stop_reason'],'time_limit')
        self.assertEqual(result['selected'],{})
        self.assertEqual(result['search_seconds'],2.)
        self.assertIn('validation_seconds',result)

    def test_quick_search_receives_only_remaining_time(self):
        clock=[0.]
        def costly_count(mask):
            clock[0]+=.9
            return 100
        with patch('material_planning.time.monotonic',side_effect=lambda:clock[0]), \
             patch('material_planning.np.count_nonzero',side_effect=costly_count), \
             patch('material_planning.allocate_candidates',return_value=dict(selected={},steps=2)) as quick:
            result=plan_candidates({'one':[cut('a',0)]},seconds=1,steps=2)
        self.assertAlmostEqual(quick.call_args.kwargs['seconds'],.1)

    def test_trades_high_scoring_conflict_for_complete_solution(self):
        pool = {'body': [cut('best', 0, 100), cut('acceptable', 40, -100)],
                'eye': [cut('eye', 0, 1)]}
        result = plan_candidates(pool, seconds=1, steps=500, seed=2)
        self.assertEqual(result['status'], 'NEEDS_VISUAL_REVIEW')
        self.assertEqual(result['selected']['body']['id'], 'acceptable')
        self.assertEqual(len(result['selected']), 2)

    def test_complete_incumbent_survives_later_conflicting_restarts(self):
        pool = {'a': [cut('a-good', 0, 10), cut('a-poor', 40, 0)],
                'b': [cut('b-good', 40, 10), cut('b-poor', 0, 0)]}
        result = plan_candidates(pool, seconds=1, steps=200, seed=3)
        self.assertGreater(result['restarts'], 1)
        self.assertEqual(result['score'], 20)
        self.assertEqual({c['id'] for c in result['selected'].values()}, {'a-good', 'b-good'})

    def test_impossible_stock_is_never_returned_as_complete(self):
        result = plan_candidates({'a': [cut('a', 0)], 'b': [cut('b', 1)]},
                                 seconds=1, steps=200)
        self.assertEqual(result['status'], 'NEEDS_CANDIDATE_EXPANSION')
        self.assertEqual(result['selected'], {})
        self.assertEqual(result['minimum_conflict_pairs'], 1)

    def test_locks_are_preserved_exactly_even_if_lower_score(self):
        lock = cut('locked', 0)
        result = plan_candidates({'a': [cut('overlap', 0, 100), cut('free', 40, -1)]},
                                 locked={'eye': lock}, seconds=1, steps=100)
        self.assertIs(result['selected']['eye'], lock)
        self.assertFalse(footprints_overlap(lock['footprint'], result['selected']['a']['footprint']))

    def test_empty_domain_and_invalid_budget(self):
        self.assertEqual(plan_candidates({'a': []})['empty_piece_ids'], ['a'])
        for seconds in [0, -1, float('inf'), float('nan')]:
            with self.assertRaises(ValueError):
                plan_candidates({'a': []}, seconds=seconds)

    def test_empty_domain_does_not_accuse_untested_pieces_of_conflicts(self):
        result=plan_candidates({'missing':[], 'body':[cut('body',0)], 'eye':[cut('eye',40)]})
        self.assertEqual(result['steps'],0)
        self.assertEqual(result['empty_piece_ids'],['missing'])
        self.assertEqual(result['conflicting_piece_ids'],[])
        self.assertEqual(set(result['unchecked_piece_ids']),{'body','eye'})
        self.assertIsNone(result['minimum_conflict_pairs'])

    def test_lock_blockage_is_distinguished_from_untested_pool_conflicts(self):
        result=plan_candidates({'blocked':[cut('blocked',0)],'free':[cut('free',40)]},
                               locked={'fixed':cut('fixed',0)})
        self.assertEqual(result['lock_blocked_piece_ids'],['blocked'])
        self.assertEqual(result['conflicting_piece_ids'],[])
        self.assertEqual(result['unchecked_piece_ids'],['free'])

    def test_thirty_three_leaves_keep_a_complete_disjoint_solution_and_alternatives(self):
        pool={str(i):[cut(f'{i}-preferred',0,100),cut(f'{i}-own',(i+1)*20,10),
                      cut(f'{i}-backup',(i+34)*20,9)] for i in range(33)}
        result=plan_candidates(pool,seconds=1,steps=5000,seed=4)
        self.assertEqual(result['status'],'NEEDS_VISUAL_REVIEW')
        self.assertEqual(set(result['selected']),set(pool))
        self.assertGreater(result['solution_count'],1)
        self.assertLessEqual(result['solution_count'],3)
        signatures=set()
        for alternative in result['alternatives']:
            selected=alternative['selected'];rows=list(selected.values())
            self.assertEqual(len(selected),33)
            self.assertFalse(any(footprints_overlap(row['footprint'],other['footprint'])
                                 for i,row in enumerate(rows) for other in rows[:i]))
            signatures.add(tuple(sorted(c['id'] for c in rows)))
        self.assertEqual(len(signatures),result['solution_count'])
        self.assertLessEqual(result['steps'],5000)

    def test_quick_complete_solution_survives_expiration_of_the_shared_budget(self):
        selected={'one':cut('legal',40,1)}
        clock = [0.]
        def quick(*args, **kwargs):
            clock[0] = 2.
            return dict(selected=selected, steps=1)
        with patch('material_planning.allocate_candidates', side_effect=quick), \
             patch('material_planning.time.monotonic', side_effect=lambda: clock[0]):
            result=plan_candidates({'one':[selected['one']]},seconds=1,steps=3)
        self.assertEqual(result['selected'],selected)
        self.assertEqual(result['solution_count'],1)

    def test_expired_search_still_rejects_an_invalid_retained_solution(self):
        clock=[0.]
        selected={'one':cut('first',0),'two':cut('second',0)}
        def quick(*args,**kwargs):
            clock[0]=2.
            return dict(selected=selected,steps=1)
        with patch('material_planning.allocate_candidates',side_effect=quick), \
             patch('material_planning.time.monotonic',side_effect=lambda:clock[0]):
            with self.assertRaisesRegex(AssertionError,'overlapping'):
                plan_candidates({k:[row] for k,row in selected.items()},seconds=1)


if __name__ == '__main__':
    unittest.main()
