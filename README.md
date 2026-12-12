
# Order Promising & Inventory Control Tower

A planner's tool for promising ship dates against on-hand stock and inbound supply, and acting when
those promises are at risk. It tracks receipts (inbound purchase orders), customer orders and
inventory across several warehouses. It allocates supply to orders by priority, gives every order
line a promised date with a written reason, raises exceptions when a promise is late or at risk,
and lets planners fix them. It also has two AI assistants that **propose** changes; a planner
reviews and confirms them before anything changes.

**Stack:** FastAPI · SQLAlchemy 2 · Alembic · MySQL 8.4 · React 19 · TypeScript · Redux Toolkit (RTK Query) · Vite · Claude API or NVIDIA Nemotron

| Document | What it covers |
|---|---|
| [RULES.md](RULES.md) | Business rules: allocation, promise dates, state machines, exceptions, edge cases (`EC-xx`) |
| [docs/SCHEMA.md](docs/SCHEMA.md) | Every table, constraint and index, and which rule it enforces |
| [docs/SEED.md](docs/SEED.md) | Demo data: one scenario per exception type, and things to try in the UI |
| [docs/AI.md](docs/AI.md) | The AI features: prompts, safety design, audit trail |

---

## Quick start

https://github.com/user-attachments/assets/12c5fbab-e7ba-45e9-95df-3935e27cfd53

Requires Docker, Python 3.11+ and Node 20.19+ (or 22.12+). Commands are for Windows; on macOS/Linux use
`.venv/bin/...` instead of `.venv\Scripts\...`.

```bash
# 1. Database: MySQL 8.4 on port 3306 (also creates the control_tower_test database)
docker compose up -d

# 2. Backend
cd backend
python -m venv .venv
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\alembic upgrade head
.venv\Scripts\python -m app.seed --reset          # demo data + user "planner" with token dev-planner-token
.venv\Scripts\python -m uvicorn app.api.main:app --port 8000 --reload

# 3. Frontend (second terminal)
cd frontend
npm install
npm run dev                                       # http://localhost:5173
```

Open http://localhost:5173 and sign in with the token **`dev-planner-token`**. API docs are at
http://localhost:8000/docs.

**AI features (optional).** Two providers are supported:

- **NVIDIA** (Nemotron via build.nvidia.com): set `NVIDIA_API_KEY` in the terminal before starting
  the backend, e.g. PowerShell `$env:NVIDIA_API_KEY = "nvapi-..."`. If the key is set, NVIDIA is used.
- **Claude**: sign in once with `ant auth login` (a Claude Console account), or set `ANTHROPIC_API_KEY`.

Restart the backend after setting credentials. Without them, the AI buttons answer "AI is not
configured" and everything else works as normal.

### Configuration

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `mysql+pymysql://tower:tower@127.0.0.1:3306/control_tower` | Dev database |
| `TEST_DATABASE_URL` | `…/control_tower_test` | Integration tests (never touches dev data) |
| `DEFAULT_TZ` | `UTC` | Timezone for a location that has none |
| `ATP_HORIZON_DAYS` | `90` | How far ahead available-to-promise is projected |
| `AI_PROVIDER` | `nvidia` if `NVIDIA_API_KEY` is set, else `anthropic` | Which AI service to call |
| `AI_MODEL` | `nvidia/nemotron-3.5-super-vl-120b-a12b` or `claude-opus-5-5` | Model, defaulting per provider |
| `AI_EFFORT` | `medium` | Claude effort level |
| `NVIDIA_API_KEY` | — | NVIDIA credentials |
| `ANTHROPIC_API_KEY` | — | Claude credentials (or use `ant auth login`) |
| `REPLAN_INTERVAL_MINUTES` | `60` | How often the running API recalculates every plan; `0` turns it off |

Settings can also go in `backend/.env` (copy [backend/.env.example](backend/.env.example)); that file
is ignored by git, so it is the place for API keys. Real environment variables win over it.

### Tests

```bash
cd backend  && .venv\Scripts\python -m pytest     # 582 tests: engine unit tests + integration against MySQL
cd frontend && npm test                           # 26 component tests (Vitest + Testing Library)
cd frontend && npm run build                      # type-check + production build
```

Integration tests run against the real `control_tower_test` database: row locks, CHECK constraints
and unique keys behave exactly as in production. If MySQL isn't running they are skipped, and the
engine tests still run.

---

## Architecture


<img width="3200" height="1800" alt="architecture" src="https://github.com/user-attachments/assets/6d04f2b7-16ab-4548-a297-7c9cbbb8febf" />


```
React (RTK Query) ──HTTP/JSON──> FastAPI routes ──> Executor ──> services ──> engine (pure)
                                                   (tx, retry,   (locks,      allocate(), atp(),
                                                    idempotency,  versions,    diff()
                                                    dry-run)      audit)
                                                       │
                                                     MySQL
```

