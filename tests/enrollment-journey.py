#!/usr/bin/env python3
"""Local CLI journey. Privilege, inventory, Velero and systemd are simulated."""
import hashlib
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / 'scripts'))
import provision_host as provision
import host_maintenance as host


def fixture_process(root, argv):
    """Substitute only the host boundary; persist actual stage/binding/lock files."""
    assert os.geteuid() != 0 and root == root.resolve() and root.is_dir()
    checkout = root / 'checkout'
    state = root / 'state'
    provision.SOURCES, provision.CONFIG = root / 'sources', root / 'config'
    provision.STATE, provision.RECOVERY = state, state / 'recovery'
    provision.AUDIT = root / 'audit'
    provision.PROVISION, provision.HELPER = root / 'provisioner', root / 'helper'
    host.CONFIG, host.STATE, host.SELF = provision.CONFIG, state, str(provision.HELPER)

    def trusted(path, regular=False):
        path = Path(path)
        assert path.is_relative_to(root) and path == path.resolve()
        st = path.stat()
        assert st.st_uid == os.getuid() and not st.st_mode & 0o022
        if regular:
            assert path.is_file()
        return path

    def inventory(credential, *args):
        assert Path(credential) == root / 'credential'
        if args in [('get', 'namespace', 'fixture'), ('get', 'namespace', 'kube-system')]:
            return {'metadata': {'uid': args[-1] + '-uid'}}
        assert args[:3] == ('-n', 'fixture', 'get')
        items = {'pvc': [{'metadata': {'name': name, 'uid': name}, 'status': {'phase': 'Bound'}}
                         for name in ('hermes-home', 'hermes-workspace')],
                 'secrets': [], 'deployments': [{'metadata': {'name': 'hermes-agent'},
                                                 'spec': {'replicas': 1}, 'status': {'availableReplicas': 1}}]}
        return {'items': items[args[3]]}

    provision.trusted = host.trusted = trusted
    provision.kube = inventory
    host.kube = lambda binding, *args: inventory(binding['kubeconfig'], *args)
    provision.no_workers = lambda: None
    if argv[0] == 'stage':
        archive = root / 'source.tar'
        provision.stage(archive, hashlib.sha256(archive.read_bytes()).hexdigest(), argv[1])
    elif argv[0] == 'enroll':
        assert argv[1:2] == ['--revision'] and argv[3:4] == ['--kubeconfig']
        provision.enroll(checkout, argv[2], argv[4])
    else:
        assert argv[:3] == [str(provision.HELPER), '--checkout', str(checkout)]
        class Backend:
            def list_backups(self, namespace):
                assert namespace == 'fixture'
                return []

            def preflight(self, namespace):
                assert namespace == 'fixture'

        def launch(args):
            assert args[0] == 'systemd-run' and args[-1] == 'backup'
            (root / 'dispatch.json').write_text(json.dumps(args))

        real_statvfs = os.statvfs
        with patch.object(host.os, 'geteuid', return_value=0), \
                patch.object(host.os, 'statvfs', side_effect=lambda _: real_statvfs(root)), \
                patch.object(host, 'recovery_backend', return_value=Backend()), patch.object(host, 'run', launch):
            return host.main(argv[1:])
    return 0


