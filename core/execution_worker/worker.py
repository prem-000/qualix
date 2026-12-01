"""Execution Worker / Supervisor: queue consumer, sandbox caps, cancel, artifacts (P4-02)."""

from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.artifact_store import ProtectedArtifactStore, StoredArtifact
from core.contracts import AgentPermissions, ExecutionLimits
from core.contracts.helpers import new_entity_id
from infrastructure.sandbox import (
    DockerSandboxRunner,
    SandboxPolicy,
    SandboxRunner,
    SubprocessSandboxRunner,
)

DEFAULT_SECCOMP_PROFILE = (
    Path(__file__).resolve().parents[2] / "infrastructure" / "sandbox" / "seccomp-qag.json"
)
_UNSET: Any = object()


@dataclass(frozen=True)
class ExecutionJob:
    project_id: str
    task_id: str
    attempt: int
    attempt_id: str
    agent: str
    command: list[str]
    workspace_dir: Path | None
    scope: list[str]
    permissions: AgentPermissions
    limits: ExecutionLimits
    job_id: str = field(default_factory=lambda: new_entity_id("job"))
    network_approved: bool = False
    allow_full_workspace_write: bool = False
    env_allowlist: dict[str, str] = field(default_factory=dict)


@dataclass
class ExecutionResult:
    job_id: str
    status: str  # "completed" | "failed" | "timed_out" | "cancelled"
    exit_code: int | None
    stdout: str
    stderr: str
    duration_ms: int
    artifacts: dict[str, StoredArtifact]
    isolation_mode: str


class JobQueue(ABC):
    """Queue abstraction decoupling API/Scheduler from ExecutionWorker (ADR P1-19 topology)."""

    @abstractmethod
    def enqueue(self, job: ExecutionJob) -> None:
        """Push a job onto the execution queue."""

    @abstractmethod
    def dequeue(self, timeout_s: float = 0.1) -> ExecutionJob | None:
        """Pop the next job if available, else return None."""


class InMemoryJobQueue(JobQueue):
    """Thread-safe in-process JobQueue for tests and single-process MVP runs."""

    def __init__(self) -> None:
        self._q: queue.Queue[ExecutionJob] = queue.Queue()

    def enqueue(self, job: ExecutionJob) -> None:
        self._q.put(job)

    def dequeue(self, timeout_s: float = 0.1) -> ExecutionJob | None:
        try:
            return self._q.get(timeout=timeout_s)
        except queue.Empty:
            return None


class RedisJobQueue(JobQueue):
    """Redis list-backed JobQueue per docs/architecture/deployment.svg."""

    def __init__(
        self,
        redis_url: str = "redis://localhost:6379/0",
        key: str = "qag:execution_jobs",
        *,
        client: Any = None,
    ) -> None:
        if client is not None:
            self._client: Any = client
        else:
            import redis  # type: ignore[import-not-found]

            self._client = redis.Redis.from_url(redis_url, decode_responses=True)
        self._key = key

    def enqueue(self, job: ExecutionJob) -> None:
        payload = {
            "job_id": job.job_id,
            "project_id": job.project_id,
            "task_id": job.task_id,
            "attempt": job.attempt,
            "attempt_id": job.attempt_id,
            "agent": job.agent,
            "command": job.command,
            "workspace_dir": str(job.workspace_dir) if job.workspace_dir else None,
            "scope": job.scope,
            "permissions": job.permissions.model_dump(mode="json"),
            "limits": job.limits.model_dump(mode="json"),
            "network_approved": job.network_approved,
            "allow_full_workspace_write": job.allow_full_workspace_write,
            "env_allowlist": job.env_allowlist,
        }
        self._client.rpush(self._key, json.dumps(payload))

    def dequeue(self, timeout_s: float = 0.1) -> ExecutionJob | None:
        raw = self._client.blpop([self._key], timeout=max(1, int(timeout_s)))
        if not raw:
            return None
        _, body = raw
        data: dict[str, Any] = json.loads(body)
        return ExecutionJob(
            job_id=data["job_id"],
            project_id=data["project_id"],
            task_id=data["task_id"],
            attempt=data["attempt"],
            attempt_id=data["attempt_id"],
            agent=data["agent"],
            command=data["command"],
            workspace_dir=Path(data["workspace_dir"]) if data["workspace_dir"] else None,
            scope=data["scope"],
            permissions=AgentPermissions.model_validate(data["permissions"]),
            limits=ExecutionLimits.model_validate(data["limits"]),
            network_approved=bool(data.get("network_approved", False)),
            allow_full_workspace_write=bool(data.get("allow_full_workspace_write", False)),
            env_allowlist=dict(data.get("env_allowlist", {})),
        )


