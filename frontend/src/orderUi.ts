import type { Order, OrderStatusEvent } from './types'

export type OrderStatusCode = Order['status']
export type ForwardOrderStage = 'PLACED' | 'ACCEPTED' | 'PREPARING' | 'OUT_FOR_DELIVERY' | 'DELIVERED'

export const ORDER_STATUS_LABELS: Record<OrderStatusCode, string> = {
  PLACED: 'Order Placed',
  ACCEPTED: 'Order Confirmed',
  PREPARING: 'Preparing Your Food',
  OUT_FOR_DELIVERY: 'Out for Delivery',
  DELIVERED: 'Delivered',
  CANCELLED: 'Cancelled',
}

export const ORDER_STAGE_DEFAULT_NOTES: Record<OrderStatusCode, string> = {
  PLACED: "We've received your order and sent it to the restaurant.",
  ACCEPTED: 'The restaurant confirmed your order.',
  PREPARING: 'The kitchen is preparing your food.',
  OUT_FOR_DELIVERY: 'Your order is on the way to your doorstep.',
  DELIVERED: 'Your order has been delivered.',
  CANCELLED: 'Your order has been cancelled.',
}

export const TIMELINE_STAGES: readonly { status: ForwardOrderStage; label: string }[] = [
  { status: 'PLACED', label: 'Order Placed' },
  { status: 'ACCEPTED', label: 'Order Confirmed' },
  { status: 'PREPARING', label: 'Preparing Your Food' },
  { status: 'OUT_FOR_DELIVERY', label: 'Out for Delivery' },
  { status: 'DELIVERED', label: 'Delivered' },
] as const

const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i

export function isRawUuid(value: string | null | undefined): boolean {
  return Boolean(value && UUID_RE.test(value.trim()))
}

export function getCustomerStatusLabel(status: string, serverLabel?: string | null): string {
  const key = status.trim().toUpperCase() as OrderStatusCode
  if (key in ORDER_STATUS_LABELS) {
    return ORDER_STATUS_LABELS[key]
  }
  if (serverLabel && serverLabel.trim()) {
    return serverLabel.trim()
  }
  return 'Order Updated'
}

/**
 * Format the server-issued public Order Number (e.g. "TG-10482" -> "Order #TG-10482").
 * Never renders a raw internal UUID.
 */
export function formatOrderNumber(orderNumber?: string | null): string {
  const raw = (orderNumber || '').trim()
  if (!raw || isRawUuid(raw)) {
    return 'Order'
  }
  const normalized = raw.replace(/^order\s*/i, '').replace(/^#+/, '').trim().toUpperCase()
  return normalized ? `Order #${normalized}` : 'Order'
}

export function getPublicOrderCode(orderNumber?: string | null): string | null {
  const raw = (orderNumber || '').trim()
  if (!raw || isRawUuid(raw)) return null
  const normalized = raw.replace(/^order\s*/i, '').replace(/^#+/, '').trim().toUpperCase()
  return normalized || null
}

export function isOrderActive(status: OrderStatusCode): boolean {
  return status !== 'DELIVERED' && status !== 'CANCELLED'
}

export type TimelineStageState = 'completed' | 'current' | 'upcoming'

export interface TimelineStageView {
  status: ForwardOrderStage
  label: string
  state: TimelineStageState
  timestampIso: string | null
}

export interface OrderTimelineModel {
  stages: TimelineStageView[]
  progressPercent: number
}

/**
 * Build the 5-stage customer delivery timeline strictly from authoritative order status
 * and actual persisted event timestamps (never fabricates timestamps or progress).
 */
export function buildOrderTimeline(order: Pick<Order, 'status' | 'events'>): OrderTimelineModel {
  const eventTimestampByStage = new Map<string, string>()
  const sortedEvents = [...(order.events || [])].sort(
    (a, b) => Date.parse(a.occurred_at) - Date.parse(b.occurred_at),
  )
  for (const ev of sortedEvents) {
    const code = ev.to_status.trim().toUpperCase()
    if (!eventTimestampByStage.has(code) && ev.occurred_at) {
      eventTimestampByStage.set(code, ev.occurred_at)
    }
  }

  const currentIdx = TIMELINE_STAGES.findIndex((s) => s.status === order.status)
  const isDelivered = order.status === 'DELIVERED'

  const stages: TimelineStageView[] = TIMELINE_STAGES.map((stage, idx) => {
    let state: TimelineStageState
    if (isDelivered) {
      state = 'completed'
    } else if (currentIdx < 0) {
      state = eventTimestampByStage.has(stage.status) ? 'completed' : 'upcoming'
    } else if (idx < currentIdx) {
      state = 'completed'
    } else if (idx === currentIdx) {
      state = 'current'
    } else {
      state = 'upcoming'
    }

    return {
      status: stage.status,
      label: stage.label,
      state,
      timestampIso: eventTimestampByStage.get(stage.status) ?? null,
    }
  })

  const progressPercent = isDelivered
    ? 100
    : currentIdx > 0
      ? Math.round((currentIdx / (TIMELINE_STAGES.length - 1)) * 100)
      : 0

  return { stages, progressPercent }
}

export interface ActivityItemView {
  label: string
  description: string
  occurredAtIso: string
  toStatus: string
}

/**
 * Convert persisted status events into customer-friendly activity rows while keeping
 * complete chronological history and actual timestamps intact.
 */
export function formatOrderActivityEvents(events: readonly OrderStatusEvent[]): ActivityItemView[] {
  const sorted = [...(events || [])].sort(
    (a, b) => Date.parse(a.occurred_at) - Date.parse(b.occurred_at),
  )
  return sorted.map((ev) => {
    const code = ev.to_status.trim().toUpperCase() as OrderStatusCode
    const label = getCustomerStatusLabel(code, ev.status_label)
    const rawNote = (ev.note || '').trim()
    const isTechnicalNote =
      !rawNote ||
      /^simulated transition to\b/i.test(rawNote) ||
      /^cancelled from genie web ui$/i.test(rawNote) ||
      /^order confirmed and placed\.?$/i.test(rawNote)
    const description = isTechnicalNote
      ? ORDER_STAGE_DEFAULT_NOTES[code] ?? 'Order status updated.'
      : rawNote
    return {
      label,
      description,
      occurredAtIso: ev.occurred_at,
      toStatus: code,
    }
  })
}

export function getRestaurantMonogram(name: string): string {
  const words = (name || '')
    .replace(/[^A-Za-z0-9\s]/g, ' ')
    .trim()
    .split(/\s+/)
    .filter((w) => /[A-Za-z]/.test(w))
  if (words.length === 0) return 'TG'
  if (words.length === 1) return words[0].slice(0, 2).toUpperCase()
  return `${words[0][0]}${words[1][0]}`.toUpperCase()
}

export function formatOrderDateTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return ''
  return dt.toLocaleString('en-IN', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
  })
}

