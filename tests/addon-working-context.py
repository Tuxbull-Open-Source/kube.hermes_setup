#!/usr/bin/env python3
"""Exercise the template's addon context with real uv and an offline fixture."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

root = Path(__file__).resolve().parents[1]
text = (root / 'manifests/hermes.yaml.tpl').read_text()
block = text.split('if [ -f /tmp/hermes-bootstrap/addons/requirements.txt ]; then\n', 1)[1]
block = block.split('            fi\n            rm -rf /tmp/hermes-bootstrap', 1)[0]
lines = [line.strip() for line in block.splitlines() if line.strip() and not line.lstrip().startswith('#')]
assert lines[:2] == ['(', 'cd /opt/data']
assert lines[-1] == ')'
assert '--no-config' not in block and '--exclude-newer' not in block
install = next(line for line in lines if line.startswith('uv pip install '))
uv = shutil.which('uv')
assert uv, 'real uv is required for this regression'
with tempfile.TemporaryDirectory(prefix='addon-context-') as tmp:
    tmp = Path(tmp)
    agent, addon, user = (tmp / name for name in ('agent', 'addon', 'user'))
    for path in (agent, addon, user / 'uv'):
        path.mkdir(parents=True)
    # Deliberately invalid project setting makes accidental discovery observable,
    # with a local wheel and no network/package age dependency.
    marker = '[tool.uv]\nexclude-newer = "invalid-project-marker"\n'
    (agent / 'pyproject.toml').write_text(marker)
    requirements = tmp / 'requirements.txt'
    wheel = tmp / 'context_fixture-1.0-py3-none-any.whl'
    with zipfile.ZipFile(wheel, 'w') as archive:
        archive.writestr('context_fixture-1.0.dist-info/METADATA', 'Metadata-Version: 2.1\nName: context-fixture\nVersion: 1.0\n')
        archive.writestr('context_fixture-1.0.dist-info/WHEEL', 'Wheel-Version: 1.0\nGenerator: regression\nRoot-Is-Purelib: true\nTag: py3-none-any\n')
        archive.writestr('context_fixture-1.0.dist-info/RECORD', '')
    requirements.write_text(str(wheel) + '\n')
    env = {k: v for k, v in os.environ.items() if not k.startswith('UV_')}
    env.update(XDG_CONFIG_HOME=str(user), XDG_CONFIG_DIRS=str(tmp / 'system'),
               UV_OFFLINE='1', UV_PYTHON_DOWNLOADS='never', HERMES_ADDON_VENV=str(tmp / 'venv'))
    subprocess.run([uv, 'venv', '--python', shutil.which('python3'), str(tmp / 'venv')],
                   cwd=addon, env=env, check=True, capture_output=True)
    command = install.replace('/tmp/hermes-bootstrap/addons/requirements.txt', str(requirements))
    def run(script):
        return subprocess.run(['sh', '-ec', script], cwd=agent, env=env,
                              text=True, capture_output=True)
    control = run(command)
    assert 'invalid-project-marker' in control.stderr, 'control must discover Agent project policy'
    # Use the exact template cd, remapping only the PVC path into our fixture.
    separated = '(\n' + lines[1].replace('/opt/data', str(addon)) + '\n' + command + '\n)'
    result = run(separated)
    assert result.returncode == 0, result.stderr
    assert 'invalid-project-marker' not in result.stderr
    (user / 'uv/uv.toml').write_text('exclude-newer = "invalid-user-marker"\n')
    assert run(separated).returncode != 0, 'user configuration must still apply'
    (user / 'uv/uv.toml').unlink()
    env['UV_EXCLUDE_NEWER'] = 'invalid-environment-marker'
    assert run(separated).returncode != 0, 'explicit environment policy must still apply'
    assert (agent / 'pyproject.toml').read_text() == marker
print('PASS addon cwd separation; Agent marker unchanged; user/env policies retained')
