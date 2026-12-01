# Security and Reliability

> QAG may inspect and execute untrusted code, so security is a foundational requirement.

Part of the [QAG documentation](../README.md). See also: [Backend](BACKEND.md) · [Agents](AGENTS.md) · [Integrations](INTEGRATIONS.md).

---

## 1. Threat Model (summary)

| Threat | Example | Primary control |
|---|---|---|
| Malicious or buggy project code | Generated code deletes files or exfiltrates data | Sandbox isolation |
| Prompt injection | Repo file tells an agent to ignore its scope | Treat content as data; approvals |
| Secret leakage | API keys in browser, logs, or uploads | Server-side secrets; secret scanning |
| Unauthorized access | User reads another project | Project-level authorization |
| Local service exposure | Another device reaches a developer's backend | Loopback-only bind; runtime-key authentication |
| Malicious tool/MCP output | Tool returns crafted instructions | Output validation; untrusted-by-default |
| Supply chain | Compromised dependency or MCP server | Version pinning; license and maintenance review |
| Data over-collection | Private chats or secrets uploaded | Data minimization; explicit consent |
| Tampering | Falsified evidence | Audit trail; independent auditor |

Keep this table updated and expand in `docs/security/`.

## 2. Required Controls

### Execution isolation
- Run generated project code in isolated containers or equivalent sandboxes.
- Restrict filesystem access to approved workspace mounts.
- Restrict network access and outbound destinations.
- Apply CPU, memory, process, and time limits.
- Run as a non-root user; drop unneeded capabilities.

### Secrets and credentials
- Never expose backend secrets or model API keys to the browser or extension UI.
- Use secure secret management; never commit secrets.
- Use short-lived, revocable credentials for the extension.
- For the public VS Code extension, keep runtime, profile, and optional model-provider credentials in VS Code SecretStorage; never put them in workspace settings or logs.
- The dashboard receives only a single-use sign-in ticket. The runtime key is used only by the extension for authenticated loopback requests.

### Local runtime and supply chain
- Bind extension-managed services to `127.0.0.1`; never expose them on `0.0.0.0` or a LAN interface.
- Bundle the backend and static dashboard with the extension. Provision Python dependencies only from the shipped hash-pinned lockfile, after explicit user approval, in VS Code extension storage.
- Do not install dependencies into a developer's project or execute project setup scripts during workspace discovery.
- Require Docker for local agent command execution. If the isolation prerequisite is unavailable, fail closed instead of silently running generated commands on the host.
- Keep the local SQLite database and runtime environment outside the opened workspace, in VS Code global storage.

### Permissions and approval
- Explicit permission for sensitive commands, dependency installation, and external network access.
- Review and approval for consequential code modifications.
- Least-privilege tool permissions per task.

### Validation and audit
- Validate tool inputs and outputs against schemas.
- Record agent actions and tool executions in an audit trail.
- Keep approvals and rework history.

### Access and transport
- Project-level authorization on every endpoint.
- Secure extension-to-backend authentication.
- Encrypt data in transit; protect stored artifacts.

### Privacy
- Do not collect private IDE chat content unless the user enables a supported integration.
- Minimize uploaded data; prefer metadata and summaries.
- Apply ignore rules and secret scanning before any upload.
- Obtain user consent before sending project data to a model provider.

### Prompt injection
- Repository files, docs, and tool output are untrusted data.
- Never let such content alter permissions, scope, or approval requirements.
- Separate instructions from data in prompts.

## 3. Sandbox Requirements

| Setting | Baseline |
|---|---|
| Filesystem | Read-only base image; workspace mounted with minimum access |
| Network | Disabled by default; allow-list when approved |
| Resources | CPU, memory, PID, and wall-clock limits |
| User | Non-root |
| Lifetime | Ephemeral; destroyed after run |
| Artifacts | Collected through a controlled output path |

Validate isolation in Phase 7 with deliberate escape and exfiltration tests.

### Trust Boundaries and Permission Gates

![Sandbox and Trust Boundary Diagram](architecture/sandbox-trust-boundary.svg)

Source diagram: [sandbox-trust-boundary.svg](architecture/sandbox-trust-boundary.svg).

## 4. Reliability Controls

- Idempotent event processing
- Task and project versioning
- Retry limits with backoff
- Durable task state
- Cancellation and recovery of interrupted executions
- File-change conflict detection
- Agent execution timeouts
- Evidence retention policies
- Explicit handling of stale or incomplete data

## 5. Vulnerability Reporting

> Replace with your real contact before public release.

Please report suspected vulnerabilities privately to `security@qag.dev` rather than opening a public issue. Include reproduction steps and affected components. We aim to acknowledge reports promptly and coordinate disclosure.

## 6. Security Checklist for Pull Requests

- [ ] No secrets or credentials in code, tests, or logs
- [ ] Inputs and outputs validated
- [ ] New tools declare minimum permissions and limits
- [ ] Authorization checked for new endpoints
- [ ] New data collection justified and documented
- [ ] Untrusted content is never treated as instructions
- [ ] Dependencies reviewed for license and maintenance
