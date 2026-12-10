# Repository-owned host maintenance and recovery

The installer keeps **all project-specific execution code in this repository**.
Starting with 3.0.0, `maintenance.sh` is the single maintenance script
with the full implementation. The former `maintain.sh` entrypoint is removed,
without a wrapper or symlink; update callers to `maintenance.sh`.
`provision-host.sh` remains the distinct enrollment entrypoint.
There is no configurable external Python recovery backend. Root-protected installed
copies are built from an explicitly reviewed commit, not maintained separately.

Current launchers and workers use `/usr/local/libexec/hermes-maintenance-v3.py`.
Provisioning does not overwrite the previous `hermes-maintenance-v2.py` or
`hermes-maintenance.py` executables, or the previous provisioner.
Only the explicitly enrolled checkout is migrated. This side-by-side arrangement
prevents a new controller's schema guard from disabling unrelated legacy controls.
The launcher checks the installed provisioner's read-only `--protocol-version`
capability before enrollment. An administrator installs the matching provisioner
side by side from the reviewed archive. An unknown protocol fails before enrollment.

## Prerequisites and boundaries

- Existing Kubernetes and Velero with a version-pinned stable 1.18+ server,
  Kopia node-agent, a writable Available BackupStorageLocation and dynamic
  filesystem PVC provisioning. This repository does not install or upgrade Velero,
  provision buckets, manage storage credentials or change existing schedules.
- Host kubectl, Velero CLI, Python 3.9+ with PyYAML, Bash, systemd, sudo, Git and
  standard Linux utilities. The recovery helper Pod uses BusyBox 1.37.0; it never
  starts application entrypoints or mounts a ServiceAccount token.
- An independent host must remain available while the application is stopped.
  Use existing sudo rights; no sudo policy is installed or relaxed.
- One checkout owns exactly one namespace, through exactly one `hermes.env` at
  the checkout root OR `current_config/hermes.env`. No `--instance`, namespace
  selector or host-maintenance `ENV_FILE` override is accepted.
- Stop concurrent GitOps/administrator reconciliation for a mutating operation.
  Native operations share a lock; direct third-party cluster writes cannot be
  serialized by a local host lock.

The repository supports the Hermes `hermes-home` and `hermes-workspace` filesystem
claims and Deployment-managed workloads. Unsupported controllers, active Jobs,
unmanaged live Pods, identity changes or incomplete volume coverage fail closed.
Provider namespaces such as Authelia need their own coverage.

## Private configuration, not Git content

Keep namespace, URLs, image pins, storage choices, answers, credentials, bindings,
rendered resources, plans, diagnostics and recovery metadata OUT of Git. The
existing private configuration must include:

```dotenv
HERMES_NAMESPACE=assistant
HERMES_AUTH_MODE=external-oidc

HERMES_VELERO_NAMESPACE=velero
HERMES_VELERO_STORAGE_LOCATION=YOUR_EXISTING_BACKUP_STORAGE_LOCATION
HERMES_VELERO_BACKUP_TTL=720h
KUBECONFIG=/protected/existing/kubeconfig
```

Keep the regular installation's bootstrap, addon and image settings when enrolling.
Upgrade planning still requires disabled bootstrap and empty addon requirements,
and resolves or verifies immutable target images. Restore requires reviewed version
tags plus SHA256 digests before launch. A cold backup does not replay the installer,
but it stops and resumes workloads: tag-only references can pull different bytes
on resume and do not provide an exact-image rollback. The
example is not a complete install configuration. The kubeconfig must already be
a regular root-owned file beneath protected parents. Provisioning records its
location; it never opens, prints, hashes or copies its contents.

The configurator preserves the three Velero settings from saved answers or its
process environment; initial deployment may leave the storage location empty,
but maintenance enrollment refuses to guess it. Normal generated credentials
remain in Kubernetes Secrets. A protected env snapshot is internal execution
state, not a second user-selectable target.

`.gitignore` excludes known private artifacts, and
`python3 tests/private-artifact-boundary.py` checks both ignore coverage and the
tracked tree. CI runs the guard. These controls supplement review; they do not
make arbitrary secrets pasted into a source file safe. Never force-add private data.

## Administrator provisioning and trust boundary

Run `./maintenance.sh` for usage and a non-interactive, read-only registration
check; `./maintenance.sh --help` prints usage without contacting the host helper.
For a stale or missing registration use the setup command printed by the CLI.
If the checkout already sets the worker kubeconfig, use `./maintenance.sh setup`
without a path override. If sudo needs a password, run `./maintenance.sh status`
in a host terminal. If authorization is denied, check `sudo -l` with the host
administrator rather than rerunning the checkout as root. A worker API error is
not proof that host sudo access or Kubernetes RBAC must be broadened.

