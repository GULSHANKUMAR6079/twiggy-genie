import assert from 'node:assert/strict'
import { mkdtempSync, rmSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { after, before, describe, it } from 'node:test'
import { pathToFileURL } from 'node:url'
import { build } from 'esbuild'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import {
  findCartItemForDish,
  getDishCartQuantity,
  getDishControlMode,
  getMenuStickyCartSummary,
  openCart,
  syncCartUpdate,
  type CartUiState,
} from '../src/cartUi.ts'
import type { Cart, Dish, MenuResponse, OrderPreview } from '../src/types.ts'

const FRONTEND_ROOT = resolve(import.meta.dirname, '..')

const SAFE_DOSA: Dish = {
  id: 'D0001',
  restaurant_id: 'R001',
  name: 'Mysore Masala Dosa',
  cuisine: 'South Indian',
  veg_type: 'veg',
  jain_friendly: false,
  jain_known: true,
  spice_level: 3,
  allergens: [],
  allergens_known: true,
  price: '343.00',
  prep_minutes: 15,
  rating: '4.6',
  is_available: true,
  compatible_with_profile: true,
  incompatibility_reason: null,
}

const SAFE_IDLI: Dish = {
  id: 'D0002',
  restaurant_id: 'R001',
  name: 'Steamed Idli',
  cuisine: 'South Indian',
  veg_type: 'veg',
  jain_friendly: true,
  jain_known: true,
  spice_level: 1,
  allergens: [],
  allergens_known: true,
  price: '120.00',
  prep_minutes: 10,
  rating: '4.5',
  is_available: true,
  compatible_with_profile: true,
  incompatibility_reason: null,
}

const PEANUT_CHUTNEY_DISH: Dish = {
  id: 'D0009',
  restaurant_id: 'R001',
  name: 'Peanut Masala Poha',
  cuisine: 'South Indian',
  veg_type: 'veg',
  jain_friendly: false,
  jain_known: true,
  spice_level: 2,
  allergens: ['peanuts'],
  allergens_known: true,
  price: '180.00',
  prep_minutes: 12,
  rating: '4.3',
  is_available: true,
  compatible_with_profile: false,
  incompatibility_reason: 'Contains allergens restricted by your profile: peanuts',
}

function makeMenu(isOpen = true): MenuResponse {
  return {
    restaurant: {
      id: 'R001',
      name: 'Dakshin Spice House',
      city: 'Bengaluru',
      cuisine: 'South Indian',
      description: 'Authentic South Indian kitchen.',
      lat: 12.9716,
      lng: 77.5946,
      rating: '4.6',
      open_hours: '08:00-22:30',
      is_open: isOpen,
      price_band: 2,
      eta: {
        prep_minutes: 15,
        travel_minutes: 10,
        handoff_minutes: 5,
        distance_km: 3.2,
        total_minutes: 30,
        simulated: true,
        method: 'haversine_straight_line',
      },
      min_dish_price: '120.00',
      max_dish_price: '343.00',
      veg_dish_count: 3,
      jain_dish_count: 1,
      matching_dishes: [],
    },
    dishes: [SAFE_DOSA, SAFE_IDLI, PEANUT_CHUTNEY_DISH],
    total_dishes: 3,
  }
}

const EMPTY_CART: Cart = {
  cart_id: 'cart_menu_1',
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

function makeCartWithQuantities(dosaQty: number, idliQty = 0, version = 2): Cart {
  const items = []
  let subtotal = 0
  if (dosaQty > 0) {
    const line = 343 * dosaQty
    subtotal += line
    items.push({
      id: 'ci_dosa',
      dish_id: 'D0001',
      dish_name: 'Mysore Masala Dosa',
      veg_type: 'veg',
      jain_friendly: false,
      jain_known: true,
      spice_level: 3,
      allergens: [],
      unit_price: '343.00',
      quantity: dosaQty,
      line_total: line.toFixed(2),
      prep_minutes: 15,
    })
  }
  if (idliQty > 0) {
    const line = 120 * idliQty
    subtotal += line
    items.push({
      id: 'ci_idli',
      dish_id: 'D0002',
      dish_name: 'Steamed Idli',
      veg_type: 'veg',
      jain_friendly: true,
      jain_known: true,
      spice_level: 1,
      allergens: [],
      unit_price: '120.00',
      quantity: idliQty,
      line_total: line.toFixed(2),
      prep_minutes: 10,
    })
  }
  const itemCount = dosaQty + idliQty
  const totalStr = subtotal.toFixed(2)
  return {
    cart_id: 'cart_menu_1',
    restaurant_id: itemCount > 0 ? 'R001' : null,
    restaurant_name: itemCount > 0 ? 'Dakshin Spice House' : null,
    restaurant_is_open: itemCount > 0 ? true : null,
    version,
    items,
    item_count: itemCount,
    subtotal: totalStr,
    delivery_fee: '0.00',
    total_amount: totalStr,
    eta: itemCount > 0 ? makeMenu().restaurant.eta : null,
    warnings: [],
  }
}

let tempDir: string
let RestaurantMenuModalComponent: React.ComponentType<Record<string, unknown>>

before(async () => {
  tempDir = mkdtempSync(join(FRONTEND_ROOT, 'node_modules', '.twiggy-menu-test-'))
  const discoverOut = join(tempDir, 'DiscoverView.mjs')
  await build({
    entryPoints: [join(FRONTEND_ROOT, 'src/components/DiscoverView.tsx')],
    bundle: true,
    format: 'esm',
    platform: 'node',
    jsx: 'automatic',
    external: ['react', 'react-dom', 'lucide-react'],
    outfile: discoverOut,
  })
  const mod = await import(pathToFileURL(discoverOut).href)
  RestaurantMenuModalComponent = mod.RestaurantMenuModal
})

after(() => {
  if (tempDir) {
    rmSync(tempDir, { recursive: true, force: true })
  }
})

const noop = () => {}

describe('Restaurant menu inline dish stepper, sticky bottom cart bar, and guardrails', () => {
  it('renders the original orange "+ Add" button when a dish is not in the cart and hides the sticky cart bar when empty', () => {
    assert.equal(getDishCartQuantity(EMPTY_CART, 'D0001'), 0)
    assert.equal(getDishControlMode(EMPTY_CART, 'D0001'), 'add')
    assert.equal(getMenuStickyCartSummary(EMPTY_CART).visible, false)

    const html = renderToStaticMarkup(
      React.createElement(RestaurantMenuModalComponent, {
        menu: makeMenu(true),
        loading: false,
        cart: EMPTY_CART,
        actionMsg: null,
        onClose: noop,
        onAddDish: noop,
        onUpdateDishQty: noop,
        onOpenCart: noop,
      }),
    )

    // Original orange "+ Add" button is present for compatible dishes
    assert.match(html, /data-testid="dish-add-D0001"[^>]*class="[^"]*bg-saffron-600 text-white[^"]*"/)
    assert.match(html, /data-testid="dish-add-D0001"[^>]*>.*Add<\/button>/)
    assert.match(html, /data-testid="dish-add-D0002"/)
    // No stepper when quantity is 0
    assert.doesNotMatch(html, /data-testid="dish-stepper-D0001"/)
    // Sticky cart bar is hidden when cart is empty
    assert.doesNotMatch(html, /data-testid="menu-sticky-cart-bar"/)
  })

  it('transitions "+ Add" into an inline orange "− 1 +" stepper after adding a dish while keeping unadded dishes as "+ Add"', () => {
    const cartWith1Dosa = makeCartWithQuantities(1, 0, 2)
    assert.equal(getDishCartQuantity(cartWith1Dosa, 'D0001'), 1)
    assert.equal(getDishControlMode(cartWith1Dosa, 'D0001'), 'stepper')
    assert.equal(getDishControlMode(cartWith1Dosa, 'D0002'), 'add')
    assert.equal(findCartItemForDish(cartWith1Dosa, 'd0001')?.id, 'ci_dosa')

    const html = renderToStaticMarkup(
      React.createElement(RestaurantMenuModalComponent, {
        menu: makeMenu(true),
        loading: false,
        cart: cartWith1Dosa,
        actionMsg: { type: 'ok', text: 'Added Mysore Masala Dosa to your cart.' },
        onClose: noop,
        onAddDish: noop,
        onUpdateDishQty: noop,
        onOpenCart: noop,
      }),
    )

    // D0001 replaced by inline orange stepper "− 1 +"
    assert.doesNotMatch(html, /data-testid="dish-add-D0001"/)
    assert.match(html, /data-testid="dish-stepper-D0001"[^>]*class="[^"]*bg-saffron-600[^"]*text-white[^"]*"/)
    assert.match(html, /data-testid="dish-dec-D0001"[^>]*aria-label="Decrease quantity of Mysore Masala Dosa"/)
    assert.match(html, /data-testid="dish-qty-D0001"[^>]*>1<\/span>/)
    assert.match(html, /data-testid="dish-inc-D0001"[^>]*aria-label="Increase quantity of Mysore Masala Dosa"/)

    // Unadded dish D0002 still renders original orange "+ Add"
    assert.match(html, /data-testid="dish-add-D0002"/)
    assert.doesNotMatch(html, /data-testid="dish-stepper-D0002"/)
  })

  it('reflects quantity increases (+) and decreases (−) and invalidates stale previews via shared cart state', () => {
    const stalePreview: OrderPreview = {
      confirmation_id: 'cnf_old',
      restaurant_id: 'R001',
      restaurant_name: 'Dakshin Spice House',
      cart_version: 2,
      items: [],
      subtotal: '343.00',
      delivery_fee: '0.00',
      total_amount: '343.00',
      eta: makeMenu().restaurant.eta,
      delivery_address: { label: 'Home', line1: 'MG Road', city: 'Bengaluru' },
      requires_high_value_reconfirm: false,
      warnings: [],
      expires_at: '2099-01-01T00:00:00Z',
    }

    let state: CartUiState = {
      cart: makeCartWithQuantities(1, 0, 2),
      activePreview: stalePreview,
      isCartOpen: false,
    }

    // User clicks "+" -> qty 1 -> 2 -> 3
    state = syncCartUpdate(state, makeCartWithQuantities(2, 0, 3))
    assert.equal(getDishCartQuantity(state.cart, 'D0001'), 2)
    assert.equal(state.activePreview, null)

    state = syncCartUpdate(state, makeCartWithQuantities(3, 1, 4))
    assert.equal(getDishCartQuantity(state.cart, 'D0001'), 3)
    assert.equal(getDishCartQuantity(state.cart, 'D0002'), 1)

    const htmlQty3 = renderToStaticMarkup(
      React.createElement(RestaurantMenuModalComponent, {
        menu: makeMenu(true),
        loading: false,
        cart: state.cart,
        actionMsg: null,
        onClose: noop,
        onAddDish: noop,
        onUpdateDishQty: noop,
        onOpenCart: noop,
      }),
    )
    assert.match(htmlQty3, /data-testid="dish-qty-D0001"[^>]*>3<\/span>/)
    assert.match(htmlQty3, /data-testid="dish-qty-D0002"[^>]*>1<\/span>/)
    assert.match(htmlQty3, /data-testid="menu-sticky-cart-count"[^>]*>4 items<\/span>/)
    assert.match(htmlQty3, /data-testid="menu-sticky-cart-total"[^>]*>₹1,149<\/span>/)

    // User clicks "−" on D0001 -> qty 3 -> 2
    state = syncCartUpdate(state, makeCartWithQuantities(2, 1, 5))
    assert.equal(getDishCartQuantity(state.cart, 'D0001'), 2)
  })

  it('restores the original orange "+ Add" button and hides sticky cart bar when quantity reaches zero', () => {
    let state: CartUiState = {
      cart: makeCartWithQuantities(1, 0, 2),
      activePreview: null,
      isCartOpen: false,
    }
    assert.equal(getDishControlMode(state.cart, 'D0001'), 'stepper')

    // User clicks "−" at qty 1 -> qty 0 removes item from shared cart
    state = syncCartUpdate(state, makeCartWithQuantities(0, 0, 3))
    assert.equal(getDishCartQuantity(state.cart, 'D0001'), 0)
    assert.equal(getDishControlMode(state.cart, 'D0001'), 'add')
    assert.equal(getMenuStickyCartSummary(state.cart).visible, false)

    const html = renderToStaticMarkup(
      React.createElement(RestaurantMenuModalComponent, {
        menu: makeMenu(true),
        loading: false,
        cart: state.cart,
        actionMsg: { type: 'ok', text: 'Removed Mysore Masala Dosa from your cart.' },
        onClose: noop,
        onAddDish: noop,
        onUpdateDishQty: noop,
        onOpenCart: noop,
      }),
    )

    assert.match(html, /data-testid="dish-add-D0001"[^>]*class="[^"]*bg-saffron-600 text-white[^"]*"/)
    assert.doesNotMatch(html, /data-testid="dish-stepper-D0001"/)
    assert.doesNotMatch(html, /data-testid="menu-sticky-cart-bar"/)
  })

  it('renders a responsive sticky bottom cart summary bar with icon, item count, and total that opens CartPanel across viewports', () => {
    const cart = makeCartWithQuantities(2, 0, 3)
    const summary = getMenuStickyCartSummary(cart)
    assert.deepEqual(summary, {
      visible: true,
      itemCount: 2,
      itemLabel: '2 items',
      totalAmount: '686.00',
      restaurantName: 'Dakshin Spice House',
      ariaLabel: 'View cart: 2 items, total ₹686.00',
    })

    // Opening cart from sticky bar opens shared CartPanel state
    let state: CartUiState = { cart, activePreview: null, isCartOpen: false }
    state = openCart(state)
    assert.equal(state.isCartOpen, true)

    const html = renderToStaticMarkup(
      React.createElement(RestaurantMenuModalComponent, {
        menu: makeMenu(true),
        loading: false,
        cart,
        actionMsg: null,
        onClose: noop,
        onAddDish: noop,
        onUpdateDishQty: noop,
        onOpenCart: noop,
      }),
    )

    // Responsive modal layering: z-40 on mobile/laptop (below z-50 CartPanel drawer) and xl:absolute on desktop (side-by-side with docked CartPanel)
    assert.match(html, /data-testid="restaurant-menu-modal"[^>]*class="[^"]*z-40[^"]*xl:absolute[^"]*"/)
    // Sticky bottom cart summary bar with icon, count, total, and View Cart button
    assert.match(html, /data-testid="menu-sticky-cart-bar"[^>]*class="[^"]*sticky bottom-0[^"]*"/)
    assert.match(html, /data-testid="menu-sticky-cart-button"[^>]*aria-label="View cart: 2 items, total ₹686\.00"/)
    assert.match(html, /data-testid="menu-sticky-cart-button"[^>]*>.*<svg[^>]*>/)
    assert.match(html, /data-testid="menu-sticky-cart-count"[^>]*>2 items<\/span>/)
    assert.match(html, /data-testid="menu-sticky-cart-total"[^>]*>₹686<\/span>/)
    assert.match(html, /View Cart/)
  })

  it('preserves diet/allergen incompatibility guardrails and closed-restaurant notices without switching rejected dishes to steppers', () => {
    const html = renderToStaticMarkup(
      React.createElement(RestaurantMenuModalComponent, {
        menu: makeMenu(false),
        loading: false,
        cart: EMPTY_CART,
        actionMsg: {
          type: 'err',
          text: '[ALLERGEN_VIOLATION] Peanut Masala Poha contains restricted allergen: peanuts',
        },
        onClose: noop,
        onAddDish: noop,
        onUpdateDishQty: noop,
        onOpenCart: noop,
      }),
    )

    // Closed restaurant notice preserved
    assert.match(html, /Closed — Ordering disabled/)
    // Allergen incompatibility warning preserved on dish row
    assert.match(html, /Contains allergens restricted by your profile: peanuts/)
    // Backend guardrail rejection error banner displayed
    assert.match(html, /data-testid="menu-action-message"[^>]*>\[ALLERGEN_VIOLATION\]/)
    // Rejected incompatible dish keeps muted "+ Add" button and NEVER turns into a stepper
    assert.match(html, /data-testid="dish-add-D0009"[^>]*class="[^"]*bg-stone-50 text-stone-500[^"]*"/)
    assert.doesNotMatch(html, /data-testid="dish-stepper-D0009"/)
  })
})
