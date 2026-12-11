# Business Rules: Order Promising & Inventory Control Tower

This document is the source of truth for how the system allocates supply, promises dates,
handles receipts and moves orders through their lifecycle. Code and tests must match it. If
they disagree, either the code is wrong or this document needs a change in the same commit.

Edge cases are numbered (`EC-xx`) so tests can cite them, e.g. `test_ec_r03_receive_canceled_receipt`.

---

## 1. Glossary

| Term | Meaning |
|---|---|
| **On-hand** | Physical units at a location (`inventory_balances.on_hand`). |
| **Hard reservation** | On-hand units released to a shipment (`RELEASED`). The engine never reassigns them. |
| **Soft allocation** | A unit of supply assigned to a line by the engine. It is recomputed on every run. |
| **Open receipt** | A receipt in `PLANNED` or `IN_TRANSIT`. Only open receipts count as future supply. |
| **Peg** | One allocation row linking a line to a supply source (on-hand at a location, or one receipt). |
| **Open qty** (line) | `qty − released_qty − shipped_qty − canceled_qty`. This is the only demand the engine allocates. |
| **Rank** | The position of a line in the demand order (see §4.3). |
| **Recompute** | One run of the allocation engine for one SKU (see §4). |

---

## 2. Time and dates

1. **Promised dates are calendar dates** (`DATE`), in the timezone of the line's planned location.
2. **Receipt arrival times are stored as UTC `DATETIME`.** A receipt's *available date* is the
   local date of `expected_arrival_time` in its location's timezone.
3. **"Today" is per location**, computed from the injected clock and the location's timezone.
   The engine never reads the system clock directly.
4. A location without a timezone uses the app default `DEFAULT_TZ` (default `UTC`).
5. **Handling time:** promised date = availability date + `locations.handling_days` (default `0`).
   These are calendar days. There is no weekend or holiday calendar.
6. **Effective arrival date** of an open receipt = `max(available_date, today_at_location)`.
   An overdue receipt is never treated as already on hand.
7. **Planning horizon:** `ATP_HORIZON_DAYS` (default `90`). Receipts with an effective date past the
   horizon are ignored.

---

## 3. Quantities

All quantities are non-negative integers. There is no unit-of-measure conversion.

For each line the engine produces:

| Field | Definition |
|---|---|
| `allocated_qty` | Open qty covered by **on-hand** stock (it can ship now). |
| `pegged_qty` | Open qty covered by **open receipts**. |
| `short_qty` | Open qty with **no supply** within the horizon. |
| `backordered_qty` | `pegged_qty + short_qty`, meaning "not shippable today". |

Invariant: `allocated_qty + pegged_qty + short_qty == open_qty`.

---

## 4. Allocation engine

### 4.1 Shape

```
plan = allocate(snapshot, locations, now, config)   # pure function: no I/O; `now` is passed in, never read
```

- **Scope:** one SKU across **all** locations.
- **Deterministic:** the same snapshot always gives the same plan. All sorting has a full tie-break,
  and output rows are emitted in a stable order.
- **Reproducible:** the snapshot is read entirely from persisted tables, so any plan can be rebuilt
  from the database.

### 4.2 Inputs (snapshot)

- For each location: `on_hand − hard_reserved`, which is the free on-hand.
- Open receipts for the SKU, each with its effective arrival date.
- Open demand: lines with `open_qty > 0` on orders in `CONFIRMED` or `FULFILLING`.
- Location preferences, from line, order and customer.

`DRAFT`, `SHIPPED` and `CANCELED` orders contribute no demand.

### 4.3 Demand ranking (tie-breaker)

Lines are processed in this order:

1. `priority` DESC (`HIGH` > `MED` > `LOW`)
2. `orders.confirmed_at` ASC
3. `orders.order_number` ASC
4. `order_lines.line_no` ASC

**Decisions:**

- We rank by `confirmed_at`, not `created_at`, so a draft left sitting does not jump the queue.
- Priority **can** take soft allocations from earlier, lower-priority orders. Hard reservations are
  never taken. Any promise that moves later raises `PROMISE_SLIPPED` (§9), so a change is never silent.
- A quantity **increase** keeps the line's existing rank. A **new line** added to a confirmed order
  takes the order's rank. Known tradeoff: someone could add to an old order to get its place in the queue.
