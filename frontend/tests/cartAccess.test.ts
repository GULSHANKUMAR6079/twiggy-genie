import assert from 'node:assert/strict'
import { mkdtempSync, rmSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { after, before, describe, it } from 'node:test'
import { pathToFileURL } from 'node:url'
import { build } from 'esbuild'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import {
  closeCart,
  getCartBadgeInfo,
  getInitialCartOpen,
  openCart,
  syncCartUpdate,
  toggleCart,
  type CartUiState,
} from '../src/cartUi.ts'
import { streamChatMessage } from '../src/api.ts'
import type { Cart, OrderPreview, UserProfile } from '../src/types.ts'

const FRONTEND_ROOT = resolve(import.meta.dirname, '..')

const TEST_USER: UserProfile = {
  id: 'u_test_1',
  email: 'diner@example.com',
  full_name: 'Asha Diner',
  is_eval_user: true,
  diet: 'veg',
  allergens: ['peanut'],
  default_budget: '500.00',
  city: 'Bengaluru',
  addresses: [],
  preferences: [],
  created_at: '2026-12-26T00:00:00Z',
}

const EMPTY_CART: Cart = {
  cart_id: 'cart_1',
  restaurant_id: null,
  restaurant_name: null,
  restaurant_is_open: null,
  version: 1,
  items: [],
  item_count: 0,
  subtotal: '0.00',
  delivery_fee: '0.00',
  total_amount: '0.00',
  eta: null,
  warnings: [],
}

function makeRasmalaiCart(quantity = 1, version = 2): Cart {
  const unitPrice = 120
  const total = (unitPrice * quantity).toFixed(2)
  return {
    cart_id: 'cart_1',
    restaurant_id: 'R042',
    restaurant_name: 'Mithai Junction',
    restaurant_is_open: true,
    version,
    items: [
      {
        id: 'ci_rasmalai',
        dish_id: 'D1042',
        dish_name: 'Rasmalai',
        veg_type: 'veg',
        jain_friendly: true,
        jain_known: true,
        spice_level: 0,
        allergens: ['dairy'],
        unit_price: '120.00',
        quantity,
        line_total: total,
        prep_minutes: 10,
      },
    ],
    item_count: quantity,
    subtotal: total,
    delivery_fee: '0.00',
    total_amount: total,
    eta: {
      prep_minutes: 10,
      travel_minutes: 12,
      handoff_minutes: 5,
      distance_km: 3.4,
      total_minutes: 27,
      simulated: true,
      method: 'haversine_straight_line',
    },
    warnings: [],
  }
}

let tempDir: string
let ChatViewComponent: React.ComponentType<Record<string, unknown>>
let CartPanelComponent: React.ComponentType<Record<string, unknown>>

before(async () => {
  tempDir = mkdtempSync(join(FRONTEND_ROOT, 'node_modules', '.twiggy-test-'))
  const chatOut = join(tempDir, 'ChatView.mjs')
  const cartOut = join(tempDir, 'CartPanel.mjs')

  await Promise.all([
    build({
      entryPoints: [join(FRONTEND_ROOT, 'src/components/ChatView.tsx')],
      bundle: true,
      format: 'esm',
      platform: 'node',
      jsx: 'automatic',
      external: ['react', 'react-dom', 'lucide-react'],
      outfile: chatOut,
    }),
    build({
      entryPoints: [join(FRONTEND_ROOT, 'src/components/CartPanel.tsx')],
      bundle: true,
      format: 'esm',
      platform: 'node',
      jsx: 'automatic',
      external: ['react', 'react-dom', 'lucide-react'],
      outfile: cartOut,
    }),
  ])

  const chatMod = await import(pathToFileURL(chatOut).href)
  const cartMod = await import(pathToFileURL(cartOut).href)
  ChatViewComponent = chatMod.ChatView
  CartPanelComponent = cartMod.CartPanel
})

after(() => {
  if (tempDir) {
    rmSync(tempDir, { recursive: true, force: true })
  }
})

const noopAsync = async () => {}

describe('Cart access, visibility, panel rendering, and MCP synchronization', () => {
  it('renders a clearly visible cart button with icon and count in the main chat header', () => {
    const html = renderToStaticMarkup(
      React.createElement(ChatViewComponent, {
        user: TEST_USER,
        cart: EMPTY_CART,
        isCartOpen: false,
        messages: [],
        streamingText: '',
        liveTraces: [],
        livePreview: null,
        isStreaming: false,
        streamError: null,
        placedByConfirmation: {},
        invalidatedByConfirmation: {},
        onSend: noopAsync,
        onStopStream: () => {},
        onToggleCart: () => {},
        onConfirmPlace: noopAsync,
      }),
    )

    assert.match(html, /data-testid="chat-cart-button"/)
    assert.match(html, /aria-label="Cart \(empty\)"/)
    assert.match(html, /aria-expanded="false"/)
    assert.match(html, /<svg[^>]*>/)
    assert.match(html, />Cart<\/span>/)
    assert.match(html, /data-testid="chat-cart-count"[^>]*>0<\/span>/)
  })

  it('shows updated item count and total in the chat header immediately after adding Rasmalai', () => {
    const rasmalaiCart = makeRasmalaiCart(1, 2)
    const badge = getCartBadgeInfo(rasmalaiCart)
    assert.deepEqual(badge, {
      itemCount: 1,
      hasItems: true,
      totalAmount: '120.00',
      ariaLabel: 'Cart (1 item, total ₹120.00)',
    })

    const html = renderToStaticMarkup(
      React.createElement(ChatViewComponent, {
        user: TEST_USER,
        cart: rasmalaiCart,
        isCartOpen: false,
        messages: [],
        streamingText: '',
        liveTraces: [],
        livePreview: null,
        isStreaming: false,
        streamError: null,
        placedByConfirmation: {},
        invalidatedByConfirmation: {},
        onSend: noopAsync,
        onStopStream: () => {},
        onToggleCart: () => {},
        onConfirmPlace: noopAsync,
      }),
    )

    assert.match(html, /data-testid="chat-cart-count"[^>]*>1<\/span>/)
    assert.match(html, /data-testid="chat-cart-total"[^>]*>₹120<\/span>/)
    assert.match(html, /aria-label="Cart \(1 item, total ₹120\.00\)"/)
  })

  it('supports opening and closing the cart across desktop (1024px & 1440px) and mobile viewports', () => {
    // Mobile (390px) and standard 1024px laptop start closed; wide desktop (1440px) starts docked open
    assert.equal(getInitialCartOpen(390), false)
    assert.equal(getInitialCartOpen(1024), false)
    assert.equal(getInitialCartOpen(1279), false)
    assert.equal(getInitialCartOpen(1280), true)
    assert.equal(getInitialCartOpen(1440), true)

    let state: CartUiState = {
      cart: makeRasmalaiCart(1, 2),
      activePreview: null,
      isCartOpen: getInitialCartOpen(1024),
    }
    assert.equal(state.isCartOpen, false)

    state = toggleCart(state)
    assert.equal(state.isCartOpen, true)

    state = closeCart(state)
    assert.equal(state.isCartOpen, false)

    state = openCart(state)
    assert.equal(state.isCartOpen, true)

    // Verify rendered aria-expanded reflects open state and CartPanel renders accessible close button
    const openChatHtml = renderToStaticMarkup(
      React.createElement(ChatViewComponent, {
        user: TEST_USER,
        cart: state.cart,
        isCartOpen: true,
        messages: [],
        streamingText: '',
        liveTraces: [],
        livePreview: null,
        isStreaming: false,
        streamError: null,
        placedByConfirmation: {},
        invalidatedByConfirmation: {},
        onSend: noopAsync,
        onStopStream: () => {},
        onToggleCart: () => {},
        onConfirmPlace: noopAsync,
      }),
    )
    assert.match(openChatHtml, /aria-expanded="true"/)

    const panelHtml = renderToStaticMarkup(
      React.createElement(CartPanelComponent, {
        cart: state.cart,
        activePreview: null,
        onUpdateQty: noopAsync,
        onClearCart: noopAsync,
        onPreviewOrder: noopAsync,
        onConfirmPlace: noopAsync,
        onClose: () => {},
      }),
    )
    assert.match(panelHtml, /data-testid="cart-panel"/)
    assert.match(panelHtml, /data-testid="close-cart-button"/)
    assert.match(panelHtml, /aria-label="Close cart"/)
  })

  it('displays dish name, restaurant, quantity, unit price, subtotal, total, and qty/remove controls in CartPanel', () => {
    const rasmalaiQty2 = makeRasmalaiCart(2, 3)
    const html = renderToStaticMarkup(
      React.createElement(CartPanelComponent, {
        cart: rasmalaiQty2,
        activePreview: null,
        onUpdateQty: noopAsync,
        onClearCart: noopAsync,
        onPreviewOrder: noopAsync,
        onConfirmPlace: noopAsync,
        onClose: () => {},
      }),
    )

    assert.match(html, /Mithai Junction/)
    assert.match(html, /Rasmalai/)
    assert.match(html, /₹120 each/)
    assert.match(html, /data-testid="cart-panel-count"[^>]*>2<\/span>/)
    assert.match(html, /Subtotal<\/span><span>₹240<\/span>/)
    assert.match(html, /Total<\/span><span>₹240<\/span>/)
    assert.match(html, /aria-label="Increase quantity"/)
    assert.match(html, /aria-label="Decrease quantity"/)
    assert.match(html, /aria-label="Remove item"/)
    assert.match(html, /Preview &amp; Confirm Checkout/)
  })

  it('synchronizes cart state and UI immediately when MCP add_to_cart emits an SSE cart_update event', async () => {
    const stalePreview: OrderPreview = {
      confirmation_id: 'cnf_stale',
      restaurant_id: 'R042',
      restaurant_name: 'Mithai Junction',
      cart_version: 1,
      items: [],
      subtotal: '0.00',
      delivery_fee: '0.00',
      total_amount: '0.00',
      eta: makeRasmalaiCart(1).eta!,
      delivery_address: { label: 'Home', line1: 'Indiranagar', city: 'Bengaluru' },
      requires_high_value_reconfirm: false,
      warnings: [],
      expires_at: '2099-01-01T00:00:00Z',
    }

    let state: CartUiState = {
      cart: EMPTY_CART,
      activePreview: stalePreview,
      isCartOpen: false,
    }

    const rasmalaiCart = makeRasmalaiCart(1, 2)
    const ssePayload = [
      `event: tool_start\ndata: ${JSON.stringify({
        step_id: 's1',
        tool_name: 'add_to_cart',
        label: 'Updating cart',
        arguments: { dish_id: 'D1042', quantity: 1 },
      })}\n\n`,
      `event: tool_end\ndata: ${JSON.stringify({
        step_id: 's1',
        tool_name: 'add_to_cart',
        label: 'Updating cart',
        arguments: { dish_id: 'D1042', quantity: 1 },
        status: 'success',
        duration_ms: 14,
        summary: 'Cart now has 1 item(s) — total ₹120.00',
        error_code: null,
      })}\n\n`,
      `event: cart_update\ndata: ${JSON.stringify(rasmalaiCart)}\n\n`,
      `event: token\ndata: ${JSON.stringify({ delta: 'Added Rasmalai to your cart!' })}\n\n`,
      `event: done\ndata: ${JSON.stringify({ conversation_id: 'conv_1' })}\n\n`,
    ].join('')

    const originalFetch = globalThis.fetch
    globalThis.fetch = (async () => {
      const encoder = new TextEncoder()
      const stream = new ReadableStream({
        start(controller) {
          controller.enqueue(encoder.encode(ssePayload))
          controller.close()
        },
      })
      return new Response(stream, {
        status: 200,
        headers: { 'Content-Type': 'text/event-stream' },
      })
    }) as typeof fetch

    try {
      await streamChatMessage('tok_test', 'conv_1', 'Add Rasmalai to my cart', {
        onCartUpdate: (updatedCart) => {
          state = syncCartUpdate(state, updatedCart)
        },
      })
    } finally {
      globalThis.fetch = originalFetch
    }

    assert.equal(state.cart?.item_count, 1)
    assert.equal(state.cart?.items[0].dish_name, 'Rasmalai')
    assert.equal(state.cart?.total_amount, '120.00')
    // Changing cart version invalidates stale preview
    assert.equal(state.activePreview, null)

    // Opening cart after MCP add_to_cart displays Rasmalai and ₹120 immediately
    state = openCart(state)
    const panelHtml = renderToStaticMarkup(
      React.createElement(CartPanelComponent, {
        cart: state.cart,
        activePreview: state.activePreview,
        onUpdateQty: noopAsync,
        onClearCart: noopAsync,
        onPreviewOrder: noopAsync,
        onConfirmPlace: noopAsync,
        onClose: () => {},
      }),
    )
    assert.match(panelHtml, /Rasmalai/)
    assert.match(panelHtml, /Mithai Junction/)
    assert.match(panelHtml, /₹120/)
  })

  it('renders clean empty cart state in both ChatView button and CartPanel', () => {
    const badge = getCartBadgeInfo(EMPTY_CART)
    assert.equal(badge.itemCount, 0)
    assert.equal(badge.hasItems, false)
    assert.equal(badge.totalAmount, null)

    const chatHtml = renderToStaticMarkup(
      React.createElement(ChatViewComponent, {
        user: TEST_USER,
        cart: EMPTY_CART,
        isCartOpen: true,
        messages: [],
        streamingText: '',
        liveTraces: [],
        livePreview: null,
        isStreaming: false,
        streamError: null,
        placedByConfirmation: {},
        invalidatedByConfirmation: {},
        onSend: noopAsync,
        onStopStream: () => {},
        onToggleCart: () => {},
        onConfirmPlace: noopAsync,
      }),
    )
    assert.match(chatHtml, /data-testid="chat-cart-count"[^>]*>0<\/span>/)
    assert.doesNotMatch(chatHtml, /data-testid="chat-cart-total"/)

    const panelHtml = renderToStaticMarkup(
      React.createElement(CartPanelComponent, {
        cart: EMPTY_CART,
        activePreview: null,
        onUpdateQty: noopAsync,
        onClearCart: noopAsync,
        onPreviewOrder: noopAsync,
        onConfirmPlace: noopAsync,
        onClose: () => {},
      }),
    )
    assert.match(panelHtml, /Your cart is empty/)
    assert.doesNotMatch(panelHtml, /Preview &amp; Confirm Checkout/)
  })
})
