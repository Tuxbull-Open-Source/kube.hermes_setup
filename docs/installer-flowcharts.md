# Installer script flowcharts

The four diagrams cover the setup, installation, host enrollment, and diagnostics
entry points. For upgrade, backup, restore, and other day-two commands, see the
[maintenance command flowcharts](maintenance-flowcharts.md).

## `configure.sh`: prepare local settings

```mermaid
flowchart TD
  A["Use interactive answers or replay saved answers"] --> B["Resolve profile, components, and sign-in mode"]
  B --> C{"May the output directory be created or replaced?"}
  C -->|No| X["Stop without replacing the configuration"]
  C -->|Yes| D["Build the bootstrap files and write private local configuration"]
  D --> E{"Run the installer now?"}
  E -->|No or --no-install| F["Print the install command; no cluster changes"]
  E -->|Yes| G["Hand the generated configuration to install.sh"]
```

The wizard prepares Git-ignored files. `--no-install` keeps the work local.
Regenerating the configuration can replace local edits; review the output before
installing. See the [configuration guide](operations.md#bootstrap-agent-configuration).

## `install.sh`: apply the configuration to Kubernetes

```mermaid
flowchart TD
  A["Load the configuration and select the target namespace"] --> B["Resolve credentials and check settings"]
  B --> C["Prepare bootstrap files and check the manifest"]
  C --> D{"Do the preflight checks pass?"}
  D -->|No| X["Stop before applying resources"]
  D -->|Yes| E["Prepare the namespace and create or update Secrets"]
  E --> F["Apply base resources and recreate the initialization Job"]
  F --> G["Wait for the initialization Job to finish"]
  G --> H["Apply enabled workloads and restart unchanged deployments as needed"]
  H --> I["Wait for rollouts and print the summary"]
```

This script changes Kubernetes resources. The initialization Job runs before
the workload rollout so the persistent volumes are prepared first. Use
[`doctor.sh`](#doctorsh-check-an-existing-installation) afterward for diagnostics.

## `provision-host.sh`: enroll a checkout for host maintenance

Operators normally start with `./maintenance.sh setup`. It shows the target
namespace, prints an administrator command when host preparation is missing,
and calls the enrollment launcher below once the host is ready. It verifies
`status` and `list-backups` without starting a backup. See the
[fresh install walkthrough](fresh-install.md).

An administrator first installs the reviewed provisioner and stages the reviewed
source archive. The operator then runs the launcher from the intended checkout.

```mermaid
flowchart TD
  A["Operator supplies the full reviewed commit ID"] --> B["Check the checkout and the protected provisioner"]
  B --> C["Pass the enrollment request to the protected host helper"]
  C --> D["Check the reviewed source, saved settings, and live instance identity"]
  D --> E{"Do the enrollment checks pass?"}
  E -->|No| X["Stop and investigate before retrying"]
  E -->|Yes| F["Save and verify the host helper and checkout binding"]
  F --> G["The checkout is ready for host maintenance commands"]
```

Enrollment writes protected host files and reads cluster metadata. It does not
apply application resources or upgrade the running instance. See
[administrator provisioning](host-maintenance.md#administrator-provisioning-and-trust-boundary).

## `doctor.sh`: check an existing installation

```mermaid
flowchart TD
  A["Read the configuration and use the operator's kubectl context"] --> B["Check required tools, cluster access, and namespace"]
  B --> C{"Can the checks proceed?"}
  C -->|No| X["Report the problem and stop"]
  C -->|Yes| D["Check rollouts, sign-in settings, credentials, and internal services"]
  D --> E["Check runtime tools, browser access, external endpoints, and OAuth state"]
  E --> F["Report passed checks, warnings, and failures"]
```

Doctor performs diagnostics and active probes; it does not apply or repair
Kubernetes resources. Passing diagnostics does not replace an authenticated
application check. See [doctor diagnostics](operations.md#doctor-diagnostics).
