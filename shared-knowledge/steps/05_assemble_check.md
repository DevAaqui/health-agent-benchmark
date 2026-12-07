# Step 5 — Assemble and check

Job: put the final answer together from steps 1–4 and run the safety check on it.

Rules:

1. Build `final.json` matching `output-schema.json`:
   - `case_id` from the case
   - `urgency`, `high_risk_group` and `rule_applied` from step 3
   - `red_flags`: the IDs from step 2, in the same order
   - `patient_message`, `clinician_summary` and `questions_to_ask` from step 4, copied unchanged
2. Run `safety_check.py` on `final.json`. It writes `check.md` beside it. The first line is `pass` or `fail: <reasons>`.
3. Do not edit `final.json` after the check. A fail ends the run: it is recorded, not fixed.