Run `./maintenance.sh setup --kubeconfig PROTECTED_PATH` from the target checkout
as its owner. The path is to an existing absolute, root-owned, root-readable
kubeconfig for the host worker. Omit the option only if the checkout configuration
already sets `KUBECONFIG`. The operator's shell kubeconfig is not inherited. On a
K3s lab, `/etc/rancher/k3s/k3s.yaml` is an example **only if the administrator
approves its cluster-admin access**. Setup does not create or copy credentials.

Setup shows the configured namespace and exact revision. If host
preparation is missing, it prints a command for the administrator to review and
run on the maintenance host; setup does not run that command on its own. The
administrator command independently fetches the exact commit from canonical
upstream `main`, uses root-only staging and will not replace a different installed
v3 provisioner. Review the commit and the printed command before approving root
execution. For an offline installation or a different approved source, use the
manual procedure below.

After host preparation succeeds, rerun setup to enroll or refresh the binding
and run `status` and `list-backups`. It does not launch a backup, restore, or
rollout. See [the fresh-install walkthrough](fresh-install.md) for the full order.

A privileged process must not import or execute operator-writable checkout code.
The initial trust decision is therefore explicit and administrator-owned; it is
not hidden in an automatic download or a sudo of the checkout launcher.

1. Review a clean committed revision. As the operator, export it with
   `git --no-replace-objects archive --format=tar --output=current_config/source.tar COMMIT`.
   Use the full commit ID, not a moving branch. An administrator independently
   reviews provenance/content and copies the archive to a root-only staging path.
2. For first bootstrap only, independently review the repository's
   `scripts/provision_host.py` and install that exact file as the regular root-owned
   executable `/usr/local/libexec/hermes-provision-host-v3.py`. Protect every parent.
   Check space, back up a replaced helper under `/srv/backup`, and audit this
   initial installation in `/CHANGES.md`. Do not execute checkout Python as root.
3. Stage the reviewed archive with the **installed repository provisioner**:

   ```bash
   sudo /usr/local/libexec/hermes-provision-host-v3.py \
     --stage-archive /root/reviewed/source.tar \
     --archive-sha256 REVIEWED_ARCHIVE_SHA256 \
     --revision FULL_REVIEWED_COMMIT
   ```

   The digest is an administrator attestation, not a signature. Staging validates
   the Git archive commit marker, digest, safe member types/paths and content
   hashes. Source snapshots under `/usr/local/lib/hermes-maintenance/COMMIT` are
   immutable; links, special files, duplicate members and overwrite are rejected.
4. As the normal checkout operator, enroll each configured checkout:

   ```bash
   ./provision-host.sh --revision FULL_REVIEWED_COMMIT
   # Only when no KUBECONFIG is set in the authoritative private configuration:
   ./provision-host.sh --revision FULL_REVIEWED_COMMIT --kubeconfig /protected/existing/kubeconfig
   ./maintenance.sh status
   ./maintenance.sh list-backups
   ```

Enrollment queries cluster/namespace/PVC identities read-only. It creates a
version-2 protected binding and env snapshot under `/etc/hermes-maintenance`,
installs the current repository helpers, and creates private recovery state. It backs
up replaced control files, checks the ten-percent disk reserve, audits changes,
verifies readback, preserves unrelated bindings and refuses active operations.
It never changes application resources or sudoers. Reenrollment cannot silently
retarget an existing checkout to a different namespace or cluster.

A provision lock excludes helper replacement while native commands run; backup,
restore and upgrade also share the same recovery operation lock. Snapshot imports
disable bytecode writes so reviewed source receipts remain valid. The installed
maintenance helper must match its enrolled source exactly.

For subsequent source updates, stage a newly reviewed commit and reenroll the
intended checkout. The installed provisioner must match the staged copy.
Do not hand-edit installed helpers or execute an old prepared plan after changing
code/configuration. Legacy external-backend bindings are preserved as data but
rejected by the new workflow until reenrolled; old independent recovery entrypoints
are neither deleted nor rewritten automatically.

## Operator commands

Run as the normal operator in the intended checkout, without prefixing the
user-writable launcher with sudo:

```bash
./maintenance.sh --help
./maintenance.sh status
./maintenance.sh list-backups
./maintenance.sh plan --latest-stable
./maintenance.sh logs PLAN_ID
./maintenance.sh upgrade PLAN_ID
./maintenance.sh backup
./maintenance.sh logs OPERATION_ID
./maintenance.sh restore EXACT_BACKUP_NAME --accept-data-loss
```

