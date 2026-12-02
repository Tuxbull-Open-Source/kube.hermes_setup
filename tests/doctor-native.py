#!/usr/bin/env python3
"""Native caller kubeconfig and fail-fast diagnostics; no cluster access."""
import os
import pathlib
import subprocess
import tempfile

candidate = pathlib.Path(__file__).resolve().parents[1] / 'doctor.sh'
with tempfile.TemporaryDirectory(prefix='doctor-native-', dir=os.environ.get('TMPDIR')) as tmp:
    root = pathlib.Path(tmp)
    config = root / 'installer.env'
    config.write_text('KUBECONFIG=/root/worker-config\nHOME=/root\nHERMES_NAMESPACE=test\nHERMES_BOOTSTRAP_PROFILE=\n')
    stub = root / 'kubectl'
    stub.write_text('''#!/bin/bash
printf '%s|%s|%s\\n' "${KUBECONFIG-UNSET}" "$HOME" "$*" >> "$CALLS"
if [[ "$*" == 'config current-context' ]]; then
  if [[ "$CASE" == missing ]]; then echo 'current-context is not set SECRET_SENTINEL' >&2; exit 1; fi
  echo fixture; exit 0
fi
case "$CASE" in
 permission) echo 'permission denied SECRET_SENTINEL' >&2; exit 1;;
 forbidden) echo 'Forbidden SECRET_SENTINEL' >&2; exit 1;;
 unauthorized) echo 'Unauthorized SECRET_SENTINEL' >&2; exit 1;;
 unreachable) echo 'connection refused SECRET_SENTINEL' >&2; exit 1;;
 absent) exit 0;;
 *) echo namespace/test;;
esac
''')
    stub.chmod(0o755)
    count = 0
    for selection in [None, '', '/caller/config', '/first:/second']:
        for case in ['healthy', 'missing', 'permission', 'forbidden', 'unauthorized', 'unreachable', 'absent']:
            calls = root / 'calls'
            calls.write_text('')
            env = os.environ.copy()
            env.update(PATH=f'{root}:' + env['PATH'], HOME=str(root), ENV_FILE=str(config), HERMES_DOCTOR_LIB_ONLY='true', CALLS=str(calls), CASE=case)
            env.pop('KUBECONFIG', None)
            if selection is not None:
                env['KUBECONFIG'] = selection
            script = 'source "$1"; check_rollouts() { echo DEPENDENT_CHECK; }; check_auth_mode() { echo DEPENDENT_CHECK; }; '
            if case == 'healthy':
                script += 'check_k8s'
            else:
                script += 'main'
            result = subprocess.run(['bash', '-c', script, 'test', str(candidate)], env=env, capture_output=True, text=True)
            output = result.stdout + result.stderr
            assert (result.returncode == 0) == (case == 'healthy'), (selection, case, output)
            assert 'SECRET_SENTINEL' not in output and 'DEPENDENT_CHECK' not in output, output
            lines = calls.read_text().splitlines()
            assert len(lines) == (1 if case == 'missing' else 2), lines
            for line in lines:
                assert line.split('|')[:2] == [selection if selection is not None else 'UNSET', str(root)], line
            assert lines[0].endswith('|config current-context'), lines
            if len(lines) == 2:
                assert '--request-timeout=10s get ns test --ignore-not-found -o name' in lines[1], lines
            if case == 'absent':
                assert 'namespace test missing' in output
            if case == 'permission':
                assert 'unreadable (permission denied)' in output
            if case == 'forbidden':
                assert 'insufficient permissions' in output
            count += 1
    print(f'PASS: {count} mock scenarios (caller/unset/empty/colon list, healthy and fail-fast errors)')
subprocess.run(['bash', '-n', str(candidate)], check=True)
print('PASS: bash syntax')
