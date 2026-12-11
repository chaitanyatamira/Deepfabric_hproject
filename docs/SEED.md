# Demo data

```bash
cd backend
python -m app.seed --reset                              # wipe the dev database and seed, "now" = current time
python -m app.seed --reset --as-of 2026-12-10T15:00:00Z # reproducible: the same data every time
```

Sign in to the UI with the token `dev-planner-token`.

`--reset` truncates every table. Without it, the seed refuses to run on a database that already has orders or SKUs.

## How it is built

The seed does not insert rows directly. It plays a ten-day story through the same service layer the API uses, with a
simulated clock that runs from ten days ago to now. Allocations, promises, exceptions, receipt history, the
inventory ledger and the audit log are therefore exactly what the system would have produced. Events that only
happen over time are real: a supplier delay, a canceled PO, a priority bump, a receipt that became overdue. Dates
are relative to the run time (`D+5` = five days from today), so the scenarios stay valid whenever you seed.

`tests/integration/test_seed.py` runs the seed and checks every row of the table below, so this page stays true.

## Master data

| Locations | Timezone | Handling | Note |
|---|---|---|---|
| NJ-01 Newark DC | America/New_York | 0 days | Main site |
| TX-01 Dallas DC | America/Chicago | 1 day | Promises from here are one day later |
| CA-01 Ontario CA DC | America/Los_Angeles | 0 days | Its "today" is a day behind NJ in the evening (UTC) |
| OH-01 Columbus overflow | America/New_York | 0 days | **Inactive**: holds 25 GSK-010 that is never allocated |

| SKU | Lead time | Supply at start | Used for |
|---|---|---|---|
| WID-100 Standard Widget | 7 d | 400 NJ, 300 TX, 150 CA, receipts | Happy path, shipping, 24 filler orders |
| GAD-200 Gadget Pro | 28 d | 40 NJ + PO-GAD-2001 (D+5), PO-GAD-2002 (expedited to D+10) | Priority contention |
| SNS-300 Sensor Kit | — | 5 TX + PO-SNS-3001 (delayed D+2 → D+9) | Supplier delay |
| CBL-400 Cable Assembly | — | 20 NJ + PO-CBL-4001 (due D-2, never arrived) | Overdue receipt |
| MTR-500 Servo Motor | 21 d | none | Lead-time estimate |
| VLV-600 Ball Valve | — | none | Unpromisable |
| PMP-700 Pump Housing | 30 d | PO-PMP-7001 (canceled), PO-PMP-7002 (D+20) | Canceled inbound |
| BRK-800 Mounting Bracket | — | 200 TX + PO-BRK-8001 to NJ (D+10) | Stock at the wrong site |
| FLT-900 Filter Cartridge | — | 10 NJ + PO-FLT-9001 (D+8) | Promise overrides |
| GSK-010 Legacy Gasket | — | 25 at closed OH-01, PO-GSK-0101 | **Inactive** SKU |

## Scenarios

| Order | What it shows | Where to look | Open exceptions |
|---|---|---|---|
| SO-1001 | Happy path: on hand, released and shipped in full | Orders → status SHIPPED; History tab | — |
| SO-1002 | Partial fulfilment: 40 of 60 shipped, a second line released and waiting for the truck | Order detail → Shipments ("Mark shipped") | — |
| SO-1003 | HIGH priority gets the scarce on-hand GAD first | Order detail → Why? | — |
| SO-1004 | Bumped by a later HIGH order to a later receipt. The planner already resolved the slip | Exceptions → status Resolved | Late vs requested, Backordered |
| SO-1005 | LOW order bumped past all inbound, now a lead-time estimate | Why? shows inbound + estimate | Promise slipped, Late, Backordered |
| SO-1006 | Supplier pushed the ETA via the external feed (system actor) | Supply → PO-SNS-3001 "delayed"; Audit log | Inbound delayed, Promise slipped, Late, Backordered |
| SO-1007 | HIGH order with stock at TX, but it wants NJ, where it waits on the delayed receipt | Exceptions sorted by risk | High pri not on hand, Inbound delayed, Promise slipped, Late |
| SO-1008 | Depends on an overdue in-transit receipt, planned as arriving today. Planner acknowledged it | Exceptions → "Chasing carrier" note | Receipt overdue (acknowledged), Inbound delayed, High pri not on hand |
| SO-1009 | No stock, no inbound: promise = today + 21-day lead time | Why? → "Lead-time estimate" | Late vs requested, Backordered |
| SO-1010 | No supply and no lead time: no date can be promised | Orders → "no date" | Unpromisable, High pri not on hand |
| SO-1011 | Its receipt was canceled; re-pegged to the next PO | Supply → PO-PMP-7001 canceled | Inbound canceled, Promise slipped, Late |
| SO-1012 | Canceled inbound; 10 units from the next PO, 35 from the lead time | Why? → two sources | Inbound canceled, Promise slipped |
| SO-1013 | Customer wants NJ (backordered); TX has 175 available today | Exception text lists TX-01; try **Reassign location** with preview | Backordered (with alternative), Late |
| SO-1014 | Planner promised earlier than supply supports | "override" badge on the line | Override unsupported, Late |
| SO-1015 | Override later than computed (customer hold): supported, no exception | "override" badge, no warning | Backordered |
| SO-1016 | Three lines with three bases; the order promise is the latest line | Lines table | Promise slipped (GAD line), Late |
| SO-1017 | Canceled by the customer; its stock went back to other orders | Orders → status CANCELED | — |
| SO-1018 | Requested date already passed | Late vs requested | Receipt overdue, Late |
| SO-1040 | The HIGH order that caused the GAD bumps | Its audit history | High pri not on hand, Late |
| SO-1050, SO-1051 | Drafts: no plan, no stock held | Orders → status DRAFT; try **Confirm** with preview | — |
| SO-1100 – SO-1123 | Steady WID-100 business, 4 shipped; clean, no exceptions | Orders list | — |

Other things on record:

- **Receipts:** PO-WID-1001 received in full. PO-WID-1003 received short (90 of 100) and then received again, which
  changed nothing (idempotent). PO-GAD-2002 expedited with a reason.
- **Inventory:** opening balances and a cycle-count adjustment (−5 WID-100 at NJ), all in the ledger.
- **Exception workflow:** OPEN, ACKNOWLEDGED (SO-1008) and RESOLVED (SO-1004) states are all present.

## Things to try in the UI

1. **Cancel SO-1040** (HIGH GAD). Preview impact first: SO-1004, SO-1005 and SO-1016 get earlier promises.
2. **Receive PO-CBL-4001**: SO-1008 and SO-1018 move to on hand, and their overdue exceptions clear themselves.
3. **Reassign SO-1013 to TX-01**: the preview shows the promise moving from D+10 to tomorrow in Dallas (stock on
   hand plus TX's one handling day).
4. **Expedite PO-SNS-3001** back to D+2: SO-1006 and SO-1007 return to their original promise, so both the
   delay and the slip exceptions clear themselves (a slip resolves once the promise is back at its baseline).
5. **Confirm draft SO-1050** (HIGH): the preview shows it taking inbound GAD that SO-1005 was waiting on. SO-1005's
   date doesn't move, because it is already on the lead-time estimate, so it shows as a change to the plan, not a slip.
