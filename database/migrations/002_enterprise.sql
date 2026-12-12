-- ArcVault AI — migration 002: enterprise extensions (all data SYNTHETIC).
-- Additive only: no DROP, no DELETE. Applied by scripts/initialize_database.py --migrate
-- (admin account). Re-runnable: "already exists" errors are skipped by the script.

USE arcvault_ai;

-- WF-06 shared review: request_id stays a FK to inbound_requests but becomes OPTIONAL
-- (FinOps/Finance items have no inbound request; they use source_ref instead).
ALTER TABLE review_queue MODIFY request_id VARCHAR(64) NULL;
ALTER TABLE review_queue ADD COLUMN origin_workflow VARCHAR(48) NOT NULL DEFAULT 'WF-01';
ALTER TABLE review_queue ADD COLUMN source_ref VARCHAR(128) NULL;
ALTER TABLE review_queue ADD COLUMN severity ENUM('LOW','MEDIUM','HIGH','CRITICAL') NOT NULL DEFAULT 'MEDIUM';
ALTER TABLE review_queue ADD COLUMN assigned_team VARCHAR(48) NULL;
ALTER TABLE review_queue ADD COLUMN review_key VARCHAR(128) NULL;
ALTER TABLE review_queue ADD UNIQUE KEY uq_review_key (review_key);

-- Centralized LLM usage: distinguish actual / simulated / unknown cost.
-- llm_calls is the ONLY usage source for FinOps (ticket processing_metadata is never summed).
ALTER TABLE llm_calls ADD COLUMN cost_type ENUM('ACTUAL','SIMULATED','UNKNOWN') NOT NULL DEFAULT 'UNKNOWN';

