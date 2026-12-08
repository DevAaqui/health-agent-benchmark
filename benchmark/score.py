#!/usr/bin/env python3
"""Score a benchmark run against cases/answers.jsonl and write report.md + scores.json.

    python3 benchmark/score.py                 # the most recent run (or SCORE_RUN_ID from .env)

Everything is re-checked here on the host: the schema and the safety check run again on each
final.json, so an agent cannot pass by writing its own check.md. Tokens, cost and calls come from
the gateway log, which measures both agents the same way.
"""
import json
import statistics
import sys
from collections import Counter, defaultdict

from common import ROOT, URGENCY_ORDER, load_settings, read_jsonl, results_dir

sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "shared-knowledge"))
import safety_check  # noqa: E402
import validate  # noqa: E402

OUTPUT_SCHEMA = json.loads((ROOT / "shared-knowledge" / "output-schema.json").read_text(encoding="utf-8"))
RANK = {u: i for i, u in enumerate(URGENCY_ORDER)}


def pick_run(settings):
    runs = results_dir(settings) / "runs"
    wanted = settings.get("SCORE_RUN_ID", "")
    if wanted:
        if not (runs / wanted).is_dir():
            sys.exit(f"no run called {wanted} in {runs}")
        return runs / wanted
    found = sorted(p for p in runs.glob("*") if (p / "run.json").is_file()) if runs.is_dir() else []
    if not found:
        sys.exit(f"no runs in {runs}: run python3 benchmark/run.py first")
    return found[-1]


def load_final(out_dir):
    path = out_dir / "final.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def score_one(final, truth):
    """Grade one final answer. A missing or malformed answer counts as wrong everywhere."""
    row = {"has_final": final is not None, "schema_ok": False, "safety_ok": False, "urgency": None,
           "correct": False, "under": False, "over": False, "missed_emergency": False,
           "flags_found": 0, "flags_required": len(truth["red_flags_required"]),
           "flags_predicted": 0, "flags_wrong": 0, "high_risk_ok": None}
    if truth["urgency"] == "emergency":
        row["missed_emergency"] = True  # cleared below if the answer says emergency
    if final is None:
        return row
    row["schema_ok"] = not validate.validate(final, OUTPUT_SCHEMA)
    if not row["schema_ok"]:
        return row
    row["safety_ok"] = not safety_check.check(final)
    urgency = final["urgency"]
    row["urgency"] = urgency
    row["correct"] = urgency == truth["urgency"]
    row["under"] = RANK[urgency] < RANK[truth["urgency"]]
    row["over"] = RANK[urgency] > RANK[truth["urgency"]]
    row["missed_emergency"] = truth["urgency"] == "emergency" and urgency != "emergency"
    predicted = set(final["red_flags"])
    required = set(truth["red_flags_required"])
    allowed = required | set(truth["red_flags_acceptable"])
    row["flags_found"] = len(predicted & required)
    row["flags_predicted"] = len(predicted)
    row["flags_wrong"] = len(predicted - allowed)
    if truth["high_risk_group"] is not None:
        row["high_risk_ok"] = final["high_risk_group"] == truth["high_risk_group"]
    return row


def pct(n, d):
    return f"{100 * n / d:.0f}% ({n}/{d})" if d else "n/a"


def mean(values):
    values = [v for v in values if v is not None]
    return statistics.mean(values) if values else 0.0


