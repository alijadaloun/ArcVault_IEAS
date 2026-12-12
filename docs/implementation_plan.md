# ArcVault AI — Implementation Plan

Status legend: ✅ done · 🔄 in progress · ⏳ pending approval · 💤 deferred (roadmap only unless approved)

## Scope

The assessment requires one working pipeline (ingest → classify → enrich → route → structured output → human escalation) for five sample messages, plus prompt documentation and a 1–2 page architecture write-up. It explicitly warns against overbuilding (3–5 hours; "a clean 4-step workflow beats a complex 10-step workflow").

**Provisional scope (D-001):** deliver the core to a high standard first; add at most one extension; document the rest as Phase 2.

## Phases

| # | Phase | Output | Status |
|---|---|---|---|
| 0 | Environment discovery | Findings, plan | ✅ |
| 1a | Foundation files (Batch 1) | Compose, env template, fixtures, schemas, SQL, check scripts, docs | ✅ |
| 1b | Services | Docker Desktop up, pinned n8n tag verified + pulled, MySQL80 started, DB bootstrapped, venv + deps, OpenRouter catalog check, n8n→MySQL connectivity verified | ✅ |
| 2 | WF-01 Customer Triage + WF-06 Human Review | Importable workflow JSON; all 5 originals processed live | ✅ |
| 3 | Evaluation & reliability | Policy unit tests (mocked LLM outputs, exact boundaries), live E2E tests, idempotency/duplicate tests, `outputs/original_sample_results.json`, `outputs/evaluation_results.json` | ✅ |
| 4 | Deliverables | README, prompt documentation, architecture write-up, decision log, demo script, screenshots | ✅ (screenshots: user) |
| 5 | One optional extension (recommended: RAG enrichment for support tickets) | WF-02/WF-03, Qdrant | 💤 |
| — | WF-00 master router, WF-04 FinOps, WF-05 financial intelligence | Designs in `docs/phase_2_roadmap.md` | 💤 |

## Phase 1b steps (each needs approval)

1. User starts Docker Desktop and `MySQL80` (elevated shell: `net start MySQL80`).
2. Verify the current stable n8n release; set `N8N_VERSION` in `.env`; `docker compose pull`; `docker compose up -d`.
3. User runs `database/bootstrap_admin.sql`, `schema.sql`, `seed.sql` as MySQL admin (password supplied via `SET @app_pwd`).
4. Create `.venv` (Python 3.14), install `requirements.txt`, pin exact versions.
5. `python scripts/check_openrouter_models.py` (public catalog, no key, no cost).
6. User adds `OPENROUTER_API_KEY` to `.env` locally; shortlist 2–3 free models; approve the comparison run.
7. Verify MySQL reachability from the n8n container via `host.docker.internal`; add a narrowly scoped MySQL user host entry if required.
8. `python scripts/check_environment.py` → all OK.

## WF-01 data flow (target)

```
Webhook (Header Auth) ─► Normalize & validate ─► Persist inbound_requests (idempotent)
   ─► OpenRouter /chat/completions (json_schema, temp 0, ≤2 attempts) ─► log llm_calls
   ─► Validate against support_triage_llm_output.schema.json
   ─► Policy engine v1.0 (queue map, ESC-001..006, integer-cent discrepancy)
   ─► Persist support_tickets
   ─► escalated ? review_queue (HUMAN_REVIEW) : queue_dispatches (standard queue)
   ─► Respond with the full record
```
