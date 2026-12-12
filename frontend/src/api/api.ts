import { createApi, fetchBaseQuery, type BaseQueryFn, type FetchArgs, type FetchBaseQueryError } from '@reduxjs/toolkit/query/react'
import type { RootState } from '../app/store'
import { tokenRejected } from '../features/auth/authSlice'
import type {
  AiFeature,
  AiInteraction,
  AiInteractionSummary,
  AiStatus,
  ActionPreview,
  ApplyResult,
  Atp,
  AuditEntry,
  Balance,
  Customer,
  DryRun,
  ExceptionSummaryResult,
  ExceptionItem,
  ExceptionType,
  Location,
  OrderDetail,
  OrderStatus,
  OrderSummary,
  Page,
  Priority,
  ReassignResult,
  Receipt,
  ReceiptStatus,
  Shipment,
  Sku,
  TimelineSection,
} from './types'

export const API_BASE = import.meta.env.VITE_API_BASE ?? '/api/v1'

/** Anything that can change the plan invalidates every plan-derived view. */
export const PLAN_TAGS = ['Order', 'Exception', 'Receipt', 'Inventory', 'Atp', 'Timeline', 'Audit', 'Sku'] as const
type Tag = (typeof PLAN_TAGS)[number] | 'Location' | 'Customer' | 'AiLog'

/** Mutations that support `?dry_run=true` take this flag; a dry run returns DryRun<T> and invalidates nothing. */
export interface DryRunnable {
  dryRun?: boolean
}
export type Maybe<T> = T | DryRun<T>
export const isDryRun = <T,>(r: Maybe<T>): r is DryRun<T> =>
  typeof r === 'object' && r !== null && (r as DryRun<T>).dry_run === true

/** Creates take an Idempotency-Key so a double submit or retry never duplicates. */
export interface Idempotent {
  idempotencyKey?: string
}

const planInvalidation = (_r: unknown, _e: unknown, arg: DryRunnable | void) =>
  arg && (arg as DryRunnable).dryRun ? [] : [...PLAN_TAGS]

function mut(url: string, method: string, body: unknown, a: DryRunnable & Idempotent = {}): FetchArgs {
  const params: Record<string, string> = {}
  if (a.dryRun) params.dry_run = 'true'
  return {
    url,
    method,
    body: body === undefined ? undefined : body,
    params,
    headers: a.idempotencyKey ? { 'Idempotency-Key': a.idempotencyKey } : undefined,
  }
}

export interface OrderListArgs {
  q?: string
  status?: OrderStatus[]
  priority?: Priority[]
  exception_type?: ExceptionType[]
  sku_id?: number
  location_id?: number
  promised_from?: string
  promised_to?: string
  requested_from?: string
  requested_to?: string
  sort?: string
  limit?: number
  offset?: number
}

export interface ExceptionListArgs {
  status?: 'ACTIVE' | 'OPEN' | 'ACKNOWLEDGED' | 'RESOLVED' | 'ALL'
  type?: ExceptionType[]
  priority?: Priority[]
  order_id?: number
  sku_id?: number
  receipt_id?: number
  sort?: string
  limit?: number
  offset?: number
}

export interface ReceiptListArgs {
  sku_id?: number
  location_id?: number
  status?: ReceiptStatus[]
  q?: string
  limit?: number
  offset?: number
}

export interface NewOrderBody {
  order_number: string
  customer_name: string
  customer_id?: number | null
  priority: Priority
  requested_ship_date?: string | null
  preferred_location_id?: number | null
  lines: { sku_id: number; qty: number; preferred_location_id?: number | null }[]
  confirm: boolean
}

export interface NewReceiptBody {
  receipt_number: string
  sku_id: number
  location_id: number
  quantity: number
  expected_arrival_time: string
  status: 'PLANNED' | 'IN_TRANSIT'
}

