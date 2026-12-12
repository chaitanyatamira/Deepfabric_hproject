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

### How to read these tables

Each table below starts with **what one row means**, then lists **every column**. Words used in the
"Type" column:

| Word | Meaning |
|---|---|
| **PK** (primary key) | The column that identifies the row. No two rows share it. |
| **FK → table** (foreign key) | Points to a row in another table, e.g. `sku_id` → `skus.id`. The database refuses an id that doesn't exist. |
| **UNIQUE** | No two rows may have the same value. |
| **NULL** | The column may be empty. If it isn't marked NULL, a value is required. |
| **ENUM(…)** | Only the listed values are allowed. |
| **generated** | Calculated by MySQL from other columns. Nothing writes it directly, so it can never be wrong. |
| **UTC time** | A `DATETIME(6)` stored in UTC (microsecond precision). |
| **date** | A calendar `DATE` in the location's own timezone. |
| `version` | Starts at 1 and goes up on every edit. An edit sent with an old version is refused with `409 stale_version`, so two people can't overwrite each other (RULES §10). |
| `created_at` / `updated_at` | UTC time the row was created / last changed. Filled in by MySQL. |

The tables are grouped the way data flows: **master data → supply → demand → plan → control**.

---

### Master data

#### 4.1 `users`: who can use the app

**One row = one person who can sign in.** The table exists so that every action records **who** did
it (RULES §10). Sign-in is a stub: the user sends a token, the backend hashes it with SHA-256 and
looks the hash up here.

| Column | Type | Meaning |
|---|---|---|
| `id` | PK | User number. Other tables store it as `actor_id`, `created_by`, `override_by`, `acknowledged_by`, `decided_by` |
| `username` | text, UNIQUE | Login name, e.g. `planner` |
| `display_name` | text | Name shown in the UI and audit log, e.g. `Demo Planner` |
| `role` | ENUM(`PLANNER`, `SUPPORT`, `ADMIN`) | The user's job. Stored, **not enforced yet** |
| `api_token_hash` | text, UNIQUE | SHA-256 of the sign-in token. The token itself is never stored |
| `is_active` | true/false | `false` blocks sign-in (401) without deleting the user, so their history stays linked |
| `created_at`, `updated_at` | UTC time | |

There is no `version`: the app has no screen that edits users. Actions the **system** takes by itself
(the hourly replan, the ETA feed) store an empty (`NULL`) actor instead of a user.

#### 4.2 `locations`: warehouses

**One row = one place that holds and ships stock** (warehouse, store or 3PL node).

| Column | Type | Meaning |
|---|---|---|
| `id` | PK | |
| `code` | text, UNIQUE | Short code, e.g. `MH-01`. Also the **last tie-breaker** when two locations are equally good (RULES §4.5) |
| `name` | text | e.g. `Pune DC (Chakan)` |
| `timezone` | text, NULL | e.g. `America/Chicago`. Decides what "today" means here and turns UTC times into local dates. Empty = `DEFAULT_TZ` (RULES §2, EC-A15/A16) |
| `handling_days` | number ≥ 0 | Days to pick and pack. Added to every promise from here (RULES §2.5) |
| `is_active` | true/false | The engine skips an inactive location, unless a line, order or customer explicitly prefers it (RULES §4.5) |
| `version`, `created_at`, `updated_at` | | |

#### 4.3 `customers`: optional customer records

**One row = one customer.** They exist mainly to hold a **preferred location**. Orders store the
customer's name themselves, so an order doesn't need a row here.

| Column | Type | Meaning |
|---|---|---|
| `id` | PK | |
| `name` | text, UNIQUE | Customer name |
| `preferred_location_id` | FK → locations, NULL | Where this customer's orders should ship from. The weakest preference: a line's preference beats the order's, which beats the customer's (RULES §4.5) |
| `version`, `created_at`, `updated_at` | | |

#### 4.4 `skus`: products

**One row = one product.** The row is also the **lock** that makes plan recalculations for one
product happen one at a time.