- A priority change re-ranks the order immediately. `confirmed_at` does not change.

### 4.4 Supply buckets

For each location, buckets are sorted by:

1. available date ASC
2. on-hand before receipts
3. `receipt_number` ASC

### 4.5 Algorithm

For each demand line, in rank order:

1. **Allowed locations:** if a preferred location exists, only that one. Precedence is
   line > order > customer. A preferred location is used even if it is inactive. Otherwise all
   active locations. If there are none, the line has no planned location and is fully short.
2. **Simulate** each allowed location: consume its buckets earliest-first and record
   (a) whether the full open qty is covered within the horizon, and (b) the date the last unit is covered.
3. **Choose a location:**
   - If at least one location covers the full qty: earliest cover date, then most on-hand used
     (fewest receipt dependencies), then `location.code` ASC.
   - If none covers it fully: greatest covered qty, then earliest date for the covered part,
     then `location.code` ASC.
4. **Commit** the consumption at the chosen location and write pegs.
5. The uncovered remainder is `short_qty`.

**One line is served from one location.** The engine never splits a line across locations. A planner
can split the line (§8.4) or reassign it (§8.2).

### 4.6 Promise date and reason

| Situation | `promised_date` | `promise_basis` |
|---|---|---|
| Fully covered | `max(peg.available_date) + handling_days` | `ON_HAND` or `INBOUND` |
| Short, SKU has `lead_time_days` | `max(today + lead_time_days, latest peg date) + handling_days` | `ESTIMATED_LEAD_TIME` |
| Short, no lead time | `NULL` | `UNPROMISABLE` |
| Planner override exists | The computed date is still stored. The override is shown alongside (§8.3). | unchanged |

The **reason** is built from the peg that sets the date:

- `Ready from on-hand at NJ-01`
- `Waiting for inbound R-104 (IN_TRANSIT) arriving 2026-12-14 at NJ-01`
- `18 units have no supply; estimated from 14-day lead time`
- `18 units have no supply and SKU has no lead time; cannot promise`

### 4.7 ATP

`ATP(sku, location, d)` = free on-hand + Σ open receipts with effective date ≤ d − Σ soft pegs with
available date ≤ d.

Because pegs only consume existing buckets, ATP is never negative and never decreases over time.
**ATP is what a new, lowest-ranked demand could get.** A new HIGH order may get more, because it
can take supply from lower-priority orders.

### 4.8 Persistence and idempotency

Each recompute runs **inside the transaction of the change that caused it**:

1. Lock the SKU: `SELECT … FROM skus WHERE id = ? FOR UPDATE`.
2. Read the snapshot and run `allocate()`.
3. **Diff** the new plan against the stored `allocations` and line plan fields. Write only the differences.
4. If the diff is non-empty: bump `skus.plan_version`, write audit events, and update exceptions (§9).
5. If the diff is empty: **write nothing**. `plan_version` stays the same.

Rules that follow from this:

- Allocations are never adjusted in place with `+= / −=`. The set is always replaced as a whole,
  so nothing can be applied twice.
- A change touching several SKUs locks them in **ascending `sku_id`** order to prevent deadlocks.
- **Global lock order:** SKU rows first, then the entity rows (receipt, order, balance). A write
  gathers every SKU it will touch before taking any lock. An order edit re-checks its SKU set after
  locking the order and returns 409 `concurrent_change` if a line was added in between.
- **Isolation is READ COMMITTED.** Under InnoDB's default REPEATABLE READ, a transaction that waited
  on the SKU lock would plan from a snapshot taken before the previous holder committed, and EC-A03
  would fail. The concurrency tests fail if this is changed.
- On a MySQL deadlock (error 1213) the whole transaction retries up to 3 times, then returns 503.
- `POST /api/v1/skus/{id}/recompute` is safe to call any number of times.

---

## 5. Receipts

### 5.1 State machine

```
PLANNED ──► IN_TRANSIT ──► RECEIVED (terminal)
   │            │
   │            └────────► CANCELED (terminal)
   ├──────────────────────► RECEIVED
   └──────────────────────► CANCELED
```

Backward transitions (`IN_TRANSIT → PLANNED`) are not allowed.

