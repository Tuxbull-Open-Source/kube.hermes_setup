#!/usr/bin/env bash
# Purpose: Diagnose the health and integration state of an installed Hermes deployment.
# Scope: Check namespace/resources, workloads, services, secrets, addon runtimes, WebUI,
#        Browserless/CDP, and other operational prerequisites without changing resources.
# Requirements: Bash, kubectl, Python 3, curl, and the configured cluster context.
# Usage: ENV_FILE=./hermes.env ./doctor.sh
# Exit status: 0 means diagnostics passed; non-zero identifies an unavailable or failed check.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEFAULT_ENV_FILE="$ROOT_DIR/hermes.env"
if [[ ! -f "$DEFAULT_ENV_FILE" && -f "$ROOT_DIR/current_config/hermes.env" ]]; then
  DEFAULT_ENV_FILE="$ROOT_DIR/current_config/hermes.env"
fi
ENV_FILE="${ENV_FILE:-$DEFAULT_ENV_FILE}"
readonly DOCTOR_LIB_ONLY_FROM_PROCESS="${HERMES_DOCTOR_LIB_ONLY:-false}"
parse_env_file() {
  local key encoded value parsed
  if ! parsed=$(python3 - "$ENV_FILE" <<'PY'
import base64, shlex, sys
path = sys.argv[1]
try:
    with open(path, encoding="utf-8") as stream:
        for number, line in enumerate(stream, 1):
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            try:
                fields = shlex.split(stripped, comments=True, posix=True)
            except ValueError as exc:
                raise SystemExit(f"invalid environment syntax at line {number}: {exc}")
            if len(fields) != 1 or "=" not in fields[0]:
                raise SystemExit(f"invalid environment assignment at line {number}")
            key, value = fields[0].split("=", 1)
            if not key or not (key[0].isalpha() or key[0] == "_") or not all(c.isalnum() or c == "_" for c in key):
                raise SystemExit(f"invalid environment variable name at line {number}")
            if key in {"BASH_ENV", "ENV", "CDPATH", "PATH", "SHELLOPTS", "BASHOPTS", "GLOBIGNORE", "PYTHONPATH", "PYTHONINSPECT"} or key.startswith("LD_"):
                raise SystemExit(f"unsafe environment variable at line {number}")
            print(f"{key}\t{base64.b64encode(value.encode()).decode()}")
except OSError as exc:
    raise SystemExit(f"unable to read environment file: {exc}")
PY
  ); then
    printf 'As checkout owner, correct the reported line in %s privately before retrying. No Kubernetes command was run.\n' "$ENV_FILE" >&2
    return 1
  fi
  while IFS=$'\t' read -r key encoded; do
    [[ -n "$key" ]] || continue
    # Diagnostic kubectl must keep the caller's native config selection.
    # HOME also determines kubectl's default when KUBECONFIG is unset/empty.
    [[ "$key" == KUBECONFIG || "$key" == HOME ]] && continue
    value="$(printf '%s' "$encoded" | base64 -d)" || { printf 'ERROR: unable to decode environment setting %s\n' "$key" >&2; exit 1; }
    printf -v "$key" '%s' "$value"
    export "$key"
  done <<< "$parsed"
}
[[ -f "$ENV_FILE" ]] && { command -v python3 >/dev/null 2>&1 || { printf 'ERROR: Missing required command: python3\n' >&2; exit 1; }; command -v base64 >/dev/null 2>&1 || { printf 'ERROR: Missing required command: base64\n' >&2; exit 1; }; parse_env_file; }
HERMES_BOOTSTRAP_PROFILE="${HERMES_BOOTSTRAP_PROFILE-personal-assistant}"
if [[ -n "$HERMES_BOOTSTRAP_PROFILE" ]]; then
  profile_dir="$ROOT_DIR/examples/bootstrap-profiles/$HERMES_BOOTSTRAP_PROFILE"
  profile_defaults="$profile_dir/defaults.conf"
  if [[ -f "$profile_defaults" ]]; then
    # shellcheck disable=SC1090
    source "$profile_defaults"
    HERMES_ANSIBLE_SETUP="${HERMES_ANSIBLE_SETUP-${HERMES_PROFILE_DEFAULT_ANSIBLE_SETUP:-false}}"
    HERMES_SSH_SETUP="${HERMES_SSH_SETUP-${HERMES_PROFILE_DEFAULT_SSH_SETUP:-true}}"
    if [[ -z "${HERMES_ADDON_REQUIREMENTS+x}" && -n "${HERMES_PROFILE_DEFAULT_ADDON_REQUIREMENTS:-}" ]]; then
      HERMES_ADDON_REQUIREMENTS="$profile_dir/$HERMES_PROFILE_DEFAULT_ADDON_REQUIREMENTS"
    fi
  fi
fi
if [[ -z "${HERMES_ANSIBLE_CONFIG+x}" ]]; then
  if [[ "${HERMES_ANSIBLE_SETUP:-false}" =~ ^(1|true|TRUE|yes|YES|on|ON)$ ]]; then
    HERMES_ANSIBLE_CONFIG=/workspace/ansible/ansible.cfg
  else
    HERMES_ANSIBLE_CONFIG=
  fi
