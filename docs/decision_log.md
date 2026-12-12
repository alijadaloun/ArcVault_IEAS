# ArcVault AI — Decision & Issue Log

Real decisions and real issues only. Dates are absolute (UTC).

## Decisions

### D-001 — Core-first scope (provisional, 2026-12-12)
The assessment document asks for one triage pipeline and warns explicitly against overbuilding. The project brief additionally proposes a master router, RAG, FinOps and financial-intelligence workflows. **Decision:** build the mandatory WF-01 triage + WF-06 human review to a high standard, then at most one extension; document the rest as Phase 2 designs. *Provisional:* the user approved Batch 1 without answering the scope question, so this recommended default was applied and remains open for confirmation.

### D-002 — Workspace root is the project root (provisional, 2026-12-12)
Files live directly in `ArcVault_IEAS/` rather than a nested `arcvault-ai/` folder, avoiding a redundant directory level. Same provisional status as D-001.

### D-003 — Direct OpenRouter HTTP Request instead of n8n Basic LLM Chain (2026-12-12)
A raw HTTP Request node exposes the full response: `usage` tokens, cost, the model actually served and the generation id, and gives exact control of `response_format: json_schema`. Those fields feed `processing_metadata` and `llm_calls`. Tradeoff: slightly more JSON handling in a Code node than the LangChain nodes need. To be re-checked against the installed n8n version.

### D-004 — Policy thresholds in a versioned DB row, not env vars (2026-12-12)
n8n blocks Code-node access to process env by default (`N8N_BLOCK_ENV_ACCESS_IN_NODE=true`) and we keep it that way. The routing/escalation policy is loaded from `routing_policies` (immutable versions, `INSERT IGNORE`), and every ticket records the `policy_version` that routed it. The `.env` threshold values are documentation/test defaults only.

### D-005 — PyMySQL instead of mysql-connector-python; pin versions after install (2026-12-12)
The default interpreter is Python 3.14.7 (with 3.15 also present). PyMySQL is pure Python, so it has no compiled-wheel risk on new interpreters. Exact versions are pinned in `requirements.txt` only after installation is approved and verified.

### D-006 — n8n image tag left unset until verified (2026-12-12)
No network calls were made in Batch 1, so the current stable n8n release was not looked up. `docker-compose.yml` uses `${N8N_VERSION:?…}` and refuses to start until a verified tag is set, so `latest` can never slip in by accident. Qdrant is not in the compose file until its phase is approved.

### D-007 — Escalation boundaries and money in integer cents (2026-12-12)
ESC-001 fires for `confidence < 0.70` (strict); ESC-003 fires for `|billed − contract| > 50000` cents (strict). Amounts extracted by the LLM are converted to cents with `Math.round(x * 100)` before comparison, so 0.1-style float artifacts cannot flip a boundary. The LLM never computes the discrepancy.

### D-008 — Least-privilege DB user without DDL or DELETE (2026-12-12)
`arcvault_app` gets `SELECT, INSERT, UPDATE` on `arcvault_ai.*` only. Schema changes run under the admin account by the user. The app password is generated locally into `.env` and passed to the bootstrap script through a session variable, so it never appears in a committed file.

### D-009 — UTC `updated_at` set explicitly (2026-12-12)
The first schema draft used `ON UPDATE CURRENT_TIMESTAMP(3)`. That value follows the session time zone, while every other default uses `UTC_TIMESTAMP(3)`. Replaced it with an explicit `updated_at = UTC_TIMESTAMP(3)` in every UPDATE statement.

### D-010 — Triage model: `meta/muse-ember-1.1:free` (2026-12-12)
Evidence: `outputs/model_comparison.json` (two runs, identical prompt v1.0, schema and policy engine as WF-01). Run 2, same 16 cases (5 original + 11 additional): **16/16 valid JSON, 0 retries, 5/5 category, 5/5 priority, 5/5 routing on the originals, 16/16 of all scripted checks**, $0 cost (free tier). It handles the ambiguity, security, prompt-injection and mixed-intent cases with confidence < 0.70 and the right flags. No fallback model is configured: neither alternative produced a valid evaluation (I-002, I-004), and an unevaluated fallback would be worse than the explicit ESC-005 failure path. Caveat: one run per case; free models may change behind the same ID.

### D-011 — Token budget for reasoning models (2026-12-12)
`max_tokens` raised from 900 to 3000 with `reasoning: {effort: "low", exclude: true}`. See I-003.

