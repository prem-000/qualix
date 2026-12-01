# ADR P1-20: Sandbox Technology and Network Policy

- **Status:** Accepted
- **Date:** 2026-11-29
- **Context:** Running untrusted repository code, test suites, and analysis tools requires strict isolation matching Gate 4 of [sandbox-trust-boundary.svg](sandbox-trust-boundary.svg).
- **Decision:**
  1. Use **ephemeral Docker containers** (`DockerSandboxRunner` in `infrastructure/sandbox/runner.py` with `qag-sandbox:latest` and `seccomp-qag.json`) enforcing: `--user 10001:10001`, `--read-only` rootfs, `--tmpfs /tmp:rw,noexec,nosuid`, `--cap-drop ALL`, `--security-opt no-new-privileges:true`, `--memory`, `--cpus`, `--pids-limit`, and wall-clock timeout.
  2. **Network off by default (`--network none`):** Outbound network access is disabled unless `permissions.network == true` **and** explicit developer approval (`network_approved=True`) is recorded, restricted to `network_allowlist`.
  3. **Workspace staging:** Only files matching `task.scope` globs are staged via `stage_minimal_workspace()`, excluding `.env`, keys, and `.git`.
  4. **Local dev fallback:** Provide `LocalSubprocessSandboxRunner` strictly for local unit testing when a Docker daemon is unavailable, with clear `isolation_mode` labeling.
- **Consequences:** Production/CI execution requires Docker Engine; unapproved network or `workspace:write` requests fail closed with `SandboxSecurityError`.
