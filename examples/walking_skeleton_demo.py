"""Runnable Phase 4 Walking Skeleton demo script (P4-25)."""

from __future__ import annotations

import tempfile
from pathlib import Path

from core.walking_skeleton import run_walking_skeleton


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="qag-skeleton-demo-") as tmp:
        root = Path(tmp)
        workspace = root / "workspace"
        artifacts = root / "protected_artifacts"
        replay_file = root / "walking_skeleton_events.jsonl"

        report = run_walking_skeleton(
            workspace_dir=workspace,
            artifact_root=artifacts,
            replay_log_path=replay_file,
        )

        print(f"Project: {report.project.id}")
        print(
            "Task statuses:",
            {tid: t.status for tid, t in sorted(report.tasks.items())},
        )
        print(f"Fail audit passed={report.fail_audit.passed}, reason={report.fail_audit.reason}")
        print(
            f"Pass audit passed={report.pass_audit.passed}, "
            f"audited_evidence={len(report.pass_audit.audited_evidence)}"
        )
        print(f"Next selected task: {report.next_selected_task_id}")
        print(f"Total schema-validated events emitted: {len(report.events)}")
        print(f"Replay log saved to: {report.replay_log_path}")
        for evt in report.events:
            print(f"  [{evt.sequence:02d}] {evt.type} task={evt.task_id} attempt={evt.attempt}")


if __name__ == "__main__":
    main()
