"""Draft 2020-12 JSON Schema validator resolving local $refs under packages/."""

from __future__ import annotations

import json
import math
import re
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import urldefrag

REPO_ROOT = Path(__file__).resolve().parents[2]
PACKAGES_DIR = REPO_ROOT / "packages"

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class SchemaValidationError(ValueError):
    """Raised when a payload fails JSON Schema Draft 2020-12 validation."""

    def __init__(self, message: str, errors: list[str] | None = None) -> None:
        self.errors = errors or [message]
        super().__init__(message)


class SchemaRegistry:
    """Loads all .schema.json files from packages/ and validates payloads against them."""

    def __init__(self, packages_dir: Path = PACKAGES_DIR) -> None:
        self.packages_dir = packages_dir.resolve()
        self._schemas_by_path: dict[Path, dict[str, Any]] = {}
        self._schemas_by_id: dict[str, tuple[Path, dict[str, Any]]] = {}
        self._load_all()

    def _load_all(self) -> None:
        for schema_file in sorted(self.packages_dir.rglob("*.schema.json")):
            resolved = schema_file.resolve()
            data = json.loads(resolved.read_text(encoding="utf-8"))
            self._schemas_by_path[resolved] = data
            schema_id = data.get("$id")
            if isinstance(schema_id, str):
                self._schemas_by_id[schema_id] = (resolved, data)

    def get_schema(self, relative_or_abs: str | Path) -> tuple[Path, dict[str, Any]]:
        """Retrieve schema path and dict by path relative to packages/ or repo root."""
        p = Path(relative_or_abs)
        if not p.is_absolute():
            candidate = (self.packages_dir / p).resolve()
            if not candidate.exists():
                candidate = (REPO_ROOT / p).resolve()
        else:
            candidate = p.resolve()
        if candidate not in self._schemas_by_path:
            raise FileNotFoundError(f"Schema not found in registry: {relative_or_abs}")
        return candidate, self._schemas_by_path[candidate]

    def resolve_ref(
        self, ref: str, current_path: Path, root_schema: dict[str, Any]
    ) -> tuple[Path, dict[str, Any], dict[str, Any]]:
        """Resolve a local JSON Pointer or relative-file $ref."""
        base_uri, fragment = urldefrag(ref)
        if not base_uri:
            target_path = current_path
            target_root = root_schema
        elif base_uri in self._schemas_by_id:
            target_path, target_root = self._schemas_by_id[base_uri]
        else:
            target_path = (current_path.parent / base_uri).resolve()
            if target_path not in self._schemas_by_path:
                raise SchemaValidationError(f"Unresolved $ref target: {ref}")
            target_root = self._schemas_by_path[target_path]

        node: Any = target_root
        if fragment:
            if not fragment.startswith("/"):
                raise SchemaValidationError(f"Unsupported non-pointer fragment in $ref: {ref}")
            for raw_part in fragment.lstrip("/").split("/"):
                part = raw_part.replace("~1", "/").replace("~0", "~")
                if isinstance(node, dict) and part in node:
                    node = node[part]
                elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
                    node = node[int(part)]
                else:
                    raise SchemaValidationError(f"JSON Pointer not found: {ref}")
        if not isinstance(node, dict):
            raise SchemaValidationError(f"$ref did not resolve to schema object: {ref}")
        return target_path, target_root, node

    def validate(
        self,
        instance: Any,
        schema_ref: str | Path,
        fragment: str | None = None,
    ) -> None:
        """Validate `instance` against a schema (optionally targeting a $defs fragment)."""
        path, root = self.get_schema(schema_ref)
        schema: dict[str, Any] = root
        if fragment:
            _, _, schema = self.resolve_ref(f"#{fragment}", path, root)
        errors = self._validate_node(instance, schema, path, root, "$")
        if errors:
            raise SchemaValidationError(
                f"Schema validation failed for {schema_ref}"
                + (f"#{fragment}" if fragment else "")
                + f": {'; '.join(errors[:5])}",
                errors=errors,
            )

    def _validate_node(
        self,
        val: Any,
        schema: dict[str, Any] | bool,
        cur_path: Path,
        root_schema: dict[str, Any],
        loc: str,
    ) -> list[str]:
        if isinstance(schema, bool):
            return [] if schema else [f"{loc}: disallowed by false schema"]

        errors: list[str] = []

        if "$ref" in schema:
            ref_path, ref_root, ref_schema = self.resolve_ref(
                schema["$ref"], cur_path, root_schema
            )
            errors.extend(self._validate_node(val, ref_schema, ref_path, ref_root, loc))

        if "allOf" in schema:
            for sub in schema["allOf"]:
                errors.extend(self._validate_node(val, sub, cur_path, root_schema, loc))

        if "oneOf" in schema:
            matches = 0
            sub_errors: list[list[str]] = []
            for sub in schema["oneOf"]:
                errs = self._validate_node(val, sub, cur_path, root_schema, loc)
                if not errs:
                    matches += 1
                else:
                    sub_errors.append(errs)
            if matches != 1:
                errors.append(f"{loc}: expected exactly 1 oneOf branch to match, got {matches}")

        if "if" in schema:
            if_errs = self._validate_node(val, schema["if"], cur_path, root_schema, loc)
            if not if_errs and "then" in schema:
                errors.extend(self._validate_node(val, schema["then"], cur_path, root_schema, loc))
            elif if_errs and "else" in schema:
                errors.extend(self._validate_node(val, schema["else"], cur_path, root_schema, loc))

        if "const" in schema and val != schema["const"]:
            errors.append(f"{loc}: expected const {schema['const']!r}, got {val!r}")

        if "enum" in schema and not any(
            val == opt and type(val) is type(opt) for opt in schema["enum"]
        ):
            errors.append(f"{loc}: value {val!r} not in enum {schema['enum']!r}")

        if "type" in schema:
            expected_types = schema["type"] if isinstance(schema["type"], list) else [schema["type"]]
            if not any(self._matches_type(val, t) for t in expected_types):
                errors.append(
                    f"{loc}: expected type {expected_types}, got {type(val).__name__}"
                )
                return errors

        if isinstance(val, str):
            if "minLength" in schema and len(val) < schema["minLength"]:
                errors.append(f"{loc}: string length {len(val)} < minLength {schema['minLength']}")
            if "maxLength" in schema and len(val) > schema["maxLength"]:
                errors.append(f"{loc}: string length {len(val)} > maxLength {schema['maxLength']}")
            if "pattern" in schema and not re.search(schema["pattern"], val):
                errors.append(f"{loc}: string {val!r} does not match pattern {schema['pattern']!r}")
            if "format" in schema:
                fmt_err = self._check_format(val, schema["format"], loc)
                if fmt_err:
                    errors.append(fmt_err)

        if isinstance(val, (int, float)) and not isinstance(val, bool):
            if "minimum" in schema and val < schema["minimum"]:
                errors.append(f"{loc}: {val} < minimum {schema['minimum']}")
            if "exclusiveMinimum" in schema and val <= schema["exclusiveMinimum"]:
                errors.append(f"{loc}: {val} <= exclusiveMinimum {schema['exclusiveMinimum']}")
            if "maximum" in schema and val > schema["maximum"]:
                errors.append(f"{loc}: {val} > maximum {schema['maximum']}")

        if isinstance(val, list):
            if "minItems" in schema and len(val) < schema["minItems"]:
                errors.append(f"{loc}: array length {len(val)} < minItems {schema['minItems']}")
            if "maxItems" in schema and len(val) > schema["maxItems"]:
                errors.append(f"{loc}: array length {len(val)} > maxItems {schema['maxItems']}")
            if schema.get("uniqueItems"):
                seen: list[Any] = []
                for item in val:
                    if item in seen:
                        errors.append(f"{loc}: duplicate item {item!r} violates uniqueItems")
                        break
                    seen.append(item)
            if "items" in schema:
                item_schema = schema["items"]
                for idx, item in enumerate(val):
                    errors.extend(
                        self._validate_node(item, item_schema, cur_path, root_schema, f"{loc}[{idx}]")
                    )

        if isinstance(val, dict):
            props = schema.get("properties", {})
            for req in schema.get("required", []):
                if req not in val:
                    errors.append(f"{loc}: missing required property {req!r}")
            for key, subval in val.items():
                if key in props:
                    errors.extend(
                        self._validate_node(
                            subval, props[key], cur_path, root_schema, f"{loc}.{key}"
                        )
                    )
                elif schema.get("additionalProperties") is False:
                    errors.append(f"{loc}: unexpected additional property {key!r}")
                elif isinstance(schema.get("additionalProperties"), dict):
                    errors.extend(
                        self._validate_node(
                            subval,
                            schema["additionalProperties"],
                            cur_path,
                            root_schema,
                            f"{loc}.{key}",
                        )
                    )

        return errors

    @staticmethod
    def _matches_type(val: Any, json_type: str) -> bool:
        if json_type == "null":
            return val is None
        if json_type == "boolean":
            return isinstance(val, bool)
        if json_type == "integer":
            return isinstance(val, int) and not isinstance(val, bool)
        if json_type == "number":
            return (
                isinstance(val, (int, float))
                and not isinstance(val, bool)
                and not math.isnan(val)
            )
        if json_type == "string":
            return isinstance(val, str)
        if json_type == "array":
            return isinstance(val, list)
        if json_type == "object":
            return isinstance(val, dict)
        return False

    @staticmethod
    def _check_format(val: str, fmt: str, loc: str) -> str | None:
        if fmt == "date-time":
            candidate = val[:-1] + "+00:00" if val.endswith("Z") else val
            try:
                parsed = datetime.fromisoformat(candidate)
            except ValueError:
                return f"{loc}: invalid date-time {val!r}"
            if parsed.tzinfo is None:
                return f"{loc}: date-time {val!r} must include timezone"
            return None
        if fmt == "email":
            if not _EMAIL_RE.match(val):
                return f"{loc}: invalid email {val!r}"
            return None
        return None


_DEFAULT_REGISTRY: SchemaRegistry | None = None


def get_schema_registry() -> SchemaRegistry:
    """Return process-wide cached SchemaRegistry."""
    global _DEFAULT_REGISTRY
    if _DEFAULT_REGISTRY is None:
        _DEFAULT_REGISTRY = SchemaRegistry()
    return _DEFAULT_REGISTRY


def validate_against_schema(
    instance: Any,
    schema_rel_path: str,
    fragment: str | None = None,
) -> None:
    """Validate `instance` against a canonical schema in packages/."""
    get_schema_registry().validate(instance, schema_rel_path, fragment=fragment)


default_validator = get_schema_registry()
