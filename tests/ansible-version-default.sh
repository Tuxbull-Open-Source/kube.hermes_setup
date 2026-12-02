#!/usr/bin/env bash
# Local defaults only: no package installation or cluster access.
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
for pin in default 14.1.0 15.1.0; do
  (
    export HERMES_INSTALL_LIB_ONLY=true
    source ./install.sh
    unset HERMES_ANSIBLE_VERSION HERMES_ADDON_PYTHON_VERSION
    if [[ "$pin" != default ]]; then export HERMES_ANSIBLE_VERSION="$pin"; fi
    prepare_defaults
    expected="$pin"
    [[ "$pin" != default ]] || expected=15.1.0
    [[ "$HERMES_ANSIBLE_VERSION" == "$expected" ]]
    [[ "$HERMES_ADDON_PYTHON_VERSION" == 3.13 ]]
  )
done
for profile in universal-system-administrator universal-system-architect; do
  grep -Fxq 'ansible==15.1.0' "examples/bootstrap-profiles/$profile/requirements.txt"
done
grep -Fxq 'HERMES_ANSIBLE_VERSION=15.1.0' examples/hermes.env.example
printf 'Ansible 15.1.0 defaults, explicit pins and Python 3.13 passed\n'
