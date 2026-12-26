import assert from 'node:assert/strict'
import { mkdtempSync, rmSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { after, before, describe, it } from 'node:test'
import { pathToFileURL } from 'node:url'
import { build } from 'esbuild'
import React from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import {
  applyAuthoritativeCart,
  canOptimisticallyAddDish,
  CartMutationCoordinator,
  createOptimisticCartState,
  createSnapshotFromCartItem,
  createSnapshotFromDish,
  deriveDisplayCart,
  OPTIMISTIC_ITEM_PREFIX,
  type CartApiAdapter,
} from '../src/cartOptimistic.ts'
import type { Cart, Dish, EtaInfo, MenuResponse, UserProfile } from '../src/types.ts'

const FRONTEND_ROOT = resolve(import.meta.dirname, '..')

const TEST_ETA: EtaInfo = {
  prep_minutes: 15,
  travel_minutes: 10,
  handoff_minutes: 5,
  distance_km: 3.1,
  total_minutes: 30,
  simulated: true,
  method: 'haversine_straight_line',
}

const TEST_RESTAURANT: MenuResponse['restaurant'] = {
  id: 'R001',
  name: 'Dakshin Spice House',
  city: 'Bengaluru',
  cuisine: 'South Indian',
  description: 'Authentic South Indian kitchen.',
  lat: 12.9716,
  lng: 77.5946,
  rating: '4.6',
  open_hours: '08:00-22:30',
  is_open: true,
  price_band: 2,
  eta: TEST_ETA,
  min_dish_price: '120.00',
  max_dish_price: '343.00',
  veg_dish_count: 3,
  jain_dish_count: 1,
  matching_dishes: [],
}

const DISH_DOSA: Dish = {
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

const DISH_IDLI: Dish = {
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
  price: '120.50',
  prep_minutes: 10,
  rating: '4.5',
  is_available: true,
  compatible_with_profile: true,
  incompatibility_reason: null,
}

const DISH_PEANUT_BLOCKED: Dish = {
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
  incompatibility_reason: 'Contains restricted allergen: peanuts',
}

const DISH_OTHER_RESTAURANT: Dish = {
  ...DISH_IDLI,
  id: 'D0500',
  restaurant_id: 'R002',
  name: 'Bombay Pav Bhaji',
}

const TEST_USER: UserProfile = {
  id: 'u_opt_1',
  email: 'opt@example.com',
  full_name: 'Aarav Tester',
  is_eval_user: true,
  diet: 'veg',
  allergens: ['peanuts'],
  default_budget: '1000.00',
  city: 'Bengaluru',
  addresses: [],
  preferences: [],
  created_at: '2026-12-26T00:00:00Z',
}

function makeCart(
  entries: Array<{ id: string; dish: Dish; qty: number }>,
  version: number,
  opts: { deliveryFee?: string; warnings?: Cart['warnings'] } = {},
): Cart {
  if (entries.length === 0) {
    return {
      cart_id: 'cart_opt_1',
      restaurant_id: null,
      restaurant_name: null,
      restaurant_is_open: null,
      version,
      items: [],
      item_count: 0,
      subtotal: '0.00',
      delivery_fee: '0.00',
      total_amount: '0.00',
      eta: null,
      warnings: [],
    }
  }
  const deliveryFeePaise = Math.round(Number(opts.deliveryFee ?? '0.00') * 100)
  let subtotalPaise = 0
  let itemCount = 0
  const items = entries.map(({ id, dish, qty }) => {
    const unitPaise = Math.round(Number(dish.price) * 100)
    const linePaise = unitPaise * qty
    subtotalPaise += linePaise
    itemCount += qty
    return {
      id,
      dish_id: dish.id,
      dish_name: dish.name,
      veg_type: dish.veg_type,
      jain_friendly: dish.jain_friendly,
      jain_known: dish.jain_known,
      spice_level: dish.spice_level,
      allergens: dish.allergens,
      unit_price: dish.price,
      quantity: qty,
      line_total: (linePaise / 100).toFixed(2),
      prep_minutes: dish.prep_minutes,
    }
  })
  return {
    cart_id: 'cart_opt_1',
    restaurant_id: entries[0].dish.restaurant_id,
    restaurant_name: TEST_RESTAURANT.name,
    restaurant_is_open: true,
    version,
    items,
    item_count: itemCount,
    subtotal: (subtotalPaise / 100).toFixed(2),
    delivery_fee: (deliveryFeePaise / 100).toFixed(2),
    total_amount: ((subtotalPaise + deliveryFeePaise) / 100).toFixed(2),
    eta: TEST_ETA,
    warnings: opts.warnings ?? [],
  }
}

interface Deferred<T> {
  promise: Promise<T>
  resolve: (value: T) => void
  reject: (err: unknown) => void
}

function createDeferred<T>(): Deferred<T> {
  let resolve!: (value: T) => void
  let reject!: (err: unknown) => void
  const promise = new Promise<T>((res, rej) => {
    resolve = res
    reject = rej
  })
  return { promise, resolve, reject }
}

let tempDir: string
let DesktopSidebar: React.ComponentType<Record<string, unknown>>
let MobileHeader: React.ComponentType<Record<string, unknown>>
let RestaurantMenuModal: React.ComponentType<Record<string, unknown>>
let CartPanel: React.ComponentType<Record<string, unknown>>

before(async () => {
  tempDir = mkdtempSync(join(FRONTEND_ROOT, 'node_modules', '.twiggy-opt-test-'))
  const navOut = join(tempDir, 'AppNavigation.mjs')
  const discoverOut = join(tempDir, 'DiscoverView.mjs')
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
      entryPoints: [join(FRONTEND_ROOT, 'src/components/DiscoverView.tsx')],
      bundle: true,
      format: 'esm',
      platform: 'node',
      jsx: 'automatic',
      external: ['react', 'react-dom', 'lucide-react'],
      outfile: discoverOut,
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

  const [navMod, discoverMod, cartMod] = await Promise.all([
    import(pathToFileURL(navOut).href),
    import(pathToFileURL(discoverOut).href),
    import(pathToFileURL(cartOut).href),
  ])
  DesktopSidebar = navMod.DesktopSidebar
  MobileHeader = navMod.MobileHeader
  RestaurantMenuModal = discoverMod.RestaurantMenuModal
  CartPanel = cartMod.CartPanel
})

after(() => {
  if (tempDir) {
    rmSync(tempDir, { recursive: true, force: true })
  }
})

const noop = () => {}
const noopAsync = async () => {}

describe('Optimistic cart state, coalescing, reconciliation, rollback, and multi-surface sync', () => {
  it('updates visible quantity, item count, subtotal, and total immediately before the API promise resolves, then reconciles cleanly', async () => {
    const addDeferred = createDeferred<Cart>()
    const calls: string[] = []
    const emissions: Array<{ cart: Cart | null; pending: boolean }> = []

    const adapter: CartApiAdapter = {
      addCartItem: (dishId, qty) => {
        calls.push(`POST:${dishId}:${qty}`)
        return addDeferred.promise
      },
      updateCartItem: async () => {
        throw new Error('unexpected update')
      },
      deleteCartItem: async () => {
        throw new Error('unexpected delete')
      },
      clearCart: async () => {
        throw new Error('unexpected clear')
      },
    }

    const coord = new CartMutationCoordinator(
      adapter,
      (cart, pending) => emissions.push({ cart, pending }),
      makeCart([], 1),
    )

    const p = coord.setDishQuantity(createSnapshotFromDish(DISH_DOSA, TEST_RESTAURANT), 1)

    // Synchronously emitted BEFORE server responds!
    const optimistic = coord.getDisplayCart()
    assert.ok(optimistic)
    assert.equal(optimistic.item_count, 1)
    assert.equal(optimistic.subtotal, '343.00')
    assert.equal(optimistic.total_amount, '343.00')
    assert.equal(optimistic.items[0].id, `${OPTIMISTIC_ITEM_PREFIX}D0001`)
    assert.equal(coord.isPending(), true)
    assert.deepEqual(calls, ['POST:D0001:1'])

    // Server resolves with real UUID item ID, authoritative delivery fee & warnings
    const serverCart = makeCart([{ id: 'ci_real_1', dish: DISH_DOSA, qty: 1 }], 2, {
      deliveryFee: '35.00',
      warnings: [{ code: 'BUDGET_WARNING', message: 'Near budget' }],
    })
    addDeferred.resolve(serverCart)
    await p

    const settled = coord.getDisplayCart()
    assert.ok(settled)
    assert.equal(settled.version, 2)
    assert.equal(settled.items[0].id, 'ci_real_1')
    assert.equal(settled.delivery_fee, '35.00')
    assert.equal(settled.total_amount, '378.00')
    assert.equal(settled.warnings.length, 1)
    assert.equal(coord.isPending(), false)
    assert.equal(emissions[emissions.length - 1].pending, false)
  })

  it('rolls back cleanly to the last confirmed cart when the server rejects or network fails', async () => {
    const initialCart = makeCart([{ id: 'ci_dosa', dish: DISH_DOSA, qty: 1 }], 2)
    const updateDeferred = createDeferred<Cart>()

    const adapter: CartApiAdapter = {
      addCartItem: async () => {
        throw new Error('unexpected add')
      },
      updateCartItem: () => updateDeferred.promise,
      deleteCartItem: async () => {
        throw new Error('unexpected delete')
      },
      clearCart: async () => {
        throw new Error('unexpected clear')
      },
    }

    const coord = new CartMutationCoordinator(adapter, noop, initialCart)
    const snap = createSnapshotFromCartItem(initialCart, initialCart.items[0])

    const p = coord.setDishQuantity(snap, 2)
    assert.equal(coord.getDisplayCart()?.item_count, 2)
    assert.equal(coord.getDisplayCart()?.total_amount, '686.00')

    updateDeferred.reject(new Error('[RESTAURANT_CLOSED] Restaurant just closed.'))
    await assert.rejects(() => p, /RESTAURANT_CLOSED/)

    // Rolled back cleanly to confirmed qty = 1
    const rolledBack = coord.getDisplayCart()
    assert.ok(rolledBack)
    assert.equal(rolledBack.item_count, 1)
    assert.equal(rolledBack.items[0].quantity, 1)
    assert.equal(rolledBack.total_amount, '343.00')
    assert.equal(coord.isPending(), false)
  })

  it('coalesces rapid repeated + clicks without dropping clicks, duplicating items, or flickering backward', async () => {
    const postDeferred = createDeferred<Cart>()
    const patchDeferred = createDeferred<Cart>()
    const calls: string[] = []
    const observedQtys: number[] = []

    const adapter: CartApiAdapter = {
      addCartItem: (dishId, qty) => {
        calls.push(`POST:${dishId}:${qty}`)
        return postDeferred.promise
      },
      updateCartItem: (itemId, qty) => {
        calls.push(`PATCH:${itemId}:${qty}`)
        return patchDeferred.promise
      },
      deleteCartItem: async () => {
        throw new Error('unexpected delete')
      },
      clearCart: async () => {
        throw new Error('unexpected clear')
      },
    }

    const coord = new CartMutationCoordinator(
      adapter,
      (cart) => observedQtys.push(cart?.items[0]?.quantity ?? 0),
      makeCart([], 1),
    )
    const snap = createSnapshotFromDish(DISH_DOSA, TEST_RESTAURANT)

    // User clicks + Add (0->1), then rapidly clicks + (1->2) and + (2->3) while POST is still in flight
    const p1 = coord.setDishQuantity(snap, 1)
    const p2 = coord.setDishQuantity(snap, 2)
    const p3 = coord.setDishQuantity(snap, 3)

    assert.equal(coord.getDisplayCart()?.items[0].quantity, 3)
    assert.equal(coord.getDisplayCart()?.total_amount, '1029.00')
    // Only ONE POST in flight; zero duplicate POSTs!
    assert.deepEqual(calls, ['POST:D0001:1'])

    // Initial POST returns qty=1: display MUST NOT flicker back to 1!
    postDeferred.resolve(makeCart([{ id: 'ci_dosa_real', dish: DISH_DOSA, qty: 1 }], 2))
    await Promise.resolve()
    await Promise.resolve()

    assert.equal(coord.getDisplayCart()?.items[0].quantity, 3)
    assert.ok(!observedQtys.slice(2).includes(1), `UI flickered back to 1: ${observedQtys}`)
    // Coalesced into ONE follow-up PATCH directly to qty=3 (skipped qty=2!)
    assert.deepEqual(calls, ['POST:D0001:1', 'PATCH:ci_dosa_real:3'])

    patchDeferred.resolve(makeCart([{ id: 'ci_dosa_real', dish: DISH_DOSA, qty: 3 }], 3))
    await Promise.all([p1, p2, p3])

    assert.equal(coord.getDisplayCart()?.items.length, 1)
    assert.equal(coord.getDisplayCart()?.items[0].quantity, 3)
    assert.equal(coord.getDisplayCart()?.total_amount, '1029.00')
    assert.equal(coord.isPending(), false)
  })

  it('prevents double-submission and duplicate items when + Add is double-clicked rapidly', async () => {
    const postDeferred = createDeferred<Cart>()
    const calls: string[] = []

    const adapter: CartApiAdapter = {
      addCartItem: (dishId, qty) => {
        calls.push(`POST:${dishId}:${qty}`)
        return postDeferred.promise
      },
      updateCartItem: async () => {
        throw new Error('unexpected update')
      },
      deleteCartItem: async () => {
        throw new Error('unexpected delete')
      },
      clearCart: async () => {
        throw new Error('unexpected clear')
      },
    }

    const coord = new CartMutationCoordinator(adapter, noop, makeCart([], 1))
    const snap = createSnapshotFromDish(DISH_DOSA, TEST_RESTAURANT)

    // Double-click "+ Add" (both target qty=1)
    const p1 = coord.setDishQuantity(snap, 1)
    const p2 = coord.setDishQuantity(snap, 1)

    assert.equal(coord.getDisplayCart()?.items.length, 1)
    assert.equal(coord.getDisplayCart()?.items[0].quantity, 1)
    assert.deepEqual(calls, ['POST:D0001:1'])

    postDeferred.resolve(makeCart([{ id: 'ci_1', dish: DISH_DOSA, qty: 1 }], 2))
    await Promise.all([p1, p2])

    // Strictly ONE network request, ONE cart item, qty=1!
    assert.deepEqual(calls, ['POST:D0001:1'])
    assert.equal(coord.getDisplayCart()?.items.length, 1)
    assert.equal(coord.getDisplayCart()?.items[0].quantity, 1)
  })

  it('cleanly cancels/deletes when user clicks + Add then immediately clicks − back to zero while POST is in flight', async () => {
    const postDeferred = createDeferred<Cart>()
    const deleteDeferred = createDeferred<Cart>()
    const calls: string[] = []

    const adapter: CartApiAdapter = {
      addCartItem: (dishId, qty) => {
        calls.push(`POST:${dishId}:${qty}`)
        return postDeferred.promise
      },
      updateCartItem: async () => {
        throw new Error('unexpected update')
      },
      deleteCartItem: (itemId) => {
        calls.push(`DELETE:${itemId}`)
        return deleteDeferred.promise
      },
      clearCart: async () => {
        throw new Error('unexpected clear')
      },
    }

    const coord = new CartMutationCoordinator(adapter, noop, makeCart([], 1))
    const snap = createSnapshotFromDish(DISH_DOSA, TEST_RESTAURANT)

    const pAdd = coord.setDishQuantity(snap, 1)
    assert.equal(coord.getDisplayCart()?.item_count, 1)

    const pRemove = coord.setDishQuantity(snap, 0)
    // Immediately empty in UI!
    assert.equal(coord.getDisplayCart()?.item_count, 0)
    assert.equal(coord.getDisplayCart()?.items.length, 0)

    postDeferred.resolve(makeCart([{ id: 'ci_ephemeral', dish: DISH_DOSA, qty: 1 }], 2))
    await Promise.resolve()
    await Promise.resolve()

    // Still empty in UI (no flicker!) and coordinator automatically sent DELETE using real server ID
    assert.equal(coord.getDisplayCart()?.item_count, 0)
    assert.deepEqual(calls, ['POST:D0001:1', 'DELETE:ci_ephemeral'])

    deleteDeferred.resolve(makeCart([], 3))
    await Promise.all([pAdd, pRemove])

    assert.equal(coord.getDisplayCart()?.item_count, 0)
    assert.equal(coord.getDisplayCart()?.restaurant_id, null)
    assert.equal(coord.isPending(), false)
  })

  it('handles concurrent updates on two distinct dishes and ignores out-of-order stale responses via monotonic version guard', async () => {
    const initialCart = makeCart([{ id: 'ci_dosa', dish: DISH_DOSA, qty: 1 }], 2)
    const patchDosaDeferred = createDeferred<Cart>()
    const postIdliDeferred = createDeferred<Cart>()
    const calls: string[] = []

    const adapter: CartApiAdapter = {
      addCartItem: (dishId, qty) => {
        calls.push(`POST:${dishId}:${qty}`)
        return postIdliDeferred.promise
      },
      updateCartItem: (itemId, qty) => {
        calls.push(`PATCH:${itemId}:${qty}`)
        return patchDosaDeferred.promise
      },
      deleteCartItem: async () => {
        throw new Error('unexpected delete')
      },
      clearCart: async () => {
        throw new Error('unexpected clear')
      },
    }

    const coord = new CartMutationCoordinator(adapter, noop, initialCart)

    // Fire BOTH dish mutations concurrently
    const pDosa = coord.setDishQuantity(createSnapshotFromCartItem(initialCart, initialCart.items[0]), 2)
    const pIdli = coord.setDishQuantity(createSnapshotFromDish(DISH_IDLI, TEST_RESTAURANT), 1)

    assert.deepEqual(calls, ['PATCH:ci_dosa:2', 'POST:D0002:1'])
    const midDisplay = coord.getDisplayCart()
    assert.ok(midDisplay)
    assert.equal(midDisplay.item_count, 3)
    assert.equal(midDisplay.subtotal, '806.50') // 2 * 343.00 + 1 * 120.50

    // OUT-OF-ORDER arrival: version 4 (both items) arrives FIRST, version 3 (only Dosa) arrives SECOND!
    const v4Cart = makeCart(
      [
        { id: 'ci_dosa', dish: DISH_DOSA, qty: 2 },
        { id: 'ci_idli', dish: DISH_IDLI, qty: 1 },
      ],
      4,
    )
    const v3StaleCart = makeCart([{ id: 'ci_dosa', dish: DISH_DOSA, qty: 2 }], 3)

    postIdliDeferred.resolve(v4Cart)
    await pIdli
    patchDosaDeferred.resolve(v3StaleCart)
    await pDosa

    // Monotonic version guard MUST preserve v4 (both Dosa qty=2 and Idli qty=1)
    const finalCart = coord.getDisplayCart()
    assert.ok(finalCart)
    assert.equal(finalCart.version, 4)
    assert.equal(finalCart.item_count, 3)
    assert.equal(finalCart.items.length, 2)
    assert.equal(finalCart.total_amount, '806.50')
    assert.equal(coord.isPending(), false)

    // Also test stale SSE sync arriving late (version 2 < 4)
    const staleState = applyAuthoritativeCart(createOptimisticCartState(v4Cart), initialCart)
    assert.equal(deriveDisplayCart(staleState)?.version, 4)
    assert.equal(deriveDisplayCart(staleState)?.item_count, 3)
  })

  it('supports optimistic clearCart with rollback on failure and causal ordering if a dish is added mid-clear', async () => {
    const initialCart = makeCart([{ id: 'ci_dosa', dish: DISH_DOSA, qty: 2 }], 3)
    const clearFailDeferred = createDeferred<Cart>()
    const adapterFail: CartApiAdapter = {
      addCartItem: async () => {
        throw new Error('unexpected')
      },
      updateCartItem: async () => {
        throw new Error('unexpected')
      },
      deleteCartItem: async () => {
        throw new Error('unexpected')
      },
      clearCart: () => clearFailDeferred.promise,
    }

    const coordFail = new CartMutationCoordinator(adapterFail, noop, initialCart)
    const pClearFail = coordFail.clearCart()
    assert.equal(coordFail.getDisplayCart()?.item_count, 0)

    clearFailDeferred.reject(new Error('Network offline'))
    await assert.rejects(() => pClearFail, /Network offline/)
    assert.equal(coordFail.getDisplayCart()?.item_count, 2)
    assert.equal(coordFail.getDisplayCart()?.total_amount, '686.00')

    // Causal ordering: clearCart in flight, then user immediately adds DISH_IDLI
    const clearOkDeferred = createDeferred<Cart>()
    const addAfterClearDeferred = createDeferred<Cart>()
    const orderLog: string[] = []
    const adapterOrder: CartApiAdapter = {
      clearCart: () => {
        orderLog.push('CLEAR_START')
        return clearOkDeferred.promise
      },
      addCartItem: (dishId, qty) => {
        orderLog.push(`ADD_START:${dishId}:${qty}`)
        return addAfterClearDeferred.promise
      },
      updateCartItem: async () => {
        throw new Error('unexpected')
      },
      deleteCartItem: async () => {
        throw new Error('unexpected')
      },
    }

    const coordOrder = new CartMutationCoordinator(adapterOrder, noop, initialCart)
    const pClear = coordOrder.clearCart()
    const pAdd = coordOrder.setDishQuantity(createSnapshotFromDish(DISH_IDLI, TEST_RESTAURANT), 1)

    // ADD must NOT fire until CLEAR completes!
    assert.deepEqual(orderLog, ['CLEAR_START'])
    assert.equal(coordOrder.getDisplayCart()?.item_count, 1)
    assert.equal(coordOrder.getDisplayCart()?.items[0].dish_id, 'D0002')

    clearOkDeferred.resolve(makeCart([], 4))
    await pClear
    await Promise.resolve()
    assert.deepEqual(orderLog, ['CLEAR_START', 'ADD_START:D0002:1'])

    addAfterClearDeferred.resolve(makeCart([{ id: 'ci_idli_new', dish: DISH_IDLI, qty: 1 }], 5))
    await pAdd
    assert.equal(coordOrder.getDisplayCart()?.items[0].dish_id, 'D0002')
    assert.equal(coordOrder.getDisplayCart()?.version, 5)
  })

  it('never optimistically adds incompatible allergen/diet dishes, unavailable dishes, closed-restaurant dishes, or cross-restaurant dishes', async () => {
    const emptyCart = makeCart([], 1)
    const r001Cart = makeCart([{ id: 'ci_dosa', dish: DISH_DOSA, qty: 1 }], 2)

    assert.equal(canOptimisticallyAddDish(emptyCart, DISH_DOSA, true), true)
    assert.equal(canOptimisticallyAddDish(emptyCart, DISH_PEANUT_BLOCKED, true), false)
    assert.equal(canOptimisticallyAddDish(emptyCart, { ...DISH_DOSA, is_available: false }, true), false)
    assert.equal(canOptimisticallyAddDish(emptyCart, DISH_DOSA, false), false)
    assert.equal(canOptimisticallyAddDish(r001Cart, DISH_OTHER_RESTAURANT, true), false)

    // Direct add surfaces server policy violation without ever inserting an optimistic item
    const adapter: CartApiAdapter = {
      addCartItem: async () => {
        throw new Error('[ALLERGEN_VIOLATION] Peanut Masala Poha contains peanuts')
      },
      updateCartItem: async () => {
        throw new Error('unexpected')
      },
      deleteCartItem: async () => {
        throw new Error('unexpected')
      },
      clearCart: async () => {
        throw new Error('unexpected')
      },
    }
    const coord = new CartMutationCoordinator(adapter, noop, emptyCart)
    await assert.rejects(() => coord.addDishDirect(DISH_PEANUT_BLOCKED.id, 1), /ALLERGEN_VIOLATION/)
    assert.equal(coord.getDisplayCart()?.item_count, 0)
    assert.equal(coord.isPending(), false)
  })

  it('keeps DesktopSidebar, MobileHeader, RestaurantMenuModal, and CartPanel synchronized from the same optimistic display cart', () => {
    const deferred = createDeferred<Cart>()
    const adapter: CartApiAdapter = {
      addCartItem: () => deferred.promise,
      updateCartItem: async () => deferred.promise,
      deleteCartItem: async () => deferred.promise,
      clearCart: async () => deferred.promise,
    }

    const coord = new CartMutationCoordinator(adapter, noop, makeCart([], 1))
    void coord.setDishQuantity(createSnapshotFromDish(DISH_DOSA, TEST_RESTAURANT), 1)
    void coord.setDishQuantity(createSnapshotFromDish(DISH_DOSA, TEST_RESTAURANT), 2)

    const displayCart = coord.getDisplayCart()
    const pending = coord.isPending()
    assert.ok(displayCart)
    assert.equal(pending, true)

    const sidebarHtml = renderToStaticMarkup(
      React.createElement(DesktopSidebar, {
        user: TEST_USER,
        activeTab: 'discover',
        cart: displayCart,
        ordersCount: 0,
        conversations: [],
        activeConvId: null,
        onSelectTab: noop,
        onNewChat: noop,
        onOpenConversation: noop,
        onLogout: noop,
      }),
    )
    const mobileHeaderHtml = renderToStaticMarkup(
      React.createElement(MobileHeader, {
        activeTab: 'discover',
        cart: displayCart,
        isMenuOpen: false,
        onOpenMenu: noop,
        onSelectCart: noop,
      }),
    )
    const menuHtml = renderToStaticMarkup(
      React.createElement(RestaurantMenuModal, {
        menu: { restaurant: TEST_RESTAURANT, dishes: [DISH_DOSA, DISH_IDLI, DISH_PEANUT_BLOCKED], total_dishes: 3 },
        loading: false,
        cart: displayCart,
        actionMsg: null,
        onClose: noop,
        onAddDish: noop,
        onUpdateDishQty: noop,
        onOpenCart: noop,
      }),
    )
    const cartPageHtml = renderToStaticMarkup(
      React.createElement(CartPanel, {
        variant: 'page',
        cart: displayCart,
        syncing: pending,
        activePreview: null,
        onUpdateQty: noopAsync,
        onClearCart: noopAsync,
        onPreviewOrder: noopAsync,
        onConfirmPlace: noopAsync,
        onDiscoverRestaurants: noop,
      }),
    )

    // Desktop sidebar badge = 2
    assert.match(sidebarHtml, /data-testid="sidebar-cart-badge"[^>]*>2<\/span>/)
    // Mobile header badge = 2
    assert.match(mobileHeaderHtml, /data-testid="mobile-header-cart-badge"[^>]*>2<\/span>/)
    // Menu inline stepper shows 2 AND sticky bottom bar shows 2 items & ₹686
    assert.match(menuHtml, /data-testid="dish-qty-D0001"[^>]*>2<\/span>/)
    assert.match(menuHtml, /data-testid="menu-sticky-cart-count"[^>]*>2 items<\/span>/)
    assert.match(menuHtml, /data-testid="menu-sticky-cart-total"[^>]*>₹686<\/span>/)
    // Cart page shows qty 2, ₹686, non-disabled +/- buttons, and disables Preview while syncing!
    assert.match(cartPageHtml, /data-testid="cart-item-qty-D0001"[^>]*>2<\/span>/)
    assert.match(cartPageHtml, /Total<\/span><span>₹686<\/span>/)
    assert.doesNotMatch(cartPageHtml, /data-testid="cart-item-inc-D0001"[^>]*disabled/)
    assert.match(cartPageHtml, /data-testid="preview-checkout-button"[^>]*disabled=""[^>]*>Syncing cart…<\/button>/)
  })

  it('waits for an already-in-flight POST to settle before dispatching DELETE /api/cart, and prevents older responses from overwriting the cleared UI', async () => {
    const postDeferred = createDeferred<Cart>()
    const clearDeferred = createDeferred<Cart>()
    const wireLog: string[] = []
    const observedCounts: number[] = []

    const adapter: CartApiAdapter = {
      addCartItem: (dishId, qty) => {
        wireLog.push(`POST:${dishId}:${qty}`)
        return postDeferred.promise
      },
      updateCartItem: async () => {
        throw new Error('unexpected update')
      },
      deleteCartItem: async () => {
        throw new Error('unexpected delete')
      },
      clearCart: () => {
        wireLog.push('DELETE:/api/cart')
        return clearDeferred.promise
      },
    }

    const coord = new CartMutationCoordinator(
      adapter,
      (cart) => observedCounts.push(cart?.item_count ?? 0),
      makeCart([], 1),
    )

    // 1. User clicks + Add (POST starts immediately)
    const pAdd = coord.setDishQuantity(createSnapshotFromDish(DISH_DOSA, TEST_RESTAURANT), 1)
    assert.deepEqual(wireLog, ['POST:D0001:1'])
    assert.equal(coord.getDisplayCart()?.item_count, 1)

    // 2. While POST is still in flight, user clicks Clear Cart
    const pClear = coord.clearCart()
    // Immediate optimistic empty cart rendering (< 1 frame)
    assert.equal(coord.getDisplayCart()?.item_count, 0)
    assert.equal(coord.getDisplayCart()?.items.length, 0)
    // CRITICAL: DELETE must NOT be dispatched while earlier POST is still in flight!
    assert.deepEqual(wireLog, ['POST:D0001:1'])

    // 3. Earlier POST settles on server (v2, [D0001])
    postDeferred.resolve(makeCart([{ id: 'ci_dosa', dish: DISH_DOSA, qty: 1 }], 2))
    await pAdd
    await Promise.resolve()
    await Promise.resolve()

    // Cleared UI must NOT flicker back to 1 when the older POST resolves!
    assert.equal(coord.getDisplayCart()?.item_count, 0)
    assert.ok(!observedCounts.slice(2).includes(1), `Cleared UI flickered back to 1: ${observedCounts}`)
    // Now DELETE is dispatched strictly AFTER POST settled
    assert.deepEqual(wireLog, ['POST:D0001:1', 'DELETE:/api/cart'])

    clearDeferred.resolve(makeCart([], 3))
    await pClear

    assert.equal(coord.getDisplayCart()?.item_count, 0)
    assert.equal(coord.getDisplayCart()?.version, 3)
    assert.equal(coord.isPending(), false)
  })

  it('prevents a new dish mutation during a pending clear from overtaking DELETE /api/cart (strict POST1 -> DELETE -> POST2 order)', async () => {
    const post1Deferred = createDeferred<Cart>()
    const clearDeferred = createDeferred<Cart>()
    const post2Deferred = createDeferred<Cart>()
    const wireLog: string[] = []

    const adapter: CartApiAdapter = {
      addCartItem: (dishId, qty) => {
        wireLog.push(`POST:${dishId}:${qty}`)
        return dishId === 'D0001' ? post1Deferred.promise : post2Deferred.promise
      },
      updateCartItem: async () => {
        throw new Error('unexpected update')
      },
      deleteCartItem: async () => {
        throw new Error('unexpected delete')
      },
      clearCart: () => {
        wireLog.push('DELETE:/api/cart')
        return clearDeferred.promise
      },
    }

    const coord = new CartMutationCoordinator(adapter, noop, makeCart([], 1))

    const pAdd1 = coord.setDishQuantity(createSnapshotFromDish(DISH_DOSA, TEST_RESTAURANT), 1)
    const pClear = coord.clearCart()
    // User immediately adds D0002 while clear is still waiting for POST1 + DELETE
    const pAdd2 = coord.setDishQuantity(createSnapshotFromDish(DISH_IDLI, TEST_RESTAURANT), 1)

    // Optimistic UI shows ONLY D0002 (never D0001)
    assert.equal(coord.getDisplayCart()?.item_count, 1)
    assert.equal(coord.getDisplayCart()?.items[0].dish_id, 'D0002')
    // Neither DELETE nor POST2 may fire while POST1 is still in flight
    assert.deepEqual(wireLog, ['POST:D0001:1'])

    // Settle POST1 -> DELETE fires, POST2 STILL waits behind DELETE!
    post1Deferred.resolve(makeCart([{ id: 'ci_1', dish: DISH_DOSA, qty: 1 }], 2))
    await pAdd1
    await Promise.resolve()
    await Promise.resolve()
    assert.deepEqual(wireLog, ['POST:D0001:1', 'DELETE:/api/cart'])
    assert.equal(coord.getDisplayCart()?.items[0].dish_id, 'D0002')

    // Settle DELETE -> NOW POST2 fires!
    clearDeferred.resolve(makeCart([], 3))
    await pClear
    await Promise.resolve()
    await Promise.resolve()
    assert.deepEqual(wireLog, ['POST:D0001:1', 'DELETE:/api/cart', 'POST:D0002:1'])

    post2Deferred.resolve(makeCart([{ id: 'ci_2', dish: DISH_IDLI, qty: 1 }], 4))
    await pAdd2

    assert.equal(coord.getDisplayCart()?.version, 4)
    assert.equal(coord.getDisplayCart()?.item_count, 1)
    assert.equal(coord.getDisplayCart()?.items[0].dish_id, 'D0002')
    assert.equal(coord.isPending(), false)
  })

  it('reconciles to the true authoritative server cart if DELETE fails after an earlier in-flight POST succeeded', async () => {
    const postDeferred = createDeferred<Cart>()
    const clearDeferred = createDeferred<Cart>()

    const adapter: CartApiAdapter = {
      addCartItem: () => postDeferred.promise,
      updateCartItem: async () => {
        throw new Error('unexpected update')
      },
      deleteCartItem: async () => {
        throw new Error('unexpected delete')
      },
      clearCart: () => clearDeferred.promise,
    }

    const coord = new CartMutationCoordinator(adapter, noop, makeCart([], 1))

    // Start POST D0001, then click Clear Cart while POST is in flight
    const pAdd = coord.setDishQuantity(createSnapshotFromDish(DISH_DOSA, TEST_RESTAURANT), 1)
    const pClear = coord.clearCart()
    assert.equal(coord.getDisplayCart()?.item_count, 0)

    // Earlier POST succeeds on server (authoritative server cart is now v2 [D0001])
    postDeferred.resolve(makeCart([{ id: 'ci_dosa_live', dish: DISH_DOSA, qty: 1 }], 2))
    await pAdd
    await Promise.resolve()
    await Promise.resolve()
    // Still optimistically empty while DELETE is in flight
    assert.equal(coord.getDisplayCart()?.item_count, 0)

    // DELETE fails with HTTP 500 -> UI MUST reconcile to v2 [D0001], NOT pre-POST empty cart!
    clearDeferred.reject(new Error('[INTERNAL_ERROR] Server failed to clear cart'))
    await assert.rejects(() => pClear, /Server failed to clear cart/)

    const reconciled = coord.getDisplayCart()
    assert.ok(reconciled)
    assert.equal(reconciled.version, 2)
    assert.equal(reconciled.item_count, 1)
    assert.equal(reconciled.items[0].id, 'ci_dosa_live')
    assert.equal(reconciled.items[0].dish_id, 'D0001')
    assert.equal(coord.isPending(), false)
  })

  it('handles multiple rapid clearCart requests safely without duplicate DELETEs, deadlocks, or unsettled promises', async () => {
    const clear1Deferred = createDeferred<Cart>()
    const clear2Deferred = createDeferred<Cart>()
    const wireLog: string[] = []
    let clearCallCount = 0

    const adapter: CartApiAdapter = {
      addCartItem: async (dishId, qty) => {
        wireLog.push(`POST:${dishId}:${qty}`)
        return makeCart([{ id: 'ci_x', dish: DISH_IDLI, qty }], 99)
      },
      updateCartItem: async () => {
        throw new Error('unexpected update')
      },
      deleteCartItem: async () => {
        throw new Error('unexpected delete')
      },
      clearCart: () => {
        clearCallCount += 1
        wireLog.push(`DELETE#${clearCallCount}`)
        return clearCallCount === 1 ? clear1Deferred.promise : clear2Deferred.promise
      },
    }

    const coord = new CartMutationCoordinator(
      adapter,
      noop,
      makeCart([{ id: 'ci_dosa', dish: DISH_DOSA, qty: 2 }], 2),
    )

    // Rapid double-click on Clear Cart -> coalesced into ONE DELETE
    const pClearA = coord.clearCart()
    const pClearB = coord.clearCart()
    assert.equal(pClearA, pClearB)
    assert.deepEqual(wireLog, ['DELETE#1'])

    // User adds D0002 during clear#1, then clicks Clear Cart again before clear#1 finishes
    const pAddMid = coord.setDishQuantity(createSnapshotFromDish(DISH_IDLI, TEST_RESTAURANT), 1)
    const pClearC = coord.clearCart()
    assert.equal(coord.getDisplayCart()?.item_count, 0)

    clear1Deferred.resolve(makeCart([], 3))
    await Promise.all([pClearA, pClearB, pAddMid])
    await Promise.resolve()
    await Promise.resolve()

    // Intervening D0002 was cancelled cleanly before dispatching POST!
    assert.deepEqual(wireLog, ['DELETE#1', 'DELETE#2'])
    clear2Deferred.resolve(makeCart([], 4))
    await pClearC

    assert.equal(coord.getDisplayCart()?.item_count, 0)
    assert.equal(coord.getDisplayCart()?.version, 4)
    assert.equal(coord.isPending(), false)
  })
})
