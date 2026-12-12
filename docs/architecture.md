# ArcVault AI — Architecture Write-Up

All data in this project is synthetic. Section 7 separates what is built from what is proposed.

## 1. System design and data flow

```
Webhook (X-ArcVault-Token)  or  When Called by WF-00
 → Validate Request ──invalid──► Respond Invalid (400)
 → Find Existing Ticket → Ticket Status?
     ├─ Done ──────────────► Respond Duplicate (stored record, no LLM call)
     ├─ Saved, not routed ─► Load Saved Ticket ──┐ (resume without a new LLM call)
     └─ New
 → Save Request (raw message, before the LLM call)
 → Classify with LLM ──► Shared — LLM Call (OpenRouter, strict json_schema, temp 0, retry ×2, one llm_calls row per call)
 → Apply Rules & Build Record (validate output → queue map → ESC-001…006 → record)
 → Save Ticket → Load Saved Ticket
 → Needs Human Review? ──yes──► Send to Human Review (WF-06) ─┐
                        └─no──► Dispatch to Team Queue ───────┴─► Send Response (full JSON record) → Return Record (to WF-00)
```
18 nodes. Rules live in one tested file (`workflows/src/policy_engine.js`) embedded in the Apply Rules node.

**Trigger:** a webhook, so each message starts processing the moment it arrives. Any channel (an email parser, a form backend or a portal) only needs to make an HTTP POST. WF-01 can also be called by the WF-00 master router. Escalations go to **WF-06 Shared Human Review**, the single review intake used by WF-00…WF-03 (one PENDING item per source; reviewers decide through an authenticated webhook).

**Shared LLM Call:** every LLM request in the system goes through one sub-workflow that calls OpenRouter, interprets the response and logs exactly one `llm_calls` row (tokens, cost, latency, status, cost type ACTUAL/SIMULATED/UNKNOWN). FinOps reads only `llm_calls`, so usage is never double-counted with ticket metadata.

**State:** business state lives in MySQL (`arcvault_ai`, 13 tables: requests, tickets, dispatches, reviews, `llm_calls`, policies, companies, API token hashes, AI budgets, financial transactions, financial budgets, invoices, reports), which is the system of record. n8n's own SQLite database holds only workflow definitions and execution history. Each ticket's `processing_metadata` also stores model, tokens, cost and latency for that ticket.

## 2. Routing logic

The LLM picks **one of five categories**. Policy v1.0 (constants in the engine, mirrored in `routing_policies` and kept in sync by tests) maps each category to a queue in deterministic code:

| Category | Queue | Why |
|---|---|---|
| Bug Report | ENGINEERING | Defect in existing behavior, owned by the product engineers |
| Feature Request | PRODUCT | Needs prioritization, not a fix |
| Billing Issue | BILLING | Money and contracts need finance authority |
| Technical Question | TECHNICAL_SUPPORT | How-to and configuration questions, answered without engineering |
| Incident/Outage | ENGINEERING_SRE | Availability, owned by on-call |

The LLM never names a queue, so a prompt injection cannot redirect a ticket. Every record stores `policy_version`, so a routing decision can always be explained later. `recommended_queue` (the owning team) is kept even when a ticket escalates, so the reviewer knows where to hand it.

## 3. Escalation logic

Any rule that fires sets `destination_queue = HUMAN_REVIEW`, and the ticket is **not** also sent to the team queue. This is verified live: 0 tickets were in both.

| Rule | Condition | Rationale |
|---|---|---|
| ESC-001 | confidence < 0.70 (strict) | The assessment's low-confidence fallback |
| ESC-002 | category Incident/Outage, or a reported disruption, or "outage" keyword backstop | Outages need a human immediately. The record says *customer-reported, unconfirmed* |
| ESC-003 | \|billed − contract\| > $500, computed in integer cents | Large financial disputes need approval. $500 itself does not escalate, $500.01 does |
| ESC-004 | security concern flag, or security / prompt-injection keyword backstop | Possible exposure or a manipulation attempt |
| ESC-005 | output still invalid after 2 attempts, or a permanent provider error | Fail safe: classification fields stay null and are never made up |
| ESC-006 | the model reports ambiguity, or more than one actionable intent | One ticket can't go to two teams |

Keyword backstops run on the raw message independently of the model. Missing a real outage costs far more than one extra review.

## 4. Reliability (built)
- **Idempotency:** a hash of company + source + `source_event_id` (or of the message text) is a UNIQUE key. A resubmission returns the existing record (verified). Dispatch rows have a UNIQUE `dispatch_key`, so 0 duplicates (verified with 5 concurrent submissions: 1 ticket, 1 dispatch). A ticket saved but not yet routed is resumed without a new LLM call.
- **Persistence order:** the raw request is saved before the model call, and the ticket before dispatch.
- **Bounded retries:** the Shared LLM Call retries the provider (2 tries, 4 s apart) and MySQL nodes retry 3 times on transient errors. Output that is invalid or missing after that goes to human review (ESC-005) and is never re-guessed.
- **Validation:** strict input checks (allowed fields only, 5,000-character limit) and a strict output contract enforced in code. `company_id` comes from the credential, never from the request body.

## 5. Cost and latency (measured)
Model: `meta/muse-ember-1.1:free`, chosen over two other free models by live comparison (`outputs/model_comparison.json`). Per request: about 1.9k input and 0.5k output tokens, about 3–7 s end to end, **$0** (free tier). Full results: `outputs/evaluation_results.json`.

## 6. At production scale
- **Reliability:** use a queue between ingestion and classification (a fast 202 reply, workers processing behind it). Use n8n queue mode with Postgres/Redis instead of SQLite. Add a dead-letter queue and alerting on ESC-005 rates.
- **Model:** run on a paid, pinned model with an SLA, and keep a second *evaluated* model as fallback. Free models have daily caps (we hit one) and can change behind the same ID.
- **Confidence:** it is self-reported, so calibrate it on reviewer-corrected labels before trusting the 0.70 threshold.
- **Cost and latency:** cache the static system prompt. Reasoning models need a higher output budget; we observed this (decision log I-003).
- **Security:** per-channel credentials and real tenant isolation (row-level security or separate schemas). `company_id` alone is not isolation. Redact PII before logging, and add TLS.

## 7. Built versus Phase 2

**Built and verified (assessment):** WF-01, WF-06, the shared LLM call, policy v1.0, 55 offline tests, live evaluation: 5/5 originals pass every check; additional set 7 of 8 scored cases pass every check, the 8th a transient HTTP 500 (EXT-006, MySQL timeout, retries added afterwards), 3 router-only cases not scored by WF-01 (`outputs/evaluation_results.json`). Live inference cost $0.

**Built and verified (optional extensions):** WF-00 master router (role authorization, 401/403/400, low-confidence review), WF-02 AI FinOps and WF-03 financial intelligence (deterministic, synthetic data), WF-04 RAG + WF-04a indexing (Qdrant, free 2048-dim embeddings, company + access-level filter, citation check; 4/4 live checks in `outputs/knowledge_results.json`), WF-05 schedules (disabled, manual run verified), WF-06 reviewer decisions, and a localhost demo dashboard.

**Next steps:**
1. Incident correlation across tickets.
2. A feedback loop that turns reviewer corrections into an eval set and confidence calibration.
3. Production identity management instead of demo tokens; enable WF-05 schedules after approval.