| Column | Type | Meaning |
|---|---|---|
| `id` | PK | |
| `sku_code` | text, UNIQUE | e.g. `BRK-100` |
| `name` | text | e.g. `Brake pad set, front` |
| `uom` | text, NULL | Unit of measure, e.g. `ea`. Display only; there is no unit conversion |
| `lead_time_days` | number, NULL | How long the supplier takes. Used to **estimate** a date when no stock or inbound covers an order. Empty = the line is `UNPROMISABLE` (RULES §4.6) |
| `is_active` | true/false | A label: inactive SKUs are hidden from the SKU list unless "Show inactive" is ticked. Open orders for it are still planned |
| `plan_version` | number | Goes up **only when a recalculation actually changed something**. If a rerun leaves it unchanged, the engine wrote nothing (EC-A11) |
| `planned_at` | UTC time, NULL | When the plan for this SKU last changed |
| `version`, `created_at`, `updated_at` | | |

**The lock:** before recalculating a SKU's plan, the app runs `SELECT … FROM skus WHERE id = ? FOR UPDATE`.
A second request for the same SKU waits until the first commits (RULES §4.8, EC-A03). When several
SKUs are involved, they are locked in ascending `id` order so two requests can't deadlock (EC-A17).

---

### Supply

#### 4.5 `inventory_balances`: stock on the shelf right now

**One row = how many units of one SKU are at one location.** The key is the pair
`(sku_id, location_id)`, so there is exactly one row per product per warehouse.

| Column | Type | Meaning |
|---|---|---|
| `sku_id` | PK part, FK → skus | |
| `location_id` | PK part, FK → locations | |
| `on_hand` | number, **≥ 0** | Units physically there (EC-P02) |
| `hard_reserved` | number, **≤ on_hand** | Units already released to a shipment and waiting for the truck. The engine never gives these to another order (EC-P03) |
| `free_on_hand` | generated | `on_hand − hard_reserved`: what the engine can allocate |
| `version`, `updated_at` | | |

`on_hand` is a running total of the ledger (next table). A consistency test checks that it always
equals the sum of the ledger rows.

#### 4.6 `inventory_ledger`: every change to stock, forever

**One row = one change to `on_hand`**: a receipt arriving, a shipment leaving, or a manual adjustment.
Rows are only ever added, never edited or deleted.

| Column | Type | Meaning |
|---|---|---|
| `id` | PK | |
| `sku_id`, `location_id` | FK | Which stock changed |
| `delta` | number | The change: `+120` received, `−5` cycle count |
| `on_hand_after` | number | Stock right after this change, for the running balance on the timeline |
| `source_type` | ENUM(`RECEIPT`, `SHIPMENT`, `ADJUSTMENT`) | What caused it |
| `source_id` | number, NULL | The receipt or shipment id. Empty for adjustments |
| `reason` | text, NULL | **Required for adjustments** (`ck_ledger_source_shape`, RULES §6, EC-P01) |
| `actor_id` | FK → users, NULL | Who did it |
| `request_id` | text, NULL | Groups everything one API call did |
| `created_at` | UTC time | |

**Why receiving twice can't double the stock:** `UNIQUE (source_type, source_id)` means one receipt
or one shipment can write only **one** ledger row. Even if two requests get past the app's checks at
the same moment, the database rejects the second (EC-R01, EC-R02, EC-O14).

#### 4.7 `receipts`: deliveries we're expecting

**One row = one inbound delivery** of one SKU to one location (a purchase order or transfer).

| Column | Type | Meaning |
|---|---|---|
| `id` | PK | |
| `receipt_number` | text, UNIQUE | e.g. `PO-O2S-3001` |
| `sku_id`, `location_id` | FK | What is coming and where. Can't be changed later: cancel and create a new receipt instead |
| `quantity` | number > 0 | Units expected |
| `status` | ENUM(`PLANNED`, `IN_TRANSIT`, `RECEIVED`, `CANCELED`) | Only `PLANNED` and `IN_TRANSIT` count as future supply (RULES §5) |
| `expected_arrival_time` | UTC time | When it should arrive now. The app turns it into a local date |
| `original_expected_arrival` | UTC time | The first arrival time, **never changed**. Arriving later than this = "delayed" (RULES §5.3, EC-R10) |
| `received_qty` | number > 0, NULL | Units actually received. May differ from `quantity` (EC-R06, EC-R07) |
| `received_at` | UTC time, NULL | When it was received |
| `canceled_at` | UTC time, NULL | When it was canceled |
| `cancel_reason` | text, NULL | Why |
| `source_updated_at` | UTC time, NULL | Time stamp of the last vendor ETA update. An older update arriving late is ignored (EC-R16) |
| `version` | | A stale edit gets 409 (EC-R15) |
| `created_by` | FK → users, NULL | |
| `created_at`, `updated_at` | | |

