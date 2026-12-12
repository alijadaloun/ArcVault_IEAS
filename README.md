# ArcVault AI: Intelligent Support Intake and Triage

An n8n workflow that takes unstructured customer requests and, for each one:
- classifies it with an LLM (category, priority, confidence) and extracts entities
- routes it with **deterministic** policy code
- writes structured JSON records to MySQL
- sends risky cases to a separate human-review queue

It was built for the Valsoft AI Engineer assessment. ArcVault and all its data are synthetic.

- Architecture: [docs/architecture.md](docs/architecture.md)
- Prompts: [docs/prompt_documentation.md](docs/prompt_documentation.md)
- Decisions and real issues: [docs/decision_log.md](docs/decision_log.md)
- Demo: [docs/demo_script.md](docs/demo_script.md)

## Results (actual, live run of simplified WF-01, 2026-12-12)

| Request | Category | Priority | Conf. | Destination | Escalation |
|---|---|---|---|---|---|
| 001 403 login | Bug Report | Medium | 0.95 | ENGINEERING | none |
| 002 bulk export | Feature Request | Low | 0.95 | PRODUCT | none |
| 003 invoice $1,240 vs $980 | Billing Issue | Medium | 0.95 | BILLING (discrepancy $260) | none |
| 004 Okta SSO | Technical Question | Low | 0.95 | TECHNICAL_SUPPORT | none |
| 005 dashboard down | Incident/Outage | High | 0.95 | **HUMAN_REVIEW** (owner ENGINEERING_SRE) | ESC-002 |

- **The five originals:** 5/5 on category, priority, routing, escalation and entities, with schema-valid records.
- **The 11 additional cases** (boundaries, ambiguity, security, prompt injection, mixed intents, out-of-scope): all behaved as expected.
- **Reliability checks:** a duplicate resubmission was deduplicated, invalid input got 400, a missing token got 403, and 0 requests were in both queues.
- **Usage:** about 7–10 s per request, $0.

Records: [outputs/original_sample_results.json](outputs/original_sample_results.json). Metrics: [outputs/evaluation_results.json](outputs/evaluation_results.json).

## Stack
n8n 3.5.6 (Docker, SQLite internal DB), an existing local MySQL 8.0 server for application data, OpenRouter (`meta/muse-ember-1.1:free`), and Python for setup and tests.

## Setup (Windows PowerShell)
1. `copy .env.example .env`, then fill it in. Generate `N8N_ENCRYPTION_KEY`, `WEBHOOK_AUTH_TOKEN` and `MYSQL_PASSWORD` locally, and add `OPENROUTER_API_KEY`.
2. `py -3.14 -m venv .venv; .venv\Scripts\pip install -r requirements.txt`
3. Make sure MySQL is running, then run `.venv\Scripts\python scripts\initialize_database.py`. It prompts for your admin password, creates the least-privilege user `arcvault_app`, and applies the schema and seed.
4. `docker compose up -d` starts n8n at http://localhost:5678 (bound to localhost only).
5. `.venv\Scripts\python scripts\build_workflows.py` regenerates `workflows/*.json` from the prompt and policy source.
6. Import the workflows and credentials. Either use `n8n import:workflow`, then `n8n publish:workflow --id=ArcVaultWF06Revw` and `--id=ArcVaultWF01Tria`, or import them in the UI. If you use the UI, create these credentials yourself (exported workflows contain no secrets):
   - **ArcVault MySQL (app)**: MySQL, host `host.docker.internal`
   - **ArcVault Webhook Token**: Header Auth, header `X-ArcVault-Token`
   - **OpenRouter API**: Header Auth, header `Authorization`, value `Bearer <key>`

## Usage
```powershell
$h = @{ "X-ArcVault-Token" = "<WEBHOOK_AUTH_TOKEN>" }
Invoke-RestMethod -Method Post -Uri http://localhost:5678/webhook/arcvault/triage -Headers $h `
  -ContentType 'application/json' -Body '{"source":"Email","message":"I keep getting a 403 error","source_event_id":"demo-1"}'
```

## Demo dashboard (optional, for presentation)
A small vanilla HTML/CSS/JS frontend (`frontend/`) served by a localhost-only proxy (`scripts/serve_dashboard.py`, standard library plus the existing PyMySQL).
It shows an architecture overview, the **assessment samples** (WF-01, expected vs actual with PASS/FAIL), an **enterprise playground** (WF-00 with a demo identity selector), and the **human review** queue (WF-06).
All decisions come from the n8n workflows. The proxy reads tokens from `.env` server-side, allowlists its endpoints and profiles, validates Host/Origin, and runs only one read-only, parameterized query (pending reviews).
No model is called until you press *Run* or *Send*.

Prerequisites: Docker containers `arcvault-n8n` + `arcvault-qdrant` running and the MySQL80 service started.
```powershell
.venv\Scripts\python.exe scripts\serve_dashboard.py
# then open http://127.0.0.1:8090
```

## Tests
- `.venv\Scripts\python -m pytest tests -q` runs 36 deterministic policy and schema tests (mocked model output, exact boundaries).
- `.venv\Scripts\python scripts\run_samples.py` runs the live end-to-end check and regenerates `outputs/`.
- `.venv\Scripts\python scripts\evaluate_models.py <model>:free ...` runs the model comparison.

## Known limitations
- Single tenant. `company_id` alone is not isolation.
- Confidence is self-reported and uncalibrated.
- Each case was evaluated in one run.
- Free-model daily caps apply.
- There is no reviewer UI; review happens on the `review_queue` table.
- RAG, FinOps and the master router are Phase 2 designs only (see the architecture write-up).
