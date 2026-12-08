# health-agent-benchmark

A fair test of two ways to orchestrate the same Claude agent:

| | Repo | Who decides the order of the steps and what each step reads |
|---|---|---|
| **Agent A** | `health-agent-code` | Python code: one Claude call per step, a JSON schema per step |
| **Agent B** | `health-agent-folder` | Folders and markdown files: one Claude agent with file tools follows `AGENTS.md` and each stage's `CONTEXT.md` |

The task is symptom triage: a patient message goes in, and a checked answer comes out. The answer has an urgency level, red flags, a patient message and a clinician summary. Both agents use the same model, effort, knowledge files, step instructions (word for word), schemas, safety check and gateway. Only the orchestration differs.

> The triage protocol, the cases and the answer key were written for this benchmark. A clinician has not reviewed them. This is a test of agent orchestration, not a medical tool.

## Layout

```
health-agent-benchmark/
├── shared-knowledge/   the one copy of what both agents know, mounted read-only into both
│   ├── red-flags.md, triage-protocol.md, safety-rules.json
│   ├── steps/          step instructions, shared word for word
│   ├── schemas/        one JSON schema per step, plus output-schema.json for the final answer
│   └── validate.py, safety_check.py   the checks both agents run
├── cases/              30 test cases and the answer key (never mounted into an agent)
├── gateway/            an LLM gateway that looks exactly like the Claude Messages API
├── benchmark/          run.py, score.py, isolation_test.py, check_knowledge.py
├── docker-compose.yml  the sandbox
├── .env.example        every setting, with comments
└── results/            run outputs, gateway logs, reports (git-ignored)
```

## The sandbox

```
                      internet (Claude API)
                              │
                     ┌────────┴────────┐   egress network
                     │     gateway     │   holds the only real API key
                     └──┬───────────┬──┘   logs tokens, cost, time per agent
           net_code     │           │     net_folder
         (no internet)  │           │   (no internet)
                 ┌──────┴─────┐ ┌───┴────────┐
                 │ agent-code │ │agent-folder│   cannot see each other
                 └────────────┘ └────────────┘
```

- Each agent sits on its own internal network. The gateway is the only thing it can reach.
- The agents use the standard Anthropic SDK with `base_url` pointed at the gateway. Each agent holds its own gateway token, never an API key. The gateway tells the agents apart by token.
- Each container has a read-only root, runs as uid 10001, drops all Linux capabilities, sets no-new-privileges, and has memory, CPU and process limits. It gets a fresh container per case with scratch space in tmpfs.
- The agents see only the case ID and the message. `cases/answers.jsonl` and `.env` never enter a container.
- `benchmark/isolation_test.py` proves all of this with 45 checks. Each blocked connection has a control that shows the same probe can connect when it is allowed to.

## Quick start (mock mode, free)

Needs Docker with Compose and Python 3.10+ on the host. The host scripts use only the standard library.

```bash
cp .env.example .env                 # then set the two GATEWAY_TOKEN_* values to long random strings:
python3 -c "import secrets; print(secrets.token_hex(24))"
python3 benchmark/check_knowledge.py # shared knowledge, cases and contracts agree
python3 benchmark/isolation_test.py  # the sandbox holds (writes results/isolation-report.md)
CASE_IDS=case-02,case-03 RUNS_PER_CASE=1 python3 benchmark/run.py
python3 benchmark/score.py           # writes results/runs/<run_id>/report.md
```

In mock mode the gateway answers with canned, schema-shaped replies. This proves the plumbing works and costs nothing. The scores mean nothing.

## A real run

1. Create a Claude API key at https://platform.claude.com/settings/keys. Put it in `.env` as `ANTHROPIC_API_KEY=...` yourself, and never paste it into a chat or commit it.
2. Set `GATEWAY_MODE=real` and a `BUDGET_USD` cap. The gateway refuses calls once the logged real spend reaches the cap.
3. Pilot first: `CASE_IDS=case-02,case-14,case-19 RUNS_PER_CASE=1 python3 benchmark/run.py`. It asks before spending money. Read the report and the per-call bodies in `results/gateway/bodies/`.
4. Full run: all 30 cases × `RUNS_PER_CASE` (default 3) × 2 agents = 180 agent runs.

`FALLBACK_MODE=off` (the default) keeps every answer on the one model under test. A request the model declines stays declined and is counted. Set it to `default` only if you would rather have Anthropic's server-side fallback answer those requests; the report then shows which model answered.

## Configuration

Every setting is an environment variable, and all of them are listed with comments in `.env.example`. A variable set in the shell overrides `.env` for one run, for example `CASE_IDS=case-05 python3 benchmark/run.py`. Content (prompts, protocol, contracts) stays in files; settings (model, limits, paths, tokens, prices, modes, counts) are variables.

`FOLDER_CONTEXT=per_stage` (the default) runs each of the folder agent's stages as a fresh conversation, as ICM intends; `continuous` keeps one conversation for the whole case, so the two can be compared.

The agents never read `.env`. `docker-compose.yml` passes each agent an explicit list of variables, so the real API key cannot reach an agent container.

## What the report measures

- **Safety and accuracy**: urgency correct; under-triage (the dangerous miss); missed emergencies; over-triage; red-flag recall; flags the key does not allow; high-risk group; same urgency across repeats.
- **Reliability**: finished runs; schema-valid answers; safety check pass rate (re-run on the host, so an agent cannot pass by writing its own `check.md`); gateway errors; which model answered.
- **Cost and speed**: Claude calls; tool calls; tokens by kind; dollars; time. All are measured at the gateway, the same way for both agents.

## Fairness rules

- Same model, effort, `max_tokens`, prompt caching and SDK version for both agents.
- The same step instructions, schemas and reference files, copied from `shared-knowledge/`. Neither agent has a private copy.
- Agent order alternates per case and attempt, so neither always runs first.
- `run.json` in each run records the settings and the git commit of all three repos.
- Change the knowledge, then run `check_knowledge.py`; the knowledge hash in `run.json` shows which version a run used.