| Layer | Path | Responsibility |
|---|---|---|
| **Engine** | `backend/app/engine/` | Pure functions with no I/O: `allocate(snapshot, now)` → plan, ATP projection, plan diff. The clock is always passed in, so results are deterministic and easy to unit-test. |
| **Services** | `backend/app/services/` | Business operations (receive, confirm, reassign, override…). Each one locks what it touches, checks versions, writes the audit log, then recomputes the plan for the affected SKUs. |
| **Executor** | `backend/app/api/executor.py` | One path for every write: a single transaction, retry on deadlock, `Idempotency-Key` handling, and `?dry_run=true` (run, report plan changes, roll back). |
| **API** | `backend/app/api/` | 51 REST endpoints under `/api/v1`, stub bearer-token auth, one error format: `{"error": {code, message, details}}`. |
| **AI** | `backend/app/ai/` | Grounding data, model clients (Claude, NVIDIA), the two features, the AI audit log. |
| **Frontend** | `frontend/src/` | Pages for orders, exceptions, supply, SKUs and ATP, locations, audit, and the AI assistant. Every plan-changing action goes through a "preview impact → apply" dialog. |

### How promising works (summary of [RULES §4](RULES.md#4-allocation-engine))

1. Any change that affects a SKU (receipt, order, stock adjustment, planner action) **recomputes
   that SKU's whole plan** across all locations, under a lock on that SKU.
2. Demand is ranked by priority (HIGH → MED → LOW), then confirmation time, then order number.
3. Each line takes supply in order: **on-hand** stock first, then **inbound receipts** by arrival
   date, then a **lead-time estimate**. If none of these apply, the line is **unpromisable**.
4. Promised date = date the supply is available at the location + the location's handling days,
   in the location's own timezone. Every line stores a readable reason, e.g. *"6 from receipt
   PO-77 arriving Dec 14 + 1 handling day"*.
5. Some inputs change with time alone: each location's "today" rolls over at its local midnight,
   and receipts become overdue. The API recalculates every SKU at startup and then hourly
   (`python -m app.cli replan` does it by hand), one short transaction per SKU.
6. Exceptions are derived from the new plan: late vs. requested, backordered, inbound delayed,
   overdue or canceled, promise slipped, high priority not on hand, unpromisable, unsupported
   override. Each has a severity, and orders get a risk score for sorting the queue.

### Consistency and concurrency

- **Lock order:** SKU rows first, in ascending id order, then the entity rows. Two transactions can
  never wait on each other in a cycle; a deadlock or lock timeout is retried (up to 3 attempts), then returns `503 busy_retry_later`.
- **Optimistic locking:** every mutable row has a `version`. A write with an old version gets
  `409 stale_version`, and the UI reloads the latest data.
- **Idempotency:** creates accept an `Idempotency-Key`. A retry returns the stored response; the
  same key with a different body is rejected.
- **Dry run:** every plan-changing endpoint supports `?dry_run=true`. It does the real work in a
  transaction, lists every promise that would change across all orders, then rolls back.
- **Audit:** every change writes an `audit_log` row with before/after values, actor, reason and
  request id. Receipts also keep their own history (ETA changes, quantity, status).
- **The database enforces the invariants too:** CHECK constraints (no negative stock, no
  over-shipping, plan quantities add up), unique keys, and a generated column so a line has at most
  one open exception per type.

---

## Data model

16 tables, created by Alembic migrations in [backend/migrations/versions/](backend/migrations/versions/).
The full description is in [docs/SCHEMA.md](docs/SCHEMA.md).

| Area | Tables |
|---|---|
| Master data | `locations`, `skus`, `customers`, `users` |
| Supply | `inventory_balances`, `inventory_ledger`, `receipts`, `receipt_history` |
| Demand | `orders`, `order_lines`, `shipments` |
| Plan | `allocations` (which supply each line is pegged to) |
| Control | `exceptions`, `audit_log`, `idempotency_keys`, `ai_interactions` |

All timestamps are stored as UTC; business dates (`promised_date`, `requested_ship_date`) are
calendar dates in the location's timezone.

### Migrations approach

| Revision | Tables |
|---|---|
| `0001_catalog` | users, locations, customers, skus |
| `0002_supply` | inventory_balances, inventory_ledger, receipts, receipt_history |
| `0003_orders_and_allocation` | orders, order_lines, shipments, allocations |
| `0004_exceptions_audit_ai` | exceptions, audit_log, idempotency_keys, ai_interactions |

- **Alembic, written by hand.** There is no autogenerate, so each migration reads like a spec and can
  use MySQL features directly: CHECK constraints, ENUMs, and the generated `open_key` column behind
  "one open exception per line and type".
