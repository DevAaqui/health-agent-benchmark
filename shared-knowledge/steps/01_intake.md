# Step 1 — Intake

Job: turn the patient message into structured facts. Record what the message says. Do not judge urgency and do not diagnose.

Rules:

1. Describe the patient: the person the message is about. The writer may be someone else (a parent, relative or friend); record who wrote it in `writer`.
2. Copy facts as stated. If something is not mentioned, write `not stated` (or an empty list).
3. List every symptom separately, with its duration, severity and onset as the message describes them.
4. Record any temperature exactly as given, with its unit. Treatments include medicines, chemotherapy and recent new medicines.
5. Anything about other people (for example a friend's illness) goes in `other_people_mentioned`, never in the patient's symptoms.
6. Keep up to 5 short quotes of the patient's own words for the details that matter most in `key_quotes`.

Output: JSON matching `schemas/01_intake.schema.json`.
