# Fresh Hermes installation with Velero

Use this guide on a lab Kubernetes/K3s cluster that already has working Velero and no Hermes deployment. Installing Hermes and enabling host maintenance are separate. Do not copy another instance's configuration or enrollment.

## 1. Check the cluster and host

As the checkout owner, use the normal Kubernetes context you intend to deploy into:

```bash
kubectl config current-context
kubectl get nodes
kubectl get storageclass
kubectl -n velero get backupstoragelocations.velero.io
kubectl -n velero get daemonset node-agent
```

Use a dynamic filesystem StorageClass for both Hermes PVCs. For maintenance, use a supported pinned Velero server with a Ready Kopia node agent and choose an `Available` and writable BackupStorageLocation by name; the wizard and enrollment do not guess that name. If Velero is not in the `velero` namespace, substitute the deployed namespace and configure it accordingly. See [the full maintenance prerequisites](host-maintenance.md#prerequisites-and-boundaries).

The install machine needs Git, Bash, kubectl, Python 3, OpenSSL, GNU tar/gzip and coreutils. For host maintenance, run from a Linux host with independent access, systemd, sudo, the Velero CLI, Python with PyYAML and a protected kubeconfig supplied by the administrator. The kubeconfig must access the same cluster and permit the maintenance operations you intend to use. It stays outside Git. Existing sudo policy must allow the reviewed tools; the installer does not change it.

If you want browser access, provide reachable hostnames and an Ingress controller and configure TLS/authentication before exposing the UI. Otherwise disable Dashboard/WebUI in the wizard if you do not need them; an Ingress controller is not required just to run Agent. Velero alone does not provide storage provisioning, DNS, ingress, or credentials.

## 2. Configure and install Hermes

Choose a new namespace and a separate checkout for this instance. Use a reviewed revision that includes `maintenance.sh setup`; this example follows `main`, not an older release tag.

```bash
git clone https://github.com/Tuxbull-Open-Source/kube.hermes_setup.git kube.hermes_setup.lab
cd kube.hermes_setup.lab
git rev-parse HEAD
./maintenance.sh check-release
./configure.sh --no-install
```

`check-release` is read-only. `main` can already contain the latest published release plus newer installer changes; do not downgrade it automatically. Review `current_config/hermes.env` privately before running the installer. Use your new namespace and StorageClass. Set `HERMES_VELERO_NAMESPACE` and `HERMES_VELERO_STORAGE_LOCATION` to the names verified above (the storage location may be omitted for an install that will not use host maintenance). Keep wizard answers and generated configuration out of Git. Do not add the root-only kubeconfig to the ordinary operator's shell merely to run the installer.

```bash
./install.sh && ./doctor.sh
```

Check that the enabled Deployments are Ready and both PVCs are Bound. If UI access is enabled, verify login and a test request separately; Pod readiness does not establish authentication or model access.

## 3. Enable backup and restore for this checkout

Still as the checkout owner, run setup with the existing protected kubeconfig path supplied by your administrator. Replace the example path; omit the flag if the checkout's authoritative configuration already names that protected kubeconfig.

```bash
./maintenance.sh setup --kubeconfig /protected/existing/kubeconfig
```

If setup prints **Host preparation is missing**, confirm the namespace and full Git revision shown. Give the printed command to the host administrator. They must review the exact upstream revision and the command before running it on the maintenance host. The command fetches the reviewed commit from the canonical upstream into root-only staging, installs the v3 provisioner without replacing older helpers, and stages the commit. It never trusts root execution of files from the operator's checkout.

After the administrator command succeeds, rerun the same `setup` command as the checkout owner. It enrolls this checkout, then runs `status` and `list-backups`. Both must identify your new namespace. **Workload status only** is not a successful maintenance check. Setup never triggers a backup, restore, or Pod restart. If you update this checkout later, run setup again to align its reviewed source and binding.

## 4. Take and verify the first backup

Run this only in a window where your new instance can briefly stop:

```bash
./maintenance.sh backup
./maintenance.sh logs OPERATION_ID
./maintenance.sh list-backups
```

Replace `OPERATION_ID` with the ID reported on launch. “Started” is not “completed.” Check that the backup sealed, both PVC volume backups completed, and original workloads resumed. A review of restore eligibility is not a restore test. A restore replaces the enrolled instance and discards writes after the selected point; see [the recovery guide](host-maintenance.md#operator-commands) before attempting it.
