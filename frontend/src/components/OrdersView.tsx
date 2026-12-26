import React, { useEffect, useRef, useState } from 'react'
import {
  Check,
  ChevronDown,
  Clock,
  Compass,
  Copy,
  MapPin,
  Receipt,
  RefreshCw,
  UtensilsCrossed,
  XCircle,
} from 'lucide-react'
import { api, ApiError, subscribeOrderTracking } from '../api'
import {
  buildOrderTimeline,
  formatClockTime,
  formatOrderActivityEvents,
  formatOrderDateTime,
  formatOrderNumber,
  getCustomerStatusLabel,
  getDeliveryEstimateView,
  getLiveUpdatesIndicatorView,
  getPublicOrderCode,
  getRestaurantMonogram,
  isOrderActive,
  type ForwardOrderStage,
  type LiveUpdatesState,
} from '../orderUi'
import {
  getMilestoneVisualState,
  getTwiggyMoment,
  prefersReducedMotion,
  TWIGGY_MOMENT_ANIMATION_MS,
  twiggyMomentsTracker,
  type TwiggyMomentsTracker,
} from '../twiggyMoments'
import type { Order, OrderTrack } from '../types'
import { formatRupees, VegIndicator } from './DietBadge'
import { TwiggyMomentVisual } from './TwiggyMomentVisual'

interface OrdersViewProps {
  token: string
  orders: Order[]
  onRefresh: () => Promise<void>
  onDiscoverRestaurants?: () => void
}

export interface OrderCardProps {
  order: Order
  liveState: LiveUpdatesState
  cancelling?: boolean
  defaultActivityOpen?: boolean
  onCancel?: (order: Order) => void
  momentTracker?: TwiggyMomentsTracker
  reducedMotion?: boolean
  initialAnimatingStage?: ForwardOrderStage | null
}

function getStatusBadgeClasses(status: Order['status']): string {
  switch (status) {
    case 'DELIVERED':
      return 'bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200'
    case 'CANCELLED':
      return 'bg-rose-50 text-rose-700 ring-1 ring-rose-200'
    default:
      return 'bg-saffron-50 text-saffron-800 ring-1 ring-saffron-200'
  }
}

