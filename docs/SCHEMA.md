# MySQL Schema

This document describes the database schema and explains how each table supports the rules in
[RULES.md](../RULES.md). The DDL comes from the Alembic migrations in
[backend/migrations/versions/](../backend/migrations/versions/).
[schema.sql](schema.sql) is the rendered output, kept for reading only.

**Requires MySQL 8.0.16 or later.** Older versions parse CHECK constraints but don't enforce them.

---

## 1. Conventions

| Convention | Why |
|---|---|
| InnoDB, `utf8mb4`, `utf8mb4_0900_ai_ci` | Row locks, foreign keys and transactions are required by the locking design. |
| `BIGINT` auto-increment `id` | Simple, sortable surrogate keys. Business codes (`sku_code`, `order_number`, `receipt_number`) are separate `UNIQUE` columns. |
| All `DATETIME(6)` values are **UTC** | Every connection runs `SET time_zone = '+00:00'`, so `CURRENT_TIMESTAMP` defaults are UTC too. Conversion to local time happens only in the app (RULES §2). |
| Business dates are `DATE` | Promised, requested and available dates are calendar dates in the location's timezone. |
| `version INT` on mutable rows | Optimistic locking. Writes use `UPDATE … WHERE id = ? AND version = ?`, and 0 rows updated means 409 (RULES §10). |
| Quantities are `INT` with CHECKs | There are no fractional units, and the database rejects negative stock and over-fulfillment. |
| Named constraints (`fk_`, `uq_`, `ck_`, `ix_`) | MySQL CHECK names must be unique per schema, and named constraints give readable errors that the API maps to 409 or 422. |
| No deletes on supply or confirmed demand | Receipts are canceled, confirmed lines are soft-deleted, and orders are canceled. Only `DRAFT` orders are ever hard-deleted. |

---

## 2. Relationships

```
users ─┬─< (created_by / actor_id / override_by / acknowledged_by …)
       ├─< idempotency_keys
       └─< ai_interactions

locations ─┬─< inventory_balances >─┬─ skus
           ├─< receipts >───────────┤
           ├─< inventory_ledger >───┤
           └─ customers.preferred   │
                                    │
customers ─< orders ─< order_lines >┘
                  │        │
                  │        ├─< allocations >── receipts (nullable: on-hand pegs have none)
                  │        ├─< shipments
                  │        └─< exceptions >── receipts (nullable)
                  └─< (allocations, shipments, exceptions also carry order_id)

receipts ─< receipt_history

audit_log            (no FKs: append-only, outlives everything)
```

---

## 3. Migrations

| Revision | Tables | Purpose |
|---|---|---|
| `0001_catalog` | users, locations, customers, skus | Master data |
| `0002_supply` | inventory_balances, inventory_ledger, receipts, receipt_history | Supply side |
| `0003_orders_and_allocation` | orders, order_lines, shipments, allocations | Demand side and the engine's output |
| `0004_exceptions_audit_ai` | exceptions, audit_log, idempotency_keys, ai_interactions | Operations and traceability |

**Approach:**

- Migrations are written by hand with Alembic operations; there is no autogenerate. This lets them
  read like a spec and use MySQL features directly: generated columns, CHECKs and ENUMs.
- Each migration contains its own helpers and **never imports app code**, so later model changes
  can't break old revisions.
- MySQL DDL commits automatically and can't be rolled back. Small revisions with
  `transaction_per_migration=True` keep `alembic_version` accurate if a step fails.
- Every revision has a matching `downgrade()`.
- Schema changes after this point are **new revisions**. Revisions that have been applied are never edited.

**Commands** (from `backend/`):

```bash
pip install -r requirements.txt
export DATABASE_URL="mysql+pymysql://tower:tower@127.0.0.1:3306/control_tower"
alembic upgrade head            # apply
alembic downgrade base          # tear down
alembic upgrade head --sql      # print the DDL without a database
```

---

## 4. Tables

The tables below list the columns that carry a rule. Every column, with its type, is in
[schema.sql](schema.sql). Most tables also have an `id` primary key plus `created_at` and `updated_at`
(UTC). The exceptions:

| Table | Key | Timestamps |
|---|---|---|
| `inventory_balances` | `(sku_id, location_id)` | `updated_at` only |
| `idempotency_keys` | `(user_id, idem_key)` | `created_at`, `expires_at` |
| `inventory_ledger`, `receipt_history` | `id` | `created_at` only (append-only) |
| `audit_log` | `id` | `occurred_at` only (append-only) |
| `exceptions` | `id` | `first_detected_at`, `last_evaluated_at`, `acknowledged_at`, `resolved_at` |