class Journey(unittest.TestCase):
    def test_owner_setup_verifies_the_binding_used_by_subsequent_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            root.chmod(0o700)  # Do not inherit a workspace setgid bit into the fixture.
            checkout = root / 'checkout'
            scripts = checkout / 'scripts'
            scripts.mkdir(parents=True)
            for name in provision.REQUIRED:
                shutil.copyfile(ROOT / name, checkout / name)
            shutil.copyfile(ROOT / 'scripts/maintenance_preflight.py', scripts / 'maintenance_preflight.py')
            proc = shlex.join([sys.executable, __file__, 'fixture', str(root)])
            def script(path, contents):
                path.write_text(contents)
                path.chmod(0o700)
            script(root / 'sudo', '#!/bin/sh\nexec ' + proc + ' "$@"\n')
            script(checkout / 'provision-host.sh', '#!/bin/sh\nexec ' + proc + ' enroll "$@"\n')
            script(checkout / 'maintenance.sh', (ROOT / 'maintenance.sh').read_text()
                   .replace('/usr/local/libexec/hermes-maintenance-v3.py', str(root / 'helper'))
                   .replace('/usr/bin/sudo', str(root / 'sudo')))
            script(scripts / 'maintenance_setup.sh', (ROOT / 'scripts/maintenance_setup.sh').read_text()
                   .replace('/usr/local/libexec/hermes-provision-host-v3.py', str(root / 'provisioner')))
            env = {'PATH': os.environ['PATH'], 'HOME': str(root), 'PYTHONDONTWRITEBYTECODE': '1'}
            def call(*args, rc=0):
                result = subprocess.run(args, cwd=checkout, env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, rc, result.stderr)
                return result
            call('git', 'init', '-q'); call('git', 'add', '.')
            call('git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid', 'commit', '-qm', 'Fixture')
            rev = call('git', 'rev-parse', 'HEAD').stdout.strip()
            config = checkout / 'hermes.env'
            config.write_text('HERMES_NAMESPACE=fixture\nHERMES_AUTH_MODE=local-password\n'
                              'HERMES_VELERO_STORAGE_LOCATION=fixture\nHERMES_BOOTSTRAP_MODE=missing\n'
                              'HERMES_ADDON_REQUIREMENTS=requirements.txt\n'
                              'HERMES_AGENT_IMAGE=nousresearch/hermes-agent:v1.2.3\n'
                              'HERMES_WEBUI_IMAGE=ghcr.io/nesquena/hermes-webui:1.2.3\n'
                              'HERMES_BROWSER_IMAGE=ghcr.io/browserless/chromium:v1.2.3\n')
            original = config.read_bytes()
            worker = root / 'credential'; worker.touch(mode=0o600)
            args = ('./maintenance.sh', 'setup', '--kubeconfig', str(worker))
            self.assertIn('sudo -- /bin/bash -c', call(*args, rc=2).stderr)
            call('git', 'archive', '--format=tar', '--output=' + str(root / 'source.tar'), rev)
            call(sys.executable, __file__, 'fixture', str(root), 'stage', rev)
            (root / 'provisioner').touch(mode=0o700)
            self.assertIn('Maintenance setup verified for namespace fixture', call(*args).stdout)
            record = json.loads(next((root / 'config').glob('checkout-*.json')).read_text())
            self.assertEqual((record['source_revision'], record['kubeconfig']), (rev, str(worker)))
            self.assertNotIn('KUBECONFIG', config.read_text())
            self.assertIn('resource_health: true', call('./maintenance.sh', 'status').stdout)
            self.assertIn('image-only', call('./maintenance.sh', 'plan', rc=1).stderr)
            self.assertIn('review-pins --restore', call('./maintenance.sh', 'restore', 'fixture-point',
                                                      '--accept-data-loss', rc=1).stderr)
            self.assertEqual(config.read_bytes(), original)
            self.assertFalse((root / 'dispatch.json').exists())
            self.assertIn('state: started, not completed', call('./maintenance.sh', 'backup').stdout)
            self.assertEqual(json.loads((root / 'dispatch.json').read_text())[-1], 'backup')
            self.assertIn('invalid plan ID', call('./maintenance.sh', 'upgrade', 'unknown', rc=1).stderr)
            call('git', '-c', 'user.name=Fixture', '-c', 'user.email=fixture@example.invalid',
                 'commit', '--allow-empty', '-qm', 'Next revision')
            drift = call('./maintenance.sh', 'status', rc=1)
            self.assertIn('checkout revision differs', drift.stderr)
            self.assertIn('setup --kubeconfig PROTECTED_PATH', drift.stderr)
            with config.open('a') as f:
                f.write('UNREVIEWED=change\n')
            self.assertIn('Do not re-enroll', call('./maintenance.sh', 'status', rc=1).stderr)


if __name__ == '__main__':
    if sys.argv[1:2] == ['fixture']:
        try:
            sys.exit(fixture_process(Path(sys.argv[2]), sys.argv[3:]))
        except (host.Error, provision.Error) as exc:
            sys.exit('ERROR: ' + str(exc))
    unittest.main()
