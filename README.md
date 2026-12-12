# ArcVault AI — Intelligent Enterprise Automation System
**First Note:** I intentionally kept the technical documentation in /docs folder and created an `AGENTS.md` file to better guide AI coding 
agents, particularly Claude. . Through past experience, i found this an efficient way in prompting and generating features with least problems.

Introduction:
ArcVault AI is an AI-powered automation system designed to simplify how companies handle customer requests, monitor AI expenses, analyze financial data and retrieve internal knowledge.
The main idea behind the project is simple: **use AI where understanding is needed, deterministic code where accuracy matters, and human intervention where uncertainty exists.**

All companies, customers, financial records and knowledge documents used in this project are synthetic.

I created also a dasbhoard for easy testing and verification, as the diagram shown below.
<p align="center">
  <img src="docs/images/dashboard.png" width="100%">
  <br>
  <em>Figure 1 — ArcVault AI Interactive Dashboard</em>
</p>

## 1. System Overview

ArcVault consists of nine workflows, each responsible for a specific task. The workflows operate independently where possible while sharing common services to avoid duplication.

| Workflow | Responsibility |
|---|---|
| WF-00 — Master Router | Understands incoming requests and directs them to the appropriate workflow. |
| WF-01 — Customer Support | Classifies, enriches and routes customer requests. |
| WF-02 — AI FinOps | Monitors AI usage, expenses and budget limits. |
| WF-03 — Financial Intelligence | Analyzes financial performance and identifies anomalies. |
| WF-04 — Enterprise Knowledge | Answers questions using company documents through RAG. |
| WF-04a — Knowledge Indexing | Prepares documents and stores their embeddings in Qdrant. |
| WF-05 — Scheduled Automation | Coordinates periodic financial and AI expenditure reports. |
| WF-06 — Human Review | Handles escalated requests and records reviewer decisions. |
| Shared LLM Call | Centralizes generative AI requests and usage logging. |

### General Architecture

The system follows a modular architecture, where each workflow has a specific responsibility while sharing common services for AI processing, data storage and human review.

MySQL handles structured business data, while Qdrant handles semantic knowledge retrieval. OpenRouter provides access to AI models, and n8n connects and orchestrates the different components.

<p align="center">
  <img src="docs/images/system-architecture.png" width="100%">
  <br>
  <em>Figure 2 — ArcVault AI System Architecture</em>
</p>

### Master Router (WF-00)

The Master Router acts as the central entry point for general incoming requests. Rather than requiring the user to know which workflow to access, the router understands the request and directs it accordingly.

It is responsible for:

- Authenticating the requesting identity.
- Validating incoming requests.
- Identifying the business domain using an LLM.
- Applying deterministic authorization and routing rules.
- Calling the appropriate specialized workflow.
- Handling denied or uncertain requests.

The Master Router coordinates the different workflows without containing all their internal business logic. Each workflow remains responsible for its own operations, making the system easier to maintain and extend.

Known customer support requests and scheduled operations can bypass the router, avoiding unnecessary LLM calls and reducing latency.

<p align="center">
  <img src="docs/images/master-router.png" width="100%">
  <br>
  <em>Figure 3 — Master Router Implementation in n8n</em>
</p>

## 2. Original Assessment — Customer Support Triage

WF-01 is the core deliverable of the technical assessment and operates independently from the enterprise extensions.

The objective is to automate the processing of unstructured customer requests that would otherwise need to be manually read, classified and assigned to the appropriate team.

For every incoming customer message, the workflow:

1. Receives and validates the request.
2. Uses an LLM to determine its category, priority and confidence.
3. Extracts relevant entities, the core issue and urgency indicators.
4. Applies deterministic routing and escalation rules.
5. Stores the structured JSON record in MySQL.
6. Routes the request to the appropriate team or human review queue.

The LLM interprets the message, but it does not control the final routing decision.

### Routing Logic

| Category | Destination |
|---|---|
| Bug Report | Engineering |
| Feature Request | Product |
| Billing Issue | Billing |
| Technical Question | Technical Support |
| Incident/Outage | Engineering / SRE |

When an escalation condition is met, the standard destination is overridden, and the request is sent to the human review queue.

### Human Escalation

Human review is triggered when:

- Classification confidence is below 70%.
- A critical service disruption is reported.
- A billing discrepancy exceeds $500.
- A security concern is detected.
- The request is ambiguous or contains multiple actionable intentions.
- Classification fails or produces unusable results.

The system preserves the recommended team while recording the escalation reasons, allowing reviewers to understand why the request was flagged.

### Assessment Results

The five original assessment samples were successfully processed using a live free OpenRouter model.

| Request | Category | Priority | Confidence | Destination |
|---|---|---|---|---|
| Login error 403 | Bug Report | Medium | 95% | Engineering |
| Bulk export request | Feature Request | Low | 95% | Product |
| Invoice discrepancy of $260 | Billing Issue | Medium | 95% | Billing |
| Okta SSO inquiry | Technical Question | Low | 95% | Technical Support |
| Dashboard outage | Incident/Outage | High | 95% | Human Review |

