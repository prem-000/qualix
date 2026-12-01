"""Contract schema meta-validation, $ref resolution, and strict-mode lint (P1-01)."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import jsonschema
from jsonschema import Draft202012Validator, FormatChecker
from openapi_spec_validator import validate as validate_openapi_spec
import referencing
from referencing import jsonschema as ref_jsonschema
import yaml

ROOT_DIR = Path(__file__).resolve().parents[2]
PACKAGES_DIR = ROOT_DIR / "packages"
EXPECTED_SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"
EXPECTED_ID_PREFIX = "https://schemas.qag.dev/"

# Intentional open-map or abstract base-envelope object fields
ALLOWED_OPEN_OBJECT_PATHS = {
    ("packages/shared-types/schemas/evidence.schema.json", "properties.metadata"),
    ("packages/shared-types/schemas/project.schema.json", "$defs.AuditLog.properties.details"),
    ("packages/event-schemas/schemas/event-envelope.schema.json", "properties.payload"),
}


def discover_schema_files(packages_dir: Path = PACKAGES_DIR) -> list[Path]:
    """Return all .schema.json files under packages/, sorted deterministically."""
    return sorted(packages_dir.rglob("*.schema.json"))


def build_registry(schema_files: list[Path], root_dir: Path = ROOT_DIR) -> tuple[referencing.Registry[Any], dict[Path, dict[str, Any]]]:
    """Load all schemas and register them by $id and local file URI in a referencing Registry."""
    registry: referencing.Registry[Any] = referencing.Registry()
    loaded: dict[Path, dict[str, Any]] = {}

    for path in schema_files:
        doc = json.loads(path.read_text(encoding="utf-8"))
        loaded[path] = doc
        resource = ref_jsonschema.DRAFT202012.create_resource(doc)
        if "$id" in doc and isinstance(doc["$id"], str):
            registry = registry.with_resource(doc["$id"], resource)
        registry = registry.with_resource(path.resolve().as_uri(), resource)

    # Also register openapi.yaml / openapi.json if present for cross-ref lookup
    for openapi_name in ("openapi.yaml", "openapi.json"):
        openapi_path = root_dir / "packages" / "api-contracts" / openapi_name
        if openapi_path.exists():
            raw = openapi_path.read_text(encoding="utf-8")
            doc = yaml.safe_load(raw) if openapi_name.endswith(".yaml") else json.loads(raw)
            resource = referencing.Resource.opaque(doc)
            registry = registry.with_resource(openapi_path.resolve().as_uri(), resource)

    return registry, loaded


def _resolve_json_pointer(doc: Any, pointer: str) -> Any:
    """Resolve an RFC 6901 JSON Pointer inside a decoded document."""
    if pointer in ("", "#"):
        return doc
    frag = pointer[1:] if pointer.startswith("#") else pointer
    if not frag.startswith("/"):
        raise ValueError(f"Unsupported non-pointer fragment: #{frag}")
    cur = doc
    for raw_token in frag.lstrip("/").split("/"):
        token = raw_token.replace("~1", "/").replace("~0", "~")
        if isinstance(cur, list):
            cur = cur[int(token)]
        elif isinstance(cur, dict):
            if token not in cur:
                raise KeyError(f"Missing JSON pointer segment {token!r} in {pointer!r}")
            cur = cur[token]
        else:
            raise TypeError(f"Cannot traverse into {type(cur).__name__} at {token!r}")
    return cur


def _iter_refs(node: Any, path_parts: tuple[str, ...] = ()) -> list[tuple[tuple[str, ...], str]]:
    """Yield (node_path, ref_string) for every $ref anywhere in a JSON/YAML structure."""
    found: list[tuple[tuple[str, ...], str]] = []
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "$ref" and isinstance(v, str):
                found.append((path_parts, v))
            else:
                found.extend(_iter_refs(v, (*path_parts, str(k))))
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            found.extend(_iter_refs(item, (*path_parts, f"[{idx}]")))
    return found


def _strict_lint_node(
    node: Any,
    rel_posix: str,
    path_parts: tuple[str, ...],
    errors: list[str],
) -> None:
    """Apply strict-mode JSON Schema lint rules recursively."""
    if isinstance(node, dict):
        # 1. Check object declarations explicitly declare additionalProperties
        node_type = node.get("type")
        is_object = node_type == "object" or (isinstance(node_type, list) and "object" in node_type)
        # Skip schema-keyword dictionaries (like 'properties' or '$defs' maps)
        parent_key = path_parts[-1] if path_parts else ""
        if is_object and parent_key not in ("properties", "$defs"):
            dotted = ".".join(path_parts)
            if "additionalProperties" not in node:
                if (rel_posix, dotted) not in ALLOWED_OPEN_OBJECT_PATHS:
                    errors.append(
                        f"[LINT] {rel_posix} ({dotted or '<root>'}): object missing explicit 'additionalProperties'"
                    )
            elif node["additionalProperties"] is True and (rel_posix, dotted) not in ALLOWED_OPEN_OBJECT_PATHS:
                errors.append(
                    f"[LINT] {rel_posix} ({dotted or '<root>'}): unexpected 'additionalProperties: true'"
                )

        # 2. Validate regex patterns compile cleanly
        if "pattern" in node and isinstance(node["pattern"], str):
            try:
                re.compile(node["pattern"])
            except re.error as exc:
                dotted = ".".join(path_parts)
                errors.append(f"[LINT] {rel_posix} ({dotted}): invalid regex pattern: {exc}")

        # 3. Disallow legacy Draft-07 keywords in Draft 2020-12
        for legacy_kw in ("definitions", "dependencies"):
            if legacy_kw in node and parent_key not in ("properties",):
                dotted = ".".join(path_parts)
                errors.append(
                    f"[LINT] {rel_posix} ({dotted or '<root>'}): legacy keyword '{legacy_kw}' used in Draft 2020-12 schema"
                )

        for k, v in node.items():
            # Do not descend into literal example/default values as schema keywords
            if k in ("default", "examples", "example", "enum", "const") and parent_key != "properties":
                continue
            _strict_lint_node(v, rel_posix, (*path_parts, str(k)), errors)
    elif isinstance(node, list):
        for idx, item in enumerate(node):
            _strict_lint_node(item, rel_posix, (*path_parts, f"[{idx}]"), errors)


def resolve_ref_target(
    base_path: Path,
    base_doc: dict[str, Any],
    ref_str: str,
    registry: referencing.Registry[Any],
    root_dir: Path = ROOT_DIR,
) -> Any:
    """Resolve a JSON Schema or OpenAPI $ref locally without network access."""
    parsed = urlsplit(ref_str)
    if parsed.scheme in ("http", "https"):
        # Must resolve via local registry (never over network)
        base_id = base_doc.get("$id", base_path.resolve().as_uri())
        resolver = registry.resolver(base_id)
        return resolver.lookup(ref_str).contents

    if parsed.path:
        target_path = (base_path.parent / parsed.path).resolve()
        if not target_path.exists():
            raise FileNotFoundError(f"Referenced file does not exist: {target_path}")
        raw = target_path.read_text(encoding="utf-8")
        target_doc = yaml.safe_load(raw) if target_path.suffix in (".yaml", ".yml") else json.loads(raw)
    else:
        target_doc = base_doc

    if parsed.fragment:
        return _resolve_json_pointer(target_doc, f"#{parsed.fragment}")
    return target_doc


def validate_all_contracts(root_dir: Path = ROOT_DIR) -> tuple[int, list[str]]:
    """Run Draft 2020-12 meta-validation, $ref resolution, strict lint, and OpenAPI checks."""
    errors: list[str] = []
    packages_dir = root_dir / "packages"
    schema_files = discover_schema_files(packages_dir)
    if not schema_files:
        return 0, [f"No .schema.json files found under {packages_dir}"]

    registry, loaded = build_registry(schema_files, root_dir)

    for path in schema_files:
        rel_posix = path.relative_to(root_dir).as_posix()
        doc = loaded[path]

        # 1. Draft 2020-12 meta-validation
        try:
            Draft202012Validator.check_schema(doc)
        except jsonschema.SchemaError as exc:
            errors.append(f"[META] {rel_posix}: failed Draft 2020-12 meta-validation: {exc.message}")

        # 2. Strict-mode top-level metadata checks
        if doc.get("$schema") != EXPECTED_SCHEMA_DIALECT:
            errors.append(
                f"[LINT] {rel_posix}: '$schema' must be {EXPECTED_SCHEMA_DIALECT!r}, got {doc.get('$schema')!r}"
            )
        expected_id = f"{EXPECTED_ID_PREFIX}{rel_posix}"
        if doc.get("$id") != expected_id:
            errors.append(
                f"[LINT] {rel_posix}: '$id' must be {expected_id!r}, got {doc.get('$id')!r}"
            )
        for field in ("title", "description"):
            val = doc.get(field)
            if not isinstance(val, str) or not val.strip():
                errors.append(f"[LINT] {rel_posix}: missing or empty '{field}'")

        # 3. Strict-mode structural lint
        _strict_lint_node(doc, rel_posix, (), errors)

        # 4. Resolve every $ref locally (via referencing AND filesystem check)
        base_id = doc.get("$id", path.resolve().as_uri())
        resolver = registry.resolver(base_id)
        for node_path, ref_str in _iter_refs(doc):
            dotted = ".".join(node_path)
            try:
                resolved_by_uri = resolver.lookup(ref_str)
                if resolved_by_uri.contents is None:
                    errors.append(f"[REF] {rel_posix} ({dotted}): empty target for {ref_str!r}")
            except Exception as exc:
                errors.append(
                    f"[REF] {rel_posix} ({dotted}): registry resolution failed for {ref_str!r}: {exc}"
                )
            try:
                resolve_ref_target(path, doc, ref_str, registry, root_dir)
            except Exception as exc:
                errors.append(
                    f"[REF] {rel_posix} ({dotted}): file/pointer resolution failed for {ref_str!r}: {exc}"
                )

    # 5. OpenAPI YAML / JSON parity, $ref resolution, and OpenAPI 3.1.0 validation
    api_dir = packages_dir / "api-contracts"
    yaml_path = api_dir / "openapi.yaml"
    json_path = api_dir / "openapi.json"
    if yaml_path.exists() and json_path.exists():
        yaml_doc = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
        json_doc = json.loads(json_path.read_text(encoding="utf-8"))
        if yaml_doc != json_doc:
            errors.append("[OPENAPI] packages/api-contracts/openapi.yaml differs from openapi.json")

        for doc_path, doc in ((yaml_path, yaml_doc), (json_path, json_doc)):
            rel_posix = doc_path.relative_to(root_dir).as_posix()
            for node_path, ref_str in _iter_refs(doc):
                dotted = ".".join(node_path)
                try:
                    resolve_ref_target(doc_path, doc, ref_str, registry, root_dir)
                except Exception as exc:
                    errors.append(
                        f"[REF] {rel_posix} ({dotted}): failed to resolve {ref_str!r}: {exc}"
                    )

        try:
            validate_openapi_spec(yaml_doc, base_uri=yaml_path.resolve().as_uri())
        except Exception as exc:
            errors.append(f"[OPENAPI] openapi.yaml failed openapi-spec-validator: {exc}")
    else:
        errors.append("[OPENAPI] Missing openapi.yaml or openapi.json in packages/api-contracts/")

    return len(schema_files), errors


def make_validator(
    schema_rel_path: str,
    def_name: str | None = None,
    root_dir: Path = ROOT_DIR,
) -> Draft202012Validator:
    """Create a Draft 2020-12 validator with format checking and local $ref registry."""
    schema_files = discover_schema_files(root_dir / "packages")
    registry, loaded = build_registry(schema_files, root_dir)
    target_path = (root_dir / schema_rel_path).resolve()
    base_doc = loaded[target_path]
    if def_name is not None:
        subschema: dict[str, Any] = {
            "$schema": EXPECTED_SCHEMA_DIALECT,
            "$id": base_doc["$id"],
            "$defs": base_doc.get("$defs", {}),
            "$ref": f"#/$defs/{def_name}",
        }
        schema_to_validate = subschema
    else:
        schema_to_validate = base_doc

    return Draft202012Validator(
        schema=schema_to_validate,
        registry=registry,
        format_checker=FormatChecker(),
    )


def main() -> int:
    schema_count, errors = validate_all_contracts()
    if errors:
        print(f"Contract validation FAILED across {schema_count} schemas ({len(errors)} errors):", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    print(f"Contract validation PASSED: {schema_count} JSON Schemas (Draft 2020-12), all $refs, strict lint, and OpenAPI 3.1.0 OK.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
