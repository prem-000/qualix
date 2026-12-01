#!/usr/bin/env python3
"""Deterministic contract codegen for Pydantic v2 models, TypeScript types, and typed API client.

Reads canonical JSON Schemas (Draft 2020-12) and OpenAPI 3.1.0 from packages/ and writes:
- packages/shared-types/python/qag_shared_types/models.py (+ __init__.py)
- packages/shared-types/src/index.ts
- packages/event-schemas/python/qag_event_schemas/models.py (+ __init__.py)
- packages/event-schemas/src/index.ts
- packages/api-contracts/python/qag_api_contracts/models.py (+ __init__.py)
- packages/api-contracts/src/index.ts
- packages/api-contracts/src/client.ts

Run with --check in CI to fail on any codegen drift.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from typing import Any

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
PACKAGES = ROOT / "packages"

HEADER_PY = (
    "# DO NOT EDIT BY HAND. Generated from packages/ JSON Schemas & OpenAPI via scripts/codegen.py.\n"
)
HEADER_TS = (
    "// DO NOT EDIT BY HAND. Generated from packages/ JSON Schemas & OpenAPI via scripts/codegen.py.\n"
)


def _load_json(path: pathlib.Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _load_yaml(path: pathlib.Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


def _enum_member_name(value: str) -> str:
    # Convert CamelCase like InProgress -> IN_PROGRESS and dot/colon/hyphen to underscores
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", value)
    s = re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_").upper()
    if s and s[0].isdigit():
        s = f"V_{s}"
    return s


def _pascal_case(name: str) -> str:
    parts = re.split(r"[^A-Za-z0-9]+", name)
    return "".join(p[:1].upper() + p[1:] for p in parts if p)


def _py_repr(val: Any) -> str:
    if isinstance(val, str):
        return repr(val)
    if val is None or isinstance(val, (bool, int, float)):
        return repr(val)
    if isinstance(val, list):
        return "[" + ", ".join(_py_repr(x) for x in val) + "]"
    return repr(val)


def _resolve_pointer(doc: dict[str, Any], pointer: str) -> dict[str, Any]:
    if not pointer or pointer == "#":
        return doc
    cur: Any = doc
    for part in pointer.lstrip("#/").split("/"):
        part = part.replace("~1", "/").replace("~0", "~")
        cur = cur[part]
    return cur  # type: ignore[no-any-return]


class SchemaResolver:
    def __init__(self) -> None:
        self.files: dict[pathlib.Path, dict[str, Any]] = {}
        for p in sorted(PACKAGES.rglob("*.schema.json")):
            self.files[p.resolve()] = _load_json(p)

    def resolve_ref(self, current_file: pathlib.Path, ref: str) -> tuple[pathlib.Path, str, dict[str, Any]]:
        if "#" in ref:
            file_part, ptr = ref.split("#", 1)
            ptr = "#" + ptr
        else:
            file_part, ptr = ref, "#"
        target_file = (current_file.parent / file_part).resolve() if file_part else current_file.resolve()
        doc = self.files[target_file]
        node = _resolve_pointer(doc, ptr)
        return target_file, ptr, node


# ---------------------------------------------------------------------------
# Python Pydantic v2 Generation
# ---------------------------------------------------------------------------


def _py_field_kwargs(schema: dict[str, Any]) -> list[str]:
    kwargs: list[str] = []
    if "minLength" in schema:
        kwargs.append(f"min_length={schema['minLength']}")
    if "maxLength" in schema:
        kwargs.append(f"max_length={schema['maxLength']}")
    if "pattern" in schema:
        pat = schema["pattern"]
        # Use Python repr or raw string carefully
        kwargs.append(f"pattern={pat!r}")
    if "minimum" in schema:
        kwargs.append(f"ge={schema['minimum']}")
    if "exclusiveMinimum" in schema:
        kwargs.append(f"gt={schema['exclusiveMinimum']}")
    if "maximum" in schema:
        kwargs.append(f"le={schema['maximum']}")
    if "minItems" in schema:
        kwargs.append(f"min_length={schema['minItems']}")
    if "maxItems" in schema:
        kwargs.append(f"max_length={schema['maxItems']}")
    return kwargs


def _py_shared_ref_symbol(target_file: pathlib.Path, ptr: str) -> str | None:
    if target_file.name == "common.schema.json" and ptr.startswith("#/$defs/"):
        return ptr.split("/")[-1]
    if target_file.name == "task.schema.json" and ptr == "#":
        return "Task"
    if target_file.name == "task.schema.json" and ptr.startswith("#/$defs/"):
        return ptr.split("/")[-1]
    if target_file.name == "attempt.schema.json" and ptr == "#":
        return "Attempt"
    if target_file.name == "evidence.schema.json" and ptr == "#":
        return "Evidence"
    if target_file.name == "change-record.schema.json" and ptr == "#":
        return "ChangeRecord"
    if target_file.name == "finding.schema.json" and ptr == "#":
        return "Finding"
    if target_file.name == "normalized-finding.schema.json" and ptr == "#":
        return "NormalizedToolFinding"
    if target_file.name == "agent-input.schema.json" and ptr == "#":
        return "AgentInput"
    if target_file.name == "agent-input.schema.json" and ptr.startswith("#/$defs/"):
        return ptr.split("/")[-1]
    if target_file.name == "agent-output.schema.json" and ptr == "#":
        return "AgentOutput"
    if target_file.name == "agent-output.schema.json" and ptr.startswith("#/$defs/"):
        return ptr.split("/")[-1]
    if target_file.name == "project.schema.json" and ptr.startswith("#/$defs/"):
        return ptr.split("/")[-1]
    if target_file.name == "event-envelope.schema.json" and ptr == "#":
        return "EventEnvelope"
    if target_file.name == "event-envelope.schema.json" and ptr.startswith("#/$defs/"):
        return ptr.split("/")[-1]
    if target_file.name == "event.schema.json" and ptr == "#":
        return "ProjectEvent"
    return None


def _render_py_prop_type(
    resolver: SchemaResolver,
    current_file: pathlib.Path,
    prop_name: str,
    prop_schema: dict[str, Any],
    nested_models: list[tuple[str, dict[str, Any]]],
    parent_name: str,
    known_local_defs: dict[str, str],
) -> tuple[str, bool]:
    """Return (python_type_expr, uses_email_str)."""
    uses_email = False

    if "$ref" in prop_schema:
        ref = prop_schema["$ref"]
        tf, ptr, target = resolver.resolve_ref(current_file, ref)
        if tf == current_file and ptr in known_local_defs:
            return known_local_defs[ptr], False
        sym = _py_shared_ref_symbol(tf, ptr)
        if sym:
            return sym, False
        # Fallback resolve inline
        return _render_py_prop_type(
            resolver, tf, prop_name, target, nested_models, parent_name, known_local_defs
        )

    if "const" in prop_schema:
        return f"Literal[{_py_repr(prop_schema['const'])}]", False

    if "oneOf" in prop_schema:
        variants: list[str] = []
        for idx, sub in enumerate(prop_schema["oneOf"]):
            vt, ve = _render_py_prop_type(
                resolver,
                current_file,
                f"{prop_name}_{idx}",
                sub,
                nested_models,
                parent_name,
                known_local_defs,
            )
            uses_email = uses_email or ve
            variants.append(vt)
        # Put None last if present
        non_none = [v for v in variants if v != "None"]
        if "None" in variants:
            return " | ".join(non_none) + " | None", uses_email
        return " | ".join(variants), uses_email

    schema_type = prop_schema.get("type")

    if isinstance(schema_type, list):
        if "enum" in prop_schema:
            vals = [v for v in prop_schema["enum"] if v is not None]
            lit = ", ".join(repr(v) for v in vals)
            has_null = None in prop_schema["enum"] or "null" in schema_type
            expr = f"Literal[{lit}]"
            return (f"{expr} | None" if has_null else expr), False
        nullable = "null" in schema_type
        non_null_types = [t for t in schema_type if t != "null"]
        if len(non_null_types) == 1:
            sub = {k: v for k, v in prop_schema.items() if k != "type"}
            sub["type"] = non_null_types[0]
            base_t, ue = _render_py_prop_type(
                resolver, current_file, prop_name, sub, nested_models, parent_name, known_local_defs
            )
            return (f"{base_t} | None" if nullable else base_t), ue

    if schema_type == "null":
        return "None", False

    if "enum" in prop_schema and (schema_type == "string" or (isinstance(schema_type, list) and "string" in schema_type)):
        vals = [v for v in prop_schema["enum"] if v is not None]
        lit = ", ".join(repr(v) for v in vals)
        has_null = None in prop_schema["enum"] or (isinstance(schema_type, list) and "null" in schema_type)
        expr = f"Literal[{lit}]"
        return (f"{expr} | None" if has_null else expr), False

    if schema_type == "string":
        if prop_schema.get("format") == "date-time":
            return "datetime", False
        if prop_schema.get("format") == "email":
            uses_email = True
            kw = _py_field_kwargs(prop_schema)
            return (f"Annotated[EmailStr, Field({', '.join(kw)})]" if kw else "EmailStr"), True
        kw = _py_field_kwargs(prop_schema)
        return (f"Annotated[str, Field({', '.join(kw)})]" if kw else "str"), False

    if schema_type == "integer":
        kw = _py_field_kwargs(prop_schema)
        return (f"Annotated[int, Field({', '.join(kw)})]" if kw else "int"), False

    if schema_type == "number":
        kw = _py_field_kwargs(prop_schema)
        return (f"Annotated[float, Field({', '.join(kw)})]" if kw else "float"), False

    if schema_type == "boolean":
        return "bool", False

    if schema_type == "array":
        items_schema = prop_schema.get("items", {})
        item_t, ue = _render_py_prop_type(
            resolver,
            current_file,
            f"{prop_name}_item",
            items_schema,
            nested_models,
            parent_name,
            known_local_defs,
        )
        uses_email = uses_email or ue
        base_list = f"list[{item_t}]"
        kw = _py_field_kwargs(prop_schema)
        validators: list[str] = []
        if prop_schema.get("uniqueItems"):
            validators.append("AfterValidator(_ensure_unique)")
            kw.append('json_schema_extra={"uniqueItems": True}')
        if validators or kw:
            parts = [base_list, *validators]
            if kw:
                parts.append(f"Field({', '.join(kw)})")
            return f"Annotated[{', '.join(parts)}]", uses_email
        return base_list, uses_email

    if schema_type == "object":
        if prop_schema.get("additionalProperties") is True or "properties" not in prop_schema:
            return "dict[str, Any]", False
        nested_name = f"{parent_name}{_pascal_case(prop_name)}"
        # Special readable names for known nested shapes
        rename_map = {
            "FindingProposedFix": "ProposedFix",
            "AgentInputReworkContext": "ReworkContext",
            "AgentOutputMetrics": "AgentMetrics",
            "ErrorResponseDetailsItem": "ErrorDetail",
            "RegisterProjectRequestRequirementTextsItem": "RequirementInput",
            "SyncChangesResponseConflictsItem": "ChangeConflict",
            "VerificationPassedPayloadCriteriaResultsItem": "CriterionResult",
            "ChangeDetectedPayloadChangesItem": "DetectedChangeItem",
        }
        nested_name = rename_map.get(nested_name, nested_name)
        nested_models.append((nested_name, prop_schema))
        return nested_name, False

    return "Any", False


def _render_py_model(
    resolver: SchemaResolver,
    current_file: pathlib.Path,
    model_name: str,
    schema: dict[str, Any],
    known_local_defs: dict[str, str],
    extra_validators: str = "",
    base_class: str = "QagBaseModel",
) -> tuple[list[str], bool]:
    nested: list[tuple[str, dict[str, Any]]] = []
    uses_email = False
    required = set(schema.get("required", []))
    props: dict[str, dict[str, Any]] = schema.get("properties", {})
    lines: list[str] = []

    field_lines: list[str] = []
    for pname, pschema in props.items():
        ptype, ue = _render_py_prop_type(
            resolver, current_file, pname, pschema, nested, model_name, known_local_defs
        )
        uses_email = uses_email or ue

        is_req = pname in required
        has_default = "default" in pschema
        if not has_default and "$ref" in pschema:
            _, _, target = resolver.resolve_ref(current_file, pschema["$ref"])
            if "default" in target:
                has_default = True
                default_val = target["default"]
            else:
                default_val = None
        else:
            default_val = pschema.get("default")

        if has_default:
            if default_val == []:
                field_lines.append(f"    {pname}: {ptype} = Field(default_factory=list)")
            elif default_val == {}:
                field_lines.append(f"    {pname}: {ptype} = Field(default_factory=dict)")
            else:
                field_lines.append(f"    {pname}: {ptype} = {_py_repr(default_val)}")
        elif is_req:
            field_lines.append(f"    {pname}: {ptype}")
        else:
            # Optional without explicit default in schema
            if "| None" in ptype:
                field_lines.append(f"    {pname}: {ptype} = None")
            else:
                field_lines.append(f"    {pname}: {ptype} | None = None")

    # Render nested models first so forward references aren't needed
    for nname, nschema in nested:
        nlines, nue = _render_py_model(resolver, current_file, nname, nschema, known_local_defs)
        uses_email = uses_email or nue
        lines.extend(nlines)
        lines.append("")

    lines.append(f"class {model_name}({base_class}):")
    if schema.get("description"):
        desc = schema["description"].replace('"""', '\\"\\"\\"')
        lines.append(f'    """{desc}"""')
        lines.append("")
    if field_lines:
        lines.extend(field_lines)
    else:
        lines.append("    pass")
    if extra_validators:
        lines.append("")
        lines.append(extra_validators.rstrip())
    return lines, uses_email


