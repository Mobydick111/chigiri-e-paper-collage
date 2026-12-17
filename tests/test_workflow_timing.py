"""Observed timing, task lineage, concurrent append and read-only reporting."""
import contextlib
from datetime import datetime, timezone, timedelta
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
import workflow_timing as t

SCRIPTS = Path(t.__file__).parent


class TimingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.root = self.task('one')

    def task(self, name, association=None):
        root = self.base / name
        root.mkdir()
        if association is None:
            budget = self.base / ('.case-' + name) / 'case-budget.json'
            budget.parent.mkdir()
            budget.write_text(json.dumps({'case_id':name,'events':[]}))
            association = {'path':str(budget), 'case_id':name}
        (root/'run.json').write_text(json.dumps({'case_id':association['case_id'],
            'run_id':name, 'case_budget_record':association}))
        return root

    def test_nested_spans_preserve_result_and_budget_and_do_not_add_cpu_twice(self):
        before = (self.root/'run.json').read_bytes()
        with t.capture_run(self.root, 'cli.search'):
            with t.span('materials.candidates'):
                self.assertGreater(sum(i*i for i in range(10000)), 0)
                t.annotate(cache_hits=2, workflow_status='NEEDS_NEXT_ROUND', prompt='must not be logged')
        report = t.report(self.root)
        rows = t.read_rows(Path(report['ledger']))
        end = next(r for r in rows if r.get('stage')=='cli.search' and r['event']=='end')
        self.assertEqual(report['script_cpu_seconds'], end['cpu_seconds'])
        self.assertGreater(end['process_peak_rss_bytes'], 0)
        self.assertEqual(before, (self.root/'run.json').read_bytes())
        self.assertNotIn('must not be logged', json.dumps(rows))
        candidate=next(r for r in report['stages'] if r['stage']=='materials.candidates')
        self.assertEqual(candidate['counters'], {'cache_hits':2})
        self.assertEqual(candidate['failures'], 0)
        self.assertEqual(candidate['result_status_counts'], {'workflow_status':{'NEEDS_NEXT_ROUND':1}})

    def test_failures_and_telemetry_io_failure_keep_original_exception(self):
        error = ValueError('actual stage error')
        with self.assertRaises(ValueError) as got:
            with t.capture_run(self.root, 'cli.failed'):
                raise error
        self.assertIs(got.exception, error)
        self.assertEqual(t.report(self.root)['stages'][0]['failures'], 1)
        stderr = io.StringIO()
        with patch.object(t, 'append_rows', side_effect=PermissionError()), contextlib.redirect_stderr(stderr):
            with self.assertRaises(ValueError) as got:
                with t.capture_run(self.root, 'cli.failed-write'):
                    raise error
        self.assertIs(got.exception, error)
        self.assertIn('Timing incomplete', stderr.getvalue())

    def test_file_run_path_records_the_same_task(self):
        with t.capture_run(self.root/'run.json', 'cli.file-path'):
            sum(range(10000))
        report = t.report(self.root)
        self.assertEqual(report['session_count'], 1)
        self.assertEqual(report['incomplete_spans'], [])
        self.assertEqual(report['stages'][0]['stage'], 'cli.file-path')

    def test_nested_captures_across_rounds_do_not_add_cpu_twice(self):
        association = json.loads((self.root/'run.json').read_text())['case_budget_record']
        child = self.task('nested-round', association)
        with t.capture_run(self.root, 'outer'):
            with t.capture_run(child/'run.json', 'inner'):
                sum(i*i for i in range(100000))
        report = t.report(self.root)
        rows = t.read_rows(Path(report['ledger']))
        outer = next(row for row in rows if row['event']=='end' and row['stage']=='outer')
        inner = next(row for row in rows if row['event']=='end' and row['stage']=='inner')
        self.assertEqual(inner['parent_id'], outer['span_id'])
        self.assertEqual(report['script_cpu_seconds'], outer['cpu_seconds'])
        self.assertEqual(report['session_count'], 2)

    def test_cross_task_reentry_counts_cpu_once_in_each_task_ledger(self):
        independent = self.task('independent')
        association = json.loads((self.root/'run.json').read_text())['case_budget_record']
        child = self.task('reentered-round', association)
        budgets = [Path(json.loads((root/'run.json').read_text())['case_budget_record']['path'])
                   for root in (self.root, independent)]
        before = {path:path.read_bytes() for path in budgets}
        with t.capture_run(self.root, 'a.outer'):
            with t.capture_run(independent, 'b.middle'):
                with t.capture_run(child/'run.json', 'a.inner'):
                    with t.span('a.work'):
                        sum(i*i for i in range(100000))
        for root, stage, expected_stages in (
                (self.root, 'a.outer', {'a.outer', 'a.inner', 'a.work'}),
                (independent, 'b.middle', {'b.middle'})):
            report = t.report(root)
            path = Path(report['ledger'])
            snapshot = path.read_bytes()
            rows = t.read_rows(path)
            outer = next(row for row in rows if row['event']=='end' and row['stage']==stage)
            self.assertEqual(report['script_cpu_seconds'], outer['cpu_seconds'])
            self.assertEqual({row['stage'] for row in report['stages']}, expected_stages)
            self.assertEqual(report['incomplete_spans'], [])
            self.assertEqual(t.report(root)['script_cpu_seconds'], outer['cpu_seconds'])
            self.assertEqual(path.read_bytes(), snapshot)
        self.assertEqual(before, {path:path.read_bytes() for path in budgets})

    def test_completed_reentry_of_killed_cross_task_parent_is_still_measured(self):
        independent = self.task('killed-independent')
        code = (
            "import os,sys;sys.path.insert(0,sys.argv[1]);import workflow_timing as t\n"
            "with t.capture_run(sys.argv[2],'a.killed'):\n"
            " with t.capture_run(sys.argv[3],'b.killed'):\n"
            "  with t.capture_run(sys.argv[2],'a.complete'):sum(i*i for i in range(100000))\n"
            "  os._exit(9)"
        )
        result = subprocess.run([sys.executable, '-c', code, str(SCRIPTS), str(self.root), str(independent)],
                                env=dict(os.environ, PYTHONDONTWRITEBYTECODE='1'))
        self.assertEqual(result.returncode, 9)
        report = t.report(self.root)
        rows = t.read_rows(Path(report['ledger']))
        completed = next(row for row in rows if row['event']=='end' and row['stage']=='a.complete')
        self.assertEqual(report['script_cpu_seconds'], completed['cpu_seconds'])
        self.assertEqual([row['stage'] for row in report['incomplete_spans']], ['a.killed'])
        other = t.report(independent)
        self.assertEqual(other['script_cpu_seconds'], 0)
        self.assertEqual([row['stage'] for row in other['incomplete_spans']], ['b.killed'])

    def test_external_timer_shared_by_rounds_no_remote_cpu_and_duplicate_stop_rejected(self):
        association = json.loads((self.root/'run.json').read_text())['case_budget_record']
        child = self.task('round-two', association)
        opened = t.start_external(self.root, 'model.artwork', 'model')
        self.assertEqual(len(t.report(child)['incomplete_spans']), 1)
        t.stop_external(child, opened['span_id'], 'failure')
        report = t.report(self.root)
        self.assertEqual(report['script_cpu_seconds'], 0)
        self.assertIsNone(report['stages'][0]['cpu_seconds_inclusive'])
        path = Path(opened['ledger']); before = path.read_bytes()
        with self.assertRaisesRegex(ValueError, 'already stopped'):
            t.stop_external(self.root, opened['span_id'])
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(report['stages'][0]['failures'], 1)

    def test_read_only_report_does_not_create_files(self):
        _, _, ledger = t.ledger_for(self.root)
        self.assertEqual(t.report(self.root)['stages'], [])
        self.assertFalse(ledger.parent.exists())
        with contextlib.redirect_stdout(io.StringIO()):
            t.main(['report', '--run', str(self.root)])
        self.assertFalse(ledger.parent.exists())

    def test_comparison_rejects_mismatched_runtime_versions(self):
        second=self.task('baseline')
        common=dict(python='3.14.3',platform='darwin',packages={'PIL':'11.3','numpy':'2.0','cv2':'5.0'},
                    opencv={'build_sha256':'fixture','threads':1})
        with patch.object(t,'environment',return_value=common):
            with t.capture_run(self.root,'cli.one'):
                pass
            with t.capture_run(second,'cli.two'):
                pass
        self.assertEqual(t.compare_runs(second,self.root)['status'],'TIMING_COMPARISON')
        with patch.object(t,'environment',return_value={**common,'packages':{**common['packages'],'PIL':'13.0'}}):
            with t.capture_run(second,'cli.different-runtime'):
                pass
        with self.assertRaisesRegex(ValueError,'Python/Pillow'):
            t.compare_runs(second,self.root)

    def test_comparison_rejects_different_opencv_backend_state(self):
        second=self.task('different-backend-state')
        common=dict(python='fixture',platform='fixture',packages={'PIL':'1','numpy':'1','cv2':'1'},
                    opencv={'build_sha256':'fixture','threads':1,'ipp_enabled':True})
        with patch.object(t,'environment',return_value=common):
            with t.capture_run(self.root,'first'):
                pass
        with patch.object(t,'environment',return_value={**common,'opencv':{**common['opencv'],'ipp_enabled':False}}):
            with t.capture_run(second,'second'):
                pass
        with self.assertRaisesRegex(ValueError,'same Python/Pillow'):
            t.compare_runs(second,self.root)

    def test_parallel_and_nested_wall_is_union_and_open_spans_remain_open(self):
        _, _, path = t.ledger_for(self.root)
        base = datetime(2026,1,1,tzinfo=timezone.utc)
        def at(seconds): return (base + timedelta(seconds=seconds)).isoformat()
        rows=[]
        for sid,parent,left,right,cpu in [('a',None,0,10,3),('child','a',2,4,1),('b',None,5,15,4)]:
            row=dict(version=1,span_id=sid,parent_id=parent,stage=sid,kind='script')
            rows.extend([dict(row,event='start',at=at(left)),dict(row,event='end',at=at(right),
                wall_seconds=right-left,cpu_seconds=cpu,process_peak_rss_bytes=100,outcome='success')])
        rows.append(dict(version=1,event='start',span_id='open',parent_id=None,kind='model',stage='pending',at=at(20)))
        t.append_rows(path, rows)
        report=t.report(self.root)
        self.assertEqual(report['measured_wall_union_seconds'],15)
        self.assertEqual(report['unattributed_gap_seconds'],5)
        self.assertEqual(report['observed_window_seconds'],20)
        self.assertEqual(report['observed_end_at'],at(20))
        self.assertEqual(report['script_cpu_seconds'],7)
        self.assertEqual([r['span_id'] for r in report['incomplete_spans']],['open'])

    def test_completed_child_of_killed_parent_is_still_measured(self):
        _,_,path=t.ledger_for(self.root)
        code="import os,sys;sys.path.insert(0,sys.argv[1]);import workflow_timing as t\nwith t.capture_run(sys.argv[2],'cli.crashed'):\n with t.span('geometry.build'):sum(range(10000))\n os._exit(9)"
        result=subprocess.run([sys.executable,'-c',code,str(SCRIPTS),str(self.root)],env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))
        self.assertEqual(result.returncode,9)
        report=t.report(self.root)
        self.assertEqual(len(report['incomplete_spans']),1)
        self.assertGreater(report['measured_wall_union_seconds'],0)
        self.assertGreaterEqual(report['script_cpu_seconds'],0)

    def test_concurrent_process_writes_do_not_lose_or_interleave_events(self):
        code="import sys;sys.path.insert(0,sys.argv[1]);import workflow_timing as t\nwith t.capture_run(sys.argv[2],'cli.parallel'):sum(i*i for i in range(20000))"
        children=[subprocess.Popen([sys.executable,'-c',code,str(SCRIPTS),str(self.root)],env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1')) for _ in range(6)]
        self.assertTrue(all(p.wait()==0 for p in children))
        report=t.report(self.root)
        self.assertEqual(report['session_count'],6)
        self.assertEqual(report['stages'][0]['count'],6)
        self.assertEqual(report['incomplete_spans'],[])

    def test_api_adapter_automatically_times_mocked_network_without_logging_inputs(self):
        import base64
        import case_budget
        import generate_openai_image as api
        root=self.base/'api-run';root.mkdir()
        run={};case_budget.initialize(root,run)
        (root/'run.json').write_text(json.dumps(run))
        prompt=root/'prompt.txt';prompt.write_text('private-prompt-not-in-timing')
        request=root/'request.json'
        frozen=dict(backend='openai-api',model=api.DEFAULT_MODEL,prompt=str(prompt),
            prompt_sha256=api.digest(prompt.read_bytes()),images=[],size='1024x1024',quality='low',
            output=str(root/'output.png'),case_budget_record=case_budget.context(run))
        request.write_text(json.dumps(frozen))
        png=base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=')
        response=io.BytesIO(json.dumps({'data':[{'b64_json':base64.b64encode(png).decode()}]}).encode())
        response.headers={'x-request-id':'fixture'}
        with patch.object(api,'load_config',return_value={'model':api.DEFAULT_MODEL}), \
             patch.object(api,'load_key',return_value='private-key-not-in-timing'), \
             patch.object(api.urllib.request,'urlopen',return_value=response):
            api.generate(request)
        report=t.report(root);stages={r['stage']:r for r in report['stages']}
        self.assertIn('api.generate',stages)
        self.assertIsNone(stages['model.artwork']['cpu_seconds_inclusive'])
        rows=Path(report['ledger']).read_text()
        self.assertNotIn('private-prompt-not-in-timing',rows)
        self.assertNotIn('private-key-not-in-timing',rows)

    def test_invalid_case_binding_cannot_write_timing(self):
        run=json.loads((self.root/'run.json').read_text());run['case_id']='other';(self.root/'run.json').write_text(json.dumps(run))
        with self.assertRaisesRegex(ValueError,'identity'):
            t.start_external(self.root,'model.artwork','model')



# Real current-contract CLI and real stock search, all fixtures in system temp.
from current_fixture import reviewed_choice, CurrentRunFixture, TwoSheetRunFixture
import joint_workflow as joint


class TimingCliTests(CurrentRunFixture, unittest.TestCase):
    recording = 'full'

    def command(self, *args):
        return subprocess.run([sys.executable, str(SCRIPTS/'orchestrate_generation.py'), *map(str,args)],
            capture_output=True,text=True,env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1'))

    def test_real_prepare_failure_and_read_only_inspect(self):
        before = (self.root/'run.json').read_bytes()
        response=self.command('prepare','--run',self.root)
        self.assertEqual(response.returncode,0,response.stderr)
        json.loads(response.stdout)
        report=t.report(self.root)
        stages={r['stage'] for r in report['stages']}
        self.assertTrue({'cli.prepare','reference.prepare'}<=stages)
        self.assertFalse((self.root/'raw-reference-atlases').exists())
        self.assertEqual(report['incomplete_spans'],[])
        ledger=Path(report['ledger']);snapshot=ledger.read_bytes()
        metrics=self.root/'performance.jsonl'
        metric_rows=[json.loads(line) for line in metrics.read_text().splitlines()]
        self.assertEqual(sum(row.get('command')=='prepare' for row in metric_rows),1)
        metrics_snapshot=metrics.read_bytes()
        response=self.command('inspect','--run',self.root)
        self.assertEqual(response.returncode,0,response.stderr)
        self.assertEqual(ledger.read_bytes(),snapshot)
        self.assertEqual(metrics.read_bytes(),metrics_snapshot)
        response=self.command('review-final','--run',self.root,'--assessment',self.base/'not-here.json')
        self.assertNotEqual(response.returncode,0)
        rows=t.read_rows(ledger)
        failure=next(r for r in reversed(rows) if r['event']=='end' and r['stage']=='cli.review-final')
        self.assertEqual(failure['outcome'],'failure')
        self.assertEqual(failure['error_type'],'SystemExit')
        self.assertNotIn('not-here',json.dumps(failure))
        # A fresh init includes imports/initialization and never reopens old evidence.
        fresh=self.base/'fresh-cli'
        response=self.command('init','--material-manifest',self.manifest,'--output-dir',fresh,'--backend','chatgpt-imagegen','--recording','full')
        self.assertEqual(response.returncode,0,response.stderr)
        first=t.report(fresh)
        self.assertEqual(first['stages'][0]['stage'],'cli.init')
        saved=Path(first['ledger']).read_bytes()
        response=self.command('init','--material-manifest',self.manifest,'--output-dir',fresh,'--backend','chatgpt-imagegen','--recording','full')
        self.assertNotEqual(response.returncode,0)
        self.assertEqual(Path(first['ledger']).read_bytes(),saved)


class TimingSearchTests(TwoSheetRunFixture, unittest.TestCase):
    recording = 'full'

    def test_real_search_and_cached_planner_record_cache_reuse_without_extra_budget(self):
        from material_selection import plan_materials
        with t.capture_run(self.root,'test.real-materials'), contextlib.redirect_stdout(io.StringIO()):
            piece_plan,roles=self.ready_for_materials()
            first=joint.search(self.root,piece_plan,self.base/'fresh-search',roles)
            cached=joint.search(self.root,piece_plan,self.base/'cached-search',roles)
            planned=plan_materials(self.root,cached['report'],self.base/'planned')
        self.assertEqual(cached['searched_piece_count'],0)
        self.assertTrue(planned['reused_precheck'])
        report=t.report(self.root)
        stages={r['stage']:r for r in report['stages']}
        self.assertGreaterEqual(stages['materials.search']['counters']['cache_hits'],2)
        self.assertEqual(stages['materials.plan']['counters']['reused_precheck'],1)
        self.assertIn('materials.source_index',stages)
        self.assertIn('materials.candidates',stages)
        self.assertIn('materials.allocation',stages)
        self.assertEqual(report['incomplete_spans'],[])
        choices={}
        search=joint.read(cached['report'])
        for key,row in search['proposals'].items():
            candidate=joint.read(row['path'])['candidates'][0]
            choices[key]={'candidate_id':candidate['id'],'evidence':'Actual local fixture pattern inspected.'}
        decision=self.put('timing-select.json',dict(report_sha256=joint.sha256(cached['report']),
            reviewer='timing test fixture',decision='SELECT',native_size_inspected=True,pieces=choices))
        selected=reviewed_choice(self.root,cached['report'],decision,self.base/'selected')
        early=joint.read(selected['coverage_precheck']['path'])
        self.assertEqual(early['status'],'PASS')
        self.assertIn('selection_preview',cached)
        repeat=joint.preflight_coverage(self.root,selected['piece_plan'],self.base/'preflight')
        self.assertEqual(repeat['coverage_precheck_status'],'PASS')
        with t.capture_run(self.root,'test.real-render'), contextlib.redirect_stderr(io.StringIO()):
            rendered=joint.assemble(self.root,selected['piece_plan'])
        from assembly_core import _compose
        assembly=joint.read(Path(rendered['version'])/'layers.json')
        self.assertEqual(early,joint.read(Path(rendered['version'])/'coverage.json'))
        before=_compose(assembly)[0].tobytes()
        with t.capture_run(self.root,'test.recompose'):
            after=_compose(assembly)[0].tobytes()
        self.assertEqual(before,after)
        stages={r['stage'] for r in t.report(self.root)['stages']}
        self.assertTrue({'assembly.pipeline','assembly.render_pieces','assembly.compose','assembly.source_footprints'}<=stages)

if __name__=='__main__':unittest.main()