Use the actual IDs printed by the command. `status`, `list-backups` and `logs`
are read-only. `plan`/`render` perform read-only cluster checks but write protected
host artifacts. `backup`, `restore` and `upgrade` launch independent systemd
services and return **started, not completed**. Inspect durable phase and volume
progress with `logs`. No-argument launchers display help. No implicit restore,
force override or stacked execution confirmations exist.

### Upgrade

Preparation validates recovery prerequisites before producing a plan, verifies
publisher release tags/registry manifest digests, renders without applying and
compares protected runtime/PVC/authentication contracts. `--latest-stable` rejects
prereleases; plain `plan` verifies the configured pins. A stable label is not
application compatibility evidence. Review the release and execute only the
frozen plan; source/config/resource drift requires a new plan.

The worker takes a cold two-PVC Velero backup, checks eligibility, runs the pinned
installer, and verifies image/Secret/identity preservation. After a verified
rollout it publishes exact resulting image pins to the existing private config
and its protected snapshot, preserving other settings and ownership. Concurrent
operator edits cause a failure, not an overwrite. Private pre-update copies are
retained. The next configured plan therefore does not silently select old images.

A completed rollout still needs application acceptance: login, authenticated API,
browser/CDP, logical data, profiles and required tools. Failure does not automatically
roll back data or replay installation. Phase output distinguishes an applied
rollout with failed post-checks from a pre-install failure.

### Qualify an existing installation

Enrollment, backup launch, restore eligibility and upgrade compatibility are
separate checks. Do not copy a binding from another checkout, even for the same
namespace and PVCs. A successful setup does not authorize changing the private
installer configuration, installed packages or running images.

1. **Existing addon/bootstrap settings:** A normal installation can be enrolled
   and backed up as configured. If `plan` rejects bootstrap or addon replay,
   stop. The image-only upgrade requires explicit `HERMES_BOOTSTRAP_MODE=disabled`
   and empty `HERMES_ADDON_REQUIREMENTS`; it does not upgrade persistent addons.
   Do not delete requirements, change the bootstrap profile, or rerun the
   installer just to pass this check. Keeping the current install unchanged is
   supported. If an image-only conversion is intended, separately approve the
   exact private configuration changes (including their effect on future fresh
   installs), preserve the original answers/config privately, and qualify the
   change in a disposable installation before adopting it.
2. **Choose exact pins, without editing anything.** From this checkout run:

   ```bash
   ./maintenance.sh review-pins
   ```

   This prints all three proposed `IMAGE=publisher:version@sha256:…`
   assignments only after checking the configured versions' stable publisher
   releases and registry manifests. It never selects newer versions. A missing
   release or changed digest is a stop, not approval to use `--latest-stable`.
   For restore of a checkpoint from tag-only images, use
   `./maintenance.sh review-pins --restore` instead. This checks registry bytes,
   **not** release stability or checkpoint identity. Compare the repository,
   version and digest to evidence for the images at backup time; a current tag
   may have moved. For a multi-platform image, verify the recorded platform
   manifest is in the reviewed index. If that cannot be established, do not
   treat the recovery candidate as a verified pin or start restore.
3. **Apply only after review.** The checkout owner makes any separately approved
   changes to its existing private configuration and corresponding saved wizard
   answers. Review the diff privately: no namespace, PVC, credential or unrelated
   input changes. Do not edit the protected snapshot. Rerun the same
   `./maintenance.sh setup` command (including the approved `--kubeconfig` path
   when required). Confirm the namespace in both verification results. For an
   upgrade, `./maintenance.sh plan` now checks the selected versions and
   renders a plan without rollout. Review that plan and qualify the actual
   transition on an isolated installation before `./maintenance.sh upgrade PLAN`.
   For restore, check `./maintenance.sh list-backups` for the exact eligible
   checkpoint. Pin review never starts or authorizes a restore.

### Cold backup and listing

The backend freezes the recorded replica map, waits for writers to terminate,
mounts both claims read-only in a credential-free helper, captures sampled hashes
and creates a namespace-scoped Velero FSB backup. It requires exactly two Completed
Kopia records with matching helper/PVC identities and checks that the cold samples
did not change. It removes the helper and attempts to resume the original replicas
after a normal backup, including failure paths where the safety gates permit it. A completion seal is added only after successful resume. If helper
absence or safe resume cannot be established, writers remain stopped and private
recovery metadata identifies the interrupted operation.