def generate_shared_types_py(resolver: SchemaResolver) -> str:
    common_path = (PACKAGES / "shared-types/schemas/common.schema.json").resolve()
    common = resolver.files[common_path]
    defs = common["$defs"]

    lines: list[str] = [
        HEADER_PY,
        "from __future__ import annotations",
        "",
        "from datetime import datetime",
        "from enum import StrEnum",
        "from typing import Annotated, Any, Literal, TypeVar",
        "",
        "from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator",
        "",
        "_T = TypeVar(\"_T\")",
        "",
        "",
        "def _ensure_unique(values: list[_T]) -> list[_T]:",
        "    if len(values) != len(set(values)):",
        '        raise ValueError("Array items must be unique")',
        "    return values",
        "",
        "",
        "class QagBaseModel(BaseModel):",
        '    model_config = ConfigDict(extra="forbid", regex_engine="python-re", populate_by_name=True)',
        "",
        "",
    ]

    # Primitive aliases & Enums from common.schema.json
    for dname, dschema in defs.items():
        if dname in {"Actor", "FileRef"}:
            continue
        if "enum" in dschema:
            lines.append(f"class {dname}(StrEnum):")
            for val in dschema["enum"]:
                lines.append(f"    {_enum_member_name(val)} = {val!r}")
            lines.extend(["", ""])
        elif dschema.get("type") == "string":
            if dschema.get("format") == "date-time":
                lines.append(f"{dname} = datetime")
            else:
                kw = _py_field_kwargs(dschema)
                lines.append(f"{dname} = Annotated[str, Field({', '.join(kw)})]")
        elif dschema.get("type") == "integer":
            kw = _py_field_kwargs(dschema)
            lines.append(f"{dname} = Annotated[int, Field({', '.join(kw)})]")

    lines.extend(["", ""])

    # Actor & FileRef
    for dname in ("Actor", "FileRef"):
        mlines, _ = _render_py_model(resolver, common_path, dname, defs[dname], {})
        lines.extend(mlines)
        lines.extend(["", ""])

    # Task, TaskDependency, TaskTransition
    task_path = (PACKAGES / "shared-types/schemas/task.schema.json").resolve()
    task_doc = resolver.files[task_path]
    task_validator = """    @model_validator(mode="after")
    def _validate_verified_requires_evidence(self) -> Task:
        if self.status == TaskStatus.VERIFIED and not self.evidence_refs:
            raise ValueError("Task with status 'Verified' requires at least one evidence_ref")
        return self"""

    tlines, _ = _render_py_model(resolver, task_path, "Task", task_doc, {}, extra_validators=task_validator)
    lines.extend(tlines)
    lines.extend(["", ""])

    tdlines, _ = _render_py_model(
        resolver, task_path, "TaskDependency", task_doc["$defs"]["TaskDependency"], {}
    )
    lines.extend(tdlines)
    lines.extend(["", ""])

    lines.extend(
        [
            "LEGAL_TASK_TRANSITIONS: dict[TaskStatus | None, set[TaskStatus]] = {",
            "    None: {TaskStatus.PLANNED},",
            "    TaskStatus.PLANNED: {TaskStatus.READY},",
            "    TaskStatus.READY: {TaskStatus.ASSIGNED},",
            "    TaskStatus.ASSIGNED: {TaskStatus.IN_PROGRESS},",
            "    TaskStatus.IN_PROGRESS: {TaskStatus.VERIFICATION, TaskStatus.BLOCKED, TaskStatus.READY},",
            "    TaskStatus.VERIFICATION: {TaskStatus.VERIFIED, TaskStatus.REWORK},",
            "    TaskStatus.REWORK: {TaskStatus.READY},",
            "    TaskStatus.BLOCKED: {TaskStatus.READY},",
            "}",
            "",
            "",
        ]
    )
    tt_validator = """    @model_validator(mode="after")
    def _validate_legal_transition(self) -> TaskTransition:
        from_st = TaskStatus(self.from_status) if self.from_status is not None else None
        allowed = LEGAL_TASK_TRANSITIONS.get(from_st, set())
        if self.to_status not in allowed:
            raise ValueError(f"Illegal task transition: {self.from_status} -> {self.to_status}")
        return self"""
    ttlines, _ = _render_py_model(
        resolver,
        task_path,
        "TaskTransition",
        task_doc["$defs"]["TaskTransition"],
        {},
        extra_validators=tt_validator,
    )
    lines.extend(ttlines)
    lines.extend(["", ""])

    # Remaining top-level shared schemas
    for fname, cls_name in [
        ("attempt.schema.json", "Attempt"),
        ("evidence.schema.json", "Evidence"),
        ("change-record.schema.json", "ChangeRecord"),
        ("normalized-finding.schema.json", "NormalizedToolFinding"),
        ("finding.schema.json", "Finding"),
    ]:
        fpath = (PACKAGES / "shared-types/schemas" / fname).resolve()
        mlines, _ = _render_py_model(resolver, fpath, cls_name, resolver.files[fpath], {})
        lines.extend(mlines)
        lines.extend(["", ""])

    # agent-input.schema.json
    ai_path = (PACKAGES / "shared-types/schemas/agent-input.schema.json").resolve()
    ai_doc = resolver.files[ai_path]
    for dname in ("AgentPermissions", "ExecutionLimits"):
        mlines, _ = _render_py_model(resolver, ai_path, dname, ai_doc["$defs"][dname], {})
        lines.extend(mlines)
        lines.extend(["", ""])
    ai_lines, _ = _render_py_model(resolver, ai_path, "AgentInput", ai_doc, {})
    lines.extend(ai_lines)
    lines.extend(["", ""])

    # agent-output.schema.json
    ao_path = (PACKAGES / "shared-types/schemas/agent-output.schema.json").resolve()
    ao_doc = resolver.files[ao_path]
    for dname in ("ReportedChange", "EvidenceAttachment", "HandoffRequest", "AgentError"):
        mlines, _ = _render_py_model(resolver, ao_path, dname, ao_doc["$defs"][dname], {})
        lines.extend(mlines)
        lines.extend(["", ""])
    ao_lines, _ = _render_py_model(resolver, ao_path, "AgentOutput", ao_doc, {})
    lines.extend(ao_lines)
    lines.extend(["", ""])

    # project.schema.json
    proj_path = (PACKAGES / "shared-types/schemas/project.schema.json").resolve()
    proj_doc = resolver.files[proj_path]
    for dname in ("ProjectSettings", "Project", "Requirement", "Decision", "Approval", "AuditLog", "PlanRevision"):
        mlines, _ = _render_py_model(resolver, proj_path, dname, proj_doc["$defs"][dname], {})
        lines.extend(mlines)
        lines.extend(["", ""])

    return "\n".join(lines).rstrip() + "\n"


