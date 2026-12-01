# Quality Assurance Guardian for VS Code

QAG runs its backend locally by default. The extension bundles the backend source and static dashboard, then provisions a Python environment, SQLite database, and credentials under VS Code's extension storage. It does not require the developer to clone this repository or install anything into the opened project.

## Requirements and first run

- Microsoft VS Code 1.85 or newer.
- Python 3.11 or newer. QAG checks `py -3.11` and then `python` on Windows, or `python3` and then `python` elsewhere. Set `qag.pythonPath` to a specific interpreter if discovery is ambiguous.
- Network access on first setup to download the hash-pinned Python packages. QAG asks before installing them into its extension-managed virtual environment; declining leaves the runtime stopped.
- Docker is optional for startup and dashboard use, but required for isolated agent command execution. Without Docker, QAG refuses agent command execution rather than running project commands on the host.
- A Gemini API key is optional for model-assisted planning. Use **QAG: Configure Gemini API Key** to enter it; the key is stored in VS Code SecretStorage and passed only to the local backend. It is not written to workspace settings or logs.

Node.js is not needed to install or run the extension. Project-specific tools such as Node.js, Java, or additional Python packages remain the developer's responsibility and are never installed or invoked automatically by QAG.

On opening a workspace, QAG discovers its project type from known root manifests, starts or attaches to the local backend, checks database and orchestrator readiness, bootstraps a local profile, and connects the workspace. It does not execute workspace scripts during discovery. The local database and Python environment live in VS Code global storage, outside the project.

## Commands

- **QAG: Start Runtime** — start or attach to the local backend.
- **QAG: Stop Runtime** — stop the backend and workspace monitoring.
- **QAG: Restart Runtime** — restart and reconnect the current workspace.
- **QAG: Runtime Status** — check backend, database, orchestrator, and agent readiness.
- **QAG: Connect Workspace** — connect the current project.
- **QAG: Open Dashboard** — open the local dashboard with a single-use sign-in handoff.
- **QAG: Configure Gemini API Key** — securely configure optional model-assisted planning.
- **QAG: Disconnect Workspace** — stop monitoring and remove stored authentication credentials.
- **QAG: Show Master Plan**, **QAG: Refresh Plan & Findings**, and **QAG: Review Proposed Patch** — use the existing planning and review workflows.

The local service binds only to `127.0.0.1`. Runtime requests use a random key in SecretStorage, dashboard authentication uses a single-use ticket, and the extension does not expose the local service to the network. Project changes remain local unless the developer uses an explicitly configured model provider or approves a data-collection action.

## Remote backend mode

To connect to a separately managed QAG backend, set `qag.runtime.mode` to `remote`, configure `qag.serverUrl` and `qag.projectId`, and sign in with the existing authentication flow. Remote mode remains independent of the extension-managed local runtime.

## Diagnostics

Activation, runtime, and command diagnostics are available in the **QAG** Output Channel. The extension redacts common credential formats; do not include secret values in bug reports. For Extension Host startup diagnostics, use **Developer: Show Logs...** and select **Extension Host**.

## Maintainer packaging

The release VSIX includes the extension, backend/runtime assets, dependency lock, static dashboard, and icon. From the repository root, build and verify it with:

```bash
npm run package:vsix -w apps/extension
```

This maintainer command builds the static dashboard and prepares the bundled runtime before creating and inspecting the VSIX. A Marketplace release should be tested in a clean VS Code installation with a fresh extension storage directory.
