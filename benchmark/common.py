"""Shared helpers for the host-side benchmark scripts. Standard library only.

Settings come from .env, and a variable set in the shell wins over .env (the same rule
docker compose uses), so a one-off override looks like:  CASE_IDS=case-02 python3 benchmark/run.py
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
URGENCY_ORDER = ["self_care", "routine", "urgent", "emergency"]


def load_settings():
    if not ENV_FILE.is_file():
        sys.exit(f"{ENV_FILE} is missing: copy .env.example to .env and fill it in")
    settings = {}
    for raw in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        settings[key.strip()] = value
    for key in settings:
        if key in os.environ:
            settings[key] = os.environ[key]
    return settings


def need(settings, name):
    value = settings.get(name, "")
    if value == "":
        sys.exit(f"config error: {name} is not set in .env")
    return value


def results_dir(settings):
    path = Path(need(settings, "RESULTS_DIR"))
    return path if path.is_absolute() else (ROOT / path).resolve()


def open_dir(path):
    """Create a folder the containers' non-root user (uid 10001) can write to."""
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o777)
    return path


def compose(*args, extra_env=None, capture=False, timeout=None, check=True):
    """Run docker compose in the benchmark folder. Never prints the environment."""
    env = dict(os.environ)
    env.update(extra_env or {})
    cmd = ["docker", "compose", "--env-file", str(ENV_FILE), *args]
    return subprocess.run(cmd, cwd=ROOT, env=env, text=True, timeout=timeout, check=check,
                          capture_output=capture)


def start_gateway(settings):
    open_dir(results_dir(settings))
    open_dir(results_dir(settings) / "gateway")
    compose("up", "-d", "--build", "--wait", "gateway")


def build_agents():
    compose("--profile", "agents", "build", "agent-code", "agent-folder")


def read_jsonl(path):
    path = Path(path)
    if not path.is_file():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def git_commit(path):
    try:
        out = subprocess.run(["git", "-C", str(path), "rev-parse", "--short", "HEAD"],
                             capture_output=True, text=True, check=True)
        dirty = subprocess.run(["git", "-C", str(path), "status", "--porcelain"],
                               capture_output=True, text=True, check=True).stdout.strip()
        return out.stdout.strip() + ("-dirty" if dirty else "")
    except (subprocess.CalledProcessError, FileNotFoundError):
        return "not-a-git-repo"
