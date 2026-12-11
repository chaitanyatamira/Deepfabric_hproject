// Mirrors backend/app/api/schemas.py. Dates are 'YYYY-MM-DD'; datetimes are ISO-8601 with offset.

export type Priority = 'LOW' | 'MED' | 'HIGH'
export type OrderStatus = 'DRAFT' | 'CONFIRMED' | 'FULFILLING' | 'SHIPPED' | 'CANCELED'
export type ReceiptStatus = 'PLANNED' | 'IN_TRANSIT' | 'RECEIVED' | 'CANCELED'
export type ExceptionStatus = 'OPEN' | 'ACKNOWLEDGED' | 'RESOLVED'
export type ExceptionType =
  | 'UNPROMISABLE'
  | 'INBOUND_CANCELED'
  | 'HIGH_PRI_NOT_ON_HAND'
  | 'LATE_VS_REQUESTED'
  | 'INBOUND_DELAYED'
  | 'RECEIPT_OVERDUE'
  | 'PROMISE_SLIPPED'
  | 'BACKORDERED'
  | 'OVERRIDE_UNSUPPORTED'
export type PromiseBasis = 'ON_HAND' | 'INBOUND' | 'ESTIMATED_LEAD_TIME' | 'UNPROMISABLE'

export interface Page<T> {
  items: T[]
  total: number
  limit: number
  offset: number
}

export interface ApiErrorBody {
  error: { code: string; message: string; details?: unknown }
}

export interface Location {
  id: number
  code: string
  name: string
  timezone: string | null
  handling_days: number
  is_active: boolean
  version: number
}

export interface Sku {
  id: number
  sku_code: string
  name: string
  uom: string | null
  lead_time_days: number | null
  is_active: boolean
  plan_version: number
  version: number
}

export interface Customer {
  id: number
  name: string
  preferred_location_id: number | null
  version: number
}

export interface Balance {
  sku_id: number
  location_id: number
  on_hand: number
  hard_reserved: number
  free_on_hand: number
  version: number
}

export interface AtpPoint {
  date: string
  cumulative_supply: number
  cumulative_allocated: number
  atp: number
}

export interface Atp {
  sku_id: number
  as_of: string
  locations: Record<string, AtpPoint[]>
}

export interface ReceiptHistory {
  change_type: string
  old_expected_arrival: string | null
  new_expected_arrival: string | null
  old_quantity: number | null
  new_quantity: number | null
  old_status: string | null
  new_status: string | null
  reason: string | null
  actor_id: number | null
  created_at: string
}

export interface Receipt {
  id: number
  receipt_number: string
  sku_id: number
  location_id: number
  quantity: number
  status: ReceiptStatus
  expected_arrival_time: string
  original_expected_arrival: string
  is_delayed: boolean
  received_qty: number | null
  received_at: string | null
  canceled_at: string | null
  cancel_reason: string | null
  version: number
  dependent_lines: number
  history?: ReceiptHistory[] | null
  already_received?: boolean | null
  already_canceled?: boolean | null
  ignored_stale?: boolean | null
}

export interface Peg {
  location_id: number
  source_type: 'ON_HAND' | 'RECEIPT'
  receipt_id: number | null
  receipt_number: string | null
  qty: number
  available_date: string
}

export interface Shipment {
  id: number
  order_id: number
  order_line_id: number
  sku_id: number
  location_id: number
  qty: number
  status: 'RELEASED' | 'SHIPPED' | 'CANCELED'
  released_at: string
  shipped_at: string | null
  canceled_at: string | null
  reason: string | null
  already_shipped?: boolean | null
}

export interface OrderLine {
  id: number
  line_no: number
  sku_id: number
  sku_code: string | null
  qty: number
  preferred_location_id: number | null
  released_qty: number
  shipped_qty: number
  canceled_qty: number
  open_qty: number
  planned_location_id: number | null
  allocated_qty: number
  pegged_qty: number
  short_qty: number
  backordered_qty: number
  promised_date: string | null
  promise_basis: PromiseBasis | null
  promise_reason: string | null
  override_date: string | null
  override_reason: string | null
  effective_promised_date: string | null
  deleted: boolean
  pegs: Peg[]
}

export interface ExceptionItem {
  id: number
  order_id: number
  order_number: string | null
  customer_name: string | null
  priority: Priority | null
  order_line_id: number
  sku_id: number
  type: ExceptionType
  severity: number
  status: ExceptionStatus
  receipt_id: number | null
  details: Record<string, unknown> | null
  first_detected_at: string
  last_evaluated_at: string
  acknowledged_by: number | null
  acknowledged_at: string | null
  ack_note: string | null
  resolved_at: string | null
  resolved_by: string | null
  resolution: string | null
  order_risk_score: number | null
}

export interface OrderSummary {
  id: number
  order_number: string
  customer_name: string
  customer_id: number | null
  priority: Priority
  status: OrderStatus
  requested_ship_date: string | null
  preferred_location_id: number | null
  confirmed_at: string | null
  closed_at: string | null
  promised_date: string | null
  risk_score: number
  open_exception_count: number
  exception_types: ExceptionType[]
  version: number
  created_at: string
}

