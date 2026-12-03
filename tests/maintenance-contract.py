#!/usr/bin/env python3
"""Run the maintenance CLI without cluster access; guard removed backup commands."""
import os
from pathlib import Path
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
                self.assertIn('./provision-host.sh', result.stderr)
                self.assertIn('No rollout was started', result.stderr)
        self.assertFalse(self.calls.exists())

    def test_status_fallback_is_labeled_workload_only(self):
        launcher = self.directory / 'maintenance.sh'
        source = (ROOT / 'maintenance.sh').read_text()
        launcher.write_text(source.replace('/usr/local/libexec/hermes-maintenance-v3.py',
                                           str(self.directory / 'missing-helper')))
        result = subprocess.run(['bash', str(launcher), 'status'], env=self.env,
                                text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('Workload status only', result.stderr)
        self.assertIn('docs/host-maintenance.md', result.stderr)
        self.assertIn('-n hermes get pods,svc,ingress,networkpolicy -o wide', self.calls.read_text())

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
        for args in [('status',), ('plan', '--latest-stable'), ('render',),
                     ('upgrade', 'reviewed-plan'), ('logs', 'operation'),
                     ('backup',), ('list-backups',),
                     ('restore', 'exact-backup', '--accept-data-loss')]:
            with self.subTest(args=args):
                result = subprocess.run([str(launcher), *args], env=env,
                                        capture_output=True, text=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.calls.read_text().splitlines(),
                                 [str(helper), '--checkout', str(self.directory), *args])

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

    def test_status_restart_preserve_namespace_and_enabled_set(self):
        self.env.update(HERMES_DASHBOARD_ENABLED="false", HERMES_WEBUI_ENABLED="false",
                        HERMES_BROWSER_ENABLED="false")
        for command in ("status", "restart"):
            result = self.run_cli(command)
            self.assertEqual(result.returncode, 0, result.stderr)
        result = self.run_cli('upgrade')
        self.assertEqual(result.returncode, 2)
        self.assertIn('No rollout was started', result.stderr)
        calls = self.calls.read_text().splitlines()
        self.assertEqual(calls, [
            "-n hermes get pods,svc,ingress,networkpolicy -o wide",
            "-n hermes rollout restart deploy/hermes-agent",
            "-n hermes rollout status deploy/hermes-agent --timeout=600s",
        ])


if __name__ == "__main__":
    unittest.main()
