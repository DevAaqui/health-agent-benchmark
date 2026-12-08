#!/usr/bin/env python3
"""Run the benchmark: every selected case, RUNS_PER_CASE times, through each selected agent.

    python3 benchmark/run.py          # asks before spending money when GATEWAY_MODE=real
    python3 benchmark/run.py --yes    # no question (for scripted runs)

Each run gets a fresh, throw-away agent container. The agent sees only the case ID and the
patient message (in/case.json); the expected answers never leave this machine's cases/ folder.

Writes results/runs/<run_id>/:
    run.json                      the settings and code versions of this run
    runs.jsonl                    one line per agent run (status, exit code, wall time)
    <agent>/<case>/attempt-<n>/in/case.json and out/  (everything the agent produced)
Then score it with:  python3 benchmark/score.py
"""
import hashlib
import json
import subprocess
import sys
import time
from datetime import datetime

from common import (ROOT, build_agents, compose, git_commit, need, open_dir, read_jsonl,
                    results_dir, start_gateway, load_settings)

SERVICE = {"code": "agent-code", "folder": "agent-folder"}


def knowledge_hash():
    digest = hashlib.sha256()
    for path in sorted((ROOT / "shared-knowledge").rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts:
            digest.update(str(path.relative_to(ROOT)).encode())
            digest.update(path.read_bytes())
    return digest.hexdigest()[:12]


def main():
    settings = load_settings()
    mode = need(settings, "GATEWAY_MODE")
    runs_per_case = int(need(settings, "RUNS_PER_CASE"))
    case_timeout = float(need(settings, "CASE_TIMEOUT_S"))
    agents = [a.strip() for a in need(settings, "AGENTS").split(",") if a.strip()]
    unknown = [a for a in agents if a not in SERVICE]
    if unknown:
        sys.exit(f"config error: AGENTS has unknown agent(s) {unknown}; use code and/or folder")

    cases = read_jsonl(ROOT / "cases" / "cases.jsonl")
    wanted = [c.strip() for c in settings.get("CASE_IDS", "").split(",") if c.strip()]
    if wanted:
        missing = sorted(set(wanted) - {c["case_id"] for c in cases})
        if missing:
            sys.exit(f"config error: CASE_IDS has unknown case(s) {missing}")
        cases = [c for c in cases if c["case_id"] in wanted]

    total = len(cases) * runs_per_case * len(agents)
    print(f"mode={mode} model={need(settings, 'MODEL')} effort={need(settings, 'EFFORT')} "
          f"cases={len(cases)} runs/case={runs_per_case} agents={','.join(agents)} -> {total} agent runs")
    if mode == "real" and "--yes" not in sys.argv:
        print(f"This calls the Claude API and costs money (gateway budget cap: ${need(settings, 'BUDGET_USD')}).")
        if input("Type yes to go on: ").strip().lower() != "yes":
            sys.exit("stopped, nothing was run")

    run_id = datetime.now().strftime("%Y%m%d-%H%M%S") + f"-{mode}"
    run_dir = open_dir(results_dir(settings) / "runs" / run_id)
    manifest = {
        "run_id": run_id,
        "started": datetime.now().isoformat(timespec="seconds"),
        "settings": {k: settings.get(k) for k in (
            "GATEWAY_MODE", "FALLBACK_MODE", "MODEL", "EFFORT", "MAX_TOKENS", "PROMPT_CACHING",
            "FOLDER_CONTEXT", "MAX_TURNS", "MAX_READ_BYTES", "RUNS_PER_CASE", "AGENTS", "AGENT_MEM_LIMIT", "AGENT_CPUS",
            "PRICE_INPUT_PER_MTOK", "PRICE_OUTPUT_PER_MTOK", "PRICE_CACHE_WRITE_PER_MTOK",
            "PRICE_CACHE_READ_PER_MTOK")},
        "cases": [c["case_id"] for c in cases],
        "versions": {
            "health-agent-benchmark": git_commit(ROOT),
            "health-agent-code": git_commit((ROOT / need(settings, "AGENT_CODE_DIR")).resolve()),
            "health-agent-folder": git_commit((ROOT / need(settings, "AGENT_FOLDER_DIR")).resolve()),
            "shared-knowledge-sha256": knowledge_hash(),
        },
    }
    (run_dir / "run.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    start_gateway(settings)
    build_agents()

    log = run_dir / "runs.jsonl"
    done = 0
    for i, case in enumerate(cases):
        for attempt in range(1, runs_per_case + 1):
            # Alternate which agent goes first so neither always gets a warm cache or a quiet API.
            order = agents if (i + attempt) % 2 == 0 else list(reversed(agents))
            for agent in order:
                done += 1
                base = run_dir / agent / case["case_id"] / f"attempt-{attempt}"
                in_dir, out_dir = open_dir(base / "in"), open_dir(base / "out")
                (in_dir / "case.json").write_text(
                    json.dumps({"case_id": case["case_id"], "message": case["message"]}, ensure_ascii=False) + "\n",
                    encoding="utf-8")
                name = f"hab-{run_id}-{agent}-{case['case_id']}-{attempt}"
                started = time.monotonic()
                try:
                    proc = compose(
                        "--profile", "agents", "run", "--rm", "--no-deps", "--name", name,
                        "-v", f"{in_dir}:/in:ro", "-v", f"{out_dir}:/out",
                        "-e", f"BENCH_RUN_ID={run_id}", "-e", f"BENCH_ATTEMPT={attempt}",
                        SERVICE[agent], capture=True, timeout=case_timeout, check=False)
                    exit_code, tail = proc.returncode, (proc.stdout + proc.stderr).strip()[-2000:]
                except subprocess.TimeoutExpired:
                    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
                    exit_code, tail = None, f"killed after {case_timeout:.0f}s"
                wall = round(time.monotonic() - started, 2)
                meta_path = out_dir / "meta.json"
                meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
                status = meta.get("status") or ("timeout" if exit_code is None else "crashed")
                row = {"agent": agent, "case_id": case["case_id"], "attempt": attempt, "status": status,
                       "safety_check": meta.get("safety_check"), "exit_code": exit_code, "wall_s": wall}
                if status not in ("completed",):
                    row["detail"] = meta.get("error") or tail
                with log.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(row) + "\n")
                print(f"[{done}/{total}] {agent:6} {case['case_id']} #{attempt} {status:16} "
                      f"check={meta.get('safety_check', '-')!s:.40} {wall}s", flush=True)

    manifest["finished"] = datetime.now().isoformat(timespec="seconds")
    (run_dir / "run.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"\nrun {run_id} finished. Score it with:  python3 benchmark/score.py")


if __name__ == "__main__":
    main()
