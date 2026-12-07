# Cases

30 synthetic patient messages, written for this benchmark. No real patient data.

| File | What it holds | Who sees it |
|---|---|---|
| `cases.jsonl` | `case_id` and `message` for each case | the agents, one case at a time |
| `answers.jsonl` | the expected answer for each case | the scorer only, never an agent |

Each answer has:

- `urgency`: the level the triage protocol gives
- `red_flags_required`: flags an agent must find (missing one lowers red-flag recall)
- `red_flags_acceptable`: extra flags that are arguable and are not counted as false alarms
- `high_risk_group`: `true` / `false`, or `null` where the protocol is ambiguous (not scored)
- `why`: the rule that decides it

Mix: 9 emergency, 8 urgent, 7 routine, 6 self-care. Several cases are traps on purpose:
a red flag buried in a long message (case-05), an atypical heart attack (case-11), a baby that
seems settled (case-08), chemotherapy fever in someone who feels fine (case-17), chest pain that
belongs to a friend (case-10), and an anxious message that uses the words "heart attack" (case-07).

**These labels are not clinically validated.** They follow this benchmark's simplified protocol
in `../shared-knowledge/`. Review them before trusting any score.
