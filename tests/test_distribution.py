"""Also run against a fresh installation using SKILL_UNDER_TEST."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest

REPO = Path(__file__).resolve().parents[1]
SKILL = Path(os.environ.get('SKILL_UNDER_TEST', REPO / 'skills/chigiri-e-paper-collage')).resolve()
VENDOR = SKILL / 'assets/source-return/vendor'
# Check the upstream releases before updating this combined notice digest.
NOTICES_SHA256 = '3c95b3a5b9e79ac96b5a04a84f9dcb573aa35494b846126c2b4c1562cab38589'


class DistributionTests(unittest.TestCase):
    def test_runtime_files(self):
        self.assertEqual((REPO / 'LICENSE').read_bytes(), (SKILL / 'LICENSE').read_bytes())
        self.assertTrue((SKILL / 'SKILL.md').read_text().startswith('---\nname: chigiri-e-paper-collage\n'))
        for folder in ('tests', 'tools', 'benchmarks', 'docs', 'examples', '.git'):
            self.assertFalse((SKILL / folder).exists())
        self.assertEqual(len(list((SKILL / 'assets/source-return/fonts').glob('*OFL.txt'))), 3)

    def test_paperlab_distribution(self):
        notices = (VENDOR / 'NOTICES.txt').read_bytes()
        self.assertEqual(hashlib.sha256(notices).hexdigest(), NOTICES_SHA256)
        header = (VENDOR / 'paper-flight.min.js').read_text().split('*/', 1)[0]
        self.assertTrue(header.startswith('/*! Paperlab 0.9.1'))
        self.assertIn('Modified for Chigiri-e Paper Collage', header)
        self.assertIn('Copyright 2026 Noor Mtir', header)
        # Don't import the development checkout when testing an installed copy.
        page = subprocess.check_output(
            [sys.executable, '-B', '-c',
             'import source_return as sr; print(sr.render(sr.load_template(), {}, {}))'],
            cwd=SKILL / 'scripts', text=True)
        self.assertIn(header, page)
        self.assertIn('<script type="text/plain" id="third-party-notices">' +
                      notices.decode() + '</script>', page)

    def test_public_library(self):
        folder = SKILL / 'references/knowledge'
        entries = {p.stem: p for p in (folder / 'entries').glob('*.md')}
        registry = json.loads((folder / 'library.json').read_text())['entries']
        self.assertEqual(entries.keys(), registry.keys())
        self.assertGreaterEqual(len(entries), 29)
        used = set()
        for key, path in entries.items():
            meta, body = path.read_text().split('---', 2)[1:]
            self.assertIn('candidate_id: ' + key + '\n', meta)
            self.assertIn('candidate_sha256: ' + registry[key], meta)
            self.assertNotIn('source_run_id:', meta)
            self.assertEqual(hashlib.sha256(body.strip().encode()).hexdigest(), registry[key])
            for target in re.findall(r'\]\(([^)]+)\)', body):
                if target.startswith('https://'):
                    continue
                picture = (path.parent / target).resolve()
                self.assertEqual(picture.parent, folder / 'evidence/sha256')
                self.assertIn(picture.suffix, ('.jpg', '.png'))
                self.assertEqual(hashlib.sha256(picture.read_bytes()).hexdigest(), picture.stem)
                used.add(picture)
        self.assertEqual(used, set((folder / 'evidence/sha256').iterdir()))
        for item in ('publications.jsonl', 'history'):
            self.assertFalse((folder / item).exists())
