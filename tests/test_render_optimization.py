"""Pixel, topology and dependency checks for the independent assembly renderer."""
import copy
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import assembly_core as core
import joint_workflow as j
import outline_workflow as outline
import render_cache
import workflow_timing
from current_fixture import reviewed_choice, CurrentRunFixture


class LocalPlacementTests(unittest.TestCase):
    def test_matches_full_canvas_bicubic_and_stamp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        rng = np.random.default_rng(11)

        def texture(name, shape):
            pixels = rng.integers(256, size=(*shape,4), dtype=np.uint8)
            pixels[::3,::7,3] = 0
            path = root/(name+'.png')
            Image.fromarray(pixels).save(path)
            return str(path)

        layers = [dict(z=i, id=str(i), piece=texture('piece'+str(i),(80,91)),
                       destination_xy=[x,y], shadow=dict(file=texture('shade'+str(i),(101,112)),
                                                        destination_xy=[x-9,y-18]))
                  for i,(x,y) in enumerate([(130,151),(115,110),(-3,-9),(300,270),(800,16)])]
        doc = dict(canvas=[344,330], layers=layers[::-1], support=dict(path=texture('base',(54,87))),
                   stamp=dict(path=texture('stamp',(10,15)),destination_xy=[226,176]))
        for size in ((344,330),(218,359)):
            for scale,tx,ty in ((1,0,0),(.5,2.5,-1.25),(.75,0,0),(1.5,3.,0.),
                                (.702643794147326,2.3,2.7),(2.,-.1,.5),(.51,1.212345,-.398)):
                with self.subTest(size=size,scale=scale):
                    doc['placement'] = dict(scale=scale, translation_pixels=[tx,ty])
                    actual = core._compose(doc, canvas_size=size)
                    subject, plain = Image.new('RGBA',size), Image.new('RGBA',size)
                    for layer in layers:
                        def full(path, origin):
                            with Image.open(path) as im:
                                pixels = im.convert('RGBA')
                            if (scale,tx,ty) == (1,0,0):
                                placed = Image.new('RGBA', size)
                                placed.paste(pixels, tuple(origin))
                                return placed
                            matrix = (1/scale,0,-tx/scale-origin[0],0,1/scale,-ty/scale-origin[1])
                            return pixels.transform(size, Image.Transform.AFFINE, matrix, Image.Resampling.BICUBIC)
                        shade = layer['shadow']
                        subject = Image.alpha_composite(subject,full(shade['file'],shade['destination_xy']))
                        placed = full(layer['piece'],layer['destination_xy'])
                        subject = Image.alpha_composite(subject,placed)
                        plain = Image.alpha_composite(plain,placed)
                    base = core.rgb(doc['support']['path']).resize(size,Image.Resampling.LANCZOS).convert('RGBA')
                    rgb = Image.alpha_composite(base,subject)
                    with Image.open(doc['stamp']['path']) as im:
                        rgb.alpha_composite(im,(round(226*size[0]/344),round(176*size[1]/330)))
                    for a,b in zip(actual,(rgb.convert('RGB'),subject,plain)):
                        self.assertTrue(np.array_equal(a,b))
                    self.assertEqual([l['id'] for l in actual[3]],[l['id'] for l in layers])

    def test_clips_both_exact_and_precision_sensitive_transforms(self):
        for s in (.5,.75):
            work = dict(warp_pixels=0)
            placed, xy = core._placed_asset(Image.new('RGBA',(20,24)),(310,220),(900,800),(s,0,0),work)
            self.assertLess(placed.width*placed.height, 32**2)
            self.assertLess(work['warp_pixels'],900*800)
            self.assertGreater(min(xy),0)
            if s == .5:
                self.assertEqual(work['warp_pixels'],placed.width*placed.height)


class LocalAuditTests(unittest.TestCase):
    def test_matches_dense_reports_for_holes_and_transmitting_overlaps(self):
        labels = np.zeros((30,45),np.int32)
        labels[5:25,5:30] = 1
        labels[10:20,15:25] = 0
        labels[5:25,30:40] = 2
        features = [dict(id='hole',kind='hole',bbox=[14,9,26,21],points=[dict(xy=[20,15],owner=0)]),
                    dict(id='join',kind='connection',ids=[1,2],bbox=[3,3,43,12],points=[[7,7],[36,7]]),
                    dict(id='outside',kind='part',ids=[2],bbox=[1,1,3,3])]
        boxes = {1:(4,5,33,25),2:(28,4,40,26)}
        for problem in ('intact','filled','opened','pinhole'):
            masks = {k:np.uint8(labels==k)*255 for k in boxes}
            masks[1][5:25,30:32] = 128
            masks[2][5:25,28:31] = [127,128,254]
            if problem == 'filled':
                masks[1][10:20,15:25] = 255
            if problem == 'opened':
                masks[1][5:11,19:21] = 0
            if problem == 'pinhole':
                masks[1][8,8] = 0
            local = {k:masks[k][y:b,x:r] for k,(x,y,r,b) in boxes.items()}
            for order in ([1,2],[2,1]):
                survival,features_report,coverage = outline.paper_reports(labels,local,boxes,order,features,2.)
                self.assertEqual(features_report,outline.rendered_feature_report(labels,masks,order,features))
                self.assertEqual(coverage,outline.coverage_report(labels,masks,2.,antialias_px=3.))
                self.assertEqual(features_report['features'][0]['status'],
                                 'FAIL' if problem in ('filled','opened') else 'PASS')
                above = np.ones(labels.shape,np.float32)
                for key in reversed(order):
                    alpha = masks[key].astype(np.float32)/255
                    self.assertEqual(survival[str(key)],int(np.count_nonzero(alpha*above>=.5)))
                    above *= 1-alpha
        with self.assertRaisesRegex(ValueError,'matching in-canvas'):
            outline.paper_reports(labels,local,{**boxes,1:(0,0,42,21)},order,features,2.)


class RenderDependencyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plan = dict(canvas=[120,96], spatial_scale=1.)
        self.preset = core.production_preset(self.plan)
        self.piece = dict(id='1',paper_seed=30,edge_seed=47,material_family='newsprint')
        self.box = [6,7,106,87]
        self.cut = np.zeros((80,100),np.uint8)
        self.cut[8:-8,6:-6] = 255
        self.lower = np.zeros((96,120),np.float32)
        self.raw = Image.new('RGB',(100,80),'navy')
        self.grade = Image.new('RGB',(100,80),'blue')
        self.support = Image.new('RGB',(120,96),'white')

    def render(self, **changes):
        cache = render_cache.RenderCache(self.root)
        p = {**self.piece, **changes.get('piece',{})}
        preset = changes.get('preset',self.preset)
        edge = core._edge_products(cache,p,self.plan,preset,self.cut,self.box,self.lower,990)
        backing = changes.get('support',self.support)
        core._paper_products(cache,p,self.plan,preset,backing,render_cache.pixels(backing),edge,
                             changes.get('raw',self.raw),changes.get('grade',self.grade),
                             dict(sha256=changes.get('source','a')),
                             changes.get('transform',[1.,0,8,0,1.,10]))
        return cache.report()

    def misses(self, *expected, **changes):
        stats = self.render(**changes)
        self.assertEqual({k for k in render_cache.KINDS if stats[k+'_misses']},set(expected))
        for k in render_cache.KINDS:
            self.assertEqual(stats[k+'_misses']+stats[k+'_hits'],1)

    def test_dependency_changes(self):
        self.misses(*render_cache.KINDS)
        self.misses()
        self.misses('piece',grade=self.raw)
        self.misses('piece','ungraded',raw=self.grade)
        self.misses('piece','ungraded',source='b')
        self.misses('piece','ungraded',transform=[1.,0,8,0,1.,11])
        self.misses('piece','core',support=Image.new('RGB',self.support.size,'ivory'))
        self.misses('piece','core',piece=dict(paper_seed=31))
        preset = copy.deepcopy(self.preset)
        preset['shadow']['cast_strength'] *= .6
        self.misses('shadow',preset=preset)
        self.misses('edge','piece','ungraded',piece=dict(edge_options=dict(exposure_scale=0.)))
        self.lower[:,:] = 1
        self.misses()  # v6 does not read the lower sheet
        self.cut[30:46,20:42] = 0
        self.misses('edge','shadow','piece','ungraded')
        self.assertEqual(self.render(piece=dict(edge_seed=91))['edge_misses'],1)
        self.plan['spatial_scale'] = .8
        stats = self.render()
        self.assertEqual((stats['edge_misses'],stats['shadow_misses']),(1,1))

    def test_coupled_edges_depend_only_on_their_local_lower_mask(self):
        self.preset = core.load_preset(core.PRESET_PATH.with_name('accepted-paper-v4.json'))
        self.assertEqual(self.render()['edge_misses'],1)
        self.lower[0,0] = 1
        self.assertEqual(self.render()['edge_hits'],1)
        self.lower[8:40,10:34] = 1
        self.assertEqual(self.render()['edge_misses'],1)

    def test_corrupt_or_missing_assets_versions_and_engine(self):
        self.render()
        cache = self.root/'.render-cache'
        manifest = next((cache/'piece').rglob('*.json'))
        digest = json.loads(manifest.read_bytes())['body']['png']['piece']
        blob = cache/'png'/digest[:2]/(digest+'.png')
        old = blob.read_bytes()
        blob.write_bytes(b'broken')
        stats = self.render()
        self.assertEqual((stats['piece_misses'],stats['render_cache_errors']),(1,1))
        self.assertEqual(blob.read_bytes(),old)
        manifest.write_bytes(b'{}')
        self.misses('piece')
        blob.unlink()
        self.misses('piece')
        with patch.object(render_cache,'VERSION',render_cache.VERSION+1):
            self.misses(*render_cache.KINDS)
        with patch.object(render_cache,'environment',return_value={'python':'different'}):
            self.misses(*render_cache.KINDS)
        self.misses()
        shutil.rmtree(cache)
        self.misses(*render_cache.KINDS)

    def test_cache_write_failure_does_not_hide_render_errors(self):
        with patch.object(render_cache,'_atomic',side_effect=OSError('read only')):
            self.assertEqual(self.render()['render_cache_errors'],5)
        with patch.object(core,'paper_core',side_effect=ValueError('render failure')):
            with self.assertRaisesRegex(ValueError,'render failure'):
                self.render()


