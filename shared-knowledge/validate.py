#!/usr/bin/env python3
"""Check a JSON file against a JSON schema and write check.md beside it.

    python _shared/validate.py <schema.json> <file.json>

The first line of check.md is `pass` or `fail: <reasons>`. Exit code 0 on pass, 1 on fail.
Supports the subset of JSON Schema this benchmark uses: type, enum, properties, required,
additionalProperties (false) and items. Standard library only.
"""
import json
import sys
from pathlib import Path

TYPES = {
    "string": str,
    "integer": int,
    "number": (int, float),
    "boolean": bool,
    "array": list,
    "object": dict,
}


def validate(value, schema, path="$"):
    """Return a list of problems; an empty list means the value matches the schema."""
    expected = schema.get("type")
    if expected:
        is_bool = isinstance(value, bool)
        ok = isinstance(value, TYPES[expected]) and not (expected in ("integer", "number") and is_bool)
        if not ok:
            return [f"{path}: expected {expected}, got {type(value).__name__}"]
    errors = []
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path}: {value!r} is not an allowed value")
    if expected == "object":
        props = schema.get("properties", {})
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}: missing field '{key}'")
        if schema.get("additionalProperties") is False:
            for key in value:
                if key not in props:
                    errors.append(f"{path}: unexpected field '{key}'")
        for key, sub in props.items():
            if key in value:
                errors += validate(value[key], sub, f"{path}.{key}")
    if expected == "array" and "items" in schema:
        for i, item in enumerate(value):
            errors += validate(item, schema["items"], f"{path}[{i}]")
    return errors


def load_json(path):
    """Return (data, problems)."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8")), []
    except FileNotFoundError:
        return None, [f"{path} does not exist"]
    except json.JSONDecodeError as exc:
        return None, [f"{path} is not valid JSON ({exc.msg} at line {exc.lineno})"]


def write_check(target, errors):
    """Write check.md beside target and return its first line."""
    first = "pass" if not errors else "fail: " + "; ".join(errors[:3]) + (" …" if len(errors) > 3 else "")
    lines = [first] + [f"- {e}" for e in errors]
    check = Path(target).parent / "check.md"
    check.parent.mkdir(parents=True, exist_ok=True)
    check.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return first


def main(argv):
    if len(argv) != 3:
        print(__doc__.strip().splitlines()[2].strip())
        return 2
    schema_path, target = argv[1], argv[2]
    schema, problems = load_json(schema_path)
    if problems:
        print("fail: " + problems[0])
        return 2
    data, errors = load_json(target)
    if not errors:
        errors = validate(data, schema)
    first = write_check(target, errors)
    print(first)
    for e in errors:
        print("-", e)
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
