"""A replay exports installable pins and rejects a changed runtime."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1] / 'skills' / 'chigiri-e-paper-collage'/'scripts'))
import freeze_environment as frozen
import cv2


class FreezeEnvironmentTests(unittest.TestCase):
    def test_exports_exact_pins_and_checks_without_rewriting(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)/'replay'
            self.assertEqual(frozen.freeze(folder)['status'],'ENVIRONMENT_FROZEN')
            runtime = folder/'runtime.json'
            before = {path.name:path.read_bytes() for path in folder.iterdir()}
            record = json.loads(runtime.read_text())
            self.assertEqual((folder/'requirements.txt').read_text().splitlines(),record['requirements'])
            self.assertTrue(all('==' in item for item in record['requirements']))
            self.assertEqual((folder/'.python-version').read_text().strip(),record['python_version'])
            self.assertEqual(frozen.check(runtime)['status'],'ENVIRONMENT_MATCH')
            backend=record['runtime']['opencv']
            self.assertEqual(hashlib.sha256(backend['build_information'].encode()).hexdigest(),backend['build_sha256'])
            self.assertEqual(backend['optimized'],cv2.useOptimized())
            self.assertEqual(backend['threads'],cv2.getNumThreads())
            with self.assertRaises(FileExistsError):
                frozen.freeze(folder)
            with patch.object(frozen,'snapshot',return_value={**record,'python_version':'different'}):
                with self.assertRaisesRegex(ValueError,'frozen Python'):
                    frozen.check(runtime)
            changed = json.loads(json.dumps(record))
            changed['runtime']['packages']['cv2'] = 'different'
            with patch.object(frozen,'snapshot',return_value=changed):
                with self.assertRaisesRegex(ValueError,'dependency versions'):
                    frozen.check(runtime)
            self.assertEqual(before,{path.name:path.read_bytes() for path in folder.iterdir()})

    def test_backend_switches_change_snapshot_and_fail_replay_validation(self):
        original=(cv2.useOptimized(),cv2.ipp.useIPP(),cv2.ipp.useIPP_NotExact(),cv2.ocl.useOpenCL())
        self.addCleanup(cv2.setUseOptimized,original[0]);self.addCleanup(cv2.ipp.setUseIPP,original[1])
        self.addCleanup(cv2.ipp.setUseIPP_NotExact,original[2]);self.addCleanup(cv2.ocl.setUseOpenCL,original[3])
        with tempfile.TemporaryDirectory() as temporary:
            folder=Path(temporary)/'environment';frozen.freeze(folder)
            expected=frozen.snapshot()
            cv2.setUseOptimized(not original[0])
            self.assertNotEqual(expected,frozen.snapshot())
            with self.assertRaisesRegex(ValueError,'OpenCV backend state'):
                frozen.check(folder/'runtime.json')
            # All recorded backend fields participate in the check, including
            # fields unavailable for toggling on the current platform.
            for name in ('build_sha256','ipp_version','ipp_enabled','ipp_not_exact_enabled',
                         'opencl_available','opencl_enabled','threads','cpu_features'):
                changed=json.loads(json.dumps(expected));changed['runtime']['opencv'][name]='changed'
                with self.subTest(field=name),patch.object(frozen,'snapshot',return_value=changed):
                    with self.assertRaisesRegex(ValueError,'OpenCV backend state'):
                        frozen.check(folder/'runtime.json')


if __name__=='__main__':
    unittest.main()