### 5.2 Receive (idempotent)

```
BEGIN
  SELECT receipt FOR UPDATE
  status == RECEIVED  → 200 with the stored result and already_received = true; no writes
  status == CANCELED  → 409
  INSERT inventory_ledger(source_type='RECEIPT', source_id=receipt.id, qty=received_qty)
        -- UNIQUE(source_type, source_id) blocks double-counting even if app logic fails
  UPDATE inventory_balances SET on_hand = on_hand + received_qty
  UPDATE receipts SET status='RECEIVED', received_qty, received_at, version = version + 1
  recompute(sku)
COMMIT
```

- `received_qty` defaults to `quantity` and must be `> 0`.
- Over- or under-receipt is allowed and recorded in the audit log. The receipt closes either way;
  nothing remains expected.
- In the same commit, the supply moves from "inbound" to "on-hand", so it is never counted twice.

### 5.3 Edits (`PLANNED` or `IN_TRANSIT` only; `version` required)

- **`expected_arrival_time`:** `original_expected_arrival` is set once, at creation, and never
  changes. Every change writes a `receipt_history` row.
- **Delayed** means: effective arrival date > original available date, **or** the receipt is overdue.
- **`quantity`:** must be `> 0`.
- **`sku_id` / `location_id`:** cannot be changed. Cancel the receipt and create a new one.
- Every edit triggers a recompute of the SKU.

### 5.4 Cancel (`PLANNED` or `IN_TRANSIT` only)

The supply disappears and the SKU is recomputed. Every line that was pegged to the receipt **before**
the cancel gets `INBOUND_CANCELED`, which references the receipt.

### 5.5 Bulk create

`POST /api/v1/receipts/bulk` with an `Idempotency-Key`. All rows are validated first. If any row is
invalid, nothing is written and the response is 422 with row-level errors. Otherwise all rows are
inserted in one transaction, and each affected SKU is recomputed **once**.

---

## 6. Inventory adjustments

- Endpoint: `POST /inventory/{sku}/{location}/adjustments` with body `{delta, reason}`.
  `reason` is required.
- Each adjustment writes an `inventory_ledger` row, updates `on_hand` and recomputes the SKU.
- `on_hand + delta < 0` is rejected with 422.
- `on_hand + delta < hard_reserved` is rejected with 422 (released units cannot disappear).
- `on_hand + delta < soft allocations` is **allowed**. The recompute moves the lowest-ranked lines
  to pegged or short.

---

## 7. Orders

### 7.1 State machine

```
DRAFT ──confirm──► CONFIRMED ──release(any qty)──► FULFILLING ──all lines closed──► SHIPPED
  │                    │                               │
  └──cancel──► CANCELED ◄──────cancel──────────────────┤ (when nothing has shipped)
                                                       └─cancel remainder──► SHIPPED (when shipped > 0)
```

A line is **closed** when `shipped_qty + canceled_qty == qty`.

### 7.2 Transitions

| Transition | Preconditions | Effects |
|---|---|---|
| **confirm** | `DRAFT`, ≥ 1 line, all qty > 0 | Sets `confirmed_at` (fixes rank) and recomputes the SKUs on the order. |
| **release** | `CONFIRMED`/`FULFILLING`, qty ≤ line `allocated_qty` | Creates `shipment(RELEASED)` and raises `hard_reserved` by qty. Order becomes `FULFILLING`. |
| **ship** | shipment `RELEASED` | Ledger row (unique per shipment), `on_hand −= qty`, `hard_reserved −= qty`, `shipped_qty += qty`. Order becomes `SHIPPED` when all lines are closed. |
| **cancel** | `DRAFT`/`CONFIRMED`/`FULFILLING` | `RELEASED` shipments are canceled and their reservations released. Open qty moves to `canceled_qty`. Order becomes `CANCELED` if nothing shipped, otherwise `SHIPPED`. Recompute. |

Each transition checks `orders.version`, writes an audit row (actor, before, after, reason) and is
idempotent: requesting the state the order is already in returns 200 with no writes.

### 7.3 Editing by state

