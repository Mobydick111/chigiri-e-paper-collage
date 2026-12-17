"""Production handoff, thin-structure observations and the active knowledge layer."""
from pathlib import Path
import json
import re
import sys
import tempfile
import unittest
from urllib.parse import unquote, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage' / 'scripts'))
import knowledge_brief as brief
import learning_workflow as learning
from album_workflow import review_geometry
from current_fixture import CurrentRunFixture
import joint_workflow as joint
from orchestrate_generation import _summary
from thin_structures import check_appearance, check_masks


class KnowledgeTests(unittest.TestCase):
    def test_packaged_evidence_links_resolve_to_unique_verified_files(self):
        evidence = brief.ROOT / 'evidence'
        store = evidence / 'sha256'
        hashes = set()
        for path in store.iterdir():
            expected = learning._sha(path.read_bytes())
            self.assertEqual(path.stem, expected)
            self.assertNotIn(expected, hashes)
            hashes.add(expected)
        documents = [brief.ROOT.parent / 'joint-review.md']
        for folder in ('entries', 'history'):
            documents.extend((brief.ROOT / folder).glob('*.md'))
        for document in documents:
            for match in learning.LINK_RE.finditer(document.read_text(encoding='utf-8')):
                url = urlsplit(match.group(2))
                if url.scheme or url.netloc or not url.path:
                    continue
                target = (document.parent / unquote(url.path)).resolve()
                if evidence in target.parents:
                    with self.subTest(document=document.name, target=target.name):
                        self.assertEqual(target.parent, store)
                        self.assertTrue(target.is_file())

    def test_one_short_link_per_active_entry_and_one_expanded_rule(self):
        text = (brief.ROOT / 'quick-reference.md').read_text()
        rows = [brief.ROW.fullmatch(line) for line in text.splitlines() if line.startswith('- ')]
        ids = [row[2] for row in rows]
        index = (brief.ROOT / 'index.md').read_text()
        active = re.findall(r'^- \[([^\]]+)\].* \| 已发布$', index, re.M)
        self.assertCountEqual(ids, active)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all((brief.ROOT / 'entries' / (key + '.md')).is_file() for key in ids))
        self.assertEqual(ids[0], brief.THICKNESS)
        self.assertTrue(all(len(row[1]) + len(row[3]) <= 60 for row in rows))
        handoff = brief.guide_brief()
        self.assertEqual(len([v for v in handoff if v.startswith('## ')]), 7)
        for clause in ('手镜的镜框与握柄', '横跨这段边', '原生明暗能交代厚度时可用单片'):
            self.assertIn(clause, ''.join(handoff))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'run.json').write_text('{"artwork_route":"album-v2"}')
            for route in ('review-guide', 'select-best'):
                payload = dict(status='READY_FOR_OUTLINE', quick_reference=handoff, path='a' * 8192)
                summary = _summary(route, payload, root)
                self.assertEqual(summary['quick_reference'], handoff)
                self.assertLessEqual(len(json.dumps(summary, indent=2, ensure_ascii=False).encode()) + 1, 8192)
            (root / 'quick-reference.md').write_text(text.replace(brief.THICKNESS, 'unknown'))
            with self.assertRaisesRegex(ValueError, 'mandatory'):
                brief.guide_brief(root)

    def test_edit_reassign_conflict_and_protection(self):
        text = (brief.ROOT / 'quick-reference.md').read_text()
        key = 'KC-new'
        added = brief.update_brief(text, key, '2 | 印刷 | 辨认纸缝，印纹不拆。', False)
        moved = brief.update_brief(added, key, '6 | 返修 | 保护纸形。', False)
        self.assertEqual(moved.count(key), 1)
        self.assertIn(key, moved.split('## 6.')[1].split('## 7.')[0])
        self.assertEqual(brief.update_brief(moved, key, '6 | 返修 | 保护纸形。', True), text)
        for row in ('', '8 | 错误 | 阶段错误', '2 | 长 | ' + '字' * 60):
            with self.assertRaises(ValueError):
                brief.update_brief(text, key, row, False)
        with self.assertRaisesRegex(ValueError, 'mandatory'):
            brief.update_brief(text, brief.THICKNESS, '1 | 厚度 | 取消', True)


class ThicknessReviewTests(CurrentRunFixture, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.approve_guide()
        plan = self.import_geometry()
        self.plan = joint.read(plan)
        self.run = joint.load(self.root)[1]
        self.review = dict(decision='ACCEPT', piece_plan_sha256=joint.sha256(plan),
                           reference_overlay='Right edge at the bend.', stacked_masks='Second strip visible.')
        self.part = dict(mode='separate', front=[429, 282, 1], side=[434, 282, 2],
                         observation='The narrow right wall tapers into the lower joint.')

    def test_lock_and_finish_need_evidence_not_a_pass_flag(self):
        for value in (None, True, {}, {'rim': {'mode': 'flat', 'observation': 'PASS'}},
                      {'rim': dict(self.part, side=[431, 282, 1])},
                      {'rim': dict(self.part, side=[431, 282, 2])},
                      {'rim': dict(self.part, side=[-1, 282, 2])},
                      {'rim': dict(self.part, side=[434, 282, 99])},
                      {'rim': dict(self.part, mode='flat')},
                      {'rim': dict(self.part, mode='native')}):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'thin_structures'):
                path = self.put('review.json', dict(self.review, thin_structures=value))
                review_geometry(self.root, self.run, path)
            self.assertNotIn('locked_geometry', self.run)
        accepted = self.put('review.json', dict(self.review, thin_structures={'rim': self.part}))
        self.assertEqual(review_geometry(self.root, self.run, accepted)['status'], 'READY_FOR_MATERIAL_SEARCH')
        review = self.run['geometry_review']
        for decision in ('SELECT', 'ACCEPT', 'ACCEPT_WITH_ISSUES'):
            with self.assertRaisesRegex(ValueError, 'rim'):
                check_appearance(review, dict(decision=decision))
            check_appearance(review, dict(decision=decision, thin_structures={
                'rim': dict(status='pass', observation='Right strip reads at a glance and meets the joint.')}))
        check_appearance(review, dict(decision='REVISE'))
        local = dict(self.run, pending_geometry={'candidate': self.run['geometry_candidate']})
        bypass = dict(self.review, thin_structures={'rim': dict(mode='flat', observation='The face is flat.')})
        with self.assertRaisesRegex(ValueError, 'retain'):
            review_geometry(self.root, local, self.put('local.json', bypass))
        self.assertIn('pending_geometry', local)

    def test_native_shading_exemptions_and_rejection(self):
        native = dict(self.part, mode='native', side=[431, 282, 1],
                      observation='A printed dark turn just inside the right edge carries the side.')
        check_masks(self.run, dict(thin_structures={'rim': native}), self.plan, self.root)
        with self.assertRaisesRegex(ValueError, 'distinct sample'):
            check_masks(self.run, dict(thin_structures={'rim': dict(native, side=native['front'])}), self.plan, self.root)
        for mode in ('front_only', 'flat', 'occluded', 'absent'):
            exempt = dict(mode=mode, observation='Only a flat rectangle is in view.')
            check_masks(self.run, dict(thin_structures={'subject': exempt}), self.plan, self.root)
        rejected = self.put('revise.json', dict(self.review, decision='REVISE'))
        self.assertEqual(review_geometry(self.root, self.run, rejected)['status'], 'AWAITING_GEOMETRY_REVIEW')


if __name__ == '__main__':
    unittest.main()
