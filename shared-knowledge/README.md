# Shared knowledge

The one home for everything both agents must know. It is mounted read-only into both sandboxes: at `/knowledge` for the code agent and at `_shared/` inside the folder agent's workspace. Edit it here and nowhere else.

| File | What it is |
|---|---|
| `triage-protocol.md` | the four urgency levels and the rules that choose one |
| `red-flags.md` | every red flag: ID, level, criteria |
| `safety-rules.json` | required sentences, banned phrases and limits for the patient message |
| `steps/` | the instruction for each step, the same words for both agents |
| `schemas/` | the JSON schema for each step's output |
| `output-schema.json` | the schema for the final answer |
| `validate.py` | checks a JSON file against a schema and writes `check.md` |
| `safety_check.py` | checks a final answer against the safety rules and writes `check.md` |

Written for this benchmark only. Simplified. Not clinical guidance.