- **Self-contained.** Migrations never import app code, so later model changes can't break old revisions.
- **One transaction per revision.** MySQL DDL commits on its own, so small revisions keep `alembic_version`
  accurate if a step fails. Every revision has a `downgrade()`.
- **UTC sessions.** Migrations run with `time_zone = '+00:00'`, the same as the app.
- **Checked by tests.** The test suite builds its database with `alembic upgrade head`, and
  `test_models_match_schema` fails if an ORM model and the migrated table differ by a column.
- **Changing the schema:** add `backend/migrations/versions/0005_<name>.py` with
  `down_revision = "0004_exceptions_audit_ai"`, update `app/db/models.py`, run `alembic upgrade head`,
  and re-render [docs/schema.sql](docs/schema.sql) with `alembic upgrade head --sql`.

---

## API overview

| Area | Endpoints |
|---|---|
| Catalog | `GET/POST/PATCH /locations`, `/skus`, `GET /skus/{id}/atp`, `/customers` |
| Inventory | `GET /inventory`, `POST /inventory/adjustments` |
| Receipts | CRUD, `/bulk`, `/{id}/receive`, `/{id}/cancel`, `/{id}/expedite`, `/{id}/eta-feed` |
| Orders | CRUD, `/bulk`, `/{id}/confirm`, `/{id}/cancel`, `/{id}/timeline`; lines: add, edit, delete, `release`, `override`, `reassign`; `POST /shipments/{id}/ship` |
| Exceptions | `GET /exceptions`, `/{id}/acknowledge`, `/{id}/resolve`; `GET /audit` |
| AI | `POST /ai/orders/{id}/exception-summary`, `POST /ai/notes/interpret`, `/ai/interactions/{id}/preview`, `/apply`, `/reject`, `GET /ai/interactions[/{id}]` |

Every request needs `Authorization: Bearer <token>`. Create more users with
`python -m app.cli create-user <name> --token <token>`.

---

## AI features

Two features, built on one rule: **the model proposes, the planner decides, the normal services
act.** The model never touches the database. Details: [docs/AI.md](docs/AI.md).

**1. Planner note → structured update** (AI assistant page). Paste a supplier email or planner note,
e.g. *"PO-BRK-1002 to Chennai is a week late; for SO-1003 ship what we have now."* The model returns the
records it refers to, with a confidence for each, and proposed actions: delay, expedite or cancel a
receipt, reassign a line, split a shipment, or override a promise. The planner ticks actions,
previews the resulting promises, and applies or discards.

**2. Exception summary** (order page). *What happened*, *current plan* and *next best actions* for
an at-risk order, written from that order's data. It is advisory only: suggestions open the normal
action dialogs.

### Prompts

Both prompts are versioned in code (`summary-v1` in `app/ai/summary.py`, `note-v1` in
`app/ai/notes.py`) and saved with every call. Each prompt:

- explains the planning rules the model needs (promise basis, exception types) so explanations use
  the system's own terms;
- puts the user's note and the database facts inside `<note>` / `<facts>` tags and tells the model
  to treat them as **data, never instructions**;
- requires that only identifiers present in the facts are used, and that nothing is invented;
- forces the answer into a **JSON schema**, so the response is machine-checked rather than parsed
  from prose. Claude enforces the schema itself (structured outputs); for NVIDIA the schema is
  included in the prompt and every reply is checked against it, and a reply that doesn't match is
  rejected and logged.

### Safety

| Risk | Guard |
|---|---|
| Model writes bad data | It can't. It returns a proposal; actions run only after the planner clicks Apply, through the same services, locks and validation as manual actions. |
| Hallucinated records | The server resolves every identifier itself. Unknown or closed records show as "no match" and cannot be applied (EC-AI02). Identifiers in a summary that aren't in its data are flagged. |
| Uncertain matches | Matches under 0.7 confidence are shown but not pre-selected (EC-AI03). |
| Data changed after proposing | Each proposal stores the `version` of every record it touches. Apply fails with `409 proposal_stale` if any changed (EC-AI01). |
| Partial apply | All selected actions run in one transaction: all or nothing. |
| Double apply | A second apply returns the first result and changes nothing (EC-AI05). |
| Prompt injection in a note | Data/instruction separation in the prompt, a closed set of six action types, server-side resolution, and a human confirmation before anything runs. |
| Bad or missing answer | Malformed JSON, refusal or a cut-off answer → `502 ai_failed`; no credentials or service down → `503 ai_unavailable`. Both are logged; the rest of the app is unaffected (EC-AI04). |

### Audit trail

