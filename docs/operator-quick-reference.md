# Operator guide: install, update, back up, restore

Run commands as the checkout owner, from the checkout for **one instance**, on a host you can still access when Hermes is offline. Use the CLI from the revision you intend to run. Keep credentials, private configuration and logs out of tickets and Git. The administrator, not the installer, decides which protected worker kubeconfig is authorized.

## Install a new instance

Follow the [fresh-install walkthrough](fresh-install.md) for cluster, storage, ingress and Velero prerequisites. In a new instance checkout, check the Kubernetes context and choose the intended namespace. Do **not** run this workflow over an existing installation to fix a maintenance error.

```bash
kubectl config current-context
./configure.sh --no-install
```

Review the generated settings privately. If the context, namespace, StorageClass or exposure is wrong, correct it before installing. Then run:

```bash
./install.sh && ./doctor.sh
```

**Success:** both instance PVCs are Bound and all enabled components are Ready. For an exposed UI, check the intended authentication path separately. If installation fails after creating resources, inspect the reported stage and resource before retrying; failure does not mean nothing changed.

### Register the checkout for maintenance

Use this step after installation, or when an existing checkout reports that it is not enrolled. With an approved worker kubeconfig already set in the **checkout configuration**, run `./maintenance.sh setup`. Otherwise replace `PROTECTED_PATH` below with the existing absolute path supplied by the administrator (not the credential contents):

```bash
./maintenance.sh setup --kubeconfig PROTECTED_PATH
```

If setup prints a host-preparation command, have the administrator review and run that exact command. Then repeat the same setup command as the checkout owner. Do not copy another checkout's binding. Verify `./maintenance.sh status` and `./maintenance.sh list-backups` both identify the intended instance. An empty listing for a new checkout is not an error and does not establish a recovery point.

## Update the runtime images

Updating installer code is not an image rollout. If you have switched the checkout to a reviewed installer revision, refresh its enrollment as above. For existing tag-only images, bootstrap or addon settings, first follow [qualifying an existing installation](host-maintenance.md#qualify-an-existing-installation); do not clear requirements just to make validation pass.

```bash
./maintenance.sh status
./maintenance.sh plan --latest-stable
```

Use the returned plan ID instead of `PLAN_ID` below. Review the resolved versions, immutable digests, namespace and recovery prerequisites. A stable release is not proof of compatibility. A plain `./maintenance.sh plan` reviews the configured pins instead. **Stop if the target or plan differs from the intended change.**

```bash
./maintenance.sh logs PLAN_ID
```

Only after review and in the approved interruption window:

```bash
./maintenance.sh upgrade PLAN_ID
```

Follow the returned operation ID with `./maintenance.sh logs OPERATION_ID`. The upgrade worker performs its own cold backup before applying the pinned installer. **Success:** the worker finishes, the expected images are running, `./doctor.sh` passes the relevant checks, and enabled UI/API/browser paths work. A post-check failure can mean new images are already live; inspect the operation instead of launching a second upgrade. Persistent addon packages are a [separate procedure](persistent-software.md#manual-addon-update-with-full-instance-rollback).

## Back up the instance

Check `./maintenance.sh status` for the intended namespace and choose a window where writers can stop. Then run:

```bash
./maintenance.sh backup
```

The returned **operation ID** proves launch, not completion. Substitute it below:

```bash
./maintenance.sh logs OPERATION_ID
./maintenance.sh list-backups
```

**Success:** the backup is sealed, both home and workspace volume backups completed, and original replicas resumed. Record the **exact eligible backup name** from the listing, distinct from the operation ID. If eligibility is unverified, ask the administrator to check worker and Velero access. Do not treat unverified as eligible. See [cold backup and listing](host-maintenance.md#cold-backup-and-listing).

## Restore an instance

**Destructive:** restore replaces the enrolled namespace and loses writes after the chosen backup. It is not a routine backup check. Before authorizing it, confirm independent host access, the checkout, the namespace, the recovery time, and the exact eligible backup name:

```bash
./maintenance.sh status
./maintenance.sh list-backups
```

Only for the authorized recovery, replace `EXACT_BACKUP_NAME` with that name, not a plan ID, operation ID or safety-only checkpoint:

```bash
./maintenance.sh restore EXACT_BACKUP_NAME --accept-data-loss
```

Follow `./maintenance.sh logs OPERATION_ID` using the returned ID. **Success:** both restored volumes pass the worker checks, the intended replicas resume, and the enabled application paths and expected data are verified. A restore error can leave writers stopped **even before namespace deletion**. Do not rerun restore or start writers blindly. Give the administrator the operation ID and last reported stage; use the protected restore-state and safety receipts to establish what actually happened. See [restore and recovery limits](host-maintenance.md#restore-and-recovery-limits).