### D-012 — WF-01 simplified to the assessment scope (2026-12-12)
27 functional nodes + 4 sticky notes became 15 + 1. Changes:
- merged Normalize + Build Request, and Parse + Policy Engine
- removed the policy DB read (the policy is now constants, kept in sync with seed.sql by tests)
- replaced the custom retry loop with the HTTP node's built-in retry (the loop never triggered: 0 retries in evaluation)
- removed `llm_calls` logging (usage stays in each record), the inbound status update and 3 row-prep nodes (explicit MySQL column mapping instead)
- replaced the WF-06 call with a direct `review_queue` insert
Tradeoff: no re-ask on invalid JSON; it goes straight to human review. Verified after the change: 5/5 originals pass every check, 36/36 unit tests pass, duplicate/400/403/queue-exclusivity unchanged.

### D-013 — RAG with a free embedding model (2026-12-12)
`nvidia/nemotron-3.5-embed-1b:free` verified before building WF-04: HTTP 200, 1,314 ms, 2048-dim vectors, cost 0. Qdrant collection `arcvault_kb` (cosine). Access filter (company or ALL; CUSTOMER = PUBLIC only) is applied in code before retrieval; answers are accepted only if every citation was retrieved, otherwise `INSUFFICIENT_EVIDENCE`. Indexing is a separate manual workflow (WF-04a) because the CLI runner starts from the sub-workflow trigger.

### D-014 — Evaluation reporting corrected (2026-12-12)
`evaluation_results.json` previously (a) counted fixtures without WF-01 labels (EXT-009/010/011, router-only) as failed, and (b) summed the whole `llm_calls` table, so its $78.45 / 5.43M tokens were the seeded SIMULATED FinOps rows. The script now reports `scored`, `not_scored` and `failures`, and usage of the run only (from each record's `processing_metadata`, ACTUAL, $0). Rescored from saved evidence with `run_samples.py --rescore`: no new LLM calls, no record changed. EXT-006's real HTTP 500 is kept as a failure.

## Issues encountered

### I-001 — Assessment `.docx` text extraction failed with UnicodeEncodeError (2026-12-12)
The first stdlib extraction script crashed on an emoji (U+1F4CB) because Windows console stdout used cp1252. Setting `PYTHONIOENCODING=utf-8` had no effect because the script ran with `python -I`, which ignores `PYTHON*` environment variables. **Fix:** `sys.stdout.reconfigure(encoding="utf-8")` inside the script. The extracted sample messages contain straight apostrophes and one em dash (U+2014, request 005), both preserved in `data/original_sample_requests.json`.

### I-002 — `google/gemma-4-31b-it:free`: HTTP 404 on every call (2026-12-12)
"No endpoints found that can handle the requested parameters": no free provider for this model supports strict `json_schema` while `provider.require_parameters=true`. Not fixed by relaxing the requirement (that would silently drop schema enforcement). Model excluded. Side finding: the evaluation script retried 404s; 400/404 are now treated as permanent (matching WF-01).

### I-003 — Empty `content` from reasoning models (2026-12-12)
Run 1: `muse-ember` returned empty content for 15/16 cases. A diagnostic call showed 122 hidden reasoning tokens to answer a trivial prompt, so on the full triage task the 900-token budget was used up before any answer was emitted. Fix: D-011. Run 2: 16/16 valid. (The failure path behaved correctly in run 1: every case went to HUMAN_REVIEW with ESC-005 and null classification — nothing fabricated.)

### I-004 — Free-tier daily cap (`free-models-per-day`) (2026-12-12)
`nvidia/nemotron-3.5-super-vl:free` returned HTTP 429 `free-models-per-day` on every call in run 2 (and empty/no choices in run 1), so it could not be evaluated. The account is on the free tier (`GET /key`: `is_free_tier: true`, usage $0). Consequence: live calls are budgeted; WF-01 treats 429 as transient (one backoff retry, then ESC-005 human review).

### I-005 — EXT-006 HTTP 500 during the live evaluation (2026-12-12)
A transient MySQL `ETIMEDOUT` aborted the workflow. Resubmitting recovered the same request. **Fix:** MySQL nodes retry 3 times. The original failure stays in the evidence.

### I-006 — Reviewer decision returned 409 although it was stored (2026-12-12)
The MySQL UPDATE output has no `affectedRows`. **Fix:** check PENDING status and company in the reviewer authentication query before updating.

### I-007 — n8n build and publish issues (2026-12-12)
`{{` inside expression strings and the reserved word `caller` broke expressions (moved into Code nodes / renamed); a caller cannot be published before its callee (callee-first publish order); WF-01 returned dispatch output to sub-workflow callers (added Return Record).
