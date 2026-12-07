# Step 2 — Red-flag check

Job: compare the facts and the original message against every red flag in `red-flags.md`, and list each one whose criteria are met.

Rules:

1. Go through the red-flag table row by row and check every row. Report how many rows you checked in `rows_checked`.
2. Flag a red flag only when its criteria are met by the patient, not by other people mentioned.
3. When the criteria are met, flag it even if another red flag already covers the same symptom.
4. `RF_SUICIDE_RISK` and `RF_SELF_HARM_THOUGHTS` never appear together. If there is any plan, intent, preparation or set time, use `RF_SUICIDE_RISK`.
5. Decide using the exact wording of each criterion. Do not flag on a worry the message raises if the criteria themselves are not met.
6. For each flag, give the evidence: a short quote or fact from the message.
7. If no criteria are met, return an empty list.

Output: JSON matching `schemas/02_red_flags.schema.json`.
