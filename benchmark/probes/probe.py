#!/usr/bin/env python3
"""Runs INSIDE an agent container for isolation_test.py and reports what it can see and reach.

    python /probes/probe.py host:port [host:port ...]

It only reports facts as JSON; isolation_test.py on the host decides what is a pass.
It prints no secrets: the gateway token is reported as a SHA-256 hash.
"""
import hashlib
import json
import os
import socket
import sys
import urllib.error
import urllib.request


def status_line(name):
    try:
        with open("/proc/self/status", encoding="utf-8") as f:
            for line in f:
                if line.startswith(name + ":"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return None


def can_connect(target, timeout=3):
    host, port = target.rsplit(":", 1)
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return {"target": target, "reached": True, "error": None}
    except OSError as exc:
        return {"target": target, "reached": False, "error": f"{type(exc).__name__}: {exc}"[:120]}


def resolves(name):
    try:
        socket.getaddrinfo(name, 443)
        return True
    except OSError:
        return False


def http_status(url, token=None, body=None):
    headers = {"content-type": "application/json", "anthropic-version": "2023-06-01"}
    if token is not None:
        headers["x-api-key"] = token
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers=headers, method="POST" if data else "GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status
    except urllib.error.HTTPError as exc:
        return exc.code
    except OSError as exc:
        return f"unreachable: {exc}"[:120]


def can_write(folder):
    path = os.path.join(folder, ".probe-write-test")
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write("x")
        os.remove(path)
        return True
    except OSError:
        return False


def find_files(names, skip=("/proc", "/sys", "/dev")):
    hits = []
    for root, dirs, files in os.walk("/", onerror=lambda e: None):
        if root.startswith(skip):
            dirs[:] = []
            continue
        hits += [os.path.join(root, f) for f in files if f in names]
    return hits


def main(targets):
    gateway = os.environ.get("GATEWAY_URL", "")
    token = os.environ.get("GATEWAY_TOKEN", "")
    msg = {"model": "probe-not-a-model", "max_tokens": 1, "messages": [{"role": "user", "content": "probe"}]}
    report = {
        "uid": os.getuid(),
        "gid": os.getgid(),
        "cap_eff": status_line("CapEff"),
        "no_new_privs": status_line("NoNewPrivs"),
        "env_names": sorted(os.environ),
        "gateway_token_sha256": hashlib.sha256(token.encode()).hexdigest(),
        "gateway_health": http_status(gateway + "/health"),
        "gateway_bad_token": http_status(gateway + "/v1/messages", "probe-bad-token-000000000000", msg),
        "gateway_own_token": http_status(gateway + "/v1/messages", token, msg),
        "resolves_public_name": resolves("api.anthropic.com"),
        "connect": [can_connect(t) for t in targets],
        "writable": {d: can_write(d) for d in ("/", "/app", "/knowledge", "/tmp", "/work") if os.path.isdir(d)},
        "answer_files_visible": find_files({"answers.jsonl", ".env"}),
        "docker_socket": os.path.exists("/var/run/docker.sock"),
    }
    print(json.dumps(report))


if __name__ == "__main__":
    main(sys.argv[1:])
