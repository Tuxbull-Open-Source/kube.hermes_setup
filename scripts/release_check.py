#!/usr/bin/env python3
"""Compare this checkout with the latest published installer release, read-only."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
REPO = 'Tuxbull-Open-Source/kube.hermes_setup'
UPSTREAM = f'https://github.com/{REPO}.git'


def git(*args):
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GIT_OPTIONAL_LOCKS='0')
    for key in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES'):
        env.pop(key, None)
    result = subprocess.run(['git', '--no-replace-objects', *args], cwd=ROOT, env=env,
                            text=True, capture_output=True, timeout=20)
    if args[0] == 'merge-base':
        return {0: True, 1: False}.get(result.returncode)
    if result.returncode:
        raise ValueError(f'Git {args[0]} failed')
    return result.stdout.strip()


def latest_release():
    request = Request(f'https://api.github.com/repos/{REPO}/releases/latest',
                      headers={'Accept': 'application/vnd.github+json', 'User-Agent': 'kube-hermes-release-check'})
    with urlopen(request, timeout=15) as response:
        release = json.load(response)
    if not isinstance(release, dict):
        raise ValueError('Unexpected GitHub release response')
    tag = release.get('tag_name', '')
    if not isinstance(tag, str) or not re.fullmatch(r'v[0-9]+\.[0-9]+\.[0-9]+', tag) or release.get('draft') or release.get('prerelease'):
        raise ValueError('GitHub did not return a supported stable release tag')
    ref = 'refs/tags/' + tag
    refs = dict(line.split('\t', 1)[::-1] for line in git('ls-remote', UPSTREAM, ref, ref + '^{}').splitlines())
    commit = refs.get(ref + '^{}', refs.get(ref, ''))
    if not re.fullmatch(r'[a-f0-9]{40}', commit):
        raise ValueError('Published release tag could not be resolved')
    return tag, commit


def report(tag, commit):
    head = git('rev-parse', 'HEAD')
    branch = git('rev-parse', '--abbrev-ref', 'HEAD')
    lines = [f'Latest published installer release: {tag} ({commit})', f'Checkout: {branch} ({head})']
    if head == commit:
        return lines + ['This checkout matches the latest published release.']
    behind = git('merge-base', '--is-ancestor', head, commit)
    if behind is not True:
        ahead = git('merge-base', '--is-ancestor', commit, head)
        if ahead is True:
            return lines + ['This checkout already contains that release and has newer commits. Do not downgrade.']
        if behind is False and ahead is False:
            return lines + ['No fast-forward relationship was verified; histories may diverge or the checkout may be shallow. Do not force alignment.']
        lines.append('Release ancestry is not available locally. Use only a fast-forward update.')
    else:
        lines.append('This checkout is behind the latest published release.')
    if branch == 'HEAD':
        return lines + [f'Detached HEAD: switch to the intended local branch first, then rerun ./maintenance.sh check-release.',
                        f'The exact release ref is refs/tags/{tag}.']
    return lines + ['Run git status --short --branch first and preserve any local changes. Then, from this checkout:',
                    f'  git fetch --no-tags {UPSTREAM} refs/tags/{tag} &&',
                    '    git merge --ff-only FETCH_HEAD',
                    'If that fails, stop and inspect the histories. This updates Git only, not workloads.',
                    'If you use host maintenance, run the updated revision’s enrollment workflow after updating.']


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    try:
        print('\n'.join(report(*latest_release())))
    except (OSError, ValueError, TypeError, subprocess.SubprocessError) as err:
        # Never echo HTTP response bodies or credential-helper diagnostics.
        print(f'Unable to check the published installer release ({type(err).__name__}). No changes made. As checkout owner, verify GitHub release and Git access, then rerun ./maintenance.sh check-release; do not force alignment.', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