Additional testing covered ambiguous requests, multiple intentions, prompt injection, unauthorized access, duplicate submissions and escalation boundaries.

During manual testing, a request containing three competing intentions received a confidence score of 60% and was correctly escalated for human review.

- Original assessment samples: **5/5 passed**
- Additional test set (11 cases): **7 of 8 scored cases passed every check**; the 8th returned a transient HTTP 500 (EXT-006, MySQL timeout; retries added afterwards); 3 router-only cases not scored by WF-01
- Offline automated tests: **55/55 passed**
- Knowledge retrieval end-to-end checks: **4/4 passed**
- Live inference cost: **$0** (37,256 tokens for the evaluation run; seeded SIMULATED FinOps costs are demo data, not usage)

The actual execution results are available in the [outputs/](outputs/) directory.

## 3. Technology Stack

Each technology was selected for a specific responsibility.

| Technology | Purpose |
|---|---|
| n8n | Workflow execution, orchestration and integration. |
| OpenRouter | Access to AI models through a unified API. |
| MySQL | Storage of structured business data, tickets, reports and audit records. |
| Qdrant | Semantic retrieval of relevant company documents. |
| Python | Workflow generation, deployment, database setup and testing. |
| JavaScript | Deterministic business logic inside n8n. |
| Docker | Containerized deployment of n8n and Qdrant. |
| HTML, CSS, JavaScript | Lightweight interactive demonstration dashboard. |

The generative model used during the assessment was `meta/muse-ember-1.1:free`, accessed through OpenRouter.

The project was developed using free and self-hosted tooling to avoid unnecessary development expenses.

## 4. Project Structure

```text
ArcVault_IEAS/
│
├── data/
├── database/
├── docs/
│   └── images/
├── frontend/
├── knowledge_base/
├── outputs/
├── prompts/
├── schemas/
├── scripts/
├── tests/
├── workflows/
│
├── .env.example
├── .gitignore
├── docker-compose.yml
├── requirements.txt
└── README.md
```

| Directory | Content and purpose |
|---|---|
| `data/` | Synthetic datasets and assessment inputs. |
| `database/` | SQL schemas, initial data and database migrations. |
| `docs/` | Architecture, prompt explanations and technical decisions. |
| `docs/images/` | Architecture and system screenshots. |
| `frontend/` | Interactive demonstration dashboard. |
| `knowledge_base/` | Company documents used by the RAG workflow. |
| `outputs/` | Actual workflow results and evaluation evidence. |
| `prompts/` | Instructions provided to the AI models. |
| `schemas/` | Expected structured JSON formats. |
| `scripts/` | Setup, generation, deployment and testing utilities. |
| `tests/` | Automated tests for system behavior. |
| `workflows/` | Executable n8n workflow definitions and supporting JavaScript. |

The Python generators create the workflow JSON files from the prompts and supporting business logic. These files are then imported into n8n.

Once deployed, n8n executes the workflows independently of the generators. Python is mainly used for development, deployment and testing rather than core workflow execution.

## 5. Installation and Setup

### Prerequisites

- Docker Desktop
- Python 3.14
- MySQL 8.0
- An OpenRouter API key

### Initial Setup — Windows PowerShell

**Step 1 — Configure the environment**

```powershell
Copy-Item .env.example .env
```

Complete the required configuration values and credentials in `.env`.

The environment file contains sensitive information and should never be committed to Git.

**Step 2 — Install Python dependencies**

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

**Step 3 — Initialize the database**

Make sure the local MySQL server is running.

```powershell
.\.venv\Scripts\python.exe scripts\initialize_database.py
```

Apply the enterprise database migration if it is not already included in the initialization process.

**Step 4 — Start Docker services**

```powershell
docker compose up -d
```

This starts the containerized n8n and Qdrant services.

**Step 5 — Configure and deploy the workflows**

The workflows require credentials for MySQL, webhook authentication and OpenRouter.

The exported workflow definitions are intended to be shared without actual credential secrets.

Use the existing workflow generation and deployment utilities:

```powershell
.\.venv\Scripts\python.exe scripts\build_workflows.py
.\.venv\Scripts\python.exe scripts\build_enterprise.py
.\.venv\Scripts\python.exe scripts\deploy_workflows.py
```

Ensure the required credentials are provisioned and all required workflows are imported and published.

**Step 6 — Initialize the knowledge base**

Run WF-04a — Knowledge Indexing manually from n8n to prepare the company documents and store their embeddings in Qdrant.

This is required before using the Enterprise Knowledge workflow.

### Starting an Existing Installation

Once the initial setup is complete, the database and workflows do not need to be recreated every time.

With MySQL and Docker Desktop running:

```powershell
docker compose up -d
```

To launch the demonstration dashboard:

```powershell
.\.venv\Scripts\python.exe scripts\serve_dashboard.py
```

