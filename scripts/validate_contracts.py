#!/usr/bin/env python3
"""Validate all QAG JSON Schemas (Draft 2020-12), cross-file $refs, OpenAPI parity, and core invariants."""

from __future__ import annotations

import json
import pathlib
import sys
from typing import Any

import yaml
from jsonschema import Draft202012Validator, ValidationError
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ROOT = pathlib.Path(__file__).resolve().parent.parent
PACKAGES_DIR = ROOT / "packages"
OPENAPI_YAML = PACKAGES_DIR / "api-contracts" / "openapi.yaml"
OPENAPI_JSON = PACKAGES_DIR / "api-contracts" / "openapi.json"


def build_schema_registry() -> tuple[Registry[Any], dict[pathlib.Path, dict[str, Any]]]:
    """Load every .schema.json file under packages/ and register both file URIs and $id URIs."""
    registry: Registry[Any] = Registry()
    loaded: dict[pathlib.Path, dict[str, Any]] = {}

    for schema_path in sorted(PACKAGES_DIR.rglob("*.schema.json")):
        raw = json.loads(schema_path.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(raw)
        loaded[schema_path] = raw

        resource = Resource.from_contents(raw)
        registry = registry.with_resource(schema_path.resolve().as_uri(), resource)
        if "$id" in raw:
            registry = registry.with_resource(raw["$id"], resource)

    return registry, loaded


def _collect_refs(node: Any) -> list[str]:
    refs: list[str] = []
    if isinstance(node, dict):
        if "$ref" in node and isinstance(node["$ref"], str):
            refs.append(node["$ref"])
        for val in node.values():
            refs.extend(_collect_refs(val))
    elif isinstance(node, list):
        for item in node:
            refs.extend(_collect_refs(item))
    return refs


def validate_all_refs(registry: Registry[Any], loaded: dict[pathlib.Path, dict[str, Any]]) -> None:
    """Resolve every $ref in every schema and in openapi.yaml."""
    for schema_path, raw in loaded.items():
        base_uri = raw.get("$id") or schema_path.resolve().as_uri()
        resolver = registry.resolver(base_uri=base_uri)
        for ref in _collect_refs(raw):
            resolver.lookup(ref)

    openapi_data = yaml.safe_load(OPENAPI_YAML.read_text(encoding="utf-8"))
    openapi_resource = Resource.from_contents(openapi_data, default_specification=DRAFT202012)
    openapi_uri = OPENAPI_YAML.resolve().as_uri()
    oa_registry = registry.with_resource(openapi_uri, openapi_resource)
    oa_resolver = oa_registry.resolver(base_uri=openapi_uri)
    for ref in _collect_refs(openapi_data):
        oa_resolver.lookup(ref)


def validate_openapi_parity() -> None:
    """Verify openapi.yaml and openapi.json are semantically identical."""
    yaml_obj = yaml.safe_load(OPENAPI_YAML.read_text(encoding="utf-8"))
    json_obj = json.loads(OPENAPI_JSON.read_text(encoding="utf-8"))
    if yaml_obj != json_obj:
        raise AssertionError("openapi.yaml and openapi.json have diverged!")
    if yaml_obj.get("openapi") != "3.1.0":
        raise AssertionError(f"Expected OpenAPI 3.1.0, got {yaml_obj.get('openapi')}")
    servers = yaml_obj.get("servers", [])
    if not servers or servers[0].get("url") != "/api/v1":
        raise AssertionError("OpenAPI servers[0].url must be '/api/v1'")


def validate_contract_invariants(registry: Registry[Any], loaded: dict[pathlib.Path, dict[str, Any]]) -> None:
    """Run negative and positive invariant checks directly against raw Draft 2020-12 schemas."""

    def validator_for(rel: str) -> Draft202012Validator:
        p = (PACKAGES_DIR / rel).resolve()
        raw = loaded[p]
        return Draft202012Validator(raw, registry=registry)

    task_v = validator_for("shared-types/schemas/task.schema.json")
    valid_task = {
        "id": "TASK-001",
        "project_id": "proj-1",
        "name": "Implement auth",
        "status": "Planned",
        "priority": "high",
        "owner": "implementation",
        "scope": ["apps/api/**"],
        "acceptance_criteria": ["Login works"],
        "version": 1,
    }
    task_v.validate(valid_task)

    # Verified task without evidence_refs must fail
    invalid_verified_task = {**valid_task, "status": "Verified", "evidence_refs": []}
    try:
        task_v.validate(invalid_verified_task)
        raise AssertionError("Expected Verified task without evidence_refs to fail")
    except ValidationError:
        pass

    # AgentOutput cannot have status == 'verified'
    agent_out_v = validator_for("shared-types/schemas/agent-output.schema.json")
    invalid_agent_out = {
        "task_id": "TASK-001",
        "attempt": 1,
        "status": "verified",
        "summary": "Done",
        "changes": [],
        "findings": [],
        "evidence": [],
        "claims": [],
    }
    try:
        agent_out_v.validate(invalid_agent_out)
        raise AssertionError("Expected AgentOutput with status='verified' to fail")
    except ValidationError:
        pass

    # Event schema: attempt.retry requires attempt >= 2
    event_v = validator_for("event-schemas/schemas/event.schema.json")
    invalid_retry = {
        "id": "evt_1",
        "project_id": "proj-1",
        "sequence": 1,
        "type": "attempt.retry",
        "occurred_at": "2026-01-15T10:00:00Z",
        "task_id": "TASK-001",
        "attempt": 1,
        "actor": {"kind": "system", "name": "scheduler"},
        "payload": {
            "previous_attempt": 1,
            "new_attempt": 2,
            "agent": "testing",
            "reason": "Retry after failure",
        },
        "schema_version": 1,
    }
    try:
        event_v.validate(invalid_retry)
        raise AssertionError("Expected attempt.retry with attempt=1 to fail")
    except ValidationError:
        pass

    # Valid change.detected event passes
    valid_change_evt = {
        "id": "evt_2",
        "project_id": "proj-1",
        "sequence": 1,
        "type": "change.detected",
        "occurred_at": "2026-01-15T10:00:00Z",
        "task_id": None,
        "attempt": None,
        "actor": {"kind": "extension", "name": "project-sync"},
        "payload": {
            "source": "workspace_monitor",
            "batch_id": "batch_001",
            "changes": [
                {
                    "change_id": "chg_001",
                    "path": "src/app.py",
                    "change_type": "modified",
                    "task_id": None,
                    "association_evidence": "unassigned",
                    "conflict_detected": False,
                }
            ],
        },
        "schema_version": 1,
    }
    event_v.validate(valid_change_evt)


def main() -> int:
    registry, loaded = build_schema_registry()
    validate_all_refs(registry, loaded)
    validate_openapi_parity()
    validate_contract_invariants(registry, loaded)
    print(f"Validated {len(loaded)} JSON schemas, OpenAPI 3.1.0 parity, and core invariants.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
