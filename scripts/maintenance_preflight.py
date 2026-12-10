"""Checkout-owner input validation; never open a worker credential or call Kubernetes."""
from pathlib import Path
import re
import sys

import provision_host as provision


def review_pins(values, recovery=False):
    # Resolve only known public publisher repositories, never arbitrary config URLs.
    import json
    import stable_images as images
    pins = {}
    for key, (repo, image, _) in images.COMPONENTS.items():
        selected = values.get(key, '')
        if image.startswith('docker.io/') and selected.startswith(image.removeprefix('docker.io/') + ':'):
            selected = 'docker.io/' + selected
        match = re.fullmatch(re.escape(image) + r':(v?\d+\.\d+\.\d+)(@sha256:[0-9a-f]{64})?', selected)
        if not match:
            raise ValueError(f'{key}: expected a supported publisher image with an exact version tag.')
        version = match[1].removeprefix('v')
        try:
            if not recovery:
                release = json.loads(images.fetch(f'https://api.github.com/repos/{repo}/releases/tags/v{version}')[0])
                if images.stable(release) != version:
                    raise ValueError()
            pin = images.digest(selected.split('@')[0])
        except (OSError, ValueError, KeyError) as exc:
            requirement = 'registry digest' if recovery else 'stable publisher release and registry digest'
            raise ValueError(f'{key}: cannot verify this exact {requirement}; stop without changing configuration.') from exc
        if match[2] and selected != pin:
            raise ValueError(f'{key}: configured digest differs from the registry; investigate without replacing it.')
        pins[key] = pin
    return pins


def main(root, mode, explicit):
    candidates = (root / 'hermes.env', root / 'current_config/hermes.env')
    if not any(path.exists() or path.is_symlink() for path in candidates):
        raise ValueError('No checkout configuration found. As the checkout owner, run:\n  ./configure.sh --no-install')
    try:
        _, _, values = provision.source_config(root)
        if mode == 'workload':
            namespace = values.get('HERMES_NAMESPACE', '')
            if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', namespace):
                raise provision.Error('Explicit configured namespace required')
            print(namespace)
            return
        if mode not in ('pins', 'restore-pins'):
            provision.settings(values)
    except provision.Error as exc:
        raise ValueError(f'Review the checkout configuration as its owner: {exc}') from None
    except (OSError, UnicodeError, ValueError):
        raise ValueError('As the checkout owner, check configuration syntax and read permissions.') from None
    if mode in ('pins', 'restore-pins'):
        if mode == 'restore-pins':
            print('Recovery candidates only. Compare to the backup workload image digests before approving. These are not verified upgrade targets.', file=sys.stderr)
        for key, value in review_pins(values, recovery=mode == 'restore-pins').items():
            print(f'{key}={value}')
        return
    path = values.get('KUBECONFIG', '')
    if path and not Path(path).is_absolute():
        raise ValueError('Correct KUBECONFIG in the checkout configuration: use one approved absolute path.')
    if explicit and path and explicit != path:
        raise ValueError('Worker path conflicts with checkout configuration. To use the configured path, omit --kubeconfig:\n  ./maintenance.sh setup')
    if not explicit and not path:
        raise ValueError('Choose a protected kubeconfig for the host worker. Ask the administrator for the approved absolute path to an existing root-owned credential for this cluster. As checkout owner substitute that path for PROTECTED_PATH:\n  ./maintenance.sh setup --kubeconfig PROTECTED_PATH')
    if mode == 'hint':
        print('Confirm the configured worker path is administrator-approved. As checkout owner run:\n  ./maintenance.sh setup', file=sys.stderr)
    else:
        print(values['HERMES_NAMESPACE'])


if __name__ == '__main__':
    try:
        main(Path(sys.argv[1]), sys.argv[2], sys.argv[3])
    except ValueError as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