### 4.1 `users`
The stub auth table. The table exists so that every audit row, ledger row, override and AI decision
records **who** did it. Supports RULES §10 (actor).

| Column | Rule |
|---|---|
| `id` | Referenced as `actor_id`, `created_by`, `override_by`, `acknowledged_by`, `decided_by` and more |
| `username` UNIQUE | Login name, e.g. `planner` |
| `display_name` | Name shown in the UI and audit log |
| `role` ENUM(`PLANNER`,`SUPPORT`,`ADMIN`) | Stored, not enforced yet (stub auth) |
| `api_token_hash` UNIQUE | sha256 of the bearer token. A request's token is hashed and looked up here; the token itself is never stored. |
| `is_active` | `false` blocks sign-in (401) without deleting the user, so their history stays linked |
| `created_at`, `updated_at` | UTC |

There is no `version` column: the app has no screen that edits users.
System actions (the hourly replan, the ETA feed) record `NULL` as the actor instead of a user.

### 4.2 `locations`
Warehouses, stores and 3PL nodes.

| Column | Rule |
|---|---|
| `code` UNIQUE | Final location tie-breaker (RULES §4.5) |
| `timezone` NULL | NULL means `DEFAULT_TZ`. Used for "today" and local dates (RULES §2, EC-A15/A16). |
| `handling_days` ≥ 0 | Promise = availability date + handling days (RULES §2.5) |
| `is_active` | Inactive locations are excluded from the allowed locations |

### 4.3 `customers`
Optional customer records. They exist mainly to carry `preferred_location_id`, the lowest-precedence
location preference (line > order > customer, RULES §4.5). Orders also store `customer_name` directly,
so an order doesn't need a customer record.

### 4.4 `skus`
Products, plus the **per-SKU engine lock**.

| Column | Rule |
|---|---|
| `lead_time_days` NULL | Gives an estimated promise for short qty. NULL means `UNPROMISABLE` (RULES §4.6). |
| `plan_version` | Increases **only when a recompute changes something**. If two runs leave it the same, the engine is idempotent (EC-A11). |
| row itself | `SELECT … FOR UPDATE` on this row makes recomputes for one SKU run one at a time (RULES §4.8, EC-A03). Multiple SKUs are locked in ascending `id` order (EC-A17). |

### 4.5 `inventory_balances`
Current stock, one row per `(sku_id, location_id)` (composite primary key).

| Column | Rule |
|---|---|
| `on_hand` | Physical units. `CHECK ≥ 0` (EC-P02). |
| `hard_reserved` | Units released to shipments. `CHECK ≤ on_hand` blocks adjustments below released units at the database level (EC-P03). |
| `free_on_hand` (virtual) | `on_hand − hard_reserved`: the on-hand supply bucket the engine uses (RULES §4.2) |

This is a **cache of the ledger**: `on_hand` always equals the sum of ledger deltas for its key.
A consistency test checks this. It is only ever changed in the same transaction as a ledger insert
or a shipment change.

### 4.6 `inventory_ledger`
An append-only record of every change to `on_hand`: receipts, shipments and manual adjustments.

- **`UNIQUE (source_type, source_id)`** is the idempotency backstop. A receipt or shipment can
  write a ledger row only once, even if two requests get past the application checks (EC-R01,
  EC-R02, EC-O14).
- Adjustments have `source_id = NULL`, which MySQL allows many times. They are deduplicated by
  `Idempotency-Key` instead.
- `ck_ledger_source_shape` requires a **reason** on every adjustment (RULES §6, EC-P01).
- `on_hand_after` lets the timeline show a running balance without recalculating it.

### 4.7 `receipts`
Inbound supply (RULES §5).

| Column | Rule |
|---|---|
| `status` ENUM | `PLANNED / IN_TRANSIT / RECEIVED / CANCELED`. The app enforces the transition graph. |
| `expected_arrival_time` | UTC. Converted to the local available date by the app. |
| `original_expected_arrival` | Set once at creation. It is the baseline for "delayed" (RULES §5.3, EC-R10). |
| `received_qty`, `received_at` | `ck_receipts_received_shape`: present **if and only if** status is `RECEIVED`, so a half-received row can't exist. `received_qty > 0` (EC-R07). |
| `canceled_at` | Present if and only if status is `CANCELED` |
| `source_updated_at` | Updates from external feeds with an older timestamp are ignored (EC-R16) |
| `version` | Stale edits get 409 (EC-R15) |

Indexes: `(sku_id, status, expected_arrival_time)` is the engine's open-receipt query, and
`(status, expected_arrival_time)` is the overdue scan.

