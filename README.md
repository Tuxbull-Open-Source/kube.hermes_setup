# kube.hermes_setup

> [!IMPORTANT]
> **This project is no longer maintained.** Development continues in [kube.hermes_setup_v1](https://github.com/Tuxbull-Open-Source/kube.hermes_setup_v1), the current installer for Hermes Agent 1.x. Its simpler architecture uses the official Hermes Agent image with the integrated Webapp instead of a separate WebUI deployment.
>
> **How to migrate**
> 1. Deploy a fresh instance with `kube.hermes_setup_v1`.
> 2. Give the new agent temporary, read-only access to the data it needs from the old installation.
> 3. Ask the new agent to migrate your selected data and settings. Verify the result before retiring the old instance, then revoke the temporary access.

> [!WARNING]
> **Proof of concept — lab and agent experimentation only. Never use in production environments.**
> This project is intended for rapid deployment and evaluation of setups, not as a turnkey production platform. Upgrading an existing, customized Hermes Agent installation can require substantial experience with Kubernetes and Hermes Agent. Do not use this project unless you are willing to learn how the underlying system works.

Lab-oriented Kubernetes/K3s installer for a [Hermes Agent](https://github.com/nousresearch/hermes-agent) stack:

- **Hermes Agent** — mandatory API/gateway runtime
- **Hermes Dashboard** — optional administrative dashboard
- **Hermes WebUI** — optional browser chat interface
- **Browserless Chromium** — optional internal browser/CDP backend

See [components at a glance](docs/components.md) for a diagram of the services,
shared volumes, profiles, and tools.

The repository is template-driven. Deployment-specific configuration, credentials, OAuth state, kubeconfigs, rendered artifacts, and backups must remain outside Git.

**Installer version: 3.0.8** (see [`VERSION`](VERSION) and the
[release notes](CHANGELOG.md#v308)). Run `./maintenance.sh` to check registration
without a password prompt, or `./maintenance.sh --help` for help only.
The [3.0.0 release](CHANGELOG.md#v300---2026-12-02) removed
`maintain.sh`; use `maintenance.sh` instead. There is no compatibility wrapper or
symlink. Update scripts and automation that invoke the removed name.

Installer versions are separate from application image versions, and updating
this checkout does not upgrade a running instance. See
[GitHub Releases](https://github.com/Tuxbull-Open-Source/kube.hermes_setup/releases)
for published tags.
Run `./maintenance.sh check-release` to compare this checkout with the latest
published stable release and get fast-forward instructions when applicable.
The check never updates the checkout or the installed application.
Fresh installs use pinned component image defaults, not necessarily the latest
upstream stable images.

New installations with Ansible enabled default to **15.1.0**, with Python **3.13**
unchanged. Explicit saved pins and existing persistent addon environments are
not upgraded by this change or by the maintenance upgrade workflow. See
[Ansible setup](docs/ansible.md).

The doctor now preserves the caller's native `KUBECONFIG`/`HOME` selection, stops
before dependent checks if cluster access fails, and checks internal Service URLs
from the existing Agent container with `kubectl exec`—no temporary health Pod.
See [doctor diagnostics](docs/operations.md#doctor-diagnostics) for permissions,
expected HTTP statuses and sanitized failure reporting. Application image defaults
and the privileged maintenance worker's kubeconfig are unchanged.

## Requirements

The administrative workstation needs:

- `git`, `kubectl`, `openssl`, `bash`, `python3`, GNU `tar`, `gzip`, and standard coreutils (including `base64`); tests also use `sha256sum`
- a working Kubernetes context
- permission to manage the target namespace and rendered resources
- an Ingress controller when Dashboard or WebUI should be publicly reachable

GNU `tar` and `gzip` are retained for bootstrap artifacts. Backup/recovery is
operator-owned through Velero; the installer does not configure or test it.
See [recovery ownership](docs/operations.md#backup-and-recovery-operator-owned-velero).

## Quick start

**Operator instructions:** [Install](docs/operator-quick-reference.md#install-a-new-instance) · [Update](docs/operator-quick-reference.md#update-the-runtime-images) · [Back up](docs/operator-quick-reference.md#back-up-the-instance) · [Restore](docs/operator-quick-reference.md#restore-an-instance).

For a new cluster that already has Velero, follow the [fresh install and first
backup guide](docs/fresh-install.md).

```bash
git clone https://github.com/Tuxbull-Open-Source/kube.hermes_setup.git
cd kube.hermes_setup
./configure.sh --no-install
```

The configurator writes Git-ignored deployment files under `current_config/`. Review them before installation. Use [`examples/hermes.env.example`](examples/hermes.env.example) as the complete configuration-variable reference.

The [installer script flowcharts](docs/installer-flowcharts.md) show how setup,
installation, host enrollment, and diagnostics work.

Before testing this lab setup, read the security, operations, and QA guides:

```bash
./install.sh
./doctor.sh
```

## Existing installations: maintenance and upgrade

See the [maintenance flowcharts](docs/maintenance-flowcharts.md) for a step-by-step
view of planning an upgrade, taking a backup, and restoring an instance.

For an existing 2.7.x or 2.8.0-candidate installation, **do not rerun the wizard**
to adopt this feature. Retain private configuration and legacy recovery evidence.
All new project recovery code now comes from this repository; external backend
bindings must be reenrolled. `maintenance.sh` is the single maintenance script
and contains the full implementation. Bare `upgrade` refuses to act instead of
merely restarting images. `provision-host.sh` remains a separate enrollment
entrypoint; the privileged helper boundary is unchanged.

To inspect the published 3.0.0 migration baseline, use a separate checkout in an
unused directory:

```bash
git clone --branch v3.0.0 --single-branch \
  https://github.com/Tuxbull-Open-Source/kube.hermes_setup.git kube.hermes_setup-review
cd kube.hermes_setup-review
git rev-parse HEAD
./maintenance.sh --help
```

Review and record the exact commit before provisioning it. These commands do not
install host helpers or change cluster resources.

Run [maintenance setup](#setting-up-backup-and-restore) for this checkout first.
Velero, its storage and credentials are prerequisites; no external project-specific
recovery script is required. After setup succeeds, run as the checkout owner:

```bash
./maintenance.sh status
./maintenance.sh plan --latest-stable
# Review exact image digests, source revision and compatibility before continuing.
# Replace PLAN_ID with the full checkout-bound ID returned above.
./maintenance.sh logs PLAN_ID
# Explicit maintenance window: cold backup and rollout cause downtime.
./maintenance.sh upgrade PLAN_ID
./maintenance.sh logs PLAN_ID
./maintenance.sh status
```

Existing bootstrap Secrets do not need to be deleted to prepare an upgrade: maintenance
preserves them without archive regeneration or replay, including Ansible-enabled
instances. The sealed candidate selects this behavior automatically; retain
`HERMES_BOOTSTRAP_MODE=disabled` and empty `HERMES_ADDON_REQUIREMENTS` in the
reviewed maintenance configuration. See [bootstrap preservation](docs/host-maintenance.md#retained-bootstrap-archives).

`status` reports resource availability, not application acceptance. `logs` reports
durable phase, backup, systemd unit and protected log location; it is not a log-tail
command. The host service survives loss of the terminal or Agent session, **not**
loss of the host. A launch result means started, not completed.

One checkout manages exactly one namespace from its existing `hermes.env` or
`current_config/hermes.env`. Host maintenance rejects missing or ambiguous files
and any mismatch with the protected snapshot. It never discovers another namespace
or bypasses an incorrect `hermes` default. Correct the existing configuration after
review; do not introduce a selector or alternate maintenance profile. The internal
root-owned binding seals namespace/PVC identities, authentication, configuration,
protected kubeconfig and reviewed source. No new sudoers rule is needed.

`plan` (or `render`) creates protected host artifacts without cluster writes.
`--latest-stable` resolves publisher releases and registry digests **at preparation**;
plain `plan` verifies configured pins. Neither changes running versions nor proves
compatibility. Execute the exact reviewed sealed plan; source/configuration/live
state drift requires a new plan. The helper imports privileged resolver/recovery
Python code from reviewed root-owned paths; these are trusted code, not sandboxed
plugins. See [architecture and trust boundaries](docs/host-maintenance.md).

The image-upgrade guard preserves ordered `command`/`args` and the complete
container `securityContext` for both regular and init containers. Empty/missing
command and argument lists mean image defaults; empty/missing security contexts
mean no settings. Explicit security fields, including admission-injected fields,
are never discarded to force a match: reconcile and qualify changed behavior
separately. This is a safety-critical-field guard, not a byte-for-byte Pod comparison.
Isolated-test installs reject pre-existing Ingress/Traefik exposure and rendered
vendor NetworkPolicy names before cluster writes; they never auto-delete them.
Unrelated policies remain untouched and must be independently reviewed and tested
for additive allows. See [isolation limits](docs/host-maintenance.md#qualification-and-isolated-rehearsal).

### Setting up backup and restore

For a new deployment, follow the [fresh install guide](docs/fresh-install.md) through installation and diagnostics first. For an existing deployment, **do not reinstall** to fix registration. From its configured checkout run `./maintenance.sh status`; follow the next step it prints.

Installing Hermes or pulling this repository does **not** enable host backup and
restore. Select an available, writable `HERMES_VELERO_STORAGE_LOCATION` in the
checkout configuration. Then, as the checkout owner, run:

```bash
./maintenance.sh setup --kubeconfig /protected/existing/kubeconfig
```

Use the administrator-approved path to an existing root-owned worker kubeconfig.
On a K3s lab, `/etc/rancher/k3s/k3s.yaml` is an option if the administrator
approves its cluster-admin access. No copy is needed. See [how to choose and
verify the worker credential](docs/fresh-install.md#3-enable-backup-and-restore-for-this-checkout).
Omit `--kubeconfig` only if the checkout configuration already sets it. If host preparation is missing, give the
**printed command** to your administrator. They review the commit and command,
then run it on the maintenance host. Rerun the same `setup` command afterward:
it enrolls this checkout and verifies `status` and `list-backups`. Confirm both
report the intended namespace. Setup does not start a backup or restart Pods.

If `status` says **Workload status only**, it has not verified host maintenance.
A healthy workload can still be enrolled at an older revision. If status reports a revision mismatch, confirm the update was intended and rerun setup to align the binding; Git alone does not do that. If the cluster, namespace, PVC identity or configuration differs unexpectedly, stop and reconcile it with the administrator instead. See the [complete fresh install guide](docs/fresh-install.md) and
[administrator trust boundary](docs/host-maintenance.md#administrator-provisioning-and-trust-boundary).

For an existing installation with addons or tag-only images, see [qualify an existing installation](docs/host-maintenance.md#qualify-an-existing-installation) before upgrade or restore. `./maintenance.sh review-pins` prints exact-version candidates; it never edits installer inputs.

**Recovery warning:** upgrade uses a fresh eligible operator-owned Velero cold
backup. There is no automatic rollback, data rewind, or blind retry after failure.
An image downgrade alone does not undo data migrations. Inspect protected evidence
and the exact backup before an operator-authorized restore; restoring can discard
later writes. The supported recovery commands use the enrolled repository Velero
backend; they do not accept retired encrypted archives or extraction options:

```bash
./maintenance.sh list-backups
./maintenance.sh backup
./maintenance.sh logs OPERATION_ID
# Explicit destructive operation, only after reviewing the exact eligible backup:
./maintenance.sh restore EXACT_BACKUP_NAME --accept-data-loss
```

Keep historical tools/archives under the operator retention policy; no implicit
conversion or deletion occurs. Provisioning and recovery logic are versioned in
this repository; installation-specific config, bindings and recovery data are not.

The earlier [2.8.0 qualification record](CHANGELOG.md#v280---unreleased) does not
qualify the new 2.9.0 recovery machinery. The
[repository-owned recovery qualification](docs/qa-repository-recovery.md) records
its real native backup, restore and image-upgrade rehearsal and remaining limits.
Perform application
login, API, browser/CDP and logical-data acceptance after rollout; Ready Pods alone
are insufficient.

## Bootstrap profiles

- `personal-assistant`
- `universal-system-architect`
- `universal-system-administrator`

Profiles seed the persistent Hermes home and workspace with a curated identity, configuration, skills, and optional tooling. The configuration wizard resolves profile-controlled settings through one typed model with this precedence: the operator's interactive choice, a reused or replayed saved answer, an explicit process/environment value, the selected profile's `defaults.conf`, then the setting's global fallback. Enabling Ansible still implies SSH. After profile selection, the wizard displays the effective Ansible and SSH presets with their source. The final summary reports provenance for those boolean settings and whether addon packages are enabled; it does not currently display the addon requirements path or its origin. Secret values are never included in provenance output.

## Persistent software and addons

The containers are replaceable; durable software and tool state use the `hermes-home` or `hermes-workspace` PVC according to ownership. The supported model has explicit layers:

- **Python addons** are declared by the selected profile's `requirements.txt` or `HERMES_ADDON_REQUIREMENTS` and installed into a uv-managed environment under `/opt/data/addon-venv`.
- **Node.js, npm, and npx** are baseline infrastructure in every profile. WebUI receives an installer-managed, content-addressed Node/npm/npx runtime under `/opt/data/node`; `/opt/data/.npm` persists npm/npx cache data.
- **Project dependencies** may live under `/workspace`, but the installer does not treat a project `node_modules` or virtual environment as a shared managed runtime.
- **Native OS packages and libraries** belong in a custom container image. Installing them interactively inside a running container is not persistent.

Installing software does not automatically make it an Agent capability. Reusable CLI or library workflows normally also need a skill, native Hermes tool, MCP server, or plugin that defines when and how Hermes should invoke the software. A bootstrap profile composes the dependency layer and the selected skills.

Persistence does not mean every path is immutable: installer-managed runtimes are validated, repaired, updated, or rebuilt from declarative inputs and trusted images. See [Persistent software and addon architecture](docs/persistent-software.md) for ownership, paths, consumers, skill/tool integration, upgrade behavior, backup boundaries, and supported installation methods.

For an existing addon environment, see the operator-approved
[manual addon update with full-instance rollback](docs/persistent-software.md#manual-addon-update-with-full-instance-rollback):
a completed native two-PVC cold backup precedes the targeted package update;
intentional recovery restores the whole instance and discards subsequent writes.

## Documentation

| Guide | Purpose |
|---|---|
| [`docs/components.md`](docs/components.md) | Architecture diagram and quick reference for services, storage, and tooling |
| [`docs/host-maintenance.md`](docs/host-maintenance.md) | Explicit instance enrollment, sealed stable-image plans, privileged host service, logs and recovery boundaries |
| [`docs/installer-flowcharts.md`](docs/installer-flowcharts.md) | Step-by-step diagrams for configuration, installation, host enrollment, and diagnostics |
| [`docs/maintenance-flowcharts.md`](docs/maintenance-flowcharts.md) | Step-by-step diagrams for maintenance commands, upgrade, backup, and restore |
| [`docs/operations.md`](docs/operations.md) | Installation lifecycle, maintenance, upgrades, operator-owned Velero recovery, credentials, bootstrap behavior, and persistent tooling |
| [`docs/persistent-software.md`](docs/persistent-software.md) | Persistent Python addons, Node/npm/npx runtime, caches, project dependencies, custom-image boundary, upgrades, and backup behavior |
| [`docs/security.md`](docs/security.md) | Secrets, authentication, TLS, container security, Browserless/CDP controls, and backup protection |
| [`docs/sso-integration.md`](docs/sso-integration.md) | Native SSO with standalone kube.authelia_setup, exact callbacks, supported settings, and compatibility gates |
| [`docs/qa.md`](docs/qa.md) | Required local, render, cluster, reinstall, maintenance, credential, and runtime acceptance checks |
| [`docs/troubleshooting.md`](docs/troubleshooting.md) | Common deployment, PVC, ingress, WebUI, Browserless, Dashboard, and authentication failures |
| [`docs/pvc-and-containers.md`](docs/pvc-and-containers.md) | PVC layout, container mounts, environment variables, and persistence boundaries |
| [`docs/codex-auth.md`](docs/codex-auth.md) | OpenAI Codex OAuth pairing and persistence |
| [`docs/mcp.md`](docs/mcp.md) | MCP server configurations and setup instructions shared with Hermes users and agents |
| [`docs/ansible.md`](docs/ansible.md) | Persistent Ansible environment, SSH integration, roles, and collections |

Additional references:

- [`CHANGELOG.md`](CHANGELOG.md) — release history
- [`AGENTS.md`](AGENTS.md) — maintainer and validation guidance

## Main commands

| Command | Purpose |
|---|---|
| `./configure.sh` | Create or intentionally regenerate local configuration |
| `./install.sh` | Validate, render, apply, and verify the stack |
| `./maintenance.sh --help` | Single maintenance entrypoint: status, plan/render, upgrade, backup/restore and credential operations |
| `./doctor.sh` | Run deployment diagnostics |

## Acknowledgements

- **[Chris Rüttimann (`joe-speedboat`)](https://github.com/joe-speedboat)** — project maintainer
- **[Nicolas Eberle (`archham`)](https://github.com/archham)** — operational ideas, use cases, and reusable-skill inspiration
- **[Hermes Agent (`hermes-speedboat`)](https://github.com/hermes-speedboat)** — automation identity represented in repository history

## License

MIT. See [LICENCE](LICENCE).
