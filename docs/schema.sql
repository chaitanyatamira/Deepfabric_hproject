-- GENERATED FILE: do not edit. Source of truth is backend/migrations/versions/.
-- Regenerate: cd backend && alembic upgrade head --sql > ../docs/schema.sql

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> 0001_catalog

CREATE TABLE users (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    username VARCHAR(64) NOT NULL, 
    display_name VARCHAR(128) NOT NULL, 
    `role` ENUM('PLANNER','SUPPORT','ADMIN') NOT NULL DEFAULT 'PLANNER', 
    api_token_hash CHAR(64) NOT NULL COMMENT 'sha256 hex of the bearer token', 
    is_active BOOL NOT NULL DEFAULT true, 
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6), 
    PRIMARY KEY (id), 
    CONSTRAINT uq_users_username UNIQUE (username), 
    CONSTRAINT uq_users_token UNIQUE (api_token_hash)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE locations (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    code VARCHAR(32) NOT NULL, 
    name VARCHAR(128) NOT NULL, 
    timezone VARCHAR(64) COMMENT 'IANA name; NULL means DEFAULT_TZ (RULES 2.4)', 
    handling_days SMALLINT NOT NULL DEFAULT '0', 
    is_active BOOL NOT NULL DEFAULT true, 
    version INTEGER NOT NULL DEFAULT '1', 
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6), 
    PRIMARY KEY (id), 
    CONSTRAINT uq_locations_code UNIQUE (code), 
    CONSTRAINT ck_locations_handling_days CHECK (handling_days >= 0)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE customers (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    name VARCHAR(255) NOT NULL, 
    preferred_location_id BIGINT, 
    version INTEGER NOT NULL DEFAULT '1', 
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6), 
    PRIMARY KEY (id), 
    CONSTRAINT uq_customers_name UNIQUE (name), 
    CONSTRAINT fk_customers_pref_location FOREIGN KEY(preferred_location_id) REFERENCES locations (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE skus (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    sku_code VARCHAR(64) NOT NULL, 
    name VARCHAR(255) NOT NULL, 
    uom VARCHAR(16), 
    lead_time_days SMALLINT COMMENT 'Used to estimate promises for short qty; NULL means UNPROMISABLE', 
    is_active BOOL NOT NULL DEFAULT true, 
    plan_version BIGINT NOT NULL COMMENT 'Bumped only when a recompute changes the plan' DEFAULT '0', 
    planned_at DATETIME(6), 
    version INTEGER NOT NULL DEFAULT '1', 
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6), 
    PRIMARY KEY (id), 
    CONSTRAINT uq_skus_code UNIQUE (sku_code), 
    CONSTRAINT ck_skus_lead_time CHECK (lead_time_days IS NULL OR lead_time_days >= 0)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

INSERT INTO alembic_version (version_num) VALUES ('0001_catalog');

-- Running upgrade 0001_catalog -> 0002_supply

CREATE TABLE inventory_balances (
    sku_id BIGINT NOT NULL, 
    location_id BIGINT NOT NULL, 
    on_hand INTEGER NOT NULL DEFAULT '0', 
    hard_reserved INTEGER NOT NULL COMMENT 'Sum of RELEASED shipment qty; never reassigned by the engine' DEFAULT '0', 
    free_on_hand INTEGER GENERATED ALWAYS AS (on_hand - hard_reserved) VIRTUAL, 
    version INTEGER NOT NULL DEFAULT '1', 
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6), 
    PRIMARY KEY (sku_id, location_id), 
    CONSTRAINT ck_invbal_on_hand CHECK (on_hand >= 0), 
    CONSTRAINT ck_invbal_reserved CHECK (hard_reserved >= 0 AND hard_reserved <= on_hand), 
    CONSTRAINT fk_invbal_sku FOREIGN KEY(sku_id) REFERENCES skus (id), 
    CONSTRAINT fk_invbal_location FOREIGN KEY(location_id) REFERENCES locations (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE TABLE inventory_ledger (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    sku_id BIGINT NOT NULL, 
    location_id BIGINT NOT NULL, 
    delta INTEGER NOT NULL, 
    on_hand_after INTEGER NOT NULL, 
    source_type ENUM('RECEIPT','SHIPMENT','ADJUSTMENT') NOT NULL, 
    source_id BIGINT, 
    reason VARCHAR(500), 
    actor_id BIGINT, 
    request_id CHAR(36), 
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    PRIMARY KEY (id), 
    CONSTRAINT uq_ledger_source UNIQUE (source_type, source_id), 
    CONSTRAINT ck_ledger_delta CHECK (delta <> 0), 
    CONSTRAINT ck_ledger_on_hand_after CHECK (on_hand_after >= 0), 
    CONSTRAINT ck_ledger_source_shape CHECK ((source_type = 'ADJUSTMENT' AND source_id IS NULL AND reason IS NOT NULL AND reason <> '') OR (source_type <> 'ADJUSTMENT' AND source_id IS NOT NULL)), 
    CONSTRAINT fk_ledger_sku FOREIGN KEY(sku_id) REFERENCES skus (id), 
    CONSTRAINT fk_ledger_location FOREIGN KEY(location_id) REFERENCES locations (id), 
    CONSTRAINT fk_ledger_actor FOREIGN KEY(actor_id) REFERENCES users (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_ledger_sku_loc_time ON inventory_ledger (sku_id, location_id, created_at);

CREATE TABLE receipts (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    receipt_number VARCHAR(64) NOT NULL, 
    sku_id BIGINT NOT NULL, 
    location_id BIGINT NOT NULL, 
    quantity INTEGER NOT NULL, 
    status ENUM('PLANNED','IN_TRANSIT','RECEIVED','CANCELED') NOT NULL DEFAULT 'PLANNED', 
    expected_arrival_time DATETIME(6) NOT NULL COMMENT 'UTC', 
    original_expected_arrival DATETIME(6) NOT NULL COMMENT 'Set at creation, never updated; baseline for ''delayed''', 
    received_qty INTEGER, 
    received_at DATETIME(6), 
    canceled_at DATETIME(6), 
    cancel_reason VARCHAR(500), 
    source_updated_at DATETIME(6) COMMENT 'Last applied external timestamp; older updates are ignored (EC-R16)', 
    version INTEGER NOT NULL DEFAULT '1', 
    created_by BIGINT, 
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6), 
    PRIMARY KEY (id), 
    CONSTRAINT uq_receipts_number UNIQUE (receipt_number), 
    CONSTRAINT ck_receipts_quantity CHECK (quantity > 0), 
    CONSTRAINT ck_receipts_received_shape CHECK ((status = 'RECEIVED') = (received_qty IS NOT NULL AND received_at IS NOT NULL)), 
    CONSTRAINT ck_receipts_received_qty CHECK (received_qty IS NULL OR received_qty > 0), 
    CONSTRAINT ck_receipts_canceled_shape CHECK ((status = 'CANCELED') = (canceled_at IS NOT NULL)), 
    CONSTRAINT fk_receipts_sku FOREIGN KEY(sku_id) REFERENCES skus (id), 
    CONSTRAINT fk_receipts_location FOREIGN KEY(location_id) REFERENCES locations (id), 
    CONSTRAINT fk_receipts_created_by FOREIGN KEY(created_by) REFERENCES users (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_receipts_sku_status_eta ON receipts (sku_id, status, expected_arrival_time);

CREATE INDEX ix_receipts_status_eta ON receipts (status, expected_arrival_time);

CREATE TABLE receipt_history (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    receipt_id BIGINT NOT NULL, 
    change_type ENUM('CREATED','EDITED','EXPEDITED','STATUS_CHANGED','EXTERNAL_UPDATE') NOT NULL, 
    old_expected_arrival DATETIME(6), 
    new_expected_arrival DATETIME(6), 
    old_quantity INTEGER, 
    new_quantity INTEGER, 
    old_status ENUM('PLANNED','IN_TRANSIT','RECEIVED','CANCELED'), 
    new_status ENUM('PLANNED','IN_TRANSIT','RECEIVED','CANCELED'), 
    reason VARCHAR(500), 
    actor_id BIGINT, 
    source_updated_at DATETIME(6), 
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    PRIMARY KEY (id), 
    CONSTRAINT ck_rcpthist_expedite_reason CHECK (change_type <> 'EXPEDITED' OR (reason IS NOT NULL AND reason <> '')), 
    CONSTRAINT fk_rcpthist_receipt FOREIGN KEY(receipt_id) REFERENCES receipts (id), 
    CONSTRAINT fk_rcpthist_actor FOREIGN KEY(actor_id) REFERENCES users (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_rcpthist_receipt_time ON receipt_history (receipt_id, created_at);

UPDATE alembic_version SET version_num='0002_supply' WHERE alembic_version.version_num = '0001_catalog';

-- Running upgrade 0002_supply -> 0003_orders_and_allocation

CREATE TABLE orders (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    order_number VARCHAR(64) NOT NULL, 
    customer_id BIGINT, 
    customer_name VARCHAR(255) NOT NULL, 
    priority ENUM('LOW','MED','HIGH') NOT NULL DEFAULT 'MED', 
    status ENUM('DRAFT','CONFIRMED','FULFILLING','SHIPPED','CANCELED') NOT NULL DEFAULT 'DRAFT', 
    requested_ship_date DATE, 
    preferred_location_id BIGINT, 
    confirmed_at DATETIME(6) COMMENT 'Rank key #2 (RULES 4.3); set once', 
    closed_at DATETIME(6) COMMENT 'When the order became SHIPPED or CANCELED', 
    cancel_reason VARCHAR(500), 
    promised_date DATE COMMENT 'Latest effective promise across open lines', 
    risk_score INTEGER NOT NULL DEFAULT '0', 
    open_exception_count INTEGER NOT NULL DEFAULT '0', 
    version INTEGER NOT NULL DEFAULT '1', 
    created_by BIGINT, 
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6), 
    PRIMARY KEY (id), 
    CONSTRAINT uq_orders_number UNIQUE (order_number), 
    CONSTRAINT ck_orders_confirmed_at CHECK (status NOT IN ('CONFIRMED', 'FULFILLING') OR confirmed_at IS NOT NULL), 
    CONSTRAINT ck_orders_closed_at CHECK ((status IN ('SHIPPED', 'CANCELED')) = (closed_at IS NOT NULL)), 
    CONSTRAINT fk_orders_customer FOREIGN KEY(customer_id) REFERENCES customers (id), 
    CONSTRAINT fk_orders_pref_location FOREIGN KEY(preferred_location_id) REFERENCES locations (id), 
    CONSTRAINT fk_orders_created_by FOREIGN KEY(created_by) REFERENCES users (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_orders_status_rank ON orders (status, priority, confirmed_at);

CREATE INDEX ix_orders_customer_name ON orders (customer_name);

CREATE INDEX ix_orders_promised_date ON orders (promised_date);

CREATE INDEX ix_orders_risk ON orders (risk_score);

CREATE INDEX ix_orders_requested ON orders (requested_ship_date);

CREATE INDEX ix_orders_created ON orders (created_at);

CREATE TABLE order_lines (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    order_id BIGINT NOT NULL, 
    line_no SMALLINT NOT NULL, 
    sku_id BIGINT NOT NULL, 
    qty INTEGER NOT NULL, 
    preferred_location_id BIGINT, 
    released_qty INTEGER NOT NULL DEFAULT '0', 
    shipped_qty INTEGER NOT NULL DEFAULT '0', 
    canceled_qty INTEGER NOT NULL DEFAULT '0', 
    open_qty INTEGER GENERATED ALWAYS AS (qty - released_qty - shipped_qty - canceled_qty) STORED, 
    planned_location_id BIGINT, 
    allocated_qty INTEGER NOT NULL DEFAULT '0', 
    pegged_qty INTEGER NOT NULL DEFAULT '0', 
    short_qty INTEGER NOT NULL DEFAULT '0', 
    backordered_qty INTEGER GENERATED ALWAYS AS (pegged_qty + short_qty) STORED, 
    promised_date DATE, 
    promise_basis ENUM('ON_HAND','INBOUND','ESTIMATED_LEAD_TIME','UNPROMISABLE'), 
    promise_reason VARCHAR(500), 
    plan_version BIGINT COMMENT 'skus.plan_version of the last change', 
    planned_at DATETIME(6), 
    override_date DATE, 
    override_reason VARCHAR(500), 
    override_by BIGINT, 
    override_at DATETIME(6), 
    effective_promised_date DATE GENERATED ALWAYS AS (COALESCE(override_date, promised_date)) STORED, 
    deleted_at DATETIME(6), 
    active_sku_id BIGINT GENERATED ALWAYS AS (IF(deleted_at IS NULL, sku_id, NULL)) STORED, 
    version INTEGER NOT NULL DEFAULT '1', 
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6), 
    PRIMARY KEY (id), 
    CONSTRAINT uq_lines_order_line_no UNIQUE (order_id, line_no), 
    CONSTRAINT uq_lines_order_active_sku UNIQUE (order_id, active_sku_id), 
    CONSTRAINT ck_lines_qty CHECK (qty > 0), 
    CONSTRAINT ck_lines_counters_nonneg CHECK (released_qty >= 0 AND shipped_qty >= 0 AND canceled_qty >= 0), 
    CONSTRAINT ck_lines_counters_le_qty CHECK (released_qty + shipped_qty + canceled_qty <= qty), 
    CONSTRAINT ck_lines_plan_nonneg CHECK (allocated_qty >= 0 AND pegged_qty >= 0 AND short_qty >= 0), 
    CONSTRAINT ck_lines_override_reason CHECK (override_date IS NULL OR (override_reason IS NOT NULL AND override_reason <> '')), 
    CONSTRAINT fk_lines_order FOREIGN KEY(order_id) REFERENCES orders (id) ON DELETE CASCADE, 
    CONSTRAINT fk_lines_sku FOREIGN KEY(sku_id) REFERENCES skus (id), 
    CONSTRAINT fk_lines_pref_location FOREIGN KEY(preferred_location_id) REFERENCES locations (id), 
    CONSTRAINT fk_lines_planned_location FOREIGN KEY(planned_location_id) REFERENCES locations (id), 
    CONSTRAINT fk_lines_override_by FOREIGN KEY(override_by) REFERENCES users (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_lines_sku_open ON order_lines (sku_id, open_qty);

CREATE INDEX ix_lines_planned_location ON order_lines (planned_location_id);

CREATE TABLE shipments (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    order_id BIGINT NOT NULL, 
    order_line_id BIGINT NOT NULL, 
    sku_id BIGINT NOT NULL, 
    location_id BIGINT NOT NULL, 
    qty INTEGER NOT NULL, 
    status ENUM('RELEASED','SHIPPED','CANCELED') NOT NULL DEFAULT 'RELEASED', 
    released_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    shipped_at DATETIME(6), 
    canceled_at DATETIME(6), 
    reason VARCHAR(500), 
    version INTEGER NOT NULL DEFAULT '1', 
    created_by BIGINT, 
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6), 
    PRIMARY KEY (id), 
    CONSTRAINT ck_ship_qty CHECK (qty > 0), 
    CONSTRAINT ck_ship_shipped_at CHECK ((status = 'SHIPPED') = (shipped_at IS NOT NULL)), 
    CONSTRAINT ck_ship_canceled_at CHECK ((status = 'CANCELED') = (canceled_at IS NOT NULL)), 
    CONSTRAINT fk_ship_order FOREIGN KEY(order_id) REFERENCES orders (id), 
    CONSTRAINT fk_ship_line FOREIGN KEY(order_line_id) REFERENCES order_lines (id), 
    CONSTRAINT fk_ship_sku FOREIGN KEY(sku_id) REFERENCES skus (id), 
    CONSTRAINT fk_ship_location FOREIGN KEY(location_id) REFERENCES locations (id), 
    CONSTRAINT fk_ship_created_by FOREIGN KEY(created_by) REFERENCES users (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_ship_sku_loc_status ON shipments (sku_id, location_id, status);

CREATE INDEX ix_ship_line ON shipments (order_line_id);

CREATE TABLE allocations (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    order_line_id BIGINT NOT NULL, 
    order_id BIGINT NOT NULL, 
    sku_id BIGINT NOT NULL, 
    location_id BIGINT NOT NULL, 
    source_type ENUM('ON_HAND','RECEIPT') NOT NULL, 
    receipt_id BIGINT, 
    source_key BIGINT GENERATED ALWAYS AS (IFNULL(receipt_id, 0)) STORED, 
    qty INTEGER NOT NULL, 
    available_date DATE NOT NULL COMMENT 'Local date at location_id', 
    plan_version BIGINT NOT NULL, 
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6), 
    PRIMARY KEY (id), 
    CONSTRAINT uq_alloc_line_source UNIQUE (order_line_id, source_key), 
    CONSTRAINT ck_alloc_qty CHECK (qty > 0), 
    CONSTRAINT ck_alloc_source_shape CHECK ((source_type = 'ON_HAND') = (receipt_id IS NULL)), 
    CONSTRAINT fk_alloc_line FOREIGN KEY(order_line_id) REFERENCES order_lines (id) ON DELETE CASCADE, 
    CONSTRAINT fk_alloc_order FOREIGN KEY(order_id) REFERENCES orders (id) ON DELETE CASCADE, 
    CONSTRAINT fk_alloc_sku FOREIGN KEY(sku_id) REFERENCES skus (id), 
    CONSTRAINT fk_alloc_location FOREIGN KEY(location_id) REFERENCES locations (id), 
    CONSTRAINT fk_alloc_receipt FOREIGN KEY(receipt_id) REFERENCES receipts (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_alloc_sku_loc_date ON allocations (sku_id, location_id, available_date);

CREATE INDEX ix_alloc_receipt ON allocations (receipt_id);

UPDATE alembic_version SET version_num='0003_orders_and_allocation' WHERE alembic_version.version_num = '0002_supply';

-- Running upgrade 0003_orders_and_allocation -> 0004_exceptions_audit_ai

CREATE TABLE exceptions (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    order_id BIGINT NOT NULL, 
    order_line_id BIGINT NOT NULL, 
    sku_id BIGINT NOT NULL, 
    type ENUM('UNPROMISABLE','INBOUND_CANCELED','HIGH_PRI_NOT_ON_HAND','LATE_VS_REQUESTED','INBOUND_DELAYED','RECEIPT_OVERDUE','PROMISE_SLIPPED','BACKORDERED','OVERRIDE_UNSUPPORTED') NOT NULL, 
    severity SMALLINT NOT NULL, 
    status ENUM('OPEN','ACKNOWLEDGED','RESOLVED') NOT NULL DEFAULT 'OPEN', 
    receipt_id BIGINT COMMENT 'The receipt this exception depends on, if any', 
    details JSON COMMENT 'Old and new promise, days late, alternative locations, ...', 
    first_detected_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    last_evaluated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    acknowledged_by BIGINT, 
    acknowledged_at DATETIME(6), 
    ack_note VARCHAR(500), 
    resolved_at DATETIME(6), 
    resolved_by ENUM('SYSTEM','USER'), 
    resolution ENUM('CONDITION_CLEARED','ORDER_CLOSED','LINE_CLOSED','SUPERSEDED','MANUAL'), 
    open_key VARCHAR(64) GENERATED ALWAYS AS (IF(status <> 'RESOLVED', CONCAT(order_line_id, ':', type), NULL)) STORED, 
    PRIMARY KEY (id), 
    CONSTRAINT uq_exc_open_key UNIQUE (open_key), 
    CONSTRAINT ck_exc_severity CHECK (severity BETWEEN 1 AND 5), 
    CONSTRAINT ck_exc_resolved_shape CHECK ((status = 'RESOLVED') = (resolved_at IS NOT NULL AND resolution IS NOT NULL)), 
    CONSTRAINT fk_exc_order FOREIGN KEY(order_id) REFERENCES orders (id), 
    CONSTRAINT fk_exc_line FOREIGN KEY(order_line_id) REFERENCES order_lines (id), 
    CONSTRAINT fk_exc_sku FOREIGN KEY(sku_id) REFERENCES skus (id), 
    CONSTRAINT fk_exc_receipt FOREIGN KEY(receipt_id) REFERENCES receipts (id), 
    CONSTRAINT fk_exc_ack_by FOREIGN KEY(acknowledged_by) REFERENCES users (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_exc_status_type ON exceptions (status, type);

CREATE INDEX ix_exc_order_status ON exceptions (order_id, status);

CREATE INDEX ix_exc_receipt ON exceptions (receipt_id);

CREATE TABLE audit_log (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    occurred_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    actor_type ENUM('USER','SYSTEM') NOT NULL, 
    actor_id BIGINT, 
    action VARCHAR(64) NOT NULL COMMENT 'e.g. ORDER_CONFIRMED, RECEIPT_EXPEDITED, PLAN_CHANGED', 
    entity_type VARCHAR(32) NOT NULL, 
    entity_id BIGINT NOT NULL, 
    order_id BIGINT, 
    sku_id BIGINT, 
    location_id BIGINT, 
    reason TEXT, 
    before_json JSON, 
    after_json JSON, 
    request_id CHAR(36) COMMENT 'Groups all rows written by one API call', 
    ai_interaction_id BIGINT, 
    PRIMARY KEY (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_audit_entity ON audit_log (entity_type, entity_id, occurred_at);

CREATE INDEX ix_audit_order ON audit_log (order_id, occurred_at);

CREATE INDEX ix_audit_sku ON audit_log (sku_id, location_id, occurred_at);

CREATE INDEX ix_audit_request ON audit_log (request_id);

CREATE TABLE idempotency_keys (
    user_id BIGINT NOT NULL, 
    idem_key VARCHAR(128) NOT NULL, 
    method VARCHAR(8) NOT NULL, 
    path VARCHAR(255) NOT NULL, 
    request_hash CHAR(64) NOT NULL, 
    state ENUM('IN_PROGRESS','COMPLETED') NOT NULL DEFAULT 'IN_PROGRESS', 
    response_status SMALLINT, 
    response_body JSON, 
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    expires_at DATETIME(6) NOT NULL, 
    PRIMARY KEY (user_id, idem_key), 
    CONSTRAINT fk_idem_user FOREIGN KEY(user_id) REFERENCES users (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_idem_expires ON idempotency_keys (expires_at);

CREATE TABLE ai_interactions (
    id BIGINT NOT NULL AUTO_INCREMENT, 
    feature ENUM('NOTE_TO_ACTIONS','EXCEPTION_SUMMARY','CUSTOMER_MESSAGE','SHORTAGE_INSIGHTS') NOT NULL, 
    user_id BIGINT NOT NULL, 
    order_id BIGINT COMMENT 'No FK: the log outlives deleted drafts', 
    input_text MEDIUMTEXT, 
    context_json JSON COMMENT 'Grounding data sent to the model', 
    prompt_version VARCHAR(32) NOT NULL, 
    model VARCHAR(64) NOT NULL, 
    prompt_text MEDIUMTEXT NOT NULL, 
    response_text MEDIUMTEXT, 
    proposal_json JSON COMMENT 'Validated, structured proposal', 
    entity_versions JSON COMMENT 'Version of each referenced entity; a mismatch on apply gives 409 proposal_stale', 
    status ENUM('GENERATED','FAILED','REJECTED','APPLIED') NOT NULL, 
    error_message TEXT, 
    input_tokens INTEGER, 
    output_tokens INTEGER, 
    latency_ms INTEGER, 
    decided_by BIGINT, 
    decided_at DATETIME(6), 
    apply_result JSON, 
    created_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6), 
    updated_at DATETIME(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6) ON UPDATE CURRENT_TIMESTAMP(6), 
    PRIMARY KEY (id), 
    CONSTRAINT ck_ai_decision_shape CHECK (status NOT IN ('REJECTED', 'APPLIED') OR (decided_by IS NOT NULL AND decided_at IS NOT NULL)), 
    CONSTRAINT fk_ai_user FOREIGN KEY(user_id) REFERENCES users (id), 
    CONSTRAINT fk_ai_decided_by FOREIGN KEY(decided_by) REFERENCES users (id)
)ENGINE=InnoDB CHARSET=utf8mb4 COLLATE utf8mb4_0900_ai_ci;

CREATE INDEX ix_ai_feature_time ON ai_interactions (feature, created_at);

CREATE INDEX ix_ai_order ON ai_interactions (order_id);

UPDATE alembic_version SET version_num='0004_exceptions_audit_ai' WHERE alembic_version.version_num = '0003_orders_and_allocation';