/** Drop undefined/empty values so FastAPI sees absent params, and arrays become repeated keys. */
export function cleanParams(o: object): Record<string, string | number | boolean | (string | number)[]> {
  const out: Record<string, string | number | boolean | (string | number)[]> = {}
  for (const [k, v] of Object.entries(o)) {
    if (v === undefined || v === null || v === '') continue
    if (Array.isArray(v) && v.length === 0) continue
    out[k] = v
  }
  return out
}

function toSearch(o: object): string {
  const sp = new URLSearchParams()
  for (const [k, v] of Object.entries(cleanParams(o))) {
    if (Array.isArray(v)) v.forEach((x) => sp.append(k, String(x)))
    else sp.append(k, String(v))
  }
  const s = sp.toString()
  return s ? `?${s}` : ''
}

const rawBaseQuery = fetchBaseQuery({
  baseUrl: API_BASE,
  prepareHeaders: (headers, { getState }) => {
    const token = (getState() as RootState).auth.token
    if (token) headers.set('Authorization', `Bearer ${token}`)
    return headers
  },
})

/** A 401 means the token is gone or wrong: drop it so the app shows the sign-in screen. */
const baseQuery: BaseQueryFn<string | FetchArgs, unknown, FetchBaseQueryError> = async (args, apiCtx, extra) => {
  const result = await rawBaseQuery(args, apiCtx, extra)
  if (result.error?.status === 401) apiCtx.dispatch(tokenRejected())
  return result
}