class ExecutionWorker:
    """Consumes jobs, enforces sandbox resource caps, supports cancel, stores artifacts."""

    def __init__(
        self,
        *,
        artifact_store: ProtectedArtifactStore,
        runner: SandboxRunner | None = None,
        job_queue: JobQueue | None = None,
        sandbox_image: str = "qag-sandbox:latest",
        seccomp_profile: Path | None = _UNSET,
    ) -> None:
        self.artifact_store = artifact_store
        if runner is not None:
            self.runner = runner
        elif DockerSandboxRunner.is_daemon_available():
            self.runner = DockerSandboxRunner()
        elif os.environ.get("QAG_REQUIRE_DOCKER_SANDBOX") == "1":
            raise RuntimeError(
                "The local QAG runtime requires Docker for isolated agent command execution; "
                "the unisolated subprocess fallback is disabled."
            )
        else:
            self.runner = SubprocessSandboxRunner()
        self.job_queue: JobQueue = job_queue or InMemoryJobQueue()
        self.sandbox_image = sandbox_image
        if seccomp_profile is _UNSET:
            self.seccomp_profile: Path | None = (
                DEFAULT_SECCOMP_PROFILE if DEFAULT_SECCOMP_PROFILE.is_file() else None
            )
        else:
            self.seccomp_profile = seccomp_profile
        self._lock = threading.Lock()
        self._results: dict[str, ExecutionResult] = {}
        self._consumer_stop = threading.Event()
        self._consumer_thread: threading.Thread | None = None

    def submit(self, job: ExecutionJob) -> str:
        """Enqueue a job and return its job_id."""
        self.job_queue.enqueue(job)
        return job.job_id

    def run_job(self, job: ExecutionJob) -> ExecutionResult:
        """Execute a single ExecutionJob with full Gate 4 policy & artifact ingestion."""
        policy = SandboxPolicy.from_agent_envelope(
            permissions=job.permissions,
            limits=job.limits,
            image=self.sandbox_image,
            network_approved=job.network_approved,
            allow_full_workspace_write=job.allow_full_workspace_write,
            seccomp_profile=self.seccomp_profile,
        )
        if job.env_allowlist:
            policy = SandboxPolicy(
                **{**policy.__dict__, "env_allowlist": dict(job.env_allowlist)}
            )

        sb_res = self.runner.run(
            policy=policy,
            command=job.command,
            workspace_dir=job.workspace_dir,
            scope_globs=job.scope,
            run_id=job.job_id,
        )

        stored_artifacts: dict[str, StoredArtifact] = {}
        for rel_name, data in sb_res.artifact_files.items():
            stored = self.artifact_store.store_bytes(
                data,
                filename=rel_name,
                metadata={
                    "job_id": job.job_id,
                    "task_id": job.task_id,
                    "attempt": job.attempt,
                    "artifact_rel_path": rel_name,
                },
            )
            stored_artifacts[rel_name] = stored

        log_payload = (
            f"=== COMMAND ===\n{' '.join(sb_res.command_executed)}\n"
            f"=== EXIT_CODE ===\n{sb_res.exit_code}\n"
            f"=== STDOUT ===\n{sb_res.stdout}\n"
            f"=== STDERR ===\n{sb_res.stderr}\n"
        )
        stored_artifacts["_execution.log"] = self.artifact_store.store_text(
            log_payload,
            filename=f"{job.job_id}.log",
            metadata={
                "job_id": job.job_id,
                "task_id": job.task_id,
                "attempt": job.attempt,
                "isolation_mode": sb_res.isolation_mode,
            },
        )

        if sb_res.cancelled:
            status = "cancelled"
        elif sb_res.timed_out:
            status = "timed_out"
        elif sb_res.exit_code == 0:
            status = "completed"
        else:
            status = "failed"

        result = ExecutionResult(
            job_id=job.job_id,
            status=status,
            exit_code=sb_res.exit_code,
            stdout=sb_res.stdout,
            stderr=sb_res.stderr,
            duration_ms=sb_res.duration_ms,
            artifacts=stored_artifacts,
            isolation_mode=sb_res.isolation_mode,
        )
        with self._lock:
            self._results[job.job_id] = result
        return result

    def process_one(self, timeout_s: float = 0.1) -> ExecutionResult | None:
        """Dequeue and execute at most one job from the queue."""
        job = self.job_queue.dequeue(timeout_s=timeout_s)
        if job is None:
            return None
        return self.run_job(job)

    def run_until_empty(self, *, poll_timeout_s: float = 0.05) -> list[ExecutionResult]:
        """Drain all queued jobs sequentially and return their ExecutionResults."""
        results: list[ExecutionResult] = []
        while True:
            res = self.process_one(timeout_s=poll_timeout_s)
            if res is None:
                return results
            results.append(res)

    def serve_forever(
        self,
        *,
        stop_event: threading.Event | None = None,
        poll_timeout_s: float = 0.1,
    ) -> None:
        """Continuous consumer loop pulling jobs from JobQueue until stopped."""
        signal = stop_event or self._consumer_stop
        while not signal.is_set():
            self.process_one(timeout_s=poll_timeout_s)

    def start_consumer(self, *, poll_timeout_s: float = 0.05) -> None:
        """Start background daemon thread consuming jobs from `self.job_queue`."""
        with self._lock:
            if self._consumer_thread is not None and self._consumer_thread.is_alive():
                return
            self._consumer_stop.clear()
            thread = threading.Thread(
                target=self.serve_forever,
                kwargs={"stop_event": self._consumer_stop, "poll_timeout_s": poll_timeout_s},
                name="qag-execution-worker",
                daemon=True,
            )
            self._consumer_thread = thread
            thread.start()

    def stop_consumer(self, *, timeout_s: float = 5.0) -> None:
        """Signal the background job consumer loop to stop and wait for exit."""
        self._consumer_stop.set()
        with self._lock:
            thread = self._consumer_thread
            self._consumer_thread = None
        if thread is not None:
            thread.join(timeout=timeout_s)

    def cancel(self, job_id: str) -> bool:
        """Cancel a currently running sandbox job."""
        return self.runner.cancel(job_id)

    def get_result(self, job_id: str) -> ExecutionResult | None:
        with self._lock:
            return self._results.get(job_id)


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for standalone ExecutionWorker service (deployment.svg)."""
    parser = argparse.ArgumentParser(description="Run QAG Execution Worker service")
    parser.add_argument("--artifact-root", type=Path, required=True)
    parser.add_argument("--redis-url", type=str, default="")
    parser.add_argument("--queue-key", type=str, default="qag:execution_jobs")
    parser.add_argument("--poll-timeout", type=float, default=0.5)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args(argv)

    store = ProtectedArtifactStore(args.artifact_root)
    job_queue: JobQueue = (
        RedisJobQueue(redis_url=args.redis_url, key=args.queue_key)
        if args.redis_url
        else InMemoryJobQueue()
    )
    worker = ExecutionWorker(artifact_store=store, job_queue=job_queue)
    if args.once:
        worker.run_until_empty(poll_timeout_s=args.poll_timeout)
        return 0
    stop_event = threading.Event()
    try:
        worker.serve_forever(stop_event=stop_event, poll_timeout_s=args.poll_timeout)
    except KeyboardInterrupt:
        stop_event.set()
    return 0


if __name__ == "__main__":
    sys.exit(main())
