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

First, choose the kubeconfig the host worker will use. This is separate from the
operator's interactive `kubectl` context. Setup does not create a kubeconfig or
copy one to a fixed location.

- **Single-node K3s lab:** An administrator may explicitly approve the existing
  `/etc/rancher/k3s/k3s.yaml`. This grants **cluster-admin** access; it is not a
  least-privilege credential. No copy is needed.
- **Other clusters or a narrower credential:** Have the administrator provide
  the absolute path to the root-owned, root-readable maintenance kubeconfig on
  the host. It must have the Kubernetes and Velero permissions needed for the
  operations you will run.

The checkout owner runs the first command. The administrator substitutes the approved path for `PROTECTED_PATH` and runs the second. Confirm that both return the same
`kube-system` namespace UID. A mismatch means the operator and worker target
different clusters; stop before enrollment.

```bash
kubectl get namespace kube-system -o jsonpath='{.metadata.uid}{"\n"}'
sudo kubectl --kubeconfig PROTECTED_PATH \
  get namespace kube-system -o jsonpath='{.metadata.uid}{"\n"}'
```

As the checkout owner, run setup with the approved path. Substitute that path for `PROTECTED_PATH`. Omit the option only
if `KUBECONFIG` is already set in the checkout configuration (setting it only
in your shell does not count).

```bash
./maintenance.sh setup --kubeconfig PROTECTED_PATH
```

If setup prints **Host preparation is missing**, confirm the namespace and full Git revision shown. Give the printed command to the host administrator. They must review the exact upstream revision and the command before running it on the maintenance host. The command fetches the reviewed commit from the canonical upstream into root-only staging, installs the v3 provisioner without replacing older helpers, and stages the commit. It never trusts root execution of files from the operator's checkout.

After the administrator command succeeds, rerun the same `setup` command as the checkout owner. It enrolls this checkout, then runs `status` and `list-backups`. Both must identify your new namespace. **Workload status only** is not a successful maintenance check. Setup never triggers a backup, restore, or Pod restart. If you update this checkout later, run setup again to align its reviewed source and binding.

If the provisioner reports an unspecified missing file, this is **not** proof the revision is absent. The administrator command stops if the revision directory already exists. In that case the administrator checks its review receipt, the approved credential and protected paths; do not stage again or substitute an interactive credential. If enrollment succeeded but a check failed, use the verification command named in the error. After correcting a failed status check, also run `./maintenance.sh list-backups`.

When you supply `--kubeconfig`, enrollment saves the path in the root-owned
checkout binding, not in `current_config/hermes.env`. Subsequent backup and
restore operations use that binding without a flag. Pass the approved path
again if you rerun setup without setting it in the checkout configuration.

## 4. Take and verify the first backup

Run this only in a window where your new instance can briefly stop:

```bash
./maintenance.sh backup
./maintenance.sh logs OPERATION_ID
./maintenance.sh list-backups
```

Replace `OPERATION_ID` with the ID reported on launch. “Started” is not “completed.” Check that the backup sealed, both PVC volume backups completed, and original workloads resumed. A review of restore eligibility is not a restore test. A restore replaces the enrolled instance and discards writes after the selected point; see [the recovery guide](host-maintenance.md#operator-commands) before attempting it.

For live progress, copy the printed `watch` command (it refreshes every five
seconds). Press Ctrl-C to stop watching; the backup keeps running independently.
If `watch` is unavailable or sudo prompts, run the one-shot `logs` command above.
