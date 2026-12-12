# Prompt Documentation

WF-01 makes one LLM call. Its full text is in [prompts/customer_triage.md](../prompts/customer_triage.md) (v1.0), and `scripts/build_workflows.py` copies it verbatim into the workflow, so the documented prompt and the running prompt are the same.

## Prompt 1: Triage classification and enrichment

**Model:** `meta/muse-ember-1.1:free` (OpenRouter), temperature 0, max 3000 tokens, `reasoning.effort=low`, `response_format: json_schema` strict ([schema](../schemas/support_triage_llm_output.schema.json)).

**Structure:**
- role and scope ("classify and extract only")
- security boundary
- five category definitions with explicit decision boundaries
- priority rules, decided independently of category
- flag definitions
- extraction rules (null instead of guessing, no arithmetic, keep times as written)
- text-field rules
- an untrusted `<customer_message>` block (the RETRY TEMPLATE in the prompt file is not used by the simplified WF-01; invalid output goes to human review)

**Why it's built this way.** It's a single call for classification, extraction and summary. These tasks share context, and one call halves cost and latency compared with a chain. The schema enforces the output's shape. The prompt's job is the *decision boundaries* where models actually go wrong: one user's 403 versus an outage, "is there a way to…" (question) versus "please build…" (feature), and money that isn't actually billing.

The model is deliberately not trusted with what code does better. It extracts `billed_amount` and `contract_amount`, but never subtracts them. It flags signals (`service_disruption_reported`, `security_concern_detected`, `ambiguity_detected`), but never picks a queue or decides escalation. Delimiting the customer text and stating that instructions inside it are data limits prompt injection. Even if that fails, the injected text still can't change routing, because routing is code.

**Tradeoffs.**
- **No few-shot examples.** This keeps the prompt shorter and avoids overfitting to the five samples, at the cost of some consistency on unusual phrasing.
- **Self-reported confidence.** It's a heuristic, not a probability. The prompt asks for < 0.7 in specific situations (vague, mixed, ambiguous), which made it useful in practice: ambiguous, injection and out-of-scope messages scored 0.3–0.65, while clear ones scored 0.92–0.98.
- **Strict schema.** It excludes free models whose providers can't enforce it (gemma: HTTP 404).

**Observed failures and fixes (real):**
1. Empty output from a reasoning model at 900 max tokens, because hidden reasoning used up the budget. Raised to 3000 with low effort (decision log I-003).
2. A first draft of the injection keyword backstop matched "password" and would have escalated "I forgot my password". Narrowed it to verbs asking for secrets to be sent or revealed, with unit tests on both cases.
3. EXT-005 ("another organization can access our audit logs?") came back as Bug Report/High rather than a security category. Five categories have no Security slot, and the escalation still fired correctly (ESC-004 plus low confidence).

**With more time:**
- Add 3–5 contrastive few-shot examples taken from reviewer corrections, not from the test set.
- Run each case several times to measure stability.
- Calibrate confidence on labeled data, or replace it with agreement between two samples.
- Add a separate short summary prompt only if reviewers find the summaries weak.
- Consider a sixth category, Security, which the assessment's taxonomy doesn't include.
