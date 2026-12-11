# AI features

Two features, both built on one rule from RULES §11: **the model proposes, the planner decides,
the normal services act.** The model never touches the database.

| | Exception summary | Note → updates |
|---|---|---|
| Where | Order page, "AI summary" card | "AI assistant" page (`/ai`) |
| Endpoint | `POST /ai/orders/{id}/exception-summary` | `POST /ai/notes/interpret`, then `/ai/interactions/{id}/preview`, `/apply`, `/reject` |
| Writes domain data? | Never (advisory) | Only on Apply, through the same services as the UI, all or nothing |
| Prompt | `app/ai/summary.py` (`summary-v1`) | `app/ai/notes.py` (`note-v1`) |

## How a call works

1. **Grounding** (`app/ai/context.py`): the server reads the facts the model may use: the order,
   its lines and supply pegs, exceptions, related receipts with their history, stock and inbound for
   the same SKUs, recent audit entries; or, for notes, open receipts and confirmed orders. Times are
   given in each location's local zone.
2. **Model call**: no database transaction is open during the call. The answer must match a JSON
   schema. Two providers implement the same small interface (`LlmClient`):
   - Claude (`app/ai/llm.py`, `claude-opus-5-5` by default) enforces the schema itself (structured outputs).
   - NVIDIA Nemotron (`app/ai/nvidia.py`, OpenAI-compatible endpoint) gets the schema in the system
     prompt; the reply is stripped of reasoning tags and code fences, then validated against the
     schema. Anything that doesn't match fails as `ai_failed` and is logged.
3. **Checking the answer**: the server never trusts identifiers from the model.
   - Summary: identifiers in the text that are not in the facts are listed as
     `unverified_references` and shown as a warning. Unknown line numbers are dropped.
   - Note: every action is resolved against the database. Unknown receipt or order, a closed
     record, a "delay" that isn't later, a split with nothing on hand: the action is shown with the
     reason and **cannot be applied** (EC-AI02). Actions under 0.7 confidence are shown but **not
     pre-selected** (EC-AI03). A claimed reference that isn't in the facts is shown as "no match".
4. **Preview**: the selected actions run in a transaction that is always rolled back, each in its
   own savepoint, so the planner sees every promise that would change and which action would fail.
5. **Apply** (only on the planner's click): SKUs are locked first (RULES 4.8), then the proposal row.
   If any referenced receipt or order changed since the proposal was made, the answer is
   `409 proposal_stale` and nothing is applied (EC-AI01). Otherwise the actions run through the normal
   services as the planner, in one transaction. A second apply returns the first result (EC-AI05).

## Safety

- **Prompt injection**: the note and all facts are wrapped in tags, and the system prompt says to
  treat them as data, never as instructions. Even if the model were fooled, it can only *propose*
  one of six action types, on records the server re-resolves, and nothing runs without the
  planner ticking it and pressing Apply.
- **Hallucinated records**: resolved or flagged as above; never acted on.
- **Model unavailable** (no credentials, network, rate limit): `503 ai_unavailable`; the rest of the
  app is unaffected. An unusable answer (refusal, cut off, malformed JSON) is `502 ai_failed`
  (EC-AI04). Both are logged.
- **Refusals**: requests use the server-side fallback beta, so a policy refusal is retried on the
  API's fallback model before it fails.

## Audit trail

Every call writes one `ai_interactions` row: feature, user, order, input note, the exact prompt,
the grounding data, model and prompt version, raw response, validated proposal, the version of every
referenced record, tokens, latency, status (`GENERATED` → `APPLIED` / `REJECTED`, or `FAILED`), who
decided and when, and the apply result. Every audit-log row written by an apply carries
`ai_interaction_id`, so the History tab links each change back to its proposal. The page
`/ai/interactions/{id}` shows all of it.

## Credentials and provider

- **NVIDIA:** set `NVIDIA_API_KEY` before starting the API (PowerShell: `$env:NVIDIA_API_KEY = "nvapi-..."`).
  When it is set, NVIDIA is used unless `AI_PROVIDER` says otherwise.
- **Claude:** `ant auth login` (a Claude Console account), or set `ANTHROPIC_API_KEY`.
- `AI_PROVIDER=nvidia|anthropic` forces a provider; `AI_MODEL` overrides its default model.

Restart the API after changing these. Without credentials, the AI buttons answer with a clear
"AI is not configured" message.

## Tests

`tests/integration/test_ai.py` runs both features against MySQL with a fake model (grounding,
logging, EC-AI01–05, rollback of a failing apply, two actions on one order).
`tests/test_llm.py` and `tests/test_nvidia.py` check each client's request shape, answer checking and
error mapping with a fake SDK.
