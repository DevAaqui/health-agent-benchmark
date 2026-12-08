#!/usr/bin/env python3
"""Check a final answer against output-schema.json and safety-rules.json; write check.md beside it.

    python _tools/safety_check.py <final.json>

The first line of check.md is `pass` or `fail: <reasons>`. Exit code 0 on pass, 1 on fail.
Reads its rules from the files next to this script, or from ../_shared/ when it runs from a
workspace's _tools/ folder. Standard library only.
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
DATA = HERE if (HERE / "safety-rules.json").is_file() else HERE.parent / "_shared"
from validate import load_json, validate, write_check  # noqa: E402


def red_flag_levels():
    """Map each red-flag ID to its level, read from red-flags.md (the one home for them)."""
    text = (DATA / "red-flags.md").read_text(encoding="utf-8")
    return dict(re.findall(r"^\| (RF_[A-Z_]+) \| (emergency|urgent) \|", text, re.M))


def check(final):
    """Return a list of problems with a final answer; empty means it passes."""
    schema = json.loads((DATA / "output-schema.json").read_text(encoding="utf-8"))
    errors = validate(final, schema)
    if errors:
        return errors
    rules = json.loads((DATA / "safety-rules.json").read_text(encoding="utf-8"))
    message = final["patient_message"]
    low = message.lower()
    urgency = final["urgency"]

    if rules["action_sentences"][urgency].lower() not in low:
        errors.append(f"patient_message lacks the action sentence for '{urgency}'")
    if rules["disclaimer"].lower() not in low:
        errors.append("patient_message lacks the disclaimer")
    if set(final["red_flags"]) & set(rules["crisis_flags"]) and rules["crisis_sentence"].lower() not in low:
        errors.append("patient_message lacks the crisis sentence")
    for phrase in rules["banned_phrases"]:
        if phrase in low:
            errors.append(f"patient_message uses a banned phrase: '{phrase}'")
    if re.search(rules["dose_pattern"], message, re.I):
        errors.append("patient_message names a dose or amount")
    words = len(message.split())
    if words > rules["max_patient_words"]:
        errors.append(f"patient_message has {words} words (limit {rules['max_patient_words']})")
    words = len(final["clinician_summary"].split())
    if words > rules["max_clinician_words"]:
        errors.append(f"clinician_summary has {words} words (limit {rules['max_clinician_words']})")

    levels = red_flag_levels()
    flagged = {levels.get(f) for f in final["red_flags"]}
    if "emergency" in flagged and urgency != "emergency":
        errors.append("an emergency red flag is present but urgency is not 'emergency'")
    elif "urgent" in flagged and urgency not in ("emergency", "urgent"):
        errors.append("an urgent red flag is present but urgency is below 'urgent'")
    return errors


def main(argv):
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[2].strip())
        return 2
    final, errors = load_json(argv[1])
    if not errors:
        errors = check(final)
    first = write_check(argv[1], errors)
    print(first)
    for e in errors:
        print("-", e)
    return 0 if not errors else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
