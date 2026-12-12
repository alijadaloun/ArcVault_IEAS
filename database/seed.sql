-- ArcVault AI — reference seed data (synthetic). Idempotent: INSERT IGNORE
-- never overwrites an existing row, so a published policy version is immutable.

USE arcvault_ai;

INSERT IGNORE INTO companies (company_id, name, is_synthetic)
VALUES ('ARCVAULT', 'ArcVault (fictional B2B software company)', TRUE);

-- Routing & escalation policy v1.0.
-- Boundaries are exact and strict:
--   confidence < 0.70           -> ESC-001  (0.69 escalates, 0.70 does not)
--   |discrepancy| > 50000 cents -> ESC-003  ($500 does not, $501 does)
INSERT IGNORE INTO routing_policies (company_id, policy_version, is_active, description, rules)
VALUES (
  'ARCVAULT',
  '1.0',
  TRUE,
  'Initial category-to-queue mapping and escalation rules ESC-001..ESC-006.',
  JSON_OBJECT(
    'category_queue_map', JSON_OBJECT(
      'Bug Report',         'ENGINEERING',
      'Feature Request',    'PRODUCT',
      'Billing Issue',      'BILLING',
      'Technical Question', 'TECHNICAL_SUPPORT',
      'Incident/Outage',    'ENGINEERING_SRE'
    ),
    'escalation_queue', 'HUMAN_REVIEW',
    'confidence_threshold', 0.70,
    'billing_discrepancy_threshold_cents', 50000,
    'max_llm_attempts', 2,
    'rules', JSON_ARRAY(
      JSON_OBJECT('id','ESC-001','condition','confidence_score < confidence_threshold'),
      JSON_OBJECT('id','ESC-002','condition','category = Incident/Outage OR service_disruption_reported (customer-reported, unconfirmed)'),
      JSON_OBJECT('id','ESC-003','condition','abs(billed - contract) in cents > billing_discrepancy_threshold_cents'),
      JSON_OBJECT('id','ESC-004','condition','security_concern_detected (exposure, unauthorized access, data loss)'),
      JSON_OBJECT('id','ESC-005','condition','LLM output missing/invalid after max_llm_attempts'),
      JSON_OBJECT('id','ESC-006','condition','ambiguity_detected OR additional_actionable_categories not empty')
    )
  )
);
