-- ArcVault AI — application schema (core: customer support triage).
-- Target: MySQL 8.0.13+ (expression defaults). All timestamps are UTC.
-- Non-destructive: CREATE TABLE IF NOT EXISTS only. No DROP statements.
-- Extension tables (RAG, FinOps, financial intelligence) are added in their
-- own migration files only if those phases are approved.

USE arcvault_ai;

-- Tenants. company_id is a logical isolation key; it is NOT by itself
-- production-grade multi-tenant isolation (see docs/architecture.md).
CREATE TABLE IF NOT EXISTS companies (
  company_id    VARCHAR(32)  NOT NULL,
  name          VARCHAR(200) NOT NULL,
  is_synthetic  BOOLEAN      NOT NULL DEFAULT TRUE,
  created_at    DATETIME(3)  NOT NULL DEFAULT (UTC_TIMESTAMP(3)),
  PRIMARY KEY (company_id)
) ENGINE=InnoDB;

-- Versioned routing + escalation policy. Versions are immutable once used;
-- a change means a new row and a new policy_version.
CREATE TABLE IF NOT EXISTS routing_policies (
  policy_id       INT UNSIGNED NOT NULL AUTO_INCREMENT,
  company_id      VARCHAR(32)  NOT NULL,
  policy_version  VARCHAR(16)  NOT NULL,
  is_active       BOOLEAN      NOT NULL DEFAULT FALSE,
  rules           JSON         NOT NULL,
  description     VARCHAR(500) NULL,
  created_at      DATETIME(3)  NOT NULL DEFAULT (UTC_TIMESTAMP(3)),
  PRIMARY KEY (policy_id),
  UNIQUE KEY uq_policy_version (company_id, policy_version),
  KEY ix_policy_active (company_id, is_active),
  CONSTRAINT fk_policy_company FOREIGN KEY (company_id) REFERENCES companies (company_id)
) ENGINE=InnoDB;

-- Every inbound message, persisted before any model call so nothing is lost.
CREATE TABLE IF NOT EXISTS inbound_requests (
  request_id       VARCHAR(64)  NOT NULL,
  company_id       VARCHAR(32)  NOT NULL,
  source           ENUM('Email','Web Form','Support Portal') NOT NULL,
  source_event_id  VARCHAR(128) NULL,
  -- sha256(company_id | source | source_event_id or message) — blocks duplicates on retry
  idempotency_key  CHAR(64)     NOT NULL,
  actor_id         VARCHAR(128) NULL,
  actor_type       VARCHAR(32)  NOT NULL DEFAULT 'EXTERNAL_CUSTOMER',
  correlation_id   VARCHAR(64)  NOT NULL,
  message          TEXT         NOT NULL,
  message_sha256   CHAR(64)     NOT NULL,
  received_at      DATETIME(3)  NOT NULL,
  status           ENUM('RECEIVED','PROCESSING','COMPLETED','ESCALATED','CLASSIFICATION_FAILED','FAILED') NOT NULL DEFAULT 'RECEIVED',
  created_at       DATETIME(3)  NOT NULL DEFAULT (UTC_TIMESTAMP(3)),
  -- Set explicitly to UTC_TIMESTAMP(3) by every UPDATE. (ON UPDATE CURRENT_TIMESTAMP
  -- would use the session time zone and break the all-UTC convention.)
  updated_at       DATETIME(3)  NOT NULL DEFAULT (UTC_TIMESTAMP(3)),
  PRIMARY KEY (request_id),
  UNIQUE KEY uq_inbound_idempotency (company_id, idempotency_key),
  KEY ix_inbound_status (company_id, status, received_at),
  CONSTRAINT fk_inbound_company FOREIGN KEY (company_id) REFERENCES companies (company_id)
) ENGINE=InnoDB;

-- One structured record per request. Queryable columns + the full JSON record
-- (validated against schemas/support_ticket.schema.json).
CREATE TABLE IF NOT EXISTS support_tickets (
  ticket_id                  BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  request_id                 VARCHAR(64)  NOT NULL,
  company_id                 VARCHAR(32)  NOT NULL,
  schema_version             VARCHAR(8)   NOT NULL,
  category                   ENUM('Bug Report','Feature Request','Billing Issue','Technical Question','Incident/Outage') NULL,
  priority                   ENUM('Low','Medium','High') NULL,
  confidence_score           DECIMAL(4,3) NULL,
  recommended_queue          VARCHAR(32)  NULL,
  destination_queue          VARCHAR(32)  NOT NULL,
  escalation_required        BOOLEAN      NOT NULL,
  escalation_rule_ids        JSON         NOT NULL,
  billing_discrepancy_cents  BIGINT       NULL,
  policy_version             VARCHAR(16)  NOT NULL,
  prompt_version             VARCHAR(16)  NOT NULL,
  model_requested            VARCHAR(128) NULL,
  model_returned             VARCHAR(128) NULL,
  processing_status          ENUM('COMPLETED','ESCALATED','CLASSIFICATION_FAILED') NOT NULL,
  record                     JSON         NOT NULL,
  created_at                 DATETIME(3)  NOT NULL DEFAULT (UTC_TIMESTAMP(3)),
  PRIMARY KEY (ticket_id),
  UNIQUE KEY uq_ticket_request (request_id),
  KEY ix_ticket_queue (company_id, destination_queue, created_at),
  KEY ix_ticket_category (company_id, category, priority),
  CONSTRAINT fk_ticket_request FOREIGN KEY (request_id) REFERENCES inbound_requests (request_id),
  CONSTRAINT fk_ticket_company FOREIGN KEY (company_id) REFERENCES companies (company_id),
  CONSTRAINT ck_confidence_range CHECK (confidence_score IS NULL OR (confidence_score >= 0 AND confidence_score <= 1))
) ENGINE=InnoDB;

