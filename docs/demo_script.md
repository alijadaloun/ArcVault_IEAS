# Demo Script (about 5 minutes)

1. **Context, 30 s.** The problem is requests sorted by hand into the wrong queues. The principle: the LLM understands the text; code makes the decisions.
2. **The workflow, 1 min.** Open http://localhost:5678, then *WF-01 — Customer Support Triage*. Walk through the sticky-note stages: Validate, Save Request, Classify with LLM, Apply Rules & Build Record, Save Ticket, then the Needs Human Review? split.
3. **Run it, 1.5 min.** `.venv\Scripts\python scripts\run_samples.py --set original`. Show the five output lines: 005 goes to HUMAN_REVIEW with ESC-002.
4. **Evidence, 1 min.** In n8n *Executions*, open the REQ-003 run. Show the Classify with LLM output (raw model output), then the Apply Rules & Build Record output (discrepancy 260 from cents, routed to BILLING). In MySQL: `SELECT request_id, category, destination_queue, escalation_rule_ids FROM support_tickets;` and `SELECT * FROM review_queue;`
5. **Edge cases, 1 min.**
   - From `outputs/additional_test_results.json`: $500 doesn't escalate, $501 does, the injection attempt goes to HUMAN_REVIEW, and the vague message gets confidence 0.4.
   - Resubmit a request to show `duplicate: true`.
   - Show the 403 you get without the token.
6. **Close, 30 s.** Mention what the AI got wrong (decision log I-002…I-004, plus the injection regex) and the Phase 2 list.

Screenshots for the submission go in `docs/screenshots/`: the workflow canvas, one execution per sample, and the review_queue table.
