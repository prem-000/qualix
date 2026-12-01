# QUALIX (QAG) Workspace Coordination Rules

When working in this repository with the `qag-bridge` MCP server enabled:

1. **Retrieve Project Context First:** Call `qag_get_context` at session start to read the authoritative Master Plan, pending tasks, requirements, open findings, and active agent sessions.
2. **Register & Claim Before Editing:** Call `qag_register_agent` (with `environment: "antigravity"`) and `qag_claim_task` before modifying code for a task.
3. **Check Scope Before Writing:** Call `qag_check_scope` on target relative paths to prevent overlapping edits with other active agents or tasks.
4. **Report Changes, Evidence & Status:**
   - Call `qag_sync_changes` after modifying files.
   - Call `qag_submit_evidence` with test/build results before finishing.
   - Transition completed tasks to `Verification` via `qag_update_task_status` (never mark tasks `Verified` directly — QAG's independent verification engine owns `Verified`).
5. **Close Session on Completion:** Call `qag_close_session` when finished to release workspace scope leases.