The database checks that `received_qty`/`received_at` are filled **only** when the status is
`RECEIVED` (`ck_receipts_received_shape`), and `canceled_at` only when it is `CANCELED`
(`ck_receipts_canceled_shape`), so a half-received or half-canceled row can't exist.

#### 4.8 `receipt_history`: every change to a receipt

**One row = one thing that happened to a receipt**: created, edited, expedited, status changed or
updated by the vendor feed. Only ever added to. It powers timeline entries like "PO-O2S-3001 slipped
Dec 13 → Dec 20".

| Column | Type | Meaning |
|---|---|---|
| `id` | PK | |
| `receipt_id` | FK → receipts | Which receipt |
| `change_type` | ENUM(`CREATED`, `EDITED`, `EXPEDITED`, `STATUS_CHANGED`, `EXTERNAL_UPDATE`) | What kind of change |
| `old_expected_arrival`, `new_expected_arrival` | UTC time, NULL | Arrival before and after |
| `old_quantity`, `new_quantity` | number, NULL | Quantity before and after |
| `old_status`, `new_status` | receipt status, NULL | Status before and after |
| `reason` | text, NULL | **Required for expedites** (`ck_rcpthist_expedite_reason`, RULES §8.1) |
| `actor_id` | FK → users, NULL | Who; empty for the vendor feed |
| `source_updated_at` | UTC time, NULL | The vendor's time stamp, for feed updates |
| `created_at` | UTC time | |

---

### Demand

#### 4.9 `orders`: customer orders (the header)

**One row = one customer order.** The products and quantities are in `order_lines`.

| Column | Type | Meaning |
|---|---|---|
| `id` | PK | |
| `order_number` | text, UNIQUE | e.g. `SO-1013`. A duplicate gets 409 (EC-O01) |
| `customer_id` | FK → customers, NULL | Optional link to a customer record |
| `customer_name` | text | Always filled, so an order works without a customer record |
| `priority` | ENUM(`LOW`, `MED`, `HIGH`), default `MED` | **First** rule for who gets scarce stock (RULES §4.3) |
| `status` | ENUM(`DRAFT`, `CONFIRMED`, `FULFILLING`, `SHIPPED`, `CANCELED`) | Where the order is in its life (RULES §7) |
| `requested_ship_date` | date, NULL | When the customer wants it. Empty = never "late" (EC-A13) |
| `preferred_location_id` | FK → locations, NULL | Order-level preference (beats the customer's, loses to a line's) |
| `confirmed_at` | UTC time, NULL | Set once when confirmed. **Second** rule for who gets stock: earlier confirmed goes first. Required while `CONFIRMED`/`FULFILLING` |
| `closed_at` | UTC time, NULL | Set when the order becomes `SHIPPED` or `CANCELED` (and only then) |
| `cancel_reason` | text, NULL | Why it was canceled |
| `promised_date` | date, NULL | The **latest** promise of its lines: the order is complete when everything has shipped |
| `risk_score` | number | Urgency for "sort by risk": worst exception severity × 10 + priority weight + days late (RULES §9) |
| `open_exception_count` | number | How many unresolved exceptions it has |
| `version` | | Order **and** line edits both check this one |
| `created_by` | FK → users, NULL | |
| `created_at`, `updated_at` | | |

`promised_date`, `risk_score` and `open_exception_count` are **copies** kept up to date by every plan
recalculation, so the orders list can sort and filter without joining other tables. They are never
the source of truth.

#### 4.10 `order_lines`: one product on an order

**One row = one product and quantity on an order.** This is the busiest table: it holds what the
customer asked for, what has happened so far, and the engine's plan.

**What was ordered**

