"""Sandbox execution runners (Docker Gate 4 runner and isolated local subprocess runner)."""

from __future__ import annotations

import contextlib
import ctypes
import ctypes.wintypes as wt
import math
import os
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from infrastructure.sandbox.policy import (
    SandboxPolicy,
    SandboxSecurityError,
    stage_minimal_workspace,
)


class _WinIoCounters(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _WinJobBasicLimitInfo(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wt.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wt.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wt.DWORD),
        ("SchedulingClass", wt.DWORD),
    ]


class _WinJobExtendedLimitInfo(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _WinJobBasicLimitInfo),
        ("IoInfo", _WinIoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _WindowsJobGuard:
    """Enforce memory, active-process, and tree-kill caps on Windows via Job Objects."""

    _LIMIT_ACTIVE_PROCESS = 0x00000008
    _LIMIT_PROCESS_MEMORY = 0x00000100
    _LIMIT_JOB_MEMORY = 0x00000200
    _LIMIT_KILL_ON_CLOSE = 0x00002000
    _INFO_CLASS_EXTENDED = 9

    def __init__(self, *, memory_mb: int, max_pids: int) -> None:
        self._handle: int | None = None
        if sys.platform != "win32":
            return
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k32 = k32
        handle = int(k32.CreateJobObjectW(None, None) or 0)
        if not handle:
            return
        info = _WinJobExtendedLimitInfo()
        mem_bytes = max(1, memory_mb) * 1024 * 1024
        info.BasicLimitInformation.LimitFlags = (
            self._LIMIT_JOB_MEMORY
            | self._LIMIT_PROCESS_MEMORY
            | self._LIMIT_ACTIVE_PROCESS
            | self._LIMIT_KILL_ON_CLOSE
        )
        info.BasicLimitInformation.ActiveProcessLimit = max(1, max_pids)
        info.ProcessMemoryLimit = mem_bytes
        info.JobMemoryLimit = mem_bytes
        if not k32.SetInformationJobObject(
            handle, self._INFO_CLASS_EXTENDED, ctypes.byref(info), ctypes.sizeof(info)
        ):
            k32.CloseHandle(handle)
            return
        self._handle = handle

    def attach(self, proc: subprocess.Popen[bytes]) -> None:
        if self._handle and hasattr(proc, "_handle"):
            self._k32.AssignProcessToJobObject(self._handle, int(proc._handle))

    def terminate(self) -> None:
        if self._handle:
            self._k32.TerminateJobObject(self._handle, 1)

    def close(self) -> None:
        if self._handle:
            self._k32.CloseHandle(self._handle)
            self._handle = None


def _build_posix_preexec(policy: SandboxPolicy) -> Callable[[], None] | None:
    if sys.platform == "win32":
        return None

    def _apply_limits() -> None:
        with contextlib.suppress(ImportError, OSError, ValueError):
            import resource

            mem_bytes = max(1, policy.memory_mb) * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (mem_bytes, mem_bytes))
            cpu_limit = max(1, int(math.ceil(policy.timeout_s * max(1.0, policy.cpu_cores))))
            resource.setrlimit(resource.RLIMIT_CPU, (cpu_limit, cpu_limit))
        with contextlib.suppress(OSError):
            os.setsid()

    return _apply_limits


@dataclass
class SandboxResult:
    run_id: str
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool
    cancelled: bool
    duration_ms: int
    artifact_files: dict[str, bytes] = field(default_factory=dict)
    command_executed: list[str] = field(default_factory=list)
    isolation_mode: str = "docker"


class SandboxRunner(ABC):
    """Abstract sandbox runner interface."""

    @abstractmethod
    def run(
        self,
        *,
        policy: SandboxPolicy,
        command: list[str],
        workspace_dir: Path | None,
        scope_globs: list[str],
        run_id: str | None = None,
    ) -> SandboxResult:
        """Execute `command` inside an isolated ephemeral sandbox and collect `/artifacts`."""

    @abstractmethod
    def cancel(self, run_id: str) -> bool:
        """Cancel an active sandbox execution."""