| Change | DRAFT | CONFIRMED | FULFILLING | SHIPPED / CANCELED |
|---|---|---|---|---|
| Header (customer, requested date, priority, preferred location) | ✅ | ✅ | ✅ | ❌ |
| Add line | ✅ | ✅ | ✅ | ❌ |
| Change line qty | ✅ | ✅ | ✅ (≥ `released + shipped`) | ❌ |
| Delete line | ✅ | ✅ (not the last line) | ✅ (only if nothing released or shipped) | ❌ |
| Delete order | ✅ | ❌ (cancel instead) | ❌ | ❌ |

Each edit to a `CONFIRMED`/`FULFILLING` order recomputes every SKU it touches.

**Deleting lines:** a `DRAFT` line is hard-deleted, because it has never been allocated. After
confirmation, deleting a line is a **soft delete**: `deleted_at` is set and `canceled_qty = qty`, so
the line is closed while its exceptions, pegs and audit history stay intact. The SKU can then be
added again as a new line.

---

## 8. Planner actions

Every action requires a `reason` and writes an audit row.

### 8.1 Expedite receipt
Moves `expected_arrival_time` **earlier** only. The new time must be ≥ now and must be earlier than
the current value. Moving a receipt later is an ordinary edit (§5.3).

### 8.2 Reassign fulfillment location
Sets the line's `preferred_location_id`, which is a hard constraint that survives recomputes.
The UI offers locations whose dry-run date is ≤ the current promise. Any other location requires
`force = true`.

### 8.3 Override promised date
Stores `override_date`, `override_reason` and `override_by` on the line. The computed date is still
recalculated and shown next to it.

- If the override is **earlier** than the computed date, `OVERRIDE_UNSUPPORTED` is raised.
- The override is cleared when the line closes or when the planner removes it.

### 8.4 Split shipment
Releases part of a line now (§7.2 `release`) with qty ≤ `allocated_qty`. The remainder stays on the
line and keeps its rank.

### 8.5 Dry-run
Every action that can change a plan supports `?dry_run=true`: receipt edit/cancel/expedite, order
edit/confirm/cancel, line add/edit/delete, release, override, reassign and inventory adjustment. It runs
the same code path inside a transaction that is rolled back, and returns
`{dry_run, result, plan_changes[]}` with the before/after plan of every affected line, across all
orders on the touched SKUs. Nothing persists, not even audit rows. The AI preview uses this too.
Receive, ship and ETA-feed don't offer it: they are idempotent facts, not decisions.

---

## 9. Exceptions

Exceptions are **derived on every recompute** for each open line. There is at most one open
exception per `(line_id, type)`.

| Type | Condition | Severity |
|---|---|---|
| `UNPROMISABLE` | `promise_basis = UNPROMISABLE` | 5 |
| `INBOUND_CANCELED` | A peg was removed because its receipt was canceled | 5 |
| `HIGH_PRI_NOT_ON_HAND` | `priority = HIGH` and `allocated_qty < open_qty` | 4 |
| `LATE_VS_REQUESTED` | `requested_ship_date` is set and the effective promise is later than it | 4 |
| `INBOUND_DELAYED` | The line is pegged to a delayed receipt (§5.3) | 3 |
| `RECEIPT_OVERDUE` | The line is pegged to a receipt whose arrival date is in the past | 3 |
| `PROMISE_SLIPPED` | The computed promise moved ≥ 1 day later than the previously stored one, and later than the old promise's floor today: the location's earliest ship date (local today + handling), or for a lead-time estimate local today + lead time + handling. A promise that only rolls forward because a day passed (unshipped on-hand stock, a lead-time estimate, an overdue receipt planned as arriving today) is not a slip. | 3 |
| `BACKORDERED` | `backordered_qty > 0` | 2 |
| `OVERRIDE_UNSUPPORTED` | Override date is earlier than the computed date | 2 |

The **effective promise** is the override if one exists, otherwise the computed date.

**Lifecycle:** `OPEN → ACKNOWLEDGED → RESOLVED`

- Exceptions resolve automatically when the condition clears (`resolved_by = SYSTEM`).
- When an order closes, all its exceptions are resolved with `resolution = ORDER_CLOSED`.
- If a resolved condition comes back, a **new** row is created, so the history is preserved.
- Uniqueness uses a generated column: `open_key = CONCAT(line_id, ':', type)` while the exception is
  not resolved, `NULL` once resolved, with a `UNIQUE` index on `open_key`.
