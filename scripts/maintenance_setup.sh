#!/usr/bin/env bash
# Operator-side setup. Initial root trust is a separate, explicit handoff.
set -euo pipefail
ROOT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd -P)"
PROVISIONER=/usr/local/libexec/hermes-provision-host-v3.py

if [[ ${1:-} == --help || ${1:-} == -h ]]; then
  printf '%s\n' \
    'Usage: ./maintenance.sh setup --kubeconfig PROTECTED_PATH' \
    'PROTECTED_PATH: an existing absolute, root-owned, root-readable kubeconfig for the host worker.' \
    'K3s lab example: /etc/rancher/k3s/k3s.yaml (cluster-admin; use only with administrator approval).' \
    'Omit --kubeconfig only if KUBECONFIG is already set in the checkout configuration.' \
    'Your interactive kubeconfig is not used automatically. Setup does not copy or create a credential.' \
    'Enroll or refresh this checkout, then verify status and list-backups.' \
    'If host preparation is missing, print one command for an administrator to review and run.' \
    'No backup, restore, workload restart, or sudo policy change.'
  exit 0
fi
fail() { printf 'ERROR: %s\n' "$*" >&2; exit 2; }
[[ $EUID -ne 0 ]] || fail 'Run setup as the checkout owner, not root.'
[[ -z ${ENV_FILE:-} ]] || fail 'Setup uses the checkout configuration; ENV_FILE override is not supported.'
credential=()
if (($#)); then
  [[ $# -eq 2 && $1 == --kubeconfig && $2 == /* ]] || fail 'Supply --kubeconfig with an absolute protected kubeconfig path; see ./maintenance.sh setup --help.'
  credential=(--kubeconfig "$2")
fi
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
[[ "$(git --no-replace-objects -C "$ROOT_DIR" rev-parse --show-toplevel)" == "$ROOT_DIR" ]] || fail 'Setup must run from the installer checkout.'
rev=$(git --no-replace-objects -C "$ROOT_DIR" rev-parse HEAD)
[[ $rev =~ ^[a-f0-9]{40}$ ]] || fail 'Expected an exact upstream Git commit.'
[[ -z $(git --no-replace-objects -C "$ROOT_DIR" -c core.fsmonitor=false status --porcelain --untracked-files=no) ]] || fail 'Tracked checkout changes must be reviewed and committed first.'
namespace=$(python3 - "$ROOT_DIR" "${credential[1]:-}" <<'PY'
import re, shlex, sys
from pathlib import Path
root = Path(sys.argv[1])
paths = [p for p in (root / 'hermes.env', root / 'current_config/hermes.env') if p.exists() or p.is_symlink()]
if not paths:
    sys.exit('No checkout configuration found. Run ./configure.sh --no-install as the checkout owner, then retry setup.')
try:
    if len(paths) != 1 or paths[0].resolve() != paths[0] or not paths[0].is_file():
        raise ValueError()
    fields = [shlex.split(line, comments=True) for line in paths[0].read_text().splitlines()]
    names = [words[0].partition('=')[2] for words in fields
             if len(words) == 1 and words[0].startswith('HERMES_NAMESPACE=')]
    if len(names) != 1 or not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', names[0]):
        raise ValueError()
except PermissionError:
    sys.exit('Checkout configuration is not readable. Ask the checkout owner to verify file and directory permissions. Do not run setup as root.')
except (OSError, ValueError):
    sys.exit('Require exactly one regular checkout configuration with an explicit namespace; run configure.sh or review the saved config.')
stores = [words[0].partition('=')[2] for words in fields
          if len(words) == 1 and words[0].startswith('HERMES_VELERO_STORAGE_LOCATION=')]
if len(stores) != 1 or not re.fullmatch(r'[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?', stores[0]):
    sys.exit('Set HERMES_VELERO_STORAGE_LOCATION to an existing writable Velero location in the checkout configuration first.')
paths = [words[0].partition('=')[2] for words in fields
         if len(words) == 1 and words[0].startswith('KUBECONFIG=')]
if len(paths) > 1 or (paths and paths[0] and not paths[0].startswith('/')):
    sys.exit('Review KUBECONFIG in the checkout configuration: use one approved absolute path.')
if sys.argv[2] and paths and paths[0] and paths[0] != sys.argv[2]:
    sys.exit('Worker path conflicts with checkout configuration. To use the configured path, omit --kubeconfig:\n  ./maintenance.sh setup')
if not sys.argv[2]:
    if len(paths) != 1 or not paths[0].startswith('/'):
        print('ERROR: Choose a protected kubeconfig for the host worker before setup.\n'
              'Ask your administrator for its absolute path. On a K3s lab, only if they approve '
              'the native cluster-admin credential, run:\n'
              '  ./maintenance.sh setup --kubeconfig /etc/rancher/k3s/k3s.yaml\n'
              'Setup does not use your interactive kubeconfig automatically.', file=sys.stderr)
        sys.exit(2)
print(names[0])
PY
)
printf 'Target namespace: %s\nCheckout revision: %s\n' "$namespace" "$rev"

admin_handoff() {
  # Print, never execute, this administrator command. It fetches its own source
  # into root-only staging and never reads executable code from the checkout.
  # The hash binds the archive to the explicit reviewed commit; it is not a signature.
  local admin
  admin=$(cat <<'ADMIN'
set -euo pipefail
umask 077
rev=$1
[[ $rev =~ ^[a-f0-9]{40}$ ]] || exit 2
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_OBJECT_DIRECTORY GIT_ALTERNATE_OBJECT_DIRECTORIES
cd /
p=/usr/local/libexec/hermes-provision-host-v3.py
check_dir() {
  local d=$1
  [[ -d $d && ! -L $d && $(stat -c %u -- "$d") == 0 ]] || exit 2
  (( (8#$(stat -c %a -- "$d") & 8#022) == 0 )) || exit 2
}
for d in / /usr /usr/local /root /srv; do
  check_dir "$d"
done
[[ -e /usr/local/libexec || -L /usr/local/libexec ]] || mkdir -m 0755 /usr/local/libexec
[[ -e /srv/backup || -L /srv/backup ]] || mkdir -m 0700 /srv/backup
check_dir /usr/local/libexec
check_dir /srv/backup
for f in / /srv/backup; do
  df -P "$f" | awk 'NR==2 { gsub(/%/, "", $5); ok=($5<90) } END { exit !ok }'
done
stage=$(mktemp -d /root/hermes-maintenance-setup.XXXXXXXX)
trap 'rm -rf -- "$stage"' EXIT
g=/usr/bin/git
"$g" -c core.hooksPath=/dev/null clone --no-checkout --single-branch --branch main https://github.com/Tuxbull-Open-Source/kube.hermes_setup.git "$stage/repo"
"$g" --no-replace-objects -C "$stage/repo" merge-base --is-ancestor "$rev" refs/remotes/origin/main
"$g" --no-replace-objects -C "$stage/repo" show "$rev:scripts/provision_host.py" > "$stage/provision_host.py"
"$g" --no-replace-objects -C "$stage/repo" archive --format=tar --output="$stage/source.tar" "$rev"
if [[ -L $p ]]; then printf '%s\n' 'Refusing a symlink provisioner.' >&2; exit 2; fi
if [[ -e $p ]]; then
  [[ -f $p && -x $p && $(stat -c %u:%a -- "$p") == 0:755 ]] && cmp -s -- "$p" "$stage/provision_host.py" || {
    printf '%s\n' 'Installed v3 provisioner differs; administrator review required. Nothing overwritten.' >&2; exit 2;
  }
else
  if [[ ! -e /CHANGES.md && ! -L /CHANGES.md ]]; then
    (set -o noclobber; printf '%s\n' 'DATE;TIME;WHO;WHY;DOWN_TIME;ERROR_DESC;SOLUTION_DESC' > /CHANGES.md)
  fi
  [[ -f /CHANGES.md && ! -L /CHANGES.md && $(stat -c %u:%a /CHANGES.md) == 0:600 ]] || exit 2
  tmp=$(mktemp /usr/local/libexec/.hermes-provision-host-v3.XXXXXXXX)
  trap 'rm -f -- "$tmp"; rm -rf -- "$stage"' EXIT
  install -o root -g root -m 0755 "$stage/provision_host.py" "$tmp"
  ln -T -- "$tmp" "$p"
  printf '%s;maintenance administrator;Approved v3 host setup;00:00;missing provisioner;Installed reviewed revision %s\n' "$(date -u '+%Y%m%d;%H%M')" "$rev" >> /CHANGES.md
fi
digest=$(sha256sum "$stage/source.tar"); digest=${digest%% *}
"$p" --stage-archive "$stage/source.tar" --archive-sha256 "$digest" --revision "$rev"
ADMIN
)
  printf '%s\n' "${1:-Host preparation is missing for this revision. Nothing was enrolled.}" \
    'Ask the host administrator to review this upstream commit and the command, then run it on this host:' >&2
  printf 'sudo -- /bin/bash -c %q _ %q\n' "$admin" "$rev" >&2
  printf 'After it succeeds, run as the checkout owner:\n  ./maintenance.sh setup' >&2
  if ((${#credential[@]})); then printf ' %q' "${credential[@]}" >&2; fi
  printf '\n' >&2
  exit 2
}

cd "$ROOT_DIR"
[[ -x "$PROVISIONER" && ! -L "$PROVISIONER" ]] || admin_handoff
# A fresh host can create the source store with mode 0700. Do not infer the
# absence of a staged revision from an unprivileged filesystem probe.
if enrollment=$(./provision-host.sh --revision "$rev" "${credential[@]}" 2>&1); then
  printf '%s\n' "$enrollment"
else
  printf '%s\n' "$enrollment" >&2
  if [[ $enrollment == *'FileNotFoundError; enrollment failed (details suppressed)'* ]]; then
    printf '%s\n' 'If the commit is already staged, ask the administrator to check the other protected enrollment paths.' >&2
    admin_handoff 'A required enrollment file was not found. Only stage this revision if it has not already been staged.'
  fi
  case "$enrollment" in
    *'Host command failed; no raw output disclosed'*)
      printf '%s\n' 'The provisioner could not complete its host checks. Ask the administrator to verify host tools, worker credential access to kube-system and the target namespace, and both PVCs. The protected helper did not identify this as an RBAC denial.' >&2 ;;
    *'not allowed to execute'*|*'not in the sudoers'*|*'sudo:'*)
      printf '%s\n' 'Check sudo -l as the checkout owner. Ask the host administrator to verify access to the enrollment command; do not run the checkout as root.' >&2 ;;
  esac
  exit 1
fi
./maintenance.sh status
./maintenance.sh list-backups
printf 'Maintenance setup verified for namespace %s. No backup or rollout started.\n' "$namespace"