| Interface | Address |
|---|---|
| ArcVault Dashboard | http://127.0.0.1:8090 |
| n8n | http://localhost:5678 |
| Qdrant Dashboard | http://localhost:6333/dashboard |

### Direct API Usage

The original customer support workflow can also be accessed directly without using the dashboard or Master Router.

```powershell
$h = @{ "X-ArcVault-Token" = "<WEBHOOK_AUTH_TOKEN>" }

Invoke-RestMethod -Method Post `
  -Uri http://localhost:5678/webhook/arcvault/triage `
  -Headers $h `
  -ContentType 'application/json' `
  -Body '{"source":"Email","message":"I keep getting a 403 error","source_event_id":"demo-1"}'
```

## 6. Interactive Dashboard

A lightweight frontend was developed to make the system easier to understand, test and demonstrate.

It includes four main sections:

| Section | Purpose |
|---|---|
| Overview | Presents the system architecture and workflow responsibilities. |
| Assessment | Tests the five original samples and custom customer requests. |
| Enterprise Playground | Processes general requests through the Master Router using demonstration identities. |
| Human Review | Displays pending escalations and allows reviewers to record decisions. |

The dashboard displays actual workflow results, including classifications, confidence scores, extracted entities, routing decisions, response duration and raw JSON responses.

It does not contain business decision logic. All processing remains inside the n8n workflows, and authentication tokens are handled server-side.

No model is called until the user explicitly submits a request.

## 7. Testing

The project includes deterministic automated tests and live end-to-end evaluations.

Run the automated tests:

```powershell
.\.venv\Scripts\python.exe -m pytest tests -q
```

Run the five original assessment samples:

```powershell
.\.venv\Scripts\python.exe scripts\run_samples.py
```

The automated tests focus on predictable system behavior, while live evaluations assess the complete workflow using actual model responses.

Testing covers:

- Classification and structured output.
- Routing and escalation boundaries.
- Duplicate request handling.
- Invalid inputs and unauthorized access.
- Ambiguous and multi-intention requests.
- Knowledge retrieval and access restrictions.

Live evaluations consume free-model API quota, while deterministic tests do not require live model inference.

## 8. Limitations and Future Improvements

ArcVault is a functional prototype, not a production-ready enterprise platform.

During development and testing, several areas were identified where the system could be improved.

| Improvement | Purpose |
|---|---|
| Prompt caching | Reduce repeated system prompt processing, where supported by the model provider. |
| Prompt optimization | Reduce token consumption without affecting output quality. |
| Performance optimization | Reduce LLM latency and workflow processing overhead. |
| Confidence calibration | Evaluate model confidence using a larger labelled dataset. |
| Human review automation | Automatically execute approved or reassigned routing decisions. |
| Enterprise authentication | Replace demonstration tokens with production identity management. |
| Larger-scale testing | Evaluate reliability and performance under higher workloads. |
| Monitoring and observability | Improve visibility into failures, costs and system performance. |
| Production integrations | Connect actual email, ticketing and enterprise platforms. |

The current implementation uses synthetic data, demonstration identities and free AI models. Model availability, response times and API limits may vary.

Automatic scheduling is intentionally disabled during the demonstration to avoid unnecessary executions.

These improvements were left outside the current scope to prioritize a working, understandable and reproducible implementation.

## 9. Assessment Deliverables

The following files provide the main assessment deliverables and supporting technical documentation.

| Deliverable | Location |
|---|---|
| Core assessment workflow | [Customer Support Triage](workflows/01_customer_triage.json) |
| Supporting workflows | [Workflow definitions](workflows/) |
| Original structured output records | [Original sample results](outputs/original_sample_results.json) |
| Additional evaluation results | [Evaluation results](outputs/evaluation_results.json) |
| Prompt documentation | [Prompt documentation](docs/prompt_documentation.md) |
| Architecture write-up | [Architecture](docs/architecture.md) |
| Engineering decisions | [Decision log](docs/decision_log.md) |
| Demonstration guide | [Demo script](docs/demo_script.md) |

## P.S. — How the Prompts Are Designed

Instead of using one general-purpose prompt for the entire system, I divided the AI instructions according to each workflow's responsibility.

| Prompt | Used by | What it tells the LLM |
|---|---|---|
| `customer_triage.md` | WF-01 | Classify requests, assess priority and confidence, extract entities and summarize the issue. |
| `domain_router.md` | WF-00 | Understand the user's intention and identify the appropriate business domain. |
| `report_explainer.md` | WF-02, WF-03 | Explain already-calculated financial and AI expenditure results without inventing figures. |
| `knowledge_answer.md` | WF-04 | Answer questions using retrieved documents, cite sources and acknowledge insufficient evidence. |

Each prompt gives the LLM a specific responsibility and clear boundaries. Structured output formats and deterministic validation help keep the generated results predictable and usable.

All prompts are available in the [prompts/](prompts/) directory.

---