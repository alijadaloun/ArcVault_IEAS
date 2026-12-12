-- ArcVault AI — reset execution-generated records (manual testing from a clean state).
-- Run only via scripts/reset_operational_data.py, which takes a backup first.
-- Keeps: companies, company_api_tokens, routing_policies, ai_budgets, fin_budgets, fin_transactions,
--        invoices, and the seeded SIMULATED llm_calls rows (cost_type = 'SIMULATED').
-- No schema changes; AUTO_INCREMENT counters are left as they are.
START TRANSACTION;
-- children of inbound_requests first (foreign keys)
DELETE FROM queue_dispatches;
DELETE FROM review_queue;
DELETE FROM support_tickets;
DELETE FROM inbound_requests;
-- execution logs (live + mock); seeded synthetic spend is kept
DELETE FROM llm_calls WHERE cost_type <> 'SIMULATED';
-- generated FinOps / Finance reports
DELETE FROM reports;
COMMIT;