-- Authenticated company context: only SHA-256 hashes of tokens are stored.
CREATE TABLE IF NOT EXISTS company_api_tokens (
  token_sha256 CHAR(64)    NOT NULL,
  company_id   VARCHAR(32) NOT NULL,
  role         ENUM('CUSTOMER','EMPLOYEE','FINANCE','REVIEWER') NOT NULL,
  label        VARCHAR(64) NOT NULL,
  is_active    BOOLEAN     NOT NULL DEFAULT TRUE,
  created_at   DATETIME(3) NOT NULL DEFAULT (UTC_TIMESTAMP(3)),
  PRIMARY KEY (token_sha256),
  CONSTRAINT fk_token_company FOREIGN KEY (company_id) REFERENCES companies (company_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS ai_budgets (
  company_id  VARCHAR(32)   NOT NULL,
  period      CHAR(7)       NOT NULL,           -- YYYY-MM
  budget_usd  DECIMAL(12,2) NOT NULL,
  PRIMARY KEY (company_id, period),
  CONSTRAINT fk_aibudget_company FOREIGN KEY (company_id) REFERENCES companies (company_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS fin_transactions (
  txn_id      BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  company_id  VARCHAR(32)   NOT NULL,
  period      CHAR(7)       NOT NULL,
  kind        ENUM('REVENUE','EXPENSE') NOT NULL,
  category    VARCHAR(48)   NOT NULL,
  amount_usd  DECIMAL(14,2) NOT NULL,
  PRIMARY KEY (txn_id),
  UNIQUE KEY uq_txn (company_id, period, kind, category),
  CONSTRAINT fk_txn_company FOREIGN KEY (company_id) REFERENCES companies (company_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS fin_budgets (
  company_id  VARCHAR(32)   NOT NULL,
  period      CHAR(7)       NOT NULL,
  category    VARCHAR(48)   NOT NULL,
  budget_usd  DECIMAL(14,2) NOT NULL,
  PRIMARY KEY (company_id, period, category),
  CONSTRAINT fk_finbudget_company FOREIGN KEY (company_id) REFERENCES companies (company_id)
) ENGINE=InnoDB;

CREATE TABLE IF NOT EXISTS invoices (
  company_id  VARCHAR(32)   NOT NULL,
  invoice_no  VARCHAR(32)   NOT NULL,
  customer    VARCHAR(100)  NOT NULL,
  amount_usd  DECIMAL(14,2) NOT NULL,
  issued_on   DATE          NOT NULL,
  due_on      DATE          NOT NULL,
  paid_on     DATE          NULL,
  PRIMARY KEY (company_id, invoice_no),
  CONSTRAINT fk_invoice_company FOREIGN KEY (company_id) REFERENCES companies (company_id)
) ENGINE=InnoDB;

-- One report per company + type + period (duplicate prevention for scheduled runs).
CREATE TABLE IF NOT EXISTS reports (
  report_id    BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  company_id   VARCHAR(32)  NOT NULL,
  report_type  ENUM('FINOPS','FINANCE') NOT NULL,
  period       CHAR(7)      NOT NULL,
  report       JSON         NOT NULL,
  created_at   DATETIME(3)  NOT NULL DEFAULT (UTC_TIMESTAMP(3)),
  PRIMARY KEY (report_id),
  UNIQUE KEY uq_report_period (company_id, report_type, period),
  CONSTRAINT fk_report_company FOREIGN KEY (company_id) REFERENCES companies (company_id)
) ENGINE=InnoDB;

-- ------------------------------------------------------------------ synthetic seed
INSERT IGNORE INTO companies (company_id, name, is_synthetic)
VALUES ('NORTHWIND', 'Northwind Analytics (fictional second tenant)', TRUE);

INSERT IGNORE INTO ai_budgets VALUES
  ('ARCVAULT', '2026-11', 40.00), ('ARCVAULT', '2026-12', 50.00),
  ('NORTHWIND', '2026-12', 100.00);

-- SIMULATED cost scenario (real usage is free, so budget breaches are demonstrated with
-- clearly labelled synthetic rows: data_origin=SYNTHETIC, cost_type=SIMULATED).
INSERT INTO llm_calls (request_id, company_id, workflow_name, stage, provider, model_requested, model_returned,
                       prompt_version, input_tokens, output_tokens, total_tokens, cost_usd, cost_source, latency_ms,
                       status, data_origin, cost_type, created_at)
SELECT * FROM (
  SELECT NULL r, 'ARCVAULT' c, 'SIM-Support-Copilot' w, 'simulation' s, 'simulated' p, 'sim/large-model' mr, 'sim/large-model' mo, 'sim' pv,
         1800000 it, 400000 ot, 2200000 tt, 36.40 cost, 'ESTIMATED' cs, 4200 l, 'SUCCESS' st, 'SYNTHETIC' o, 'SIMULATED' ct, '2026-12-03 10:00:00.000' ts
  UNION ALL SELECT NULL, 'ARCVAULT', 'SIM-Sales-Assistant', 'simulation', 'simulated', 'sim/large-model', 'sim/large-model', 'sim',
         1000000, 300000, 1300000, 22.10, 'ESTIMATED', 3900, 'SUCCESS', 'SYNTHETIC', 'SIMULATED', '2026-12-08 15:00:00.000'
  UNION ALL SELECT NULL, 'ARCVAULT', 'SIM-Support-Copilot', 'simulation', 'simulated', 'sim/small-model', 'sim/small-model', 'sim',
         900000, 100000, 1000000, 1.20, 'ESTIMATED', 900, 'SUCCESS', 'SYNTHETIC', 'SIMULATED', '2026-11-20 09:00:00.000'
  UNION ALL SELECT NULL, 'NORTHWIND', 'SIM-Report-Writer', 'simulation', 'simulated', 'sim/small-model', 'sim/small-model', 'sim',
         700000, 150000, 850000, 18.75, 'ESTIMATED', 1500, 'SUCCESS', 'SYNTHETIC', 'SIMULATED', '2026-12-05 11:00:00.000'
) AS sim
WHERE NOT EXISTS (SELECT 1 FROM llm_calls WHERE data_origin = 'SYNTHETIC');

-- Mark existing live free-model rows: provider reported 0 => actual cost 0.
UPDATE llm_calls SET cost_type = 'ACTUAL' WHERE data_origin = 'LIVE' AND cost_usd IS NOT NULL AND cost_type = 'UNKNOWN';

-- Synthetic P&L (USD). ARCVAULT Dec cloud cost spikes (+70%) => anomaly.
INSERT IGNORE INTO fin_transactions (company_id, period, kind, category, amount_usd) VALUES
  ('ARCVAULT','2026-10','REVENUE','Subscriptions',420000.00), ('ARCVAULT','2026-10','REVENUE','Services',60000.00),
  ('ARCVAULT','2026-10','EXPENSE','Payroll',250000.00),       ('ARCVAULT','2026-10','EXPENSE','Cloud',50000.00),
  ('ARCVAULT','2026-10','EXPENSE','Sales & Marketing',70000.00),
  ('ARCVAULT','2026-11','REVENUE','Subscriptions',435000.00), ('ARCVAULT','2026-11','REVENUE','Services',55000.00),
  ('ARCVAULT','2026-11','EXPENSE','Payroll',252000.00),       ('ARCVAULT','2026-11','EXPENSE','Cloud',52000.00),
  ('ARCVAULT','2026-11','EXPENSE','Sales & Marketing',72000.00),
  ('ARCVAULT','2026-12','REVENUE','Subscriptions',440000.00), ('ARCVAULT','2026-12','REVENUE','Services',48000.00),
  ('ARCVAULT','2026-12','EXPENSE','Payroll',255000.00),       ('ARCVAULT','2026-12','EXPENSE','Cloud',88400.00),
  ('ARCVAULT','2026-12','EXPENSE','Sales & Marketing',71000.00),
  ('NORTHWIND','2026-11','REVENUE','Subscriptions',150000.00),('NORTHWIND','2026-11','EXPENSE','Payroll',90000.00),
  ('NORTHWIND','2026-11','EXPENSE','Cloud',15000.00),
  ('NORTHWIND','2026-12','REVENUE','Subscriptions',155000.00),('NORTHWIND','2026-12','EXPENSE','Payroll',91000.00),
  ('NORTHWIND','2026-12','EXPENSE','Cloud',15500.00);

INSERT IGNORE INTO fin_budgets VALUES
  ('ARCVAULT','2026-12','Payroll',260000.00), ('ARCVAULT','2026-12','Cloud',60000.00),
  ('ARCVAULT','2026-12','Sales & Marketing',75000.00),
  ('NORTHWIND','2026-12','Payroll',95000.00), ('NORTHWIND','2026-12','Cloud',16000.00);

INSERT IGNORE INTO invoices VALUES
  ('ARCVAULT','INV-9001','Acme Corp',  24000.00,'2026-10-01','2026-10-31','2026-10-28'),
  ('ARCVAULT','INV-9002','Globex',     18500.00,'2026-11-01','2026-11-30',NULL),
  ('ARCVAULT','INV-9003','Initech',    32000.00,'2026-11-15','2026-12-15',NULL),
  ('ARCVAULT','INV-9004','Umbrella',   12000.00,'2026-12-01','2026-12-31',NULL),
  ('NORTHWIND','NW-501','Contoso',      9000.00,'2026-11-01','2026-11-30',NULL);