### 4.8 `receipt_history`
One row for every create, edit, expedite, status change and external update. It drives the
"R-104 slipped Oct 12 → Oct 17" timeline events and is the evidence behind `INBOUND_DELAYED`.
`ck_rcpthist_expedite_reason` requires a reason on expedites (RULES §8.1).

### 4.9 `orders`
Order headers (RULES §7).

| Column | Rule |
|---|---|
| `order_number` UNIQUE | EC-O01 |
| `priority` ENUM(`LOW`,`MED`,`HIGH`) | Rank key #1. MySQL sorts ENUMs by declaration index, so `ORDER BY priority DESC` puts HIGH first. |
| `confirmed_at` | Rank key #2. Set once at confirm. A CHECK requires it in `CONFIRMED`/`FULFILLING`. |
| `closed_at` | Present if and only if `SHIPPED`/`CANCELED` (CHECK) |
| `preferred_location_id` | Order-level preference |
| `promised_date`, `risk_score`, `open_exception_count` | **Denormalized** by each recompute so the orders list can sort and filter by earliest promise or highest risk without joins (assignment §7). They are always derivable, never the source of truth. |

Indexes support search and filters: `customer_name`, `(status, priority, confirmed_at)`, `promised_date`,
`risk_score`, `requested_ship_date`, `created_at`.

### 4.10 `order_lines`
The busiest table. It holds demand, fulfillment counters, engine output and overrides.

**Demand and fulfillment**

| Column | Rule |
|---|---|
| `qty > 0` | EC-O07 |
| `released_qty`, `shipped_qty`, `canceled_qty` | CHECK that their sum ≤ `qty`, so over-release or over-ship is impossible (EC-O06, EC-O15) |
| `open_qty` (stored, generated) | `qty − released − shipped − canceled`. This is the demand the engine allocates (RULES §1). Indexed with `sku_id` for the engine snapshot. |
| `preferred_location_id` | Line-level preference, the highest precedence. Set by "reassign" (RULES §8.2). |

**Engine output** (overwritten only by recompute)

| Column | Rule |
|---|---|
| `planned_location_id` | The one location serving the line (RULES §4.5) |
| `allocated_qty`, `pegged_qty`, `short_qty` | RULES §3 split |
| `backordered_qty` (generated) | `pegged + short` |
| `promised_date`, `promise_basis`, `promise_reason` | RULES §4.6 |
| `plan_version` | The SKU plan version that last changed this line |

**Override**: `override_date`, `override_reason`, `override_by`, `override_at`. A CHECK requires a
reason whenever there's a date. `effective_promised_date` (generated) = `COALESCE(override, computed)`,
and is used by `LATE_VS_REQUESTED` and sorting (RULES §8.3, EC-P06).

**Soft delete**: `deleted_at` + `active_sku_id` (generated, NULL once deleted) + `UNIQUE (order_id,
active_sku_id)`. This gives one active line per SKU per order (EC-O10). A deleted line keeps its
history, and the SKU can be added back.

The invariant `allocated + pegged + short = open_qty` is **not** a CHECK. A quantity edit and the
recompute that follows it happen in separate statements within one transaction, so a per-statement
CHECK would fail in between. Engine unit tests enforce it instead.

### 4.11 `shipments`
Releases and split shipments (RULES §7.2, §8.4). One row = one quantity released from one line at
one location.

- `RELEASED` rows add up to `inventory_balances.hard_reserved` for their SKU and location. A
  consistency test checks this.
- `ship` moves the row to `SHIPPED` and writes a ledger row keyed by `shipment.id`, so shipping twice
  is a no-op (EC-O14).
- Canceling an order cancels its `RELEASED` shipments and lowers `hard_reserved` (EC-O12).
- CHECKs tie `shipped_at` and `canceled_at` to the status.

### 4.12 `allocations`
**Pegs: the engine's materialized output** (RULES §4.5, §4.8). Each row says that line L is covered
by `qty` units from source S at location X, available on date D.

| Column | Rule |
|---|---|
| `source_type` + `receipt_id` | `ON_HAND` has no receipt. `RECEIPT` must have one (`ck_alloc_source_shape`). |
| `source_key` (generated) | `IFNULL(receipt_id, 0)`, so `UNIQUE (order_line_id, source_key)` works. A line has at most one on-hand peg and one peg per receipt, so a rerun can't create duplicates. |
| `available_date` | Local date. With `ix_alloc_sku_loc_date` it is the basis for time-phased ATP (RULES §4.7) and the SKU timeline. |
| `plan_version` | Which recompute wrote this peg |