class AssemblyReuseTests(CurrentRunFixture,unittest.TestCase):
    recording = 'full'

    def select(self):
        plan,_ = self.ready_for_materials()
        report = plan.parent/'material-precheck/material-search.json'
        choices = j.read(j.read(report)['allocation_precheck']['path'])['candidate_ids']
        decision = self.put('choices.json',dict(report_sha256=j.sha256(report),reviewer='fixture',
            native_size_inspected=True, decision='SELECT',
            pieces={k:dict(candidate_id=v,evidence='Native fixture marks inspected.') for k,v in choices.items()}))
        return reviewed_choice(self.root,report,decision,self.base/'chosen')

    def test_reuse_does_not_shortcut_verification_or_link_delivery_to_cache(self):
        import case_budget
        selected = self.select()
        path = selected['piece_plan']
        self.assertEqual(selected['render_cache']['edge_misses'],2)
        with patch.object(core,'_piece_edges',side_effect=AssertionError('edge recomputed')):
            preflight = j.preflight_coverage(self.root,path,self.base/'preflight')
            self.assertEqual(preflight['render_cache']['edge_hits'],2)
            first = j.assemble(self.root,path)
            with patch.object(core,'_compose',wraps=core._compose) as compose, \
                 patch.object(core,'sample_source',wraps=core.sample_source) as sample, \
                 patch.object(core,'_source_footprints',wraps=core._source_footprints) as stock, \
                 patch.object(outline,'paper_reports',wraps=outline.paper_reports) as reports, \
                 patch.object(core,'_finished_piece',side_effect=AssertionError('recomputed')):
                with workflow_timing.capture_run(self.root,'verified.repeat'):
                    repeat = j.assemble(self.root,path)
            self.assertEqual((sample.call_count,stock.call_count,reports.call_count,compose.call_count),(2,1,1,2))
        for k in render_cache.KINDS:
            self.assertEqual(repeat['render_cache'][k+'_hits'],2)
        stages = {r['stage']:r for r in workflow_timing.report(self.root)['stages']}
        self.assertEqual(stages['assembly.render_pieces']['counters'],repeat['render_cache'])
        self.assertEqual(stages['assembly.compose']['count'],2)
        self.assertEqual(stages['assembly.paper_reports']['count'],1)
        self.assertGreater(stages['assembly.compose']['process_peak_rss_bytes'],0)
        self.assertGreater(stages['assembly.compose']['counters']['composite_pixels'],0)
        self.assertEqual(case_budget.snapshot(j.read(self.root/'run.json'))['assemblies']['used'],2)
        self.assertEqual(repeat['status'],'AWAITING_FINAL_REVIEW')
        self.assertEqual(j.sha256(first['final']),j.sha256(repeat['final']))
        a,b = (Path(item['version']) for item in (first,repeat))
        self.assertNotEqual(a,b)
        for name in ('coverage','rendered-features','rendered-piece-survival','validation'):
            self.assertEqual(j.read(a/(name+'.json')),j.read(b/(name+'.json')))
        layers = j.read(b/'layers.json')
        for x,y in zip(j.read(a/'layers.json')['layers'],layers['layers']):
            self.assertEqual(x['edge_render'],y['edge_render'])
            self.assertEqual(x['edge_render']['execution']['render']['status'],'SUCCESS')
            for asset in ('piece','ungraded_piece','paper_mask','ink_mask','visible_mask','cut_mask'):
                self.assertFalse(Path(x[asset]).samefile(y[asset]))
                self.assertEqual(j.sha256(x[asset]),j.sha256(y[asset]))
        with workflow_timing.capture_run(self.root,'verified.layout'):
            core._compose(layers,transform=(.51,-11.25,16.75))
        spans = {r['stage']:r for r in workflow_timing.report(self.root)['stages']}
        counters = spans['assembly.compose']['counters']
        self.assertTrue(0 < counters['warp_pixels'] < counters['full_warp_pixels'])
        shutil.rmtree(self.root/'.render-cache')
        for version in (a,b):
            self.assertTrue(all(j.sha256(row['path']) == row['sha256'] for row in j.read(version/'asset-hashes.json')))
            self.assertTrue(np.array_equal(core._compose(j.read(version/'layers.json'))[0],core.rgb(version/'final-collage.png')))

    def test_warm_cache_rejects_altered_source_and_review(self):
        selected = self.select()
        path = selected['piece_plan']
        first = j.assemble(self.root,path)
        source = j.read(Path(first['version'])/'layers.json')['layers'][0]['source']['original_path']
        review = j.read(path)['material_candidate_review']['path']
        for evidence in map(Path,(source,review)):
            saved = evidence.read_bytes()
            try:
                evidence.write_bytes(saved+b'changed')
                with self.assertRaisesRegex(ValueError,'changed|stale|mismatch|bound'):
                    j.assemble(self.root,path)
            finally:
                evidence.write_bytes(saved)