- An `ACKNOWLEDGED` exception stays acknowledged while its details update.
- **Manual resolution** is allowed only for event exceptions (`PROMISE_SLIPPED`, `INBOUND_CANCELED`),
  with `resolution = MANUAL`. Condition exceptions can only be acknowledged; a resolve request returns
  422 `auto_resolving_exception`, because a condition that still holds would just reopen.
  `PROMISE_SLIPPED` is the exception: each new slip resolves the previous slip row
  (`resolution = SUPERSEDED`) and creates a new `OPEN` row.

**Risk score** for sorting the queue: `max(severity) × 10 + priority_weight (HIGH 3, MED 2, LOW 1) + min(days_late, 30)`.

---

## 10. API consistency

- **Optimistic locking:** every mutable resource has `version`. Writes send `expected_version` in the
  body (a query parameter for DELETE). A mismatch returns `409 stale_version` with
  `details.current_version`. Order and line edits both use the **order's** version. Idempotent
  operations (receive, ship, confirm, cancel) may omit it.
- **Idempotency keys:** create endpoints and bulk endpoints accept `Idempotency-Key`. The same key with
  the same body replays the stored response (header `Idempotent-Replayed: true`). The same key with a
  different body returns `422 idempotency_key_reused`. The work and its stored response commit in one
  transaction. 4xx results are stored and replayed too; anything else releases the key so the client
  can retry. While the first request is still running, a duplicate gets `409 idempotency_in_progress`.
  A claim older than 60 s is treated as abandoned and can be retaken. Keys are kept for 24 hours.
- **External timestamps:** feeds that send `source_updated_at` (for example vendor ETAs) are ignored
  if that timestamp is ≤ the last applied one for the entity. The response is `200` with `ignored_stale = true`.
- **Actor:** every audit row records the authenticated user (stub token → user).

---

## 11. AI actions

- AI never writes domain data. It returns **proposals**.
- A proposal stores the `version` of every entity it refers to. Applying it calls the normal action
  endpoints as the user, with `ai_interaction_id` attached. If any version is stale, the apply fails
  with `409 proposal_stale` and the user must regenerate it.
- Entity matches with confidence < 0.7 are shown but **not pre-selected**.
- Every prompt, response, proposal, user decision and apply result is written to `ai_interactions`.

---

## 12. Edge case catalogue

### Allocation (`EC-A`)

| ID | Scenario | Expected behavior |
|---|---|---|
| EC-A01 | Two MED orders want the last 5 on-hand units at NJ | The one confirmed earlier gets on-hand. The other is pegged or short and gets `BACKORDERED`. |
| EC-A02 | Same as A01, with identical `confirmed_at` | `order_number` ASC wins. |
| EC-A03 | Two requests take the last units concurrently, and the lower-ranked one commits first | Both run under the SKU lock. After the second commit, the higher-ranked order holds the units. The result does not depend on commit order. |
| EC-A04 | A new HIGH order is confirmed after a MED order already holds on-hand | HIGH takes the soft allocation. MED moves to pegged or short and gets `PROMISE_SLIPPED`. |
| EC-A05 | A new HIGH order needs units that are hard-reserved by a released shipment | The released units are not touched. HIGH gets what remains, and `HIGH_PRI_NOT_ON_HAND` is raised if needed. |
| EC-A06 | Line qty 50; NJ has 30, TX has 30, no receipts | A single location, NJ (tie on covered qty and date, broken by `code`): 30 allocated, 20 short. No cross-location split. |
| EC-A07 | Preferred location has 0 stock; another location has plenty | The line stays at the preferred location and is backordered. The exception details list the alternative location. |
| EC-A08 | On-hand and a receipt are both available today | On-hand is used first. |
| EC-A09 | Two receipts arrive on the same date | `receipt_number` ASC is used first. |
| EC-A10 | Receipt arrives after the horizon | It is ignored. The line is short and the promise uses lead time, or is `UNPROMISABLE`. |
| EC-A11 | Recompute runs twice with no data change | The second run writes nothing, `plan_version` is unchanged, and no audit rows are added. |
| EC-A12 | A plan is rebuilt from a database restore | It is identical to the stored plan (reproducibility test). |
| EC-A13 | Line with `requested_ship_date = NULL` | `LATE_VS_REQUESTED` never fires. |
| EC-A14 | Line with open qty 0 (fully released) | It is skipped by the engine, and its pegs are removed by the diff. |
| EC-A15 | Location with no timezone | `DEFAULT_TZ` is used for "today" and for date conversion. |
| EC-A16 | Receipt at 23:30 UTC for a location at UTC−5 | The available date is the local date (same day, 18:30), not the UTC date. |
| EC-A17 | An order edit touches SKUs 7 and 3 | Locks are taken in the order 3, then 7. |
| EC-A18 | A day passes with nothing shipped: an on-hand promise of "today", a lead-time estimate, or a promise from an overdue receipt moves one day later | Not a slip: the promise only follows the calendar (an overdue receipt is already flagged by `RECEIPT_OVERDUE`). It is a slip if the new date is later than both the old promise and its floor today. |

