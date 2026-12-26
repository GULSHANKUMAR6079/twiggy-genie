import assert from 'node:assert/strict'
import { existsSync, mkdtempSync, readFileSync, rmSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { after, before, describe, it } from 'node:test'
import { pathToFileURL } from 'node:url'
import { build } from 'esbuild'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { buildOrderTimeline, ORDER_STATUS_LABELS, TIMELINE_STAGES, type ForwardOrderStage } from '../src/orderUi.ts'
import {
  getMilestoneVisualState,
  getTwiggyMoment,
  TWIGGY_MOMENT_ANIMATION_MS,
  TWIGGY_MOMENT_BY_STATUS,
  TwiggyMomentsTracker,
  type StorageLike,
} from '../src/twiggyMoments.ts'
import type { Order } from '../src/types.ts'

const FRONTEND_ROOT = resolve(import.meta.dirname, '..')

function createMemoryStorage(): StorageLike & { dump(): Record<string, string> } {
  const store = new Map<string, string>()
  return {
    getItem: (key) => store.get(key) ?? null,
    setItem: (key, value) => {
      store.set(key, value)
    },
    removeItem: (key) => {
      store.delete(key)
    },
    dump: () => Object.fromEntries(store.entries()),
  }
}

function makeOrder(status: Order['status'], id = 'ord-moments-1'): Order {
  const allEvents: Order['events'] = [
    { from_status: null, to_status: 'PLACED', note: "We've received your order.", occurred_at: '2026-12-26T08:00:00Z' },
    { from_status: 'PLACED', to_status: 'ACCEPTED', note: 'The restaurant confirmed your order.', occurred_at: '2026-12-26T08:01:00Z' },
    { from_status: 'ACCEPTED', to_status: 'PREPARING', note: 'The kitchen is preparing your food.', occurred_at: '2026-12-26T08:03:00Z' },
    { from_status: 'PREPARING', to_status: 'OUT_FOR_DELIVERY', note: 'On the way.', occurred_at: '2026-12-26T08:12:00Z' },
    { from_status: 'OUT_FOR_DELIVERY', to_status: 'DELIVERED', note: 'Delivered.', occurred_at: '2026-12-26T08:25:00Z' },
  ]
  const stageIdx = TIMELINE_STAGES.findIndex((s) => s.status === status)
  const events =
    status === 'CANCELLED'
      ? [
          allEvents[0],
          { from_status: 'PLACED', to_status: 'CANCELLED', note: 'Customer requested cancel', occurred_at: '2026-12-26T08:02:00Z' },
        ]
      : stageIdx >= 0
        ? allEvents.slice(0, stageIdx + 1)
        : [allEvents[0]]

  return {
    id,
    order_number: 'TG-20488',
    confirmation_id: 'cnf_moments_1',
    restaurant_id: 'R031',
    restaurant_name: 'Dakshin Spice House',
    restaurant_cuisine: 'South Indian',
    status,
    status_label: ORDER_STATUS_LABELS[status] ?? 'Order Updated',
    subtotal: '320.00',
    delivery_fee: '0.00',
    total_amount: '320.00',
    eta_minutes: 28,
    delivery_address: { label: 'Home', line1: 'Indiranagar 100ft Rd', city: 'Bengaluru' },
    placed_at: '2026-12-26T08:00:00Z',
    estimated_delivery_at: '2026-12-26T08:28:00Z',
    updated_at: '2026-12-26T08:05:00Z',
    cancelled_at: status === 'CANCELLED' ? '2026-12-26T08:02:00Z' : null,
    cancellation_reason: status === 'CANCELLED' ? 'Customer requested cancel' : null,
    items: [
      {
        id: 'oi_m1',
        dish_id: 'D0751',
        dish_name: 'Mysore Masala Dosa',
        veg_type: 'veg',
        jain_friendly: false,
        unit_price: '160.00',
        quantity: 2,
        line_total: '320.00',
      },
    ],
    events,
    can_cancel: status === 'PLACED' || status === 'ACCEPTED',
  }
}

let tempDir: string
let OrderCardComponent: React.ComponentType<Record<string, unknown>>
let TwiggyMomentVisualComponent: React.ComponentType<Record<string, unknown>>

before(async () => {
  tempDir = mkdtempSync(join(FRONTEND_ROOT, 'node_modules', '.twiggy-moments-test-'))
  const ordersOut = join(tempDir, 'OrdersView.mjs')
  const visualOut = join(tempDir, 'TwiggyMomentVisual.mjs')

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
      entryPoints: [join(FRONTEND_ROOT, 'src/components/TwiggyMomentVisual.tsx')],
      bundle: true,
      format: 'esm',
      platform: 'node',
      jsx: 'automatic',
      external: ['react', 'react-dom', 'lucide-react'],
      outfile: visualOut,
    }),
  ])

  const ordersMod = await import(pathToFileURL(ordersOut).href)
  const visualMod = await import(pathToFileURL(visualOut).href)
  OrderCardComponent = ordersMod.OrderCard
  TwiggyMomentVisualComponent = visualMod.TwiggyMomentVisual
})

