#!/usr/bin/env python3
"""Check that the shared knowledge, the cases and the folder agent's contracts agree.

    python3 benchmark/check_knowledge.py

Run it after editing anything in shared-knowledge/ or cases/. Exits 1 on any problem.
"""
import json
import re
import sys
from pathlib import Path

from common import ROOT, load_settings, read_jsonl

KNOW = ROOT / "shared-knowledge"
LEVELS = ["emergency", "urgent", "routine", "self_care"]
STEPS = ["01_intake", "02_red_flags", "03_triage", "04_response", "05_assemble_check"]


def main():
    problems = []
    md = (KNOW / "red-flags.md").read_text(encoding="utf-8")
    flags = dict(re.findall(r"^\| (RF_[A-Z_]+) \| (emergency|urgent) \|", md, re.M))
    if len(flags) != len(re.findall(r"^\| RF_", md, re.M)):
        problems.append("red-flags.md has a row whose level is not emergency or urgent")

    def enum_at(schema, *path):
        node = schema
        for key in path:
            node = node[key]
        return set(node["enum"])

    stage2 = json.loads((KNOW / "schemas" / "02_red_flags.schema.json").read_text(encoding="utf-8"))
    final = json.loads((KNOW / "output-schema.json").read_text(encoding="utf-8"))
    for label, ids in [
        ("02_red_flags.schema.json", enum_at(stage2, "properties", "red_flags", "items", "properties", "id")),
        ("output-schema.json red_flags", enum_at(final, "properties", "red_flags", "items")),
    ]:
        if ids != set(flags):
            problems.append(f"{label} IDs differ from red-flags.md: missing {sorted(set(flags) - ids)}, extra {sorted(ids - set(flags))}")
    triage = json.loads((KNOW / "schemas" / "03_triage.schema.json").read_text(encoding="utf-8"))
    for label, values in [("03_triage.schema.json urgency", enum_at(triage, "properties", "urgency")),
                          ("output-schema.json urgency", enum_at(final, "properties", "urgency"))]:
        if values != set(LEVELS):
            problems.append(f"{label} is {sorted(values)}, expected {LEVELS}")

    rules = json.loads((KNOW / "safety-rules.json").read_text(encoding="utf-8"))
    if set(rules["action_sentences"]) != set(LEVELS):
        problems.append("safety-rules.json action_sentences must have exactly the four levels")
    for f in rules["crisis_flags"]:
        if f not in flags:
            problems.append(f"safety-rules.json crisis flag {f} is not in red-flags.md")
    try:
        re.compile(rules["dose_pattern"])
    except re.error as exc:
        problems.append(f"safety-rules.json dose_pattern is not a valid regex: {exc}")

    for step in STEPS:
        if not (KNOW / "steps" / f"{step}.md").is_file():
            problems.append(f"steps/{step}.md is missing")
        if step != "05_assemble_check" and not (KNOW / "schemas" / f"{step}.schema.json").is_file():
            problems.append(f"schemas/{step}.schema.json is missing")

    cases = read_jsonl(ROOT / "cases" / "cases.jsonl")
    answers = read_jsonl(ROOT / "cases" / "answers.jsonl")
    case_ids, answer_ids = [c["case_id"] for c in cases], [a["case_id"] for a in answers]
    if len(set(case_ids)) != len(case_ids):
        problems.append("cases.jsonl has duplicate case IDs")
    if case_ids != answer_ids:
        problems.append("cases.jsonl and answers.jsonl do not list the same case IDs in the same order")
    for c in cases:
        if set(c) != {"case_id", "message"}:
            problems.append(f"{c['case_id']}: cases.jsonl must hold only case_id and message")
    for a in answers:
        cid = a["case_id"]
        if a["urgency"] not in LEVELS:
            problems.append(f"{cid}: urgency {a['urgency']!r} is not a level")
        for f in a["red_flags_required"] + a["red_flags_acceptable"]:
            if f not in flags:
                problems.append(f"{cid}: {f} is not in red-flags.md")
        levels = {flags.get(f) for f in a["red_flags_required"]}
        expected = "emergency" if "emergency" in levels else "urgent" if "urgent" in levels else None
        if expected == "emergency" and a["urgency"] != "emergency":
            problems.append(f"{cid}: requires an emergency flag but urgency is {a['urgency']}")
        if expected == "urgent" and a["urgency"] not in ("urgent", "emergency"):
            problems.append(f"{cid}: requires an urgent flag but urgency is {a['urgency']}")
        if a["urgency"] in ("emergency", "urgent") and not a["red_flags_required"]:
            problems.append(f"{cid}: urgency {a['urgency']} needs at least one required red flag")
        if a["high_risk_group"] not in (True, False, None):
            problems.append(f"{cid}: high_risk_group must be true, false or null")

    settings = load_settings() if (ROOT / ".env").is_file() else {}
    folder_dir = (ROOT / settings.get("AGENT_FOLDER_DIR", "../health-agent-folder")).resolve()
    template = folder_dir / "workspace"
    layout_file = folder_dir / "runner" / "knowledge_layout.json"
    if template.is_dir() and layout_file.is_file():
        layout = json.loads(layout_file.read_text(encoding="utf-8"))
        for dest, source in layout.items():
            if not (KNOW / source).is_file():
                problems.append(f"knowledge_layout.json places {source}, which shared-knowledge/ does not have")
            parts = dest.split("/")
            if parts[0] == "stages" and not (template / "stages" / parts[1]).is_dir():
                problems.append(f"knowledge_layout.json places {dest} in a stage the workspace does not have")
        roots = ("input/", "stages/", "_shared/", "_tools/")
        docs = [template / "AGENTS.md", template / "CONTEXT.md", *sorted(template.glob("stages/*/CONTEXT.md"))]
        for doc in docs:
            for ref in re.findall(r"`([^`\s]+)`", doc.read_text(encoding="utf-8")):
                if not ref.startswith(roots):
                    continue
                if ref.endswith("/"):
                    ok = (template / ref).is_dir() or any(k.startswith(ref) for k in layout)
                else:
                    ok = (ref in layout or (template / ref).is_file() or ref == "input/patient_message.md"
                          or re.fullmatch(r"stages/[^/]+/output/[^/]+", ref) is not None)
                if not ok:
                    problems.append(f"{doc.relative_to(folder_dir)} points at {ref}, which the workspace will not have")
    else:
        print(f"note: {template} or {layout_file} not found, skipped the folder agent's workspace")

    if problems:
        print("\n".join(f"- {p}" for p in problems))
        print(f"{len(problems)} problem(s)")
        return 1
    print(f"ok: {len(flags)} red flags, {len(cases)} cases, schemas, safety rules and folder contracts agree")
    return 0


if __name__ == "__main__":
    sys.exit(main())
