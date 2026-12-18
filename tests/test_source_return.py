"""Source-return page: completeness checks, fixed template and real-browser layout."""
import contextlib
import copy
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from base64 import b64decode
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import joint_workflow as j
import source_return as sr
from source_return_title import torn_title_cut
from source_return_appearance import grade_reference
import current_fixture as cf

ROOT = Path(__file__).resolve().parents[1]
CHROME = Path(os.environ.get('CHROME') or next((p for p in (
    '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
    '/Applications/Chromium.app/Contents/MacOS/Chromium',
    *(shutil.which(name) for name in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser'))
) if p and Path(p).is_file()), ''))
TEXT = dict(title='青椒的来处', lede='两张素材照片撕成的纸片，拼成一只青椒。', start='完整拼贴', middle='纸片飞回照片', end='照片恢复完整')


class SilhouetteTests(unittest.TestCase):
    def test_outline_includes_openings_and_disconnected_shapes(self):
        mask = np.zeros((90, 120), np.uint8)
        mask[5:85, 5:85] = 1
        mask[25:65, 25:65] = 0
        mask[35:55, 35:55] = 1
        mask[15:35, 95:110] = 1
        path = sr._silhouette_path(mask)
        self.assertEqual(path.count('M'), 4)
        self.assertEqual(path.count('Z'), 4)


class TitleEdgeTests(unittest.TestCase):
    def test_torn_core_is_local_to_the_edge_and_preserves_a_thin_stroke(self):
        cut = np.zeros((100, 160), dtype=bool)
        cut[14:35, 9:149] = True
        cut[60:62, 20:144] = True
        rgb = np.full((*cut.shape, 3), 38., dtype=float)
        rgba = np.asarray(torn_title_cut(rgb, cut, 42))
        alpha, red = rgba[:, :, 3], rgba[:, :, 0]
        self.assertFalse(alpha[~cut].any())
        self.assertTrue(np.any((alpha > 0) & (alpha < 255)))
        self.assertTrue(np.any((red > 140) & (alpha > 140)))
        self.assertEqual(red[24, 70], 38)
        self.assertTrue(np.all(red[60:62, 30:134] == 38))
        self.assertTrue(np.all(alpha[60:62, 30:134].max(axis=0) > 127))


class GradeReferenceTests(unittest.TestCase):
    def test_recorded_median_and_curve_are_used_without_inventing_contrast(self):
        profile = dict(source_lab_median=[202, 128, 130], luminance_gain=1,
                       luminance_lut=[x - 85 for x in range(256)],
                       source_chroma_mean=[128, 130], target_chroma_mean=[141, 107],
                       chroma_scale=[1, 1])
        ref = grade_reference(profile, None, None)
        self.assertEqual(ref, dict(source=[79.216, 0, 2], target=[45.882, 13, -21], gain=1))

    def test_historical_curve_uses_only_the_original_ink(self):
        profile = dict(luminance_lut=[x / 2 for x in range(256)],
                       source_chroma_mean=[128, 128], target_chroma_mean=[128, 128],
                       chroma_scale=[1, 1])
        raw = Image.new('RGB', (3, 1), 'white')
        raw.putpixel((1, 0), (0, 0, 0))
        ref = grade_reference(profile, raw, np.array([[0, 255, 0]], dtype=np.uint8))
        self.assertEqual(ref, dict(source=[0, 0, 0], target=[0, 0, 0], gain=.5))


class AssembledRun(cf.TwoSheetRunFixture):
    """Run the real route through assembly and return the version folder."""

    def assembled_version(self):
        plan, roles = self.ready_for_materials()
        with contextlib.redirect_stdout(io.StringIO()):
            search = j.search(self.root, plan, self.base / 'search', roles)
        report = j.read(search['report'])
        rows = {key: {'candidate_id': j.read(src['path'])['candidates'][0]['id'], 'evidence': 'Fixture choice.'}
                for key, src in report['proposals'].items()}
        decisions = self.put('decisions.json', {'report_sha256': j.sha256(search['report']), 'reviewer': 'fixture',
                                                'native_size_inspected': True, 'decision': 'SELECT', 'pieces': rows})
        chosen = cf.reviewed_choice(self.root, search['report'], decisions, self.base / 'chosen')
        with contextlib.redirect_stderr(io.StringIO()):
            return Path(j.assemble(self.root, chosen['piece_plan'])['version'])

    def text(self, **changes):
        return self.put('story-text.json', dict(TEXT, **changes))


class SourceReturnBuildTests(AssembledRun, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.version = self.assembled_version()

    def page_data(self, page):
        line = next(l for l in Path(page).read_text().split('\n') if l.startswith('const DATA='))
        return json.loads(line[len('const DATA='):-1])

    def test_every_recorded_paper_and_source_is_on_the_page(self):
        result = sr.build(self.version, self.text(), self.base / 'page')
        page = Path(result['viewer']).read_text()
        self.assertIn((sr.ASSETS / 'vendor/NOTICES.txt').read_text(), page)
        self.assertIn('Modified for Chigiri-e Paper Collage', page)
        layers = j.read(self.version / 'layers.json')['layers']
        data = self.page_data(result['viewer'])
        self.assertEqual(len(data['pieces']), len(layers))
        # Both halves of the fixture share an edge. Only the perimeter is drawn.
        self.assertEqual(data['silhouette'].count('M'), 1)
        self.assertEqual(data['silhouette'].count('Z'), 1)
        self.assertEqual(len(data['sources']), len({l['source']['original_sha256'] for l in layers}))
        self.assertEqual(sum(s['count'] for s in data['sources']), len(layers))
        audit = j.read(result['report'])
        self.assertTrue(all(row['affine_round_trip_error'] < 1e-6 for row in audit['mapping']))
        grading_path = self.version / 'color-grading.json'
        self.assertEqual(audit['grading_files'], {str(grading_path): j.sha256(grading_path)})
        grading = j.read(grading_path)
        grid = sr._grade_grid()
        for piece in data['pieces']:
            expected = sr.apply_grade(grid, grading['candidate-' + piece['id']]).tobytes()
            actual = grid.tobytes() if piece['grade'] is None else b64decode(data['grades'][piece['grade']])
            self.assertEqual(actual, expected)
        for ref in [data['support'], data['final'], *(s['image'] for s in data['sources']),
                    *(p[k] for p in data['pieces'] for k in ('piece', 'raw', 'hole'))]:
            self.assertTrue((self.base / 'page' / ref).is_file(), ref)

    def test_title_cuts_follow_font_and_reference_this_cases_photos(self):
        font = sr.ASSETS / 'fonts/ChildFunSans.ttf'
        text = self.text(title='海上归舟')
        guides = {'font_sha256': j.sha256(font), 'glyphs': {'上': [
            [[0, 0], [100, 0], [100, 70], [0, 70]],
            [[0, 70], [100, 70], [100, 100], [0, 100]]]}}
        self.put('title-strokes.json', guides)
        with patch.dict('os.environ', NEWSPAPER_TITLE_FONT=''):
            page = Path(sr.build(self.version, text, self.base / 'title-page')['viewer'])
        data = self.page_data(page)
        self.assertEqual(j.read(page.parent / 'title-strokes.json'), guides)
        sources_used = set()
        paths = []
        self.assertEqual(len(data['titleGlyphs']), 4)
        for char, asset in zip('海上归舟', data['titleGlyphs']):
            svg = ET.parse(page.parent / asset['image'])
            self.assertEqual(svg.find('{*}title').text, char)
            self.assertEqual(svg.find('{*}g').get('data-font-sha256'), j.sha256(font))
            outline = svg.find('.//{*}mask/{*}path')
            self.assertGreater(float(outline.get('stroke-width')), 0)
            paths.append(outline.get('d'))
            cuts = svg.findall('.//{*}image')
            self.assertGreaterEqual(len(cuts), 2)
            if char == '上':
                self.assertEqual(len(cuts), 2)
            for cut in cuts:
                source = int(cut.get('data-source'))
                self.assertIn(source, range(1, len(data['sources']) + 1))
                sources_used.add(source)
                x0, y0, x1, y1 = map(float, cut.get('data-crop').split(','))
                self.assertTrue(0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1)
                self.assertTrue(cut.get('href').startswith('data:image/png;base64,'))
        self.assertEqual(len(set(paths)), 4)
        self.assertEqual(len(sources_used), 2)

    def test_mixed_title_uses_tape_flow_for_the_english_phrase(self):
        text = self.text(title='晚霞 Wings at Dusk')
        with patch.dict('os.environ', NEWSPAPER_TITLE_FONT=''):
            page = Path(sr.build(self.version, text, self.base / 'mixed-title')['viewer'])
        assets = self.page_data(page)['titleGlyphs']
        self.assertEqual([a['text'] for a in assets], ['晚', '霞', ' ', 'Wings at Dusk'])
        for asset, font in [(assets[0], 'ChildFunSans.ttf'), (assets[-1], 'TapeFlow.ttf')]:
            svg = ET.parse(page.parent / asset['image'])
            self.assertEqual(svg.find('{*}g').get('data-font-sha256'), j.sha256(sr.ASSETS/'fonts'/font))
            self.assertTrue(svg.findall('.//{*}image'))

    def test_template_part_is_identical_across_cases_and_generation_is_deterministic(self):
        first = sr.build(self.version, self.text(), self.base / 'first')
        again = sr.build(self.version, self.text(), self.base / 'again')
        self.assertEqual(Path(first['viewer']).read_bytes(), Path(again['viewer']).read_bytes())
        other = sr.build(self.version, self.text(title='另一张画', lede='不同主题的文字只填进固定位置。'), self.base / 'other')
        template = sr.load_template()
        for page in (first['viewer'], other['viewer']):
            self.assertEqual(sr.template_body(Path(page).read_text(encoding='utf-8')), template)

    def test_story_text_is_bounded_plain_text_without_numbers(self):
        for change, message in ((dict(title='一百九十六片纸 196'), 'numbers'), (dict(lede='长' * 91), 'exceeds'),
                                (dict(start=''), 'nonempty'), (dict(extra='多余'), 'unknown')):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, message):
                sr.validate_text(dict(TEXT, **change))
        # Markup in copy stays inert text: it is JSON-encoded and shown with textContent.
        result = sr.build(self.version, self.text(title='</script><b>纸</b>'), self.base / 'markup')
        page = Path(result['viewer']).read_text(encoding='utf-8')
        self.assertNotIn('</script><b>', page)
        self.assertIn('glyph.textContent=asset.text', page)

    def test_incomplete_or_untraceable_assemblies_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'fresh source-return folder'):
            out = self.base / 'used';out.mkdir();(out / 'keep.txt').write_text('earlier page')
            sr.build(self.version, self.text(), out)
        layers_path = self.version / 'layers.json'
        original = layers_path.read_text()
        cases = {
            'treated sources': lambda a: a['layers'][0]['source'].update(treatment='posterize'),
            'original source changed': lambda a: a['layers'][0]['source'].update(original_sha256='0' * 64),
            'outside its original photo': lambda a: a['layers'][0].update(
                source_from_local_affine=[1, 0, 10_000, 0, 1, 0]),
            'not an orientation-preserving': lambda a: a['layers'][0].update(source_from_local_affine=[-1, 0, 0, 0, 1, 0]),
        }
        for message, mutate in cases.items():
            with self.subTest(case=message):
                assembly = json.loads(original);mutate(assembly);layers_path.write_text(json.dumps(assembly))
                with self.assertRaisesRegex(ValueError, message):
                    sr.build(self.version, self.text(), self.base / ('bad-' + message.split()[0]))
        layers_path.write_text(original)
        with self.assertRaisesRegex(ValueError, 'real assembled version'):
            sr.build(self.base / 'not-a-version', self.text(), self.base / 'none')

    def test_run_entry_uses_the_selected_best_version_or_an_explicit_one(self):
        with self.assertRaisesRegex(ValueError, 'no assembled version selected'):
            sr.build_for_run(self.root, self.text(), output_dir=self.base / 'unselected')
        result = sr.build_for_run(self.root, self.text(), version=self.version, output_dir=self.base / 'explicit')
        self.assertEqual(result['status'], 'SOURCE_RETURN_READY')
        self.assertEqual(j.read(result['report'])['version'], str(self.version))

    def test_compact_export_keeps_identical_html_and_reuses_it_without_image_copies(self):
        text = self.text()
        full = sr.build(self.version, text, self.base / 'full-page')
        compact = sr.build_for_run(self.root, text, version=self.version)
        page = Path(compact['viewer'])
        self.assertEqual(page.read_bytes(), Path(full['viewer']).read_bytes())
        self.assertFalse((page.parent / 'images').exists())
        self.assertEqual(sr.build_for_run(self.root, text, version=self.version), compact)


    def test_default_export_reuses_current_complete_page(self):
        run_path = self.root / 'run.json'
        run = j.read(run_path)
        run['recording_mode'] = 'full'
        run['best_valid_version'] = str(self.version)
        j.write(run_path, run)

        first = sr.build_for_run(self.root, self.text())
        self.assertEqual(Path(first['viewer']).parent, self.version / 'source-return')
        self.assertEqual(sr.build_for_run(self.root, self.text(title='  青椒的来处  ')), first)

        Path(first['viewer']).parent.joinpath('images', 'final.png').unlink()
        replacement = sr.build_for_run(self.root, self.text())
        self.assertEqual(Path(replacement['viewer']).parent, self.version / 'source-return-2')
        self.assertTrue(Path(first['viewer']).is_file())
        self.assertEqual(sr.build_for_run(self.root, self.text()), replacement)

        images = Path(replacement['viewer']).parent / 'images'
        shutil.copyfile(images / 'piece-0.png', images / 'final.png')
        restored = sr.build_for_run(self.root, self.text())
        self.assertEqual(Path(restored['viewer']).parent, self.version / 'source-return-3')
        self.assertEqual(sr.build_for_run(self.root, self.text()), restored)

        updated_text = self.text(title='青椒的回程')
        updated = sr.build_for_run(self.root, updated_text)
        self.assertEqual(Path(updated['viewer']).parent, self.version / 'source-return-4')
        self.assertEqual(sr.build_for_run(self.root, updated_text), updated)

        original = Path(j.read(updated['report'])['mapping'][0]['original'])
        with original.open('ab') as file:
            file.write(b'changed')
        with self.assertRaisesRegex(ValueError, 'original source changed since assembly'):
            sr.build_for_run(self.root, updated_text)