### Receipts (`EC-R`)

| ID | Scenario | Expected behavior |
|---|---|---|
| EC-R01 | Receive a receipt, then receive it again | The second call returns 200 with `already_received = true`. `on_hand` is unchanged. |
| EC-R02 | Two receive requests run concurrently | The row lock serializes them, and one is a no-op. The ledger unique constraint is the backstop. |
| EC-R03 | Receive a `CANCELED` receipt | 409. |
| EC-R04 | Cancel a `RECEIVED` receipt | 409. Use an inventory adjustment instead. |
| EC-R05 | Cancel an already `CANCELED` receipt | 200 no-op. |
| EC-R06 | Receive with `received_qty` = 120 when 100 was expected | Allowed. `on_hand += 120` and the variance is audited. |
| EC-R07 | Receive with `received_qty` = 0 | 422. Cancel the receipt instead. |
| EC-R08 | Edit a `RECEIVED` receipt | 409. |
| EC-R09 | Delay a receipt by 5 days | Pegged lines' promises move later, with `INBOUND_DELAYED` and `PROMISE_SLIPPED`. |
| EC-R10 | Delay a receipt, then expedite it back to the original date | It is no longer delayed, and `INBOUND_DELAYED` resolves automatically. |
| EC-R11 | Expedite to a time in the past | 422. |
| EC-R12 | Edit arrival to a past date (via normal edit) | Stored as given. Effective date = today, and `RECEIPT_OVERDUE` is raised. |
| EC-R13 | Reduce receipt qty below what is pegged to it | The lowest-ranked pegged lines become short or are re-pegged elsewhere. |
| EC-R14 | Cancel a receipt that 3 lines depend on | All 3 get `INBOUND_CANCELED`. Promises are recomputed. |
| EC-R15 | Receipt edit sent with a stale `version` | 409. Nothing changes. |
| EC-R16 | Vendor ETA update arrives with an older `source_updated_at` | Ignored, `ignored_stale = true`. |
| EC-R17 | Bulk create where 1 of 20 rows is invalid | Nothing is inserted. 422 with the error for that row. |
| EC-R18 | Bulk create retried with the same `Idempotency-Key` | The stored response is replayed. No duplicates. |
| EC-R19 | Transition `IN_TRANSIT → PLANNED` | 422. |

### Orders (`EC-O`)