export interface OrderDetail extends OrderSummary {
  cancel_reason: string | null
  lines: OrderLine[]
  shipments: Shipment[]
  exceptions: ExceptionItem[]
}

export interface ReassignResult {
  line: OrderLine
  previous_location_id: number | null
  previous_promised_date: string | null
  new_promised_date: string | null
}

export interface TimelineEvent {
  date: string | null
  at: string | null
  kind: 'ON_HAND' | 'RECEIPT' | 'DEMAND' | 'HISTORY' | 'LEDGER' | string
  qty: number | null
  ref: string | null
  detail: string
  this_order: boolean
}

export interface TimelineSection {
  line_id: number
  sku_id: number
  sku_code: string
  location_id: number | null
  location_code: string | null
  atp: AtpPoint[]
  events: TimelineEvent[]
}

export interface AuditEntry {
  id: number
  occurred_at: string
  actor_type: 'USER' | 'SYSTEM'
  actor_id: number | null
  action: string
  entity_type: string
  entity_id: number
  order_id: number | null
  sku_id: number | null
  location_id: number | null
  reason: string | null
  before_json: unknown
  after_json: unknown
  request_id: string | null
  ai_interaction_id: number | null
}

export interface PlanLineState {
  order_id: number
  order_number: string
  sku_id: number
  planned_location_id: number | null
  allocated_qty: number
  pegged_qty: number
  short_qty: number
  promised_date: string | null
  promise_basis: PromiseBasis | null
  promise_reason: string | null
  override_date: string | null
  qty: number
  open_qty: number
}

export interface PlanChange {
  line_id: number
  order_id: number
  order_number: string
  sku_id: number
  before: PlanLineState | null
  after: PlanLineState | null
}

export interface DryRun<T> {
  dry_run: true
  result: T
  plan_changes: PlanChange[]
}

// ---------------------------------------------------------------------------------------------- AI (RULES 11)

export type AiFeature = 'NOTE_TO_ACTIONS' | 'EXCEPTION_SUMMARY'
export type AiStatus = 'GENERATED' | 'FAILED' | 'REJECTED' | 'APPLIED'
export type AiActionKind =
  | 'EXPEDITE_RECEIPT'
  | 'REASSIGN_LOCATION'
  | 'SPLIT_SHIPMENT'
  | 'OVERRIDE_PROMISE'
  | 'CONTACT_CUSTOMER'
  | 'CONTACT_SUPPLIER'
  | 'ACKNOWLEDGE'
  | 'OTHER'

export interface ExceptionSummary {
  headline: string
  what_happened: string[]
  current_plan: string[]
  next_best_actions: { action: string; why: string; kind: AiActionKind; line_no: number | null }[]
  unverified_references: string[]
}

export interface ExceptionSummaryResult {
  interaction_id: number
  order_id: number
  order_number: string
  model: string
  generated_at: string
  summary: ExceptionSummary
}

export type ProposedActionType =
  | 'DELAY_RECEIPT'
  | 'EXPEDITE_RECEIPT'
  | 'CANCEL_RECEIPT'
  | 'REASSIGN_LINE'
  | 'SPLIT_SHIPMENT'
  | 'OVERRIDE_PROMISE'

export interface ProposedAction {
  id: string
  type: ProposedActionType
  label: string
  confidence: number
  source_quote: string
  reason: string
  applicable: boolean
  problem: string | null
  selected: boolean
  params: Record<string, unknown>
}

export interface AiReference {
  text: string
  entity_type: 'RECEIPT' | 'ORDER' | 'LOCATION' | 'SKU' | 'UNKNOWN'
  matched: string | null
  confidence: number
  reason: string
  low_confidence: boolean
}

export interface ActionPreview {
  results: { id: string; ok: boolean; error: { code: string; message: string } | null }[]
  plan_changes: PlanChange[]
  all_ok: boolean
}

export interface NoteProposal {
  summary: string
  references: AiReference[]
  actions: ProposedAction[]
  questions: string[]
  unverified_references: string[]
  preview: ActionPreview
}

export interface ApplyResult {
  applied_action_ids: string[]
  results: ({ id: string; label: string } & Record<string, unknown>)[]
  plan_changes: PlanChange[]
  already_applied: boolean
}

export interface AiInteractionSummary {
  id: number
  feature: AiFeature
  status: AiStatus
  order_id: number | null
  order_number: string | null
  user: string | null
  model: string
  prompt_version: string
  input_text: string | null
  error_message: string | null
  input_tokens: number | null
  output_tokens: number | null
  latency_ms: number | null
  decided_at: string | null
  created_at: string
}

export interface AiInteraction extends AiInteractionSummary {
  decided_by: string | null
  prompt_text: string
  context: unknown
  response_text: string | null
  proposal: NoteProposal | ExceptionSummary | null
  entity_versions: Record<string, number> | null
  apply_result: Omit<ApplyResult, 'already_applied'> | null
}
