#!/usr/bin/env python3
"""Run the maintenance CLI without cluster access; guard removed backup commands."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class MaintenanceContract(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name)
        self.calls = self.directory / "calls"
        self.copy_preflight(self.directory)
        # Deliberately intercept all cluster calls. Removed commands must not call it.
        kubectl = self.directory / "kubectl"
        kubectl.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$CALLS"\n')
        kubectl.chmod(0o700)
        self.env = {
            "PATH": f"{self.directory}:{os.environ['PATH']}",
            "ENV_FILE": "/dev/null",
            "CALLS": str(self.calls),
            "HERMES_NAMESPACE": "hermes",
        }

    @staticmethod
    def copy_preflight(root):
        scripts = root / 'scripts'
        scripts.mkdir(exist_ok=True)
        for name in ('maintenance_preflight.py', 'provision_host.py'):
            shutil.copyfile(ROOT / 'scripts' / name, scripts / name)

    def run_cli(self, *args):
        return subprocess.run(
            ["bash", str(ROOT / "maintenance.sh"), *args], env=self.env,
            text=True, capture_output=True, timeout=15,
        )

    def test_removed_commands_rejected_without_cluster_or_file_changes(self):
        archive = self.directory / "existing.age"
        archive.write_bytes(b"operator-owned archive")
        for command in ("extract",):
            for options in ([], ["--data-only"], ["--full", "--dry-run"], ["--password-stdin"]):
                with self.subTest(command=command, options=options):
                    result = self.run_cli(command, str(archive), *options)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(f"unknown command: {command}", result.stderr)
                    self.assertFalse(self.calls.exists())
                    self.assertEqual(archive.read_bytes(), b"operator-owned archive")

    def test_help_has_only_supported_commands(self):
        result = self.run_cli("--help")
        self.assertEqual(result.returncode, 0, result.stderr)
        for command in ("extract",):
            self.assertNotIn(f"./maintenance.sh {command}", result.stdout)
        for option in ("--data-only", "--password-file", "--password-stdin", "--full", "--component"):
            self.assertNotIn(option, result.stdout)
        for command in ("status", "restart", "upgrade", "backup", "list-backups", "restore", "show-passwords", "rotate-passwords",
                        "rotate-browser-token", "reconcile-api-key", "reconcile-browser-token"):
            self.assertIn(f"./maintenance.sh {command}", result.stdout)
        self.assertFalse(self.calls.exists())

    def test_setup_help_explains_the_worker_kubeconfig(self):
        for args in (('--help',), ('setup', '--help')):
            with self.subTest(args=args):
                result = self.run_cli(*args)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('setup --kubeconfig PROTECTED_PATH', result.stdout)
                self.assertIn('/etc/rancher/k3s/k3s.yaml', result.stdout)
                self.assertIn('cluster-admin', result.stdout)
                self.assertIn('checkout configuration', result.stdout)
        self.assertFalse(self.calls.exists())

    def test_main_help_separates_maintenance_tasks_with_blank_lines(self):
        result = self.run_cli('--help')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Host maintenance/recovery:\n\n  Set up\n', result.stdout)
        self.assertIn('\n\n  Check\n', result.stdout)
        self.assertIn('\n\n  Back up or restore\n', result.stdout)
        self.assertIn('Writes made after the selected backup will be lost.', result.stdout)

    def test_pin_review_is_explicit_and_never_uses_latest(self):
        import sys
        from unittest.mock import patch
        sys.path.insert(0, str(ROOT / 'scripts'))
        self.addCleanup(sys.path.pop, 0)
        import maintenance_preflight as preflight
        import stable_images as images
        values = {key: image.removeprefix('docker.io/') + ':' + prefix + '1.2.3'
                  for key, (_, image, prefix) in images.COMPONENTS.items()}
        original = values.copy()
        digest = '@sha256:' + 'b' * 64
        with patch.object(images, 'fetch', return_value=(b'{"tag_name":"v1.2.3"}', {})) as fetch, \
                patch.object(images, 'digest', side_effect=lambda image: image + digest):
            pins = preflight.review_pins(values)
            self.assertEqual(len(pins), 3)
            self.assertTrue(all(pin.endswith(digest) for pin in pins.values()))
            self.assertTrue(all(c.args[0].endswith('/releases/tags/v1.2.3') for c in fetch.call_args_list))
            self.assertEqual(values, original)
            fetch.reset_mock()
            self.assertEqual(preflight.review_pins(values, recovery=True), pins)
            fetch.assert_not_called()  # A restore pin identifies bytes, not release-channel eligibility.
            values['HERMES_AGENT_IMAGE'] += '@sha256:' + 'c' * 64
            with self.assertRaisesRegex(ValueError, 'differs'):
                preflight.review_pins(values)
        result = self.run_cli('review-pins', '--latest-stable')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.calls.exists())

    def test_release_check_is_readonly_and_update_hint_is_fast_forward_only(self):
        import importlib.util
        from unittest.mock import patch
        spec = importlib.util.spec_from_file_location('release_check', ROOT / 'scripts/release_check.py')
        release = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(release)
        latest = 'a' * 40
        with patch.object(release, 'git', side_effect=['b' * 40, 'main', True]) as git:
            lines = release.report('v3.0.2', latest)
        text = '\n'.join(lines)
        self.assertIn('git fetch --no-tags', text)
        self.assertIn('refs/tags/v3.0.2', text)
        self.assertIn('git merge --ff-only FETCH_HEAD', text)
        self.assertNotIn('git reset', text)
        self.assertTrue(all(call.args[0] != 'fetch' for call in git.call_args_list))
        with patch.object(release, 'git', return_value=latest):
            self.assertIn('matches', '\n'.join(release.report('v3.0.2', latest)))
        with patch.object(release, 'git', side_effect=['b' * 40, 'main', False, True]):
            self.assertIn('Do not downgrade', '\n'.join(release.report('v3.0.2', latest)))

    def test_missing_host_helper_explains_how_to_enable_backup_and_restore(self):
        launcher = self.directory / 'maintenance.sh'
        source = (ROOT / 'maintenance.sh').read_text()
        launcher.write_text(source.replace('/usr/local/libexec/hermes-maintenance-v3.py',
                                           str(self.directory / 'missing-helper')))
        for args in [('backup',), ('list-backups',), ('restore', 'example', '--accept-data-loss')]:
            with self.subTest(args=args):
                result = subprocess.run(['bash', str(launcher), *args], env=self.env,
                                        text=True, capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 2)
                self.assertIn('Host maintenance helper is not installed', result.stderr)
                self.assertIn('docs/host-maintenance.md#administrator-provisioning-and-trust-boundary', result.stderr)
                self.assertIn('./configure.sh --no-install', result.stderr)
                self.assertIn('No rollout was started', result.stderr)
        self.assertFalse(self.calls.exists())

    def test_status_fallback_is_labeled_workload_only(self):
        launcher = self.directory / 'maintenance.sh'
        source = (ROOT / 'maintenance.sh').read_text()
        launcher.write_text(source.replace('/usr/local/libexec/hermes-maintenance-v3.py',
                                           str(self.directory / 'missing-helper')))
        env = {k: v for k, v in self.env.items() if k != 'ENV_FILE'}
        def status():
            return subprocess.run(['bash', str(launcher), 'status'], env=env,
                                  text=True, capture_output=True, timeout=15)
        empty = status()
        self.assertNotEqual(empty.returncode, 0)
        self.assertIn('./configure.sh --no-install', empty.stderr)
        self.assertFalse(self.calls.exists())
        (self.directory / 'hermes.env').write_text('HERMES_NAMESPACE=fixture\nHERMES_AUTH_MODE=local-password\n')
        result = status()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Workload status only', result.stderr)
        self.assertIn('docs/host-maintenance.md', result.stderr)
        self.assertIn('-n fixture get pods,svc,ingress,networkpolicy -o wide', self.calls.read_text())

    def test_maintenance_guidance_by_state(self):
        helper = self.directory / 'helper'
        helper.touch(mode=0o700)
        sudo = self.directory / 'sudo'
        sudo.write_text('#!/bin/sh\necho "$FAILURE" >&2\nexit 3\n')
        sudo.chmod(0o700)
        launcher = self.directory / 'maintenance.sh'
        launcher.write_text((ROOT / 'maintenance.sh').read_text()
                            .replace('/usr/local/libexec/hermes-maintenance-v3.py', str(helper))
                            .replace('/usr/bin/sudo', str(sudo)))
        env = {k: v for k, v in self.env.items() if k != 'ENV_FILE'}
        def run(*args, failure=''):
            return subprocess.run(['bash', str(launcher), *args], env={**env, 'FAILURE': failure},
                                  capture_output=True, text=True, timeout=10)
        self.assertIn('./configure.sh --no-install', run().stderr)
        config = self.directory / 'hermes.env'
        valid = 'HERMES_NAMESPACE=fixture\nHERMES_AUTH_MODE=local-password\nHERMES_VELERO_STORAGE_LOCATION=fixture\n'
        config.write_text(valid + 'KUBECONFIG=/private/not-for-output\n')
        stale = 'ERROR: Installed helper differs from enrolled source; re-enroll this checkout'
        missing = ('ERROR: This checkout is not enrolled for host maintenance; have an administrator '
                   'stage the reviewed revision, then run ./provision-host.sh')
        output = run('status', failure=missing)
        self.assertEqual(output.returncode, 3)
        self.assertNotIn('provision-host.sh', output.stderr)
        self.assertIn('  ./maintenance.sh setup\n', output.stderr)
        self.assertNotIn('list-backups', output.stderr)
        self.assertIn('  ./maintenance.sh setup\n', run(failure=stale).stderr)
        for cmd in ('status', 'backup', 'list-backups'):
            result = run(cmd, failure=stale)
            self.assertEqual(result.returncode, 3)
            self.assertIn('  ./maintenance.sh setup\n', result.stderr)
            self.assertNotIn('/private/not-for-output', result.stderr)
        for invalid in ('KUBECONFIG=relative', 'KUBECONFIG=/one\nKUBECONFIG=/two', 'broken line'):
            config.write_text(valid + invalid + '\n')
            error = run('status', failure=missing).stderr
            self.assertNotIn('setup --kubeconfig', error)
            self.assertIn('configuration', error)
        config.write_text(valid)
        self.assertIn('setup --kubeconfig PROTECTED_PATH', run('status', failure=stale).stderr)
        denied = run('status', failure='sudo: a password is required')
        self.assertIn('sudo -l', denied.stderr)
        self.assertNotIn('re-enroll', denied.stderr)
        self.assertIn('check permission for',
                      run('status', failure='sudo: user is not allowed to execute helper').stderr)
        self.assertIn('does not prove an RBAC denial', run('status', failure='ERROR: Command failed: kubectl').stderr)
        for reason in ('Upgrade requires explicit disabled bootstrap', 'Upgrade must not replace addon packages'):
            gated = run('plan', failure='ERROR: ' + reason)
            self.assertIn('image-only', gated.stderr)
            self.assertNotIn('--latest-stable', gated.stderr)
        self.assertIn('./maintenance.sh review-pins', run('restore', 'example', '--accept-data-loss',
                      failure='ERROR: Restore requires reviewed image pins').stderr)
        mismatch = run('status', failure='ERROR: Cluster identity mismatch')
        self.assertIn('Do not re-enroll', mismatch.stderr)
        self.assertNotIn('./maintenance.sh setup', mismatch.stderr)
        unknown = run('status', failure='ERROR: cannot identify cluster')
        self.assertIn('ERROR: cannot identify cluster', unknown.stderr)
        self.assertIn('administrator', unknown.stderr)
        self.assertNotIn('./maintenance.sh setup', unknown.stderr)

    def test_backup_launch_keeps_one_shot_hint_and_adds_watch_on_stderr(self):
        op = 'checkout-' + 'a' * 24 + '-' + 'b' * 12
        helper = self.directory / 'host-helper'
        helper.touch(mode=0o700)
        sudo = self.directory / 'sudo'
        sudo.write_text('#!/bin/sh\nprintf "%s" "$LAUNCH_OUTPUT"\nexit "$LAUNCH_RC"\n')
        sudo.chmod(0o700)
        launcher = self.directory / 'maintenance.sh'
        launcher.write_text((ROOT / 'maintenance.sh').read_text()
                            .replace('/usr/local/libexec/hermes-maintenance-v3.py', str(helper))
                            .replace('/usr/bin/sudo', str(sudo)))
        env = {key: value for key, value in self.env.items() if key != 'ENV_FILE'}
        output = f'state: started, not completed\noperation: {op}\nnext: maintenance.sh logs {op}\n'
        for code in (0, 7):
            with self.subTest(code=code):
                result = subprocess.run(['bash', str(launcher), 'backup'],
                                        env={**env, 'LAUNCH_OUTPUT': output, 'LAUNCH_RC': str(code)},
                                        text=True, capture_output=True, timeout=15)
                self.assertEqual(result.returncode, code)
                self.assertEqual(result.stdout, output)
                if code == 0:
                    self.assertIn(f'watch -n 5 -x -- bash {launcher} logs {op}', result.stderr)
                else:
                    self.assertNotIn('watch', result.stderr)

    def test_host_command_routing_with_isolated_helper(self):
        # Substitute only fixed executable paths in a disposable copy. Never
        # install a helper or invoke real sudo/cluster commands from this test.
        helper = self.directory / 'host-helper'
        helper.write_text('#!/bin/sh\nexit 0\n')
        helper.chmod(0o700)
        sudo = self.directory / 'sudo'
        sudo.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$CALLS"\n')
        sudo.chmod(0o700)
        launcher = self.directory / 'maintenance.sh'
        source = (ROOT / 'maintenance.sh').read_text()
        launcher.write_text(source.replace('/usr/local/libexec/hermes-maintenance-v3.py',
                                           str(helper)).replace('/usr/bin/sudo', str(sudo)))
        launcher.chmod(0o700)
        env = {key: value for key, value in self.env.items() if key != 'ENV_FILE'}
        # Status routing and revision readback are exercised by the checkout journey.
        for args in [('plan', '--latest-stable'), ('render',),
                     ('upgrade', 'reviewed-plan'), ('logs', 'operation'),
                     ('backup',), ('list-backups',),
                     ('restore', 'exact-backup', '--accept-data-loss')]:
            with self.subTest(args=args):
                result = subprocess.run([str(launcher), *args], env=env,
                                        capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.calls.read_text().splitlines(),
                                 [str(helper), '--checkout', str(self.directory), *args])

    def test_setup_gives_admin_handoff_or_enrolls_and_verifies(self):
        fixture = self.directory / 'checkout'
        fixture.mkdir()
        scripts = fixture / 'scripts'
        self.copy_preflight(fixture)
        helper = self.directory / 'host-helper'
        sudo = self.directory / 'sudo'
        launcher = fixture / 'maintenance.sh'
        launcher.write_text((ROOT / 'maintenance.sh').read_text()
                            .replace('/usr/local/libexec/hermes-maintenance-v3.py', str(helper))
                            .replace('/usr/bin/sudo', str(sudo)))
        launcher.chmod(0o700)
        setup = ROOT / 'scripts/maintenance_setup.sh'
        source = setup.read_text().replace('/usr/local/libexec/hermes-provision-host-v3.py', str(self.directory / 'provisioner'))
        (scripts / setup.name).write_text(source)
        file = fixture / 'provision-host.sh'
        file.write_text('#!/bin/sh\nif [ -n "$MISSING_SOURCE" ]; then\n'
                        '  printf "%s\\n" "ERROR: FileNotFoundError; enrollment failed (details suppressed)" >&2\n  exit 1\nfi\n'
                        'printf "%s\\n" "enroll $*" >> "$CALLS"\n')
        file.chmod(0o700)
        (fixture / 'hermes.env').write_text('HERMES_NAMESPACE=fixture\nHERMES_AUTH_MODE=local-password\nHERMES_VELERO_STORAGE_LOCATION=fixture\n')
        for args in (['init', '-q'], ['add', 'maintenance.sh', 'provision-host.sh'],
                     ['-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                      '-c', 'commit.gpgsign=false', 'commit', '-qm', 'Fixture']):
            subprocess.run(['git', *args], cwd=fixture, check=True, capture_output=True)
        revision = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=fixture, text=True).strip()
        env = {k: v for k, v in self.env.items() if k != 'ENV_FILE'}
        missing_path = subprocess.run(['bash', str(launcher), 'setup'],
                                      env={**env, 'KUBECONFIG': '/interactive/operator-config'},
                                      text=True, capture_output=True, timeout=15)
        self.assertEqual(missing_path.returncode, 2)
        self.assertIn('Choose a protected kubeconfig', missing_path.stderr)
        self.assertIn('./maintenance.sh setup --kubeconfig PROTECTED_PATH', missing_path.stderr)
        self.assertNotIn('sudo -- /bin/bash -c', missing_path.stderr)
        self.assertFalse(self.calls.exists())
        missing = subprocess.run(['bash', str(launcher), 'setup', '--kubeconfig', '/protected/existing/kubeconfig'],
                                 env=env, text=True, capture_output=True, timeout=15)
        self.assertEqual(missing.returncode, 2, missing.stderr)
        self.assertIn('  ./maintenance.sh setup --kubeconfig /protected/existing/kubeconfig', missing.stderr)
        self.assertIn('Target namespace: fixture', missing.stdout)
        self.assertIn('sudo -- /bin/bash -c', missing.stderr)
        self.assertIn(revision, missing.stderr)
        self.assertIn('https://github.com/Tuxbull-Open-Source/kube.hermes_setup.git', missing.stderr)
        # Parse the emitted administrator command via Bash's own quoting, but never
        # execute sudo or the administrator program during this test.
        command = next(line for line in missing.stderr.splitlines() if line.startswith('sudo -- /bin/bash -c '))
        parsed = subprocess.run(['bash', '-c', 'sudo() { printf "%s\\0" "$@"; }; ' + command],
                                check=True, capture_output=True, timeout=15).stdout.decode().split('\0')
        self.assertEqual(parsed[:3], ['--', '/bin/bash', '-c'])
        self.assertEqual(parsed[4:6], ['_', revision])
        subprocess.run(['bash', '-n'], input=parsed[3], text=True, check=True, timeout=15)
        self.assertFalse(self.calls.exists())

        helper.touch(mode=0o700)
        sudo.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$CALLS"\n'
                        f"printf 'source_revision: %s\\n' '{revision}'\n")
        sudo.chmod(0o700)
        (self.directory / 'provisioner').touch(mode=0o700)

        unstaged = subprocess.run(['bash', str(launcher), 'setup', '--kubeconfig', '/protected/existing/kubeconfig'], env={**env, 'MISSING_SOURCE': 'yes'},
                                  text=True, capture_output=True, timeout=15)
        self.assertEqual(unstaged.returncode, 2)
        self.assertIn('sudo -- /bin/bash -c ', unstaged.stderr)
        self.assertIn('already staged', parsed[3])
        self.assertFalse(self.calls.exists())

        ready = subprocess.run(['bash', str(launcher), 'setup', '--kubeconfig', '/protected/existing/kubeconfig'],
                               env=env, text=True, capture_output=True, timeout=15)
        self.assertEqual(ready.returncode, 0, ready.stderr)
        self.assertEqual(self.calls.read_text().splitlines(), [
            f'enroll --revision {revision} --kubeconfig /protected/existing/kubeconfig',
            f'{helper} --checkout {fixture} status', f'{helper} --checkout {fixture} list-backups',
        ])
        self.calls.unlink()
        original = sudo.read_text()
        for failed in ('status', 'list-backups'):
            sudo.write_text('#!/bin/sh\nfor last do :; done\n[ "$last" != ' + failed + ' ] || exit 7\n'
                                f"printf 'source_revision: %s\\n' '{revision}'\n")
            verify = subprocess.run(['bash', str(launcher), 'setup', '--kubeconfig', '/protected/existing/kubeconfig'],
                                    env=env, text=True, capture_output=True, timeout=15)
            self.assertEqual(verify.returncode, 7)
            self.assertIn('Enrollment succeeded', verify.stderr)
            self.assertIn('./maintenance.sh ' + failed, verify.stderr)
            self.assertNotIn('sudo -- /bin/bash -c', verify.stderr)
        sudo.write_text(original)
        self.calls.unlink()
        with (fixture / 'hermes.env').open('a') as config:
            config.write('KUBECONFIG=/protected/existing/kubeconfig\n')
        conflict = subprocess.run(['bash', str(launcher), 'setup', '--kubeconfig', '/different'],
                                  env=env, text=True, capture_output=True, timeout=15)
        self.assertNotEqual(conflict.returncode, 0)
        self.assertIn('omit --kubeconfig', conflict.stderr)
        self.assertIn('./maintenance.sh setup', conflict.stderr)
        self.assertFalse(self.calls.exists())
        configured = subprocess.run(['bash', str(launcher), 'setup'], env=env,
                                    text=True, capture_output=True, timeout=15)
        self.assertEqual(configured.returncode, 0, configured.stderr)
        self.assertEqual(self.calls.read_text().splitlines()[0], f'enroll --revision {revision}')

    def test_native_recovery_rejects_legacy_options_before_host_access(self):
        import sys
        for args in [('backup', '--full'), ('backup', '--data-only'),
                     ('restore', 'example-backup'),
                     ('restore', 'example-backup', '--password-stdin')]:
            result = subprocess.run([sys.executable, str(ROOT / 'scripts/host_maintenance.py'),
                                     '--checkout', str(self.directory), *args],
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertFalse(self.calls.exists())

    def test_restart_preserves_namespace_and_enabled_set(self):
        self.env.update(HERMES_DASHBOARD_ENABLED="false", HERMES_WEBUI_ENABLED="false",
                        HERMES_BROWSER_ENABLED="false")
        result = self.run_cli("restart")
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.run_cli('upgrade')
        self.assertEqual(result.returncode, 2)
        self.assertIn('No rollout was started', result.stderr)
        calls = self.calls.read_text().splitlines()
        self.assertEqual(calls, [
            "-n hermes rollout restart deploy/hermes-agent",
            "-n hermes rollout status deploy/hermes-agent --timeout=600s",
        ])


if __name__ == "__main__":
    unittest.main()