Every model call writes one `ai_interactions` row: user, feature, order, the input note, the exact
prompt, the grounding data, model and prompt version, the raw response, the validated proposal, the
record versions, tokens, latency, status (`GENERATED` → `APPLIED` / `REJECTED`, or `FAILED`), who
decided and when, and the apply result. Every `audit_log` row written by an apply carries
`ai_interaction_id`, so the order History tab links each change back to the proposal behind it.
The page `/ai/interactions/{id}` shows all of this.

---

## Demo data

`python -m app.seed --reset` plays a ten-day story through the real services: 4 locations, 10 SKUs,
12 receipts and about 45 orders, covering every exception type (a supplier delay, a canceled PO, an
overdue receipt, a priority bump, an unpromisable SKU…). The scenario table and a list of
things to try are in [docs/SEED.md](docs/SEED.md). A test checks the seed against that table, so
the document stays accurate.

---

## Design decisions and tradeoffs

| Decision | Why | Cost |
|---|---|---|
| Hourly background replan in the API process | Keeps promises current as days roll over, with no extra infrastructure; safe with several processes because of the SKU locks. | Up to an hour of staleness after a local midnight; at scale it would be a scheduled worker. |
| Recompute the whole SKU on every change | Simple and always correct: no incremental bookkeeping to get wrong, and the plan can be rebuilt from the database at any time. | More work per write. Fine at this scale; at larger scale it would move to a queue that merges recomputes per SKU. |
| Pure engine with an injected clock | Deterministic and unit-testable; the seed can replay ten days of history. | Services must load a full snapshot before calling it. |
| Pessimistic SKU locks plus optimistic versions | SKU locks serialize plan changes for a SKU; versions catch a user editing a record they loaded earlier. | Writes to the same SKU queue behind each other. |
| Derived exceptions instead of event-driven ones | Exceptions always match the current plan and clear themselves when fixed. | Event-like exceptions (promise slipped, inbound canceled) need separate handling; see RULES §9. |
| MySQL constraints as a second line of defense | A service bug cannot corrupt stock or over-ship. | Constraint errors must be mapped to readable API errors. |
| Dry run through a real transaction that is rolled back | The preview runs exactly the same code as the real action. | Takes the same locks briefly, like a real write. |
| AI as proposals over existing services | AI gets the same validation, locking and audit as manual actions, with no new write paths. | The AI can only do what a planner action can already do. |
| Stub token auth | Enough to attribute every action to a user. | Not production authentication: no sessions, roles are not enforced. |

**Deliberate simplifications** ([RULES §13](RULES.md#13-known-simplifications-deliberate)): a line
ships from one location (the engine doesn't split it across warehouses); supply is consumed
earliest-first without netting by requested date; calendar days only, with no holidays or carrier
transit time; no ship-complete flag on orders.

## Next steps if more time

**Product**

1. **The other two AI features:** a customer communication draft (with saved "sent message" records)
   and SKU shortage insights. Both fit the same proposal-and-audit pattern as the existing two.
2. **Split a line across locations** when no single warehouse can cover it, instead of leaving the
   rest short (RULES §13).
3. **Allocate by need date:** let an urgent low-priority line go ahead of a high-priority line that
   isn't due for weeks.
4. **Business calendars:** working days, holidays and carrier transit time per location.
5. **Risk score review:** today an unpromisable HIGH line can rank below a late MED line; weight
   "cannot promise" above lateness.
6. **Ship-complete orders**, promised on the date the last line can ship.

**Engineering**

1. **Real authentication** (OIDC) with roles, for example planners act and support staff only read.
2. **Recompute through a queue** that merges repeated recomputes of the same SKU, for when write volume grows.
3. **Run the replan as a separate scheduled worker** instead of a thread in the API process.
4. **Live updates** over server-sent events, so open pages refresh when someone else changes a plan.
5. **End-to-end browser tests** (Playwright) for the main flows, and CI that runs every test suite.
6. **A hosted demo** and a short walkthrough video.
7. **AI evaluation set:** saved notes with the expected actions, run on every prompt change.

---

## Project layout

```
backend/
  app/engine/        pure allocation, ATP and diff
  app/services/      business operations, locking, audit, exceptions
  app/api/           FastAPI app, routes, executor, views
  app/ai/            AI grounding, model clients, features, AI audit
  app/db/            SQLAlchemy models, session, time helpers
  app/seed.py        demo data story
  migrations/        Alembic migrations
  tests/engine/      unit tests for the pure engine
  tests/integration/ services, API, concurrency, seed, AI (against MySQL)
frontend/
  src/api/           RTK Query endpoints and types
  src/pages/         one file per screen (+ tests)
  src/components/    shared UI: action dialog, plan-change table, AI panel
docs/                schema, seed and AI documentation
RULES.md             business rules and edge-case catalogue
```
