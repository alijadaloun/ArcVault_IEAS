"""Shared helpers: config, prompt/schema loading, policy-engine bridge, OpenRouter call."""
from __future__ import annotations

import copy
import json
import re
import subprocess
import time
from pathlib import Path

import requests
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parent.parent
ENV = {k: v for k, v in dotenv_values(ROOT / ".env").items() if v is not None}

# Keywords some structured-output providers reject in strict mode. The full
# schema is still enforced locally after the call.
_PROVIDER_UNSUPPORTED = {"$schema", "$id", "title", "minimum", "maximum", "minLength", "maxLength", "pattern", "format"}


def load_json(rel: str):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def prompt_block(name: str, rel: str = "prompts/customer_triage.md") -> str:
    text = (ROOT / rel).read_text(encoding="utf-8")
    m = re.search(rf"<!-- BEGIN {name} -->\n(.*?)\n<!-- END {name} -->", text, re.S)
    if not m:
        raise ValueError(f"block {name} not found in {rel}")
    return m.group(1)


def provider_schema(schema: dict) -> dict:
    def strip(node):
        if isinstance(node, dict):
            return {k: strip(v) for k, v in node.items() if k not in _PROVIDER_UNSUPPORTED}
        if isinstance(node, list):
            return [strip(v) for v in node]
        return node
    return strip(copy.deepcopy(schema))


def seed_policy() -> dict:
    """Policy v1.0 exactly as seeded (kept in sync with database/seed.sql by tests)."""
    return {
        "policy_version": "1.0",
        "category_queue_map": {"Bug Report": "ENGINEERING", "Feature Request": "PRODUCT", "Billing Issue": "BILLING",
                               "Technical Question": "TECHNICAL_SUPPORT", "Incident/Outage": "ENGINEERING_SRE"},
        "escalation_queue": "HUMAN_REVIEW",
        "confidence_threshold": 0.70,
        "billing_discrepancy_threshold_cents": 50000,
        "max_llm_attempts": 2,
    }


def policy_engine(payload: dict) -> dict:
    p = subprocess.run(["node", str(ROOT / "tests" / "policy_cli.js")], input=json.dumps(payload),
                       capture_output=True, text=True, encoding="utf-8", timeout=30)
    if p.returncode != 0:
        raise RuntimeError(p.stderr.strip()[:500])
    return json.loads(p.stdout)


def assert_free_model(model: str) -> None:
    if ENV.get("ALLOW_PAID_MODELS", "false").lower() != "true" and not model.endswith(":free"):
        raise SystemExit(f"Refusing non-free model '{model}' (ALLOW_PAID_MODELS=false)")


def triage_call(model: str, source: str, message: str, retry_errors: list[str] | None = None,
                previous: str | None = None, timeout: int = 90) -> dict:
    """One OpenRouter chat completion with the triage prompt. Never logs the API key."""
    assert_free_model(model)
    schema = load_json("schemas/support_triage_llm_output.schema.json")
    messages = [
        {"role": "system", "content": prompt_block("SYSTEM PROMPT")},
        {"role": "user", "content": prompt_block("USER TEMPLATE").replace("{{source}}", source).replace("{{message}}", message)},
    ]
    if retry_errors:
        messages += [{"role": "assistant", "content": previous or ""},
                     {"role": "user", "content": prompt_block("RETRY TEMPLATE").replace("{{errors}}", "; ".join(retry_errors))}]
    body = {
        "model": model, "messages": messages, "temperature": 0, "max_tokens": 3000,
        "reasoning": {"effort": "low", "exclude": True},
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "support_triage", "strict": True, "schema": provider_schema(schema)}},
        "provider": {"require_parameters": True, "allow_fallbacks": True},
        "usage": {"include": True},
    }
    t0 = time.perf_counter()
    r = requests.post(f"{ENV.get('OPENROUTER_BASE_URL', 'https://openrouter.ai/api/v1')}/chat/completions",
                      headers={"Authorization": f"Bearer {ENV['OPENROUTER_API_KEY']}", "Content-Type": "application/json",
                               "X-Title": "ArcVault AI evaluation"},
                      json=body, timeout=timeout)
    latency_ms = int((time.perf_counter() - t0) * 1000)
    out = {"http_status": r.status_code, "latency_ms": latency_ms, "content": None, "model_returned": None,
           "generation_id": None, "usage": None, "error": None}
    try:
        data = r.json()
    except ValueError:
        out["error"] = f"non-JSON response (HTTP {r.status_code})"
        return out
    if r.status_code != 200 or "choices" not in data:
        err = data.get("error", {}) if isinstance(data, dict) else {}
        out["error"] = f"HTTP {r.status_code}: {str(err.get('message', data))[:200]}"
        return out
    out.update(content=data["choices"][0]["message"].get("content"), model_returned=data.get("model"),
               generation_id=data.get("id"), usage=data.get("usage"))
    return out