@unittest.skipUnless(CHROME.is_file() and shutil.which('node'), 'needs local Chrome and Node for the browser check')
class SourceReturnBrowserTests(AssembledRun, unittest.TestCase):
    """The artwork stays fixed while every source and paper remains reachable."""

    def check(self, page, *viewports, shots=None):
        args = ['node', str(ROOT / 'skills' / 'chigiri-e-paper-collage' / 'scripts' / 'check_source_return.mjs'), str(page), *viewports]
        if shots:
            args.extend(['--shots', str(shots)])
        out = subprocess.run(args,
                             capture_output=True, text=True, timeout=180)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])
        return [json.loads(line) for line in out.stdout.splitlines() if line.strip()]

    def assert_page_works(self, result):
        layout = result['layout']
        self.assertEqual(result['ready'], '1')
        self.assertEqual(result['errors'], [])
        self.assertTrue(result['noScroll'], 'only the source panel may scroll on desktop')
        self.assertTrue(layout['artInside'])
        self.assertTrue(layout['photosReachable'])
        self.assertGreaterEqual(layout['photoScale'], .9 - 1e-6)
        self.assertTrue(layout['endsInside'])
        self.assertEqual(layout['overlaps'], 0)
        self.assertEqual(result['hoverStart']['hover'], result['hoverStart']['expected'])
        self.assertEqual(result['hoverEnd']['hover'], result['hoverEnd']['expected'])
        self.assertTrue(result['detail']['open'])
        self.assertEqual(result['complete']['progress'], 1)
        self.assertEqual(result['complete']['status'], f"{layout['pieces']}/{layout['pieces']}")
        # Reset and return-all animate through intermediate states rather than jumping.
        self.assertTrue(0.5 < result['complete']['mid'] < 1, result['complete'])
        self.assertTrue(0 < result['reset']['mid'] < 1, result['reset'])
        self.assertEqual(result['reset']['progress'], 0)

    def test_landscape_page_fits_one_laptop_screen_and_controls_work(self):
        version = self.assembled_version()
        reframed = j.reframe(self.root, version, scale=.8, offset=(20, -15))['version']
        page = sr.build_for_run(self.root, self.text(), version=reframed)['viewer']
        shared = self.base / 'shared.html'
        shutil.copyfile(page, shared)
        for result in self.check(shared, '1440x900', '1920x1080'):
            with self.subTest(viewport=result['viewport']):
                self.assert_page_works(result)
                self.assertEqual(result['layout']['maxScroll'], 0)
                self.assertAlmostEqual(result['layout']['photoScale'], 1)

    def test_many_sources_scroll_independently_and_remain_clickable(self):
        page = Path(sr.build(self.assembled_version(), self.text(), self.base / 'long-board')['viewer'])
        # Keep the two traceable cuts on the last row, behind five more rows of photos.
        line = next(line for line in page.read_text().splitlines() if line.startswith('const DATA='))
        data = json.loads(line[len('const DATA='):-1])
        extra = [dict(data['sources'][i % 2], id=f'extra-{i}', count=0) for i in range(10)]
        data['sources'] = extra + data['sources']
        for piece in data['pieces']:
            piece['source'] += len(extra)
        for i in range(3, len(data['sources']) + 1):
            data['images'][f'images/tape-{i:02}.png'] = data['images']['images/tape-01.png']
        page.write_text(sr.render(sr.load_template(), data, TEXT))
        (result,) = self.check(page, '1280x720')
        self.assert_page_works(result)
        self.assertAlmostEqual(result['layout']['photoScale'], .9)
        self.assertGreater(result['layout']['maxScroll'], 0)
        self.assertEqual(result['hoverBeforeScroll'], dict(below=True, connected=True))
        self.assertEqual(result['scrolledTo'], result['layout']['maxScroll'])

    def test_stamp_appears_at_its_recorded_position_after_assembly(self):
        version = self.assembled_version()
        layers_path = version / 'layers.json'
        layers = j.read(layers_path)
        # A solid test mark in the outer margin makes unintended motion visible.
        ink = (176, 30, 46)
        stamp = Image.new('RGBA', (54, 38), (*ink, 255))
        path = version / 'stamp.png'
        stamp.save(path)
        xy = (45, 53)
        layers['stamp'] = dict(path=str(path), sha256=j.sha256(path), destination_xy=xy)
        j.write(layers_path, layers)
        final = version / 'final-collage.png'
        with Image.open(final) as source:
            signed = source.convert('RGBA')
        signed.alpha_composite(stamp, xy)
        signed.save(final)

        page = sr.build(version, self.text(), self.base / 'signed')['viewer']
        shots = self.base / 'frames'
        shots.mkdir()
        (result,) = self.check(page, '1440x900', shots=shots)
        self.assert_page_works(result)
        self.assertEqual(result['layout']['pieces'], len(layers['layers']))
        art = result['layout']['art']
        ox, oy = result['canvasOrigin']
        scale = art['w'] / layers['canvas'][0]
        point = (round(ox + art['x'] + (xy[0] + stamp.width / 2) * scale),
                 round(oy + art['y'] + (xy[1] + stamp.height / 2) * scale))
        for progress in (0, 50, 100):
            with self.subTest(progress=progress), Image.open(shots / f'1440x900-{progress}.png') as frame:
                pixel = frame.convert('RGB').getpixel(point)
                if progress == 100:
                    self.assertEqual(pixel, ink)
                else:
                    self.assertNotEqual(pixel, ink)



class PortraitSourceReturnBrowserTests(SourceReturnBrowserTests):
    """Same checks on a portrait canvas; the collage keeps its tall proportions."""
    canvas = (1024, 1536)

    def test_landscape_page_fits_one_laptop_screen_and_controls_work(self):
        self.skipTest('portrait class runs its own check below')

    def test_portrait_page_fits_one_laptop_screen_and_controls_work(self):
        page = sr.build(self.assembled_version(), self.text(), self.base / 'portrait')['viewer']
        (result,) = self.check(page, '1440x900')
        self.assert_page_works(result)
        self.assertGreater(result['layout']['art']['h'], result['layout']['art']['w'])


if __name__ == '__main__':
    unittest.main()
