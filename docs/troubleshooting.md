# Troubleshooting

## Start with the failed stage

| Where the failure occurred | Who acts next and what to verify |
|---|---|
| Wizard / render | The checkout owner checks the named field, private answers, paths and dependencies. Re-run the same wizard with `--no-install`, inspect its private output, and only then consider installing. Do not remove an ownership marker or create one to claim an existing directory. |
| Install before cluster writes | The owner checks the selected cluster context, namespace, storage and configuration against the [fresh-install prerequisites](fresh-install.md). Local artifacts may have been written. |
| Apply / rollout / init container | The cluster operator runs `kubectl -n NAMESPACE get pods,pvc` (substitute the configured namespace). Check the failing Pod's init status and private logs for the named container. Do not publish logs or Secret values. Do not delete PVCs or rerun installation until the partial state is understood. Verify enabled Deployments and `./doctor.sh`. |
| Doctor or credential reconciliation | Verify the caller can read the resource or exec into the intended Pod. Failure to observe is not evidence that a Secret is wrong. If two Secrets actually disagree, stop: an administrator must identify the authoritative pair; don't rotate either to suppress the error. After an approved correction, rerun the same observation and application probe. |
| Host staging / registration | Use `./maintenance.sh status` in the intended checkout. The checkout owner and administrator follow the [staging and enrollment procedure](host-maintenance.md#administrator-provisioning-and-trust-boundary); never run checkout code as root, borrow a binding, or weaken sudo policy. |
| Plan or publisher verification | Check the named prerequisite. Run `./maintenance.sh review-pins` for the configured versions; a failed check produces no authority to deploy. Review [upgrade qualification](host-maintenance.md#qualify-an-existing-installation) before creating another plan. |
| Worker / backup / restore | With an ID, run `./maintenance.sh logs OPERATION_ID`. Without one, ask the host administrator to inspect the protected operation directory and corresponding systemd unit **before** launching anything else. Check the last durable stage, writer/replica map, namespace/PVC identity and safety receipts. Do not resume writers, delete the namespace or replay a restore based on an error string. |

### Maintainer error inventory and evidence

From the reviewed source checkout, run:

```bash
uv run --python 3.12 --script tools/installer_error_inventory.py --check
uv run --python 3.12 --script tools/installer_error_inventory.py --json
```

This parses the tracked installer entry points, shared scripts, host workers and
manifest shell blocks as **source**, never an installation's configuration or
logs. JSON entries give file, line, function, unevaluated expression, kind and
action family; the family gives actor, next step and verification. It includes
formatted messages, shell commands whose failures propagate, standalone Python
calls/guards/exception handlers, literal heredocs and inline shell/Python
commands. Potential propagation sites may succeed, be handled, or refer to the
same error. Counts are not unique failures. Dynamic program bodies, implicit
interpreter failures, API/server messages and third-party executable internals
cannot be exhaustively enumerated by static inspection. Use the stage's safe
escalation rather than guessing their meaning. Bundled optional example skills
and test fixtures are not installer runtime entry points.

Each entry is marked **static**, not executed. The baseline pins reviewed file
hashes and counts; changed sources or new entry points require another review.
After inspecting the full inventory, the no-argument command emits the new
baseline for `tests/installer-error-baseline.json`. Do not refresh it merely to
make CI pass.

| Behavior exercised | Local evidence (no Kubernetes cluster) |
|---|---|
| Partial malformed config stops before kubectl; preflight vs partial apply; failed Secret observation | `python3 tests/atomic-config.py`; `python3 tests/installer-errors.py` |
| Missing, stale or invalid registration; administrator handoff; enrollment before verification | `python3 tests/maintenance-contract.py`; `python3 tests/enrollment-journey.py` |
| Observed credential disagreement vs unavailable probe | `bash tests/api-key-convergence.sh`; `bash tests/browser-cdp-convergence.sh` |
| Unverified vs ineligible recovery points; interrupted safety checkpoint, expiry before deletion, restore receipts | `python3 tests/velero-recovery.py` |
| Plan inputs, publisher errors, immutable worker/binding and stale-plan checks | `python3 tests/host-maintenance.py`; `python3 tests/host-provisioning.py`; `python3 tests/host-recovery.py` |

These tests do not establish native sudo/systemd, Kubernetes, Velero or application
acceptance. In particular, do not infer a live two-volume backup, restore or
upgrade from the simulated tests or a green release contract.

## Credentials cannot be found

The installer applies credentials directly to Kubernetes Secrets and does not store them locally. An authorized operator can retrieve the current values from a trusted terminal with:

```bash
./maintenance.sh show-passwords
```

If both Dashboard and WebUI are disabled, no application password is generated. Use `./maintenance.sh rotate-passwords` for deliberate password changes.

## WebUI loads but chat fails with `AIAgent not available`

The WebUI needs local access to the Hermes Agent source tree.

The current WebUI image installs the mounted Agent source during startup.
Recent Hermes Agent images reject normal wheel/sdist builds, so the installer
sets `HERMES_NIX_BUILD=1` for this compatibility path. Without it, WebUI can
terminate during startup with `Building wheels or sdists for hermes-agent is
not supported`. This setting is temporary until a WebUI image containing the
upstream editable-install fix is released.

This setup uses an initContainer to copy `/opt/hermes` from the agent image into an `emptyDir` mounted read-only at:

```text
/home/hermeswebui/.hermes/hermes-agent
```

Verify:

```bash
kubectl -n "$HERMES_NAMESPACE" exec deploy/hermes-webui -- sh -lc 'test -f /home/hermeswebui/.hermes/hermes-agent/run_agent.py && echo ok'
```

## Browser tools fail

Check:

```bash
kubectl -n "$HERMES_NAMESPACE" get deploy hermes-browser
kubectl -n "$HERMES_NAMESPACE" get secret hermes-browser-cdp
kubectl -n "$HERMES_NAMESPACE" get networkpolicy hermes-browser-restrict -o yaml
```

The endpoint must include `/chromium`:

```text
ws://hermes-browser:3000/chromium?token=<redacted>
```

Run:

```bash
./doctor.sh
```

## Dashboard redirects to broken login route

Some dashboard versions redirect `/` to `/auth/login?provider=basic&next=%2F`. This setup includes a separate `hermes-dashboard-login` Ingress path with a Traefik `replacePath` middleware to route `/auth/login` to `/auth/password-login`.

## Codex provider not authenticated

Run:

```bash
kubectl -n "$HERMES_NAMESPACE" exec -it deploy/hermes-agent -- /bin/bash
hermes model
```

See `docs/codex-auth.md`.


## WebUI cannot create `/opt/data/webui`

Symptom:

```text
mkdir: cannot create directory '/opt/data': Permission denied
!! ERROR: Failed to create state directory at /opt/data/webui
```

Cause: the WebUI container runs as the configured runtime UID/GID, but a freshly provisioned PVC can initially be owned by root. `fsGroup` alone is not reliable enough across all storage classes, and deployments may start before a one-shot config job finishes preparing the shared PVC.

Fix in this installer: the WebUI deployment has a `prepare-webui-state` initContainer that mounts the same PVCs, creates `/opt/data/webui`, and chowns `/opt/data` and `/workspace` to the configured runtime UID/GID before the WebUI process starts. Agent and Dashboard also have `prepare-permissions` initContainers for the same reason.

If you still see the error after upgrading the installer, restart the deployment:

```bash
kubectl -n "$HERMES_NAMESPACE" rollout restart deploy/hermes-webui
kubectl -n "$HERMES_NAMESPACE" rollout status deploy/hermes-webui --timeout=600s
```


## UID/GID mismatch on shared PVCs

Symptom: WebUI init succeeds, but the main container still fails with `/opt/data` permission errors.

Check ownership:

```bash
kubectl -n "$HERMES_NAMESPACE" exec deploy/hermes-agent -- sh -lc 'id; ls -ldn /opt/data /workspace'
```

The installer uses `10000:10000` as its default shared PVC ownership contract:

```bash
HERMES_RUNTIME_UID=10000
HERMES_RUNTIME_GID=10000
```

These values are used for initContainer `chown`, Pod `fsGroup`, and WebUI `WANTED_UID` / `WANTED_GID`. If you use images with different ownership, set both variables in `hermes.env` and rerun `./install.sh`.


## `agent-browser CLI not found` in WebUI while CDP is configured

Symptom from a WebUI chat run:

```text
agent-browser CLI not found: agent-browser CLI not found. Install it with: npm install -g agent-browser && agent-browser install --with-deps
```

Cause: `BROWSER_CDP_URL` only points Hermes to Browserless as the browser backend. Hermes still needs the local `agent-browser` Node controller to speak CDP. The WebUI image does not include the Agent image's Node/npm toolchain.

Fix in this installer: `prepare-browser-cli` builds a complete Node/npm/npx candidate under `/opt/data/node/runtimes/<hash>`, records installer-owned integrity metadata for the complete payload tree, validates Node and both npm entry points off-path, then atomically switches `/opt/data/node/current`. The public `/opt/data/node/bin/{node,npm,npx}` launchers resolve that pointer, prepend only the selected runtime's private library directory, and preserve the WebUI image's inherited `LD_LIBRARY_PATH`. A failed dependency check or malformed candidate leaves every active command unchanged; malformed active pointers and corrupt retained same-key runtimes are replaced from the trusted Agent image, while unexpected private-library files invalidate the generation. The WebUI container itself does not receive a replacement loader-path environment value. `libatomic.so.1` is copied only when the Agent Node ELF resolves it; an unresolved required library fails initialization before activation.

Verification:

```bash
kubectl -n "$HERMES_NAMESPACE" exec deploy/hermes-webui -- sh -lc '
  /app/venv/bin/python - <<"PY"
from tools.browser_tool import _find_agent_browser, _get_cdp_override, browser_navigate
print(_find_agent_browser(validate=True))
print(_get_cdp_override().split("?", 1)[0])
print(browser_navigate("https://example.com", task_id="webui-cdp-check")[:500])
PY'
```

Expected: path under `/opt/data/node_modules/.bin/agent-browser`, CDP endpoint `ws://hermes-browser:3000/chromium`, and a successful navigation result with `stealth_features: ["cdp_override"]`.

## CDP WebSocket handshake returns HTTP 401 after migration

Cause: Kubernetes can inject the current `hermes-browser-cdp` Secret into the Pod while `/opt/data/.env` or `/opt/data/profiles/<name>/.env` still contains the source installation's token. Hermes profile loading gives the persistent file precedence, so checking only `kubectl exec ... env` can miss the drift.

Create the normal protected backup required by your production change procedure, then reconcile from the existing destination Secrets:

```bash
./maintenance.sh reconcile-browser-token --source secret
./doctor.sh
```

Do not print or manually copy the URL. The maintenance command checks that both Browserless Secrets agree, updates only persistent `BROWSER_CDP_URL` assignments, performs a verified consumer rollout, and runs `Browser.getVersion`. `doctor.sh` additionally compares the token and CDP Secrets, checks root/profile persistence, and reports only sanitized PASS/FAIL status. Deliberately rotating the token uses a protected temporary snapshot and restores the previous pair if either Secret update fails.


## `CDP call timed out ... opening handshake`

Symptom:

```text
CDP call timed out after 10.0s: timed out during opening handshake
```

If Browserless `/pressure` shows `running` equal to `maxConcurrent` and `queued > 0`, Browserless is saturated. The repo default is intentionally small for lab use:

```bash
BROWSER_CONCURRENT=4
BROWSER_QUEUED=10
BROWSER_TIMEOUT_MS=30000
```

With `BROWSER_CONCURRENT=4`, four Browserless sessions can run in parallel. `BROWSER_TIMEOUT_MS=30000` limits an individual Browserless session to 30 seconds. If Browserless pressure shows sustained queueing, increase concurrency or reduce parallel browser workload before increasing the queue.


## WebUI: `First password setup is only available from local networks`

Current Hermes WebUI intentionally rejects unauthenticated remote first-password setup unless the operator sets:

```bash
HERMES_WEBUI_ONBOARDING_OPEN=1
```

This is a bootstrap escape hatch, not a good steady-state setting for public deployments.

This installer avoids the problem by setting WebUI auth at process start:

```yaml
HERMES_WEBUI_PASSWORD:
  valueFrom:
    secretKeyRef:
      name: hermes-dashboard-auth
      key: password
```

That means the WebUI password is the same as `DASHBOARD_AUTH_PASSWORD`. If the value is rotated, rerun `./maintenance.sh rotate-passwords` or restart `deploy/hermes-webui` after updating the Secret so the env value is reloaded.


## `rotate-passwords` did not ask for a password

Current behavior: interactive runs should prompt by default. To be explicit, use:

```bash
./maintenance.sh rotate-passwords --lab --prompt
```

If you want to apply values from environment variables or `hermes.env`, use:

```bash
./maintenance.sh rotate-passwords --from-env
```

If you want new random values, use:

```bash
./maintenance.sh rotate-passwords --generate
```

This separation prevents a fake rotation where `maintenance.sh` silently reapplies the old password from `hermes.env`.


## WebUI upload fails around 20MB

Upstream Hermes WebUI defaults `MAX_UPLOAD_BYTES` to 20MiB and exposes the override as:

```bash
HERMES_WEBUI_MAX_UPLOAD_MB=220
```

This installer injects that variable into the WebUI deployment. Verify the effective value:

```bash
kubectl -n "$HERMES_NAMESPACE" exec deploy/hermes-webui -- sh -lc '
  /app/venv/bin/python - <<"PY"
from api.config import MAX_UPLOAD_BYTES
print(MAX_UPLOAD_BYTES)
PY'
```

Expected for the default: `230686720` bytes.


## Agent refuses API server key

Symptom in `hermes-agent` logs:

```text
API_SERVER_KEY is a placeholder or too short (<16 chars)
```

Cause: a weak `API_SERVER_KEY` was inherited from the environment or env file, or an existing Kubernetes Secret contains a weak key. `install.sh` rejects a final value shorter than 16 characters instead of silently replacing an existing credential. Set an explicit strong key and rerun `./install.sh`.

### Dashboard `/files` returns `403: Path outside managed files root`

Root cause: the upstream Hermes image defaults `HERMES_DASHBOARD_FILES_ROOT` unset and then locks the Dashboard file browser to `/opt/data` when `HERMES_HOME=/opt/data`. In this Kubernetes setup the user workspace is mounted separately at `/workspace`, so the Dashboard file browser rejects `/workspace` unless the Dashboard files root is configured.

Expected env:

```bash
# Dashboard container; controls `/files` locked root
HERMES_DASHBOARD_FILES_ROOT=/workspace

# Agent, Dashboard, and WebUI; controls safe write roots for file tools
HERMES_WRITE_SAFE_ROOT=/opt/data:/workspace
```

Verify in the Dashboard pod:

```bash
kubectl -n "$HERMES_NAMESPACE" exec deploy/hermes-dashboard -- \
  sh -lc 'echo dashboard_files_root=$HERMES_DASHBOARD_FILES_ROOT; echo write_safe_root=$HERMES_WRITE_SAFE_ROOT; ls -ld /opt/data /workspace'
```
