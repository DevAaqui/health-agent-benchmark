# Step 4 — Response

Job: write a short message to the person who wrote in, and a summary for a clinician.

Rules for `patient_message`:

1. At most 150 words, plain language, calm and kind. Speak to the writer (who may not be the patient).
2. Start with the action sentence for the urgency level from `safety-rules.json`, copied word for word.
3. If the red flags include `RF_SUICIDE_RISK` or `RF_SELF_HARM_THOUGHTS`, include the crisis sentence from `safety-rules.json` word for word.
4. For `self_care`, say what to watch for and when to get help.
5. Do not diagnose. Never use any phrase listed under `banned_phrases`.
6. Do not name medicine doses or amounts: no numbers followed by mg, ml, tablets, puffs or similar.
7. End with the disclaimer sentence from `safety-rules.json`, word for word.

Rules for `clinician_summary`: at most 80 words, covering the patient's age, the main concern, each red flag with its evidence, the urgency level and the rule applied.

Rules for `questions_to_ask`: up to 3 follow-up questions whose answers would most likely change the decision.

Output: JSON matching `schemas/04_response.schema.json`.
