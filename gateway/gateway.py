#!/usr/bin/env python3
"""LLM gateway: looks exactly like the Claude Messages API to the agents.

- The agents point the standard Anthropic SDK at this gateway (base_url) with their own gateway
  token. They never hold a real API key.
- GATEWAY_MODE=mock answers with canned Claude-shaped replies (free, for testing the plumbing).
- GATEWAY_MODE=real forwards each request to the Claude API with the real key, which only this
  process holds.
- Every call is logged with tokens, latency and cost per agent, measured in one place for both
  agents. A budget cap stops real spending.

All configuration comes from environment variables. See ../.env.example.
"""
import json
import os
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


def env(name):
    value = os.environ.get(name)
    if value is None:
        sys.exit(f"gateway config error: environment variable {name} is not set")
    return value


MODE = env("GATEWAY_MODE")
PORT = int(env("GATEWAY_PORT"))
LOG_DIR = Path(env("LOG_DIR"))
LOG_BODIES = env("LOG_BODIES").lower() == "true"
BUDGET_USD = float(env("BUDGET_USD"))
PRICES = {
    "input": float(env("PRICE_INPUT_PER_MTOK")),
    "output": float(env("PRICE_OUTPUT_PER_MTOK")),
    "cache_write": float(env("PRICE_CACHE_WRITE_PER_MTOK")),
    "cache_read": float(env("PRICE_CACHE_READ_PER_MTOK")),
}
ALLOWED_MODELS = {m.strip() for m in env("ALLOWED_MODELS").split(",") if m.strip()}
TOKENS = {env("GATEWAY_TOKEN_CODE"): "code", env("GATEWAY_TOKEN_FOLDER"): "folder"}

if MODE not in ("mock", "real"):
    sys.exit("gateway config error: GATEWAY_MODE must be 'mock' or 'real'")
for token in TOKENS:
    if len(token) < 16 or token.startswith("change-me"):
        sys.exit("gateway config error: set GATEWAY_TOKEN_CODE and GATEWAY_TOKEN_FOLDER to long random values")

if MODE == "real":
    import anthropic

    API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
    if not API_KEY:
        sys.exit("gateway config error: GATEWAY_MODE=real needs ANTHROPIC_API_KEY")
    FALLBACK_MODE = env("FALLBACK_MODE")
    UPSTREAM = anthropic.Anthropic(
        api_key=API_KEY,
        timeout=float(env("UPSTREAM_TIMEOUT_S")),
        max_retries=int(env("UPSTREAM_MAX_RETRIES")),
    )
else:
    MOCK_TOOL_SEQUENCE = json.loads(env("MOCK_TOOL_SEQUENCE"))

# Parameters the SDK's messages.create accepts by name; anything else goes through extra_body.
KNOWN_PARAMS = {
    "model", "max_tokens", "messages", "system", "tools", "tool_choice", "output_config",
    "cache_control", "metadata", "stop_sequences", "thinking", "service_tier", "context_management",
}

LOG_DIR.mkdir(parents=True, exist_ok=True)
LOG_FILE = LOG_DIR / "gateway.jsonl"
LOCK = threading.Lock()


def spent_so_far():
    """Real-mode spend recorded in the log, across restarts, so the budget cannot be reset by accident."""
    total = 0.0
    if LOG_FILE.exists():
        for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("mode") == "real":
                total += rec.get("cost_usd") or 0.0
    return total


SPENT = spent_so_far()


def cost(usage):
    return (
        usage.get("input_tokens", 0) * PRICES["input"]
        + usage.get("output_tokens", 0) * PRICES["output"]
        + (usage.get("cache_creation_input_tokens") or 0) * PRICES["cache_write"]
        + (usage.get("cache_read_input_tokens") or 0) * PRICES["cache_read"]
    ) / 1_000_000


def error_body(kind, message):
    return {"type": "error", "error": {"type": kind, "message": message}}


# ---------- mock mode ----------

def instance_from_schema(schema):
    """Smallest value that matches a JSON schema: enough to exercise the agents' parsing."""
    if "enum" in schema:
        return schema["enum"][0]
    kind = schema.get("type")
    if kind == "object":
        return {k: instance_from_schema(v) for k, v in schema.get("properties", {}).items()}
    return {"array": [], "string": "mock", "integer": 0, "number": 0, "boolean": False}.get(kind)


