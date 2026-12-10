# /// script
# requires-python = ">=3.10"
# dependencies = ["shfmt-py==4.3.0"]
# ///
"""Inventory *source* only. Never invoke an installer, expand a shell string, or open an env file."""
import argparse
import ast
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import textwrap

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / 'tests/installer-error-baseline.json'
# Action family -> actor, safe next observation/action, verification. No generic retry.
GUIDE = {
    'wizard': ('checkout owner', 'Check the first invalid field, saved answers and directory ownership privately. Never manufacture an ownership marker.', 'Review output from the same configure options with --no-install.'),
    'install': ('checkout owner', 'Before apply: check configuration, dependencies and context. After apply began: inspect the configured namespace and events; do not replay install.', 'Run ./doctor.sh and check enabled deployments and both PVCs.'),
    'init': ('cluster operator', 'Inspect Pod init container waiting/terminated reason and private logs; do not delete PVCs or expose environment values.', 'Confirm init completion, rollout and ./doctor.sh.'),
    'doctor': ('checkout owner', 'Confirm caller context and ability to read the failed observation before diagnosing drift; do not rotate secrets.', 'Repeat ./doctor.sh with the same context and namespace.'),
    'credentials': ('checkout owner', 'Inspect Secret metadata and resource versions privately; distinguish an inaccessible value from an observed mismatch. Do not repair by rotating keys.', 'Verify the intended pair and application probes with ./doctor.sh.'),
    'enroll': ('checkout owner and host administrator', 'Check checkout identity, single authoritative config and approved existing worker credential. Administrator inspects protected paths; never sudo checkout code.', 'Use checkout-owner setup and confirm status and list-backups name the intended namespace.'),
    'plan': ('checkout owner', 'Review the enrolled revision, replay restrictions and immutable pins. Inspect protected plan evidence with administrator before any rollout.', 'A new verified plan names the intended namespace and exact images; this is not an upgrade.'),
    'worker': ('host administrator', 'Inspect exact operation, unit and protected phase receipts. Do not relaunch, undo a rollout or resume writers on an unknown result.', 'Check ./maintenance.sh logs OPERATION_ID and live workload identities before deciding the next action.'),
    'recovery': ('recovery administrator', 'Read the exact operation journal and safety receipts privately; check live writers, namespace UID, both PVCs and Velero state. Never retry restore automatically.', 'Verify the named checkpoint, two volume results and workload state; eligibility alone is not restore acceptance.'),
    'release': ('checkout owner', 'Verify the exact public release and registry digest; stop on a lookup or identity failure without modifying config.', 'Repeat the read-only release/pin check; do not infer rollout or recovery compatibility.'),
    'render': ('checkout owner', 'Review the invalid template, field or requirements privately in the selected checkout; do not apply partial output.', 'Validate a new isolated render before any apply.'),
    'isolation': ('cluster operator', 'Inspect the intended disposable namespace and network isolation; unknown discovery is not evidence of absence.', 'Qualify isolation before any restore or installer execution.'),
}
FILES = {'configure.sh':'wizard', 'install.sh':'install', 'doctor.sh':'doctor', 'maintenance.sh':'worker',
         'provision-host.sh':'enroll', 'maintenance_setup.sh':'enroll', 'provision_host.py':'enroll',
         'host_maintenance.py':'worker', 'velero_recovery.py':'recovery', 'stable_images.py':'release',
         'release_check.py':'release', 'maintenance_preflight.py':'enroll', 'prepare_requirements.py':'render',
         'render_template.py':'render', 'isolated_manifest.py':'isolation', 'hermes.yaml.tpl':'init'}