| Column | Type | Meaning |
|---|---|---|
| `id` | PK | |
| `order_id` | FK → orders | Which order |
| `line_no` | number | 1, 2, 3… within the order. **Fourth** ranking rule |
| `sku_id` | FK → skus | Which product |
| `qty` | number > 0 | Units ordered (EC-O07) |
| `preferred_location_id` | FK → locations, NULL | The strongest location preference. Set by **Reassign location** (RULES §8.2) |

**What has happened**

| Column | Type | Meaning |
|---|---|---|
| `released_qty` | number | Released to a shipment, waiting for the truck |
| `shipped_qty` | number | Already shipped |
| `canceled_qty` | number | Canceled |
| `open_qty` | generated | `qty − released − shipped − canceled`: the units still to plan. **The only demand the engine works on** |

The database checks `released + shipped + canceled ≤ qty`, so nobody can release or ship more than
was ordered (EC-O06, EC-O15).

**The engine's plan** (written only by a plan recalculation)

| Column | Type | Meaning |
|---|---|---|
| `planned_location_id` | FK → locations, NULL | The one warehouse that will ship this line (RULES §4.5) |
| `allocated_qty` | number | Covered by stock **on the shelf**: can ship now |
| `pegged_qty` | number | Covered by an **inbound receipt** |
| `short_qty` | number | Covered by **nothing** within the planning horizon |
| `backordered_qty` | generated | `pegged + short`: not shippable today |
| `promised_date` | date, NULL | The date the engine calculated. Empty when it can't promise |
| `promise_basis` | ENUM(`ON_HAND`, `INBOUND`, `ESTIMATED_LEAD_TIME`, `UNPROMISABLE`), NULL | Where the date came from (RULES §4.6) |
| `promise_reason` | text, NULL | The sentence shown by **Why?**, e.g. "Waiting for inbound R-104 (IN_TRANSIT) arriving 2026-12-14 at MH-01" |
| `plan_version` | number, NULL | The SKU `plan_version` that last changed this line |
| `planned_at` | UTC time, NULL | When that happened |

For every open line, `allocated + pegged + short = open_qty`. This is checked by the engine's tests,
not the database, because a quantity edit and the recalculation after it run as separate statements.

**Planner override** (RULES §8.3)

| Column | Type | Meaning |
|---|---|---|
| `override_date` | date, NULL | A date the planner chose by hand |
| `override_reason` | text, NULL | **Required** whenever there is an override date |
| `override_by` | FK → users, NULL | Who set it |
| `override_at` | UTC time, NULL | When |
| `effective_promised_date` | generated | The override if there is one, otherwise the engine's date. Used for "late" checks and sorting (EC-P06) |

**Deleting and bookkeeping**

| Column | Type | Meaning |
|---|---|---|
| `deleted_at` | UTC time, NULL | Set when a line on a confirmed order is deleted. The row stays, with its history |
| `active_sku_id` | generated | `sku_id` while the line is active, empty once deleted |
| `version` | | |
| `created_at`, `updated_at` | | |

`UNIQUE (order_id, active_sku_id)` allows **one active line per product per order** (EC-O10), but a
deleted line doesn't count, so the product can be added again.

#### 4.11 `shipments`: units released and shipped

**One row = one quantity released from one line at one location.** Splitting a shipment (ship part
now, the rest later) creates more than one row for the same line (RULES §7.2, §8.4).

| Column | Type | Meaning |
|---|---|---|
| `id` | PK | Also the `source_id` of its ledger row, so shipping twice is a no-op (EC-O14) |
| `order_id`, `order_line_id` | FK | Which order and line |
| `sku_id`, `location_id` | FK | What leaves and from where |
| `qty` | number > 0 | Units |
| `status` | ENUM(`RELEASED`, `SHIPPED`, `CANCELED`) | Released = reserved, waiting for the truck |
| `released_at` | UTC time | When it was released |
| `shipped_at` | UTC time, NULL | Filled only when `SHIPPED` |
| `canceled_at` | UTC time, NULL | Filled only when `CANCELED`, e.g. the order was canceled (EC-O12) |
| `reason` | text, NULL | e.g. "customer wants partial now" |
| `version`, `created_by`, `created_at`, `updated_at` | | |

