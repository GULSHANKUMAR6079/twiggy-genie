import type { Cart, Order, OrderPreview, ToolTrace } from './types'

export type PreviewCardStatus =
  | { kind: 'placed'; orderId: string }
  | { kind: 'invalidated'; reason: string }
  | { kind: 'expired'; reason: string }
  | { kind: 'superseded'; reason: string }
  | { kind: 'actionable' }

const TERMINAL_INVALIDATION_CODES = new Set([
  'CONFIRMATION_EXPIRED',
  'CONFIRMATION_ALREADY_USED',
  'CONFIRMATION_NOT_FOUND',
  'CART_MODIFIED_AFTER_PREVIEW',
  'PRICE_CHANGED_AFTER_PREVIEW',
])

/**
 * Resolve the authoritative confirmation_id consumed by an order placement event.
 * Prefers the backend-returned `order.confirmation_id`, falling back strictly to a
 * succeeded `place_order` tool trace from the same turn — never stale React state.
 */
export function resolvePlacedConfirmationId(
  order: Pick<Order, 'id' | 'confirmation_id'>,
  turnToolTraces: readonly Pick<ToolTrace, 'tool_name' | 'status' | 'arguments'>[] = [],
): string | null {
  if (typeof order.confirmation_id === 'string' && order.confirmation_id.trim()) {
    return order.confirmation_id.trim()
  }
  for (let i = turnToolTraces.length - 1; i >= 0; i -= 1) {
    const trace = turnToolTraces[i]
    if (trace.tool_name === 'place_order' && trace.status === 'success') {
      const cid = trace.arguments?.confirmation_id
      if (typeof cid === 'string' && cid.trim()) {
        return cid.trim()
      }
    }
  }
  return null
}

/**
 * Reconcile placed confirmation mappings from authoritative backend order history
 * so page reloads and conversation switches reflect consumed previews accurately.
 */
export function mergePlacedFromOrders(
  prev: Record<string, string>,
  orders: readonly Pick<Order, 'id' | 'confirmation_id'>[],
): Record<string, string> {
  let changed = false
  const next = { ...prev }
  for (const order of orders) {
    const cid = typeof order.confirmation_id === 'string' ? order.confirmation_id.trim() : ''
    if (cid && order.id && next[cid] !== order.id) {
      next[cid] = order.id
      changed = true
    }
  }
  return changed ? next : prev
}

/**
 * Reconcile public Order Numbers (e.g. TG-10482) keyed by confirmation_id so
 * order confirmation banners show customer-friendly order numbers instead of raw UUIDs.
 */
export function mergeOrderNumbersFromOrders(
  prev: Record<string, string>,
  orders: readonly Pick<Order, 'confirmation_id' | 'order_number'>[],
): Record<string, string> {
  let changed = false
  const next = { ...prev }
  for (const order of orders) {
    const cid = typeof order.confirmation_id === 'string' ? order.confirmation_id.trim() : ''
    const num = typeof order.order_number === 'string' ? order.order_number.trim() : ''
    if (cid && num && next[cid] !== num) {
      next[cid] = num
      changed = true
    }
  }
  return changed ? next : prev
}

/**
 * Apply a confirmed order placement to preview tracking state.
 */
export function applyOrderPlaced(
  prevPlaced: Record<string, string>,
  prevInvalidated: Record<string, string>,
  confirmationId: string | null,
  orderId: string | null | undefined,
): { placed: Record<string, string>; invalidated: Record<string, string> } {
  if (!confirmationId || !orderId) {
    return { placed: prevPlaced, invalidated: prevInvalidated }
  }
  const placed =
    prevPlaced[confirmationId] === orderId
      ? prevPlaced
      : { ...prevPlaced, [confirmationId]: orderId }
  if (confirmationId in prevInvalidated) {
    const invalidated = { ...prevInvalidated }
    delete invalidated[confirmationId]
    return { placed, invalidated }
  }
  return { placed, invalidated: prevInvalidated }
}

/**
 * Handle a failed or rejected order placement without EVER falsely marking a
 * rejected confirmation as placed. Only reconciles `placed` if the backend itself
 * reports `CONFIRMATION_ALREADY_USED` with an authoritative `order_id`.
 */
export function applyOrderPlaceFailure(
  prevPlaced: Record<string, string>,
  prevInvalidated: Record<string, string>,
  confirmationId: string,
  errorCode: string | undefined,
  errorMessage: string,
  errorDetails?: Record<string, unknown>,
): {
  placed: Record<string, string>
  invalidated: Record<string, string>
  shouldClearActivePreview: boolean
  shouldRefreshState: boolean
} {
  if (
    errorCode === 'CONFIRMATION_ALREADY_USED' &&
    typeof errorDetails?.order_id === 'string' &&
    errorDetails.order_id.trim()
  ) {
    const reconciled = applyOrderPlaced(
      prevPlaced,
      prevInvalidated,
      confirmationId,
      errorDetails.order_id.trim(),
    )
    return {
      ...reconciled,
      shouldClearActivePreview: true,
      shouldRefreshState: true,
    }
  }

  if (errorCode && TERMINAL_INVALIDATION_CODES.has(errorCode)) {
    return {
      placed: prevPlaced,
      invalidated: { ...prevInvalidated, [confirmationId]: errorMessage },
      shouldClearActivePreview: true,
      shouldRefreshState: true,
    }
  }

  // Transient or policy-reconfirm errors (e.g. HIGH_VALUE_CONFIRMATION_REQUIRED, network error)
  // keep the card unplaced and intact without mutating placed/invalidated state.
  return {
    placed: prevPlaced,
    invalidated: prevInvalidated,
    shouldClearActivePreview: false,
    shouldRefreshState: false,
  }
}

/**
 * Compute authoritative visual & action status for an OrderPreviewCard.
 */
export function getPreviewCardStatus(
  preview: Pick<OrderPreview, 'confirmation_id' | 'cart_version' | 'expires_at'>,
  opts: {
    placedByConfirmation: Record<string, string>
    invalidatedByConfirmation?: Record<string, string>
    cart?: Pick<Cart, 'version' | 'items'> | null
    latestPreviewConfirmationId?: string | null
    nowMs?: number
  },
): PreviewCardStatus {
  const placedOrderId = opts.placedByConfirmation[preview.confirmation_id]
  if (placedOrderId) {
    return { kind: 'placed', orderId: placedOrderId }
  }

  const invalidReason = opts.invalidatedByConfirmation?.[preview.confirmation_id]
  if (invalidReason) {
    return { kind: 'invalidated', reason: invalidReason }
  }

  const nowMs = opts.nowMs ?? Date.now()
  const expiresMs = Date.parse(preview.expires_at)
  if (!Number.isNaN(expiresMs) && expiresMs <= nowMs) {
    return { kind: 'expired', reason: 'Preview expired — generate a new preview' }
  }

  if (
    opts.latestPreviewConfirmationId &&
    opts.latestPreviewConfirmationId !== preview.confirmation_id
  ) {
    return { kind: 'superseded', reason: 'Superseded by a newer preview — use the latest preview' }
  }

  if (opts.cart && opts.cart.version !== preview.cart_version) {
    return {
      kind: 'superseded',
      reason: 'Cart changed after this preview — generate a new preview',
    }
  }

  return { kind: 'actionable' }
}
