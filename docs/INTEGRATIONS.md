# Integrations

> How QAG connects to external tools, models, IDE interfaces, and repositories.

Part of the [QAG documentation](../README.md). See also: [Agents](AGENTS.md) · [Backend](BACKEND.md) · [Security](SECURITY.md).

---

## 1. Strategy

Use existing projects as **dependencies, tools, and references**. Do not copy whole repositories into QAG without a specific reason.

Prefer integration methods in this order:

1. **Package or library** for in-process capabilities.
2. **CLI adapters** for established local developer tools.
3. **SDK/API** for external services.
4. **MCP** for reusable tool capabilities exposed through a standard interface.
5. **Isolated services** when security, language, or runtime needs justify separation.

MCP is an option, not a requirement. Every integration is exposed through the **Unified Tool Registry**.

## 2. Unified Tool Registry

Agents never call tools directly. They request a tool by name from the registry, which validates inputs, enforces permissions, runs the tool (usually in the sandbox), normalizes output, and records an audit entry.

```mermaid
flowchart LR
    AG["Agent"] --> REG["Tool Registry"]
    REG --> VAL["Input validation + permission check"]
    VAL --> ADP{"Adapter type"}
    ADP --> CLI["CLI adapter"]
    ADP --> SDK["SDK / API adapter"]
    ADP --> MCP["MCP client"]
    CLI --> SB["Sandbox"]
    SDK --> OUT["Normalize output"]
    MCP --> OUT
    SB --> OUT
    OUT --> AUD["Audit log + Evidence"]
```

### Tool definition (illustrative)

```json
{
  "name": "scan.semgrep",
  "version": "1.0.0",
  "adapter": "cli",
  "description": "Run Semgrep static analysis on the workspace",
  "input_schema": { "paths": "string[]", "ruleset": "string" },
  "output_schema": "NormalizedFindings",
  "permissions": { "network": false, "filesystem": "workspace:read" },
  "limits": { "timeout_s": 300, "memory_mb": 1024 },
  "requires_approval": false
}
```

### Normalized findings

All scanners and test tools map output to a common shape so agents, the verifier, and the UI treat them alike:

```json
{
  "tool": "semgrep",
  "severity": "high",
  "category": "security",
  "message": "Possible SQL injection",
  "file": "apps/api/projects/queries.py",
  "line": 42,
  "evidence_ref": "artifact:run-991",
  "reproducible": true
}
```

## 3. Tool Catalog

| Tool | Purpose | Preferred integration | Used by | MVP |
|---|---|---|---|---|
| Playwright | Browser automation, E2E, screenshots | Library / CLI | Runtime, Design agents | Yes |
| Pytest | Python tests | CLI | Testing Agent | Yes |
| Vitest | JS/TS tests | CLI | Testing Agent | Yes |
| Semgrep | Static and security analysis | CLI | Security Agent | Later |
| Trivy | Dependency/container/config scanning | CLI | Security Agent | Later |
| axe-core | Accessibility checks | Library (with Playwright) | Accessibility Agent | Later |
| Storybook | Component isolation and testing | CLI | Component Intelligence | Later |
| Lighthouse | Performance and web quality audits | CLI | Runtime, Design agents | Later |

Confirm the best method (CLI, SDK, API, or MCP) for each tool during Phase 1.

## 4. Repository References

Verify **current release status, license, maintenance, security, and compatibility** before adopting any of these.

| Area | Repository / doc | Use |
|---|---|---|
| UI | https://github.com/shadcn-ui/ui | Accessible components |
| Animation | https://github.com/motiondivision/motion | React transitions |
| Graph | https://github.com/xyflow/xyflow | Agent visualization |
| Styling | https://github.com/tailwindlabs/tailwindcss | Responsive styling |
| IDE | https://github.com/microsoft/vscode-extension-samples | Extension patterns |
| Orchestration | https://github.com/langchain-ai/langgraph | Stateful workflow candidate |
| Backend | https://github.com/fastapi/fastapi | API framework |
| Antigravity | https://antigravity.google/docs/cli/acp | Investigate ACP |
| Testing | https://github.com/microsoft/playwright | Browser automation |
| Testing | https://github.com/vitest-dev/vitest | JS/TS tests |
| Testing | https://github.com/pytest-dev/pytest | Python tests |
| Security | https://github.com/semgrep/semgrep | Static analysis |
| Security | https://github.com/aquasecurity/trivy | Vulnerability scanning |
| Accessibility | https://github.com/dequelabs/axe-core | Accessibility checks |
| Components | https://github.com/storybookjs/storybook | Component testing |
| Performance | https://github.com/GoogleChrome/lighthouse | Audits |

### Adoption checklist

- [ ] License is compatible with QAG's chosen license
- [ ] Actively maintained (recent releases and issue activity)
- [ ] No unresolved critical vulnerabilities
- [ ] Works on target platforms
- [ ] Integration method chosen and justified
- [ ] Recorded in `docs/integrations/<tool>.md`

## 5. Model Providers

| Provider | Access method | Notes |
|---|---|---|
| Gemini | Supported API/SDK | Validate auth, limits, pricing |
| Claude | Supported API/SDK | Validate auth, limits, pricing |
| OpenAI models | Supported API/SDK | Validate auth, limits, pricing |
| Local models | Local runtime | Validate hardware and quality |

All providers sit behind one provider interface in the model router. Do not assume an IDE subscription grants API access. Use supported APIs, SDKs, CLIs, or user-configured credentials, and require user consent before sending project data to a provider.

## 6. IDE Integrations

| Target | Approach | Status |
|---|---|---|
| VS Code | Extension API, file watchers, Git | Primary |
| Antigravity (workspace) | Supported IDE APIs and monitoring | To validate |
| Antigravity (agent) | Documented CLI and ACP | To validate |

ACP validation checklist:

- [ ] Session creation
- [ ] Session resumption
- [ ] Permission handling
- [ ] Event streaming
- [ ] Compatibility with existing IDE chats (do not assume)

Do **not** rely on undocumented access to private chat sessions.

## 7. MCP Integrations

Use MCP where a reusable capability already exists behind a standard interface.

- Run MCP servers with the same sandboxing and permission rules as other tools.
- Treat MCP tool output as untrusted data.
- Pin server versions and review their permissions.
- Wrap each MCP tool in a registry definition so agents see no difference.

See [Sandbox and Trust Boundary Diagram](architecture/sandbox-trust-boundary.svg) for where permissions and schema validation apply.

## 8. Adding an Integration

1. Document the need and evaluate against the [adoption checklist](#adoption-checklist).
2. Choose the integration method using the [strategy](#1-strategy).
3. Write an adapter under `integrations/<name>/`.
4. Define input and output schemas and normalize results.
5. Declare permissions, limits, and approval requirements.
6. Register it in the tool registry.
7. Add tests, including failure, timeout, and malformed-output cases.
8. Document it in `docs/integrations/`.

## 9. Open Validation Items

- Exact Antigravity extension and ACP capabilities.
- Whether supported interfaces expose agent session events.
- Provider API availability, limits, and pricing.
- Best integration method per tool.
- Repository maintenance, releases, and licenses.