**Reproducible derivation strategy:** the rows can be rebuilt at any time from `inventory_balances`,
`receipts`, `order_lines` and `orders`. The engine diffs against the current rows and writes only
the differences (RULES §4.8, EC-A11, EC-A12). `ix_alloc_receipt` answers "which lines depend on
R-104?" for delays and cancels (EC-R09, EC-R14).

### 4.13 `exceptions`
The exceptions queue (RULES §9). Derived by recompute, with a lifecycle of its own.

| Column | Rule |
|---|---|
| `type`, `severity` | The 9 exception types and severities 1–5 |
| `status` | `OPEN → ACKNOWLEDGED → RESOLVED` |
| `receipt_id` | The receipt this exception depends on, for the "relies on a delayed or canceled receipt" filter |
| `details` JSON | Old and new promise, days late, alternative locations (EC-A07) |
| `resolved_by`, `resolution` | `SYSTEM`/`USER`. `CONDITION_CLEARED`, `ORDER_CLOSED`, `LINE_CLOSED`, `SUPERSEDED` or `MANUAL`. |
| **`open_key`** (generated) + UNIQUE | `"line_id:type"` while unresolved, NULL once resolved. The database allows only **one unresolved row per line and type** (EC-X03), and keeps any number of resolved rows as history (EC-X02). A new `PROMISE_SLIPPED` first resolves the old one as `SUPERSEDED` (EC-X04). |

### 4.14 `audit_log`
An append-only log of every user action, state transition, planner action, engine plan change and
AI apply.

- **No foreign keys**, on purpose. Audit rows must outlive deleted drafts and must never block a
  delete.
- `before_json` / `after_json` record the full change. `reason` holds the planner's reason.
- `request_id` groups everything one API call did. For example, a receipt delay writes the receipt
  edit, N plan changes and M exceptions, all with the same `request_id`.
- `ai_interaction_id` links an applied AI proposal to the actions it caused (RULES §11).
- Indexes support the order timeline (`order_id`), the SKU timeline (`sku_id, location_id`) and the
  entity history.

### 4.15 `idempotency_keys`
Deduplicates POST requests (RULES §10, EC-R18).

- The primary key is `(user_id, idem_key)`.
- Flow: claim the key as `IN_PROGRESS` in a short transaction of its own, then do the work, then
  store `response_status` and `response_body` as `COMPLETED`.
- A duplicate request while the first is in progress gets **409**. A duplicate after completion with
  the same `request_hash` gets the **stored response replayed**. A different body gets **422**.
- `expires_at` (24 h) plus its index allow a periodic purge.

### 4.16 `ai_interactions`
The full trail for every AI call (RULES §11).

| Column | Rule |
|---|---|
| `input_text`, `context_json`, `prompt_text`, `prompt_version`, `model` | Exactly what was sent, so any output can be explained or reproduced |
| `response_text`, `proposal_json` | Raw model output and the validated, structured proposal. Malformed output is stored as `FAILED` with `error_message` (EC-AI04). |
| `entity_versions` | Version of every entity the proposal touches. A mismatch on apply gives `409 proposal_stale` (EC-AI01). |
| `status` | `GENERATED → APPLIED / REJECTED`, or `FAILED`. Apply runs `UPDATE … WHERE status = 'GENERATED'`, so applying twice is a no-op (EC-AI05). A CHECK requires `decided_by`/`decided_at` once the user has decided. |
| `apply_result` | What the action endpoints returned |
| tokens, latency | Cost and performance reporting |

---

## 5. What the database enforces vs what the app enforces

| Guarantee | Database | App |
|---|---|---|
| No negative stock; can't adjust below released units | CHECK | also validated for clean 422s |
| Receipt or shipment counted in on-hand at most once | UNIQUE on ledger | row lock + status check |
| Can't release or ship more than ordered | CHECK on line counters | validated against `allocated_qty` |
| Receipt and shipment field shapes match status | CHECKs | transition graph |
| One active line per SKU per order | UNIQUE on generated column | |
| One unresolved exception per line and type | UNIQUE on generated column | |
| No duplicate pegs | UNIQUE on generated column | diff writer |
| Override always has a reason; adjustment always has a reason | CHECK | |
| State-machine transitions | | service layer |
| `allocated + pegged + short = open_qty` | | engine unit tests |
| `on_hand = Σ ledger`; `hard_reserved = Σ RELEASED shipments` | | consistency tests |
| Optimistic locking | `version` columns | `WHERE version = ?` |

---

## 6. Not included yet

- `customer_messages`: for AI feature #2 (stretch). It will be added as `0005_customer_messages` if built.
- Partitioning or archiving for `audit_log` and `inventory_ledger`: not needed at assignment scale.