fi
HERMES_NAMESPACE="${HERMES_NAMESPACE:-hermes}"
HERMES_RUNTIME_UID="${HERMES_RUNTIME_UID:-10000}"
HERMES_RUNTIME_GID="${HERMES_RUNTIME_GID:-10000}"
HERMES_DASHBOARD_ENABLED="${HERMES_DASHBOARD_ENABLED:-true}"
HERMES_WEBUI_ENABLED="${HERMES_WEBUI_ENABLED:-true}"
HERMES_BROWSER_ENABLED="${HERMES_BROWSER_ENABLED:-true}"
HERMES_AUTH_MODE="${HERMES_AUTH_MODE:-local-password}"
HERMES_OIDC_ISSUER="${HERMES_OIDC_ISSUER:-}"
HERMES_DASHBOARD_OIDC_ISSUER="${HERMES_DASHBOARD_OIDC_ISSUER:-${HERMES_OIDC_ISSUER}}"
HERMES_WEBUI_OIDC_ISSUER="${HERMES_WEBUI_OIDC_ISSUER:-${HERMES_OIDC_ISSUER}}"
HERMES_DASHBOARD_OIDC_CLIENT_ID="${HERMES_DASHBOARD_OIDC_CLIENT_ID:-}"
HERMES_DASHBOARD_OIDC_SCOPES="${HERMES_DASHBOARD_OIDC_SCOPES:-openid profile email groups}"
HERMES_WEBUI_OIDC_CLIENT_ID="${HERMES_WEBUI_OIDC_CLIENT_ID:-}"
HERMES_WEBUI_OIDC_SCOPES="${HERMES_WEBUI_OIDC_SCOPES:-openid profile email groups}"
HERMES_DASHBOARD_PUBLIC_URL="${HERMES_DASHBOARD_PUBLIC_URL:-}"
HERMES_WEBUI_OIDC_REDIRECT_URI="${HERMES_WEBUI_OIDC_REDIRECT_URI:-}"
HERMES_WEBUI_OIDC_ALLOW_CLAIM="${HERMES_WEBUI_OIDC_ALLOW_CLAIM:-}"
HERMES_WEBUI_OIDC_ALLOW_VALUES="${HERMES_WEBUI_OIDC_ALLOW_VALUES:-}"
HERMES_AUTH_SESSION_MAX_TTL_SECONDS="${HERMES_AUTH_SESSION_MAX_TTL_SECONDS:-43200}"
HERMES_AUTH_SESSION_IDLE_TTL_SECONDS="${HERMES_AUTH_SESSION_IDLE_TTL_SECONDS:-7200}"
WEBUI_HOST="${WEBUI_HOST:-}"
DASHBOARD_HOST="${DASHBOARD_HOST:-}"

ok() { printf '\033[1;32mOK\033[0m %s\n' "$*"; }
warn() { printf '\033[1;33mWARN\033[0m %s\n' "$*"; }
fail_count=0
fail() { printf '\033[1;31mFAIL\033[0m %s\n' "$*"; fail_count=$((fail_count+1)); }

check_cmd() { command -v "$1" >/dev/null 2>&1 && ok "command $1" || fail "missing command $1"; }

is_truthy() { [[ "${1:-}" =~ ^(1|true|TRUE|yes|YES|on|ON)$ ]]; }
enabled_apps() {
  printf '%s\n' hermes-agent
  is_truthy "$HERMES_DASHBOARD_ENABLED" && printf '%s\n' hermes-dashboard
  is_truthy "$HERMES_WEBUI_ENABLED" && printf '%s\n' hermes-webui
}
enabled_deployments() {
  enabled_apps
  is_truthy "$HERMES_BROWSER_ENABLED" && printf '%s\n' hermes-browser
}

k8s_preflight_error() {
  # Classify a bounded excerpt; never echo kubectl/credential-plugin stderr.
  local detail="${1:0:8192}" reason source
  case "${detail,,}" in
    *'permission denied'*) reason='kubeconfig or referenced credential file is unreadable (permission denied)' ;;
    *forbidden*) reason='Kubernetes access forbidden (insufficient permissions)' ;;
    *unauthorized*|*'provide credentials'*|*'must be logged in'*|*'exec:'*) reason='Kubernetes credentials missing, rejected, or unavailable' ;;
    *'no such file'*|*'current-context'*|*'context was not found'*) reason='kubeconfig missing or current context invalid' ;;
    *) reason='Kubernetes preflight failed (unreachable API, invalid configuration, TLS, or credentials)' ;;
  esac
  if [[ -n "${KUBECONFIG:-}" ]]; then
    printf -v source 'caller KUBECONFIG=%q' "$KUBECONFIG"
  else
    printf -v source 'kubectl default=%q' "$HOME/.kube/config"
  fi
  fail "$reason; $source; stopping before dependent checks"
}

check_k8s() {
  local result
  if ! result="$(timeout 20s kubectl config current-context 2>&1)"; then
    k8s_preflight_error "$result"
    return 1
  fi
  # Let kubectl resolve and merge configs. Missing list entries are valid native
  # semantics, so do not impose single-file existence/readability checks here.
  if ! result="$(timeout 20s kubectl --request-timeout=10s get ns "$HERMES_NAMESPACE" --ignore-not-found -o name 2>&1)"; then
    k8s_preflight_error "$result"
    return 1
  fi
  if [[ ! $'\n'"$result"$'\n' == *$'\n'"namespace/$HERMES_NAMESPACE"$'\n'* ]]; then
    fail "namespace $HERMES_NAMESPACE missing in the selected cluster; stopping before dependent checks"
    return 1
  fi
  ok "kubectl can reach cluster; namespace $HERMES_NAMESPACE exists"
}

check_rollouts() {
  local d
  while IFS= read -r d; do
    if kubectl -n "$HERMES_NAMESPACE" rollout status "deploy/$d" --timeout=5s >/dev/null 2>&1; then
      ok "deployment $d ready"
    else
      fail "deployment $d not ready"
    fi
  done < <(enabled_deployments)
}

check_deployment_env() {
  local deployment="$1" name="$2" expected="$3" actual
  actual="$(kubectl -n "$HERMES_NAMESPACE" get deployment "$deployment" -o json 2>/dev/null | ENV_NAME="$name" python3 -c '
import json, os, sys
try:
    document = json.load(sys.stdin)
except Exception:
    raise SystemExit(1)
name = os.environ["ENV_NAME"]
for item in document["spec"]["template"]["spec"]["containers"][0].get("env", []):
    if item.get("name") == name:
        print(item.get("value", ""), end="")
        break
' 2>/dev/null)" || { fail "unable to observe $deployment $name; verify read access before diagnosing configuration drift"; return; }
  if [[ "$actual" == "$expected" ]]; then
    ok "$deployment $name matches configured auth mode"
  else
    fail "$deployment $name missing or drifted"
  fi
}