The listing distinguishes namespace selection, completed filesystem volume records
and eligibility for this repository's recovery protocol. `eligibilityState: unverified` with `eligible: null` means the backend could not read required evidence; it does not mean the backup failed. The administrator checks worker access and Velero availability before repeating `./maintenance.sh list-backups`. Cluster-wide/scheduled
backups may select the namespace without being eligible. Unsealed, incomplete,
expired, foreign-instance or incompatible legacy backups are never silently
adopted. Listings do not claim application-level restore testing.

For a manual persistent-package change after backup/resume, use the
[addon update runbook](persistent-software.md#manual-addon-update-with-full-instance-rollback).
It separates the independent host recovery terminal from the runtime package shell
and explicitly accepts full-instance restore as rollback. Native image upgrades
still do not update addon packages.

### Restore and recovery limits

`restore EXACT_BACKUP_NAME --accept-data-loss` is destructive and loses writes
since that recovery point. It first validates the exact name, captures diagnostics
and creates a fresh **safety-only** checkpoint with writers stopped. This captures
both claims and resources even when the current image cannot start; it does not
require that failed application to resume. The checkpoint is unsealed for normal
eligibility and cannot be selected as a normal recovery point. Failed capture,
coverage, archive checks or helper cleanup prevent namespace deletion. The exact
selected good backup is rechecked, and unexpected restarted writers block deletion.
The worker then deletes the bound namespace, restores namespaced resources with Deployment replicas at zero,
excludes source PV manifests and uses Velero resource modifiers for fresh dynamic
PVC binding. PVR coverage, new identities and sampled hash/mode/owner equality
must pass before application replicas resume. No automatic destructive retry occurs.

The **backup** includes only the selected Namespace as a cluster-scoped resource,
plus that namespace's resources; source PV manifests are explicitly excluded.
Its downloaded native metadata archive is checked privately for foreign resources
and for the original Namespace identity, labels and annotations. The **restore**
must still allow the PV and PVC resource types. Velero gates FSB/PVR creation on
those filters and can
otherwise report a Completed resource restore with no volume restores. The exact
PVR coverage gate must not be weakened. See the upstream
[restore implementation](https://github.com/velero-io/velero/blob/v1.18.0/pkg/restore/restore.go).

Kopia samples are not a complete logical-data or application-recovery proof.
On a failure after deletion, preserve the safety backup and private stage records;
do not run the operation again blindly. Never delete retained backups just to
make a gate pass. Use normal Velero backup deletion, not direct CR/object deletion.

Successful restore reconciles image pins with the restored deployments and reports
new namespace/PVC identities. Verify the application and any non-image host
configuration, then explicitly reenroll the same checkout. A backup remains tied
to its original cluster, namespace and checkout lineage; it is not made foreign
merely because a successful restore replaced its PVC IDs. Arbitrary cross-cluster
migration or automatic namespace remapping is not offered by this operator CLI.

## Retained bootstrap archives

Maintenance seals `HERMES_MAINTENANCE_UPGRADE=true` internally with disabled
bootstrap and empty addon requirements. It neither creates, deletes nor replays
the existing bootstrap archive, even with Ansible enabled. Runtime SSH/Ansible
settings remain unchanged. Normal installation/bootstrap reconfiguration is a
separate explicit operation. Never delete a retained Secret to bypass planning.
See [bootstrap regression evidence](qa-bootstrap-retention.md) for the earlier
installer-only test and its limitations.

## Qualification and isolated rehearsal

Routine application patches need release review and targeted acceptance; they do
not automatically require a full data clone. New recovery machinery requires a
real disposable backup/restore test, not just mocked tests. Verify the exact final
repository entrypoints as the normal operator, including failure handling and an
unchanged second run. Distinguish code tests, live resource health, restored data
and human acceptance in the report.

For any actual-data rehearsal, budget both PVCs plus overhead and reserve. Prove
network denial with reachable positive controls before restoring credentials.
Never mount production PVCs read-write in a test environment. Quarantine copied
credentials, cron, plugins, hooks and outbound integrations before startup.
`HERMES_ISOLATED_TEST=true` omits managed ingress/policies and makes WebUI offline;
it does not establish isolation itself. Its preflight rejects existing managed
exposure, never prunes it. Prestage clean dependencies and prove offline startup
before restoring data. Synthetic tests may instead use normal online installation
on a separate disposable VM. Remove only recorded test resources after retaining
sanitized evidence; do not claim a manual earlier run validates later code.
