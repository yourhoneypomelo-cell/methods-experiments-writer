"""Self-check of /app/output before the run ends.

Usage:
    python mx_validate.py [--work /app/work] [--out /app/output]

Exit 0 when result.json exists, holds case_id, status, every output_contract field, and every
artifact it lists exists with the recorded hash. Prints what is wrong otherwise.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from mx_common import default_dirs, read_json  # noqa: E402

ALLOWED_STATUS = {"completed", "completed_with_open_questions", "partial", "failed"}
JSON_TYPES = {
    "null": (type(None),), "boolean": (bool,), "integer": (int,),
    "number": (int, float), "string": (str,), "array": (list,), "object": (dict,),
}


def same_json_value(value, option):
    if type(value) is not type(option):
        return False
    if isinstance(value, list):
        return len(value) == len(option) and all(same_json_value(a, b) for a, b in zip(value, option))
    if isinstance(value, dict):
        return value.keys() == option.keys() and all(same_json_value(value[k], option[k]) for k in value)
    return value == option


def check_schema(value, schema, path):
    """Check the explicit JSON types, enums and nested fields used by output contracts."""
    if not isinstance(schema, dict):
        return []
    declared = schema.get("type")
    types = declared if isinstance(declared, list) else [declared]
    known = [kind for kind in types if isinstance(kind, str) and kind in JSON_TYPES]
    if known and not any(type(value) in JSON_TYPES[kind] or
                         (kind == "integer" and type(value) is float and value.is_integer())
                         for kind in known):
        return [f"{path}: expected {' or '.join(known)}, got {type(value).__name__}"]
    problems = []
    if type(value) is float and not math.isfinite(value):
        problems.append(f"{path}: non-finite number")
    enum = schema.get("enum")
    if isinstance(enum, list) and not any(same_json_value(value, option) for option in enum):
        problems.append(f"{path}: value is outside the declared enum")
    if "const" in schema and not same_json_value(value, schema["const"]):
        problems.append(f"{path}: value differs from the declared const")
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, member in enumerate(value):
            problems.extend(check_schema(member, schema["items"], f"{path}[{index}]"))
    if isinstance(value, dict):
        required = schema.get("required")
        if isinstance(required, list):
            for key in required:
                if isinstance(key, str) and key not in value:
                    problems.append(f"{path}.{key}: missing required field")
        properties = schema.get("properties")
        if isinstance(properties, dict):
            for key, child in properties.items():
                if key in value:
                    problems.extend(check_schema(value[key], child, f"{path}.{key}"))
    return problems


def check_contract(result, contract):
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            return check_schema(result, contract, "output_contract")
        if isinstance(contract.get("fields"), list):
            return check_contract(result, contract["fields"])
        return [issue for key, spec in contract.items() if key in result
                for issue in check_schema(result[key], spec, f"output_contract.{key}")]
    if isinstance(contract, list):
        problems = []
        for field in contract:
            if isinstance(field, dict):
                name = field.get("name") or field.get("field") or field.get("key")
                if isinstance(name, str) and name in result:
                    problems.extend(check_schema(result[name], field.get("schema", field), f"output_contract.{name}"))
        return problems
    return []


def field_schema(contract, name):
    if isinstance(contract, dict):
        if isinstance(contract.get("properties"), dict):
            return contract["properties"].get(name, {})
        if isinstance(contract.get("fields"), list):
            return field_schema(contract["fields"], name)
        return contract.get(name, {})
    if isinstance(contract, list):
        for field in contract:
            if isinstance(field, dict) and name == (field.get("name") or field.get("field") or field.get("key")):
                return field.get("schema", field)
    return {}


def validate(work: Path, out: Path):
    problems = []
    result = read_json(out / "result.json", None)
    if not isinstance(result, dict):
        return ["result.json missing or its contents are not a JSON object"]
    meta = read_json(work / "case_meta.json", {}) or {}
    for key in ("case_id", "status", "sources", "uncertainty", "change_log", "author_confirmation", "artifacts"):
        if key not in result:
            problems.append(f"result.json lacks '{key}'")
    status = result.get("status")
    if not isinstance(status, str) or status not in ALLOWED_STATUS:
        problems.append(f"status '{result.get('status')}' is not one of {sorted(ALLOWED_STATUS)}")
    if meta.get("case_id") and result.get("case_id") != meta["case_id"]:
        problems.append(f"case_id {result.get('case_id')} differs from case.json ({meta['case_id']})")
    for fld in meta.get("contract_fields", []) or []:
        if fld not in result:
            problems.append(f"output_contract field '{fld}' missing")
    problems.extend(check_contract(result, meta.get("contract_raw")))
    artifacts = result.get("artifacts")
    if not isinstance(artifacts, list):
        problems.append("artifacts must be an array")
        artifacts = []
    for a in artifacts:
        if not isinstance(a, dict) or not isinstance(a.get("path"), str) or not a["path"]:
            problems.append("artifact must have a nonempty path")
            continue
        p = (out / a["path"]).resolve()
        if out.resolve() not in p.parents:
            problems.append("artifact path must stay inside the output directory")
        elif not p.is_file():
            problems.append(f"artifact {a['path']} missing")
        elif a.get("sha256") and hashlib.sha256(p.read_bytes()).hexdigest() != a["sha256"]:
            problems.append(f"artifact {a['path']} changed after finalize; run mx_finalize.py again")
    if isinstance(status, str) and status.startswith("completed"):
        audit = result.get("audit")
        if not isinstance(audit, dict) or audit.get("errors") != 0:
            problems.append("status says completed but the audit has errors")
        manuscript = result.get("main_result")
        if not isinstance(manuscript, dict) or not manuscript.get("text"):
            problems.append("status says completed but there is no manuscript text")
    return problems


def main(argv=None):
    d = default_dirs()
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--work", default=d["work"])
    ap.add_argument("--out", default=d["out"])
    args = ap.parse_args(argv)
    problems = validate(Path(args.work), Path(args.out))
    print(json.dumps({"valid": not problems, "problems": problems}, ensure_ascii=False, indent=2))
    return 0 if not problems else 1


if __name__ == "__main__":
    sys.exit(main())