check_deployment_env_absent() {
  local deployment="$1" name="$2" present
  present="$(kubectl -n "$HERMES_NAMESPACE" get deployment "$deployment" -o json 2>/dev/null | ENV_NAME="$name" python3 -c '
import json, os, sys
try:
    document = json.load(sys.stdin)
except Exception:
    raise SystemExit(1)
name = os.environ["ENV_NAME"]
print("yes" if any(item.get("name") == name for item in document["spec"]["template"]["spec"]["containers"][0].get("env", [])) else "no")
' 2>/dev/null)" || { fail "unable to observe $deployment $name; verify read access before diagnosing configuration drift"; return; }
  [[ "$present" == no ]] && ok "$deployment omits $name" || fail "$deployment unexpectedly contains $name"
}

check_resource_absent() {
  local kind="$1" name="$2" description="$3" output
  if ! output="$(kubectl -n "$HERMES_NAMESPACE" get "$kind" "$name" --ignore-not-found -o name 2>/dev/null)"; then
    fail "unable to verify $description absence"
  elif [[ -n "$output" ]]; then
    fail "$description still exists"
  else
    ok "$description absent"
  fi
}

check_expected_auth_value() {
  local name="$1" value="$2"
  [[ -n "$value" ]] || fail "configured $name is empty; cannot verify external-OIDC drift"
}

check_auth_mode() {
  ok "configured authentication mode: $HERMES_AUTH_MODE"
  case "$HERMES_AUTH_MODE" in
    local-password)
      if is_truthy "$HERMES_DASHBOARD_ENABLED" || is_truthy "$HERMES_WEBUI_ENABLED"; then
        kubectl -n "$HERMES_NAMESPACE" get secret hermes-dashboard-auth >/dev/null 2>&1 \
          && ok "local application password Secret exists" \
          || fail "local application password Secret missing"
      fi
      if is_truthy "$HERMES_DASHBOARD_ENABLED"; then
        check_deployment_env_absent hermes-dashboard HERMES_DASHBOARD_OIDC_ISSUER
        kubectl -n "$HERMES_NAMESPACE" get ingress hermes-dashboard-login >/dev/null 2>&1 \
          && ok "Dashboard password-login Ingress exists" \
          || fail "Dashboard password-login Ingress missing"
      fi
      ;;
    external-oidc)
      check_resource_absent secret hermes-dashboard-auth "external-oidc local application password Secret"
      check_resource_absent ingress hermes-dashboard-login "external-oidc Dashboard password-login Ingress"
      check_resource_absent middleware hermes-dashboard-login-rewrite "external-oidc Dashboard password-login Middleware"
      if is_truthy "$HERMES_DASHBOARD_ENABLED"; then
        check_expected_auth_value HERMES_DASHBOARD_OIDC_ISSUER "$HERMES_DASHBOARD_OIDC_ISSUER"
        check_expected_auth_value HERMES_DASHBOARD_OIDC_CLIENT_ID "$HERMES_DASHBOARD_OIDC_CLIENT_ID"
        check_expected_auth_value HERMES_DASHBOARD_OIDC_SCOPES "$HERMES_DASHBOARD_OIDC_SCOPES"
        check_expected_auth_value HERMES_DASHBOARD_PUBLIC_URL "$HERMES_DASHBOARD_PUBLIC_URL"
        check_deployment_env_absent hermes-dashboard HERMES_DASHBOARD_BASIC_AUTH_USERNAME
        check_deployment_env_absent hermes-dashboard HERMES_DASHBOARD_BASIC_AUTH_PASSWORD
        check_deployment_env hermes-dashboard HERMES_DASHBOARD_OIDC_ISSUER "$HERMES_DASHBOARD_OIDC_ISSUER"
        check_deployment_env hermes-dashboard HERMES_DASHBOARD_OIDC_CLIENT_ID "$HERMES_DASHBOARD_OIDC_CLIENT_ID"
        check_deployment_env hermes-dashboard HERMES_DASHBOARD_OIDC_SCOPES "$HERMES_DASHBOARD_OIDC_SCOPES"
        check_deployment_env hermes-dashboard HERMES_DASHBOARD_PUBLIC_URL "$HERMES_DASHBOARD_PUBLIC_URL"
      fi
      if is_truthy "$HERMES_WEBUI_ENABLED"; then
        check_expected_auth_value HERMES_WEBUI_OIDC_ISSUER "$HERMES_WEBUI_OIDC_ISSUER"
        check_expected_auth_value HERMES_WEBUI_OIDC_CLIENT_ID "$HERMES_WEBUI_OIDC_CLIENT_ID"
        check_expected_auth_value HERMES_WEBUI_OIDC_SCOPES "$HERMES_WEBUI_OIDC_SCOPES"
        check_expected_auth_value HERMES_WEBUI_OIDC_REDIRECT_URI "$HERMES_WEBUI_OIDC_REDIRECT_URI"
        check_expected_auth_value HERMES_WEBUI_OIDC_ALLOW_CLAIM "$HERMES_WEBUI_OIDC_ALLOW_CLAIM"
        check_expected_auth_value HERMES_WEBUI_OIDC_ALLOW_VALUES "$HERMES_WEBUI_OIDC_ALLOW_VALUES"
        check_deployment_env_absent hermes-webui HERMES_WEBUI_PASSWORD
        check_deployment_env hermes-webui HERMES_WEBUI_OIDC_ISSUER "$HERMES_WEBUI_OIDC_ISSUER"
        check_deployment_env hermes-webui HERMES_WEBUI_OIDC_CLIENT_ID "$HERMES_WEBUI_OIDC_CLIENT_ID"
        check_deployment_env hermes-webui HERMES_WEBUI_OIDC_SCOPES "$HERMES_WEBUI_OIDC_SCOPES"
        check_deployment_env hermes-webui HERMES_WEBUI_OIDC_REDIRECT_URI "$HERMES_WEBUI_OIDC_REDIRECT_URI"
        check_deployment_env hermes-webui HERMES_WEBUI_OIDC_ALLOW_CLAIM "$HERMES_WEBUI_OIDC_ALLOW_CLAIM"
        check_deployment_env hermes-webui HERMES_WEBUI_OIDC_ALLOW_VALUES "$HERMES_WEBUI_OIDC_ALLOW_VALUES"
      fi
      ;;
    *) fail "unsupported configured authentication mode: $HERMES_AUTH_MODE" ;;
  esac
  if is_truthy "$HERMES_WEBUI_ENABLED"; then
    check_deployment_env hermes-webui HERMES_WEBUI_SESSION_TTL "$HERMES_AUTH_SESSION_MAX_TTL_SECONDS"
  fi
}

