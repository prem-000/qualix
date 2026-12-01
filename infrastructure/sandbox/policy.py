"""Permission Gate 4 sandbox policy model and Docker CLI flag generator (P4-01)."""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from core.contracts import AgentPermissions, ExecutionLimits
from core.contracts.scope import is_sensitive_host_path, matches_scope, normalize_relative_path

SANDBOX_IMAGE = "qag-sandbox:latest"
SANDBOX_UID = 10001
SANDBOX_GID = 10001


class SandboxSecurityError(PermissionError):
    """Raised when a sandbox request violates Gate 4 isolation or host-boundary rules."""


@dataclass(frozen=True)
class SandboxPolicy:
    """Resolved Gate 4 isolation controls enforced on every sandbox execution."""

    image: str = SANDBOX_IMAGE
    user: str = f"{SANDBOX_UID}:{SANDBOX_GID}"
    read_only_rootfs: bool = True
    cap_drop: tuple[str, ...] = ("ALL",)
    no_new_privileges: bool = True
    network_enabled: bool = False
    network_allowlist: tuple[str, ...] = ()
    filesystem_mode: str = "workspace:read"
    memory_mb: int = 512
    cpu_cores: float = 1.0
    max_pids: int = 64
    timeout_s: int = 120
    tmpfs_size_mb: int = 64
    seccomp_profile: Path | None = None
    env_allowlist: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_agent_envelope(
        cls,
        *,
        permissions: AgentPermissions,
        limits: ExecutionLimits,
        image: str = SANDBOX_IMAGE,
        network_approved: bool = False,
        allow_full_workspace_write: bool = False,
        seccomp_profile: Path | None = None,
    ) -> SandboxPolicy:
        """Derive a hardened SandboxPolicy from an AgentInput envelope."""
        if permissions.network and not network_approved:
            raise SandboxSecurityError(
                "Network access requested by envelope without explicit developer approval"
            )
        if permissions.filesystem == "workspace:write" and not allow_full_workspace_write:
            raise SandboxSecurityError(
                "Unrestricted 'workspace:write' disallowed; use 'workspace:read' or 'scope:write'"
            )
        return cls(
            image=image,
            network_enabled=bool(permissions.network and network_approved),
            network_allowlist=tuple(permissions.network_allowlist),
            filesystem_mode=permissions.filesystem,
            memory_mb=min(limits.memory_mb or 512, 4096),
            cpu_cores=min(limits.cpu_cores or 1.0, 4.0),
            max_pids=min(limits.max_pids or 64, 512),
            timeout_s=min(limits.timeout_s, 1800),
            seccomp_profile=seccomp_profile,
        )

    def build_docker_args(
        self,
        *,
        container_name: str,
        workspace_mount_dir: Path | None,
        artifact_output_dir: Path,
        command: list[str],
    ) -> list[str]:
        """Build `docker run` arguments enforcing all Gate 4 isolation controls."""
        self.validate_host_mounts(
            workspace_mount_dir=workspace_mount_dir,
            artifact_output_dir=artifact_output_dir,
        )

        args: list[str] = [
            "docker",
            "run",
            "--rm",
            "--init",
            "--name",
            container_name,
            "--user",
            self.user,
            "--workdir",
            "/workspace" if workspace_mount_dir is not None else "/tmp",
            "--memory",
            f"{self.memory_mb}m",
            "--memory-swap",
            f"{self.memory_mb}m",
            "--cpus",
            f"{self.cpu_cores}",
            "--pids-limit",
            str(self.max_pids),
        ]

        if self.read_only_rootfs:
            args.append("--read-only")
            args.extend(["--tmpfs", f"/tmp:rw,noexec,nosuid,size={self.tmpfs_size_mb}m"])

        for cap in self.cap_drop:
            args.extend(["--cap-drop", cap])

        if self.no_new_privileges:
            args.extend(["--security-opt", "no-new-privileges:true"])

        if self.seccomp_profile is not None and self.seccomp_profile.is_file():
            args.extend(["--security-opt", f"seccomp={self.seccomp_profile.resolve()}"])

        if not self.network_enabled:
            args.extend(["--network", "none"])

        # Controlled artifact output path ONLY (never mount protected store root directly)
        args.extend(["-v", f"{artifact_output_dir.resolve()}:/artifacts:rw"])

        if workspace_mount_dir is not None and self.filesystem_mode != "none":
            rw_flag = "rw" if self.filesystem_mode in {"scope:write", "workspace:write"} else "ro"
            args.extend(["-v", f"{workspace_mount_dir.resolve()}:/workspace:{rw_flag}"])

        for key, val in sorted(self.env_allowlist.items()):
            args.extend(["-e", f"{key}={val}"])

        args.append(self.image)
        args.extend(command)
        return args

    @staticmethod
    def validate_host_mounts(
        *,
        workspace_mount_dir: Path | None,
        artifact_output_dir: Path,
    ) -> None:
        """Block dangerous host mounts (root, docker socket, parent overlap)."""
        art = artifact_output_dir.resolve()
        if str(art) in {"/", "\\", "C:\\", "c:\\"}:
            raise SandboxSecurityError("Refusing to mount filesystem root as artifact dir")
        if workspace_mount_dir is not None:
            ws = workspace_mount_dir.resolve()
            if str(ws) in {"/", "\\", "C:\\", "c:\\"}:
                raise SandboxSecurityError("Refusing to mount filesystem root as workspace")
            if ws == art or art in ws.parents or ws in art.parents:
                # Staging artifact output inside the workspace would let untrusted code tamper
                # with artifact storage or expose protected store to workspace writes.
                if ws == art or ws in art.parents:
                    raise SandboxSecurityError(
                        "Artifact output directory must be outside workspace mount"
                    )
            if "docker.sock" in str(ws).lower():
                raise SandboxSecurityError("Docker socket mount is strictly forbidden")


def stage_minimal_workspace(
    *,
    source_workspace: Path,
    staging_dir: Path,
    scope_globs: list[str],
) -> list[str]:
    """Copy ONLY scope-matched, non-sensitive files into an ephemeral staging directory."""
    src_root = source_workspace.resolve()
    dst_root = staging_dir.resolve()
    dst_root.mkdir(parents=True, exist_ok=True)
    staged: list[str] = []

    for item in sorted(src_root.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(src_root).as_posix()
        norm = normalize_relative_path(rel)
        if is_sensitive_host_path(norm):
            continue
        if not matches_scope(norm, scope_globs):
            continue
        dest = (dst_root / norm).resolve()
        dest.relative_to(dst_root)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, dest)
        staged.append(norm)
    return staged