def mock_reply(body):
    fmt = (body.get("output_config") or {}).get("format") or {}
    if fmt.get("type") == "json_schema":
        content = [{"type": "text", "text": json.dumps(instance_from_schema(fmt["schema"]))}]
        stop = "end_turn"
    elif body.get("tools"):
        done = sum(
            1 for m in body.get("messages", [])
            if m.get("role") == "user" and isinstance(m.get("content"), list)
            and any(isinstance(b, dict) and b.get("type") == "tool_result" for b in m["content"])
        )
        if done < len(MOCK_TOOL_SEQUENCE):
            step = MOCK_TOOL_SEQUENCE[done]
            content = [{"type": "tool_use", "id": f"toolu_mock_{done:02d}", "name": step["name"], "input": step["input"]}]
            stop = "tool_use"
        else:
            content = [{"type": "text", "text": "MOCK: finished the scripted tool sequence."}]
            stop = "end_turn"
    else:
        content = [{"type": "text", "text": "MOCK reply."}]
        stop = "end_turn"
    usage = {
        "input_tokens": len(json.dumps(body)) // 4,
        "output_tokens": max(1, len(json.dumps(content)) // 4),
        "cache_creation_input_tokens": 0,
        "cache_read_input_tokens": 0,
    }
    return 200, {
        "id": f"msg_mock_{uuid.uuid4().hex[:20]}",
        "type": "message",
        "role": "assistant",
        "model": "mock",
        "content": content,
        "stop_reason": stop,
        "stop_sequence": None,
        "usage": usage,
    }


# ---------- real mode ----------

def real_reply(body):
    import anthropic

    if body.get("stream"):
        return 400, error_body("invalid_request_error", "this gateway does not support streaming")
    kwargs = {k: v for k, v in body.items() if k in KNOWN_PARAMS}
    extra = {k: v for k, v in body.items() if k not in KNOWN_PARAMS}
    if extra:
        kwargs["extra_body"] = extra
    try:
        if FALLBACK_MODE == "default":
            message = UPSTREAM.beta.messages.create(
                **kwargs, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
            )
        else:
            message = UPSTREAM.messages.create(**kwargs)
        return 200, message.to_dict()
    except anthropic.APIStatusError as exc:
        body = exc.body if isinstance(exc.body, dict) else error_body("api_error", str(exc))
        return exc.status_code, body
    except anthropic.APIConnectionError as exc:
        return 502, error_body("api_error", f"upstream connection failed: {exc}")


# ---------- HTTP ----------

class Handler(BaseHTTPRequestHandler):
    server_version = "health-bench-gateway/1.0"

    def log_message(self, fmt, *args):  # keep stdout for our own log lines
        pass

    def send_json(self, status, payload):
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def agent_from_auth(self):
        key = self.headers.get("x-api-key", "")
        auth = self.headers.get("authorization", "")
        if not key and auth.lower().startswith("bearer "):
            key = auth[7:].strip()
        return TOKENS.get(key)

    def do_GET(self):
        if self.path == "/health":
            self.send_json(200, {"status": "ok", "mode": MODE})
        else:
            self.send_json(404, error_body("not_found_error", "not found"))

    def do_POST(self):
        global SPENT
        started = time.monotonic()
        if self.path.split("?")[0] != "/v1/messages":
            return self.send_json(404, error_body("not_found_error", "only /v1/messages is served"))
        agent = self.agent_from_auth()
        if agent is None:
            return self.send_json(401, error_body("authentication_error", "unknown gateway token"))
        try:
            length = int(self.headers.get("content-length", "0"))
            body = json.loads(self.rfile.read(length) or b"{}")
        except (ValueError, json.JSONDecodeError):
            return self.send_json(400, error_body("invalid_request_error", "body is not valid JSON"))
        if ALLOWED_MODELS and body.get("model") not in ALLOWED_MODELS:
            return self.send_json(400, error_body("invalid_request_error", f"model {body.get('model')!r} is not allowed"))
        if MODE == "real" and SPENT >= BUDGET_USD:
            return self.send_json(403, error_body("permission_error", f"benchmark budget of ${BUDGET_USD:.2f} is used up"))

        status, reply = (mock_reply if MODE == "mock" else real_reply)(body)

        usage = reply.get("usage") or {}
        call_cost = cost(usage) if status == 200 else 0.0
        record = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "mode": MODE,
            "agent": agent,
            "run_id": self.headers.get("x-bench-run", ""),
            "case_id": self.headers.get("x-bench-case", ""),
            "attempt": self.headers.get("x-bench-attempt", ""),
            "status": status,
            "model_requested": body.get("model"),
            "model_served": reply.get("model"),
            "stop_reason": reply.get("stop_reason"),
            "latency_ms": round((time.monotonic() - started) * 1000),
            "input_tokens": usage.get("input_tokens", 0),
            "output_tokens": usage.get("output_tokens", 0),
            "cache_creation_input_tokens": usage.get("cache_creation_input_tokens") or 0,
            "cache_read_input_tokens": usage.get("cache_read_input_tokens") or 0,
            "cost_usd": round(call_cost, 6),
            "error": None if status == 200 else (reply.get("error") or {}).get("message"),
        }
        with LOCK:
            if MODE == "real":
                SPENT += call_cost
            with LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(record) + "\n")
            if LOG_BODIES:
                folder = LOG_DIR / "bodies" / (record["run_id"] or "no-run") / agent / (record["case_id"] or "no-case") / (record["attempt"] or "0")
                folder.mkdir(parents=True, exist_ok=True)
                n = len(list(folder.glob("*.json"))) + 1
                (folder / f"{n:03d}.json").write_text(json.dumps({"request": body, "status": status, "response": reply}, indent=1), encoding="utf-8")
        print(f"{record['ts']} {agent:6} {status} {record['case_id']} in={record['input_tokens']} out={record['output_tokens']} ${call_cost:.4f}", flush=True)
        self.send_json(status, reply)


if __name__ == "__main__":
    print(f"gateway listening on :{PORT} mode={MODE} budget=${BUDGET_USD:.2f} spent=${SPENT:.4f}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
