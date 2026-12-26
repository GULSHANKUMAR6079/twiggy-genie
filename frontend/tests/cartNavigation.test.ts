import assert from 'node:assert/strict'
import { mkdtempSync, rmSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { after, before, describe, it } from 'node:test'
import { pathToFileURL } from 'node:url'
import { build } from 'esbuild'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { syncCartUpdate, type CartUiState } from '../src/cartUi.ts'
import type { Cart, OrderPreview, UserProfile } from '../src/types.ts'

const FRONTEND_ROOT = resolve(import.meta.dirname, '..')

const TEST_USER: UserProfile = {
  id: 'u_nav_1',
  email: 'nav@example.com',
  full_name: 'Priya Diner',
  is_eval_user: true,
  diet: 'veg',
  allergens: [],
  default_budget: '500.00',
  city: 'Bengaluru',
  addresses: [],
  preferences: [],
  created_at: '2026-12-26T00:00:00Z',
}

const EMPTY_CART: Cart = {
  cart_id: 'cart_nav_1',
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

function makeCart(qty: number, version = 2): Cart {
  if (qty <= 0) {
    return { ...EMPTY_CART, version }
  }
  const total = (220 * qty).toFixed(2)
  return {
    cart_id: 'cart_nav_1',
    restaurant_id: 'R001',
    restaurant_name: 'Dakshin Spice House',
    restaurant_is_open: true,
    version,
    items: [
      {
        id: 'ci_dosa_1',
        dish_id: 'D0001',
        dish_name: 'Ghee Roast Dosa',
        veg_type: 'veg',
        jain_friendly: false,
        jain_known: true,
        spice_level: 2,
        allergens: ['dairy'],
        unit_price: '220.00',
        quantity: qty,
        line_total: total,
        prep_minutes: 15,
      },
    ],
    item_count: qty,
    subtotal: total,
    delivery_fee: '0.00',
    total_amount: total,
    eta: {
      prep_minutes: 15,
      travel_minutes: 10,
      handoff_minutes: 5,
      distance_km: 3.1,
      total_minutes: 30,
      simulated: true,
      method: 'haversine_straight_line',
    },
    warnings: [],
  }
}

let tempDir: string
let DesktopSidebar: React.ComponentType<Record<string, unknown>>
let MobileHeader: React.ComponentType<Record<string, unknown>>
let MobileNavDrawer: React.ComponentType<Record<string, unknown>>
let CartPanel: React.ComponentType<Record<string, unknown>>
let parseNavTabFromHash: (hash?: string) => string
let PRIMARY_NAV_ITEMS: readonly { id: string; label: string }[]

before(async () => {
  tempDir = mkdtempSync(join(FRONTEND_ROOT, 'node_modules', '.twiggy-nav-test-'))
  const navOut = join(tempDir, 'AppNavigation.mjs')
  const cartOut = join(tempDir, 'CartPanel.mjs')

  await Promise.all([
    build({
      entryPoints: [join(FRONTEND_ROOT, 'src/components/AppNavigation.tsx')],
      bundle: true,
      format: 'esm',
      platform: 'node',
      jsx: 'automatic',
      external: ['react', 'react-dom', 'lucide-react'],
      outfile: navOut,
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

  const navMod = await import(pathToFileURL(navOut).href)
  const cartMod = await import(pathToFileURL(cartOut).href)
  DesktopSidebar = navMod.DesktopSidebar
  MobileHeader = navMod.MobileHeader
  MobileNavDrawer = navMod.MobileNavDrawer
  parseNavTabFromHash = navMod.parseNavTabFromHash
  PRIMARY_NAV_ITEMS = navMod.PRIMARY_NAV_ITEMS
  CartPanel = cartMod.CartPanel
})

after(() => {
  if (tempDir) {
    rmSync(tempDir, { recursive: true, force: true })
  }
})

const noop = () => {}
const noopAsync = async () => {}

describe('Permanent Cart navigation (desktop sidebar, mobile drawer) and dedicated Cart view', () => {
  it('places Cart in the desktop sidebar strictly between Discover Restaurants and Orders with icon and live badge across every page', () => {
    assert.deepEqual(
      PRIMARY_NAV_ITEMS.map((item) => item.id),
      ['chat', 'discover', 'cart', 'orders', 'profile'],
    )

    const cart = makeCart(2, 3)
    for (const activeTab of ['chat', 'discover', 'cart', 'orders', 'profile'] as const) {
      const html = renderToStaticMarkup(
        React.createElement(DesktopSidebar, {
          user: TEST_USER,
          activeTab,
          cart,
          ordersCount: 1,
          conversations: [],
          activeConvId: null,
          onSelectTab: noop,
          onNewChat: noop,
          onOpenConversation: noop,
          onLogout: noop,
        }),
      )

      const chatIdx = html.indexOf('data-testid="sidebar-nav-chat"')
      const discoverIdx = html.indexOf('data-testid="sidebar-nav-discover"')
      const cartIdx = html.indexOf('data-testid="sidebar-nav-cart"')
      const ordersIdx = html.indexOf('data-testid="sidebar-nav-orders"')
      const profileIdx = html.indexOf('data-testid="sidebar-nav-profile"')

      assert.ok(chatIdx >= 0 && discoverIdx > chatIdx, `Discover must follow Genie Assistant on ${activeTab}`)
      assert.ok(cartIdx > discoverIdx, `Cart must follow Discover Restaurants on ${activeTab}`)
      assert.ok(ordersIdx > cartIdx, `Orders must follow Cart on ${activeTab}`)
      assert.ok(profileIdx > ordersIdx, `Profile must follow Orders on ${activeTab}`)

      // Cart item has shopping-cart icon SVG and live count badge = 2
      assert.match(html, /data-testid="sidebar-nav-cart"[^>]*aria-label="Cart \(2 items\)"/)
      assert.match(html, /data-testid="sidebar-cart-badge"[^>]*>2<\/span>/)

      if (activeTab === 'cart') {
        assert.match(html, /data-testid="sidebar-nav-cart"[^>]*aria-current="page"/)
      } else {
        assert.doesNotMatch(html, /data-testid="sidebar-nav-cart"[^>]*aria-current="page"/)
      }
    }
  })

  it('includes Cart in the mobile navigation drawer alongside Genie Assistant, Discover Restaurants, Orders, and Profile', () => {
    const cart = makeCart(3, 4)

    // Closed drawer renders nothing; mobile header still exposes hamburger menu + Cart button
    const closedDrawerHtml = renderToStaticMarkup(
      React.createElement(MobileNavDrawer, {
        isOpen: false,
        onClose: noop,
        user: TEST_USER,
        activeTab: 'discover',
        cart,
        ordersCount: 0,
        conversations: [],
        activeConvId: null,
        onSelectTab: noop,
        onNewChat: noop,
        onOpenConversation: noop,
        onLogout: noop,
      }),
    )
    assert.equal(closedDrawerHtml, '')

    const headerHtml = renderToStaticMarkup(
      React.createElement(MobileHeader, {
        activeTab: 'discover',
        cart,
        isMenuOpen: false,
        onOpenMenu: noop,
        onSelectCart: noop,
      }),
    )
    assert.match(headerHtml, /data-testid="mobile-menu-button"[^>]*aria-expanded="false"/)
    assert.match(headerHtml, /data-testid="mobile-cart-button"/)
    assert.match(headerHtml, /data-testid="mobile-header-cart-badge"[^>]*>3<\/span>/)

    // Open drawer contains all 5 destinations in the exact canonical order with live Cart badge
    const openDrawerHtml = renderToStaticMarkup(
      React.createElement(MobileNavDrawer, {
        isOpen: true,
        onClose: noop,
        user: TEST_USER,
        activeTab: 'cart',
        cart,
        ordersCount: 2,
        conversations: [],
        activeConvId: null,
        onSelectTab: noop,
        onNewChat: noop,
        onOpenConversation: noop,
        onLogout: noop,
      }),
    )

    assert.match(openDrawerHtml, /data-testid="mobile-nav-drawer"[^>]*role="dialog"/)
    const discoverIdx = openDrawerHtml.indexOf('data-testid="mobile-drawer-nav-discover"')
    const cartIdx = openDrawerHtml.indexOf('data-testid="mobile-drawer-nav-cart"')
    const ordersIdx = openDrawerHtml.indexOf('data-testid="mobile-drawer-nav-orders"')
    const profileIdx = openDrawerHtml.indexOf('data-testid="mobile-drawer-nav-profile"')
    assert.ok(discoverIdx > 0 && cartIdx > discoverIdx && ordersIdx > cartIdx && profileIdx > ordersIdx)
    assert.match(openDrawerHtml, /data-testid="mobile-drawer-nav-cart"[^>]*aria-current="page"/)
    assert.match(openDrawerHtml, /data-testid="mobile-drawer-cart-badge"[^>]*>3<\/span>/)
  })

  it('renders the dedicated Cart view with restaurant, items, unit price, line subtotal, qty/remove controls, clear cart, and checkout', () => {
    const cart = makeCart(2, 3)
    const html = renderToStaticMarkup(
      React.createElement(CartPanel, {
        variant: 'page',
        cart,
        activePreview: null,
        onUpdateQty: noopAsync,
        onClearCart: noopAsync,
        onPreviewOrder: noopAsync,
        onConfirmPlace: noopAsync,
        onDiscoverRestaurants: noop,
      }),
    )

    assert.match(html, /data-testid="cart-view"/)
    assert.doesNotMatch(html, /data-testid="close-cart-button"/)
    assert.match(html, /<h1[^>]*>Your Cart<\/h1>/)
    assert.match(html, /data-testid="clear-cart-button"[^>]*>Clear Cart<\/button>/)
    assert.match(html, /Dakshin Spice House/)
    assert.match(html, /Ghee Roast Dosa/)
    assert.match(html, /₹220 each/)
    assert.match(html, /Subtotal<\/span><span>₹440<\/span>/)
    assert.match(html, /Total<\/span><span>₹440<\/span>/)
    assert.match(html, /aria-label="Decrease quantity"/)
    assert.match(html, /aria-label="Increase quantity"/)
    assert.match(html, /aria-label="Remove item"/)
    assert.match(html, /Preview &amp; Confirm Checkout/)
  })

  it('preserves the order preview and confirmation-ID checkout flow inside the dedicated Cart view', () => {
    const cart = makeCart(2, 5)
    const preview: OrderPreview = {
      confirmation_id: 'cnf_page_001',
      restaurant_id: 'R001',
      restaurant_name: 'Dakshin Spice House',
      cart_version: 5,
      items: cart.items,
      subtotal: '440.00',
      delivery_fee: '0.00',
      total_amount: '440.00',
      eta: cart.eta!,
      delivery_address: { label: 'Home', line1: 'Indiranagar', city: 'Bengaluru' },
      requires_high_value_reconfirm: false,
      warnings: [],
      expires_at: '2099-01-01T00:00:00Z',
    }

    const html = renderToStaticMarkup(
      React.createElement(CartPanel, {
        variant: 'page',
        cart,
        activePreview: preview,
        onUpdateQty: noopAsync,
        onClearCart: noopAsync,
        onPreviewOrder: noopAsync,
        onConfirmPlace: noopAsync,
        onDiscoverRestaurants: noop,
      }),
    )

    assert.match(html, /cnf_page_001/)
    assert.match(html, /Confirm &amp; Place Order/)
  })

  it('synchronizes badges and renders empty state with Discover Restaurants button after removing the last item', () => {
    let state: CartUiState = {
      cart: makeCart(1, 2),
      activePreview: null,
      isCartOpen: false,
    }

    // Increment qty 1 -> 2
    state = syncCartUpdate(state, makeCart(2, 3))
    const sidebarQty2 = renderToStaticMarkup(
      React.createElement(DesktopSidebar, {
        user: TEST_USER,
        activeTab: 'discover',
        cart: state.cart,
        ordersCount: 0,
        conversations: [],
        activeConvId: null,
        onSelectTab: noop,
        onNewChat: noop,
        onOpenConversation: noop,
        onLogout: noop,
      }),
    )
    assert.match(sidebarQty2, /data-testid="sidebar-cart-badge"[^>]*>2<\/span>/)

    // Remove last item -> qty 0
    state = syncCartUpdate(state, makeCart(0, 4))
    const sidebarEmpty = renderToStaticMarkup(
      React.createElement(DesktopSidebar, {
        user: TEST_USER,
        activeTab: 'cart',
        cart: state.cart,
        ordersCount: 0,
        conversations: [],
        activeConvId: null,
        onSelectTab: noop,
        onNewChat: noop,
        onOpenConversation: noop,
        onLogout: noop,
      }),
    )
    assert.match(sidebarEmpty, /data-testid="sidebar-cart-badge"[^>]*>0<\/span>/)

    const emptyViewHtml = renderToStaticMarkup(
      React.createElement(CartPanel, {
        variant: 'page',
        cart: state.cart,
        activePreview: null,
        onUpdateQty: noopAsync,
        onClearCart: noopAsync,
        onPreviewOrder: noopAsync,
        onConfirmPlace: noopAsync,
        onDiscoverRestaurants: noop,
      }),
    )
    assert.match(emptyViewHtml, /data-testid="cart-empty-state"/)
    assert.match(emptyViewHtml, /Your cart is empty/)
    assert.match(emptyViewHtml, /data-testid="empty-cart-discover-button"[^>]*>.*Discover Restaurants<\/button>/)
    assert.doesNotMatch(emptyViewHtml, /Preview &amp; Confirm Checkout/)
  })

  it('parses URL hash routes safely for page-refresh navigation persistence', () => {
    assert.equal(parseNavTabFromHash(''), 'chat')
    assert.equal(parseNavTabFromHash('#cart'), 'cart')
    assert.equal(parseNavTabFromHash('#discover'), 'discover')
    assert.equal(parseNavTabFromHash('#orders'), 'orders')
    assert.equal(parseNavTabFromHash('#profile'), 'profile')
    assert.equal(parseNavTabFromHash('#/cart'), 'cart')
    assert.equal(parseNavTabFromHash('#unknown'), 'chat')
  })
})