export function OrderCard({
  order,
  liveState,
  cancelling = false,
  defaultActivityOpen = false,
  onCancel,
  momentTracker,
  reducedMotion,
  initialAnimatingStage = null,
}: OrderCardProps) {
  const [activityOpen, setActivityOpen] = useState(defaultActivityOpen)
  const [copied, setCopied] = useState(false)
  const [animatingStage, setAnimatingStage] = useState<ForwardOrderStage | null>(initialAnimatingStage)
  const animationTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const prevOrderIdRef = useRef<string>(order.id)
  const tracker = momentTracker ?? twiggyMomentsTracker

  useEffect(() => {
    if (prevOrderIdRef.current !== order.id) {
      prevOrderIdRef.current = order.id
      if (animationTimerRef.current !== null) {
        clearTimeout(animationTimerRef.current)
        animationTimerRef.current = null
      }
      setAnimatingStage(null)
    }

    const decision = tracker.observeOrderStatus(order.id, order.status, {
      reducedMotion: reducedMotion ?? prefersReducedMotion(),
    })

    if (decision.shouldAnimate && decision.animatingStage) {
      if (animationTimerRef.current !== null) {
        clearTimeout(animationTimerRef.current)
      }
      setAnimatingStage(decision.animatingStage)
      animationTimerRef.current = setTimeout(() => {
        animationTimerRef.current = null
        setAnimatingStage(null)
      }, TWIGGY_MOMENT_ANIMATION_MS)
    } else if (order.status === 'CANCELLED') {
      if (animationTimerRef.current !== null) {
        clearTimeout(animationTimerRef.current)
        animationTimerRef.current = null
      }
      setAnimatingStage(null)
    }
  }, [order.id, order.status, tracker, reducedMotion])

  useEffect(() => {
    return () => {
      if (animationTimerRef.current !== null) {
        clearTimeout(animationTimerRef.current)
        animationTimerRef.current = null
      }
    }
  }, [])

  const orderLabel = formatOrderNumber(order.order_number)
  const orderCode = getPublicOrderCode(order.order_number)
  const friendlyStatus = getCustomerStatusLabel(order.status, order.status_label)
  const timeline = buildOrderTimeline(order)
  const activeMoment = getTwiggyMoment(order.status)
  const activityEvents = formatOrderActivityEvents(order.events)
  const estimate = getDeliveryEstimateView(order)
  const liveIndicator = getLiveUpdatesIndicatorView(order.status, liveState)
  const monogram = getRestaurantMonogram(order.restaurant_name)
  const placedText = formatOrderDateTime(order.placed_at)
  const isCancelled = order.status === 'CANCELLED'

  const addressParts = [order.delivery_address?.label, order.delivery_address?.line1, order.delivery_address?.city]
    .map((part) => (part || '').trim())
    .filter(Boolean)
  const addressText = addressParts.join(' • ')

  const handleCopyOrderNumber = async () => {
    if (!orderCode || typeof navigator === 'undefined' || !navigator.clipboard) return
    try {
      await navigator.clipboard.writeText(orderCode)
      setCopied(true)
      setTimeout(() => setCopied(false), 1800)
    } catch {
      /* ignore clipboard denial */
    }
  }

  return (
    <article
      data-testid={`order-card-${orderCode || 'item'}`}
      className="overflow-hidden rounded-2xl border border-stone-200/90 bg-white shadow-sm transition hover:border-stone-300/90"
    >
      {/* Top Header */}
      <div className="flex flex-wrap items-start justify-between gap-3 border-b border-stone-100 px-4 py-3.5 sm:px-5">
        <div className="flex min-w-0 items-start gap-3">
          <div
            aria-hidden="true"
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-saffron-50 text-xs font-extrabold tracking-tight text-saffron-700 ring-1 ring-saffron-200/70"
          >
            {monogram}
          </div>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="truncate text-sm font-extrabold text-stone-900 sm:text-base">
                {order.restaurant_name}
              </h2>
              {order.restaurant_cuisine && (
                <span className="hidden rounded-md bg-stone-100 px-1.5 py-0.5 text-[11px] font-medium text-stone-600 sm:inline">
                  {order.restaurant_cuisine}
                </span>
              )}
            </div>
            <div className="mt-1 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-stone-500">
              <span
                data-testid="order-number"
                className="inline-flex items-center gap-1 rounded-md bg-stone-100 px-2 py-0.5 font-semibold text-stone-900"
              >
                <span>{orderLabel}</span>
                {orderCode && (
                  <button
                    type="button"
                    onClick={handleCopyOrderNumber}
                    aria-label={`Copy ${orderLabel}`}
                    title={`Copy ${orderCode}`}
                    className="ml-0.5 rounded p-0.5 text-stone-400 transition hover:bg-stone-200/70 hover:text-stone-700"
                  >
                    {copied ? (
                      <Check className="h-3 w-3 text-emerald-600" aria-hidden="true" />
                    ) : (
                      <Copy className="h-3 w-3" aria-hidden="true" />
                    )}
                  </button>
                )}
              </span>
              {placedText && (
                <>
                  <span aria-hidden="true" className="text-stone-300">
                    •
                  </span>
                  <span className="text-stone-500">{placedText}</span>
                </>
              )}
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span
            data-testid="order-status-badge"
            className={`inline-flex items-center rounded-full px-2.5 py-1 text-xs font-bold ${getStatusBadgeClasses(order.status)}`}
          >
            {friendlyStatus}
          </span>

          {liveIndicator.visible && (
            <span
              data-testid="live-updates-indicator"
              data-live-state={liveState}
              className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-semibold ${
                liveIndicator.tone === 'emerald'
                  ? 'bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200/80'
                  : liveIndicator.tone === 'amber'
                    ? 'bg-amber-50 text-amber-800 ring-1 ring-amber-200/80'
                    : 'bg-stone-100 text-stone-600'
              }`}
            >
              <span
                aria-hidden="true"
                className={`h-2 w-2 rounded-full ${
                  liveIndicator.tone === 'emerald'
                    ? `bg-emerald-500 ${liveIndicator.pulse ? 'animate-pulse' : ''}`
                    : liveIndicator.tone === 'amber'
                      ? 'bg-amber-500'
                      : 'bg-stone-400'
                }`}
              />
              {liveIndicator.text}
            </span>
          )}

          {order.can_cancel && onCancel && (
            <button
              type="button"
              data-testid="cancel-order-button"
              disabled={cancelling}
              onClick={() => onCancel(order)}
              className="inline-flex items-center gap-1 rounded-xl border border-rose-200 bg-white px-2.5 py-1 text-xs font-semibold text-rose-700 transition hover:bg-rose-50 disabled:opacity-50"
            >
              <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
              {cancelling ? 'Cancelling…' : 'Cancel Order'}
            </button>
          )}
        </div>
      </div>

      {/* Delivery Progress & Estimate */}
      <div className="border-b border-stone-100 bg-stone-50/45 px-4 py-4 sm:px-5">
        {isCancelled ? (
          <div
            data-testid="order-cancelled-banner"
            className="flex flex-wrap items-start gap-2.5 rounded-xl border border-rose-200/80 bg-rose-50/70 px-3.5 py-2.5 text-xs text-rose-900"
          >
            <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" aria-hidden="true" />
            <div>
              <p className="font-bold">Order Cancelled</p>
              <p className="mt-0.5 text-rose-800">
                {estimate.primaryText}
                {estimate.secondaryText ? ` — ${estimate.secondaryText}` : ''}
              </p>
            </div>
          </div>
        ) : (
          <>
            {/* Twiggy Moments Active Milestone Headline */}
            {activeMoment && (
              <div
                data-testid="twiggy-moment-headline"
                aria-live="polite"
                className="mb-3.5 flex items-center justify-center text-center"
              >
                <span
                  className={`inline-flex items-center gap-2 rounded-full px-3.5 py-1 text-xs font-bold tracking-tight ${
                    activeMoment.accentTone === 'emerald'
                      ? 'bg-emerald-50 text-emerald-800 ring-1 ring-emerald-200/90'
                      : 'bg-saffron-50/90 text-saffron-700 ring-1 ring-saffron-200/90'
                  }`}
                >
                  <span
                    aria-hidden="true"
                    className={`h-1.5 w-1.5 rounded-full ${
                      activeMoment.accentTone === 'emerald' ? 'bg-emerald-500' : 'bg-saffron-500'
                    }`}
                  />
                  {activeMoment.headline}
                </span>
              </div>
            )}

            {/* Desktop / Tablet Connected Horizontal Timeline */}
            <div
              data-testid="order-timeline-horizontal"
              aria-label="Order delivery progress"
              className="hidden sm:block"
            >
              {/* Dedicated Twiggy Moments Visual Row directly above the green progress line */}
              <div
                data-testid="twiggy-moments-visual-row"
                className="mb-3 grid grid-cols-5 gap-2"
              >
                {timeline.stages.map((stage) => {
                  const visualState = getMilestoneVisualState(
                    stage.status,
                    stage.state,
                    animatingStage,
                  )
                  const isHighlighted =
                    stage.state === 'current' ||
                    (order.status === 'DELIVERED' && stage.status === 'DELIVERED')

                  return (
                    <div
                      key={stage.status}
                      className="flex flex-col items-center justify-end"
                    >
                      <TwiggyMomentVisual
                        stage={stage.status}
                        visualState={visualState}
                        isCurrent={isHighlighted}
                        size="desktop"
                      />
                    </div>
                  )
                })}
              </div>

              {/* Background & active connecting rail spanning center of step 1 to center of step 5 */}
              <div className="relative">
                <div
                  aria-hidden="true"
                  className="pointer-events-none absolute left-[10%] right-[10%] top-[13px] h-0.5 bg-stone-200"
                >
                  <div
                    className="h-full bg-emerald-500 transition-all duration-300"
                    style={{ width: `${timeline.progressPercent}%` }}
                  />
                </div>

                <ol className="relative grid grid-cols-5 gap-2">
                  {timeline.stages.map((stage) => {
                    const isCompleted = stage.state === 'completed'
                    const isCurrent = stage.state === 'current'
                    const timeLabel = formatClockTime(stage.timestampIso)

                    return (
                      <li
                        key={stage.status}
                        data-testid={`timeline-stage-${stage.status}`}
                        data-stage-state={stage.state}
                        className="flex flex-col items-center text-center"
                      >
                        <span
                          className={`relative z-10 flex h-7 w-7 items-center justify-center rounded-full transition ${
                            isCompleted
                              ? 'bg-emerald-600 text-white shadow-sm'
                              : isCurrent
                                ? 'bg-saffron-600 text-white ring-4 ring-saffron-100'
                                : 'border-2 border-stone-300 bg-white text-stone-400'
                          }`}
                        >
                          {isCompleted ? (
                            <Check className="h-3.5 w-3.5 stroke-[2.5]" aria-hidden="true" />
                          ) : (
                            <span
                              className={`h-2 w-2 rounded-full ${
                                isCurrent ? 'bg-white' : 'bg-stone-300'
                              }`}
                            />
                          )}
                        </span>
                        <span
                          className={`mt-2 text-xs leading-snug ${
                            isCurrent
                              ? 'font-bold text-saffron-700'
                              : isCompleted
                                ? 'font-semibold text-stone-800'
                                : 'font-medium text-stone-400'
                          }`}
                        >
                          {stage.label}
                        </span>
                        {timeLabel && (
                          <span
                            data-testid={`timeline-time-${stage.status}`}
                            className="mt-0.5 text-[11px] font-medium tabular-nums text-stone-500"
                          >
                            {timeLabel}
                          </span>
                        )}
                      </li>
                    )
                  })}
                </ol>
              </div>
            </div>

            {/* Mobile Connected Vertical Timeline */}
            <ol
              data-testid="order-timeline-vertical"
              aria-label="Order delivery progress"
              className="space-y-0 sm:hidden"
            >
              {timeline.stages.map((stage, idx) => {
                const isCompleted = stage.state === 'completed'
                const isCurrent = stage.state === 'current'
                const isLast = idx === timeline.stages.length - 1
                const timeLabel = formatClockTime(stage.timestampIso)
                const visualState = getMilestoneVisualState(
                  stage.status,
                  stage.state,
                  animatingStage,
                )
                const isHighlighted =
                  isCurrent || (order.status === 'DELIVERED' && stage.status === 'DELIVERED')

                return (
                  <li
                    key={stage.status}
                    data-stage-state={stage.state}
                    className="relative flex items-center gap-3 pb-3 last:pb-0"
                  >
                    {!isLast && (
                      <span
                        aria-hidden="true"
                        className={`absolute left-[11px] top-6 h-full w-0.5 ${
                          isCompleted ? 'bg-emerald-500' : 'bg-stone-200'
                        }`}
                      />
                    )}
                    <span
                      className={`relative z-10 flex h-6 w-6 shrink-0 items-center justify-center rounded-full ${
                        isCompleted
                          ? 'bg-emerald-600 text-white'
                          : isCurrent
                            ? 'bg-saffron-600 text-white ring-4 ring-saffron-100'
                            : 'border-2 border-stone-300 bg-white'
                      }`}
                    >
                      {isCompleted ? (
                        <Check className="h-3 w-3 stroke-[2.5]" aria-hidden="true" />
                      ) : (
                        <span
                          className={`h-1.5 w-1.5 rounded-full ${
                            isCurrent ? 'bg-white' : 'bg-stone-300'
                          }`}
                        />
                      )}
                    </span>
                    <TwiggyMomentVisual
                      stage={stage.status}
                      visualState={visualState}
                      isCurrent={isHighlighted}
                      size="mobile"
                    />
                    <div className="flex min-w-0 flex-1 items-baseline justify-between gap-2">
                      <span
                        className={`truncate text-xs ${
                          isCurrent
                            ? 'font-bold text-saffron-700'
                            : isCompleted
                              ? 'font-semibold text-stone-800'
                              : 'font-medium text-stone-400'
                        }`}
                      >
                        {stage.label}
                      </span>
                      {timeLabel && (
                        <span className="shrink-0 text-[11px] font-medium tabular-nums text-stone-500">
                          {timeLabel}
                        </span>
                      )}
                    </div>
                  </li>
                )
              })}
            </ol>

            {/* Delivery Estimate & Address Strip */}
            <div className="mt-3.5 flex flex-wrap items-center justify-between gap-x-4 gap-y-1.5 border-t border-stone-200/70 pt-3 text-xs">
              <div
                data-testid="order-delivery-estimate"
                className="flex flex-wrap items-center gap-1.5 text-stone-700"
              >
                <Clock className="h-3.5 w-3.5 shrink-0 text-saffron-600" aria-hidden="true" />
                <span className="font-semibold text-stone-900">{estimate.label}:</span>
                <span className="font-semibold text-stone-800">{estimate.primaryText}</span>
                {estimate.secondaryText && (
                  <span className="text-stone-500">({estimate.secondaryText})</span>
                )}
              </div>
              {addressText && (
                <div className="flex min-w-0 items-center gap-1 text-stone-500">
                  <MapPin className="h-3.5 w-3.5 shrink-0 text-stone-400" aria-hidden="true" />
                  <span className="truncate">{addressText}</span>
                </div>
              )}
            </div>
          </>
        )}
      </div>

      {/* Items & Payment Summary */}
      <div className="grid grid-cols-1 gap-4 px-4 py-3.5 sm:px-5 md:grid-cols-12 md:items-start">
        {/* Ordered Dishes */}
        <div className="md:col-span-7">
          <p className="mb-1.5 text-[11px] font-bold uppercase tracking-wider text-stone-400">
            Items ({order.items.reduce((sum, i) => sum + i.quantity, 0)})
          </p>
          <ul className="divide-y divide-stone-100">
            {order.items.map((item) => (
              <li key={item.id} className="flex items-start justify-between gap-3 py-2 first:pt-0.5 last:pb-0">
                <div className="flex min-w-0 items-start gap-2">
                  <div className="mt-1 shrink-0">
                    <VegIndicator vegType={item.veg_type} />
                  </div>
                  <div className="min-w-0">
                    <p className="text-xs font-semibold text-stone-900 sm:text-sm">
                      {item.dish_name}
                    </p>
                    <p className="text-xs text-stone-500 tabular-nums">
                      Qty {item.quantity} × {formatRupees(item.unit_price)}
                    </p>
                  </div>
                </div>
                <span className="shrink-0 text-xs font-bold tabular-nums text-stone-900 sm:text-sm">
                  {formatRupees(item.line_total)}
                </span>
              </li>
            ))}
          </ul>
        </div>

        {/* Payment Breakdown */}
        <div
          data-testid="order-payment-summary"
          className="rounded-xl border border-stone-200/70 bg-stone-50/75 p-3.5 md:col-span-5"
        >
          <div className="mb-2 flex items-center gap-1.5 text-[11px] font-bold uppercase tracking-wider text-stone-500">
            <Receipt className="h-3.5 w-3.5 text-stone-400" aria-hidden="true" />
            Payment Summary
          </div>
          <div className="space-y-1.5 text-xs">
            <div className="flex items-center justify-between text-stone-600">
              <span>Item Subtotal</span>
              <span className="font-medium tabular-nums text-stone-800">
                {formatRupees(order.subtotal)}
              </span>
            </div>
            <div className="flex items-center justify-between text-stone-600">
              <span>Delivery Fee</span>
              <span className="font-medium tabular-nums text-stone-800">
                {Number(order.delivery_fee) === 0 ? 'Free' : formatRupees(order.delivery_fee)}
              </span>
            </div>
            <div className="mt-2 flex items-center justify-between border-t border-stone-200 pt-2 text-sm font-extrabold text-stone-900">
              <span>Order Total</span>
              <span data-testid="order-total-amount" className="tabular-nums">
                {formatRupees(order.total_amount)}
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* Collapsible Order Activity */}
      <div className="border-t border-stone-100 bg-white">
        <button
          type="button"
          data-testid="order-activity-toggle"
          aria-expanded={activityOpen}
          onClick={() => setActivityOpen((open) => !open)}
          className="flex w-full items-center justify-between px-4 py-2.5 text-left text-xs font-semibold text-stone-600 transition hover:bg-stone-50 hover:text-stone-900 sm:px-5"
        >
          <span className="flex items-center gap-2">
            <span>Order Activity</span>
            <span className="rounded-full bg-stone-100 px-2 py-0.5 text-[11px] font-semibold text-stone-500 tabular-nums">
              {activityEvents.length} {activityEvents.length === 1 ? 'update' : 'updates'}
            </span>
          </span>
          <ChevronDown
            className={`h-4 w-4 text-stone-400 transition-transform duration-200 ${
              activityOpen ? 'rotate-180' : ''
            }`}
            aria-hidden="true"
          />
        </button>

        {activityOpen && (
          <div
            data-testid="order-activity-list"
            className="border-t border-stone-100 bg-stone-50/40 px-4 py-3 sm:px-5"
          >
            <ol className="space-y-2.5">
              {activityEvents.map((ev, idx) => (
                <li
                  key={`${ev.toStatus}-${ev.occurredAtIso}-${idx}`}
                  className="flex flex-wrap items-start justify-between gap-x-4 gap-y-0.5 text-xs"
                >
                  <div className="flex min-w-0 items-start gap-2">
                    <span
                      aria-hidden="true"
                      className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${
                        ev.toStatus === 'CANCELLED' ? 'bg-rose-500' : 'bg-emerald-500'
                      }`}
                    />
                    <div className="min-w-0">
                      <span className="font-bold text-stone-800">{ev.label}</span>
                      <span className="mx-1.5 text-stone-300">—</span>
                      <span className="text-stone-600">{ev.description}</span>
                    </div>
                  </div>
                  <span className="shrink-0 pl-4 text-xs font-medium tabular-nums text-stone-500 sm:pl-0">
                    {formatOrderDateTime(ev.occurredAtIso)}
                  </span>
                </li>
              ))}
            </ol>
          </div>
        )}
      </div>
    </article>
  )
}

