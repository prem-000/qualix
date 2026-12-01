# P1-15: Core Verification Tools — Adoption & Security Checklist

- **Date:** 2026-11-29
- **Status:** Completed
- **Related:** [ARCHITECTURE.md](../ARCHITECTURE.md), [sandbox-spike.md](../security/sandbox-spike.md)

## Adoption Matrix

| Tool | Role in QAG | License | Maintenance / Ecosystem | Sandbox & Security Notes | MVP Status |
|---|---|---|---|---|---|
| **Pytest** | Python unit/integration test runner | MIT | Mature, active (PyPA ecosystem) | Runs in `--network none`, `--read-only` rootfs with `/tmp` tmpfs; JUnit/JSON report written to `/artifacts` | **In MVP** ([pytest_adapter](../../integrations/pytest_adapter/adapter.py)) |
| **Vitest** | JS/TS unit & component test runner | MIT | Active (Vite ecosystem) | Runs offline with pre-installed `node_modules`; JSON reporter to `/artifacts` | **In MVP** ([vitest_adapter](../../integrations/vitest_adapter/adapter.py)) |
| **Playwright** | Headless browser E2E, DOM & screenshot capture | Apache-2.0 | Active (Microsoft) | Requires Chromium binary in sandbox image; `--network none` for local preview server; screenshots/traces hashed with SHA-256 | **In MVP** ([playwright_adapter](../../integrations/playwright_adapter/adapter.py)) |
| **Semgrep** | Static security & pattern analysis | LGPL-2.1 (OSS engine) | Active (Semgrep Inc.) | Must run with `--metrics=off` and local rule packs so no telemetry or code leaves `--network none` sandbox | **Phase 4+** |
| **Trivy** | Dependency & container vulnerability scanning | Apache-2.0 | Active (Aqua Security) | Requires pre-seeded offline vulnerability DB inside sandbox (`--skip-db-update`) when `--network none` | **Phase 4+** |
| **axe-core** | WCAG accessibility auditing | MPL-2.0 | Active (Deque Systems) | Injected via Playwright inside sandbox; zero external network calls | **Phase 4+** |
| **Storybook** | Isolated UI component visual rendering | MIT | Active (Chromatic/OSS) | Used with Playwright for visual regression & design intelligence checks | **Phase 5+** |
| **Lighthouse** | Performance, accessibility & SEO audits | Apache-2.0 | Active (Google) | Runs against local built preview in sandbox with `--network none` | **Phase 5+** |

## Security Gate Rules for All Tools

1. Every tool invocation goes through `ToolRegistry` and `ExecutionWorker` inside Gate 4 sandbox controls (`--user 10001:10001`, `--cap-drop ALL`, `--network none`).
2. Telemetry flags (`--metrics=off`, `--skip-db-update`) are mandatory for offline/air-gapped compliance.
3. All tool outputs are normalized into `NormalizedToolFinding` / `Evidence` with SHA-256 checksums in `ProtectedArtifactStore`.
