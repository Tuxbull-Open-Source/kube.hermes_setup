#!/usr/bin/env python3
"""Exercise diagnostic boundaries without credentials or a Kubernetes API."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class AtomicConfig(unittest.TestCase):
    def test_both_entrypoints_reject_the_entire_invalid_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            config = tmp / 'config'
            config.write_text('HERMES_NAMESPACE=fixture\nINVALID PRIVATE_SENTINEL\n')
            marker = tmp / 'calls'
            tool = tmp / 'kubectl'
            tool.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$MARKER"\nexit 0\n')
            tool.chmod(0o700)
            env = {'PATH': str(tmp) + ':' + os.environ['PATH'], 'MARKER': str(marker), 'ENV_FILE': str(config)}
            for name, args in [('doctor.sh', []), ('maintenance.sh', ['restart'])]:
                with self.subTest(script=name):
                    marker.unlink(missing_ok=True)
                    result = subprocess.run(['bash', str(ROOT / name), *args], env=env, capture_output=True, text=True, timeout=15)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(marker.exists(), 'kubectl invoked using partially parsed config')
                    self.assertIn('line 2', result.stderr)
                    self.assertIn(str(config), result.stderr)
                    self.assertNotIn('PRIVATE_SENTINEL', result.stderr + result.stdout)

            config.write_text('HERMES_NAMESPACE=fixture\n')
            for name, var in [('doctor.sh', 'HERMES_DOCTOR_LIB_ONLY'), ('maintenance.sh', 'HERMES_MAINTAIN_LIB_ONLY')]:
                with self.subTest(valid=name):
                    result = subprocess.run(['bash', '-c', 'source "$1"; printf "%s" "$HERMES_NAMESPACE"', '_', str(ROOT / name)],
                                            env={**env, var: 'true'}, capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(result.stdout, 'fixture')


if __name__ == '__main__':
    unittest.main()