export function OrdersView({ token, orders, onRefresh, onDiscoverRestaurants }: OrdersViewProps) {
  const [liveStateByOrderId, setLiveStateByOrderId] = useState<Record<string, LiveUpdatesState>>({})
  const [liveOverrides, setLiveOverrides] = useState<Record<string, OrderTrack>>({})
  const [busyId, setBusyId] = useState<string | null>(null)
  const [refreshing, setRefreshing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const onRefreshRef = useRef(onRefresh)
  onRefreshRef.current = onRefresh

  const activeOrderRefsKey = orders
    .filter((o) => isOrderActive(o.status))
    .map((o) => `${o.id}:${o.order_number}`)
    .join('|')

  useEffect(() => {
    if (!activeOrderRefsKey) {
      setLiveStateByOrderId({})
      return
    }
    const entries = activeOrderRefsKey.split('|').map((pair) => {
      const [id, orderNumber] = pair.split(':')
      return { id, ref: orderNumber || id }
    })

    const controllers: AbortController[] = []
    const timers: ReturnType<typeof setTimeout>[] = []
    let disposed = false

    const connectOrder = (orderId: string, orderRef: string, attempt: number) => {
      if (disposed) return
      const ctrl = new AbortController()
      controllers.push(ctrl)

      setLiveStateByOrderId((prev) => ({
        ...prev,
        [orderId]: attempt === 0 ? 'connecting' : 'reconnecting',
      }))

      let reachedTerminal = false
      void subscribeOrderTracking(
        token,
        orderRef,
        (track) => {
          if (disposed) return
          setLiveOverrides((prev) => ({ ...prev, [orderId]: track }))
          if (track.current_status === 'DELIVERED' || track.current_status === 'CANCELLED') {
            reachedTerminal = true
          }
          void onRefreshRef.current()
        },
        ctrl.signal,
        {
          onOpen: () => {
            if (disposed) return
            setLiveStateByOrderId((prev) => ({ ...prev, [orderId]: 'live' }))
          },
          onComplete: () => {
            if (disposed || ctrl.signal.aborted || reachedTerminal) return
            if (attempt < 2) {
              setLiveStateByOrderId((prev) => ({ ...prev, [orderId]: 'reconnecting' }))
              const timer = setTimeout(() => connectOrder(orderId, orderRef, attempt + 1), 2500 * (attempt + 1))
              timers.push(timer)
            } else {
              setLiveStateByOrderId((prev) => ({ ...prev, [orderId]: 'paused' }))
            }
          },
          onError: () => {
            if (disposed || ctrl.signal.aborted) return
            if (attempt < 2) {
              setLiveStateByOrderId((prev) => ({ ...prev, [orderId]: 'reconnecting' }))
              const timer = setTimeout(() => connectOrder(orderId, orderRef, attempt + 1), 2500 * (attempt + 1))
              timers.push(timer)
            } else {
              setLiveStateByOrderId((prev) => ({ ...prev, [orderId]: 'paused' }))
            }
          },
        },
      )
    }

    for (const entry of entries) {
      connectOrder(entry.id, entry.ref, 0)
    }

    return () => {
      disposed = true
      for (const t of timers) clearTimeout(t)
      for (const c of controllers) c.abort()
    }
  }, [token, activeOrderRefsKey])

  const handleManualRefresh = async () => {
    setRefreshing(true)
    setError(null)
    try {
      await onRefresh()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to refresh orders right now.')
    } finally {
      setRefreshing(false)
    }
  }

  const handleCancel = async (order: Order) => {
    setError(null)
    setBusyId(order.id)
    try {
      await api.cancelOrder(token, order.order_number || order.id, 'Cancelled by customer')
      await onRefresh()
    } catch (err) {
      setError(err instanceof ApiError ? err.message : 'Unable to cancel this order right now.')
    } finally {
      setBusyId(null)
    }
  }

  const mergedOrders = orders.map((order) => {
    const live = liveOverrides[order.id]
    if (!live || live.events.length < order.events.length) {
      return order
    }
    return {
      ...order,
      status: live.current_status,
      status_label: live.status_label ?? order.status_label,
      events: live.events,
      eta_minutes: live.eta_minutes,
      estimated_delivery_at: live.estimated_delivery_at,
      can_cancel: live.can_cancel,
    }
  })

  return (
    <section
      data-testid="orders-view"
      aria-label="Your Orders"
      className="flex h-full flex-col overflow-hidden bg-[#FAF9F6]"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-stone-200 bg-white px-4 py-4 sm:px-6">
        <div>
          <h1 className="text-lg font-extrabold tracking-tight text-stone-900">Your Orders</h1>
          <p className="mt-0.5 text-xs text-stone-500">
            Your food journey, from kitchen to doorstep.
          </p>
        </div>
        <button
          type="button"
          data-testid="refresh-orders-button"
          disabled={refreshing}
          onClick={handleManualRefresh}
          className="inline-flex items-center gap-1.5 rounded-xl border border-stone-200 bg-white px-3.5 py-2 text-xs font-semibold text-stone-700 shadow-sm transition hover:bg-stone-50 disabled:opacity-60"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? 'animate-spin' : ''}`} aria-hidden="true" />
          {refreshing ? 'Refreshing…' : 'Refresh'}
        </button>
      </div>

      <div className="flex-1 overflow-y-auto px-4 py-5 sm:px-6">
        <div className="mx-auto max-w-4xl">
          {error && (
            <div className="mb-4 rounded-xl border border-rose-200 bg-rose-50 px-4 py-2.5 text-xs font-medium text-rose-800">
              {error}
            </div>
          )}

          {mergedOrders.length === 0 ? (
            <div
              data-testid="orders-empty-state"
              className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-stone-300 bg-white px-6 py-16 text-center shadow-sm"
            >
              <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-2xl bg-saffron-50 text-saffron-600">
                <UtensilsCrossed className="h-6 w-6" aria-hidden="true" />
              </div>
              <h2 className="text-base font-bold text-stone-900">No orders yet</h2>
              <p className="mt-1 max-w-sm text-xs leading-relaxed text-stone-500">
                Once you place an order, you can follow every step from kitchen to doorstep right here.
              </p>
              {onDiscoverRestaurants && (
                <button
                  type="button"
                  data-testid="orders-empty-discover-button"
                  onClick={onDiscoverRestaurants}
                  className="mt-4 inline-flex items-center gap-1.5 rounded-xl bg-saffron-600 px-4 py-2 text-xs font-bold text-white shadow-sm transition hover:bg-saffron-700"
                >
                  <Compass className="h-3.5 w-3.5" aria-hidden="true" />
                  Discover Restaurants
                </button>
              )}
            </div>
          ) : (
            <div className="space-y-4">
              {mergedOrders.map((order) => (
                <OrderCard
                  key={order.id}
                  order={order}
                  liveState={liveStateByOrderId[order.id] ?? (isOrderActive(order.status) ? 'connecting' : 'idle')}
                  cancelling={busyId === order.id}
                  onCancel={handleCancel}
                />
              ))}
            </div>
          )}
        </div>
      </div>
    </section>
  )
}