-- Central human review queue (WF-06). Escalated records land here and ONLY here.
CREATE TABLE IF NOT EXISTS review_queue (
  review_id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  request_id         VARCHAR(64)  NOT NULL,
  company_id         VARCHAR(32)  NOT NULL,
  event_type         VARCHAR(48)  NOT NULL DEFAULT 'SUPPORT_ESCALATION',
  recommended_queue  VARCHAR(32)  NULL,
  escalation_rule_ids JSON        NOT NULL,
  review_reasons     JSON         NOT NULL,
  original_payload   JSON         NOT NULL,
  review_status      ENUM('PENDING','APPROVED','REJECTED','REASSIGNED','RESOLVED') NOT NULL DEFAULT 'PENDING',
  created_at         DATETIME(3)  NOT NULL DEFAULT (UTC_TIMESTAMP(3)),
  reviewed_at        DATETIME(3)  NULL,
  reviewer_id        VARCHAR(128) NULL,
  reviewer_notes     TEXT         NULL,
  final_decision     VARCHAR(64)  NULL,
  PRIMARY KEY (review_id),
  UNIQUE KEY uq_review_request_event (request_id, event_type),
  KEY ix_review_status (company_id, review_status, created_at),
  CONSTRAINT fk_review_request FOREIGN KEY (request_id) REFERENCES inbound_requests (request_id),
  CONSTRAINT fk_review_company FOREIGN KEY (company_id) REFERENCES companies (company_id)
) ENGINE=InnoDB;

-- Durable standard-queue dispatch records (mock downstream queues).
-- dispatch_key UNIQUE guarantees at most one dispatch per request+queue on retry.
CREATE TABLE IF NOT EXISTS queue_dispatches (
  dispatch_id    BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  request_id     VARCHAR(64)  NOT NULL,
  company_id     VARCHAR(32)  NOT NULL,
  queue          VARCHAR(32)  NOT NULL,
  dispatch_key   CHAR(64)     NOT NULL,
  status         ENUM('PENDING','DISPATCHED','FAILED') NOT NULL DEFAULT 'PENDING',
  attempts       SMALLINT UNSIGNED NOT NULL DEFAULT 0,
  payload        JSON         NOT NULL,
  created_at     DATETIME(3)  NOT NULL DEFAULT (UTC_TIMESTAMP(3)),
  dispatched_at  DATETIME(3)  NULL,
  PRIMARY KEY (dispatch_id),
  UNIQUE KEY uq_dispatch_key (dispatch_key),
  KEY ix_dispatch_queue (company_id, queue, status),
  CONSTRAINT fk_dispatch_request FOREIGN KEY (request_id) REFERENCES inbound_requests (request_id),
  CONSTRAINT fk_dispatch_company FOREIGN KEY (company_id) REFERENCES companies (company_id)
) ENGINE=InnoDB;

-- Every LLM call actually made by ArcVault workflows (LIVE data only).
-- Also the measured-usage source for any later FinOps extension.
CREATE TABLE IF NOT EXISTS llm_calls (
  call_id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  request_id       VARCHAR(64)  NULL,
  company_id       VARCHAR(32)  NOT NULL,
  workflow_name    VARCHAR(64)  NOT NULL,
  execution_id     VARCHAR(64)  NULL,
  stage            VARCHAR(48)  NOT NULL,
  provider         VARCHAR(32)  NOT NULL DEFAULT 'openrouter',
  generation_id    VARCHAR(128) NULL,
  model_requested  VARCHAR(128) NOT NULL,
  model_returned   VARCHAR(128) NULL,
  prompt_version   VARCHAR(16)  NOT NULL,
  attempt          TINYINT UNSIGNED NOT NULL DEFAULT 1,
  input_tokens     INT UNSIGNED NULL,
  output_tokens    INT UNSIGNED NULL,
  total_tokens     INT UNSIGNED NULL,
  cost_usd         DECIMAL(12,6) NULL,
  cost_source      ENUM('PROVIDER_REPORTED','ESTIMATED','UNAVAILABLE') NOT NULL DEFAULT 'UNAVAILABLE',
  latency_ms       INT UNSIGNED NULL,
  status           ENUM('SUCCESS','INVALID_OUTPUT','PROVIDER_ERROR','TIMEOUT','RATE_LIMITED') NOT NULL,
  error_class      VARCHAR(64)  NULL,
  data_origin      ENUM('LIVE','SYNTHETIC') NOT NULL DEFAULT 'LIVE',
  created_at       DATETIME(3)  NOT NULL DEFAULT (UTC_TIMESTAMP(3)),
  PRIMARY KEY (call_id),
  KEY ix_llm_request (request_id),
  KEY ix_llm_company_time (company_id, created_at),
  KEY ix_llm_model (model_returned, created_at),
  CONSTRAINT fk_llm_company FOREIGN KEY (company_id) REFERENCES companies (company_id)
) ENGINE=InnoDB;
