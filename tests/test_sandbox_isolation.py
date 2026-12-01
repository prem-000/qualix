"""Sandbox Gate 4 isolation, resource caps, mount, and worker tests (P4-01, P4-02, P4-07)."""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from core.artifact_store import ProtectedArtifactStore
from core.contracts import AgentPermissions, ExecutionLimits
from core.contracts.scope import normalize_relative_path, resolve_within_workspace
from core.execution_worker import ExecutionJob, ExecutionResult, ExecutionWorker, RedisJobQueue
from infrastructure.sandbox import (
    SANDBOX_IMAGE,
    DockerSandboxRunner,
    SandboxPolicy,
    SandboxSecurityError,
    SubprocessSandboxRunner,
)
from infrastructure.sandbox.policy import stage_minimal_workspace

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_local_runtime_disables_unisolated_execution_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QAG_REQUIRE_DOCKER_SANDBOX", "1")
    monkeypatch.setattr(DockerSandboxRunner, "is_daemon_available", staticmethod(lambda: False))

    with pytest.raises(RuntimeError, match="requires Docker for isolated agent command execution"):
        ExecutionWorker(artifact_store=ProtectedArtifactStore(tmp_path / "protected"))


def test_docker_sandbox_policy_enforces_gate4_flags(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    art = tmp_path / "art"
    ws.mkdir()
    art.mkdir()

    policy = SandboxPolicy.from_agent_envelope(
        permissions=AgentPermissions(
            network=False, install_dependencies=False, filesystem="workspace:read"
        ),
        limits=ExecutionLimits(
            timeout_s=30, max_tool_calls=5, memory_mb=256, cpu_cores=0.5, max_pids=32
        ),
    )
    cmd = policy.build_docker_args(
        container_name="qag-test-1",
        workspace_mount_dir=ws,
        artifact_output_dir=art,
        command=["pytest", "-q"],
    )
    joined = " ".join(cmd)
    assert SANDBOX_IMAGE in cmd
    assert "--user 10001:10001" in joined
    assert "--read-only" in cmd
    assert "--cap-drop ALL" in joined
    assert "no-new-privileges:true" in joined
    assert "--network none" in joined
    assert "--memory 256m" in joined
    assert "--cpus 0.5" in joined
    assert "--pids-limit 32" in joined
    assert f"{ws.resolve()}:/workspace:ro" in cmd
    assert f"{art.resolve()}:/artifacts:rw" in cmd


def test_sandbox_rejects_unapproved_network_full_write_and_bad_mounts(tmp_path: Path) -> None:
    with pytest.raises(SandboxSecurityError):
        SandboxPolicy.from_agent_envelope(
            permissions=AgentPermissions(network=True),
            limits=ExecutionLimits(timeout_s=30, max_tool_calls=5),
            network_approved=False,
        )

    with pytest.raises(SandboxSecurityError):
        SandboxPolicy.from_agent_envelope(
            permissions=AgentPermissions(filesystem="workspace:write"),
            limits=ExecutionLimits(timeout_s=30, max_tool_calls=5),
        )

    ws = tmp_path / "ws"
    ws.mkdir()
    art_inside_ws = ws / "artifacts"
    art_inside_ws.mkdir()
    policy = SandboxPolicy()
    with pytest.raises(SandboxSecurityError):
        policy.validate_host_mounts(workspace_mount_dir=ws, artifact_output_dir=art_inside_ws)

    with pytest.raises(SandboxSecurityError):
        policy.validate_host_mounts(
            workspace_mount_dir=Path("/var/run/docker.sock"),
            artifact_output_dir=tmp_path / "art",
        )


def test_stage_minimal_workspace_filters_secrets_and_out_of_scope(tmp_path: Path) -> None:
    src = tmp_path / "repo"
    (src / "src").mkdir(parents=True)
    (src / "other").mkdir(parents=True)
    (src / ".git").mkdir(parents=True)
    (src / ".env").write_text("SECRET_KEY=topsecret", encoding="utf-8")
    (src / ".env.local").write_text("TOKEN=abc", encoding="utf-8")
    (src / ".git" / "config").write_text("[core]", encoding="utf-8")
    (src / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
    (src / "other" / "secret.py").write_text("y = 2\n", encoding="utf-8")

    staged = tmp_path / "staged"
    files = stage_minimal_workspace(
        source_workspace=src,
        staging_dir=staged,
        scope_globs=["src/**", ".env*"],
    )
    assert files == ["src/app.py"]
    assert (staged / "src" / "app.py").is_file()
    assert not (staged / ".env").exists()
    assert not (staged / ".env.local").exists()
    assert not (staged / ".git").exists()
    assert not (staged / "other").exists()


def test_path_escape_checks(tmp_path: Path) -> None:
    for bad in ["../secret.txt", "src/../../etc/passwd", "/etc/passwd", "C:\\Windows\\win.ini"]:
        with pytest.raises(ValueError):
            normalize_relative_path(bad)
        with pytest.raises(ValueError):
            resolve_within_workspace(tmp_path, bad)


def test_execution_worker_timeout_cancel_env_isolation_and_artifacts(tmp_path: Path) -> None:
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "src").mkdir()
    (ws / "src" / "ok.txt").write_text("hello", encoding="utf-8")
    store = ProtectedArtifactStore(tmp_path / "protected_store")
    worker = ExecutionWorker(artifact_store=store, runner=SubprocessSandboxRunner())

    os.environ["QAG_TEST_HOST_SECRET"] = "must-not-leak"
    try:
        job = ExecutionJob(
            project_id="proj-1",
            task_id="TASK-001",
            attempt=1,
            attempt_id="att_1",
            agent="testing",
            command=[
                sys.executable,
                "-c",
                (
                    "import os, pathlib; "
                    "assert 'QAG_TEST_HOST_SECRET' not in os.environ; "
                    "art = pathlib.Path(os.environ['QAG_SANDBOX_ARTIFACTS']); "
                    "(art / 'probe.txt').write_text('verified_output', encoding='utf-8')"
                ),
            ],
            workspace_dir=ws,
            scope=["src/**"],
            permissions=AgentPermissions(filesystem="workspace:read"),
            limits=ExecutionLimits(timeout_s=10, max_tool_calls=5),
        )
        worker.submit(job)
        res = worker.process_one(timeout_s=1.0)
        assert res is not None
        assert res.status == "completed"
        assert "probe.txt" in res.artifacts
        assert store.verify_integrity(
            res.artifacts["probe.txt"].artifact_ref,
            res.artifacts["probe.txt"].checksum_sha256,
        )
        assert store.read_text(res.artifacts["probe.txt"].artifact_ref) == "verified_output"
    finally:
        os.environ.pop("QAG_TEST_HOST_SECRET", None)

    timeout_job = ExecutionJob(
        project_id="proj-1",
        task_id="TASK-001",
        attempt=1,
        attempt_id="att_2",
        agent="testing",
        command=[sys.executable, "-c", "import time; time.sleep(5)"],
        workspace_dir=ws,
        scope=["src/**"],
        permissions=AgentPermissions(filesystem="workspace:read"),
        limits=ExecutionLimits(timeout_s=1, max_tool_calls=5),
    )
    timeout_res = worker.run_job(timeout_job)
    assert timeout_res.status == "timed_out"
    assert "_execution.log" in timeout_res.artifacts

    cancel_job = ExecutionJob(
        project_id="proj-1",
        task_id="TASK-001",
        attempt=1,
        attempt_id="att_3",
        agent="testing",
        command=[sys.executable, "-c", "import time; time.sleep(10)"],
        workspace_dir=ws,
        scope=["src/**"],
        permissions=AgentPermissions(filesystem="workspace:read"),
        limits=ExecutionLimits(timeout_s=15, max_tool_calls=5),
    )
    holder: dict[str, ExecutionResult] = {}

    def _run() -> None:
        holder["res"] = worker.run_job(cancel_job)

    t = threading.Thread(target=_run)
    t.start()
    time.sleep(0.25)
    assert worker.cancel(cancel_job.job_id) is True
    t.join(timeout=5)
    assert holder["res"].status == "cancelled"


def test_dockerfile_and_seccomp_enforce_gate4_controls() -> None:
    dockerfile = (REPO_ROOT / "infrastructure" / "sandbox" / "Dockerfile").read_text(
        encoding="utf-8"
    )
    assert "USER 10001:10001" in dockerfile
    assert "chmod a-s" in dockerfile
    assert "/workspace" in dockerfile and "/artifacts" in dockerfile
    for secret_word in ("SECRET_KEY", "API_KEY", "PASSWORD="):
        assert secret_word not in dockerfile

    seccomp = json.loads(
        (REPO_ROOT / "infrastructure" / "sandbox" / "seccomp-qag.json").read_text(
            encoding="utf-8"
        )
    )
    assert seccomp["defaultAction"] == "SCMP_ACT_ERRNO"
    allowed_syscalls = {
        name for group in seccomp["syscalls"] for name in group.get("names", [])
    }
    for blocked_net in ("socket", "connect", "bind", "listen", "accept"):
        assert blocked_net not in allowed_syscalls


def test_sandbox_enforces_no_network_no_host_access_artifact_only_and_memory_cap(
    tmp_path: Path,
) -> None:
    ws = tmp_path / "ws"
    (ws / "src").mkdir(parents=True)
    (ws / "other").mkdir(parents=True)
    (ws / "src" / "app.py").write_text("VALUE = 42\n", encoding="utf-8")
    (ws / ".env").write_text("SECRET=do-not-leak\n", encoding="utf-8")
    (ws / "other" / "private.py").write_text("PRIVATE = 1\n", encoding="utf-8")

    store_dir = tmp_path / "protected_store"
    store = ProtectedArtifactStore(store_dir)
    secret_art = store.store_text("protected_secret", filename="protected.txt")
    worker = ExecutionWorker(artifact_store=store, runner=SubprocessSandboxRunner())
    assert worker.seccomp_profile is not None and worker.seccomp_profile.is_file()

    # Probe workspace isolation, no-network env, host isolation, and artifact-path-only capture
    probe_code = (
        "import os, pathlib; "
        "assert os.environ['QAG_NETWORK_ENABLED'] == '0'; "
        "assert pathlib.Path.cwd() == pathlib.Path(os.environ['QAG_SANDBOX_WORKSPACE']); "
        "assert not pathlib.Path('.env').exists(); "
        "assert not pathlib.Path('other/private.py').exists(); "
        "assert pathlib.Path('src/app.py').is_file(); "
        f"assert pathlib.Path({str(secret_art.storage_path)!r}).parent != pathlib.Path.cwd(); "
        "pathlib.Path(os.environ['TMPDIR'], 'ephemeral.tmp').write_text("
        "'ignored', encoding='utf-8'); "
        "pathlib.Path(os.environ['QAG_SANDBOX_ARTIFACTS'], 'report.txt').write_text("
        "'ok', encoding='utf-8')"
    )
    res = worker.run_job(
        ExecutionJob(
            project_id="proj-1",
            task_id="TASK-007",
            attempt=1,
            attempt_id="att_7",
            agent="testing",
            command=[sys.executable, "-c", probe_code],
            workspace_dir=ws,
            scope=["src/**"],
            permissions=AgentPermissions(network=False, filesystem="workspace:read"),
            limits=ExecutionLimits(timeout_s=15, max_tool_calls=5, memory_mb=256, max_pids=16),
        )
    )
    assert res.status == "completed", res.stderr
    assert set(res.artifacts.keys()) == {"report.txt", "_execution.log"}
    assert store.verify_integrity(
        res.artifacts["report.txt"].artifact_ref,
        res.artifacts["report.txt"].checksum_sha256,
    )

    # Resource cap check: 64MB limit blocks a 160MB memory commit via Windows Job Object / rlimit
    mem_cmd = "buf = bytes([97]) * (160 * 1024 * 1024); print(len(buf))"
    mem_res = worker.run_job(
        ExecutionJob(
            project_id="proj-1",
            task_id="TASK-007",
            attempt=2,
            attempt_id="att_7b",
            agent="testing",
            command=[sys.executable, "-c", mem_cmd],
            workspace_dir=ws,
            scope=["src/**"],
            permissions=AgentPermissions(network=False, filesystem="workspace:read"),
            limits=ExecutionLimits(timeout_s=15, max_tool_calls=5, memory_mb=64, max_pids=8),
        )
    )
    assert mem_res.status == "failed"
    assert mem_res.exit_code != 0


def test_execution_worker_consumer_loop_and_redis_queue_roundtrip(tmp_path: Path) -> None:
    store = ProtectedArtifactStore(tmp_path / "store")
    worker = ExecutionWorker(artifact_store=store, runner=SubprocessSandboxRunner())

    class _FakeRedis:
        def __init__(self) -> None:
            self.items: list[str] = []

        def rpush(self, key: str, value: str) -> None:
            self.items.append(value)

        def blpop(self, keys: list[str], timeout: int = 1):
            if not self.items:
                return None
            return (keys[0], self.items.pop(0))

    rqueue = RedisJobQueue(client=_FakeRedis())
    job = ExecutionJob(
        project_id="proj-1",
        task_id="TASK-008",
        attempt=1,
        attempt_id="att_8",
        agent="testing",
        command=[sys.executable, "-c", "print('queued')"],
        workspace_dir=None,
        scope=["**"],
        permissions=AgentPermissions(filesystem="none"),
        limits=ExecutionLimits(timeout_s=10, max_tool_calls=3),
    )
    rqueue.enqueue(job)
    popped = rqueue.dequeue(timeout_s=1)
    assert popped is not None and popped.job_id == job.job_id
    assert popped.command == job.command

    worker.submit(job)
    worker.start_consumer(poll_timeout_s=0.02)
    try:
        deadline = time.monotonic() + 5.0
        while worker.get_result(job.job_id) is None and time.monotonic() < deadline:
            time.sleep(0.02)
        result = worker.get_result(job.job_id)
        assert result is not None
        assert result.status == "completed"
        assert "queued" in result.stdout
    finally:
        worker.stop_consumer()


def test_live_docker_sandbox_controls_when_daemon_running() -> None:
    if not DockerSandboxRunner.is_daemon_available():
        pytest.skip("Docker Engine daemon is not running in this environment")
    runner = DockerSandboxRunner()
    policy = SandboxPolicy(
        filesystem_mode="none",
        network_enabled=False,
        timeout_s=15,
        memory_mb=128,
        cpu_cores=0.5,
        max_pids=32,
        seccomp_profile=REPO_ROOT / "infrastructure" / "sandbox" / "seccomp-qag.json",
    )
    net_cmd = (
        "id -u && (touch /etc/should_fail 2>&1 || true) && "
        "python3 -c \"import socket; s=socket.socket(); s.settimeout(1); "
        "s.connect(('1.1.1.1', 80))\" 2>&1 || echo net_blocked"
    )
    res = runner.run(
        policy=policy,
        command=[net_cmd],
        workspace_dir=None,
        scope_globs=[],
    )
    assert "10001" in res.stdout
    assert "Read-only file system" in res.stdout or "Permission denied" in res.stdout
    assert "net_blocked" in res.stdout or "Network is unreachable" in res.stdout
