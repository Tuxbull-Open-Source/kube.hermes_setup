# Maintenance command flowcharts

These diagrams show the main paths through `maintenance.sh`. For prerequisites,
commands, and failure handling, see the [host maintenance guide](host-maintenance.md).
For initial setup and diagnostics, see the [installer script flowcharts](installer-flowcharts.md).

**Started is not completed.** `backup`, `upgrade`, and `restore` launch background
jobs on the host. Use `./maintenance.sh logs ID` with the ID returned by the command
(or the plan ID for an upgrade) to check progress.

## Choose a command

```mermaid
flowchart TD
  A["maintenance.sh: choose a command"]
  A --> B["status, list-backups, logs: read information"]
  A --> C["plan or render: prepare an upgrade without changing the cluster"]
  A --> D["backup, upgrade, restore: start a background job"]
  A --> E["restart: restart Hermes services"]
  A --> F["Show, rotate, or reconcile credentials"]
```

## Upgrade: plan first, then apply

`plan` checks the cluster and writes protected files on the host; it does not
apply anything. Review the exact images and use the plan ID when ready.

```mermaid
flowchart TD
  A["plan: check the target and prerequisites"] --> B["Select exact image versions and digests"]
  B --> C["Generate configuration without applying it"]
  C --> D["Return a plan ID for the operator to review"]
  D --> E["upgrade PLAN_ID: recheck the plan"]
  E --> F{"Do the safety checks pass?"}
  F -->|No| X["Stop before the upgrade"]
  F -->|Yes| G["Background job: take and verify a cold backup of both volumes"]
  G --> H["Roll out the approved images without replaying bootstrap or installing addons"]
  H --> I["Check images, credentials, and resources; save exact image pins"]
  I --> J["Operator checks login, API, and data"]
```

If a step fails, inspect `logs` before retrying. The script does not automatically
roll back data. A successful rollout is not the same as application acceptance.

## Backup: stop writers, save both volumes, resume

```mermaid
flowchart TD
  A["backup: check prerequisites and start the background job"] --> B["Stop Hermes services so no data is being written"]
  B --> C["Use Velero to back up both volumes and the instance resources"]
  C --> D["Check backup coverage and verify samples of the data"]
  D --> E["Remove the helper Pod and resume the original services"]
  E --> F["Mark the backup eligible after a successful resume"]
```

Backup requires downtime. If cleanup or resume cannot be confirmed safe, services
may remain stopped. Backup eligibility does not prove a successful application restore.

## Restore: save the current state, then recover the selected backup

`restore EXACT_BACKUP_NAME --accept-data-loss` replaces the instance. Writes made
after the selected backup are not included in the restored instance.

```mermaid
flowchart TD
  A["restore: select an exact backup and acknowledge data loss"] --> B["Check the backup and start the background job"]
  B --> C["Stop services and make a separate safety backup"]
  C --> D{"Do the safety checks pass?"}
  D -->|No| X["Stop before deleting the namespace"]
  D -->|Yes| E["Delete the existing namespace"]
  E --> F["Restore resources and data with services still stopped"]
  F --> G["Verify new volumes and samples of the restored data"]
  G --> H["Resume services and reconcile exact image pins"]
  H --> I["Operator checks Hermes and reenrolls the same checkout"]
```

A failed restore is not retried automatically. Check `logs` and preserve the
safety backup before deciding how to recover.
