# P1-09: Sandbox Execution & Gate 4 Isolation Spike

- **Date:** 2026-11-29
- **Status:** Completed (Policy & Local Runner Verified; Live Docker Daemon Skipped on Host)
- **Sources exercised:**
  - [policy.py](../../infrastructure/sandbox/policy.py)
  - [runner.py](../../infrastructure/sandbox/runner.py)
  - [Dockerfile](../../infrastructure/sandbox/Dockerfile)
  - [seccomp-qag.json](../../infrastructure/sandbox/seccomp-qag.json)
  - [test_sandbox_isolation.py](../../tests/test_sandbox_isolation.py)
  - Diagram: [sandbox-trust-boundary.svg](../architecture/sandbox-trust-boundary.svg)

## 1. Objective

Verify all Gate 4 isolation controls before running untrusted code or verification tools:
- Non-root user (`10001:10001`)
- Read-only root filesystem (`--read-only`) + bounded `noexec,nosuid` `/tmp` tmpfs
- Dropped capabilities (`--cap-drop ALL`) and `no-new-privileges:true`
- Network disabled by default (`--network none`)
- CPU, memory, PID, and wall-clock timeout limits
- Minimal scoped workspace mount + SHA-256 artifact output

## 2. Observed Test Results

Executed `.venv\Scripts\pytest.exe -v tests/test_sandbox_isolation.py`:
- **5 passed, 1 skipped in 2.19s**:
  - `test_docker_sandbox_policy_enforces_gate4_flags`: **PASSED**
  - `test_sandbox_rejects_unapproved_network_full_write_and_bad_mounts`: **PASSED**
  - `test_stage_minimal_workspace_filters_secrets_and_out_of_scope`: **PASSED**
  - `test_path_escape_checks`: **PASSED**
  - `test_execution_worker_timeout_cancel_env_isolation_and_artifacts`: **PASSED**
  - `test_live_docker_sandbox_controls_when_daemon_running`: **SKIPPED** (Docker CLI `29.6.1` is installed, but the Docker Desktop Linux engine daemon pipe is not running on this Windows host).

## 3. Gate 4 Controls Summary

- `SandboxPolicy.from_agent_envelope()` rejects `network: true` without explicit `network_approved=True`, and rejects `workspace:write` without explicit `allow_full_workspace_write=True`.
- `stage_minimal_workspace()` copies only files matching `scope_globs` and excludes sensitive paths (`.env`, keys, `.git`).
- `ArtifactStore` computes SHA-256 checksums for all captured `/artifacts` outputs.
- **Note:** Run `test_live_docker_sandbox_controls_when_daemon_running` in CI (Linux runner with Docker Engine) or locally with Docker Desktop started before G1/G4 sign-off.