All `RELEASED` rows for a SKU and location add up to that balance's `hard_reserved`. A consistency
test checks this.

---

### Plan

#### 4.12 `allocations`: which supply covers which line (pegs)

**One row = "line L gets `qty` units from source S at location X, available on date D".** This is
the engine's output, written down (RULES §4.5, §4.8). A line covered by shelf stock and two receipts
has three rows.

| Column | Type | Meaning |
|---|---|---|
| `id` | PK | |
| `order_line_id`, `order_id` | FK | Which line (and its order, for quick lookups) |
| `sku_id`, `location_id` | FK | Which product, at which warehouse |
| `source_type` | ENUM(`ON_HAND`, `RECEIPT`) | From the shelf, or from an inbound receipt |
| `receipt_id` | FK → receipts, NULL | Required when `RECEIPT`, empty when `ON_HAND` (`ck_alloc_source_shape`) |
| `source_key` | generated | `receipt_id`, or `0` for shelf stock |
| `qty` | number > 0 | Units covered |
| `available_date` | date | When those units are available at the location. Used for ATP over time (RULES §4.7) |
| `plan_version` | number | Which recalculation wrote it |
| `created_at`, `updated_at` | | |

`UNIQUE (order_line_id, source_key)` means a line has at most **one** shelf row and **one** row per
receipt, so rerunning the engine can't create duplicates (EC-A11).

**Reproducible:** these rows can be rebuilt at any time from `inventory_balances`, `receipts`,
`orders` and `order_lines`. The engine compares its new plan with these rows and writes only the
differences (EC-A12). An index on `receipt_id` answers "which lines depend on PO-O2S-3001?" when a
receipt is delayed or canceled (EC-R09, EC-R14).

---

### Control

#### 4.13 `exceptions`: problems that need a planner

**One row = one problem on one order line**, e.g. "late versus requested date". The engine creates
and clears them on every recalculation (RULES §9).

| Column | Type | Meaning |
|---|---|---|
| `id` | PK | |
| `order_id`, `order_line_id`, `sku_id` | FK | Where the problem is |
| `type` | ENUM of 9 types | `UNPROMISABLE`, `INBOUND_CANCELED`, `HIGH_PRI_NOT_ON_HAND`, `LATE_VS_REQUESTED`, `INBOUND_DELAYED`, `RECEIPT_OVERDUE`, `PROMISE_SLIPPED`, `BACKORDERED`, `OVERRIDE_UNSUPPORTED` |
| `severity` | 1–5 | How serious. 5 = cannot promise or inbound canceled |
| `status` | ENUM(`OPEN`, `ACKNOWLEDGED`, `RESOLVED`) | `OPEN → ACKNOWLEDGED → RESOLVED` |
| `receipt_id` | FK → receipts, NULL | The receipt the problem depends on, for the "waiting on a delayed or canceled receipt" filter |
| `details` | JSON, NULL | Extra facts: old and new promise, days late, other locations that have stock (EC-A07) |
| `first_detected_at` | UTC time | When the problem appeared |
| `last_evaluated_at` | UTC time | When the engine last confirmed it still holds |
| `acknowledged_by`, `acknowledged_at`, `ack_note` | NULL | Who acknowledged it, when, and their note ("chasing carrier") |
| `resolved_at` | UTC time, NULL | When it ended. Filled together with `resolution` exactly when `RESOLVED` (`ck_exc_resolved_shape`) |
| `resolved_by` | ENUM(`SYSTEM`, `USER`), NULL | Cleared by itself, or closed by a planner |
| `resolution` | ENUM, NULL | Why it ended: `CONDITION_CLEARED`, `ORDER_CLOSED`, `LINE_CLOSED`, `SUPERSEDED` (a newer slip replaced it) or `MANUAL` |
| `open_key` | generated, UNIQUE | `"line_id:type"` while not resolved, empty once resolved |

**One open problem per line and type:** because `open_key` is unique while a row is unresolved, the
database allows only one unresolved `BACKORDERED` per line (EC-X03). Resolved rows have an empty
`open_key`, so any number of them stay as history, and if the problem comes back a **new** row is
created (EC-X02).

#### 4.14 `audit_log`: who did what, and when