def inventory():
    paths = subprocess.check_output(['git', 'ls-files', '-z', '--', ':(top,glob)*.sh', ':(top,glob)*.py',
                                     'scripts/*.py', 'scripts/*.sh', 'manifests/*.tpl'], cwd=ROOT).decode().split('\0')[:-1]
    rows = []
    files = {}
    for path in paths:
        src = (ROOT / path).read_text()
        base = FILES[Path(path).name]  # Explicitly classify new entry points before updating the contract.
        start = len(rows)
        def add(line, scope, kind, template):
            family = base
            if path in ('doctor.sh', 'maintenance.sh') and re.search('credential|password|token|api_key|browser_secret', scope):
                family = 'credentials'
            if path.endswith('host_maintenance.py') and scope in ('prepare', 'guard', 'render', 'protected_contract'):
                family = 'plan'
            if scope == 'review_pins':
                family = 'release'
            rows.append(dict(file=path, line=line, scope=scope, kind=kind, template=template, family=family,
                             evidence='static site; not individually executed'))

        def py(text, offset=0, scope='module'):
            def visit(node, scope):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    scope = node.name
                if isinstance(node, (ast.Raise, ast.Assert, ast.ExceptHandler, ast.Call)):
                    kind = 'exception boundary' if isinstance(node, ast.ExceptHandler) else 'explicit error'
                    if isinstance(node, ast.Call):
                        name = ast.unparse(node.func).split('.')[-1]
                        kind = ('guard or diagnostic' if name in ('require','error','exit','fail','print','warn')
                                else 'call; potential propagation')
                    segment = ast.get_source_segment(text, node) if not isinstance(node, ast.ExceptHandler) else ast.unparse(node.type) if node.type else 'all exceptions'
                    add(offset + node.lineno, scope, kind, segment or '')
                for child in ast.iter_child_nodes(node):
                    visit(child, scope)
            visit(ast.parse(text), scope)

        def shell(text, offset=0, scope='entry'):
            raw = text.encode()
            tree = json.loads(subprocess.run(['shfmt', '-ln=bash', '--to-json'], input=raw, stdout=subprocess.PIPE, check=True).stdout)
            def snippet(node):
                return raw[node['Pos']['Offset']:node['End']['Offset']].decode()
            def walk(node, scope):
                if isinstance(node, list):
                    for item in node: walk(item, scope)
                    return
                if not isinstance(node, dict): return
                tag = node.get('Type')
                if tag == 'FuncDecl': scope = node['Name']['Value']
                if tag == 'CallExpr' and node.get('Args'):
                    words = [snippet(arg) for arg in node['Args']]
                    name = words[0]
                    kind = 'shell command; potential propagation'
                    if name in ('fail','warn','exit','return','printf','echo','require_cmd'): kind = 'diagnostic or status'
                    add(offset + node['Pos']['Line'], scope, kind, snippet(node))
                    for ix, word in enumerate(words[:-1]):
                        if word not in ('-c', '-lc') or not ix: continue
                        arg = node['Args'][ix+1]
                        program = words[ix-1].strip('"').split('/')[-1]
                        if program not in ('sh','bash','python','python3','$PY'): continue
                        literal = words[ix+1]
                        if not literal.startswith("'"):
                            add(offset + arg['Pos']['Line'], scope, 'dynamic program boundary', program)
                            continue
                        decoded = shlex.split(literal)
                        if len(decoded) == 1:
                            (py if program in ('python','python3','$PY') else shell)(decoded[0], offset + arg['Pos']['Line']-1, scope)
                if 'Hdoc' in node:
                    label = snippet(node['Word']).strip("'\"")
                    doc = node['Hdoc']; body = snippet(doc).rsplit('\n', 1)[0] + '\n'
                    if label == 'PY': py(body, offset + doc['Pos']['Line']-1, scope)
                    elif label in ('SH','ADMIN') or label.endswith('_LAUNCHER'): shell(body, offset + doc['Pos']['Line']-1, scope)
                for key, child in node.items():
                    if key not in ('Pos','End','Comments'): walk(child, scope)
            walk(tree, scope)

        if path.endswith('.py'): py(src)
        elif path.endswith('.sh'): shell(src)
        else:
            lines = src.splitlines(True)
            for i, line in enumerate(lines):
                if line.strip() not in ('- |','- >-') or i == 0 or lines[i-1].strip() != 'args:': continue
                body = []
                indent = len(line) - len(line.lstrip())
                for child in lines[i+1:]:
                    if child.strip() and len(child) - len(child.lstrip()) <= indent: break
                    body.append(child)
                shell(textwrap.dedent(''.join(body)), i+1, 'container command')
        # Supplement AST calls: silent exits, emitted scripts, shell expansions and templates.
        for i, line in enumerate(src.splitlines(),1):
            if re.search(r'>&2|\$\{[^}]*:\?|\b(?:raise|exit [1-9]|return [1-9]|ERROR:|FAIL:)\b', line) and not line.lstrip().startswith('#'):
                add(i, 'source', 'diagnostic expression', line.strip())
        files[path] = dict(source_sha256=hashlib.sha256(src.encode()).hexdigest(),
                           sites=dict(sorted(Counter(row['kind'] for row in rows[start:]).items())))
    return files, rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    opts = parser.add_mutually_exclusive_group()
    opts.add_argument('--json', action='store_true', help='emit source expressions and family-specific actions')
    opts.add_argument('--check', action='store_true', help='compare counts and source fingerprints to reviewed baseline')
    args = parser.parse_args()
    files, rows = inventory()
    summary = json.dumps(files, indent=2, sort_keys=True) + '\n'
    if args.check:
        if BASELINE.read_text() != summary: raise SystemExit('Inventory changed; inspect --json and review before refreshing baseline.')
        # Regression sentinels span different languages, dynamic templates, forwarded errors,
        # embedded programs and ordinary shell command failures (not just ERROR: strings).
        for path, kind, fragment in (
            ('configure.sh','diagnostic or status','answers file not found'),
            ('doctor.sh','explicit error','environment syntax at line'),
            ('maintenance.sh','shell command; potential propagation','/usr/bin/sudo'),
            ('scripts/host_maintenance.py','guard or diagnostic','re-enroll this checkout'),
            ('scripts/velero_recovery.py','explicit error','last writer observation'),
            ('manifests/hermes.yaml.tpl','diagnostic or status','managed Node source'),
        ):
            if not any(r['file']==path and r['kind']==kind and fragment in r['template'] for r in rows):
                raise SystemExit(f'Inventory missed {path}: {kind}')
        print(f'{len(files)} source files; {len(rows)} static observations (not distinct errors or executed paths)')
    elif args.json:
        families = {key: dict(actor=v[0], next_step=v[1], verification=v[2]) for key, v in GUIDE.items()}
        print(json.dumps({'families': families, 'observations': rows}, indent=2))
    else: print(summary, end='')


if __name__ == '__main__': main()