export const api = createApi({
  reducerPath: 'api',
  baseQuery,
  tagTypes: [...PLAN_TAGS, 'Location', 'Customer', 'AiLog'] as Tag[],
  endpoints: (b) => ({
    // ------------------------------------------------------------------ catalog
    health: b.query<{ status: string }, void>({ query: () => '/health' }),
    locations: b.query<Location[], void>({ query: () => '/locations', providesTags: ['Location'] }),
    location: b.query<Location, number>({ query: (id) => `/locations/${id}`, providesTags: ['Location'] }),
    createLocation: b.mutation<Location, Idempotent & { body: Omit<Location, 'id' | 'version'> }>({
      query: ({ body, ...a }) => mut('/locations', 'POST', body, a),
      invalidatesTags: ['Location'],
    }),
    updateLocation: b.mutation<Location, { id: number; body: Partial<Location> & { expected_version: number } }>({
      query: ({ id, body }) => mut(`/locations/${id}`, 'PATCH', body),
      invalidatesTags: ['Location', ...PLAN_TAGS],
    }),
    skus: b.query<Sku[], { q?: string; include_inactive?: boolean } | void>({
      query: (a) => `/skus${toSearch(a ?? {})}`,
      providesTags: ['Sku'],
    }),
    sku: b.query<Sku, number>({ query: (id) => `/skus/${id}`, providesTags: ['Sku'] }),
    createSku: b.mutation<Sku, Idempotent & { body: { sku_code: string; name: string; uom?: string | null; lead_time_days?: number | null } }>({
      query: ({ body, ...a }) => mut('/skus', 'POST', body, a),
      invalidatesTags: ['Sku'],
    }),
    updateSku: b.mutation<Sku, { id: number; body: Partial<Sku> & { expected_version: number } }>({
      query: ({ id, body }) => mut(`/skus/${id}`, 'PATCH', body),
      invalidatesTags: [...PLAN_TAGS],
    }),
    atp: b.query<Atp, number>({ query: (id) => `/skus/${id}/atp`, providesTags: ['Atp'] }),
    customers: b.query<Customer[], void>({ query: () => '/customers', providesTags: ['Customer'] }),

    // ------------------------------------------------------------------ inventory
    balances: b.query<Balance[], { sku_id?: number; location_id?: number } | void>({
      query: (a) => `/inventory${toSearch(a ?? {})}`,
      providesTags: ['Inventory'],
    }),
    adjustInventory: b.mutation<
      Maybe<Balance>,
      DryRunnable & Idempotent & { body: { sku_id: number; location_id: number; delta: number; reason: string; expected_version?: number } }
    >({
      query: ({ body, ...a }) => mut('/inventory/adjustments', 'POST', body, a),
      invalidatesTags: planInvalidation,
    }),

    // ------------------------------------------------------------------ receipts
    receipts: b.query<Page<Receipt>, ReceiptListArgs>({
      query: (a) => `/receipts${toSearch(a)}`,
      providesTags: ['Receipt'],
    }),
    receipt: b.query<Receipt, number>({ query: (id) => `/receipts/${id}`, providesTags: ['Receipt'] }),
    createReceipt: b.mutation<Receipt, Idempotent & { body: NewReceiptBody }>({
      query: ({ body, ...a }) => mut('/receipts', 'POST', body, a),
      invalidatesTags: [...PLAN_TAGS],
    }),
    updateReceipt: b.mutation<
      Maybe<Receipt>,
      DryRunnable & {
        id: number
        body: { expected_version: number; expected_arrival_time?: string; quantity?: number; status?: 'PLANNED' | 'IN_TRANSIT'; reason?: string }
      }
    >({
      query: ({ id, body, ...a }) => mut(`/receipts/${id}`, 'PATCH', body, a),
      invalidatesTags: planInvalidation,
    }),
    receiveReceipt: b.mutation<Receipt, { id: number; received_qty?: number }>({
      query: ({ id, received_qty }) => mut(`/receipts/${id}/receive`, 'POST', received_qty ? { received_qty } : {}),
      invalidatesTags: [...PLAN_TAGS],
    }),
    cancelReceipt: b.mutation<Maybe<Receipt>, DryRunnable & { id: number; body: { reason: string; expected_version?: number } }>({
      query: ({ id, body, ...a }) => mut(`/receipts/${id}/cancel`, 'POST', body, a),
      invalidatesTags: planInvalidation,
    }),
    expediteReceipt: b.mutation<
      Maybe<Receipt>,
      DryRunnable & { id: number; body: { new_arrival_time: string; reason: string; expected_version: number } }
    >({
      query: ({ id, body, ...a }) => mut(`/receipts/${id}/expedite`, 'POST', body, a),
      invalidatesTags: planInvalidation,
    }),

    // ------------------------------------------------------------------ orders
    orders: b.query<Page<OrderSummary>, OrderListArgs>({
      query: (a) => `/orders${toSearch(a)}`,
      providesTags: ['Order'],
    }),
    order: b.query<OrderDetail, number>({ query: (id) => `/orders/${id}`, providesTags: ['Order'] }),
    timeline: b.query<TimelineSection[], number>({ query: (id) => `/orders/${id}/timeline`, providesTags: ['Timeline'] }),
    createOrder: b.mutation<OrderDetail, Idempotent & { body: NewOrderBody }>({
      query: ({ body, ...a }) => mut('/orders', 'POST', body, a),
      invalidatesTags: [...PLAN_TAGS],
    }),
    updateOrder: b.mutation<
      Maybe<OrderDetail>,
      DryRunnable & {
        id: number
        body: { expected_version: number; customer_name?: string; priority?: Priority; requested_ship_date?: string | null; preferred_location_id?: number | null }
      }
    >({
      query: ({ id, body, ...a }) => mut(`/orders/${id}`, 'PATCH', body, a),
      invalidatesTags: planInvalidation,
    }),
    deleteDraftOrder: b.mutation<void, { id: number; expected_version: number }>({
      query: ({ id, expected_version }) => ({ url: `/orders/${id}`, method: 'DELETE', params: { expected_version } }),
      invalidatesTags: [...PLAN_TAGS],
    }),
    confirmOrder: b.mutation<Maybe<OrderDetail>, DryRunnable & { id: number; expected_version: number }>({
      query: ({ id, expected_version, ...a }) => mut(`/orders/${id}/confirm`, 'POST', { expected_version }, a),
      invalidatesTags: planInvalidation,
    }),
    cancelOrder: b.mutation<Maybe<OrderDetail>, DryRunnable & { id: number; body: { reason: string; expected_version: number } }>({
      query: ({ id, body, ...a }) => mut(`/orders/${id}/cancel`, 'POST', body, a),
      invalidatesTags: planInvalidation,
    }),
    addLine: b.mutation<
      Maybe<OrderDetail>,
      DryRunnable & { id: number; body: { expected_version: number; sku_id: number; qty: number; preferred_location_id?: number | null } }
    >({
      query: ({ id, body, ...a }) => mut(`/orders/${id}/lines`, 'POST', body, a),
      invalidatesTags: planInvalidation,
    }),
    updateLine: b.mutation<
      Maybe<OrderDetail>,
      DryRunnable & { id: number; lineId: number; body: { expected_version: number; qty?: number; preferred_location_id?: number | null } }
    >({
      query: ({ id, lineId, body, ...a }) => mut(`/orders/${id}/lines/${lineId}`, 'PATCH', body, a),
      invalidatesTags: planInvalidation,
    }),
    deleteLine: b.mutation<Maybe<OrderDetail>, DryRunnable & { id: number; lineId: number; expected_version: number }>({
      query: ({ id, lineId, expected_version, dryRun }) => ({
        url: `/orders/${id}/lines/${lineId}`,
        method: 'DELETE',
        params: dryRun ? { expected_version, dry_run: 'true' } : { expected_version },
      }),
      invalidatesTags: planInvalidation,
    }),
    releaseLine: b.mutation<
      Maybe<Shipment>,
      DryRunnable & Idempotent & { id: number; lineId: number; body: { qty: number; reason?: string; expected_version?: number } }
    >({
      query: ({ id, lineId, body, ...a }) => mut(`/orders/${id}/lines/${lineId}/release`, 'POST', body, a),
      invalidatesTags: planInvalidation,
    }),
    shipShipment: b.mutation<Shipment, number>({
      query: (shipmentId) => mut(`/shipments/${shipmentId}/ship`, 'POST', undefined),
      invalidatesTags: [...PLAN_TAGS],
    }),
    setOverride: b.mutation<
      Maybe<OrderDetail>,
      DryRunnable & { id: number; lineId: number; body: { override_date: string; reason: string; expected_version: number } }
    >({
      query: ({ id, lineId, body, ...a }) => mut(`/orders/${id}/lines/${lineId}/override`, 'PUT', body, a),
      invalidatesTags: planInvalidation,
    }),
    clearOverride: b.mutation<OrderDetail, { id: number; lineId: number; expected_version: number }>({
      query: ({ id, lineId, expected_version }) => ({
        url: `/orders/${id}/lines/${lineId}/override`,
        method: 'DELETE',
        params: { expected_version },
      }),
      invalidatesTags: [...PLAN_TAGS],
    }),
    reassignLine: b.mutation<
      Maybe<ReassignResult>,
      DryRunnable & { id: number; lineId: number; body: { location_id: number; reason: string; expected_version: number; force?: boolean } }
    >({
      query: ({ id, lineId, body, ...a }) => mut(`/orders/${id}/lines/${lineId}/reassign`, 'POST', body, a),
      invalidatesTags: planInvalidation,
    }),

    // ------------------------------------------------------------------ exceptions & audit
    exceptions: b.query<Page<ExceptionItem>, ExceptionListArgs>({
      query: (a) => `/exceptions${toSearch(a)}`,
      providesTags: ['Exception'],
    }),
    acknowledgeException: b.mutation<ExceptionItem, { id: number; note?: string }>({
      query: ({ id, note }) => mut(`/exceptions/${id}/acknowledge`, 'POST', { note: note || null }),
      invalidatesTags: ['Exception', 'Order', 'Audit'],
    }),
    resolveException: b.mutation<ExceptionItem, { id: number; note?: string }>({
      query: ({ id, note }) => mut(`/exceptions/${id}/resolve`, 'POST', { note: note || null }),
      invalidatesTags: ['Exception', 'Order', 'Audit'],
    }),
    audit: b.query<
      Page<AuditEntry>,
      { entity_type?: string; entity_id?: number; order_id?: number; sku_id?: number; limit?: number; offset?: number }
    >({
      query: (a) => `/audit${toSearch(a)}`,
      providesTags: ['Audit'],
    }),

    // ------------------------------------------------------------------ AI (proposals only; apply is explicit)
    exceptionSummary: b.mutation<ExceptionSummaryResult, number>({
      query: (orderId) => ({ url: `/ai/orders/${orderId}/exception-summary`, method: 'POST' }),
      invalidatesTags: ['AiLog'],
    }),
    interpretNote: b.mutation<AiInteraction, { text: string; order_id?: number | null }>({
      query: (body) => ({ url: '/ai/notes/interpret', method: 'POST', body }),
      invalidatesTags: ['AiLog'],
    }),
    previewProposal: b.mutation<ActionPreview, { id: number; action_ids: string[] }>({
      query: ({ id, action_ids }) => ({ url: `/ai/interactions/${id}/preview`, method: 'POST', body: { action_ids } }),
    }),
    applyProposal: b.mutation<ApplyResult, { id: number; action_ids: string[] }>({
      query: ({ id, action_ids }) => ({ url: `/ai/interactions/${id}/apply`, method: 'POST', body: { action_ids } }),
      invalidatesTags: [...PLAN_TAGS, 'AiLog'],
    }),
    rejectProposal: b.mutation<void, number>({
      query: (id) => ({ url: `/ai/interactions/${id}/reject`, method: 'POST' }),
      invalidatesTags: ['AiLog'],
    }),
    aiInteractions: b.query<
      Page<AiInteractionSummary>,
      { feature?: AiFeature; order_id?: number; status?: AiStatus; limit?: number; offset?: number }
    >({
      query: (a) => `/ai/interactions${toSearch(a)}`,
      providesTags: ['AiLog'],
    }),
    aiInteraction: b.query<AiInteraction, number>({
      query: (id) => `/ai/interactions/${id}`,
      providesTags: ['AiLog'],
    }),
  }),
})

