# Implementation Progress — Enterprise Extensions

The assessment core (WF-01 simplified, outputs/, docs) is **complete and verified**. This file tracks the optional extensions. Scope and constraints: free models only, synthetic data, no deletes, no commits.

## Stages
| # | Stage | Status |
|---|---|---|
| 1 | Migration 002, shared LLM Call, WF-06 extension, WF-01 reconnect + recovery/concurrency/malformed tests | ✅ |
| 2 | WF-02 AI FinOps | ✅ |
| 3 | WF-03 Financial Intelligence | ✅ |
| 4 | WF-04 Enterprise Knowledge RAG (Qdrant + free embeddings) | ⛔ blocked until OpenRouter daily free cap resets (00:00 UTC); placeholder deployed |
| 5 | WF-00 Master Router | ✅ |
| 6 | WF-05 Scheduled Automation (schedules disabled) | ✅ built early (FinOps + Finance, manual run verified); schedules disabled |
| 7 | Docs, README, demo script | ⏳ |

## Changed files
- `database/migrations/002_enterprise.sql` (new): optional review FK + review columns, `llm_calls.cost_type`, tables company_api_tokens, ai_budgets, fin_transactions, fin_budgets, invoices, reports; synthetic seed (2nd company NORTHWIND, SIMULATED costs).
- `scripts/initialize_database.py`: `--migrate` option (admin password prompt; appends missing tokens to `.env`). **Applied by user 2026-12-12.**
- `scripts/build_workflows.py`: Shared LLM Call (`workflows/00_shared_llm_call.json`), WF-01 (17 nodes: WF-00 trigger, LLM via shared call, Load Saved Ticket for recovery/concurrency, escalation via WF-06), WF-06 (intake + authenticated reviewer decision webhook); MySQL nodes retry ×3. Build flag `ALLOW_TEST_MOCKS=true` (env) enables `test_llm_response` for tests only.
- `scripts/deploy_workflows.py` (new): import + publish all workflows, restart, wait healthy.
- `scripts/e2e_stage1.py` (new): mocked stage-1 checks -> `outputs/stage1_results.json`.

## Test results
**Stage 1 (2026-12-12):**
- Mocked: valid output routed; malformed output -> CLASSIFICATION_FAILED + ESC-005 -> WF-06.
- 5 concurrent identical requests -> 1 ticket, 1 dispatch.
- Saved-but-unrouted ticket -> routed from storage, 0 new LLM calls; next resubmit = duplicate.
- Reviewer decision 200 + stored; repeat 409; wrong token 401; non-reviewer 401; bad body 400.
- Live, mocks off: originals 5/5 all checks. Additional: 10/11 first pass; EXT-006 hit a transient MySQL `ETIMEDOUT` after the LLM call (request saved, no ticket). Fix: MySQL nodes retry ×3; resubmitting EXT-006 recovered it (Technical Question/Low/TECHNICAL_SUPPORT, same request_id).

**Stage 2 — WF-02 FinOps:** 4/4 unit tests (`tests/test_finops.py`). Live via WF-05 manual run: ARCVAULT 2026-12 spend $58.50 SIMULATED / $0 ACTUAL vs $50 budget = 117% OVER_BUDGET -> WF-06 (HIGH, IT_FINOPS); NORTHWIND 18.75% OK (own data only). Re-run: still 1 report per company/period, 1 alert.
**Stage 3 — WF-03 Finance:** 4/4 unit tests (`tests/test_finance.py`). Live: ARCVAULT revenue 488,000 / expenses 414,400 / profit 73,600 / margin 15.08% / profit -35.44% vs Nov; Cloud +70% spike and +47.33% over budget (HIGH) -> WF-06 CORPORATE_FINANCE; overdue $18,500. NORTHWIND margin 31.29%, MEDIUM overdue only -> no escalation.
New files: `workflows/src/finops.js`, `workflows/src/finance.js`, `tests/js_cli.js`, `prompts/report_explainer.md`, `scripts/build_enterprise.py`; workflows 02, 03, 05. Run WF-05 manually: `docker exec -e N8N_RUNNERS_BROKER_PORT=5681 arcvault-n8n n8n execute --id=ArcVaultWF05Schd`.

**Stage 5 — WF-00 Router:** 11/11 unit tests (`tests/test_router.py`). Live (`scripts/e2e_router.py` -> `outputs/router_results.json`, router output mocked, nested calls real): bad token 401; empty 400; FINANCE token -> WF-03 ARCVAULT profit 73,600 + LLM explanation; NORTHWIND token -> NORTHWIND figures only (isolation); EMPLOYEE -> WF-02 117% OVER_BUDGET; CUSTOMER->FinOps 403 and EMPLOYEE->Finance 403 (audited in WF-06, team SECURITY); low confidence / malformed router output -> WF-06; SUPPORT -> WF-01 live classification Bug Report -> ENGINEERING.
Bugs found and fixed: `{{` inside n8n expressions (explanation body moved to Code); reserved word `caller` in expressions; WF-01 returned the dispatch output to sub-workflow callers (added Return Record, now 18 nodes); deploy published callers before callees (now ordered).
**Stage 4 — blocked:** `POST /embeddings` with `nvidia/nemotron-3.5-embed-1b:free` and `-8b:free` -> HTTP 429 `free-models-per-day` (2026-12-12 ~08:45 UTC). Dimensions not yet verified, so RAG not implemented (per instruction). Qdrant v1.20.3 image pulled and added to compose (not started). `knowledge_base/` folder created (empty) and mounted read-only into n8n at `/data/knowledge_base`. WF-04 is an honest placeholder returning `status: UNAVAILABLE`.
Unit tests total: 55 passing (`pytest tests`).

## Continue from here (next session)
1. Verify embeddings (1 free call): `POST /embeddings` with `nvidia/nemotron-3.5-embed-1b:free` -> record vector length, endpoint shape, latency in the decision log. If unavailable, ask the user before choosing a local alternative.
2. Write 5 synthetic docs in `knowledge_base/` (support policy, product docs, billing policy, authentication/SSO, escalation procedure) with front-matter: document_id, title, version, company_id (ARCVAULT or ALL), access_level (PUBLIC/INTERNAL).
3. Start Qdrant: `docker compose up -d qdrant` (and recreate n8n for the new mount: `docker compose up -d n8n`).
4. Replace `build_wf04_placeholder()` in `scripts/build_enterprise.py` with WF-04: Index branch (Manual Trigger -> read files -> chunk ~500 tokens/75 overlap with deterministic ids -> embeddings HTTP -> Qdrant upsert) and Ask branch (sub-workflow trigger: company_id, role, question -> embed -> Qdrant search filtered by company_id in [company, ALL] and access_level allowed for role -> score threshold -> grounded answer via Shared LLM Call with citations -> validate cited ids exist in retrieved set; else `INSUFFICIENT_EVIDENCE`).
5. Build/deploy: `.venv\Scripts\python scripts\build_workflows.py` then `scripts\deploy_workflows.py`. Test via WF-00 (`scripts/e2e_router.py`, knowledge case) with a CUSTOMER (public only) and EMPLOYEE token, plus one unanswerable question.
6. Stage 7 docs: README (separate "Assessment deliverables" vs "Enterprise extensions"), docs/architecture.md, docs/demo_script.md, model rationale (`outputs/model_comparison.json`, `outputs/evaluation_results.json`), decision log entries D-013+ for the bugs above.
Tests with mocks need a mock build: `$env:ALLOW_TEST_MOCKS='true'; python scripts/build_workflows.py; python scripts/deploy_workflows.py` — always rebuild WITHOUT the flag afterwards.
