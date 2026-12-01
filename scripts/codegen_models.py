"""Generate Pydantic v2 models in core/contracts/generated.py from packages/ JSON Schemas."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGES_DIR = REPO_ROOT / "packages"
TARGET_FILE = REPO_ROOT / "core" / "contracts" / "generated.py"

SCHEMA_SOURCES: list[tuple[str, str | None]] = [
    ("shared-types/schemas/common.schema.json", None),
    ("shared-types/schemas/task.schema.json", "Task"),
    ("shared-types/schemas/attempt.schema.json", "Attempt"),
    ("shared-types/schemas/evidence.schema.json", "Evidence"),
    ("shared-types/schemas/change-record.schema.json", "ChangeRecord"),
    ("shared-types/schemas/normalized-finding.schema.json", "NormalizedToolFinding"),
    ("shared-types/schemas/finding.schema.json", "Finding"),
    ("shared-types/schemas/agent-input.schema.json", "AgentInput"),
    ("shared-types/schemas/agent-output.schema.json", "AgentOutput"),
    ("shared-types/schemas/project.schema.json", None),
    ("event-schemas/schemas/event-envelope.schema.json", "EventEnvelope"),
    ("event-schemas/schemas/payloads/agent-assigned.schema.json", "AgentAssignedPayload"),
    ("event-schemas/schemas/payloads/agent-started.schema.json", "AgentStartedPayload"),
    ("event-schemas/schemas/payloads/tool-started.schema.json", "ToolStartedPayload"),
    ("event-schemas/schemas/payloads/tool-finished.schema.json", "ToolFinishedPayload"),
    ("event-schemas/schemas/payloads/agent-handoff.schema.json", "AgentHandoffPayload"),
    ("event-schemas/schemas/payloads/agent-finished.schema.json", "AgentFinishedPayload"),
    ("event-schemas/schemas/payloads/verification-started.schema.json", "VerificationStartedPayload"),
    ("event-schemas/schemas/payloads/verification-passed.schema.json", "VerificationPassedPayload"),
    ("event-schemas/schemas/payloads/verification-failed.schema.json", "VerificationFailedPayload"),
    ("event-schemas/schemas/payloads/attempt-retry.schema.json", "AttemptRetryPayload"),
    ("event-schemas/schemas/payloads/task-status-changed.schema.json", "TaskStatusChangedPayload"),
    ("event-schemas/schemas/payloads/task-next-selected.schema.json", "TaskNextSelectedPayload"),
    ("event-schemas/schemas/payloads/change-detected.schema.json", "ChangeDetectedPayload"),
    ("event-schemas/schemas/payloads/approval-requested.schema.json", "ApprovalRequestedPayload"),
    ("event-schemas/schemas/payloads/approval-recorded.schema.json", "ApprovalRecordedPayload"),
    ("event-schemas/schemas/payloads/plan-revised.schema.json", "PlanRevisedPayload"),
    ("api-contracts/schemas/error-response.schema.json", "ErrorResponse"),
    ("api-contracts/schemas/auth.schema.json", None),
    ("api-contracts/schemas/project.schema.json", None),
    ("api-contracts/schemas/workspace-changes.schema.json", None),
    ("api-contracts/schemas/plan.schema.json", "MasterPlanResponse"),
    ("api-contracts/schemas/task-detail.schema.json", "TaskDetailResponse"),
    ("api-contracts/schemas/approval.schema.json", None),
    ("api-contracts/schemas/findings-response.schema.json", "FindingsListResponse"),
    ("api-contracts/schemas/chat.schema.json", None),
    ("api-contracts/schemas/endpoints.schema.json", None),
]


def _load_schemas() -> dict[Path, dict[str, Any]]:
    loaded: dict[Path, dict[str, Any]] = {}
    for rel, _ in SCHEMA_SOURCES:
        path = (PACKAGES_DIR / rel).resolve()
        loaded[path] = json.loads(path.read_text(encoding="utf-8"))
    event_union_path = (PACKAGES_DIR / "event-schemas/schemas/event.schema.json").resolve()
    loaded[event_union_path] = json.loads(event_union_path.read_text(encoding="utf-8"))
    return loaded


def _pascal(name: str) -> str:
    return "".join(part[:1].upper() + part[1:] for part in name.replace("-", "_").split("_"))


class Generator:
    """Emit Pydantic v2 Python code directly from JSON Schema sources."""

    def __init__(self, schemas: dict[Path, dict[str, Any]]) -> None:
        self.schemas = schemas
        self.ref_to_symbol: dict[tuple[Path, str], str] = {}
        self.lines: list[str] = []
        self.emitted_symbols: set[str] = set()
        self.deferred_models: list[str] = []
        self._register_symbols()

    def _register_symbols(self) -> None:
        event_union_path = (PACKAGES_DIR / "event-schemas/schemas/event.schema.json").resolve()
        self.ref_to_symbol[(event_union_path, "")] = "EventEnvelope"
        for rel, top_name in SCHEMA_SOURCES:
            path = (PACKAGES_DIR / rel).resolve()
            root = self.schemas[path]
            if top_name:
                self.ref_to_symbol[(path, "")] = top_name
            for def_name in root.get("$defs", {}):
                symbol = def_name
                if (path, f"/$defs/{def_name}") not in self.ref_to_symbol:
                    self.ref_to_symbol[(path, f"/$defs/{def_name}")] = symbol

    def _resolve_ref_symbol(self, ref: str, cur_path: Path) -> str | None:
        base, frag = urldefrag(ref)
        target_path = cur_path if not base else (cur_path.parent / base).resolve()
        return self.ref_to_symbol.get((target_path, frag))

    def _resolve_ref_schema(self, ref: str, cur_path: Path) -> tuple[Path, dict[str, Any]]:
        base, frag = urldefrag(ref)
        target_path = cur_path if not base else (cur_path.parent / base).resolve()
        node: Any = self.schemas[target_path]
        if frag:
            for part in frag.lstrip("/").split("/"):
                node = node[part]
        return target_path, node

    def generate(self) -> str:
        header = [
            '"""AUTO-GENERATED from packages/*/schemas/*.json via scripts/codegen_models.py.',
            "",
            "Do not edit manually; re-run `python scripts/codegen_models.py` after contract edits.",
            '"""',
            "",
            "from __future__ import annotations",
            "",
            "import re",
            "from datetime import datetime",
            "from enum import Enum, StrEnum",
            "from typing import Annotated, Any, Literal",
            "",
            "from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator",
            "",
            "",
            "def _regex_validator(pattern: str):",
            "    compiled = re.compile(pattern)",
            "    def _check(value: str) -> str:",
            "        if not compiled.search(value):",
            '            raise ValueError(f"String does not match pattern {pattern!r}")',
            "        return value",
            "    return AfterValidator(_check)",
            "",
            "",
            "",
            "def _serialize_contract_value(val: Any) -> Any:",
            "    if isinstance(val, ContractModel):",
            "        return val.model_dump_contract()",
            "    if isinstance(val, list):",
            "        return [_serialize_contract_value(item) for item in val]",
            "    if isinstance(val, dict):",
            "        return {k: _serialize_contract_value(v) for k, v in val.items()}",
            "    if isinstance(val, Enum):",
            "        return val.value",
            "    if isinstance(val, datetime):",
            "        dt = val if val.tzinfo else val.replace(tzinfo=None)",
            '        return val.isoformat().replace("+00:00", "Z") if val.tzinfo else dt.isoformat() + "Z"',
            "    return val",
            "",
            "",
            "class ContractModel(BaseModel):",
            '    """Strict base model disallowing unknown properties."""',
            "",
            '    model_config = ConfigDict(extra="forbid", populate_by_name=True, regex_engine="python-re")',
            "",
            "    def model_dump_contract(self) -> dict[str, Any]:",
            '        """Serialize model preserving JSON-Schema nullable fields and omitting unset optional fields."""',
            "        out: dict[str, Any] = {}",
            "        for name, field_info in type(self).model_fields.items():",
            "            val = getattr(self, name)",
            "            if val is None:",
            "                extra = field_info.json_schema_extra or {}",
            '                if isinstance(extra, dict) and extra.get("nullable"):',
            "                    out[name] = None",
            "                continue",
            "            out[name] = _serialize_contract_value(val)",
            "        return out",
            "",
        ]
        self.lines.extend(header)

        for rel, top_name in SCHEMA_SOURCES:
            path = (PACKAGES_DIR / rel).resolve()
            root = self.schemas[path]
            for def_name, def_schema in root.get("$defs", {}).items():
                self._emit_definition(def_name, def_schema, path)
            if top_name:
                self._emit_definition(top_name, root, path)

        self.lines.extend(self.deferred_models)
        return "\n".join(self.lines).rstrip() + "\n"

    def _emit_definition(self, name: str, schema: dict[str, Any], path: Path) -> None:
        if name in self.emitted_symbols:
            return
        self.emitted_symbols.add(name)

        if "enum" in schema and schema.get("type") == "string":
            self._emit_enum(name, schema)
            return

        if schema.get("type") == "object" or "properties" in schema:
            self._emit_object_model(name, schema, path)
            return

        py_type = self._type_expr(schema, path, name)
        constraints: list[str] = []
        validators: list[str] = []
        if schema.get("type") == "string" and schema.get("format") != "date-time":
            if "minLength" in schema:
                constraints.append(f"min_length={schema['minLength']}")
            if "maxLength" in schema:
                constraints.append(f"max_length={schema['maxLength']}")
            if "pattern" in schema:
                pat = schema["pattern"]
                if "(?!" in pat or "(?=" in pat or "(?<" in pat:
                    validators.append(f"_regex_validator({pat!r})")
                else:
                    constraints.append(f"pattern={pat!r}")
        elif schema.get("type") == "integer":
            if "minimum" in schema:
                constraints.append(f"ge={schema['minimum']}")
            if "maximum" in schema:
                constraints.append(f"le={schema['maximum']}")
        if constraints or validators:
            meta_parts: list[str] = []
            if constraints:
                meta_parts.append(f"Field({', '.join(constraints)})")
            meta_parts.extend(validators)
            self.lines.append(f"{name} = Annotated[{py_type}, {', '.join(meta_parts)}]")
        else:
            self.lines.append(f"{name} = {py_type}")
        self.lines.append("")

    def _emit_enum(self, name: str, schema: dict[str, Any]) -> None:
        self.lines.append(f"class {name}(StrEnum):")
        if schema.get("description"):
            self.lines.append(f'    """{schema["description"]}"""')
            self.lines.append("")
        for val in schema["enum"]:
            if val == "InProgress":
                member = "IN_PROGRESS"
            else:
                member = val.upper().replace(".", "_").replace("-", "_")
            if member[0].isdigit():
                member = f"V_{member}"
            self.lines.append(f'    {member} = "{val}"')
        self.lines.append("")

    def _emit_object_model(self, name: str, schema: dict[str, Any], path: Path) -> None:
        required = set(schema.get("required", []))
        props = schema.get("properties", {})

        # Emit nested inline object submodels first so forward refs remain simple
        inline_models: list[tuple[str, dict[str, Any]]] = []
        for prop_name, prop_schema in props.items():
            self._collect_inline_objects(f"{name}{_pascal(prop_name)}", prop_schema, inline_models)

        for sub_name, sub_schema in inline_models:
            self._emit_object_model(sub_name, sub_schema, path)

        extra_mode = "allow" if schema.get("additionalProperties") is True else "forbid"
        body: list[str] = [f"class {name}(ContractModel):"]
        if schema.get("description"):
            body.append(f'    """{schema["description"]}"""')
        if extra_mode == "allow":
            body.append('    model_config = ConfigDict(extra="allow", populate_by_name=True)')

        if not props:
            body.append("    pass")
        else:
            for prop_name, prop_schema in props.items():
                is_req = prop_name in required
                inline_hint = f"{name}{_pascal(prop_name)}"
                type_hint, field_args = self._field_spec(
                    prop_schema, path, inline_hint, is_req
                )
                body.append(f"    {prop_name}: {type_hint} = Field({', '.join(field_args)})")

        if name == "Task":
            body.extend(
                [
                    "",
                    '    @model_validator(mode="after")',
                    "    def _enforce_verified_requires_evidence(self) -> Task:",
                    '        if self.status == TaskStatus.VERIFIED and len(self.evidence_refs) < 1:',
                    '            raise ValueError("Task with status Verified must have >= 1 evidence_refs")',
                    "        return self",
                ]
            )
        elif name == "TaskTransition":
            body.extend(
                [
                    "",
                    '    @model_validator(mode="after")',
                    "    def _enforce_legal_transition(self) -> TaskTransition:",
                    "        allowed = {",
                    '            None: {"Planned"},',
                    '            "Planned": {"Ready"},',
                    '            "Ready": {"Assigned"},',
                    '            "Assigned": {"InProgress"},',
                    '            "InProgress": {"Verification", "Blocked", "Ready"},',
                    '            "Verification": {"Verified", "Rework"},',
                    '            "Rework": {"Ready"},',
                    '            "Blocked": {"Ready"},',
                    "        }",
                    "        if self.to_status.value not in allowed.get(self.from_status, set()):",
                    '            raise ValueError(f"Illegal transition: {self.from_status} -> {self.to_status.value}")',
                    "        return self",
                ]
            )
        elif name == "GroundedSegment":
            body.extend(
                [
                    "",
                    '    @model_validator(mode="after")',
                    "    def _enforce_verified_fact_refs(self) -> GroundedSegment:",
                    "        if self.certainty == CertaintyLabel.VERIFIED_FACT and len(self.record_refs) < 1:",
                    '            raise ValueError("verified_fact segment requires >= 1 record_refs")',
                    "        return self",
                ]
            )

        body.append("")
        self.lines.extend(body)

    def _collect_inline_objects(
        self,
        hint: str,
        schema: dict[str, Any],
        acc: list[tuple[str, dict[str, Any]]],
    ) -> None:
        if "$ref" in schema:
            return
        if (schema.get("type") == "object" or "properties" in schema) and "properties" in schema:
            acc.append((hint, schema))
        elif isinstance(schema.get("type"), list) and "object" in schema["type"] and "properties" in schema:
            acc.append((hint, schema))
        if schema.get("type") == "array" and isinstance(schema.get("items"), dict):
            self._collect_inline_objects(f"{hint}Item", schema["items"], acc)
        if "oneOf" in schema:
            for branch in schema["oneOf"]:
                if isinstance(branch, dict) and (
                    branch.get("type") == "object" or "properties" in branch
                ):
                    if "$ref" not in branch and "properties" in branch:
                        acc.append((hint, branch))

    def _field_spec(
        self,
        schema: dict[str, Any],
        path: Path,
        inline_hint: str,
        is_req: bool,
    ) -> tuple[str, list[str]]:
        py_type = self._type_expr(schema, path, inline_hint)
        args: list[str] = []

        nullable = self._is_nullable(schema)
        if not is_req and not nullable and "default" not in schema:
            py_type = f"{py_type} | None"

        if "default" in schema:
            default_val = schema["default"]
            if isinstance(default_val, list):
                args.append("default_factory=list")
            elif isinstance(default_val, dict):
                args.append("default_factory=dict")
            else:
                args.append(f"default={default_val!r}")
        elif not is_req:
            args.append("default=None")
        else:
            args.append("default=...")

        resolved = schema
        if "$ref" in schema:
            _, resolved = self._resolve_ref_schema(schema["$ref"], path)

        for key, kw in [
            ("minLength", "min_length"),
            ("maxLength", "max_length"),
            ("minimum", "ge"),
            ("exclusiveMinimum", "gt"),
            ("maximum", "le"),
            ("minItems", "min_length"),
            ("maxItems", "max_length"),
        ]:
            if key in schema:
                args.append(f"{kw}={schema[key]!r}")
            elif key in resolved and "$ref" in schema and resolved.get("type") in ("string", "integer", "number"):
                pass

        if "pattern" in schema:
            pat = schema["pattern"]
            if "(?!" in pat or "(?=" in pat or "(?<" in pat:
                if "str" in py_type:
                    pass  # validated by regex validator if needed below
            else:
                args.append(f"pattern={pat!r}")
        if nullable:
            args.append('json_schema_extra={"nullable": True}')

        if "pattern" in schema and ("(?!" in schema["pattern"] or "(?=" in schema["pattern"] or "(?<" in schema["pattern"]):
            pat = schema["pattern"]
            if nullable:
                py_type = f"Annotated[str, _regex_validator({pat!r})] | None"
            else:
                py_type = f"Annotated[str, _regex_validator({pat!r})]"

        return py_type, args

    def _is_nullable(self, schema: dict[str, Any]) -> bool:
        t = schema.get("type")
        if isinstance(t, list) and "null" in t:
            return True
        if "oneOf" in schema and any(
            isinstance(b, dict) and b.get("type") == "null" for b in schema["oneOf"]
        ):
            return True
        return False

    def _type_expr(self, schema: dict[str, Any], path: Path, inline_hint: str) -> str:
        if "$ref" in schema:
            sym = self._resolve_ref_symbol(schema["$ref"], path)
            if sym:
                return sym
            _, resolved = self._resolve_ref_schema(schema["$ref"], path)
            return self._type_expr(resolved, path, inline_hint)

        if "const" in schema:
            return f"Literal[{schema['const']!r}]"

        if "enum" in schema:
            vals = ", ".join(repr(v) for v in schema["enum"] if v is not None)
            has_null = any(v is None for v in schema["enum"])
            base = f"Literal[{vals}]" if vals else "None"
            return f"{base} | None" if has_null and vals else base

        if "oneOf" in schema:
            parts: list[str] = []
            for branch in schema["oneOf"]:
                if isinstance(branch, dict) and branch.get("type") == "null":
                    parts.append("None")
                elif isinstance(branch, dict) and "$ref" in branch:
                    parts.append(self._type_expr(branch, path, inline_hint))
                elif isinstance(branch, dict) and "properties" in branch:
                    parts.append(inline_hint)
            if parts:
                return " | ".join(dict.fromkeys(parts))

        t = schema.get("type")
        if isinstance(t, list):
            non_null = [x for x in t if x != "null"]
            has_null = "null" in t
            mapped = [self._scalar_type(x, schema, path, inline_hint) for x in non_null]
            expr = " | ".join(dict.fromkeys(mapped))
            return f"{expr} | None" if has_null else expr

        if isinstance(t, str):
            return self._scalar_type(t, schema, path, inline_hint)

        return "Any"

    def _scalar_type(self, json_type: str, schema: dict[str, Any], path: Path, inline_hint: str) -> str:
        if json_type == "string":
            if schema.get("format") == "date-time":
                return "datetime"
            meta: list[str] = []
            if "minLength" in schema:
                meta.append(f"min_length={schema['minLength']}")
            if "maxLength" in schema:
                meta.append(f"max_length={schema['maxLength']}")
            if "pattern" in schema:
                meta.append(f"pattern={schema['pattern']!r}")
            if meta and inline_hint and "$defs" not in inline_hint:
                # Only use Annotated on standalone scalar aliases
                if schema.get("title") is None and "properties" not in schema:
                    pass
            return "str"
        if json_type == "integer":
            return "int"
        if json_type == "number":
            return "float"
        if json_type == "boolean":
            return "bool"
        if json_type == "array":
            items = schema.get("items")
            if isinstance(items, dict):
                item_expr = self._type_expr(items, path, f"{inline_hint}Item")
                return f"list[{item_expr}]"
            return "list[Any]"
        if json_type == "object":
            if "properties" in schema:
                return inline_hint
            return "dict[str, Any]"
        return "Any"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Fail if generated output is stale")
    args = parser.parse_args()

    schemas = _load_schemas()
    code = Generator(schemas).generate()

    if args.check:
        if not TARGET_FILE.exists() or TARGET_FILE.read_text(encoding="utf-8") != code:
            print(f"Drift detected in {TARGET_FILE}", file=sys.stderr)
            return 1
        print("Codegen is up to date.")
        return 0

    TARGET_FILE.parent.mkdir(parents=True, exist_ok=True)
    TARGET_FILE.write_text(code, encoding="utf-8")
    print(f"Generated {TARGET_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
