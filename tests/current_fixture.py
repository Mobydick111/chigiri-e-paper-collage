"""Shared current-policy run fixture: init -> prepare -> record -> reviewed artwork.

Every new run carries the full current contract, so tests start from a real
`init` and a complete brief instead of stripping policy markers from the run.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

import copy

import numpy as np
from PIL import Image, ImageDraw

SKILL = Path(os.environ.get('SKILL_UNDER_TEST', Path(__file__).resolve().parents[1] / 'skills/chigiri-e-paper-collage'))
sys.path.insert(0, str(SKILL.resolve() / 'scripts'))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import album_workflow as album
import joint_workflow as j
from material_sources import extend_sources
import reference_guides as g
import surface_realizability as surface

CANVAS = (1536, 1024)
SOURCE_SIZE = (400, 300)
REVIEW_CHECKS = (
    'subject_and_structure', 'source_material_fidelity', 'paper_physicality', 'contour_and_details',
    'style_preservation', 'subject_readability',
    'observed_detail_and_rhythm', 'subject_colour_accuracy', 'colour_harmony',
    'theme_and_originality', surface.CHECK,
)
GUIDE_CHECKS = ('art_preservation', 'physical_boundaries', 'guide_readability', 'critical_details')
# Final assembly review on the current route: base checks, composition and art direction.
FINAL_CHECKS = ('material_clarity', 'critical_details', 'overlap_and_coverage', 'paper_edges', 'overall',
                'composition', 'style_preservation', 'preset_background_and_space',
                'observed_detail_and_rhythm', 'subject_colour_accuracy', 'colour_harmony', 'theme_and_originality',
                'subject_readability', 'value_structure', 'texture_suitability')
# One assigned region whose artwork patch is pasted from the real source crop at ARTWORK_ORIGIN.
SOURCE_BBOX = [.08, .10666666666666667, .24, .21333333333333335]
SOURCE_PIXELS = (32, 32, 128, 96)
ARTWORK_ORIGIN = (384, 256)


USER_SUBJECT = 'A green pepper'


def trial_reply(pending, *, revise=None):
    """Synthetic critic for local fixture images only. Exercise the real review protocol."""
    request = j.read(pending['request'])
    reply = dict(request_sha256=pending['request_sha256'], independent=True,
                 decision='REVISE' if revise else 'PASS', issues=revise or [],
                 checks={k: dict(status='revise' if any(i['check']==k for i in revise or []) else 'pass',
                                 observation=f'Fixture {k} at the two adjoining planes.')
                         for k in request['checks']})
    if 'prior_issues' in request:
        reply['reassessment'] = [f'Compared fixture change {n}.' for n, _ in enumerate(request['prior_issues'])]
    return reply


def reviewed_choice(root, search, decisions, output):
    pending = j.choose_materials(root, search, decisions, output)
    if pending['status'] != 'AWAITING_TRIAL_REVIEW':
        return pending
    path = Path(pending['request']).with_name('fixture-reply.json')
    j.write(path, trial_reply(pending))
    j.review_trial(root, path, 'fixture-critic-' + pending['request_sha256'])
    return j.choose_materials(root, search, decisions, output)


# A complete current-contract brief: observation-first selection, one assigned
# material region with frozen risks, detail realisation and a colour plan.
BASE_BRIEF = {
    "composition_candidates": [
        {
            "summary": "Unequal pepper lobes gather below a bent stem; cut directions reveal the inward socket",
            "material_opportunities": [
                {
                    "source_crop_id": "sheet",
                    "observed_feature": "Short dark green type near an ink edge",
                    "picture_role": "Separate darker stem cuts and broad green lobes"
                }
            ],
            "concept": "Unequal pepper lobes gather below a bent stem; cut directions reveal the inward socket",
            "subject_objects": [
                "pepper"
            ]
        },
        {
            "summary": "An opened pepper exposes pale ribs around grouped seeds; continuous papers contrast with granular cuts",
            "material_opportunities": [
                {
                    "source_crop_id": "sheet",
                    "observed_feature": "Small dark green printed patch",
                    "picture_role": "A dark socket encircled by separate lobe cuts"
                }
            ],
            "concept": "An opened pepper exposes pale ribs around grouped seeds; continuous papers contrast with granular cuts",
            "subject_objects": [
                "pepper"
            ]
        }
    ],
    "composition_selection_reason": "The curved outline follows the available printed green stock.",
    "chosen_subject": "green pepper",
    "subject_structure": "One curved pepper with a short stem",
    "critical_features": [
        {
            "feature": "stem",
            "requirement": "Preserve its bent attachment",
            "source_support": []
        }
    ],
    "global_value_structure": "green body and dark stem",
    "global_light_logic": "flat matte paper",
    "material_regions": [
        {
            "id": "body",
            "target_region": "Unequal pepper lobes and bent stem",
            "source_crop_id": "sheet",
            "allowed_native_marks": "Short dark green type",
            "stock_demand": {"extent_px": [128, 96], "area_px": 6000, "pieces": 2,
                             "largest_piece": {"size_px": [64, 64], "shape": "rectangle"}},
            "reference_risks": {
                "large_plane": True,
                "identity_detail": True,
                "surface_risk": False,
                "reason": "Broad lobes and the defining bent stem need native-size proof."
            }
        }
    ],
    "scene_exclusions": [
        "photographic scenery"
    ],
    "visual_plan": {
        "composition_development": {
            "observed_structure": "A curved pepper wall folds around a darker inset stem socket.",
            "protected_details": [
                "Bent stem attachment",
                "Unequal lobes and the folded lower tip"
            ],
            "internal_rhythm": "Follow the curved lobes with varied green print cuts and finer papers at the socket.",
            "selection_basis": "The unequal lobes and inward bend give the whole pepper a specific gesture.",
            "simplifications": [],
            "detail_realisation": [
                {
                    "detail": "Bent stem attachment",
                    "region_ids": [
                        "body"
                    ],
                    "method": "cut_shape",
                    "source_evidence": [
                        {
                            "source_crop_id": "sheet",
                            "observed_feature": "Green ink edge beside short dark type"
                        }
                    ]
                },
                {
                    "detail": "Unequal lobes and the folded lower tip",
                    "region_ids": [
                        "body"
                    ],
                    "method": "cut_arrangement",
                    "source_evidence": [
                        {
                            "source_crop_id": "sheet",
                            "observed_feature": "Neighbouring related green printed patches"
                        }
                    ]
                }
            ]
        },
        "colour_plan": {
            "subject_colours": [
                {
                    "region_id": "body",
                    "observed": "Leaf green lobes with a darker green stem socket",
                    "target": "Related fresh green midtones and deep green folds",
                    "source_crop_id": "sheet",
                    "grading_intent": "Preserve green native print, with bounded value variation at folds"
                }
            ],
            "harmony": "Related green planes form one vegetable; small ink marks remain subordinate.",
            "value_structure": "Lighter convex lobes around a dark stem socket.",
            "temperature_and_chroma": "Slight warm/cool greens with fresh, restrained chroma variation.",
            "accent_policy": "The small dark socket anchors the stem without unrelated bright patches.",
            "support_relationship": "Warm white paper surrounds the green object without changing its hue."
        },
        "composition": {
            "state": "Whole and resting",
            "structure_or_relationship": "A broad body tapers toward the bent stem",
            "viewpoint": "Side view",
            "spatial_relationships": ["The bent stem emerges from the inset socket.",
                                      "The near lobe overlaps the far lobe at the tapered tip."],
            "placement": "Curves gently through the lower center",
            "support_space": "Exposed preset paper surrounds the pepper, with more room above",
            "framing": {
                "description": "Entire pepper visible",
                "frame_contacts": []
            },
            "canvas": [
                1536,
                1024
            ],
            "background_policy": "preset_only"
        }
    },
    "source_crops": [
        {
            "id": "sheet",
            "source_id": "sheet",
            "bbox": [
                0,
                0,
                1,
                1
            ]
        }
    ],
    "selection_mode": "agent_selected",
    "subject_selection": {
        "chosen_concept": "Unequal pepper lobes gather below a bent stem; cut directions reveal the inward socket",
        "chosen_objects": [
            "pepper"
        ],
        "source_observations": [
            {
                "source_id": "sheet",
                "depicted_objects": [
                    "roof",
                    "cloth"
                ]
            }
        ]
    }
}


def current_brief(user_subject=None):
    brief = copy.deepcopy(BASE_BRIEF)
    brief.update(fine_detail_requirements=['curved stem'],
                 reference_atlases=[dict(id='atlas', crop_ids=['sheet'])])
    if user_subject:
        brief['selection_mode'] = 'reference_subject'
        brief['reference_image'] = dict(source_id='blueprint', subject_bbox=[0,0,1,1], ignore_background=['room'])
        brief['subject_selection']['user_request_quote'] = user_subject
    return brief


class CurrentRunFixture:
    """Mixin for unittest.TestCase: a fresh run with every current policy."""

    user_subject = USER_SUBJECT  # General production tests exercise the designated subject image.
    canvas = CANVAS      # set to (1024, 1536) for a portrait run
    recording = None

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base / 'run'
        self.create_sources()
        self.manifest = self.base / 'manifest.json'
        manifest = j.read(self.manifest)
        blueprint = self.base / 'blueprint.png'
        Image.new('RGB', (240, 168), '#bb8888').save(blueprint)
        manifest['source_images'].append(dict(id='blueprint', path=str(blueprint), width=240, height=168,
            sha256=j.sha256(blueprint), source_resolution=dict(file_kind='original', original_size=[240,168])))
        self.put('manifest.json', manifest)
        j.init(self.manifest, self.root, self.user_subject, backend='chatgpt-imagegen', recording=self.recording)
        self.brief = current_brief(self.user_subject)
        self.brief['visual_plan']['composition']['canvas'] = list(self.canvas)
        self.brief['orientation'] = 'portrait' if self.canvas[0] < self.canvas[1] else 'landscape'
        self.put('run/subject-brief.json', self.brief)

    def create_sources(self):
        y, x = np.indices(SOURCE_SIZE[::-1])
        v = np.uint8(125 + 12 * np.cos(x * .4) + 20 * np.sin(y * .7))
        self.source = self.base / 'sheet.png'
        Image.fromarray(np.stack([v, np.uint8(v * .96), np.uint8(v * .82)], axis=2)).save(self.source)
        self.put('manifest.json', {'source_images': [dict(
            id='sheet', path=str(self.source), width=SOURCE_SIZE[0], height=SOURCE_SIZE[1],
            sha256=j.sha256(self.source),
            source_resolution=dict(file_kind='original', original_size=list(SOURCE_SIZE)))]})

    def put(self, name, value):
        path = self.base / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value))
        return path

    def artwork(self, name='fixture-art.png'):
        art = Image.new('RGB', tuple(self.canvas), '#eee8dc')
        with Image.open(self.source) as source:
            art.paste(source.crop(SOURCE_PIXELS), ARTWORK_ORIGIN)
        path = self.base / name
        art.save(path)
        return path

    def prepare_and_record(self):
        request = j.prepare(self.root)
        j.record(self.root, self.artwork(), request['attempt'])
        return request






    def reading(self, image_hash, identified=True, reader='fixture-reader'):
        return dict(image_sha256=image_hash, independent=True, reader_id=reader,
                    identified_as_intended=identified, uncertainty='The surface is unclear.',
                    first_impression='A curved pepper.' if identified else 'A closed fan.')


    def approve_artwork(self):
        """Run the real current route up to READY_FOR_GUIDE and return the request."""
        request = self.prepare_and_record()
        image_hash = j.sha256(self.root / 'reference-attempt-1.png')
        review = dict(image_sha256=image_hash, blind_reading=self.reading(image_hash),
                      decision='ACCEPT', observation='Both paper planes and the outside contour align.')
        result = j.review_reference(self.root, self.put('art-review.json', review))
        if result['status'] != 'READY_FOR_GUIDE':
            raise AssertionError(result)
        return request

    # Two fixture papers split the pasted patch at x=432.
    PATCH_BOX = (384, 256, 480, 320)
    SPLIT_X = 432

    def guide_edit(self, request, name='edit.png', size=None):
        """A model guide edit that traces the two papers in the reserved colour."""
        x0, y0, x1, y1 = self.PATCH_BOX
        with Image.open(self.root / 'reference-approved.png') as source:
            image = source.convert('RGB')
        draw = ImageDraw.Draw(image)
        colour = tuple(request['guide_spec']['rgb'])
        draw.rectangle((x0, y0, x1 - 1, y1 - 1), outline=colour, width=2)
        draw.line((self.SPLIT_X, y0, self.SPLIT_X, y1 - 1), fill=colour, width=2)
        if size:
            image = image.resize(size)
        path = self.base / name
        image.save(path)
        return path

    def guide_review(self, attempt=1, failed=()):
        root = self.root
        checks = {k: dict(status='fail' if k in failed else 'pass',
                          observation='Located fixture guide check against the unchanged artwork.')
                  for k in GUIDE_CHECKS}
        return dict(image_sha256=j.sha256(root / f'guide-attempt-{attempt}.png'),
                    artwork_sha256=j.sha256(root / 'reference-approved.png'),
                    inspected_scales=['thumbnail', 'normal', 'detail'], checks=checks)

    def approve_guide(self):
        """Artwork approval, then a real guide request, edit and review."""
        self.approve_artwork()
        root, run = j.load(self.root)
        request = g.prepare(root, run)
        g.record(root, j.read(root / 'run.json'), self.guide_edit(request), request['attempt'])
        result = g.review(root, j.read(root / 'run.json'), self.put('guide-review.json', self.guide_review()))
        if result['status'] != 'READY_FOR_OUTLINE':
            raise AssertionError(result)
        return request

    def geometry_regions(self):
        return [dict(id=k, z=k - 1, description='fixture paper', source_crop_id='sheet',
                     material_region_id='body') for k in (1, 2)]

    def subject_mask(self):
        x0, y0, x1, y1 = self.PATCH_BOX
        mask = np.zeros(tuple(self.canvas)[::-1], np.uint8)
        mask[y0:y1, x0:x1] = 255
        path = self.base / 'subject-mask.png'
        Image.fromarray(mask).save(path)
        return path

    def import_geometry(self, expected_status='AWAITING_V2_MASK_REVIEW'):
        """Extract the approved guide and build both paper masks for review."""
        mask = self.subject_mask()
        j.extract(self.root, self.base / 'extraction', mask)
        x0, y0, x1, y1 = self.PATCH_BOX
        labels = np.zeros(tuple(self.canvas)[::-1], np.uint16)
        labels[y0:y1, x0:self.SPLIT_X] = 1
        labels[y0:y1, self.SPLIT_X:x1] = 2
        label_path = self.base / 'labels.png'
        Image.fromarray(labels).save(label_path)
        geometry = self.put('geometry.json', dict(
            version=1, canvas=list(self.canvas), reference=j.asset(self.root / 'reference-approved.png'),
            labels=j.asset(label_path), subject_mask=j.asset(mask),
            regions=self.geometry_regions(),
            critical_features=[dict(id='join', kind='connection', ids=[1, 2], bbox=list(self.PATCH_BOX),
                                    points=[[x0 + 16, y0 + 24], [x1 - 16, y0 + 24]], status='PASS',
                                    evidence='Fixture: two adjoining papers.')],
            review=dict(status='PASS', evidence='Fixture ownership geometry checked against the artwork.')))
        result = j.import_plan(self.root, geometry, self.base / 'geometry-built',self.search_roles())
        if result['status'] != expected_status:
            raise AssertionError(result)
        return self.base / 'geometry-built' / 'piece-plan.json'

    def search_roles(self):
        return self.put('roles.json', dict(
            search_config=dict(grid_steps=4, max_exact_proposals=16, scales=[1.], rotations=[0.]),
            grading_config={'luminance_gain_bounds': [1., 1.]},
            pieces={str(k): {'source_crop_ids': ['sheet']} for k in (1, 2)}))

    def ready_for_materials(self):
        """Review the masks, register material windows and start the first search."""
        self.approve_guide()
        plan = self.import_geometry()
        root, run = j.load(self.root)
        album.review_geometry(root, run, self.put('masks.json', dict(
            piece_plan_sha256=j.sha256(plan), decision='ACCEPT',
            thin_structures={'rectangle': dict(mode='flat', observation='Flat adjoining colour fields have no exposed side.')},
            reference_overlay='Both regions align with the drawn seam.', stacked_masks='Both ends remain visible.')))
        crops = [dict(crop, purpose='Supply actual paper for the fixture planes.') for crop in self.brief['source_crops']]
        extend_sources(self.root, self.put('source-windows.json', crops), self.base / 'source-windows')
        roles = self.search_roles()
        j.search(self.root, plan, plan.parent / 'material-precheck', roles)
        return plan, roles


class TwoSheetRunFixture(CurrentRunFixture):
    """Two papers on two distinct source sheets ('1' darker, '2' lighter).

    Matches the material-stage tests: piece 1 is the back plane on sheet '1',
    piece 2 the front plane on sheet '2', each 48x64 px on the delivery canvas.
    """
    SHEETS = (('1', 'back', 110, 384), ('2', 'front', 165, 432))
    PIECE_SIZE = (48, 64)
    SOURCE_ORIGIN = (32, 32)
    # Set to a sheet key to assign both papers to that one sheet (stock-conflict cases).
    shared_sheet = None

    def assigned(self, key):
        return self.shared_sheet or key

    def source_origin(self, key):
        index = [k for k, *_ in self.SHEETS].index(key)
        return (self.SOURCE_ORIGIN[0] + index * 64, self.SOURCE_ORIGIN[1])

    def setUp(self):
        super().setUp()
        self.brief = self.two_sheet_brief(self.brief)
        self.put('run/subject-brief.json', self.brief)

    def create_sources(self):
        super().create_sources()
        rng = np.random.default_rng(3)
        self.sheets = {}
        for key, _, value, _ in self.SHEETS:
            pixels = np.uint8(np.clip(value + rng.normal(0, 16, SOURCE_SIZE[::-1] + (3,)), 0, 255))
            path = self.base / f'sheet-{key}.png'
            Image.fromarray(pixels).save(path)
            self.sheets[key] = path
        self.put('manifest.json', {'source_images': [dict(
            id=key, path=str(path), width=SOURCE_SIZE[0], height=SOURCE_SIZE[1], sha256=j.sha256(path),
            source_resolution=dict(file_kind='original', original_size=list(SOURCE_SIZE)))
            for key, path in self.sheets.items()]})

    def two_sheet_brief(self, brief):
        keys = [key for key, *_ in self.SHEETS]
        brief['source_crops'] = [dict(id=key, source_id=key, bbox=[0, 0, 1, 1]) for key in keys]
        brief['reference_atlases'] = [dict(id='atlas', crop_ids=keys)]
        region = brief['material_regions'][0]
        brief['material_regions'] = [dict(region, id=rid, source_crop_id=self.assigned(key),
                                          target_region=rid.title()+' plane')
                                     for key, rid, _, _ in self.SHEETS]
        colour = brief['visual_plan']['colour_plan']['subject_colours'][0]
        brief['visual_plan']['colour_plan']['subject_colours'] = [
            dict(colour, region_id=rid, source_crop_id=self.assigned(key)) for key, rid, _, _ in self.SHEETS]
        for candidate in brief['composition_candidates']:
            for opportunity in candidate['material_opportunities']:
                opportunity['source_crop_id'] = keys[0]
        for detail in brief['visual_plan']['composition_development']['detail_realisation']:
            detail['region_ids'] = [rid for _, rid, _, _ in self.SHEETS]
            detail['source_evidence'] = [dict(source_crop_id=crop, observed_feature='Native noisy print')
                                         for crop in dict.fromkeys(self.assigned(key) for key in keys)]
        brief['subject_selection']['source_observations'] = [dict(source_id=key, depicted_objects=[])
                                                             for key in keys]
        return brief

    def artwork(self, name='fixture-art.png'):
        art = Image.new('RGB', tuple(self.canvas), '#eee8dc')
        w, h = self.PIECE_SIZE
        for key, _, _, x in self.SHEETS:
            sx, sy = self.source_origin(key)
            with Image.open(self.sheets[self.assigned(key)]) as source:
                art.paste(source.crop((sx, sy, sx + w, sy + h)), (x, ARTWORK_ORIGIN[1]))
        path = self.base / name
        art.save(path)
        return path



    def geometry_regions(self):
        return [dict(id=k, z=k - 1, description=rid + ' plane', source_crop_id=self.assigned(key),
                     material_region_id=rid)
                for k, (key, rid, _, _) in enumerate(self.SHEETS, 1)]

    def search_roles(self):
        return self.put('roles.json', dict(
            search_config=dict(grid_steps=4, max_exact_proposals=16, scales=[1.], rotations=[0.]),
            grading_config={'luminance_gain_bounds': [1., 1.]},
            pieces={key: {'source_crop_ids': [self.assigned(key)]} for key, *_ in self.SHEETS}))
