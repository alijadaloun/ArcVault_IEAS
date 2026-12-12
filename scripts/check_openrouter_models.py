"""ArcVault AI — list candidate FREE OpenRouter models for structured triage.

Calls only the public catalog endpoint GET {base}/models. It sends NO API key
and makes NO completion calls, so it cannot incur cost.

Filters:
  * prompt AND completion price == 0 (free)
  * supported_parameters include `response_format` or `structured_outputs`
  * context_length >= --min-context (default 32768)

Writes a timestamped snapshot to outputs/openrouter_free_models.json so the
model selection in docs/decision_log.md is traceable to the catalog seen.

Usage:
    python scripts/check_openrouter_models.py [--min-context 32768] [--embeddings]
"""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_BASE = "https://openrouter.ai/api/v1"


def fetch(url: str) -> dict:
    req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "arcvault-model-check/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def is_zero(value) -> bool:
    try:
        return Decimal(str(value)) == 0
    except (InvalidOperation, TypeError):
        return False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default=DEFAULT_BASE)
    ap.add_argument("--min-context", type=int, default=32768)
    ap.add_argument("--embeddings", action="store_true", help="also list embedding models (GET /embeddings/models)")
    args = ap.parse_args()

    catalog = fetch(f"{args.base_url}/models").get("data", [])
    candidates = []
    for m in catalog:
        pricing = m.get("pricing") or {}
        params = set(m.get("supported_parameters") or [])
        if not (is_zero(pricing.get("prompt")) and is_zero(pricing.get("completion"))):
            continue
        if not params & {"response_format", "structured_outputs"}:
            continue
        if (m.get("context_length") or 0) < args.min_context:
            continue
        candidates.append({
            "id": m.get("id"),
            "name": m.get("name"),
            "context_length": m.get("context_length"),
            "structured_outputs": "structured_outputs" in params,
            "response_format": "response_format" in params,
            "max_completion_tokens": (m.get("top_provider") or {}).get("max_completion_tokens"),
        })
    candidates.sort(key=lambda c: (not c["structured_outputs"], c["id"]))

    snapshot = {
        "retrieved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": f"{args.base_url}/models",
        "catalog_size": len(catalog),
        "filters": {"free": True, "json_capable": True, "min_context": args.min_context},
        "candidates": candidates,
    }

    if args.embeddings:
        try:
            emb = fetch(f"{args.base_url}/embeddings/models").get("data", [])
            snapshot["embedding_models"] = [
                {"id": e.get("id"), "free": is_zero((e.get("pricing") or {}).get("prompt")),
                 "pricing_prompt": (e.get("pricing") or {}).get("prompt")}
                for e in emb
            ]
        except Exception as exc:
            snapshot["embedding_models_error"] = type(exc).__name__

    out = ROOT / "outputs" / "openrouter_free_models.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")

    print(f"Catalog: {len(catalog)} models; free + JSON-capable + ctx>={args.min_context}: {len(candidates)}")
    for c in candidates:
        flag = "structured_outputs" if c["structured_outputs"] else "response_format only"
        print(f"  {c['id']:<60} ctx={c['context_length']:<8} {flag}")
    if args.embeddings and "embedding_models" in snapshot:
        free_emb = [e["id"] for e in snapshot["embedding_models"] if e["free"]]
        print(f"Embedding models: {len(snapshot['embedding_models'])}; free: {free_emb or 'none'}")
    print(f"Snapshot written to {out.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
