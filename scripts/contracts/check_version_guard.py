"""P1-06 Contract freeze & version-bump CI guard.

Verifies contract version metadata (`openapi.yaml` info.version, `SchemaVersion` in
`common.schema.json`) and, when a git base ref is available in CI, fails if any
`.schema.json` or `openapi.yaml` file changed without a corresponding `info.version`
or `SchemaVersion` bump.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import yaml

ROOT_DIR = Path(__file__).resolve().parents[2]
SEMVER_RE = re.compile(r"^\d+\.\d+\.\d+$")


def _git_changed_files(base_ref: str) -> list[str]:
    result = subprocess.run(
        ["git", "diff", "--name-only", f"{base_ref}...HEAD"],
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return []
    return [line.strip() for line in result.stdout.splitlines() if line.strip()]


def _git_show(ref: str, rel_path: str) -> str | None:
    result = subprocess.run(
        ["git", "show", f"{ref}:{rel_path}"],
        cwd=ROOT_DIR,
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        return None
    return result.stdout


def main() -> int:
    openapi_path = ROOT_DIR / "packages/api-contracts/openapi.yaml"
    common_path = ROOT_DIR / "packages/shared-types/schemas/common.schema.json"

    oa = yaml.safe_load(openapi_path.read_text(encoding="utf-8"))
    api_version = str(oa.get("info", {}).get("version", ""))
    if not SEMVER_RE.match(api_version):
        print(f"Invalid OpenAPI info.version: {api_version!r}", file=sys.stderr)
        return 1

    common = json.loads(common_path.read_text(encoding="utf-8"))
    schema_version = common.get("$defs", {}).get("SchemaVersion", {}).get("default")
    if not isinstance(schema_version, int) or schema_version < 1:
        print(f"Invalid SchemaVersion in common.schema.json: {schema_version!r}", file=sys.stderr)
        return 1

    base_ref = os.environ.get("CONTRACT_BASE_REF", "").strip()
    if not base_ref:
        # Check if a contracts-v* tag exists locally; if not, metadata check alone passes.
        tag_res = subprocess.run(
            ["git", "describe", "--tags", "--match", "contracts-v*", "--abbrev=0"],
            cwd=ROOT_DIR,
            capture_output=True,
            text=True,
            check=False,
        )
        if tag_res.returncode == 0:
            base_ref = tag_res.stdout.strip()

    if base_ref:
        changed = _git_changed_files(base_ref)
        contract_changes = [
            f
            for f in changed
            if f.startswith("packages/")
            and (f.endswith(".schema.json") or f.endswith("openapi.yaml"))
        ]
        if contract_changes:
            old_oa_raw = _git_show(base_ref, "packages/api-contracts/openapi.yaml")
            old_common_raw = _git_show(base_ref, "packages/shared-types/schemas/common.schema.json")
            old_api_version = (
                str(yaml.safe_load(old_oa_raw).get("info", {}).get("version", ""))
                if old_oa_raw
                else ""
            )
            old_schema_version = (
                json.loads(old_common_raw).get("$defs", {}).get("SchemaVersion", {}).get("default")
                if old_common_raw
                else None
            )
            if api_version == old_api_version and schema_version == old_schema_version:
                print(
                    f"Contract files changed vs {base_ref} without bumping OpenAPI info.version "
                    f"({api_version}) or SchemaVersion ({schema_version}): {contract_changes}",
                    file=sys.stderr,
                )
                return 1

    print(
        f"Contract version guard PASSED (OpenAPI={api_version}, SchemaVersion={schema_version}"
        + (f", base={base_ref}" if base_ref else ", no base tag yet")
        + ")."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