**One row = one thing that happened**: a user action, a status change, a planner action, an engine
plan change, an exception change or an applied AI proposal. Rows are only ever added.

| Column | Type | Meaning |
|---|---|---|
| `id` | PK | |
| `occurred_at` | UTC time | When |
| `actor_type` | ENUM(`USER`, `SYSTEM`) | A person, or the system by itself |
| `actor_id` | number, NULL | The user, when `USER` |
| `action` | text | e.g. `ORDER_CONFIRMED`, `RECEIPT_EXPEDITED`, `PLAN_CHANGED`, `EXCEPTION_OPENED` |
| `entity_type`, `entity_id` | text, number | The thing that changed, e.g. `receipt` 7 |
| `order_id`, `sku_id`, `location_id` | number, NULL | Extra links so the order page and SKU timeline can find the row quickly |
| `reason` | text, NULL | The planner's reason |
| `before_json`, `after_json` | JSON, NULL | The record before and after the change |
| `request_id` | text, NULL | Groups everything one API call did. A receipt delay writes the receipt edit, the plan changes and the new exceptions with the same `request_id` |
| `ai_interaction_id` | number, NULL | Set when the action came from an applied AI proposal (RULES §11) |

There are **no foreign keys on purpose**: audit rows must outlive anything they mention (for example a
deleted draft order) and must never stop a delete.

#### 4.15 `idempotency_keys`: stop a retried request from running twice

**One row = one request the server has seen**, identified by the `Idempotency-Key` header the
client sends. If the same request arrives again (a double click, a network retry), the server
replays the stored answer instead of creating a second order or receipt (RULES §10, EC-R18).

| Column | Type | Meaning |
|---|---|---|
| `user_id` | PK part, FK → users | Whose request |
| `idem_key` | PK part, text | The key the client sent |
| `method`, `path` | text | e.g. `POST` `/api/v1/orders` |
| `request_hash` | text | SHA-256 of the request body. The same key with a **different** body gets `422 idempotency_key_reused` |
| `state` | ENUM(`IN_PROGRESS`, `COMPLETED`) | A duplicate while the first is still running gets `409 idempotency_in_progress` |
| `response_status`, `response_body` | number, JSON, NULL | The stored answer that gets replayed |
| `created_at` | UTC time | |
| `expires_at` | UTC time | 24 hours later; old keys can be purged |

#### 4.16 `ai_interactions`: every AI call

**One row = one call to the AI model**, with everything needed to explain or reproduce it, plus what
the user decided (RULES §11).

| Column | Type | Meaning |
|---|---|---|
| `id` | PK | |
| `feature` | ENUM(`NOTE_TO_ACTIONS`, `EXCEPTION_SUMMARY`, `CUSTOMER_MESSAGE`, `SHORTAGE_INSIGHTS`) | Which AI feature. The last two are reserved for features not built yet |
| `user_id` | FK → users | Who asked |
| `order_id` | FK → orders, NULL | The order, for exception summaries |
| `input_text` | text, NULL | The planner's note, as typed |
| `context_json` | JSON, NULL | The facts from the database that were sent to the model |
| `prompt_version` | text | e.g. `note-v1`, so a change to a prompt is traceable |
| `model` | text | Which model answered |
| `prompt_text` | text | The exact prompt sent |
| `response_text` | text, NULL | The model's raw answer |
| `proposal_json` | JSON, NULL | The checked, structured proposal shown to the user |
| `entity_versions` | JSON, NULL | The `version` of every receipt and order the proposal touches. If any changed before apply: `409 proposal_stale` (EC-AI01) |
| `status` | ENUM(`GENERATED`, `FAILED`, `REJECTED`, `APPLIED`) | `FAILED` = unusable answer, saved with the error (EC-AI04) |
| `error_message` | text, NULL | What went wrong |
| `input_tokens`, `output_tokens`, `latency_ms` | number, NULL | Cost and speed |
| `decided_by`, `decided_at` | NULL | Who applied or rejected it, and when. **Required** once it is `APPLIED` or `REJECTED` |
| `apply_result` | JSON, NULL | What applying it did. Applying again returns this instead of running twice (EC-AI05) |
| `created_at`, `updated_at` | | |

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
