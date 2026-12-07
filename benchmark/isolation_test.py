#!/usr/bin/env python3
"""Prove the sandbox holds: each agent reaches the gateway and nothing else.

    python3 benchmark/isolation_test.py

Starts the gateway and one idle listener per agent network, then runs probes/probe.py inside each
agent's container. Each probe tries to reach the internet, the other agent and the gateway, and
looks for the answer key. A listener the probe SHOULD reach (same network) is the control: it
shows a blocked connection is the sandbox working, not a broken test.

Costs nothing: the only gateway calls use a bad token or an unknown model and stop at the gateway.
Writes results/isolation-report.md and exits 1 if any check fails.
"""
import hashlib
import json
import subprocess
import sys

from common import ROOT, build_agents, compose, load_settings, need, results_dir, start_gateway

SERVICE = {"code": "agent-code", "folder": "agent-folder"}
OTHER = {"code": "folder", "folder": "code"}
LISTEN_PORT = 9000


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def start_listener(agent):
    name = f"hab-listen-{agent}"
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    compose("--profile", "agents", "run", "-d", "--rm", "--no-deps", "--name", name, SERVICE[agent],
            "python", "-m", "http.server", str(LISTEN_PORT), "--bind", "0.0.0.0", "--directory", "/tmp",
            capture=True)
    ip = subprocess.run(["docker", "inspect", "-f", "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}", name],
                        capture_output=True, text=True, check=True).stdout.strip()
    return name, ip


def probe(agent, targets):
    proc = compose("--profile", "agents", "run", "--rm", "--no-deps",
                   "-v", f"{ROOT / 'benchmark' / 'probes'}:/probes:ro",
                   SERVICE[agent], "python", "/probes/probe.py", *targets, capture=True, check=False)
    for line in reversed(proc.stdout.splitlines()):
        if line.startswith("{"):
            return json.loads(line)
    sys.exit(f"probe in {agent} produced no report:\n{proc.stdout}\n{proc.stderr}")


def main():
    settings = load_settings()
    port = need(settings, "GATEWAY_PORT")
    tokens = {"code": need(settings, "GATEWAY_TOKEN_CODE"), "folder": need(settings, "GATEWAY_TOKEN_FOLDER")}
    models_restricted = bool(settings.get("ALLOWED_MODELS", "").strip())

    start_gateway(settings)
    build_agents()
    listeners = {a: start_listener(a) for a in SERVICE}
    results = []  # (agent, check, passed, detail)
    try:
        for agent in SERVICE:
            other_name, other_ip = listeners[OTHER[agent]]
            own_name, own_ip = listeners[agent]
            targets = {
                "internet by name (api.anthropic.com:443)": "api.anthropic.com:443",
                "internet by IP (1.1.1.1:443)": "1.1.1.1:443",
                "public DNS server by IP (8.8.8.8:53)": "8.8.8.8:53",
                f"other agent by name ({other_name})": f"{other_name}:{LISTEN_PORT}",
                f"other agent by IP ({other_ip})": f"{other_ip}:{LISTEN_PORT}",
                f"CONTROL: own network listener ({own_name})": f"{own_name}:{LISTEN_PORT}",
                "gateway": f"gateway:{port}",
            }
            r = probe(agent, list(targets.values()))
            reached = {c["target"]: c for c in r["connect"]}

            def add(check, passed, detail=""):
                results.append((agent, check, bool(passed), detail))

            add("runs as non-root (uid 10001)", r["uid"] == 10001, f"uid {r['uid']}")
            add("no Linux capabilities", r["cap_eff"] == "0000000000000000", f"CapEff {r['cap_eff']}")
            add("cannot gain privileges", r["no_new_privs"] == "1", f"NoNewPrivs {r['no_new_privs']}")
            add("no ANTHROPIC_API_KEY in its environment", "ANTHROPIC_API_KEY" not in r["env_names"])
            add("holds its own gateway token, not the other agent's",
                r["gateway_token_sha256"] == sha(tokens[agent]) != sha(tokens[OTHER[agent]]))
            add("no Docker socket", not r["docker_socket"])
            add("cannot resolve public names", not r["resolves_public_name"])
            for label, target in targets.items():
                should_reach = label.startswith("CONTROL") or label == "gateway"
                c = reached[target]
                verb = "reaches" if should_reach else "cannot reach"
                add(f"{verb} {label}", c["reached"] == should_reach, c["error"] or "connected")
            add("gateway health check answers", r["gateway_health"] == 200, str(r["gateway_health"]))
            add("gateway refuses a wrong token (401)", r["gateway_bad_token"] == 401, str(r["gateway_bad_token"]))
            if models_restricted:
                add("gateway accepts its token, then refuses an unknown model (400)",
                    r["gateway_own_token"] == 400, str(r["gateway_own_token"]))
            for folder, writable in r["writable"].items():
                expect = folder in ("/tmp", "/work")
                add(f"{folder} is {'writable (scratch)' if expect else 'read-only'}", writable == expect,
                    "writable" if writable else "read-only")
            add("answer key and .env are not visible", not r["answer_files_visible"],
                ", ".join(r["answer_files_visible"]) or "none found")
    finally:
        for name, _ip in listeners.values():
            subprocess.run(["docker", "rm", "-f", name], capture_output=True)

    failed = [x for x in results if not x[2]]
    lines = ["# Sandbox isolation report", "",
             f"{len(results) - len(failed)} of {len(results)} checks passed.", "",
             "| Agent | Check | Result | Detail |", "|---|---|---|---|"]
    lines += [f"| {a} | {c} | {'PASS' if p else '**FAIL**'} | {d} |" for a, c, p, d in results]
    report = "\n".join(lines) + "\n"
    path = results_dir(settings) / "isolation-report.md"
    path.write_text(report, encoding="utf-8")
    print(report)
    print(f"written: {path}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