check_api_key_convergence() {
  local expected_revision app template_revision pod pod_revision runtime_health revision_matches
  expected_revision="$(kubectl -n "$HERMES_NAMESPACE" get secret hermes-api-server -o jsonpath='{.metadata.resourceVersion}' 2>/dev/null || true)"
  [[ "$expected_revision" =~ ^[A-Za-z0-9._:-]+$ ]] || { fail "API server key Secret revision missing or unreadable"; return; }

  for app in $(enabled_apps); do
    template_revision="$(kubectl -n "$HERMES_NAMESPACE" get deployment "$app" -o 'go-template={{ index .spec.template.metadata.annotations "kube-hermes-setup.example.com/api-key-revision" }}' 2>/dev/null)" || { fail "$app API key revision check unavailable; verify resource read access"; continue; }
    pod="$(kubectl -n "$HERMES_NAMESPACE" get pods -l app="$app" --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null)" || { fail "$app API key revision check unavailable; verify resource read access"; continue; }
    [[ -n "$pod" ]] || { fail "no running $app pod for API key revision check"; continue; }
    pod_revision="$(kubectl -n "$HERMES_NAMESPACE" get pod "$pod" -o 'go-template={{ index .metadata.annotations "kube-hermes-setup.example.com/api-key-revision" }}' 2>/dev/null)" || { fail "$app API key revision check unavailable; verify resource read access"; continue; }

    revision_matches=true
    if [[ "$template_revision" != "$expected_revision" ]]; then
      fail "$app Deployment API key revision does not match Secret"
      revision_matches=false
    fi
    if [[ "$pod_revision" != "$expected_revision" ]]; then
      fail "$app running Pod API key revision does not match Secret"
      revision_matches=false
    fi
    [[ "$revision_matches" == false ]] || ok "$app API key revision matches Secret and running Pod"

    runtime_health="$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -c '
      PY="$(command -v python3 || command -v python || true)"
      [ -n "$PY" ] || PY=/opt/hermes/.venv/bin/python
      [ -x "$PY" ] || PY=/app/venv/bin/python
      "$PY" -c '\''
import os
from urllib.error import HTTPError
from urllib.request import Request, urlopen
value = os.environ.get("API_SERVER_KEY", os.environ.get("HERMES_API_KEY", ""))
url = os.environ.get("HERMES_API_URL", os.environ.get("GATEWAY_HEALTH_URL", "http://hermes-agent:8642")).rstrip("/") + "/health/detailed"
request = Request(url, headers={"Authorization": f"Bearer {value}"})
try:
    with urlopen(request, timeout=10) as response:
        if response.status != 200:
            raise SystemExit(f"health endpoint returned HTTP {response.status}")
    print("ok")
except HTTPError as exc:
    if exc.code not in (401, 403): raise
    print("denied")
'\''
    ' 2>/dev/null || true)"
    if [[ "$runtime_health" == ok ]]; then
      ok "$app internal API bearer authentication succeeds"
    elif [[ $runtime_health != denied ]]; then
      fail "$app authentication probe unavailable. Check Pod exec and service reachability; this is not evidence of key drift."
    elif [[ "$HERMES_AUTH_MODE" == external-oidc ]]; then
      fail "$app internal API bearer authentication failed; external OIDC protects user login and does not replace the internal API key"
    else
      fail "$app internal API bearer authentication failed"
    fi
  done
}

check_internal_health() {
  local commands result probe_rc=0 endpoint code curl_rc
  local endpoints='hermes-agent:8642/health'
  is_truthy "$HERMES_WEBUI_ENABLED" && endpoints+=' hermes-webui:8787/health'
  is_truthy "$HERMES_DASHBOARD_ENABLED" && endpoints+=' hermes-dashboard:9119/'
  # Check Service URLs from the existing Agent; no temporary Pod startup races.
  printf "%s\n" "INFO internal service checks from hermes-agent"
  commands='for endpoint in '"$endpoints"'; do
    rc=0
    code=$(curl -s --connect-timeout 5 --max-time 10 -o /dev/null -w "%{http_code}" "http://$endpoint" 2>/dev/null) || rc=$?
    printf "HEALTH %s %s %s\n" "$endpoint" "$code" "$rc"
  done'
  result="$(kubectl -n "$HERMES_NAMESPACE" exec deployment/hermes-agent -c hermes-agent -- sh -lc "$commands" 2>/dev/null)" || probe_rc=$?
  for endpoint in $endpoints; do
    # Accept only our fixed endpoint and numeric status/rc, never raw kubectl output.
    if [[ $'\n'"$result"$'\n' =~ $'\n'HEALTH\ "$endpoint"\ ([0-9]{3})\ ([0-9]{1,3})$'\n' ]]; then
      code="${BASH_REMATCH[1]}"; curl_rc="${BASH_REMATCH[2]}"
      if [[ "$curl_rc" != 0 ]]; then
        fail "${endpoint%%:*} /${endpoint#*/} transport failed (curl rc=$curl_rc)"
      else
        case "$endpoint:$HERMES_AUTH_MODE:$code" in
          hermes-agent:8642/health:*:200|hermes-webui:8787/health:*:200|hermes-dashboard:9119/:external-oidc:200|hermes-dashboard:9119/:external-oidc:302|hermes-dashboard:9119/:local-password:200|hermes-dashboard:9119/:local-password:302)
            # Both current Dashboard providers redirect unauthenticated HTML to login.
            # 401 is an API/credential rejection, not a healthy root-page response.
            ok "${endpoint%%:*} /${endpoint#*/} HTTP $code" ;;
          *) fail "${endpoint%%:*} /${endpoint#*/} unexpected HTTP $code" ;;
        esac
      fi
    else
      fail "${endpoint%%:*} /${endpoint#*/} probe result unavailable (execution failure)"
    fi
  done
  if [[ "$probe_rc" != 0 ]]; then
    fail "internal health probe execution failed (kubectl rc=$probe_rc); endpoint results may be incomplete"
  fi
}