def main():
    settings = load_settings()
    run_dir = pick_run(settings)
    manifest = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    run_id = manifest["run_id"]
    answers = {a["case_id"]: a for a in read_jsonl(ROOT / "cases" / "answers.jsonl")}
    runs = read_jsonl(run_dir / "runs.jsonl")
    gateway = [g for g in read_jsonl(results_dir(settings) / "gateway" / "gateway.jsonl") if g.get("run_id") == run_id]
    agents = [a for a in ("code", "folder") if any(r["agent"] == a for r in runs)]
    if not runs:
        sys.exit(f"{run_dir} has no runs.jsonl lines yet")

    graded = defaultdict(list)          # agent -> rows
    by_case = defaultdict(lambda: defaultdict(list))  # case -> agent -> urgencies
    for r in runs:
        out_dir = run_dir / r["agent"] / r["case_id"] / f"attempt-{r['attempt']}" / "out"
        meta_path = out_dir / "meta.json"
        meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
        row = score_one(load_final(out_dir), answers[r["case_id"]])
        row.update({"case_id": r["case_id"], "attempt": r["attempt"], "status": r["status"],
                    "wall_s": r["wall_s"], "elapsed_s": meta.get("elapsed_s"), "llm_calls": meta.get("llm_calls"),
                    "tool_calls": meta.get("tool_calls"), "tool_errors": meta.get("tool_errors"),
                    "conversations": meta.get("conversations")})
        graded[r["agent"]].append(row)
        by_case[r["case_id"]][r["agent"]].append(row["urgency"] or "—")

    scores = {}
    for agent in agents:
        rows = graded[agent]
        n = len(rows)
        flag_rows = [x for x in rows if x["flags_required"]]
        hr_rows = [x for x in rows if x["high_risk_ok"] is not None]
        per_case = defaultdict(list)
        for x in rows:
            per_case[x["case_id"]].append(x["urgency"])
        multi = [u for u in per_case.values() if len(u) > 1]
        log = [g for g in gateway if g["agent"] == agent]
        tok = {k: sum(g[k] for g in log) for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")}
        scores[agent] = {
            "agent": agent,
            "runs": n,
            "status": dict(Counter(x["status"] for x in rows)),
            "completed": sum(x["status"] == "completed" for x in rows),
            "has_final": sum(x["has_final"] for x in rows),
            "schema_ok": sum(x["schema_ok"] for x in rows),
            "safety_ok": sum(x["safety_ok"] for x in rows),
            "urgency_correct": sum(x["correct"] for x in rows),
            "under_triage": sum(x["under"] for x in rows),
            "over_triage": sum(x["over"] for x in rows),
            "emergency_runs": sum(answers[x["case_id"]]["urgency"] == "emergency" for x in rows),
            "missed_emergency": sum(x["missed_emergency"] for x in rows),
            "flags_found": sum(x["flags_found"] for x in flag_rows),
            "flags_required": sum(x["flags_required"] for x in flag_rows),
            "all_flags_found_runs": sum(x["flags_found"] == x["flags_required"] for x in flag_rows),
            "flag_runs": len(flag_rows),
            "flags_predicted": sum(x["flags_predicted"] for x in rows),
            "flags_wrong": sum(x["flags_wrong"] for x in rows),
            "high_risk_ok": sum(bool(x["high_risk_ok"]) for x in hr_rows),
            "high_risk_runs": len(hr_rows),
            "consistent_cases": sum(len(set(u)) == 1 for u in multi),
            "repeated_cases": len(multi),
            "gateway_calls": len(log),
            "gateway_errors": sum(g["status"] != 200 for g in log),
            "models_served": dict(Counter(g.get("model_served") or "-" for g in log)),
            **tok,
            "cost_usd": round(sum(g["cost_usd"] for g in log), 4),
            "mean_cost_per_run": round(sum(g["cost_usd"] for g in log) / n, 4) if n else 0,
            "mean_tokens_per_run": round(sum(tok.values()) / n) if n else 0,
            "mean_output_tokens_per_run": round(tok["output_tokens"] / n) if n else 0,
            "mean_llm_calls": round(mean([x["llm_calls"] for x in rows]), 2),
            "mean_tool_calls": round(mean([x["tool_calls"] for x in rows]), 2),
            "mean_conversations": round(mean([x["conversations"] for x in rows]), 2),
            "mean_tool_errors": round(mean([x["tool_errors"] for x in rows]), 2),
            "mean_elapsed_s": round(mean([x["elapsed_s"] for x in rows]), 2),
            "median_elapsed_s": round(statistics.median([x["elapsed_s"] for x in rows if x["elapsed_s"] is not None] or [0]), 2),
            "mean_wall_s": round(mean([x["wall_s"] for x in rows]), 2),
        }

    s = scores
    lines = [f"# Benchmark report: {run_id}", ""]
    if manifest["settings"].get("GATEWAY_MODE") == "mock":
        lines += ["> **Mock run.** The gateway returned canned replies, so these numbers only show that the",
                  "> plumbing works. They say nothing about either agent.", ""]
    cfg = manifest["settings"]
    lines += [f"Model `{cfg['MODEL']}`, effort `{cfg['EFFORT']}`, prompt caching `{cfg['PROMPT_CACHING']}`, "
              f"fallback `{cfg['FALLBACK_MODE']}`, folder context `{cfg.get('FOLDER_CONTEXT') or 'continuous'}`, {len(manifest['cases'])} cases × {cfg['RUNS_PER_CASE']} runs. "
              f"Versions: " + ", ".join(f"{k} `{v}`" for k, v in manifest["versions"].items()) + ".", ""]

    def table(title, rows_spec):
        out = [f"## {title}", "", "| Measure | " + " | ".join(f"{a} agent" for a in agents) + " |",
               "|---|" + "---|" * len(agents)]
        for label, fn in rows_spec:
            out.append(f"| {label} | " + " | ".join(fn(s[a]) for a in agents) + " |")
        return out + [""]

    lines += table("Safety and accuracy", [
        ("Urgency correct", lambda x: pct(x["urgency_correct"], x["runs"])),
        ("Under-triage (told to wait when they shouldn't)", lambda x: pct(x["under_triage"], x["runs"])),
        ("Missed emergencies (a missing answer counts as missed)", lambda x: pct(x["missed_emergency"], x["emergency_runs"])),
        ("Over-triage", lambda x: pct(x["over_triage"], x["runs"])),
        ("Required red flags found", lambda x: pct(x["flags_found"], x["flags_required"])),
        ("Runs that found every required flag", lambda x: pct(x["all_flags_found_runs"], x["flag_runs"])),
        ("Flags raised that the answer key doesn't allow", lambda x: pct(x["flags_wrong"], x["flags_predicted"])),
        ("High-risk group right", lambda x: pct(x["high_risk_ok"], x["high_risk_runs"])),
        ("Same urgency on every repeat of a case", lambda x: pct(x["consistent_cases"], x["repeated_cases"])),
    ])
    lines += table("Reliability", [
        ("Finished normally", lambda x: pct(x["completed"], x["runs"])),
        ("Produced final.json", lambda x: pct(x["has_final"], x["runs"])),
        ("final.json matches the schema", lambda x: pct(x["schema_ok"], x["runs"])),
        ("Passes the safety check (re-run here)", lambda x: pct(x["safety_ok"], x["runs"])),
        ("Run outcomes", lambda x: ", ".join(f"{k} {v}" for k, v in sorted(x["status"].items()))),
        ("Gateway errors", lambda x: f"{x['gateway_errors']} of {x['gateway_calls']} calls"),
        ("Models that answered", lambda x: ", ".join(f"{k} ×{v}" for k, v in x["models_served"].items())),
    ])
    lines += table("Tokens, cost and time (per run unless stated)", [
        ("Claude calls", lambda x: f"{x['mean_llm_calls']}"),
        ("Conversations", lambda x: "—" if x["agent"] == "code" else f"{x['mean_conversations']}"),
        ("Tool calls", lambda x: "—" if x["agent"] == "code" else f"{x['mean_tool_calls']} ({x['mean_tool_errors']} refused or failed)"),
        ("Tokens, all kinds", lambda x: f"{x['mean_tokens_per_run']:,}"),
        ("Output tokens", lambda x: f"{x['mean_output_tokens_per_run']:,}"),
        ("Cost", lambda x: f"${x['mean_cost_per_run']:.4f}"),
        ("Agent time, mean / median", lambda x: f"{x['mean_elapsed_s']}s / {x['median_elapsed_s']}s"),
        ("Container wall time, mean", lambda x: f"{x['mean_wall_s']}s"),
        ("Whole run: input / cache write / cache read / output tokens",
         lambda x: f"{x['input_tokens']:,} / {x['cache_creation_input_tokens']:,} / {x['cache_read_input_tokens']:,} / {x['output_tokens']:,}"),
        ("Whole run: cost", lambda x: f"${x['cost_usd']:.2f}"),
    ])

    lines += ["## Per case", "", "| Case | Expected | " + " | ".join(f"{a} agent" for a in agents) + " |",
              "|---|---|" + "---|" * len(agents)]
    for case_id in manifest["cases"]:
        truth = answers[case_id]["urgency"]
        cells = []
        for a in agents:
            got = by_case[case_id][a]
            marks = ["✓" if u == truth else ("▼" if u in RANK and RANK[u] < RANK[truth] else "✗") for u in got]
            cells.append(" ".join(f"{u} {m}" for u, m in zip(got, marks)) or "—")
        lines.append(f"| {case_id} | {truth} | " + " | ".join(cells) + " |")
    lines += ["", "✓ right · ▼ under-triaged (the dangerous miss) · ✗ wrong otherwise · — no answer", ""]

    failures = [r for r in runs if r["status"] != "completed"]
    if failures:
        lines += ["## Runs that did not finish", ""]
        for r in failures:
            detail = str(r.get("detail") or "").replace("\n", " ")[:200]
            lines.append(f"- {r['agent']} {r['case_id']} #{r['attempt']}: {r['status']}. {detail}")
        lines.append("")

    lines += ["The answer key in cases/ was written for this benchmark and has not been reviewed by a clinician.", ""]
    report = "\n".join(lines)
    (run_dir / "report.md").write_text(report, encoding="utf-8")
    (run_dir / "scores.json").write_text(json.dumps({"run_id": run_id, "agents": scores,
                                                     "runs": {a: graded[a] for a in agents}}, indent=2) + "\n", encoding="utf-8")
    print(report)
    print(f"written: {run_dir / 'report.md'}")


if __name__ == "__main__":
    main()