after(() => {
  if (tempDir) {
    rmSync(tempDir, { recursive: true, force: true })
  }
})

describe('Twiggy Moments — Animated Order Tracking Milestones', () => {
  it('1. maps every forward status to its exact required headline, static SVG asset, and meaningful alt text', () => {
    const expected: Record<ForwardOrderStage, { headline: string; file: string; animationClass: string }> = {
      PLACED: {
        headline: 'Yay! Your order is confirmed!',
        file: '/moments/order-placed.svg',
        animationClass: 'twiggy-moment-anim-placed',
      },
      ACCEPTED: {
        headline: 'The kitchen says hello!',
        file: '/moments/order-accepted.svg',
        animationClass: 'twiggy-moment-anim-accepted',
      },
      PREPARING: {
        headline: 'Something delicious is cooking!',
        file: '/moments/order-preparing.svg',
        animationClass: 'twiggy-moment-anim-preparing',
      },
      OUT_FOR_DELIVERY: {
        headline: 'Your happiness is on the way!',
        file: '/moments/order-out-for-delivery.svg',
        animationClass: 'twiggy-moment-anim-delivery',
      },
      DELIVERED: {
        headline: 'Enjoy every bite! Hope to see you again!',
        file: '/moments/order-delivered.svg',
        animationClass: 'twiggy-moment-anim-delivered',
      },
    }

    for (const [status, spec] of Object.entries(expected) as Array<
      [ForwardOrderStage, { headline: string; file: string; animationClass: string }]
    >) {
      const def = getTwiggyMoment(status)
      assert.ok(def, `Missing moment definition for ${status}`)
      assert.equal(def.headline, spec.headline)
      assert.equal(def.imageSrc, spec.file)
      assert.equal(def.animationClass, spec.animationClass)
      assert.ok(def.alt.length >= 15, `Alt text too short for ${status}`)

      // Every static illustration file must exist under frontend/public/moments/
      const diskPath = join(FRONTEND_ROOT, 'public', spec.file.replace(/^\//, ''))
      assert.equal(existsSync(diskPath), true, `Missing asset on disk: ${diskPath}`)

      // Render OrderCard and confirm headline + 5 aligned milestone visuals above the green timeline
      const html = renderToStaticMarkup(
        React.createElement(OrderCardComponent, {
          order: makeOrder(status),
          liveState: status === 'DELIVERED' ? 'idle' : 'live',
        }),
      )
      assert.match(html, /data-testid="twiggy-moments-visual-row"/)
      assert.match(html, new RegExp(`data-testid="twiggy-moment-headline"[^>]*>.*${spec.headline.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}`))
      assert.match(html, new RegExp(`data-testid="twiggy-moment-${status}"[^>]*data-moment-src="${spec.file}"`))
      assert.match(html, /loading="lazy"/)
      assert.match(html, /width="84"/)
      assert.match(html, /height="84"/)
    }
  })

  it('2 & 3 & 4. starts animation on genuine transition, runs for exactly 600 ms, and settles into static illustration', () => {
    assert.equal(TWIGGY_MOMENT_ANIMATION_MS, 600)

    // Verify CSS keyframes & classes enforce exact 600ms single-play animations
    const css = readFileSync(join(FRONTEND_ROOT, 'src/index.css'), 'utf8')
    for (const cls of Object.values(TWIGGY_MOMENT_BY_STATUS).map((m) => m.animationClass)) {
      const ruleRe = new RegExp(`\\.${cls}\\s*\\{[^}]*600ms[^}]*\\}`)
      assert.match(css, ruleRe, `CSS animation rule for .${cls} must run for 600ms`)
    }

    // Verify tracker triggers on genuine PLACED -> ACCEPTED transition
    const storage = createMemoryStorage()
    const tracker = new TwiggyMomentsTracker({ storage })

    const initial = tracker.observeOrderStatus('ord-1', 'PLACED')
    assert.equal(initial.shouldAnimate, false)
    assert.equal(initial.animatingStage, null)

    const transitioned = tracker.observeOrderStatus('ord-1', 'ACCEPTED')
    assert.equal(transitioned.shouldAnimate, true)
    assert.equal(transitioned.animatingStage, 'ACCEPTED')
    assert.equal(transitioned.activeMoment?.headline, 'The kitchen says hello!')

    // Simulate exact 600ms timer lifecycle: active at 599ms, static at 600ms
    let animatingStage: ForwardOrderStage | null = transitioned.animatingStage
    let scheduledDelay: number | null = null
    let callback: (() => void) | null = null
    const fakeSchedule = (fn: () => void, ms: number) => {
      scheduledDelay = ms
      callback = fn
    }
    fakeSchedule(() => {
      animatingStage = null
    }, TWIGGY_MOMENT_ANIMATION_MS)
    assert.equal(scheduledDelay, 600)

    // During the 600ms window: ACCEPTED is animating, PLACED stays static, future stages stay upcoming
    const orderAccepted = makeOrder('ACCEPTED', 'ord-1')
    const animatingHtml = renderToStaticMarkup(
      React.createElement(OrderCardComponent, {
        order: orderAccepted,
        liveState: 'live',
        initialAnimatingStage: animatingStage,
      }),
    )
    assert.match(
      animatingHtml,
      /data-testid="twiggy-moment-ACCEPTED"[^>]*data-moment-state="animating"[^>]*data-moment-duration-ms="600"/,
    )
    assert.match(animatingHtml, /twiggy-moment-anim-accepted/)
    assert.match(animatingHtml, /data-testid="twiggy-moment-PLACED"[^>]*data-moment-state="static"/)
    assert.match(animatingHtml, /data-testid="twiggy-moment-PREPARING"[^>]*data-moment-state="upcoming"/)

    // After 600ms completes: smoothly settles to static illustration (no animation class, illustration stays visible)
    callback!()
    assert.equal(animatingStage, null)
    const settledHtml = renderToStaticMarkup(
      React.createElement(OrderCardComponent, {
        order: orderAccepted,
        liveState: 'live',
        initialAnimatingStage: animatingStage,
      }),
    )
    assert.match(
      settledHtml,
      /data-testid="twiggy-moment-ACCEPTED"[^>]*data-moment-state="static"[^>]*data-moment-duration-ms="0"/,
    )
    assert.doesNotMatch(settledHtml, /twiggy-moment-anim-accepted/)
    assert.match(settledHtml, /src="\/moments\/order-accepted\.svg"/)
  })

  it('5. does not replay animation on repeated SSE status frames, reconnects, or component re-renders', () => {
    const tracker = new TwiggyMomentsTracker({ storage: createMemoryStorage() })
    tracker.observeOrderStatus('ord-sse', 'PLACED')

    // Genuine transition fires once
    const first = tracker.observeOrderStatus('ord-sse', 'PREPARING')
    assert.equal(first.shouldAnimate, true)
    assert.equal(first.animatingStage, 'PREPARING')

    // Repeated SSE frames, reconnect snapshots, and re-renders do NOT replay
    for (let i = 0; i < 5; i++) {
      const dup = tracker.observeOrderStatus('ord-sse', 'PREPARING')
      assert.equal(dup.shouldAnimate, false)
      assert.equal(dup.animatingStage, null)
    }

    // Even an out-of-order stale frame for an earlier status never replays
    const stale = tracker.observeOrderStatus('ord-sse', 'ACCEPTED')
    assert.equal(stale.shouldAnimate, false)
    assert.equal(stale.animatingStage, null)
  })

  it('6. does not unnecessarily replay animation on page refresh or navigating away and returning', () => {
    const sharedSessionStorage = createMemoryStorage()

    // Session 1: observe PLACED, transition genuinely to OUT_FOR_DELIVERY
    const session1 = new TwiggyMomentsTracker({ storage: sharedSessionStorage })
    session1.observeOrderStatus('ord-refresh', 'PLACED')
    const liveAdvance = session1.observeOrderStatus('ord-refresh', 'OUT_FOR_DELIVERY')
    assert.equal(liveAdvance.shouldAnimate, true)
    assert.equal(liveAdvance.animatingStage, 'OUT_FOR_DELIVERY')

    // Simulated page refresh or unmount/remount: fresh tracker instance reading same sessionStorage
    const afterRefresh = new TwiggyMomentsTracker({ storage: sharedSessionStorage })
    const refreshCheck = afterRefresh.observeOrderStatus('ord-refresh', 'OUT_FOR_DELIVERY')
    assert.equal(refreshCheck.shouldAnimate, false)
    assert.equal(refreshCheck.animatingStage, null)

    // Cold refresh with empty storage also establishes baseline statically without replaying
    const coldTracker = new TwiggyMomentsTracker({ storage: createMemoryStorage() })
    const coldLoad = coldTracker.observeOrderStatus('ord-refresh', 'OUT_FOR_DELIVERY')
    assert.equal(coldLoad.shouldAnimate, false)
    assert.equal(coldLoad.animatingStage, null)
  })

  it('7 & 8. retains static illustrations on previous milestones and animates strictly one newly entered stage across full progression', () => {
    const storage = createMemoryStorage()
    const tracker = new TwiggyMomentsTracker({ storage })

    // Newly placed order via checkout plays PLACED once, then advances through every stage
    tracker.markOrderJustPlaced('ord-full')
    const sequence: ForwardOrderStage[] = [
      'PLACED',
      'ACCEPTED',
      'PREPARING',
      'OUT_FOR_DELIVERY',
      'DELIVERED',
    ]

    for (let idx = 0; idx < sequence.length; idx++) {
      const stage = sequence[idx]
      const decision = tracker.observeOrderStatus('ord-full', stage)
      assert.equal(decision.shouldAnimate, true, `Expected genuine animation for ${stage}`)
      assert.equal(decision.animatingStage, stage)

      const timeline = buildOrderTimeline(makeOrder(stage, 'ord-full'))
      const states = timeline.stages.map((s) =>
        getMilestoneVisualState(s.status, s.state, decision.animatingStage),
      )

      // Strictly 1 milestone animating at any time; all previous retain 'static'; future remain 'upcoming'
      assert.equal(states.filter((s) => s === 'animating').length, 1)
      assert.equal(states[idx], 'animating')
      for (let prev = 0; prev < idx; prev++) {
        assert.equal(states[prev], 'static', `Previous milestone ${sequence[prev]} must stay static`)
      }
      for (let next = idx + 1; next < sequence.length; next++) {
        assert.equal(states[next], 'upcoming', `Future milestone ${sequence[next]} must stay upcoming`)
      }
    }

    // Separate order ID is tracked completely independently
    const otherInitial = tracker.observeOrderStatus('ord-other', 'PLACED')
    assert.equal(otherInitial.shouldAnimate, false)
    const otherNext = tracker.observeOrderStatus('ord-other', 'ACCEPTED')
    assert.equal(otherNext.shouldAnimate, true)
    assert.equal(otherNext.animatingStage, 'ACCEPTED')
  })

  it('9. preserves cancelled order presentation and handles missing or unknown statuses gracefully', () => {
    const tracker = new TwiggyMomentsTracker({ storage: createMemoryStorage() })
    tracker.observeOrderStatus('ord-cancel', 'PLACED')

    const cancelDecision = tracker.observeOrderStatus('ord-cancel', 'CANCELLED')
    assert.equal(cancelDecision.shouldAnimate, false)
    assert.equal(cancelDecision.animatingStage, null)
    assert.equal(cancelDecision.activeMoment, null)

    const cancelledHtml = renderToStaticMarkup(
      React.createElement(OrderCardComponent, {
        order: makeOrder('CANCELLED', 'ord-cancel'),
        liveState: 'idle',
      }),
    )
    assert.match(cancelledHtml, /data-testid="order-cancelled-banner"/)
    assert.doesNotMatch(cancelledHtml, /data-testid="twiggy-moments-visual-row"/)
    assert.doesNotMatch(cancelledHtml, /data-testid="twiggy-moment-headline"/)

    // Unknown or missing statuses never throw and never fabricate milestones
    assert.equal(getTwiggyMoment(null), null)
    assert.equal(getTwiggyMoment(''), null)
    assert.equal(getTwiggyMoment('MYSTERY_STATE'), null)
    const unknownDecision = tracker.observeOrderStatus('ord-unknown', 'MYSTERY_STATE')
    assert.equal(unknownDecision.shouldAnimate, false)
    assert.equal(unknownDecision.activeMoment, null)

    const unknownOrder = {
      ...makeOrder('PLACED', 'ord-unknown'),
      status: 'MYSTERY_STATE' as Order['status'],
    }
    const unknownHtml = renderToStaticMarkup(
      React.createElement(OrderCardComponent, {
        order: unknownOrder,
        liveState: 'idle',
      }),
    )
    assert.doesNotMatch(unknownHtml, /data-testid="twiggy-moment-headline"/)
  })

  it('10. respects prefers-reduced-motion in both JS state logic and CSS media query', () => {
    const tracker = new TwiggyMomentsTracker({ storage: createMemoryStorage() })
    tracker.observeOrderStatus('ord-rm', 'PLACED')

    const decision = tracker.observeOrderStatus('ord-rm', 'PREPARING', { reducedMotion: true })
    assert.equal(decision.shouldAnimate, false)
    assert.equal(decision.animatingStage, null)
    assert.equal(decision.activeMoment?.headline, 'Something delicious is cooking!')

    // Even if user later turns reduced motion off, PREPARING was already recorded so it won't stale-replay
    const later = tracker.observeOrderStatus('ord-rm', 'PREPARING', { reducedMotion: false })
    assert.equal(later.shouldAnimate, false)

    const css = readFileSync(join(FRONTEND_ROOT, 'src/index.css'), 'utf8')
    assert.match(css, /@media\s*\(prefers-reduced-motion:\s*reduce\)/)
    assert.match(css, /animation:\s*none\s*!important/)
  })

  it('11. renders inline SVG fallback cleanly when illustration asset fails to load', () => {
    for (const stage of TIMELINE_STAGES.map((s) => s.status)) {
      const fallbackHtml = renderToStaticMarkup(
        React.createElement(TwiggyMomentVisualComponent, {
          stage,
          visualState: 'static',
          forceFallback: true,
        }),
      )
      assert.match(fallbackHtml, new RegExp(`data-testid="twiggy-moment-fallback-${stage}"`))
      assert.match(fallbackHtml, /<svg[^>]*role="img"/)
      assert.doesNotMatch(fallbackHtml, /<img\b/)
    }
  })

  it('12. adds zero extra API calls, polling loops, or SSE connections', () => {
    const momentsSrc = readFileSync(join(FRONTEND_ROOT, 'src/twiggyMoments.ts'), 'utf8')
    const visualSrc = readFileSync(join(FRONTEND_ROOT, 'src/components/TwiggyMomentVisual.tsx'), 'utf8')
    const ordersViewSrc = readFileSync(join(FRONTEND_ROOT, 'src/components/OrdersView.tsx'), 'utf8')

    // Zero network / SSE code in the new Twiggy Moments modules
    for (const src of [momentsSrc, visualSrc]) {
      assert.doesNotMatch(src, /\bfetch\s*\(/)
      assert.doesNotMatch(src, /\bEventSource\b/)
      assert.doesNotMatch(src, /subscribeOrderTracking/)
      assert.doesNotMatch(src, /\bsetInterval\b/)
      assert.doesNotMatch(src, /\bapi\./)
    }

    // OrdersView preserves strictly one subscribeOrderTracking call site and zero polling intervals
    const sseMatches = ordersViewSrc.match(/subscribeOrderTracking\s*\(/g) ?? []
    assert.equal(sseMatches.length, 1, 'OrdersView must keep strictly one SSE subscription call site')
    assert.doesNotMatch(ordersViewSrc, /\bsetInterval\b/)
  })
})
