import json,sys,tempfile,unittest
from pathlib import Path
import numpy as np
from PIL import Image
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
from revise_paper_edges import render_masks,revise,digest,topology
from programmatic_render import load_preset,contact_shadow

class EdgeRevisionTest(unittest.TestCase):
 def setUp(self):
  self.cut=np.zeros((70,90),bool);self.cut[10:60,10:80]=True
  self.paper=np.uint8(self.cut)*255;self.ink=self.paper.copy();self.edit=np.zeros_like(self.cut);self.edit[10:16,20:70]=True
  self.width=np.ones(self.cut.shape)*2;self.retreat=np.ones(self.cut.shape)*1.1
 def test_exterior_can_retreat_and_body_is_frozen(self):
  p,i,g=render_masks(self.cut,self.paper,self.ink,self.edit,self.width,self.retreat,42)
  self.assertFalse(g);self.assertLess(p[self.edit].sum(),self.paper[self.edit].sum())
  self.assertTrue(np.array_equal(p[~self.edit],self.paper[~self.edit]));self.assertTrue(np.array_equal(i[~self.edit],self.ink[~self.edit]));self.assertFalse(p[~self.cut].any());self.assertTrue((i<=p).all())
 def test_print_width_does_not_move_paper(self):
  p,i,_=render_masks(self.cut,self.paper,self.ink,self.edit,self.width,self.retreat,42)
  p2,i2,_=render_masks(self.cut,self.paper,self.ink,self.edit,self.width*2,self.retreat,42)
  self.assertTrue(np.array_equal(p,p2));self.assertLess(i2.sum(),i.sum())
 def test_topology_guard_reports_blocked_tear(self):
  cut=np.zeros((30,30),bool);cut[5:25,5:12]=True;cut[5:25,18:25]=True;cut[14:16,10:20]=True
  old=np.uint8(cut)*255
  p,i,g=render_masks(cut,old,old,cut,np.ones(cut.shape),np.ones(cut.shape)*2,3)
  self.assertTrue(g);self.assertEqual(topology(p>127),topology(old>127));self.assertTrue((i<=p).all())
 def test_invalid_distances_rejected(self):
  for value in (-1,np.nan):
   with self.assertRaises(ValueError):render_masks(self.cut,self.paper,self.ink,self.edit,np.full(self.cut.shape,value),self.retreat,1)
 def test_export_freezes_history_and_untouched_layers(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp).resolve();baseline=root/'base';baseline.mkdir();size=(90,70);preset=load_preset()
   Image.new('RGB',size,(245,240,225)).save(baseline/'support.png');Image.new('RGB',size,(45,90,135)).save(baseline/'source.png')
   raw=Image.open(baseline/'source.png').convert('RGBA');raw.putalpha(Image.fromarray(self.ink));raw.save(baseline/'raw.png');raw.save(baseline/'piece.png')
   for name,a in [('cut',self.paper),('visible',self.paper),('paper',self.paper),('ink',self.ink)]:Image.fromarray(a).save(baseline/(name+'.png'))
   shadow,rec=contact_shadow(Image.fromarray(self.paper),preset);shadow.save(baseline/'shadow.png')
   l={'id':'0001','z':0,'destination_xy':[0,0],'size':list(size),'family':'test','grading_group':'test','edge_seed':9,'paper_seed':12,'source':{'path':'source.png','sha256':digest(baseline/'source.png')},'source_from_local_affine':[1,0,0,0,1,0],'source_from_canvas_affine':[1,0,0,0,1,0],**{key:name+'.png' for key,name in [('piece','piece'),('ungraded_piece','raw'),('cut_mask','cut'),('visible_mask','visible'),('paper_mask','paper'),('ink_mask','ink')]},'shadow':{**rec,'file':'shadow.png','destination_xy':[-4,-4]}}
   l2=dict(l,id='0002',z=2);doc={'canvas':list(size),'support':{'path':'support.png'},'layers':[l,l2]}
   (baseline/'layers.json').write_text(json.dumps(doc));profile={'luminance_lut':list(range(256)),'source_chroma_mean':[128,128],'target_chroma_mean':[128,128],'chroma_scale':[1,1]};(baseline/'grading.json').write_text(json.dumps({'test':profile}));(baseline/'preset.json').write_text(json.dumps(preset))
   np.savez(root/'fields.npz',editable=self.edit,exposure_px=self.width,retreat_px=self.retreat)
   cfg={'layers':'base/layers.json','grading':'base/grading.json','preset':'base/preset.json','distance_space':'local_asset_pixels','pieces':{'0002':{'fields':'fields.npz','edge_kind':'exterior','reason':'test exposed top edge'}}};(root/'config.json').write_text(json.dumps(cfg))
   before={p.name:digest(p) for p in baseline.iterdir()};report=revise(root/'config.json',root/'out');self.assertTrue(report['exact_layer_reconstruction']);self.assertEqual(report['interior_uncovered_pixels'],0);self.assertEqual(before,{p.name:digest(p) for p in baseline.iterdir()})
   result=json.loads((root/'out/layers.json').read_text());self.assertEqual(result['layers'][0]['piece'],str(baseline/'piece.png'));self.assertNotEqual(result['layers'][1]['piece'],str(baseline/'piece.png'))
   edge=result['layers'][1]['edge_render'];self.assertEqual(edge['effective_edge'],preset['edge'])
   self.assertEqual(edge['execution']['render']['status'],'SUCCESS');self.assertNotIn('calibration',edge['execution'])
   with self.assertRaises(ValueError):revise(root/'config.json',root/'out')
   # Compiled eye controls must survive the actual revision/export path, not
   # merely reach render_masks in isolation. Keep the other layer frozen.
   np.savez(root/'eye-fields.npz',editable=self.edit,exposure_px=np.zeros(self.cut.shape),retreat_px=self.retreat*.2)
   cfg['pieces']['0002'].update(fields='eye-fields.npz',expose_core=False,edge_noise_scale=.25)
   (root/'eye-config.json').write_text(json.dumps(cfg))
   eye_report=revise(root/'eye-config.json',root/'eye-out')
   self.assertTrue(eye_report['exact_layer_reconstruction'])
   eye=json.loads((root/'eye-out/layers.json').read_text())
   self.assertEqual(eye['layers'][0]['piece'],str(baseline/'piece.png'))
   pa=np.asarray(Image.open(eye['layers'][1]['paper_mask']));ia=np.asarray(Image.open(eye['layers'][1]['ink_mask']))
   np.testing.assert_array_equal(pa[self.edit],ia[self.edit])
   actual=eye['layers'][1]['edge_render']['execution']['render']['configuration']
   self.assertFalse(actual['expose_core']);self.assertEqual(actual['edge_noise_scale'],.25)
 def test_final_output_fields_are_compensated_from_bound_placement(self):
  with tempfile.TemporaryDirectory() as tmp:
   root=Path(tmp).resolve();baseline=root/'base';baseline.mkdir();size=(90,70);preset=load_preset()
   Image.new('RGB',size,(245,240,225)).save(baseline/'support.png');Image.new('RGB',size,(45,90,135)).save(baseline/'source.png')
   raw=Image.open(baseline/'source.png').convert('RGBA');raw.putalpha(Image.fromarray(self.ink));raw.save(baseline/'raw.png');raw.save(baseline/'piece.png')
   for name,a in [('cut',self.paper),('visible',self.paper),('paper',self.paper),('ink',self.ink)]:Image.fromarray(a).save(baseline/(name+'.png'))
   shadow,rec=contact_shadow(Image.fromarray(self.paper),preset);shadow.save(baseline/'shadow.png')
   layer={'id':'0001','z':0,'destination_xy':[0,0],'size':list(size),'family':'test','grading_group':'test','edge_seed':9,'paper_seed':12,
          'source':{'path':'source.png','sha256':digest(baseline/'source.png')},'source_from_local_affine':[1,0,0,0,1,0],
          'source_from_canvas_affine':[1,0,0,0,1,0],**{key:name+'.png' for key,name in [('piece','piece'),('ungraded_piece','raw'),('cut_mask','cut'),('visible_mask','visible'),('paper_mask','paper'),('ink_mask','ink')]},
          'shadow':{**rec,'file':'shadow.png','destination_xy':[-4,-4]},'edge_render':{'spatial_scale':1.}}
   doc={'run_id':'placement-aware-test','canvas':list(size),'support':{'path':'support.png'},'layers':[layer]};(baseline/'layers.json').write_text(json.dumps(doc))
   profile={'luminance_lut':list(range(256)),'source_chroma_mean':[128,128],'target_chroma_mean':[128,128],'chroma_scale':[1,1]}
   (baseline/'grading.json').write_text(json.dumps({'test':profile}));(baseline/'preset.json').write_text(json.dumps(preset))
   exposure=np.zeros(self.cut.shape,np.float32);retreat=np.zeros(self.cut.shape,np.float32);exposure[self.edit]=2;retreat[self.edit]=.5
   np.savez(root/'fields.npz',editable=self.edit,exposure_px=exposure,retreat_px=retreat)
   placement={'run_id':'placement-aware-test','method':'programmatic_layer_reflow','scale':.5,'translation_pixels':[0,0],'canvas':[45,35],
              'assembly_manifest_sha256':digest(baseline/'layers.json')};(root/'placement.json').write_text(json.dumps(placement))
   cfg={'layers':'base/layers.json','grading':'base/grading.json','preset':'base/preset.json','distance_space':'final_output_pixels',
        'placement_record':'placement.json','pieces':{'0001':{'fields':'fields.npz','edge_kind':'exterior','reason':'final-size reviewed tear'}}}
   (root/'config.json').write_text(json.dumps(cfg));report=revise(root/'config.json',root/'out')
   result=json.loads((root/'out/layers.json').read_text());edge=result['layers'][0]['edge_render']
   self.assertEqual(edge['distance_space'],'final_output_pixels');self.assertEqual(edge['placement_scale'],.5)
   self.assertEqual(edge['requested_exposure_px']['max'],2.);self.assertEqual(edge['local_exposure_px']['max'],4.)
   self.assertTrue((root/'out/placed-final-collage.png').is_file());self.assertEqual(report['placed_final_sha256'],digest(root/'out/placed-final-collage.png'))

if __name__=='__main__':unittest.main()