def generate_event_schemas_py(resolver: SchemaResolver) -> str:
    env_path = (PACKAGES / "event-schemas/schemas/event-envelope.schema.json").resolve()
    env_doc = resolver.files[env_path]
    event_types = env_doc["$defs"]["EventType"]["enum"]

    lines: list[str] = [
        HEADER_PY,
        "import json",
        "import pathlib",
        "from enum import StrEnum",
        "from typing import Annotated, Any, Literal, Union",
        "",
        "from jsonschema import Draft202012Validator",
        "from pydantic import AfterValidator, Field, TypeAdapter, model_validator",
        "from qag_shared_types.models import (",
        "    LEGAL_TASK_TRANSITIONS,",
        "    Actor,",
        "    AgentIdentifier,",
        "    ApprovalDecision,",
        "    EntityId,",
        "    ExecutionLimits,",
        "    FileChangeType,",
        "    Priority,",
        "    QagBaseModel,",
        "    RelativePath,",
        "    SchemaVersion,",
        "    ScopeGlob,",
        "    TaskStatus,",
        "    Timestamp,",
        "    ToolName,",
        "    TypedRef,",
        "    _ensure_unique,",
        ")",
        "from referencing import Registry, Resource",
        "",
        "",
        "class EventType(StrEnum):",
    ]
    for et in event_types:
        lines.append(f"    {_enum_member_name(et)} = {et!r}")
    lines.extend(["", ""])

    # EventEnvelope (generic)
    el_lines, _ = _render_py_model(resolver, env_path, "EventEnvelope", env_doc, {})
    lines.extend(el_lines)
    lines.extend(["", ""])

    # Payload schemas + concrete typed event models inheriting QagBaseModel cleanly (mypy & pydantic safe)
    event_doc_path = (PACKAGES / "event-schemas/schemas/event.schema.json").resolve()
    event_doc = resolver.files[event_doc_path]
    union_branches = event_doc["allOf"][1]["oneOf"]

    payload_class_map: dict[str, str] = {}
    event_class_names: list[str] = []

    for branch in union_branches:
        bprops = branch["properties"]
        etype = bprops["type"]["const"]
        payload_ref = bprops["payload"]["$ref"]
        pfile, _, pschema = resolver.resolve_ref(event_doc_path, payload_ref)
        cls_name = _pascal_case(etype) + "Payload"
        payload_class_map[etype] = cls_name

        extra_val = ""
        if etype == "task.status_changed":
            extra_val = """    @model_validator(mode="after")
    def _validate_transition_and_evidence(self) -> "TaskStatusChangedPayload":
        from_st = TaskStatus(self.from_status) if self.from_status is not None else None
        allowed = LEGAL_TASK_TRANSITIONS.get(from_st, set())
        if self.to_status not in allowed:
            raise ValueError(f"Illegal task transition: {self.from_status} -> {self.to_status}")
        if self.to_status == TaskStatus.VERIFIED and not self.evidence_refs:
            raise ValueError("Transition to 'Verified' requires evidence_refs")
        return self"""

        plines, _ = _render_py_model(resolver, pfile, cls_name, pschema, {}, extra_validators=extra_val)
        lines.extend(plines)
        lines.extend(["", ""])

        # Specific typed Event class inheriting QagBaseModel (avoids mypy subclass override errors)
        evt_cls = _pascal_case(etype) + "Event"
        event_class_names.append(evt_cls)
        lines.append(f"class {evt_cls}(QagBaseModel):")
        lines.append(f"    id: EntityId")
        lines.append(f"    project_id: EntityId")
        lines.append(f"    sequence: Annotated[int, Field(ge=1)]")
        lines.append(f"    type: Literal[{etype!r}] = {etype!r}")
        lines.append(f"    occurred_at: Timestamp")
        if "task_id" in bprops and bprops["task_id"].get("type") == "string":
            lines.append("    task_id: EntityId")
        else:
            lines.append("    task_id: EntityId | None = None")
        if "attempt" in bprops and bprops["attempt"].get("type") == "integer":
            min_v = bprops["attempt"].get("minimum", 1)
            lines.append(f"    attempt: Annotated[int, Field(ge={min_v})]")
        else:
            lines.append("    attempt: Annotated[int, Field(ge=1)] | None = None")
        lines.append("    actor: Actor")
        lines.append(f"    payload: {cls_name}")
        lines.append("    schema_version: SchemaVersion = 1")
        lines.extend(["", ""])

    lines.append(
        "ProjectEvent = Annotated[Union[" + ", ".join(event_class_names) + '], Field(discriminator="type")]'
    )
    lines.append("ProjectEventAdapter: TypeAdapter[ProjectEvent] = TypeAdapter(ProjectEvent)")
    lines.extend(
        [
            "",
            "",
            "_EVENT_VALIDATOR: Draft202012Validator | None = None",
            "",
            "",
            "def _get_event_validator() -> Draft202012Validator:",
            "    global _EVENT_VALIDATOR",
            "    if _EVENT_VALIDATOR is not None:",
            "        return _EVENT_VALIDATOR",
            "    packages_dir = pathlib.Path(__file__).resolve().parents[3]",
            "    registry: Registry[Any] = Registry()",
            '    for schema_path in sorted(packages_dir.rglob("*.schema.json")):',
            '        raw = json.loads(schema_path.read_text(encoding="utf-8"))',
            "        resource = Resource.from_contents(raw)",
            "        registry = registry.with_resource(schema_path.resolve().as_uri(), resource)",
            '        if "$id" in raw:',
            '            registry = registry.with_resource(raw["$id"], resource)',
            '    event_schema = json.loads((packages_dir / "event-schemas/schemas/event.schema.json").read_text(encoding="utf-8"))',
            "    _EVENT_VALIDATOR = Draft202012Validator(event_schema, registry=registry)",
            "    return _EVENT_VALIDATOR",
            "",
            "",
            "def validate_event_against_schema(event_data: dict[str, Any]) -> None:",
            '    """Validate an event envelope + payload directly against event.schema.json (Draft 2020-12)."""',
            "    _get_event_validator().validate(event_data)",
            "",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def generate_api_contracts_py(resolver: SchemaResolver) -> str:
    lines: list[str] = [
        HEADER_PY,
        "from __future__ import annotations",
        "",
        "from enum import StrEnum",
        "from typing import Annotated, Literal",
        "",
        "from pydantic import AfterValidator, EmailStr, Field, model_validator",
        "from qag_shared_types.models import (",
        "    Approval,",
        "    ApprovalDecision,",
        "    Attempt,",
        "    CertaintyLabel,",
        "    ChangeRecord,",
        "    Decision,",
        "    EntityId,",
        "    Evidence,",
        "    FileChangeType,",
        "    Finding,",
        "    PlanRevision,",
        "    Project,",
        "    ProjectPhase,",
        "    ProjectSettings,",
        "    QagBaseModel,",
        "    RelativePath,",
        "    SchemaVersion,",
        "    Task,",
        "    TaskDependency,",
        "    TaskStatus,",
        "    Timestamp,",
        "    TypedRef,",
        "    _ensure_unique,",
        ")",
        "from qag_event_schemas.models import ProjectEvent",
        "",
        "",
    ]

    # error-response.schema.json
    err_path = (PACKAGES / "api-contracts/schemas/error-response.schema.json").resolve()
    err_doc = resolver.files[err_path]
    lines.append("class ErrorCode(StrEnum):")
    for val in err_doc["properties"]["code"]["enum"]:
        lines.append(f"    {_enum_member_name(val)} = {val!r}")
    lines.extend(["", ""])
    # Replace inline enum ref on ErrorResponse.code via local override copy
    err_doc_mod = json.loads(json.dumps(err_doc))
    err_doc_mod["properties"]["code"] = {"type": "ErrorCodeAlias"}
    # Actually generate cleanly by building ErrorDetail & ErrorResponse
    mlines, _ = _render_py_model(resolver, err_path, "ErrorResponse", err_doc, {})
    # Replace Literal[...] for ErrorResponse.code with ErrorCode if preferred, or keep ErrorCode enum
    rendered_err = "\n".join(mlines)
    enum_lit = ", ".join(repr(v) for v in err_doc["properties"]["code"]["enum"])
    rendered_err = rendered_err.replace(f"code: Literal[{enum_lit}]", "code: ErrorCode")
    lines.append(rendered_err)
    lines.extend(["", ""])

    # auth.schema.json
    auth_path = (PACKAGES / "api-contracts/schemas/auth.schema.json").resolve()
    auth_doc = resolver.files[auth_path]
    for dname in ("LoginRequest", "RefreshRequest", "TokenResponse"):
        mlines, _ = _render_py_model(resolver, auth_path, dname, auth_doc["$defs"][dname], {})
        lines.extend(mlines)
        lines.extend(["", ""])

    # project.schema.json (API)
    proj_path = (PACKAGES / "api-contracts/schemas/project.schema.json").resolve()
    proj_doc = resolver.files[proj_path]
    local_defs = {
        "#/$defs/TaskCountsByStatus": "TaskCountsByStatus",
    }
    for dname in ("RegisterProjectRequest", "TaskCountsByStatus", "ProjectSummaryResponse"):
        mlines, _ = _render_py_model(resolver, proj_path, dname, proj_doc["$defs"][dname], local_defs)
        lines.extend(mlines)
        lines.extend(["", ""])

    # workspace-changes.schema.json
    wc_path = (PACKAGES / "api-contracts/schemas/workspace-changes.schema.json").resolve()
    wc_doc = resolver.files[wc_path]
    wc_defs = {
        "#/$defs/SyncChangeItem": "SyncChangeItem",
    }
    for dname in ("SyncChangeItem", "SyncChangesRequest", "SyncChangesResponse"):
        mlines, _ = _render_py_model(resolver, wc_path, dname, wc_doc["$defs"][dname], wc_defs)
        lines.extend(mlines)
        lines.extend(["", ""])

    # plan.schema.json, task-detail.schema.json, findings-response.schema.json
    for fname, cls_name in [
        ("plan.schema.json", "MasterPlanResponse"),
        ("task-detail.schema.json", "TaskDetailResponse"),
        ("findings-response.schema.json", "FindingsListResponse"),
    ]:
        fpath = (PACKAGES / "api-contracts/schemas" / fname).resolve()
        mlines, _ = _render_py_model(resolver, fpath, cls_name, resolver.files[fpath], {})
        lines.extend(mlines)
        lines.extend(["", ""])

    # approval.schema.json
    app_path = (PACKAGES / "api-contracts/schemas/approval.schema.json").resolve()
    app_doc = resolver.files[app_path]
    for dname in ("RecordApprovalRequest", "ApprovalResponse"):
        mlines, _ = _render_py_model(resolver, app_path, dname, app_doc["$defs"][dname], {})
        lines.extend(mlines)
        lines.extend(["", ""])

    # chat.schema.json
    chat_path = (PACKAGES / "api-contracts/schemas/chat.schema.json").resolve()
    chat_doc = resolver.files[chat_path]
    chat_defs = {
        "#/$defs/ChatCitation": "ChatCitation",
        "#/$defs/GroundedSegment": "GroundedSegment",
    }
    seg_validator = """    @model_validator(mode="after")
    def _validate_verified_fact_has_refs(self) -> GroundedSegment:
        if self.certainty == CertaintyLabel.VERIFIED_FACT and not self.record_refs:
            raise ValueError("verified_fact segment requires at least one record_ref")
        return self"""
    for dname in ("ChatRequest", "ChatCitation", "GroundedSegment", "ChatResponse"):
        ev = seg_validator if dname == "GroundedSegment" else ""
        mlines, _ = _render_py_model(
            resolver, chat_path, dname, chat_doc["$defs"][dname], chat_defs, extra_validators=ev
        )
        lines.extend(mlines)
        lines.extend(["", ""])

    # endpoints.schema.json (G-02)
    ep_path = (PACKAGES / "api-contracts/schemas/endpoints.schema.json").resolve()
    ep_doc = resolver.files[ep_path]
    ep_defs = {
        "#/$defs/PendingApprovalItem": "PendingApprovalItem",
    }
    for dname in (
        "RevokeTokenRequest",
        "RevokeTokenResponse",
        "ProjectListResponse",
        "PlanActionRequest",
        "TaskListResponse",
        "PendingApprovalItem",
        "ApprovalListResponse",
        "ArtifactDetailResponse",
        "EventListResponse",
        "ChangeListResponse",
        "UpdateSettingsRequest",
    ):
        mlines, _ = _render_py_model(resolver, ep_path, dname, ep_doc["$defs"][dname], ep_defs)
        lines.extend(mlines)
        lines.extend(["", ""])

    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# TypeScript Generation
# ---------------------------------------------------------------------------


def _ts_shared_ref_symbol(target_file: pathlib.Path, ptr: str) -> str | None:
    return _py_shared_ref_symbol(target_file, ptr)


def _render_ts_type(
    resolver: SchemaResolver,
    current_file: pathlib.Path,
    prop_name: str,
    prop_schema: dict[str, Any],
    nested_interfaces: list[tuple[str, dict[str, Any]]],
    parent_name: str,
    known_local_defs: dict[str, str],
) -> str:
    if "$ref" in prop_schema:
        tf, ptr, target = resolver.resolve_ref(current_file, prop_schema["$ref"])
        if tf == current_file and ptr in known_local_defs:
            return known_local_defs[ptr]
        sym = _ts_shared_ref_symbol(tf, ptr)
        if sym:
            return sym
        return _render_ts_type(resolver, tf, prop_name, target, nested_interfaces, parent_name, known_local_defs)

    if "const" in prop_schema:
        v = prop_schema["const"]
        return json.dumps(v)

    if "oneOf" in prop_schema:
        parts = [
            _render_ts_type(
                resolver, current_file, f"{prop_name}_{i}", s, nested_interfaces, parent_name, known_local_defs
            )
            for i, s in enumerate(prop_schema["oneOf"])
        ]
        return " | ".join(parts)

    stype = prop_schema.get("type")
    if isinstance(stype, list):
        nullable = "null" in stype
        non_null = [t for t in stype if t != "null"]
        if len(non_null) == 1:
            sub = {k: v for k, v in prop_schema.items() if k != "type"}
            sub["type"] = non_null[0]
            base = _render_ts_type(
                resolver, current_file, prop_name, sub, nested_interfaces, parent_name, known_local_defs
            )
            return f"{base} | null" if nullable else base

    if stype == "null":
        return "null"

    if "enum" in prop_schema:
        return " | ".join(json.dumps(v) for v in prop_schema["enum"])

    if stype == "string":
        return "string"
    if stype in {"integer", "number"}:
        return "number"
    if stype == "boolean":
        return "boolean"
    if stype == "array":
        it = _render_ts_type(
            resolver,
            current_file,
            f"{prop_name}_item",
            prop_schema.get("items", {}),
            nested_interfaces,
            parent_name,
            known_local_defs,
        )
        return f"Array<{it}>" if "|" in it else f"{it}[]"
    if stype == "object":
        if prop_schema.get("additionalProperties") is True or "properties" not in prop_schema:
            return "Record<string, unknown>"
        nested_name = f"{parent_name}{_pascal_case(prop_name)}"
        rename_map = {
            "FindingProposedFix": "ProposedFix",
            "AgentInputReworkContext": "ReworkContext",
            "AgentOutputMetrics": "AgentMetrics",
            "ErrorResponseDetailsItem": "ErrorDetail",
            "RegisterProjectRequestRequirementTextsItem": "RequirementInput",
            "SyncChangesResponseConflictsItem": "ChangeConflict",
            "VerificationPassedPayloadCriteriaResultsItem": "CriterionResult",
            "ChangeDetectedPayloadChangesItem": "DetectedChangeItem",
        }
        nested_name = rename_map.get(nested_name, nested_name)
        nested_interfaces.append((nested_name, prop_schema))
        return nested_name
    return "unknown"


def _render_ts_interface(
    resolver: SchemaResolver,
    current_file: pathlib.Path,
    name: str,
    schema: dict[str, Any],
    known_local_defs: dict[str, str],
) -> list[str]:
    nested: list[tuple[str, dict[str, Any]]] = []
    required = set(schema.get("required", []))
    props: dict[str, dict[str, Any]] = schema.get("properties", {})
    body: list[str] = []
    for pname, pschema in props.items():
        tt = _render_ts_type(resolver, current_file, pname, pschema, nested, name, known_local_defs)
        opt = "" if pname in required else "?"
        body.append(f"  {pname}{opt}: {tt};")

    out: list[str] = []
    for nname, nschema in nested:
        out.extend(_render_ts_interface(resolver, current_file, nname, nschema, known_local_defs))
        out.append("")
    out.append(f"export interface {name} {{")
    out.extend(body)
    out.append("}")
    return out


def generate_shared_types_ts(resolver: SchemaResolver) -> str:
    common_path = (PACKAGES / "shared-types/schemas/common.schema.json").resolve()
    common = resolver.files[common_path]
    defs = common["$defs"]
    lines: list[str] = [HEADER_TS]

    for dname, dschema in defs.items():
        if dname in {"Actor", "FileRef"}:
            continue
        if "enum" in dschema:
            vals = " | ".join(json.dumps(v) for v in dschema["enum"])
            lines.append(f"export type {dname} = {vals};")
        elif dschema.get("type") == "string":
            lines.append(f"export type {dname} = string;")
        elif dschema.get("type") == "integer":
            lines.append(f"export type {dname} = number;")
    lines.append("")

    for dname in ("Actor", "FileRef"):
        lines.extend(_render_ts_interface(resolver, common_path, dname, defs[dname], {}))
        lines.append("")

    task_path = (PACKAGES / "shared-types/schemas/task.schema.json").resolve()
    task_doc = resolver.files[task_path]
    lines.extend(_render_ts_interface(resolver, task_path, "Task", task_doc, {}))
    lines.append("")
    for dname in ("TaskDependency", "TaskTransition"):
        lines.extend(_render_ts_interface(resolver, task_path, dname, task_doc["$defs"][dname], {}))
        lines.append("")

    for fname, cls_name in [
        ("attempt.schema.json", "Attempt"),
        ("evidence.schema.json", "Evidence"),
        ("change-record.schema.json", "ChangeRecord"),
        ("normalized-finding.schema.json", "NormalizedToolFinding"),
        ("finding.schema.json", "Finding"),
    ]:
        fpath = (PACKAGES / "shared-types/schemas" / fname).resolve()
        lines.extend(_render_ts_interface(resolver, fpath, cls_name, resolver.files[fpath], {}))
        lines.append("")

    ai_path = (PACKAGES / "shared-types/schemas/agent-input.schema.json").resolve()
    ai_doc = resolver.files[ai_path]
    for dname in ("AgentPermissions", "ExecutionLimits"):
        lines.extend(_render_ts_interface(resolver, ai_path, dname, ai_doc["$defs"][dname], {}))
        lines.append("")
    lines.extend(_render_ts_interface(resolver, ai_path, "AgentInput", ai_doc, {}))
    lines.append("")

    ao_path = (PACKAGES / "shared-types/schemas/agent-output.schema.json").resolve()
    ao_doc = resolver.files[ao_path]
    for dname in ("ReportedChange", "EvidenceAttachment", "HandoffRequest", "AgentError"):
        lines.extend(_render_ts_interface(resolver, ao_path, dname, ao_doc["$defs"][dname], {}))
        lines.append("")
    lines.extend(_render_ts_interface(resolver, ao_path, "AgentOutput", ao_doc, {}))
    lines.append("")

    proj_path = (PACKAGES / "shared-types/schemas/project.schema.json").resolve()
    proj_doc = resolver.files[proj_path]
    for dname in ("ProjectSettings", "Project", "Requirement", "Decision", "Approval", "AuditLog", "PlanRevision"):
        lines.extend(_render_ts_interface(resolver, proj_path, dname, proj_doc["$defs"][dname], {}))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def generate_event_schemas_ts(resolver: SchemaResolver) -> str:
    env_path = (PACKAGES / "event-schemas/schemas/event-envelope.schema.json").resolve()
    env_doc = resolver.files[env_path]
    event_types = env_doc["$defs"]["EventType"]["enum"]

    lines: list[str] = [
        HEADER_TS,
        "import type {",
        "  Actor,",
        "  AgentIdentifier,",
        "  ApprovalDecision,",
        "  EntityId,",
        "  ExecutionLimits,",
        "  FileChangeType,",
        "  Priority,",
        "  RelativePath,",
        "  SchemaVersion,",
        "  ScopeGlob,",
        "  TaskStatus,",
        "  Timestamp,",
        "  ToolName,",
        "  TypedRef,",
        "} from '@qag/shared-types';",
        "",
        "export type EventType =",
    ]
    for idx, et in enumerate(event_types):
        sep = ";" if idx == len(event_types) - 1 else ""
        lines.append(f"  | {json.dumps(et)}{sep}")
    lines.append("")

    env_lines = _render_ts_interface(resolver, env_path, "EventEnvelope", env_doc, {})
    env_lines = [
        line.replace(
            "export interface EventEnvelope {",
            "export interface EventEnvelope<TPayload = Record<string, unknown>> {",
        ).replace("  payload: Record<string, unknown>;", "  payload: TPayload;")
        for line in env_lines
    ]
    lines.extend(env_lines)
    lines.append("")

    event_doc_path = (PACKAGES / "event-schemas/schemas/event.schema.json").resolve()
    event_doc = resolver.files[event_doc_path]
    union_branches = event_doc["allOf"][1]["oneOf"]

    event_classes: list[str] = []
    for branch in union_branches:
        bprops = branch["properties"]
        etype = bprops["type"]["const"]
        pfile, _, pschema = resolver.resolve_ref(event_doc_path, bprops["payload"]["$ref"])
        cls_name = _pascal_case(etype) + "Payload"
        lines.extend(_render_ts_interface(resolver, pfile, cls_name, pschema, {}))
        lines.append("")

        evt_cls = _pascal_case(etype) + "Event"
        event_classes.append(evt_cls)
        lines.append(f"export interface {evt_cls} extends EventEnvelope<{cls_name}> {{")
        lines.append(f"  type: {json.dumps(etype)};")
        if "task_id" in bprops:
            tid_t = bprops["task_id"].get("type")
            lines.append("  task_id: EntityId;" if tid_t == "string" else "  task_id: EntityId | null;")
        if "attempt" in bprops:
            att_t = bprops["attempt"].get("type")
            lines.append("  attempt: number;" if att_t == "integer" else "  attempt: number | null;")
        lines.append(f"  payload: {cls_name};")
        lines.append("}")
        lines.append("")

    lines.append("export type ProjectEvent =")
    for idx, ec in enumerate(event_classes):
        sep = ";" if idx == len(event_classes) - 1 else ""
        lines.append(f"  | {ec}{sep}")

    return "\n".join(lines).rstrip() + "\n"


def generate_api_contracts_ts(resolver: SchemaResolver) -> str:
    lines: list[str] = [
        HEADER_TS,
        "import type {",
        "  Approval,",
        "  ApprovalDecision,",
        "  Attempt,",
        "  CertaintyLabel,",
        "  ChangeRecord,",
        "  Decision,",
        "  EntityId,",
        "  Evidence,",
        "  FileChangeType,",
        "  Finding,",
        "  FindingCategory,",
        "  FindingStatus,",
        "  PlanRevision,",
        "  Priority,",
        "  Project,",
        "  ProjectPhase,",
        "  ProjectSettings,",
        "  RelativePath,",
        "  SchemaVersion,",
        "  Severity,",
        "  Task,",
        "  TaskDependency,",
        "  TaskStatus,",
        "  Timestamp,",
        "  TypedRef,",
        "} from '@qag/shared-types';",
        "import type { ProjectEvent } from '@qag/event-schemas';",
        "",
    ]

    err_path = (PACKAGES / "api-contracts/schemas/error-response.schema.json").resolve()
    err_doc = resolver.files[err_path]
    lines.append("export type ErrorCode =")
    codes = err_doc["properties"]["code"]["enum"]
    for idx, c in enumerate(codes):
        sep = ";" if idx == len(codes) - 1 else ""
        lines.append(f"  | {json.dumps(c)}{sep}")
    lines.append("")
    lines.extend(_render_ts_interface(resolver, err_path, "ErrorResponse", err_doc, {}))
    lines.append("")

    auth_path = (PACKAGES / "api-contracts/schemas/auth.schema.json").resolve()
    auth_doc = resolver.files[auth_path]
    for dname in ("LoginRequest", "RefreshRequest", "TokenResponse"):
        lines.extend(_render_ts_interface(resolver, auth_path, dname, auth_doc["$defs"][dname], {}))
        lines.append("")

    proj_path = (PACKAGES / "api-contracts/schemas/project.schema.json").resolve()
    proj_doc = resolver.files[proj_path]
    for dname in ("RegisterProjectRequest", "TaskCountsByStatus", "ProjectSummaryResponse"):
        lines.extend(
            _render_ts_interface(
                resolver, proj_path, dname, proj_doc["$defs"][dname], {"#/$defs/TaskCountsByStatus": "TaskCountsByStatus"}
            )
        )
        lines.append("")

    wc_path = (PACKAGES / "api-contracts/schemas/workspace-changes.schema.json").resolve()
    wc_doc = resolver.files[wc_path]
    for dname in ("SyncChangeItem", "SyncChangesRequest", "SyncChangesResponse"):
        lines.extend(
            _render_ts_interface(
                resolver, wc_path, dname, wc_doc["$defs"][dname], {"#/$defs/SyncChangeItem": "SyncChangeItem"}
            )
        )
        lines.append("")

    for fname, cls_name in [
        ("plan.schema.json", "MasterPlanResponse"),
        ("task-detail.schema.json", "TaskDetailResponse"),
        ("findings-response.schema.json", "FindingsListResponse"),
    ]:
        fpath = (PACKAGES / "api-contracts/schemas" / fname).resolve()
        lines.extend(_render_ts_interface(resolver, fpath, cls_name, resolver.files[fpath], {}))
        lines.append("")

    app_path = (PACKAGES / "api-contracts/schemas/approval.schema.json").resolve()
    app_doc = resolver.files[app_path]
    for dname in ("RecordApprovalRequest", "ApprovalResponse"):
        lines.extend(_render_ts_interface(resolver, app_path, dname, app_doc["$defs"][dname], {}))
        lines.append("")

    chat_path = (PACKAGES / "api-contracts/schemas/chat.schema.json").resolve()
    chat_doc = resolver.files[chat_path]
    chat_defs = {"#/$defs/ChatCitation": "ChatCitation", "#/$defs/GroundedSegment": "GroundedSegment"}
    for dname in ("ChatRequest", "ChatCitation", "GroundedSegment", "ChatResponse"):
        lines.extend(_render_ts_interface(resolver, chat_path, dname, chat_doc["$defs"][dname], chat_defs))
        lines.append("")

    ep_path = (PACKAGES / "api-contracts/schemas/endpoints.schema.json").resolve()
    ep_doc = resolver.files[ep_path]
    ep_defs = {"#/$defs/PendingApprovalItem": "PendingApprovalItem"}
    for dname in (
        "RevokeTokenRequest",
        "RevokeTokenResponse",
        "ProjectListResponse",
        "PlanActionRequest",
        "TaskListResponse",
        "PendingApprovalItem",
        "ApprovalListResponse",
        "ArtifactDetailResponse",
        "EventListResponse",
        "ChangeListResponse",
        "UpdateSettingsRequest",
    ):
        lines.extend(_render_ts_interface(resolver, ep_path, dname, ep_doc["$defs"][dname], ep_defs))
        lines.append("")

    lines.extend(
        [
            "export interface ListFindingsQuery {",
            "  severity?: Severity;",
            "  category?: FindingCategory;",
            "  status?: FindingStatus;",
            "  task_id?: EntityId;",
            "  limit?: number;",
            "  cursor?: string;",
            "}",
            "",
            "export interface ListTasksQuery {",
            "  status?: TaskStatus;",
            "  priority?: Priority;",
            "}",
        ]
    )
    return "\n".join(lines).rstrip() + "\n"


def generate_api_client_ts() -> str:
    oa = _load_yaml(PACKAGES / "api-contracts/openapi.yaml")
    paths = oa["paths"]

    # Map openapi operationId -> method metadata from openapi.yaml so drift in paths/methods/operationIds updates client
    op_entries: list[tuple[str, str, str]] = []
    for path_str, methods in paths.items():
        for method, spec in methods.items():
            op_id = spec["operationId"]
            op_entries.append((op_id, method.upper(), path_str))

    expected_ops = {
        "authLogin": ("POST", "/auth/login"),
        "authRefresh": ("POST", "/auth/refresh"),
        "revokeToken": ("POST", "/auth/revoke"),
        "listProjects": ("GET", "/projects"),
        "registerProject": ("POST", "/projects"),
        "getProjectSummary": ("GET", "/projects/{id}"),
        "listWorkspaceChanges": ("GET", "/projects/{id}/changes"),
        "syncWorkspaceChanges": ("POST", "/projects/{id}/changes"),
        "getProjectPlan": ("GET", "/projects/{id}/plan"),
        "createOrSubmitPlan": ("POST", "/projects/{id}/plan"),
        "listProjectTasks": ("GET", "/projects/{id}/tasks"),
        "getTaskDetail": ("GET", "/projects/{id}/tasks/{task_id}"),
        "listProjectApprovals": ("GET", "/projects/{id}/approvals"),
        "recordApproval": ("POST", "/projects/{id}/approvals"),
        "listProjectFindings": ("GET", "/projects/{id}/findings"),
        "queryProjectChat": ("POST", "/projects/{id}/chat"),
        "listProjectEvents": ("GET", "/projects/{id}/events"),
        "streamProjectEvents": ("GET", "/projects/{id}/events/stream"),
        "getArtifactDetail": ("GET", "/projects/{id}/artifacts/{artifact_id}"),
        "getProjectSettings": ("GET", "/projects/{id}/settings"),
        "updateProjectSettings": ("PATCH", "/projects/{id}/settings"),
    }
    actual_ops = {op_id: (m, p) for op_id, m, p in op_entries}
    if actual_ops != expected_ops:
        raise RuntimeError(f"OpenAPI operations changed: {actual_ops} != {expected_ops}")

    return f'''{HEADER_TS}import type {{
  ApprovalListResponse,
  ApprovalResponse,
  ArtifactDetailResponse,
  ChangeListResponse,
  ChatRequest,
  ChatResponse,
  ErrorResponse,
  EventListResponse,
  FindingsListResponse,
  ListFindingsQuery,
  ListTasksQuery,
  LoginRequest,
  MasterPlanResponse,
  PlanActionRequest,
  ProjectListResponse,
  ProjectSummaryResponse,
  RecordApprovalRequest,
  RefreshRequest,
  RegisterProjectRequest,
  RevokeTokenRequest,
  RevokeTokenResponse,
  SyncChangesRequest,
  SyncChangesResponse,
  TaskDetailResponse,
  TaskListResponse,
  TokenResponse,
  UpdateSettingsRequest,
}} from './index.js';
import type {{ EntityId, ProjectSettings }} from '@qag/shared-types';

export type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

export class QagApiError extends Error {{
  public readonly status: number;
  public readonly payload: ErrorResponse | null;

  constructor(status: number, payload: ErrorResponse | null, fallbackMessage: string) {{
    super(payload?.message ?? fallbackMessage);
    this.name = 'QagApiError';
    this.status = status;
    this.payload = payload;
  }}
}}

export class QagAuthenticationError extends QagApiError {{
  constructor(payload: ErrorResponse | null, fallbackMessage: string) {{
    super(401, payload, fallbackMessage);
    this.name = 'QagAuthenticationError';
  }}
}}

export interface AgentSessionSummary {{
  id: string;
  project_id: string;
  user_id: string;
  agent_name: string;
  environment: string;
  client_kind: string;
  status: 'active' | 'idle' | 'closed' | 'expired';
  current_task_id?: string | null;
  leased_scope: string[];
  started_at: string;
  last_heartbeat_at: string;
  ended_at?: string | null;
}}

export interface AgentSessionListResponse {{
  project_id: string;
  sessions: AgentSessionSummary[];
  total: number;
}}

export interface ReassessmentItem {{
  id: string;
  project_id: string;
  base_plan_version: number;
  applied_plan_version?: number | null;
  status: string;
  responsible_agent: string;
  confidence: number;
  uncertainties: string[];
  summary: string;
  observed_state: Record<string, unknown>;
  inconsistencies: Array<Record<string, unknown>>;
  proposed_changes: Array<Record<string, unknown>>;
  original_plan: Record<string, unknown>;
  proposed_plan: Record<string, unknown>;
  decision_comment?: string | null;
  created_at: string;
  decided_at?: string | null;
}}

export interface ReassessmentListResponse {{
  project_id: string;
  reassessments: ReassessmentItem[];
  total: number;
}}

export interface RoutingObservabilityResponse {{
  project_id: string;
  models: Array<{{
    provider: string;
    model_id: string;
    host_compatibility: string;
    available: boolean;
    unavailable_reason?: string | null;
    requires_consent: boolean;
    consent_granted: boolean;
    historical_success_rate?: number | null;
    sample_count: number;
  }}>;
  agents: Array<{{
    agent_id: string;
    kind: string;
    environment: string;
    available: boolean;
    supported_tools: string[];
    read_only: boolean;
  }}>;
  recent_routing_decisions: Array<{{
    id: string;
    task_id: string | null;
    rationale: string;
    created_at: string;
  }}>;
}}

export interface RoutingDecisionResponse {{
  decision_id: string;
  project_id: string;
  task_id: string;
  primary: {{
    agent_id: string;
    agent_kind: string;
    provider?: string | null;
    model_id?: string | null;
    tools: string[];
    score: number;
    reasons: string[];
  }};
  fallback?: {{
    agent_id: string;
    provider?: string | null;
    model_id?: string | null;
  }} | null;
  rejected: Array<{{ candidate: string; reason: string }}>;
  requires_human_approval: boolean;
  rationale: string;
}}

export interface AutonomousExecutionResponse {{
  project_id: string;
  task_id: string;
  status: string;
  task_status: string;
  attempts_used: number;
  rolled_back_files: string[];
  approval_id?: string | null;
  reason: string;
}}

export interface QagApiClientOptions {{
  baseUrl: string;
  getAccessToken?: () => Promise<string | null> | string | null;
  refreshAccessToken?: (rejectedAccessToken: string | null) => Promise<string>;
  onAuthenticationFailure?: () => Promise<void> | void;
  onDiagnostic?: (event: string, details: Record<string, unknown>) => void;
  fetchImpl?: FetchLike;
}}

export const OPENAPI_SERVER_BASE = {json.dumps(oa['servers'][0]['url'])};

export class QagApiClient {{
  private readonly baseUrl: string;
  private readonly getAccessToken?: () => Promise<string | null> | string | null;
  private readonly refreshAccessToken?: (rejectedAccessToken: string | null) => Promise<string>;
  private readonly onAuthenticationFailure?: () => Promise<void> | void;
  private readonly onDiagnostic?: (event: string, details: Record<string, unknown>) => void;
  private readonly fetchImpl: FetchLike;

  constructor(options: QagApiClientOptions) {{
    this.baseUrl = options.baseUrl.replace(/\\/+$/, '');
    this.getAccessToken = options.getAccessToken;
    this.refreshAccessToken = options.refreshAccessToken;
    this.onAuthenticationFailure = options.onAuthenticationFailure;
    this.onDiagnostic = options.onDiagnostic;
    this.fetchImpl = options.fetchImpl ?? ((input, init) => fetch(input, init));
  }}

  private async request<T>(
    method: string,
    path: string,
    opts?: {{
      body?: unknown;
      idempotencyKey?: string;
      requiresAuth?: boolean;
      query?: Record<string, string | number | undefined>;
      signal?: AbortSignal;
    }},
  ): Promise<T> {{
    const url = new URL(`${{this.baseUrl}}${{path}}`);
    if (opts?.query) {{
      for (const [k, v] of Object.entries(opts.query)) {{
        if (v !== undefined) {{
          url.searchParams.set(k, String(v));
        }}
      }}
    }}

    const execute = async (overrideToken?: string): Promise<{{ response: Response; usedToken: string | null }}> => {{
      const headers: Record<string, string> = {{
        Accept: 'application/json',
      }};
      if (opts?.body !== undefined) {{
        headers['Content-Type'] = 'application/json';
      }}
      if (opts?.idempotencyKey) {{
        headers['Idempotency-Key'] = opts.idempotencyKey;
      }}
      let usedToken: string | null = null;
      if (opts?.requiresAuth !== false) {{
        usedToken = overrideToken ?? (this.getAccessToken ? await this.getAccessToken() : null);
        if (usedToken) {{
          headers['Authorization'] = `Bearer ${{usedToken}}`;
        }}
      }}
      const response = await this.fetchImpl(url.toString(), {{
        method,
        headers,
        body: opts?.body !== undefined ? JSON.stringify(opts.body) : undefined,
        signal: opts?.signal,
      }});
      return {{ response, usedToken }};
    }};

    let {{ response, usedToken }} = await execute();
    if (response.status === 401 && opts?.requiresAuth !== false) {{
      if (this.refreshAccessToken) {{
        this.onDiagnostic?.('api.auth_refresh.required', {{ method, path }});
        const freshToken = await this.refreshAccessToken(usedToken);
        this.onDiagnostic?.('api.request.retrying', {{ method, path }});
        ({{ response, usedToken }} = await execute(freshToken));
      }}
    }}

    if (!response.ok) {{
      let parsed: ErrorResponse | null = null;
      try {{
        parsed = (await response.json()) as ErrorResponse;
      }} catch {{
        parsed = null;
      }}
      if (response.status === 401) {{
        await this.onAuthenticationFailure?.();
        throw new QagAuthenticationError(parsed, `HTTP 401 on ${{method}} ${{path}}`);
      }}
      throw new QagApiError(response.status, parsed, `HTTP ${{response.status}} on ${{method}} ${{path}}`);
    }}

    return (await response.json()) as T;
  }}

  /** POST /auth/login */
  authLogin(body: LoginRequest, signal?: AbortSignal): Promise<TokenResponse> {{
    return this.request<TokenResponse>('POST', '/auth/login', {{
      body,
      requiresAuth: false,
      signal,
    }});
  }}

  /** Build GET /auth/google/start URL for browser-based Google OAuth */
  getGoogleOAuthStartUrl(client: 'web' | 'vscode_extension', redirectTo: string): string {{
    const params = new URLSearchParams({{ client, redirect_to: redirectTo }});
    return `${{this.baseUrl}}/auth/google/start?${{params.toString()}}`;
  }}

  /** POST /auth/google/exchange */
  authGoogleExchange(
    body: {{ code: string }},
    signal?: AbortSignal,
  ): Promise<TokenResponse & {{ user?: {{ id: string; email: string; display_name: string }} }}> {{
    return this.request<TokenResponse & {{ user?: {{ id: string; email: string; display_name: string }} }}>(
      'POST',
      '/auth/google/exchange',
      {{
        body,
        requiresAuth: false,
        signal,
      }},
    );
  }}

  /** POST /auth/refresh */
  authRefresh(body: RefreshRequest, signal?: AbortSignal): Promise<TokenResponse> {{
    return this.request<TokenResponse>('POST', '/auth/refresh', {{
      body,
      requiresAuth: false,
      signal,
    }});
  }}

  /** POST /projects */
  registerProject(
    body: RegisterProjectRequest,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<ProjectSummaryResponse> {{
    return this.request<ProjectSummaryResponse>('POST', '/projects', {{
      body,
      idempotencyKey,
      signal,
    }});
  }}

  /** GET /projects/{{id}} */
  getProjectSummary(projectId: EntityId, signal?: AbortSignal): Promise<ProjectSummaryResponse> {{
    return this.request<ProjectSummaryResponse>('GET', `/projects/${{encodeURIComponent(projectId)}}`, {{
      signal,
    }});
  }}

  /** POST /projects/{{id}}/changes */
  syncWorkspaceChanges(
    projectId: EntityId,
    body: SyncChangesRequest,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<SyncChangesResponse> {{
    return this.request<SyncChangesResponse>(
      'POST',
      `/projects/${{encodeURIComponent(projectId)}}/changes`,
      {{
        body,
        idempotencyKey,
        signal,
      }},
    );
  }}

  /** GET /projects/{{id}}/plan */
  getProjectPlan(projectId: EntityId, signal?: AbortSignal): Promise<MasterPlanResponse> {{
    return this.request<MasterPlanResponse>(
      'GET',
      `/projects/${{encodeURIComponent(projectId)}}/plan`,
      {{ signal }},
    );
  }}

  /** GET /projects/{{id}}/tasks/{{task_id}} */
  getTaskDetail(
    projectId: EntityId,
    taskId: EntityId,
    signal?: AbortSignal,
  ): Promise<TaskDetailResponse> {{
    return this.request<TaskDetailResponse>(
      'GET',
      `/projects/${{encodeURIComponent(projectId)}}/tasks/${{encodeURIComponent(taskId)}}`,
      {{ signal }},
    );
  }}

  /** POST /projects/{{id}}/approvals */
  recordApproval(
    projectId: EntityId,
    body: RecordApprovalRequest,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<ApprovalResponse> {{
    return this.request<ApprovalResponse>(
      'POST',
      `/projects/${{encodeURIComponent(projectId)}}/approvals`,
      {{
        body,
        idempotencyKey,
        signal,
      }},
    );
  }}

  /** GET /projects/{{id}}/findings */
  listProjectFindings(
    projectId: EntityId,
    query?: ListFindingsQuery,
    signal?: AbortSignal,
  ): Promise<FindingsListResponse> {{
    return this.request<FindingsListResponse>(
      'GET',
      `/projects/${{encodeURIComponent(projectId)}}/findings`,
      {{
        query: query ? {{ ...query }} : undefined,
        signal,
      }},
    );
  }}

  /** POST /projects/{{id}}/chat */
  queryProjectChat(
    projectId: EntityId,
    body: ChatRequest,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<ChatResponse> {{
    return this.request<ChatResponse>('POST', `/projects/${{encodeURIComponent(projectId)}}/chat`, {{
      body,
      idempotencyKey,
      signal,
    }});
  }}

  /** POST /auth/revoke */
  revokeToken(body: RevokeTokenRequest, signal?: AbortSignal): Promise<RevokeTokenResponse> {{
    return this.request<RevokeTokenResponse>('POST', '/auth/revoke', {{ body, signal }});
  }}

  /** GET /projects */
  listProjects(signal?: AbortSignal): Promise<ProjectListResponse> {{
    return this.request<ProjectListResponse>('GET', '/projects', {{ signal }});
  }}

  /** GET /projects/{{id}}/changes */
  listWorkspaceChanges(projectId: EntityId, signal?: AbortSignal): Promise<ChangeListResponse> {{
    return this.request<ChangeListResponse>(
      'GET',
      `/projects/${{encodeURIComponent(projectId)}}/changes`,
      {{ signal }},
    );
  }}

  /** POST /projects/{{id}}/plan */
  createOrSubmitPlan(
    projectId: EntityId,
    body: PlanActionRequest,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<MasterPlanResponse> {{
    return this.request<MasterPlanResponse>(
      'POST',
      `/projects/${{encodeURIComponent(projectId)}}/plan`,
      {{ body, idempotencyKey, signal }},
    );
  }}

  /** GET /projects/{{id}}/tasks */
  listProjectTasks(
    projectId: EntityId,
    query?: ListTasksQuery,
    signal?: AbortSignal,
  ): Promise<TaskListResponse> {{
    return this.request<TaskListResponse>(
      'GET',
      `/projects/${{encodeURIComponent(projectId)}}/tasks`,
      {{ query: query ? {{ ...query }} : undefined, signal }},
    );
  }}

  /** GET /projects/{{id}}/approvals */
  listProjectApprovals(projectId: EntityId, signal?: AbortSignal): Promise<ApprovalListResponse> {{
    return this.request<ApprovalListResponse>(
      'GET',
      `/projects/${{encodeURIComponent(projectId)}}/approvals`,
      {{ signal }},
    );
  }}

  /** GET /projects/{{id}}/events */
  listProjectEvents(
    projectId: EntityId,
    afterSequence?: number,
    signal?: AbortSignal,
  ): Promise<EventListResponse> {{
    return this.request<EventListResponse>(
      'GET',
      `/projects/${{encodeURIComponent(projectId)}}/events`,
      {{ query: afterSequence !== undefined ? {{ after_sequence: afterSequence }} : undefined, signal }},
    );
  }}

  /** GET /projects/{{id}}/artifacts/{{artifact_id}} */
  getArtifactDetail(
    projectId: EntityId,
    artifactId: EntityId,
    signal?: AbortSignal,
  ): Promise<ArtifactDetailResponse> {{
    return this.request<ArtifactDetailResponse>(
      'GET',
      `/projects/${{encodeURIComponent(projectId)}}/artifacts/${{encodeURIComponent(artifactId)}}`,
      {{ signal }},
    );
  }}

  /** GET /projects/{{id}}/settings */
  getProjectSettings(projectId: EntityId, signal?: AbortSignal): Promise<ProjectSettings> {{
    return this.request<ProjectSettings>(
      'GET',
      `/projects/${{encodeURIComponent(projectId)}}/settings`,
      {{ signal }},
    );
  }}

  /** PATCH /projects/{{id}}/settings */
  updateProjectSettings(
    projectId: EntityId,
    body: UpdateSettingsRequest,
    signal?: AbortSignal,
  ): Promise<ProjectSettings> {{
    return this.request<ProjectSettings>(
      'PATCH',
      `/projects/${{encodeURIComponent(projectId)}}/settings`,
      {{ body, signal }},
    );
  }}

  /** GET /projects/{{id}}/agents */
  listAgentSessions(projectId: EntityId, signal?: AbortSignal): Promise<AgentSessionListResponse> {{
    return this.request<AgentSessionListResponse>(
      'GET',
      `/projects/${{encodeURIComponent(projectId)}}/agents`,
      {{ signal }},
    );
  }}

  /** POST /projects/{{id}}/reassessments */
  triggerReassessment(
    projectId: EntityId,
    body: {{ workspace_path?: string | null }},
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<ReassessmentItem> {{
    return this.request<ReassessmentItem>(
      'POST',
      `/projects/${{encodeURIComponent(projectId)}}/reassessments`,
      {{ body, idempotencyKey, signal }},
    );
  }}

  /** GET /projects/{{id}}/reassessments */
  listReassessments(projectId: EntityId, signal?: AbortSignal): Promise<ReassessmentListResponse> {{
    return this.request<ReassessmentListResponse>(
      'GET',
      `/projects/${{encodeURIComponent(projectId)}}/reassessments`,
      {{ signal }},
    );
  }}

  /** POST /projects/{{id}}/reassessments/{{reassessment_id}}/decision */
  decideReassessment(
    projectId: EntityId,
    reassessmentId: string,
    body: {{ decision: 'approve' | 'reject' | 'partial'; approved_change_ids?: string[]; comment?: string | null }},
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<ReassessmentItem> {{
    return this.request<ReassessmentItem>(
      'POST',
      `/projects/${{encodeURIComponent(projectId)}}/reassessments/${{encodeURIComponent(reassessmentId)}}/decision`,
      {{ body, idempotencyKey, signal }},
    );
  }}

  /** POST /projects/{{id}}/ide-capabilities */
  reportIdeCapabilities(
    projectId: EntityId,
    body: {{
      session_id?: string | null;
      host_kind: 'vscode_lm' | 'antigravity' | 'unsupported';
      lm_api_available: boolean;
      chat_api_present: boolean;
      available: boolean;
      reason: string;
      models: Array<{{
        id: string;
        name: string;
        vendor: string;
        family: string;
        version: string;
        max_input_tokens: number;
        requires_user_consent: boolean;
      }}>;
    }},
    signal?: AbortSignal,
  ): Promise<{{ project_id: string; host_kind: string; available: boolean; model_count: number }}> {{
    return this.request(
      'POST',
      `/projects/${{encodeURIComponent(projectId)}}/ide-capabilities`,
      {{ body, signal }},
    );
  }}

  /** POST /projects/{{id}}/tasks/{{task_id}}/ide-assistance */
  submitIdeAssistance(
    projectId: EntityId,
    taskId: string,
    body: {{
      session_id?: string | null;
      provider: string;
      model: string;
      status: string;
      summary: string;
      proposed_changes: Array<{{ path: string; rationale: string }}>;
      verification_notes: string[];
      duration_ms: number;
      submit_for_verification?: boolean;
    }},
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<{{ project_id: string; task_id: string; evidence_id: string | null; task_status: string }}> {{
    return this.request(
      'POST',
      `/projects/${{encodeURIComponent(projectId)}}/tasks/${{encodeURIComponent(taskId)}}/ide-assistance`,
      {{ body, idempotencyKey, signal }},
    );
  }}

  /** GET /projects/{{id}}/routing */
  getRoutingObservability(
    projectId: EntityId,
    signal?: AbortSignal,
  ): Promise<RoutingObservabilityResponse> {{
    return this.request<RoutingObservabilityResponse>(
      'GET',
      `/projects/${{encodeURIComponent(projectId)}}/routing`,
      {{ signal }},
    );
  }}

  /** POST /projects/{{id}}/tasks/{{task_id}}/route */
  routeTask(
    projectId: EntityId,
    taskId: string,
    signal?: AbortSignal,
  ): Promise<RoutingDecisionResponse> {{
    return this.request<RoutingDecisionResponse>(
      'POST',
      `/projects/${{encodeURIComponent(projectId)}}/tasks/${{encodeURIComponent(taskId)}}/route`,
      {{ signal }},
    );
  }}

  /** POST /projects/{{id}}/tasks/{{task_id}}/execute */
  executeTask(
    projectId: EntityId,
    taskId: string,
    idempotencyKey: string,
    signal?: AbortSignal,
  ): Promise<AutonomousExecutionResponse> {{
    return this.request<AutonomousExecutionResponse>(
      'POST',
      `/projects/${{encodeURIComponent(projectId)}}/tasks/${{encodeURIComponent(taskId)}}/execute`,
      {{ idempotencyKey, signal }},
    );
  }}

  /** GET /projects/{{id}}/events/stream (SSE endpoint URL & raw Response opener) */
  buildEventStreamUrl(projectId: EntityId, lastEventId?: string | number | null): string {{
    const url = new URL(`${{this.baseUrl}}/projects/${{encodeURIComponent(projectId)}}/events/stream`);
    if (lastEventId !== undefined && lastEventId !== null && String(lastEventId) !== '') {{
      url.searchParams.set('last_event_id', String(lastEventId));
    }}
    return url.toString();
  }}

  async openEventStream(
    projectId: EntityId,
    opts?: {{ lastEventId?: string | number | null; signal?: AbortSignal }},
  ): Promise<Response> {{
    const headers: Record<string, string> = {{
      Accept: 'text/event-stream',
      'Cache-Control': 'no-cache',
    }};
    let usedToken: string | null = null;
    if (this.getAccessToken) {{
      usedToken = await this.getAccessToken();
      if (usedToken) headers['Authorization'] = `Bearer ${{usedToken}}`;
    }}
    if (
      opts?.lastEventId !== undefined &&
      opts.lastEventId !== null &&
      String(opts.lastEventId) !== ''
    ) {{
      headers['Last-Event-ID'] = String(opts.lastEventId);
    }}
    const open = () => this.fetchImpl(this.buildEventStreamUrl(projectId, opts?.lastEventId), {{
      method: 'GET',
      headers,
      signal: opts?.signal,
    }});
    let response = await open();
    if (response.status === 401 && this.refreshAccessToken) {{
      const freshToken = await this.refreshAccessToken(usedToken);
      headers['Authorization'] = `Bearer ${{freshToken}}`;
      response = await open();
    }}
    if (response.status === 401) {{
      await this.onAuthenticationFailure?.();
    }}
    return response;
  }}
}}
'''


def _write_or_check(outputs: dict[pathlib.Path, str], check: bool) -> int:
    drift: list[pathlib.Path] = []
    for target, content in outputs.items():
        if check:
            if not target.exists() or target.read_text(encoding="utf-8") != content:
                drift.append(target)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
    if check and drift:
        print("Codegen drift detected in:", file=sys.stderr)
        for d in drift:
            print(f"  - {d.relative_to(ROOT)}", file=sys.stderr)
        return 1
    action = "verified with zero drift" if check else "generated"
    print(f"Codegen {action}: {len(outputs)} files.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="QAG contract codegen")
    parser.add_argument("--check", action="store_true", help="Fail if generated outputs differ")
    args = parser.parse_args()

    resolver = SchemaResolver()

    outputs: dict[pathlib.Path, str] = {
        PACKAGES / "shared-types/python/qag_shared_types/__init__.py": (
            HEADER_PY + "from .models import *  # noqa: F403\n"
        ),
        PACKAGES / "shared-types/python/qag_shared_types/models.py": generate_shared_types_py(resolver),
        PACKAGES / "shared-types/src/index.ts": generate_shared_types_ts(resolver),
        PACKAGES / "event-schemas/python/qag_event_schemas/__init__.py": (
            HEADER_PY + "from .models import *  # noqa: F403\n"
        ),
        PACKAGES / "event-schemas/python/qag_event_schemas/models.py": generate_event_schemas_py(resolver),
        PACKAGES / "event-schemas/src/index.ts": generate_event_schemas_ts(resolver),
        PACKAGES / "api-contracts/python/qag_api_contracts/__init__.py": (
            HEADER_PY + "from .models import *  # noqa: F403\n"
        ),
        PACKAGES / "api-contracts/python/qag_api_contracts/models.py": generate_api_contracts_py(resolver),
        PACKAGES / "api-contracts/src/index.ts": generate_api_contracts_ts(resolver),
        PACKAGES / "api-contracts/src/client.ts": generate_api_client_ts(),
    }

    return _write_or_check(outputs, args.check)


if __name__ == "__main__":
    sys.exit(main())