class DockerSandboxRunner(SandboxRunner):
    """Executes commands inside ephemeral `qag-sandbox:latest` containers with Gate 4 controls."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: dict[str, tuple[subprocess.Popen[bytes], str]] = {}
        self._cancelled_ids: set[str] = set()

    @staticmethod
    def is_daemon_available() -> bool:
        """Return True when the local Docker Engine daemon responds to `docker info`."""
        try:
            proc = subprocess.run(
                ["docker", "info", "--format", "{{.ServerVersion}}"],
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
            return proc.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    def build_command(
        self,
        *,
        policy: SandboxPolicy,
        command: list[str],
        workspace_mount_dir: Path | None,
        artifact_output_dir: Path,
        container_name: str,
    ) -> list[str]:
        return policy.build_docker_args(
            container_name=container_name,
            workspace_mount_dir=workspace_mount_dir,
            artifact_output_dir=artifact_output_dir,
            command=command,
        )

    def run(
        self,
        *,
        policy: SandboxPolicy,
        command: list[str],
        workspace_dir: Path | None,
        scope_globs: list[str],
        run_id: str | None = None,
    ) -> SandboxResult:
        rid = run_id or f"run-{uuid.uuid4().hex[:12]}"
        container_name = f"qag-{rid}"
        started = time.monotonic()

        with tempfile.TemporaryDirectory(prefix=f"qag-sb-{rid}-") as tmp:
            tmp_path = Path(tmp)
            artifact_dir = tmp_path / "artifacts"
            artifact_dir.mkdir(parents=True, exist_ok=True)

            mount_ws: Path | None = None
            if workspace_dir is not None and policy.filesystem_mode != "none":
                ws_stage = tmp_path / "workspace"
                stage_minimal_workspace(
                    source_workspace=workspace_dir,
                    staging_dir=ws_stage,
                    scope_globs=scope_globs,
                )
                mount_ws = ws_stage

            docker_cmd = self.build_command(
                policy=policy,
                command=command,
                workspace_mount_dir=mount_ws,
                artifact_output_dir=artifact_dir,
                container_name=container_name,
            )

            proc = subprocess.Popen(
                docker_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            with self._lock:
                self._active[rid] = (proc, container_name)

            timed_out = False
            cancelled = False
            try:
                stdout_b, stderr_b = proc.communicate(timeout=policy.timeout_s)
            except subprocess.TimeoutExpired:
                timed_out = True
                subprocess.run(
                    ["docker", "rm", "-f", container_name],
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                proc.kill()
                stdout_b, stderr_b = proc.communicate()
            finally:
                with self._lock:
                    self._active.pop(rid, None)
                    cancelled = rid in self._cancelled_ids
                    self._cancelled_ids.discard(rid)

            artifacts = _collect_artifacts(artifact_dir)
            duration_ms = int((time.monotonic() - started) * 1000)
            return SandboxResult(
                run_id=rid,
                exit_code=proc.returncode,
                stdout=stdout_b.decode("utf-8", errors="replace"),
                stderr=stderr_b.decode("utf-8", errors="replace"),
                timed_out=timed_out,
                cancelled=cancelled,
                duration_ms=duration_ms,
                artifact_files=artifacts,
                command_executed=docker_cmd,
                isolation_mode="docker",
            )

    def cancel(self, run_id: str) -> bool:
        with self._lock:
            entry = self._active.get(run_id)
            if entry is None:
                return False
            self._cancelled_ids.add(run_id)
            proc, container_name = entry
        subprocess.run(
            ["docker", "rm", "-f", container_name],
            capture_output=True,
            timeout=10,
            check=False,
        )
        proc.kill()
        return True


class SubprocessSandboxRunner(SandboxRunner):
    """Test/local-dev runner enforcing staging, env-stripping, artifact separation, and timeouts.

    NOTE: Does NOT provide OS container isolation; use DockerSandboxRunner in production
    and for Gate 4 container verification tests.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active: dict[str, tuple[subprocess.Popen[bytes], _WindowsJobGuard | None]] = {}
        self._cancelled_ids: set[str] = set()

    def run(
        self,
        *,
        policy: SandboxPolicy,
        command: list[str],
        workspace_dir: Path | None,
        scope_globs: list[str],
        run_id: str | None = None,
    ) -> SandboxResult:
        rid = run_id or f"run-{uuid.uuid4().hex[:12]}"
        started = time.monotonic()

        with tempfile.TemporaryDirectory(prefix=f"qag-local-{rid}-") as tmp:
            tmp_path = Path(tmp)
            artifact_dir = tmp_path / "artifacts"
            artifact_dir.mkdir(parents=True, exist_ok=True)
            ws_stage = tmp_path / "workspace"
            ws_stage.mkdir(parents=True, exist_ok=True)
            isolated_tmp = tmp_path / "tmp"
            isolated_tmp.mkdir(parents=True, exist_ok=True)

            if workspace_dir is not None and policy.filesystem_mode != "none":
                stage_minimal_workspace(
                    source_workspace=workspace_dir,
                    staging_dir=ws_stage,
                    scope_globs=scope_globs,
                )

            policy.validate_host_mounts(
                workspace_mount_dir=ws_stage if workspace_dir else None,
                artifact_output_dir=artifact_dir,
            )

            # Minimal sanitized environment: never leak host secrets/tokens or host home
            clean_env: dict[str, str] = {
                "PATH": os.environ.get("PATH", ""),
                "SYSTEMROOT": os.environ.get("SYSTEMROOT", ""),
                "HOME": str(isolated_tmp),
                "USERPROFILE": str(isolated_tmp),
                "TMP": str(isolated_tmp),
                "TEMP": str(isolated_tmp),
                "TMPDIR": str(isolated_tmp),
                "QAG_SANDBOX_ARTIFACTS": str(artifact_dir),
                "QAG_SANDBOX_WORKSPACE": str(ws_stage),
                "QAG_SANDBOX_MEMORY_MB": str(policy.memory_mb),
                "QAG_SANDBOX_MAX_PIDS": str(policy.max_pids),
                "QAG_NETWORK_ENABLED": "1" if policy.network_enabled else "0",
                "PYTHONDONTWRITEBYTECODE": "1",
            }
            for k, v in policy.env_allowlist.items():
                if k.startswith("QAG_SECRET") or "KEY" in k or "TOKEN" in k:
                    raise SandboxSecurityError(f"Secret env var forbidden in sandbox: {k}")
                clean_env[k] = v

            job_guard = _WindowsJobGuard(memory_mb=policy.memory_mb, max_pids=policy.max_pids)
            popen_kwargs: dict[str, Any] = {}
            preexec = _build_posix_preexec(policy)
            if preexec is not None:
                popen_kwargs["preexec_fn"] = preexec

            proc = subprocess.Popen(
                command,
                cwd=str(ws_stage),
                env=clean_env,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                **popen_kwargs,
            )
            job_guard.attach(proc)
            with self._lock:
                self._active[rid] = (proc, job_guard)

            timed_out = False
            try:
                stdout_b, stderr_b = proc.communicate(timeout=policy.timeout_s)
            except subprocess.TimeoutExpired:
                timed_out = True
                job_guard.terminate()
                proc.kill()
                stdout_b, stderr_b = proc.communicate()
            finally:
                with self._lock:
                    self._active.pop(rid, None)
                    cancelled = rid in self._cancelled_ids
                    self._cancelled_ids.discard(rid)
                job_guard.close()

            artifacts = _collect_artifacts(artifact_dir)
            duration_ms = int((time.monotonic() - started) * 1000)
            return SandboxResult(
                run_id=rid,
                exit_code=proc.returncode,
                stdout=stdout_b.decode("utf-8", errors="replace"),
                stderr=stderr_b.decode("utf-8", errors="replace"),
                timed_out=timed_out,
                cancelled=cancelled,
                duration_ms=duration_ms,
                artifact_files=artifacts,
                command_executed=list(command),
                isolation_mode="subprocess_local",
            )

    def cancel(self, run_id: str) -> bool:
        with self._lock:
            entry = self._active.get(run_id)
            if entry is None:
                return False
            self._cancelled_ids.add(run_id)
            proc, job_guard = entry
        if job_guard is not None:
            job_guard.terminate()
        proc.kill()
        return True


def _collect_artifacts(artifact_dir: Path) -> dict[str, bytes]:
    collected: dict[str, bytes] = {}
    root = artifact_dir.resolve()
    if not root.exists():
        return collected
    for p in sorted(root.rglob("*")):
        if p.is_file() and not p.is_symlink():
            rel = p.relative_to(root).as_posix()
            collected[rel] = p.read_bytes()
    return collected