check_persistent_browser_cdp() {
  local cdp="$1" pod="$2" result
  result="$(printf '%s' "$cdp" | kubectl -n "$HERMES_NAMESPACE" exec -i "$pod" -- sh -c '
    set -eu
    home_dir="${1:-/opt/data}"
    expected_with_sentinel="$(cat; printf X)"
    expected="${expected_with_sentinel%X}"
    unset expected_with_sentinel
    check_env_file() {
      env_file="$1"
      required="$2"
      [ ! -L "$env_file" ] || exit 1
      if [ ! -f "$env_file" ]; then
        [ "$required" = false ] && return 0
        exit 1
      fi
      count="$(grep -c '^BROWSER_CDP_URL=' "$env_file" || true)"
      if [ "$count" = 0 ] && [ "$required" = false ]; then
        return 0
      fi
      [ "$count" = 1 ] || exit 1
      grep -Fqx "BROWSER_CDP_URL=$expected" "$env_file"
    }
    profiles_root="$home_dir/profiles"
    if [ -e "$profiles_root" ] || [ -L "$profiles_root" ]; then
      [ -d "$profiles_root" ] && [ ! -L "$profiles_root" ] || exit 1
      for profile_dir in "$profiles_root"/*; do
        if [ ! -e "$profile_dir" ] && [ ! -L "$profile_dir" ]; then
          continue
        fi
        [ -d "$profile_dir" ] && [ ! -L "$profile_dir" ] || exit 1
        [ ! -L "$profile_dir/.env" ] || exit 1
      done
    fi
    check_env_file "$home_dir/.env" true
    if [ -d "$profiles_root" ]; then
      for profile_dir in "$profiles_root"/*; do
        [ -d "$profile_dir" ] || continue
        env_file="$profile_dir/.env"
        [ -f "$env_file" ] || continue
        check_env_file "$env_file" false
      done
    fi
    printf ok
  ' sh /opt/data 2>/dev/null || true)"
  if [[ "$result" == ok ]]; then
    ok 'persistent root/profile BROWSER_CDP_URL matches Secret'
  else
    fail 'persistent root/profile BROWSER_CDP_URL missing or drifted'
  fi
}

check_browser_secret_pair() {
  local cdp browser_token token
  if ! cdp="$(kubectl -n "$HERMES_NAMESPACE" get secret hermes-browser-cdp -o jsonpath='{.data.BROWSER_CDP_URL}' 2>/dev/null | base64 -d 2>/dev/null)" ||
     ! browser_token="$(kubectl -n "$HERMES_NAMESPACE" get secret hermes-browser-token -o jsonpath='{.data.token}' 2>/dev/null | base64 -d 2>/dev/null)"; then
    BROWSER_CDP_SECRET_URL=''; BROWSER_CDP_SECRET_TOKEN=''
    fail 'Browserless check could not read or decode the Secret pair. Verify read access in this context; do not rotate credentials.'
    return 1
  fi
  token="${cdp#ws://hermes-browser:3000/chromium?token=}"
  if [[ "$cdp" == ws://hermes-browser:3000/chromium\?token=* && -n "$token" && "$token" != "$cdp" && \
        "$token" =~ ^[A-Za-z0-9._:/=@-]+$ && "$browser_token" == "$token" ]]; then
    BROWSER_CDP_SECRET_URL="$cdp"
    BROWSER_CDP_SECRET_TOKEN="$token"
    ok 'Browserless token and CDP Secrets agree'
    return 0
  fi
  BROWSER_CDP_SECRET_URL=''
  BROWSER_CDP_SECRET_TOKEN=''
  fail 'Browserless token and CDP Secrets are missing, malformed, or disagree'
  return 1
}

check_browser_cdp() {
  is_truthy "$HERMES_BROWSER_ENABLED" || return 0
  local app pod env_cdp browser_pod cdp token pressure pressure_state running max_concurrent queued is_available timeout_seconds
  timeout_seconds="${DOCTOR_CDP_TIMEOUT_SECONDS:-45}"

  browser_pod="$(kubectl -n "$HERMES_NAMESPACE" get pods -l app=hermes-browser --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
  if ! check_browser_secret_pair; then
    return
  fi
  cdp="$BROWSER_CDP_SECRET_URL"
  token="$BROWSER_CDP_SECRET_TOKEN"
  ok "Browserless CDP Secret uses ws://hermes-browser:3000/chromium?token=<redacted>"

  if kubectl -n "$HERMES_NAMESPACE" get svc hermes-browser >/dev/null 2>&1 && \
     kubectl -n "$HERMES_NAMESPACE" get endpoints hermes-browser -o jsonpath='{.subsets[0].addresses[0].ip}' 2>/dev/null | grep -q .; then
    ok "Browserless Service has ready endpoints"
  else
    fail "Browserless Service has no ready endpoints"
  fi

  pod="$(kubectl -n "$HERMES_NAMESPACE" get pods -l app=hermes-agent --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
  if [[ -n "$pod" ]]; then
    check_persistent_browser_cdp "$cdp" "$pod"
  else
    fail 'no running hermes-agent pod for persistent Browserless credential check'
  fi

  if [[ -n "$browser_pod" ]]; then
    pressure="$(timeout 8s kubectl -n "$HERMES_NAMESPACE" exec "$browser_pod" -- sh -lc 'TOKEN="$0"; wget -qO- "http://127.0.0.1:3000/pressure?token=$TOKEN"' "$token" 2>/dev/null || true)"
    if [[ -n "$pressure" ]]; then
      pressure_state="$(PRESSURE_JSON="$pressure" python3 - <<'PY'
import json, os
try:
    p=json.loads(os.environ.get('PRESSURE_JSON','{}')).get('pressure', {})
    print(p.get('running', ''), p.get('maxConcurrent', ''), p.get('queued', ''), str(p.get('isAvailable', '')).lower())
except Exception:
    print('', '', '', '')
PY
)"
      read -r running max_concurrent queued is_available <<<"$pressure_state"
      if [[ "$is_available" == "true" ]]; then
        ok "browserless pressure available running=${running:-?} max=${max_concurrent:-?} queued=${queued:-?}"
      else
        warn "browserless pressure not available running=${running:-?} max=${max_concurrent:-?} queued=${queued:-?}"
      fi
      if [[ "${max_concurrent:-}" =~ ^[0-9]+$ && "$max_concurrent" -lt 4 ]]; then
        warn "browserless maxConcurrent=${max_concurrent}; recommended minimum is 4 for parallel Hermes browser workflows"
      fi
    else
      fail "browserless /pressure endpoint not reachable from browser pod"
    fi
  else
    fail "no running hermes-browser pod"
  fi

  for app in $(enabled_apps); do
    pod="$(kubectl -n "$HERMES_NAMESPACE" get pods -l app="$app" --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
    [[ -n "$pod" ]] || { fail "no running $app pod for CDP check"; continue; }

    env_cdp="$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -lc 'printf %s "${BROWSER_CDP_URL:-}"' 2>/dev/null || true)"
    if [[ "$env_cdp" == "$cdp" ]]; then
      ok "$app BROWSER_CDP_URL matches Secret"
    else
      fail "$app BROWSER_CDP_URL missing or does not match Secret"
      continue
    fi

    if timeout "${timeout_seconds}s" kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -lc '
      set -eu
      PY="$(command -v python3 || command -v python || true)"
      [ -n "$PY" ] || PY="/opt/hermes/.venv/bin/python"
      [ -x "$PY" ] || PY="/app/venv/bin/python"
      "$PY" - <<"PY"
import base64, os, socket, sys
from urllib.parse import urlparse, parse_qs
url=os.environ.get("BROWSER_CDP_URL", "").strip()
if not url:
    raise SystemExit("BROWSER_CDP_URL unset")
p=urlparse(url)
if p.scheme != "ws" or p.hostname != "hermes-browser" or p.port != 3000 or p.path != "/chromium":
    raise SystemExit("invalid CDP URL shape")
token=parse_qs(p.query).get("token", [""])[0]
if not token:
    raise SystemExit("missing token")
# Browserless HTTP control endpoint: validates service DNS, TCP, token, and Browserless responsiveness.
req=(f"GET /pressure?token={token} HTTP/1.1\r\nHost: {p.hostname}:3000\r\nConnection: close\r\n\r\n").encode()
with socket.create_connection((p.hostname, p.port), timeout=10) as s:
    s.settimeout(10)
    s.sendall(req)
    data=s.recv(256)
if b" 200 " not in data.split(b"\r\n", 1)[0]:
    raise SystemExit("pressure endpoint did not return HTTP 200")
# Real WebSocket opening handshake against the configured /chromium CDP endpoint.
key=base64.b64encode(os.urandom(16)).decode()
path=p.path + "?" + p.query
req=(f"GET {path} HTTP/1.1\r\nHost: {p.hostname}:3000\r\nUpgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode()
with socket.create_connection((p.hostname, p.port), timeout=20) as s:
    s.settimeout(20)
    s.sendall(req)
    data=s.recv(512)
status=data.split(b"\r\n", 1)[0]
if b" 101 " not in status:
    raise SystemExit("websocket handshake failed: " + status.decode("latin1", "replace"))
print("ok")
PY
    ' >/dev/null 2>&1; then
      ok "$app CDP HTTP control endpoint and WebSocket handshake"
    else
      fail "$app CDP HTTP control endpoint or WebSocket handshake failed/timed out after ${timeout_seconds}s"
    fi
  done
}

check_home_ssh() {
  local app pod home xdg_config xdg_cache ansible_config ssh_setup key_path ssh_dir_mode key_mode pub_mode
  for app in $(enabled_apps); do
    pod="$(kubectl -n "$HERMES_NAMESPACE" get pods -l app="$app" --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
    [[ -n "$pod" ]] || { fail "no running $app pod for HOME/SSH check"; continue; }

    home="$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -c 'printf %s "${HOME:-}"' 2>/dev/null || true)"
    xdg_config="$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -c 'printf %s "${XDG_CONFIG_HOME:-}"' 2>/dev/null || true)"
    xdg_cache="$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -c 'printf %s "${XDG_CACHE_HOME:-}"' 2>/dev/null || true)"
    codex_home="$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -c 'printf %s "${CODEX_HOME:-}"' 2>/dev/null || true)"
    ansible_config="$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -c 'printf %s "${ANSIBLE_CONFIG:-}"' 2>/dev/null || true)"

    if [[ "$home" == "/opt/data" && "$xdg_config" == "/opt/data/.config" && "$xdg_cache" == "/opt/data/.cache" && "$codex_home" == "/opt/data" ]]; then
      ok "$app HOME/XDG/CODEX_HOME point to persistent /opt/data"
    else
      fail "$app HOME/XDG/CODEX_HOME are not persistent (HOME=${home:-unset}, XDG_CONFIG_HOME=${xdg_config:-unset}, XDG_CACHE_HOME=${xdg_cache:-unset}, CODEX_HOME=${codex_home:-unset})"
    fi

    if [[ "${HERMES_ANSIBLE_SETUP:-false}" =~ ^(1|true|TRUE|yes|YES|on|ON)$ && -n "$HERMES_ANSIBLE_CONFIG" && "$ansible_config" == "$HERMES_ANSIBLE_CONFIG" ]]; then
      ok "$app ANSIBLE_CONFIG matches configured path"
    elif [[ ! "${HERMES_ANSIBLE_SETUP:-false}" =~ ^(1|true|TRUE|yes|YES|on|ON)$ && -z "$ansible_config" ]]; then
      ok "$app ANSIBLE_CONFIG disabled for selected profile"
    else
      fail "$app ANSIBLE_CONFIG invalid (${ansible_config:-unset})"
    fi

    ssh_setup="${HERMES_SSH_SETUP:-true}"
    [[ "$ssh_setup" =~ ^(1|true|TRUE|yes|YES|on|ON)$ ]] || continue

    ssh_dir_mode="$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -c 'test -d /opt/data/.ssh && stat -c %a /opt/data/.ssh' 2>/dev/null || true)"
    if [[ "$ssh_dir_mode" == "700" ]]; then
      ok "$app persistent SSH directory /opt/data/.ssh mode 700"
    else
      fail "$app persistent SSH directory invalid or wrong mode (${ssh_dir_mode:-missing})"
    fi

    key_path="${HERMES_SSH_KEY_PATH:-/opt/data/.ssh/id_ed25519}"
    key_mode="$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -c 'p="$0"; test -s "$p" && stat -c %a "$p"' "$key_path" 2>/dev/null || true)"
    pub_mode="$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -c 'p="$0.pub"; test -s "$p" && stat -c %a "$p"' "$key_path" 2>/dev/null || true)"
    if [[ "$key_mode" == "600" && "$pub_mode" == "644" ]]; then
      ok "$app persistent SSH keypair exists with safe modes"
    else
      fail "$app persistent SSH keypair missing or wrong modes (private=${key_mode:-missing}, public=${pub_mode:-missing})"
      continue
    fi

    ssh_contract="$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -c '
      set -eu
      key="$0"
      config_mode="$(stat -c %a /opt/data/.ssh/config)"
      test "$(command -v ssh)" = /opt/data/hermes-managed/bin/ssh
      identity="$(ssh -G example.invalid 2>/dev/null | awk '\''$1 == "identityfile" { print $2; exit }'\'')"
      identities_only="$(ssh -G example.invalid 2>/dev/null | awk '\''$1 == "identitiesonly" { print $2; exit }'\'')"
      derived="$(ssh-keygen -y -f "$key" | ssh-keygen -lf - | awk '\''{ print $2 }'\'')"
      stored="$(ssh-keygen -lf "$key.pub" | awk '\''{ print $2 }'\'')"
      printf "%s|%s|%s|%s|%s" "$config_mode" "$identity" "$identities_only" "$derived" "$stored"
    ' "$key_path" 2>/dev/null || true)"
    IFS='|' read -r config_mode effective_identity identities_only derived_fingerprint stored_fingerprint <<< "$ssh_contract"
    if [[ "$config_mode" == "600" && "$effective_identity" == "$key_path" && "$identities_only" == "yes" ]]; then
      ok "$app OpenSSH selects the persistent identity with IdentitiesOnly=yes"
    else
      fail "$app OpenSSH persistent identity selection invalid"
    fi
    if [[ -n "$derived_fingerprint" && "$derived_fingerprint" == "$stored_fingerprint" ]]; then
      ok "$app SSH private/public fingerprints match"
    else
      fail "$app SSH private/public fingerprint mismatch"
    fi
  done
}

check_webui_agent_source() {
  is_truthy "$HERMES_WEBUI_ENABLED" || return 0
  local pod
  pod="$(kubectl -n "$HERMES_NAMESPACE" get pods -l app=hermes-webui --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
  [[ -n "$pod" ]] || { fail "no running hermes-webui pod"; return; }
  if kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -lc 'test -f /home/hermeswebui/.hermes/hermes-agent/run_agent.py' >/dev/null 2>&1; then
    ok "webui agent source mount exists"
  else
    fail "webui agent source mount missing"
  fi
  is_truthy "$HERMES_BROWSER_ENABLED" || return 0
  if kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -lc 'test -n "$BROWSER_CDP_URL"' >/dev/null 2>&1; then
    ok "webui BROWSER_CDP_URL configured"
  else
    fail "webui BROWSER_CDP_URL missing while Browserless is enabled"
  fi
}



check_addon_python_runtime() {
  [[ -n "${HERMES_ADDON_REQUIREMENTS:-}" ]] || is_truthy "${HERMES_ANSIBLE_SETUP:-false}" || return 0
  local app pod py_out ansible_out
  for app in $(enabled_apps); do
    pod="$(kubectl -n "$HERMES_NAMESPACE" get pods -l app="$app" --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
    [[ -n "$pod" ]] || { fail "no running $app pod for addon Python check"; continue; }
    py_out="$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -c 'test -x /opt/data/uv/bin/uv && test -f /opt/data/addon-venv/.hermes-uv-managed && /opt/data/addon-venv/bin/python --version' 2>/dev/null || true)"
    if [[ "$py_out" == Python\ * ]]; then
      ok "$app uv-managed addon Python ${py_out#Python }"
    else
      fail "$app uv-managed addon Python missing or broken"
    fi
    [[ "${HERMES_ANSIBLE_SETUP:-false}" =~ ^(1|true|TRUE|yes|YES|on|ON)$ ]] || continue
    ansible_out="$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -c 'if [ -x /opt/data/addon-venv/bin/ansible ]; then /opt/data/addon-venv/bin/ansible --version | sed -n "1p"; fi' 2>/dev/null || true)"
    if [[ "$ansible_out" == ansible\ * ]]; then
      ok "$app addon Ansible available (${ansible_out})"
    else
      fail "$app addon Ansible missing or broken"
      continue
    fi
    if kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- setpriv --reuid="$HERMES_RUNTIME_UID" --regid="$HERMES_RUNTIME_GID" --clear-groups env HOME=/opt/data/home /bin/bash -l -c 'ansible localhost -m ping -i localhost, -c local' >/dev/null 2>&1; then
      ok "$app addon Ansible localhost ping"
    else
      fail "$app addon Ansible localhost ping failed"
    fi
  done

  is_truthy "$HERMES_WEBUI_ENABLED" || return 0
  is_truthy "${HERMES_ANSIBLE_SETUP:-false}" || return 0

  # A direct kubectl exec inherits the Pod PATH and can pass while Hermes'
  # login-shell snapshot has already lost the addon paths. First verify the
  # exact subprocess HOME selected by Hermes in containers.
  if kubectl -n "$HERMES_NAMESPACE" exec deploy/hermes-webui -- setpriv --reuid="$HERMES_RUNTIME_UID" --regid="$HERMES_RUNTIME_GID" --clear-groups env HOME=/opt/data/home EXPECTED_ANSIBLE_CONFIG="$HERMES_ANSIBLE_CONFIG" /bin/bash -l -c 'set -eu; test "$(command -v ansible)" = /opt/data/addon-venv/bin/ansible; test "${ANSIBLE_CONFIG:-}" = "$EXPECTED_ANSIBLE_CONFIG"' >/dev/null 2>&1; then
    ok "hermes-webui subprocess HOME login shell preserves addon PATH/config"
  else
    fail "hermes-webui subprocess HOME login shell loses addon PATH/config"
  fi

  # Exercise the installed LocalEnvironment/terminal_tool implementation used
  # by WebUI chat turns, from outside the copied source checkout.
  local terminal_out
  terminal_out="$(kubectl -n "$HERMES_NAMESPACE" exec deploy/hermes-webui -- setpriv --reuid="$HERMES_RUNTIME_UID" --regid="$HERMES_RUNTIME_GID" --clear-groups env HOME=/opt/data/home EXPECTED_ANSIBLE_CONFIG="$HERMES_ANSIBLE_CONFIG" /bin/bash -lc '
    set -eu
    cd /tmp
    /app/venv/bin/python - <<"PY"
import json
import os
import shlex
from tools.terminal_tool import terminal_tool

expected_config = shlex.quote(os.environ["EXPECTED_ANSIBLE_CONFIG"])
result = json.loads(terminal_tool(
    command=(
        "set -eu; "
        "test \"$(command -v ansible)\" = /opt/data/addon-venv/bin/ansible; "
        f"test \"${{ANSIBLE_CONFIG:-}}\" = {expected_config}; "
        "ansible localhost -m ping -i localhost, -c local"
    ),
    task_id=f"doctor-webui-addon-shell-{os.getpid()}",
))
print(result.get("output", ""))
raise SystemExit(0 if result.get("exit_code") == 0 else 1)
PY
  ' 2>/dev/null || true)"
  if [[ "$terminal_out" == *'"ping": "pong"'* ]]; then
    ok "hermes-webui terminal tool preserves addon Ansible PATH/config"
  else
    fail "hermes-webui terminal tool cannot execute addon Ansible through its login-shell snapshot"
  fi
}

check_dashboard_workspace_root() {
  is_truthy "$HERMES_DASHBOARD_ENABLED" || return 0
  local pod root roots
  pod=$(kubectl -n "$HERMES_NAMESPACE" get pod -l app=hermes-dashboard --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)
  [[ -n "$pod" ]] || { warn "no running dashboard pod for workspace-root check"; return; }
  root=$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -lc 'printf %s "${HERMES_DASHBOARD_FILES_ROOT:-}"' 2>/dev/null || true)
  roots=$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -lc 'printf %s "${HERMES_WRITE_SAFE_ROOT:-}"' 2>/dev/null || true)
  if [[ "$root" == "/workspace" && "$roots" == *"/workspace"* ]]; then
    ok "dashboard files root is /workspace and write-safe roots include /workspace"
  else
    fail "dashboard workspace roots invalid (HERMES_DASHBOARD_FILES_ROOT=${root:-unset}, HERMES_WRITE_SAFE_ROOT=${roots:-unset})"
  fi
}

check_webui_upload_limit() {
  is_truthy "$HERMES_WEBUI_ENABLED" || return 0
  local pod expected actual
  expected="${HERMES_WEBUI_MAX_UPLOAD_MB:-220}"
  pod="$(kubectl -n "$HERMES_NAMESPACE" get pods -l app=hermes-webui --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
  [[ -n "$pod" ]] || { fail "no running hermes-webui pod"; return; }
  actual="$(kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -lc '/app/venv/bin/python - <<PY
from api.config import MAX_UPLOAD_BYTES
print(MAX_UPLOAD_BYTES // 1024 // 1024)
PY' 2>/dev/null || true)"
  if [[ "$actual" == "$expected" ]]; then
    ok "WebUI upload limit ${actual}MiB"
  else
    fail "WebUI upload limit expected ${expected}MiB but got '${actual:-unknown}'"
  fi
}

check_external() {
  if [[ -n "$WEBUI_HOST" ]]; then
    local code
    code="$(curl -k -sS -o /dev/null -w '%{http_code}' "https://$WEBUI_HOST/" 2>/dev/null || true)"
    [[ "$code" =~ ^(200|301|302|401)$ ]] && ok "external WebUI HTTP $code" || warn "external WebUI returned '$code'"
  fi
  if [[ -n "$DASHBOARD_HOST" ]]; then
    local code
    code="$(curl -k -sS -o /dev/null -w '%{http_code}' "https://$DASHBOARD_HOST/" 2>/dev/null || true)"
    [[ "$code" =~ ^(200|301|302|401)$ ]] && ok "external Dashboard HTTP $code" || warn "external Dashboard returned '$code'"
  fi
}

check_codex_auth() {
  local pod
  pod="$(kubectl -n "$HERMES_NAMESPACE" get pods -l app=hermes-agent --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || true)"
  [[ -n "$pod" ]] || return
  if kubectl -n "$HERMES_NAMESPACE" exec "$pod" -- sh -lc 'test -s /opt/data/auth.json' >/dev/null 2>&1; then
    ok "Codex/OAuth auth.json exists"
  else
    warn "Codex/OAuth auth.json absent; run: kubectl -n $HERMES_NAMESPACE exec -it deploy/hermes-agent -- hermes model"
  fi
}

main() {
  check_cmd kubectl
  check_cmd curl
  check_cmd timeout
  check_cmd python3
  [[ "$fail_count" -eq 0 ]] || return 1
  check_k8s || return 1
  check_rollouts
  check_auth_mode
  check_api_key_convergence
  check_internal_health
  check_home_ssh
  check_webui_agent_source
  check_addon_python_runtime
  check_dashboard_workspace_root
  check_webui_upload_limit
  check_browser_cdp
  check_external
  check_codex_auth
  if [[ "$fail_count" -gt 0 ]]; then
    printf '\n%s check(s) failed.\n' "$fail_count" >&2
    exit 1
  fi
  printf '\nAll mandatory checks passed.\n'
}
if [[ "$DOCTOR_LIB_ONLY_FROM_PROCESS" != true ]]; then
  doctor_exit() {
    local rc=$?
    ((rc == 0)) || printf '%s\n' 'As checkout owner, resolve the first failed check in this same Kubernetes context; see docs/troubleshooting.md. Rerun ./doctor.sh to verify. Do not rotate credentials or rerun the installer on a diagnostic failure alone.' >&2
  }
  trap doctor_exit EXIT
  main "$@"
fi
