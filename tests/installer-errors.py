#!/usr/bin/env python3
"""Exercise diagnostic boundaries without credentials or a Kubernetes API."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class Errors(unittest.TestCase):
    def test_absence_probe_cannot_turn_unavailable_observation_into_drift(self):
        env = dict(os.environ, ENV_FILE='/dev/null', HERMES_DOCTOR_LIB_ONLY='true')
        script = 'source "$1"; kubectl() { return 7; }; check_deployment_env_absent fixture FIXTURE; printf "fail-count=%s" "$fail_count"'
        result = subprocess.run(['bash', '-c', script, '_', str(ROOT / 'doctor.sh')], env=env, text=True, capture_output=True)
        self.assertIn('unable to observe', result.stdout)
        self.assertIn('fail-count=1', result.stdout)
        self.assertNotIn('unexpectedly contains', result.stdout)

    def test_rotation_snapshot_denial_is_not_a_missing_credential(self):
        env = dict(os.environ, ENV_FILE='/dev/null', HERMES_MAINTAIN_LIB_ONLY='true')
        script = 'source "$1"; kubectl() { return 7; }; get_secret_value fixture token || exit 3'
        result = subprocess.run(['bash', '-c', script, '_', str(ROOT / 'maintenance.sh')], env=env, text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('Unable to read', result.stderr)
        self.assertNotIn('Missing credential', result.stderr)

    def test_failed_secret_read_is_not_reported_as_observed_disagreement(self):
        env = dict(os.environ, ENV_FILE='/dev/null', HERMES_DOCTOR_LIB_ONLY='true')
        script = 'source "$1"; kubectl() { return 7; }; check_browser_secret_pair'
        result = subprocess.run(['bash', '-c', script, '_', str(ROOT / 'doctor.sh')], env=env, text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('could not read', result.stdout + result.stderr)
        self.assertNotIn('disagree', result.stdout + result.stderr)

    def test_install_failure_tells_preflight_from_possible_partial_apply(self):
        # Substitute the expensive stages; exercise the real top-level CLI and exit handler.
        original = (ROOT / 'install.sh').read_text()
        marker = 'if [[ "${HERMES_INSTALL_LIB_ONLY:-false}" != "true" ]]; then'
        self.assertEqual(original.count(marker), 1)
        phases = ('load_env prepare_paths remove_local_credential_captures prepare_defaults '
                  'resolve_runtime_credentials validate create_bootstrap_archive preflight_manifest '
                  'create_namespace_and_secrets resolve_api_key_revision render_manifest apply_and_wait print_summary').split()
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / 'install.sh'
            for failed, expected in [('validate', 'before cluster writes'), ('apply_and_wait', 'partially applied')]:
                stubs = ''.join(name + '() { ' + ('return 27' if name == failed else ':') + '; }\n' for name in phases)
                script.write_text(original.replace(marker, stubs + marker))
                result = subprocess.run(['bash', str(script)], text=True, capture_output=True)
                self.assertEqual(result.returncode, 27)
                self.assertIn(expected, result.stderr)
                self.assertIn('checkout owner', result.stderr)

    def test_wizard_failure_preserves_cause_and_gives_noninstall_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run([str(ROOT / 'configure.sh'), '--no-install', '--from-answers',
                                     '--answers-file', str(Path(tmp) / 'absent'), '--config-dir', str(Path(tmp) / 'cfg')],
                                    text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('answers file not found', result.stderr)
            self.assertIn('checkout owner', result.stderr)
            self.assertIn('--no-install', result.stderr)


if __name__ == '__main__':
    unittest.main()