export function formatClockTime(iso: string | null | undefined): string {
  if (!iso) return ''
  const dt = new Date(iso)
  if (Number.isNaN(dt.getTime())) return ''
  return dt.toLocaleTimeString('en-IN', {
    hour: 'numeric',
    minute: '2-digit',
  })
}

export interface DeliveryEstimateView {
  label: string
  primaryText: string
  secondaryText: string | null
}

/**
 * Format the customer-facing delivery estimate or completion timestamp clearly,
 * preserving authoritative backend ETA and event timestamps without fabricating values.
 */
export function getDeliveryEstimateView(
  order: Pick<
    Order,
    'status' | 'placed_at' | 'eta_minutes' | 'estimated_delivery_at' | 'cancelled_at' | 'cancellation_reason' | 'events'
  >,
): DeliveryEstimateView {
  if (order.status === 'DELIVERED') {
    const deliveredEvent = [...(order.events || [])]
      .reverse()
      .find((ev) => ev.to_status === 'DELIVERED')
    const deliveredClock = formatClockTime(deliveredEvent?.occurred_at)
    return {
      label: 'Delivered',
      primaryText: deliveredClock ? `Delivered at ${deliveredClock}` : 'Order delivered',
      secondaryText: null,
    }
  }

  if (order.status === 'CANCELLED') {
    const cancelClock = formatClockTime(order.cancelled_at)
    return {
      label: 'Cancelled',
      primaryText: cancelClock ? `Cancelled at ${cancelClock}` : 'Order cancelled',
      secondaryText: order.cancellation_reason || null,
    }
  }

  // Compute expected arrival clock time consistently from placed_at + authoritative eta_minutes
  // (prep + travel + handoff), falling back to estimated_delivery_at if placed_at is unavailable.
  let etaIso: string | null = order.estimated_delivery_at
  const placedMs = Date.parse(order.placed_at)
  if (!Number.isNaN(placedMs) && order.eta_minutes > 0) {
    etaIso = new Date(placedMs + order.eta_minutes * 60_000).toISOString()
  }
  const etaClock = formatClockTime(etaIso)
  const minsText = order.eta_minutes > 0 ? `~${order.eta_minutes} min` : null
  return {
    label: 'Estimated delivery',
    primaryText: etaClock ? `By ${etaClock}` : minsText || 'Calculating delivery time',
    secondaryText: etaClock && minsText ? minsText : null,
  }
}

export type LiveUpdatesState = 'live' | 'connecting' | 'reconnecting' | 'paused' | 'idle'

export interface LiveUpdatesIndicatorView {
  visible: boolean
  text: string
  tone: 'emerald' | 'amber' | 'stone'
  pulse: boolean
}

export function getLiveUpdatesIndicatorView(
  orderStatus: OrderStatusCode,
  connectionState: LiveUpdatesState,
): LiveUpdatesIndicatorView {
  if (!isOrderActive(orderStatus)) {
    return { visible: false, text: '', tone: 'stone', pulse: false }
  }
  switch (connectionState) {
    case 'live':
      return { visible: true, text: 'Live order updates', tone: 'emerald', pulse: true }
    case 'connecting':
      return { visible: true, text: 'Connecting updates…', tone: 'stone', pulse: false }
    case 'reconnecting':
      return { visible: true, text: 'Reconnecting…', tone: 'amber', pulse: false }
    case 'paused':
      return { visible: true, text: 'Updates paused — tap Refresh', tone: 'amber', pulse: false }
    case 'idle':
    default:
      return { visible: true, text: 'Tap Refresh for updates', tone: 'stone', pulse: false }
  }
}
