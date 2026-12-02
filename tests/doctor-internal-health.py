#!/usr/bin/env python3
"""Run the actual doctor function with mocked kubectl/curl; no cluster access."""
import itertools
import os
from pathlib import Path
import re
import subprocess

source = (Path(__file__).resolve().parents[1] / 'doctor.sh').read_text()
function = re.search(r"check_internal_health\(\) \{\n.*?\n\}", source, re.S).group()
setup = r'''
set -euo pipefail
fail_count=0
ok() { printf 'OK %s\n' "$*"; }
fail() { printf 'FAIL %s\n' "$*"; fail_count=$((fail_count+1)); }
is_truthy() { [[ "$1" == true ]]; }
curl() {
  [[ "$*" == *'--connect-timeout 5 --max-time 10 -o /dev/null'* ]] || exit 99
  printf 'SECRET cookie Location token query body\n' >&2
  case "${@: -1}" in
    *hermes-agent*) printf %s "$A"; return "$AR" ;;
    *hermes-webui*) printf %s "$W"; return "$WR" ;;
    *hermes-dashboard*) printf %s "$D"; return "$DR" ;;
  esac
}
kubectl() {
  [[ "$*" == '-n test exec deployment/hermes-agent -c hermes-agent -- sh -lc '* ]] || exit 99
  [[ "$*" != *' run '* ]] || exit 99
  printf 'SECRET kubectl stderr\n' >&2
  printf 'SECRET kubectl stdout\n'
  if [[ "$EXEC" != before ]]; then eval "${@: -1}"; fi
  printf 'SECRET trailing output\n'
  [[ "$EXEC" == success ]]
}
check_internal_health
printf 'COUNT %s\n' "$fail_count"
[[ "$fail_count" == 0 ]]
'''
count = 0
for mode, endpoint, code in itertools.product(
    ('local-password', 'external-oidc'), ('A', 'W', 'D'), ('200', '302', '401', '403', '404', '500')):
    env = dict(os.environ, HERMES_NAMESPACE='test', HERMES_AUTH_MODE=mode,
               HERMES_WEBUI_ENABLED='true', HERMES_DASHBOARD_ENABLED='true',
               A='200', W='200', D='302', AR='0', WR='0', DR='0', EXEC='success')
    env[endpoint] = code
    expected = code == '200' or (endpoint == 'D' and code == '302')
    result = subprocess.run(['bash', '-c', function + '\n' + setup], env=env, text=True, capture_output=True)
    assert (result.returncode == 0) == expected, (mode, endpoint, code, result.stdout, result.stderr)
    assert 'SECRET' not in result.stdout + result.stderr
    assert result.stdout.count('HTTP') == 3
    count += 1
for execution, transport in itertools.product(('success', 'before', 'after'), (False, True)):
    env.update(A='000' if transport else '200', W='500', D='302', AR='28' if transport else '0', EXEC=execution)
    result = subprocess.run(['bash', '-c', function + '\n' + setup], env=env, text=True, capture_output=True)
    assert result.returncode != 0
    assert 'SECRET' not in result.stdout + result.stderr
    assert ('probe execution failed' in result.stdout) == (execution != 'success')
    if execution != 'before':
        assert 'hermes-webui /health unexpected HTTP 500' in result.stdout
        assert 'hermes-dashboard / HTTP 302' in result.stdout
        assert ('curl rc=28' in result.stdout) == transport
    else:
        assert 'unexpected HTTP' not in result.stdout
    count += 1
# Even three successful endpoint records cannot conceal an exec failure.
env.update(A='200', W='200', D='302', AR='0', EXEC='after')
result = subprocess.run(['bash', '-c', function + '\n' + setup], env=env, text=True, capture_output=True)
assert result.returncode != 0 and 'probe execution failed' in result.stdout
count += 1
for webui, dashboard in itertools.product(('true', 'false'), repeat=2):
    env.update(EXEC='success', HERMES_WEBUI_ENABLED=webui, HERMES_DASHBOARD_ENABLED=dashboard)
    result = subprocess.run(['bash', '-c', function + '\n' + setup], env=env, text=True, capture_output=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.count('OK ') == 1 + (webui == 'true') + (dashboard == 'true')
    count += 1
# Missing/malformed HTTP records and nonzero curl status never become healthy.
for code, rc in (('', '0'), ('SECRET injected', '0'), ('20', '0'),
                 ('200 SECRET', '0'), ('200', '7'), ('000', '28')):
    env.update(EXEC='success', HERMES_WEBUI_ENABLED='true', HERMES_DASHBOARD_ENABLED='true',
               A=code, AR=rc, W='200', WR='0', D='302', DR='0')
    result = subprocess.run(['bash', '-c', function + '\n' + setup], env=env, text=True, capture_output=True)
    assert result.returncode != 0, (code, rc, result.stdout)
    assert 'SECRET' not in result.stdout + result.stderr
    assert 'hermes-agent /health HTTP 200' not in result.stdout
    count += 1
print(f'PASS {count} internal-health cases (exec only, sanitized errors, both auth modes)')
