# Components at a glance

**Agent runs the core runtime. WebUI is for chat, Dashboard is for administration,
and Browserless provides a real Chromium browser for tools.** Ansible, uv, and
npm are tools, not Kubernetes services. Profiles supply context and defaults.

## How the components fit together

```mermaid
flowchart LR
  U["Operator or user"] --> I["Ingress when configured"]
  I --> W["WebUI: chat, optional"]
  I --> D["Dashboard: administration, optional"]
  W -->|Internal API when used| A["Agent: core runtime and API"]
  D -->|Internal API| A
  W -->|Browser tools via CDP| B["Browserless: Chromium, optional"]
  A -->|Browser tools via CDP| B
  D -->|Browser tools via CDP| B
  A --- P["Shared storage: Hermes home and workspace"]
  D --- P
  W --- P
  S["Bootstrap profile: starter settings and files"] -->|Seeds| J["Installer initialization Job"]
  J -->|Prepares files and tools| P
  P -.-> T["Persistent runtime profiles, uv and Python addons such as Ansible"]
  P -.-> N["Managed WebUI Node.js, npm and npx"]
```

Arrows show application access and setup paths. Plain lines represent shared
volume mounts; dotted arrows show what is stored there. The diagram shows a full
installation: optional components and
public routes can be absent. Browserless is internal and does not mount either
Hermes volume. WebUI also runs Agent code locally; it is **not** just a proxy for
all chat and tool execution. It receives a copy of the Agent source in its own
Pod when the Pod starts.

## What runs where?

| Component | Purpose | Where it runs or lives |
| --- | --- | --- |
| **Hermes Agent** | Runs the core assistant and exposes its gateway/API. | Required Deployment, from the Agent image. |
| **Hermes WebUI** | Provides the user-facing chat interface and runs Hermes tools. | Optional Deployment with its own image and a Pod-local copy of the Agent source. |
| **Hermes Dashboard** | Provides the operator interface for inspecting and configuring Hermes. | Optional Deployment using the Agent image; separate from WebUI. |
| **Browserless Chromium** | Gives Hermes browser tools a real browser over the Chrome DevTools Protocol (CDP). It is not the browser users use to open WebUI. | Optional internal Deployment and Service. |
| **Initialization Job** | Prepares persistent files, applies bootstrap content when enabled, and sets up the configured toolchain and addons. | Runs during installation, before enabled workloads roll out. It is not a permanent service. |
| **Bootstrap profiles** | Seed starting instructions, skills and workspace content; set defaults such as whether to enable Ansible or SSH. | Bundled templates used at setup. A **runtime profile** is persistent Hermes state, not another Deployment. |
| **uv and Python addons** | `uv` installs the configured Python and manages a separate environment for additional tools. | PVC-backed toolchain in `/opt/data/uv` and addons in `/opt/data/addon-venv`. The Agent application's own Python environment belongs to its image. |
| **Ansible** | Lets Hermes run playbooks against separately configured infrastructure. | Optional Python addon, with workspace files under `/workspace/ansible` when enabled. No separate Ansible service. |
| **Node.js, npm and npx** | Node.js runs JavaScript tools; npm installs packages and npx launches package commands. These support tooling such as the WebUI browser CLI. | Agent and Dashboard use the Agent image's Node. WebUI gets a managed Node runtime on `/opt/data/node`; project-local npm packages have a separate lifecycle. |
| **Ingress and authentication** | Routes HTTP traffic to configured endpoints. WebUI and Dashboard use local-password or external OIDC mode. | Kubernetes routes plus the ingress controller and, for external OIDC, a separately configured identity provider. |
| **Kubernetes Secrets** | Supply credentials such as the Agent API key and Browserless token. | Namespace resources, not values committed to Git. Some credentials also persist in runtime configuration, so protect the volumes and backups. |
| **Velero** | Provides backup and restore, including both persistent volumes. | Separate, operator-managed infrastructure; not installed by this repository. |

## What survives a Pod replacement?

| Storage | Examples |
| --- | --- |
| **`hermes-home` mounted at `/opt/data`** | Hermes settings, runtime profiles, skills, memories and session state, WebUI data, and the persistent toolchain. |
| **`hermes-workspace` mounted at `/workspace`** | Project files, working files, and the Ansible workspace when enabled. |
| **Container image or Pod-local storage** | Image-owned Agent software and the WebUI Pod's copied Agent source. Recreated from the configured images on Pod replacement. |

For details, see [PVCs and containers](pvc-and-containers.md), [persistent software](persistent-software.md),
[Ansible setup](ansible.md), and the [installer](installer-flowcharts.md) and
[maintenance flowcharts](maintenance-flowcharts.md).