| ID | Scenario | Expected behavior |
|---|---|---|
| EC-O01 | Create with a duplicate `order_number` | 409. |
| EC-O02 | Confirm an order with no lines | 422. |
| EC-O03 | Confirm an already `CONFIRMED` order | 200 no-op. `confirmed_at` is unchanged. |
| EC-O04 | Reduce qty on a confirmed line | Supply is freed. Other lines' promises may move earlier, and that is audited. |
| EC-O05 | Increase qty on a confirmed line | The line keeps its rank. The extra qty is allocated in the same pass. |
| EC-O06 | Set qty below `released + shipped` | 422. |
| EC-O07 | Set qty to 0 | 422. Delete the line instead. |
| EC-O08 | Delete the last line of a confirmed order | 422. Cancel the order instead. |
| EC-O09 | Delete a line that has a released shipment | 422. |
| EC-O10 | Add the same SKU twice to one order | 422. Change the existing line's qty instead. |
| EC-O11 | Cancel a `CONFIRMED` order | Order becomes `CANCELED`. Allocations are released and other orders' promises are recomputed. |
| EC-O12 | Cancel a `FULFILLING` order with a released, unshipped shipment | The shipment is canceled and its reservation released. Order becomes `CANCELED`. |
| EC-O13 | Cancel a `FULFILLING` order with some qty shipped | The remainder moves to `canceled_qty`. Order becomes `SHIPPED`. |
| EC-O14 | Ship the same shipment twice | The second call is a no-op. The ledger unique constraint is the backstop. |
| EC-O15 | Release more than `allocated_qty` | 422. |
| EC-O16 | Two planners edit the same order at once | The second write gets 409 with the current version. |
| EC-O17 | Change priority from LOW to HIGH | The order is re-ranked on the next recompute and may take supply (EC-A04). |
| EC-O18 | Edit a `SHIPPED` or `CANCELED` order | 409. |
| EC-O19 | Bulk create 30 orders affecting 10 SKUs | One transaction. Each SKU is recomputed once. |

### Inventory and planner actions (`EC-P`)

| ID | Scenario | Expected behavior |
|---|---|---|
| EC-P01 | Adjustment without a reason | 422. |
| EC-P02 | Adjust so that `on_hand` would go below 0 | 422. |
| EC-P03 | Adjust so that `on_hand` would go below `hard_reserved` | 422. |
| EC-P04 | Adjust to below the soft allocations | Allowed. The lowest-ranked lines lose on-hand. |
| EC-P05 | Override the promise to a date earlier than the computed one | Saved. `OVERRIDE_UNSUPPORTED` is raised. |
| EC-P06 | Override exists and a later recompute changes the computed date | The override is kept. Both dates are shown. Exceptions are re-evaluated against the override. |
| EC-P07 | Reassign to a location that cannot fulfill earlier, without `force` | 422 with the dry-run result. |
| EC-P08 | Reassign, then that location runs out | The line stays there (hard preference), is backordered and gets an exception. |
| EC-P09 | Split shipment for qty > `allocated_qty` | 422. |
| EC-P10 | Any action with `dry_run=true` | Returns the before/after plan. Nothing is persisted and no audit rows are written. |

### Exceptions (`EC-X`)

| ID | Scenario | Expected behavior |
|---|---|---|
| EC-X01 | The condition clears after a receipt is received | The exception becomes `RESOLVED` with `resolved_by = SYSTEM`. |
| EC-X02 | The condition comes back after it was resolved | A new `OPEN` row is created. The old row is kept. |
| EC-X03 | Recompute runs while the same condition is still open | There is no duplicate row (`open_key` unique index). |
| EC-X04 | An acknowledged `PROMISE_SLIPPED` line slips again | The old row is resolved as `SUPERSEDED`. A new `OPEN` `PROMISE_SLIPPED` row is created. |
| EC-X05 | Order is canceled or shipped | All its open exceptions resolve with `ORDER_CLOSED`. |

### AI (`EC-AI`)

| ID | Scenario | Expected behavior |
|---|---|---|
| EC-AI01 | A proposal is applied after a referenced receipt was edited | `409 proposal_stale`. Nothing is applied. |
| EC-AI02 | The note mentions an order number that doesn't exist | The proposal shows it as unmatched. No action is offered for it. |
| EC-AI03 | Match confidence is 0.55 | The match is shown but not pre-selected. |
| EC-AI04 | The LLM returns malformed JSON | Logged in `ai_interactions`. The user sees an error with a retry option. No partial proposal is shown. |
| EC-AI05 | A proposal is applied twice | The second apply is a no-op, matched by `ai_interaction_id` plus the proposal's idempotency key. |

---

## 13. Known simplifications (deliberate)

- A line is served from a single location; the engine does not split it across locations.
- Supply is consumed earliest-first. There is no netting by requested date, so an urgent
  low-priority line can wait behind a high-priority line that isn't due for weeks.
- Calendar days only: no business-day or holiday calendars, and no carrier transit time.
- Recompute is synchronous and per SKU. This is fine at assignment scale. At larger scale it would
  move to a queue with per-SKU coalescing.
- No order-level ship-complete flag. Each line is promised independently.
