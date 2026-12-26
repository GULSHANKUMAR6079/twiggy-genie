import assert from 'node:assert/strict'
import { mkdtempSync, rmSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { after, before, describe, it } from 'node:test'
import { pathToFileURL } from 'node:url'
import { build } from 'esbuild'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import {
  buildOrderTimeline,
  formatOrderActivityEvents,
  formatOrderNumber,
  getCustomerStatusLabel,
  getDeliveryEstimateView,
  getLiveUpdatesIndicatorView,
  ORDER_STATUS_LABELS,
} from '../src/orderUi.ts'
import type { Order, OrderPreview } from '../src/types.ts'

const FRONTEND_ROOT = resolve(import.meta.dirname, '..')
const RAW_UUID = '0b23175e-dbf6-4c9a-8f62-46302260f3c5'

function makeOrder(
  status: Order['status'],
  opts: {
    deliveryFee?: string
    events?: Order['events']
    cancelledAt?: string | null
    cancellationReason?: string | null
  } = {},
): Order {
  const defaultEvents: Record<Order['status'], Order['events']> = {
    PLACED: [
      {
        from_status: null,
        to_status: 'PLACED',
        status_label: 'Order Placed',
        note: "We've received your order and sent it to the restaurant.",
        occurred_at: '2026-12-26T07:30:00Z',
      },
    ],
    ACCEPTED: [
      {
        from_status: null,
        to_status: 'PLACED',
        status_label: 'Order Placed',
        note: "We've received your order and sent it to the restaurant.",
        occurred_at: '2026-12-26T07:30:00Z',
      },
      {
        from_status: 'PLACED',
        to_status: 'ACCEPTED',
        status_label: 'Order Confirmed',
        note: 'Simulated transition to ACCEPTED.',
        occurred_at: '2026-12-26T07:31:00Z',
      },
    ],
    PREPARING: [
      {
        from_status: null,
        to_status: 'PLACED',
        note: "We've received your order and sent it to the restaurant.",
        occurred_at: '2026-12-26T07:30:00Z',
      },
      {
        from_status: 'PLACED',
        to_status: 'ACCEPTED',
        note: 'The restaurant confirmed your order.',
        occurred_at: '2026-12-26T07:31:00Z',
      },
      {
        from_status: 'ACCEPTED',
        to_status: 'PREPARING',
        note: 'The kitchen is preparing your food.',
        occurred_at: '2026-12-26T07:35:00Z',
      },
    ],
    OUT_FOR_DELIVERY: [
      {
        from_status: null,
        to_status: 'PLACED',
        note: "We've received your order and sent it to the restaurant.",
        occurred_at: '2026-12-26T07:30:00Z',
      },
      {
        from_status: 'PLACED',
        to_status: 'ACCEPTED',
        note: 'The restaurant confirmed your order.',
        occurred_at: '2026-12-26T07:31:00Z',
      },
      {
        from_status: 'ACCEPTED',
        to_status: 'PREPARING',
        note: 'The kitchen is preparing your food.',
        occurred_at: '2026-12-26T07:35:00Z',
      },
      {
        from_status: 'PREPARING',
        to_status: 'OUT_FOR_DELIVERY',
        note: 'Your order is on the way to your doorstep.',
        occurred_at: '2026-12-26T07:48:00Z',
      },
    ],
    DELIVERED: [
      {
        from_status: null,
        to_status: 'PLACED',
        note: "We've received your order and sent it to the restaurant.",
        occurred_at: '2026-12-26T07:30:00Z',
      },
      {
        from_status: 'PLACED',
        to_status: 'ACCEPTED',
        note: 'The restaurant confirmed your order.',
        occurred_at: '2026-12-26T07:31:00Z',
      },
      {
        from_status: 'ACCEPTED',
        to_status: 'PREPARING',
        note: 'The kitchen is preparing your food.',
        occurred_at: '2026-12-26T07:35:00Z',
      },
      {
        from_status: 'PREPARING',
        to_status: 'OUT_FOR_DELIVERY',
        note: 'Your order is on the way to your doorstep.',
        occurred_at: '2026-12-26T07:48:00Z',
      },
      {
        from_status: 'OUT_FOR_DELIVERY',
        to_status: 'DELIVERED',
        note: 'Your order has been delivered.',
        occurred_at: '2026-12-26T08:02:00Z',
      },
    ],
    CANCELLED: [
      {
        from_status: null,
        to_status: 'PLACED',
        note: "We've received your order and sent it to the restaurant.",
        occurred_at: '2026-12-26T07:30:00Z',
      },
      {
        from_status: 'PLACED',
        to_status: 'CANCELLED',
        note: 'Changed my mind',
        occurred_at: '2026-12-26T07:32:00Z',
      },
    ],
  }

  const deliveryFee = opts.deliveryFee ?? '40.00'
  const total = (374 + Number(deliveryFee)).toFixed(2)
  return {
    id: RAW_UUID,
    order_number: 'TG-10482',
    confirmation_id: 'cnf_test_001',
    restaurant_id: 'R031',
    restaurant_name: 'Dakshin Spice House',
    restaurant_cuisine: 'South Indian',
    status,
    status_label: ORDER_STATUS_LABELS[status],
    subtotal: '374.00',
    delivery_fee: deliveryFee,
    total_amount: total,
    eta_minutes: 32,
    delivery_address: { label: 'Home', line1: 'Indiranagar 100ft Rd', city: 'Bengaluru' },
    placed_at: '2026-12-26T07:30:00Z',
    estimated_delivery_at: '2026-12-26T08:02:00Z',
    updated_at: '2026-12-26T07:35:00Z',
    cancelled_at: status === 'CANCELLED' ? (opts.cancelledAt ?? '2026-12-26T07:32:00Z') : null,
    cancellation_reason: status === 'CANCELLED' ? (opts.cancellationReason ?? 'Changed my mind') : null,
    items: [
      {
        id: 'oi_1',
        dish_id: 'D0751',
        dish_name: 'Mysore Masala Dosa',
        veg_type: 'veg',
        jain_friendly: false,
        unit_price: '187.00',
        quantity: 2,
        line_total: '374.00',
      },
    ],
    events: opts.events ?? defaultEvents[status],
    can_cancel: status === 'PLACED' || status === 'ACCEPTED',
  }
}

let tempDir: string
let OrdersViewComponent: React.ComponentType<Record<string, unknown>>
let OrderCardComponent: React.ComponentType<Record<string, unknown>>
let OrderPreviewCardComponent: React.ComponentType<Record<string, unknown>>

before(async () => {
  tempDir = mkdtempSync(join(FRONTEND_ROOT, 'node_modules', '.twiggy-orders-test-'))
  const ordersOut = join(tempDir, 'OrdersView.mjs')
  const previewOut = join(tempDir, 'OrderPreviewCard.mjs')

  await Promise.all([
    build({
      entryPoints: [join(FRONTEND_ROOT, 'src/components/OrdersView.tsx')],
      bundle: true,
      format: 'esm',
      platform: 'node',
      jsx: 'automatic',
      external: ['react', 'react-dom', 'lucide-react'],
      outfile: ordersOut,
    }),
    build({
      entryPoints: [join(FRONTEND_ROOT, 'src/components/OrderPreviewCard.tsx')],
      bundle: true,
      format: 'esm',
      platform: 'node',
      jsx: 'automatic',
      external: ['react', 'react-dom', 'lucide-react'],
      outfile: previewOut,
    }),
  ])

  const ordersMod = await import(pathToFileURL(ordersOut).href)
  const previewMod = await import(pathToFileURL(previewOut).href)
  OrdersViewComponent = ordersMod.OrdersView
  OrderCardComponent = ordersMod.OrderCard
  OrderPreviewCardComponent = previewMod.OrderPreviewCard
})

after(() => {
  if (tempDir) {
    rmSync(tempDir, { recursive: true, force: true })
  }
})

const noop = () => {}
const noopAsync = async () => {}

describe('Customer-facing Orders experience redesign', () => {
  it('removes developer terminology and never displays raw UUIDs on Orders page or order cards', () => {
    const order = makeOrder('PREPARING')
    const html = renderToStaticMarkup(
      React.createElement(OrdersViewComponent, {
        token: 'tok_test',
        orders: [order],
        onRefresh: noopAsync,
        onDiscoverRestaurants: noop,
      }),
    )

    // Required heading & subtitle
    assert.match(html, /<h1[^>]*>Your Orders<\/h1>/)
    assert.match(html, /Your food journey, from kitchen to doorstep\./)

    // Prominent public Order Number displayed
    assert.match(html, /data-testid="order-number"[^>]*>.*Order #TG-10482/)

    // Never leaks raw UUID or technical implementation terms in customer copy
    const visibleText = html.replace(/<[^>]+>/g, ' ')
    assert.doesNotMatch(visibleText, new RegExp(RAW_UUID, 'i'))
    assert.doesNotMatch(visibleText, /0b23175e/i)
    assert.doesNotMatch(visibleText, /\bDeterministic\b/i)
    assert.doesNotMatch(visibleText, /\bSimulated\b/i)
    assert.doesNotMatch(visibleText, /\bSSE\b/)
    assert.doesNotMatch(visibleText, /\bState machine\b/i)
    assert.doesNotMatch(visibleText, /\bOUT_FOR_DELIVERY\b/)
    assert.doesNotMatch(visibleText, /\bPLACED\b/)
    assert.doesNotMatch(visibleText, /\bPREPARING\b/)

    // formatOrderNumber defensively suppresses raw UUIDs
    assert.equal(formatOrderNumber('TG-10482'), 'Order #TG-10482')
    assert.equal(formatOrderNumber('#tg-10482'), 'Order #TG-10482')
    assert.equal(formatOrderNumber(RAW_UUID), 'Order')
  })

  it('maps every internal lifecycle status to the exact customer-facing label', () => {
    assert.equal(getCustomerStatusLabel('PLACED'), 'Order Placed')
    assert.equal(getCustomerStatusLabel('ACCEPTED'), 'Order Confirmed')
    assert.equal(getCustomerStatusLabel('PREPARING'), 'Preparing Your Food')
    assert.equal(getCustomerStatusLabel('OUT_FOR_DELIVERY'), 'Out for Delivery')
    assert.equal(getCustomerStatusLabel('DELIVERED'), 'Delivered')
    assert.equal(getCustomerStatusLabel('CANCELLED'), 'Cancelled')
  })

  it('renders the connected 5-stage timeline accurately for every lifecycle state without fabricating timestamps', () => {
    const cases: Array<{
      status: Order['status']
      expectedStates: string[]
      expectedProgress: number
    }> = [
      {
        status: 'PLACED',
        expectedStates: ['current', 'upcoming', 'upcoming', 'upcoming', 'upcoming'],
        expectedProgress: 0,
      },
      {
        status: 'ACCEPTED',
        expectedStates: ['completed', 'current', 'upcoming', 'upcoming', 'upcoming'],
        expectedProgress: 25,
      },
      {
        status: 'PREPARING',
        expectedStates: ['completed', 'completed', 'current', 'upcoming', 'upcoming'],
        expectedProgress: 50,
      },
      {
        status: 'OUT_FOR_DELIVERY',
        expectedStates: ['completed', 'completed', 'completed', 'current', 'upcoming'],
        expectedProgress: 75,
      },
      {
        status: 'DELIVERED',
        expectedStates: ['completed', 'completed', 'completed', 'completed', 'completed'],
        expectedProgress: 100,
      },
    ]

    for (const c of cases) {
      const order = makeOrder(c.status)
      const model = buildOrderTimeline(order)
      assert.deepEqual(
        model.stages.map((s) => s.state),
        c.expectedStates,
        `Timeline stage states mismatch for ${c.status}`,
      )
      assert.equal(model.progressPercent, c.expectedProgress)

      // Timestamps exist ONLY for stages that have actual persisted events
      const recordedStages = new Set(order.events.map((e) => e.to_status))
      for (const stage of model.stages) {
        if (recordedStages.has(stage.status)) {
          assert.ok(stage.timestampIso, `Missing actual timestamp for ${stage.status}`)
        } else {
          assert.equal(stage.timestampIso, null, `Fabricated timestamp for future stage ${stage.status}`)
        }
      }

      const html = renderToStaticMarkup(
        React.createElement(OrderCardComponent, {
          order,
          liveState: c.status === 'DELIVERED' ? 'idle' : 'live',
        }),
      )
      // Both desktop horizontal & mobile vertical connected timelines are present
      assert.match(html, /data-testid="order-timeline-horizontal"/)
      assert.match(html, /data-testid="order-timeline-vertical"/)
      assert.match(html, /data-testid="order-status-badge"[^>]*>[^<]+<\/span>/)
      assert.match(html, /Order Placed/)
      assert.match(html, /Order Confirmed/)
      assert.match(html, /Preparing Your Food/)
      assert.match(html, /Out for Delivery/)
      assert.match(html, /Delivered/)

      if (c.status === 'PREPARING') {
        assert.match(html, /data-testid="timeline-stage-PLACED"[^>]*data-stage-state="completed"/)
        assert.match(html, /data-testid="timeline-stage-ACCEPTED"[^>]*data-stage-state="completed"/)
        assert.match(html, /data-testid="timeline-stage-PREPARING"[^>]*data-stage-state="current"/)
        assert.match(html, /data-testid="timeline-stage-OUT_FOR_DELIVERY"[^>]*data-stage-state="upcoming"/)
        assert.match(html, /data-testid="timeline-stage-DELIVERED"[^>]*data-stage-state="upcoming"/)
        assert.match(html, /data-testid="timeline-time-PREPARING"/)
        assert.doesNotMatch(html, /data-testid="timeline-time-DELIVERED"/)
      }
    }

    // Cancelled orders display dedicated cancelled banner instead of active delivery bar
    const cancelledHtml = renderToStaticMarkup(
      React.createElement(OrderCardComponent, {
        order: makeOrder('CANCELLED'),
        liveState: 'idle',
      }),
    )
    assert.match(cancelledHtml, /data-testid="order-cancelled-banner"/)
    assert.match(cancelledHtml, /Order Cancelled/)
    assert.match(cancelledHtml, /Changed my mind/)
    assert.doesNotMatch(cancelledHtml, /data-testid="order-timeline-horizontal"/)
  })

  it('displays item quantities, unit prices, line subtotals, delivery fee, order total, and delivery estimate clearly', () => {
    const order = makeOrder('ACCEPTED', { deliveryFee: '40.00' })
    const est = getDeliveryEstimateView(order)
    assert.equal(est.label, 'Estimated delivery')
    assert.ok(est.secondaryText?.includes('32 min'))

    const html = renderToStaticMarkup(
      React.createElement(OrderCardComponent, {
        order,
        liveState: 'live',
      }),
    )

    assert.match(html, /Dakshin Spice House/)
    assert.match(html, /Mysore Masala Dosa/)
    assert.match(html, /Qty 2 × ₹187/)
    assert.match(html, /Item Subtotal/)
    assert.match(html, /₹374/)
    assert.match(html, /Delivery Fee/)
    assert.match(html, /₹40/)
    assert.match(html, /Order Total/)
    assert.match(html, /data-testid="order-total-amount"[^>]*>₹414<\/span>/)
    assert.match(html, /data-testid="order-delivery-estimate"[^>]*>.*Estimated delivery:/)
  })

  it('renders truthful live order updates indicator states without falsely claiming live when unavailable', () => {
    assert.deepEqual(getLiveUpdatesIndicatorView('PREPARING', 'live'), {
      visible: true,
      text: 'Live order updates',
      tone: 'emerald',
      pulse: true,
    })
    assert.deepEqual(getLiveUpdatesIndicatorView('PREPARING', 'reconnecting'), {
      visible: true,
      text: 'Reconnecting…',
      tone: 'amber',
      pulse: false,
    })
    assert.deepEqual(getLiveUpdatesIndicatorView('PREPARING', 'paused'), {
      visible: true,
      text: 'Updates paused — tap Refresh',
      tone: 'amber',
      pulse: false,
    })
    assert.equal(getLiveUpdatesIndicatorView('DELIVERED', 'live').visible, false)
    assert.equal(getLiveUpdatesIndicatorView('CANCELLED', 'live').visible, false)

    const liveHtml = renderToStaticMarkup(
      React.createElement(OrderCardComponent, { order: makeOrder('PREPARING'), liveState: 'live' }),
    )
    assert.match(liveHtml, /data-testid="live-updates-indicator"[^>]*>.*Live order updates<\/span>/)

    const pausedHtml = renderToStaticMarkup(
      React.createElement(OrderCardComponent, { order: makeOrder('PREPARING'), liveState: 'paused' }),
    )
    assert.match(pausedHtml, /Updates paused — tap Refresh/)
    assert.doesNotMatch(pausedHtml, /Live order updates/)

    const deliveredHtml = renderToStaticMarkup(
      React.createElement(OrderCardComponent, { order: makeOrder('DELIVERED'), liveState: 'live' }),
    )
    assert.doesNotMatch(deliveredHtml, /data-testid="live-updates-indicator"/)
  })

  it('keeps Order Activity collapsed by default and displays sanitized chronological history when expanded', () => {
    const order = makeOrder('ACCEPTED')

    // Legacy "Simulated transition to ACCEPTED." note is sanitized for customer view
    const activity = formatOrderActivityEvents(order.events)
    assert.equal(activity.length, 2)
    assert.equal(activity[0].label, 'Order Placed')
    assert.equal(activity[1].label, 'Order Confirmed')
    assert.equal(activity[1].description, 'The restaurant confirmed your order.')

    const collapsedHtml = renderToStaticMarkup(
      React.createElement(OrderCardComponent, {
        order,
        liveState: 'live',
        defaultActivityOpen: false,
      }),
    )
    assert.match(collapsedHtml, /data-testid="order-activity-toggle"[^>]*aria-expanded="false"/)
    assert.match(collapsedHtml, /Order Activity/)
    assert.match(collapsedHtml, /2 updates/)
    assert.doesNotMatch(collapsedHtml, /data-testid="order-activity-list"/)

    const expandedHtml = renderToStaticMarkup(
      React.createElement(OrderCardComponent, {
        order,
        liveState: 'live',
        defaultActivityOpen: true,
      }),
    )
    assert.match(expandedHtml, /data-testid="order-activity-toggle"[^>]*aria-expanded="true"/)
    assert.match(expandedHtml, /data-testid="order-activity-list"/)
    assert.match(expandedHtml, /The restaurant confirmed your order\./)
    assert.doesNotMatch(expandedHtml, /Simulated transition/i)
  })

  it('renders clean empty Orders state and customer-friendly Order Number in OrderPreviewCard confirmation', () => {
    const emptyHtml = renderToStaticMarkup(
      React.createElement(OrdersViewComponent, {
        token: 'tok_test',
        orders: [],
        onRefresh: noopAsync,
        onDiscoverRestaurants: noop,
      }),
    )
    assert.match(emptyHtml, /data-testid="orders-empty-state"/)
    assert.match(emptyHtml, /No orders yet/)
    assert.match(emptyHtml, /data-testid="orders-empty-discover-button"[^>]*>.*Discover Restaurants<\/button>/)

    const preview: OrderPreview = {
      confirmation_id: 'cnf_confirm_banner',
      restaurant_id: 'R031',
      restaurant_name: 'Dakshin Spice House',
      cart_version: 2,
      items: [],
      subtotal: '374.00',
      delivery_fee: '0.00',
      total_amount: '374.00',
      eta: {
        prep_minutes: 15,
        travel_minutes: 12,
        handoff_minutes: 5,
        distance_km: 3.1,
        total_minutes: 32,
        simulated: true,
        method: 'haversine_straight_line',
      },
      delivery_address: { label: 'Home', line1: 'Indiranagar', city: 'Bengaluru' },
      requires_high_value_reconfirm: false,
      warnings: [],
      expires_at: '2099-01-01T00:00:00Z',
    }

    const placedHtml = renderToStaticMarkup(
      React.createElement(OrderPreviewCardComponent, {
        preview,
        onConfirmPlace: noopAsync,
        placedOrderId: RAW_UUID,
        placedOrderNumber: 'TG-10482',
      }),
    )
    assert.match(placedHtml, /data-testid="order-placed-confirmation"/)
    assert.match(placedHtml, /Order #TG-10482 placed successfully/)
    assert.doesNotMatch(placedHtml, /0b23175e/i)
  })
})