export const {
  useHealthQuery,
  useLocationsQuery,
  useLocationQuery,
  useCreateLocationMutation,
  useUpdateLocationMutation,
  useSkusQuery,
  useSkuQuery,
  useCreateSkuMutation,
  useUpdateSkuMutation,
  useAtpQuery,
  useCustomersQuery,
  useBalancesQuery,
  useAdjustInventoryMutation,
  useReceiptsQuery,
  useCreateReceiptMutation,
  useUpdateReceiptMutation,
  useReceiveReceiptMutation,
  useCancelReceiptMutation,
  useExpediteReceiptMutation,
  useOrdersQuery,
  useOrderQuery,
  useTimelineQuery,
  useCreateOrderMutation,
  useUpdateOrderMutation,
  useDeleteDraftOrderMutation,
  useConfirmOrderMutation,
  useCancelOrderMutation,
  useAddLineMutation,
  useUpdateLineMutation,
  useDeleteLineMutation,
  useReleaseLineMutation,
  useShipShipmentMutation,
  useSetOverrideMutation,
  useClearOverrideMutation,
  useReassignLineMutation,
  useExceptionsQuery,
  useAcknowledgeExceptionMutation,
  useResolveExceptionMutation,
  useAuditQuery,
  useExceptionSummaryMutation,
  useInterpretNoteMutation,
  usePreviewProposalMutation,
  useApplyProposalMutation,
  useRejectProposalMutation,
  useAiInteractionsQuery,
  useAiInteractionQuery,
} = api
