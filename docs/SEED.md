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

The business is an **automotive spare-parts distributor in India** supplying dealers, workshops and fleet
operators from three distribution centres. All sites are in IST (`Asia/Kolkata`); the multi-timezone rules
(RULES §2) are covered by the engine and integration tests instead of this data.

| Locations | Timezone | Handling | Note |
|---|---|---|---|
| MH-01 Pune DC (Chakan) | Asia/Kolkata | 0 days | Main site |
| TN-01 Chennai DC (Sriperumbudur) | Asia/Kolkata | 1 day | Promises from here are one day later |
| DL-01 Delhi NCR DC (Manesar) | Asia/Kolkata | 0 days | Smaller north-India site |
| WB-01 Kolkata overflow | Asia/Kolkata | 0 days | **Inactive**: holds 25 GSK-010 that is never allocated |

| SKU | Lead time | Supply at start | Used for |
|---|---|---|---|
| BRK-100 Brake pad set, front | 7 d | 400 MH, 300 TN, 150 DL, receipts | Happy path, shipping, 24 filler orders |
| ALT-200 Alternator 90A | 28 d | 40 MH + PO-ALT-2001 (D+5), PO-ALT-2002 (expedited to D+10) | Priority contention |
| O2S-300 Oxygen sensor kit | — | 5 TN + PO-O2S-3001 (delayed D+2 → D+9) | Supplier delay |
| WHN-400 Engine wiring harness | — | 20 MH + PO-WHN-4001 (due D-2, never arrived) | Overdue receipt |
| ECU-500 Engine control unit (imported) | 21 d | none | Lead-time estimate |
| TCV-600 Turbocharger (supplier exited) | — | none | Unpromisable |
| WPM-700 Water pump assembly | 30 d | PO-WPM-7001 (canceled), PO-WPM-7002 (D+20) | Canceled inbound |
| SHK-800 Shock absorber, rear | — | 200 TN + PO-SHK-8001 to MH (D+10) | Stock at the wrong site |
| OFL-900 Oil filter | — | 10 MH + PO-OFL-9001 (D+8) | Promise overrides |
| GSK-010 Cylinder head gasket, old model | — | 25 at closed WB-01, PO-GSK-0101 | **Inactive** SKU |

## Scenarios

| Order | What it shows | Where to look | Open exceptions |
|---|---|---|---|
| SO-1001 | Happy path: on hand, released and shipped in full | Orders → status SHIPPED; History tab | — |
| SO-1002 | Partial fulfilment: 40 of 60 shipped, a second line released and waiting for the truck | Order detail → Shipments ("Mark shipped") | — |
| SO-1003 | HIGH priority gets the scarce on-hand ALT first | Order detail → Why? | — |
| SO-1004 | Bumped by a later HIGH order to a later receipt. The planner already resolved the slip | Exceptions → status Resolved | Late vs requested, Backordered |
| SO-1005 | LOW order bumped past all inbound, now a lead-time estimate | Why? shows inbound + estimate | Promise slipped, Late, Backordered |
| SO-1006 | Supplier pushed the ETA via the external feed (system actor) | Supply → PO-O2S-3001 "delayed"; Audit log | Inbound delayed, Promise slipped, Late, Backordered |
| SO-1007 | HIGH order with stock at TN, but it wants MH, where it waits on the delayed receipt | Exceptions sorted by risk | High pri not on hand, Inbound delayed, Promise slipped, Late |
| SO-1008 | Depends on an overdue in-transit receipt, planned as arriving today. Planner acknowledged it | Exceptions → "Chasing carrier" note | Receipt overdue (acknowledged), Inbound delayed, High pri not on hand |
| SO-1009 | No stock, no inbound: promise = today + 21-day lead time | Why? → "Lead-time estimate" | Late vs requested, Backordered |
| SO-1010 | No supply and no lead time: no date can be promised | Orders → "no date" | Unpromisable, High pri not on hand |
| SO-1011 | Its receipt was canceled; re-pegged to the next PO | Supply → PO-WPM-7001 canceled | Inbound canceled, Promise slipped, Late |
| SO-1012 | Canceled inbound; 10 units from the next PO, 35 from the lead time | Why? → two sources | Inbound canceled, Promise slipped |
| SO-1013 | Customer wants MH (backordered); TN has 175 available today | Exception text lists TN-01; try **Reassign location** with preview | Backordered (with alternative), Late |
| SO-1014 | Planner promised earlier than supply supports | "override" badge on the line | Override unsupported, Late |
| SO-1015 | Override later than computed (customer hold): supported, no exception | "override" badge, no warning | Backordered |
| SO-1016 | Three lines: one from stock, two estimated from lead time; the order promise is the latest line | Lines table | Promise slipped (ALT line), Late |
| SO-1017 | Canceled by the customer; its stock went back to other orders | Orders → status CANCELED | — |
| SO-1018 | Requested date already passed | Late vs requested | Receipt overdue, Late |
| SO-1040 | The HIGH order that caused the ALT bumps | Its audit history | High pri not on hand, Late |
| SO-1050, SO-1051 | Drafts: no plan, no stock held | Orders → status DRAFT; try **Confirm** with preview | — |
| SO-1100 – SO-1123 | Steady BRK-100 business, 4 shipped; clean, no exceptions | Orders list | — |

Other things on record:

- **Receipts:** PO-BRK-1001 received in full. PO-BRK-1003 received short (90 of 100) and then received again, which
  changed nothing (idempotent). PO-ALT-2002 expedited with a reason.
- **Inventory:** opening balances and a cycle-count adjustment (−5 BRK-100 at MH), all in the ledger.
- **Exception workflow:** OPEN, ACKNOWLEDGED (SO-1008) and RESOLVED (SO-1004) states are all present.

## Things to try in the UI

1. **Cancel SO-1040** (HIGH ALT). Preview impact first: SO-1004, SO-1005 and SO-1016 get earlier promises.
2. **Receive PO-WHN-4001**: SO-1008 and SO-1018 move to on hand, and their overdue exceptions clear themselves.
3. **Reassign SO-1013 to TN-01**: the preview shows the promise moving from D+10 to tomorrow in Chennai (stock on
   hand plus TN's one handling day).
4. **Expedite PO-O2S-3001** back to D+2: SO-1006 and SO-1007 return to their original promise, so both the
   delay and the slip exceptions clear themselves (a slip resolves once the promise is back at its baseline).
5. **Confirm draft SO-1050** (HIGH): the preview shows it taking inbound ALT that SO-1005 was waiting on. SO-1005's
   date doesn't move, because it is already on the lead-time estimate, so it shows as a change to the plan, not a slip.
