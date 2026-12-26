import type { Cart, CartItem, Dish, EtaInfo } from './types'

export const MAX_DISH_QUANTITY = 50
export const OPTIMISTIC_ITEM_PREFIX = 'optimistic:'

export interface OptimisticDishSnapshot {
  dish_id: string
  dish_name: string
  restaurant_id: string
  restaurant_name: string
  restaurant_is_open: boolean
  veg_type: string
  jain_friendly: boolean | null
  jain_known?: boolean
  spice_level: number
  allergens: string[] | null
  unit_price: string
  prep_minutes: number
  eta: EtaInfo | null
}

export interface PendingDishMutation {
  dishId: string
  targetQty: number
  seq: number
  snapshot: OptimisticDishSnapshot
}

export interface OptimisticCartState {
  confirmedCart: Cart | null
  pendingByDish: Record<string, PendingDishMutation>
  pendingClearSeq: number | null
  nextSeq: number
}

export function createOptimisticCartState(initialCart: Cart | null = null): OptimisticCartState {
  return {
    confirmedCart: initialCart,
    pendingByDish: {},
    pendingClearSeq: null,
    nextSeq: 1,
  }
}

export function normalizeDishId(dishId: string): string {
  return (dishId || '').trim().toUpperCase()
}

export function toPaise(amount: string | number | null | undefined): number {
  const num = typeof amount === 'number' ? amount : Number(amount ?? 0)
  if (!Number.isFinite(num)) return 0
  return Math.round(num * 100)
}

export function fromPaise(paise: number): string {
  return (Math.max(0, paise) / 100).toFixed(2)
}

export function createSnapshotFromDish(
  dish: Dish,
  restaurant: { id: string; name: string; is_open: boolean; eta: EtaInfo },
): OptimisticDishSnapshot {
  return {
    dish_id: normalizeDishId(dish.id),
    dish_name: dish.name,
    restaurant_id: restaurant.id,
    restaurant_name: restaurant.name,
    restaurant_is_open: restaurant.is_open,
    veg_type: dish.veg_type,
    jain_friendly: dish.jain_friendly,
    jain_known: dish.jain_known,
    spice_level: dish.spice_level,
    allergens: dish.allergens,
    unit_price: dish.price,
    prep_minutes: dish.prep_minutes,
    eta: restaurant.eta,
  }
}

export function createSnapshotFromCartItem(cart: Cart, item: CartItem): OptimisticDishSnapshot {
  return {
    dish_id: normalizeDishId(item.dish_id),
    dish_name: item.dish_name,
    restaurant_id: cart.restaurant_id || '',
    restaurant_name: cart.restaurant_name || '',
    restaurant_is_open: cart.restaurant_is_open ?? true,
    veg_type: item.veg_type,
    jain_friendly: item.jain_friendly,
    jain_known: item.jain_known,
    spice_level: item.spice_level,
    allergens: item.allergens,
    unit_price: item.unit_price,
    prep_minutes: item.prep_minutes,
    eta: cart.eta,
  }
}

/**
 * Only allow optimistic UI addition when client-visible metadata confirms the dish is
 * available, compatible with the user's diet/allergen profile, from an open restaurant,
 * and does not conflict with another restaurant already in the cart.
 * Server-side policy enforcement ALWAYS runs regardless; this prevents flashing a false
 * stepper for dishes already known to violate guardrails.
 */
export function canOptimisticallyAddDish(
  currentCart: Cart | null,
  dish: Pick<Dish, 'restaurant_id' | 'is_available' | 'compatible_with_profile'>,
  restaurantIsOpen: boolean,
): boolean {
  if (!restaurantIsOpen) return false
  if (!dish.is_available) return false
  if (dish.compatible_with_profile === false) return false
  if (
    currentCart &&
    currentCart.items.length > 0 &&
    currentCart.restaurant_id &&
    currentCart.restaurant_id.trim().toUpperCase() !== dish.restaurant_id.trim().toUpperCase()
  ) {
    return false
  }
  return true
}

export function hasPendingCartMutations(state: OptimisticCartState): boolean {
  return state.pendingClearSeq !== null || Object.keys(state.pendingByDish).length > 0
}

/**
 * Apply an immediate local optimistic quantity intent for a dish (0 = remove).
 */
export function enqueueOptimisticDishTarget(
  state: OptimisticCartState,
  snapshot: OptimisticDishSnapshot,
  targetQty: number,
): { state: OptimisticCartState; seq: number; clampedQty: number } {
  const dishId = normalizeDishId(snapshot.dish_id)
  const clampedQty = Math.max(0, Math.min(MAX_DISH_QUANTITY, Math.trunc(targetQty)))
  const seq = state.nextSeq
  return {
    seq,
    clampedQty,
    state: {
      ...state,
      nextSeq: seq + 1,
      pendingByDish: {
        ...state.pendingByDish,
        [dishId]: {
          dishId,
          targetQty: clampedQty,
          seq,
          snapshot: { ...snapshot, dish_id: dishId },
        },
      },
    },
  }
}

/**
 * Apply an immediate optimistic Clear Cart intent.
 */
export function enqueueOptimisticClear(
  state: OptimisticCartState,
): { state: OptimisticCartState; seq: number } {
  const seq = state.nextSeq
  return {
    seq,
    state: {
      ...state,
      pendingByDish: {},
      pendingClearSeq: seq,
      nextSeq: seq + 1,
    },
  }
}

/**
 * Monotonically apply an authoritative Cart response from the server (REST or SSE).
 * Rejects stale out-of-order responses whose `version` is lower than `confirmedCart.version`
 * unless `force` is true (e.g. session bootstrap or forced full refresh).
 */
export function applyAuthoritativeCart(
  state: OptimisticCartState,
  serverCart: Cart,
  opts: { settledDishId?: string; settledSeq?: number; settledClearSeq?: number; force?: boolean } = {},
): OptimisticCartState {
  const prevVersion = state.confirmedCart?.version ?? -1
  const acceptServerCart =
    opts.force === true ||
    state.confirmedCart === null ||
    state.confirmedCart.cart_id !== serverCart.cart_id ||
    serverCart.version >= prevVersion

  const nextConfirmed = acceptServerCart ? serverCart : state.confirmedCart

  let nextPendingByDish = state.pendingByDish
  if (opts.settledDishId) {
    const key = normalizeDishId(opts.settledDishId)
    const pending = state.pendingByDish[key]
    if (pending && (opts.settledSeq === undefined || pending.seq <= opts.settledSeq)) {
      const copy = { ...state.pendingByDish }
      delete copy[key]
      nextPendingByDish = copy
    }
  } else if (opts.force) {
    nextPendingByDish = {}
  }

  let nextPendingClear = state.pendingClearSeq
  if (opts.settledClearSeq !== undefined && state.pendingClearSeq !== null && state.pendingClearSeq <= opts.settledClearSeq) {
    nextPendingClear = null
  } else if (opts.force) {
    nextPendingClear = null
  }

  return {
    ...state,
    confirmedCart: nextConfirmed,
    pendingByDish: nextPendingByDish,
    pendingClearSeq: nextPendingClear,
  }
}

/**
 * Roll back a failed optimistic dish mutation cleanly to the last confirmed server state.
 * Only clears the pending intent if no newer user click superseded `failedSeq` (or if `forceRollback` is true).
 */
export function rollbackOptimisticDish(
  state: OptimisticCartState,
  dishId: string,
  failedSeq: number,
  forceRollback = false,
): OptimisticCartState {
  const key = normalizeDishId(dishId)
  const pending = state.pendingByDish[key]
  if (!pending) return state
  if (!forceRollback && pending.seq > failedSeq) {
    return state
  }
  const copy = { ...state.pendingByDish }
  delete copy[key]
  return {
    ...state,
    pendingByDish: copy,
  }
}

/**
 * Roll back a failed Clear Cart mutation cleanly to the last confirmed server state.
 */
export function rollbackOptimisticClear(state: OptimisticCartState, failedSeq: number): OptimisticCartState {
  if (state.pendingClearSeq === null || state.pendingClearSeq > failedSeq) {
    return state
  }
  return {
    ...state,
    pendingClearSeq: null,
  }
}

/**
 * Project the single visible Cart consumed across the entire app (sidebar, mobile nav,
 * Discover menu steppers & sticky bar, Chat header, CartPanel, and dedicated Cart page).
 * Uses exact integer-paise arithmetic to avoid floating-point drift.
 */
export function deriveDisplayCart(state: OptimisticCartState): Cart | null {
  const base = state.confirmedCart
  const clearSeq = state.pendingClearSeq
  const pendingEntries = Object.values(state.pendingByDish).filter(
    (entry) => clearSeq === null || entry.seq > clearSeq,
  )

  if (clearSeq !== null && pendingEntries.length === 0) {
    return {
      cart_id: base?.cart_id ?? 'optimistic_cart',
      restaurant_id: null,
      restaurant_name: null,
      restaurant_is_open: null,
      version: base?.version ?? 0,
      items: [],
      item_count: 0,
      subtotal: '0.00',
      delivery_fee: '0.00',
      total_amount: '0.00',
      eta: null,
      warnings: [],
    }
  }

  if (pendingEntries.length === 0) {
    return base
  }

  // If a Clear Cart is still in flight, start from an empty cart and apply only newer adds.
  const effectiveBase = clearSeq !== null ? null : base
  const items: CartItem[] = (effectiveBase?.items ?? []).map((item) => ({ ...item }))
  let restaurantId = effectiveBase?.restaurant_id ?? null
  let restaurantName = effectiveBase?.restaurant_name ?? null
  let restaurantIsOpen = effectiveBase?.restaurant_is_open ?? null
  let eta = effectiveBase?.eta ?? null

  // Apply pending mutations in sequence order for deterministic item insertion ordering
  const orderedPending = [...pendingEntries].sort((a, b) => a.seq - b.seq)
  for (const mut of orderedPending) {
    const idx = items.findIndex((i) => normalizeDishId(i.dish_id) === mut.dishId)
    if (mut.targetQty <= 0) {
      if (idx >= 0) {
        items.splice(idx, 1)
      }
      continue
    }

    const unitPaise = toPaise(mut.snapshot.unit_price)
    const lineTotal = fromPaise(unitPaise * mut.targetQty)
    if (idx >= 0) {
      items[idx] = {
        ...items[idx],
        quantity: mut.targetQty,
        line_total: lineTotal,
      }
    } else {
      items.push({
        id: `${OPTIMISTIC_ITEM_PREFIX}${mut.dishId}`,
        dish_id: mut.dishId,
        dish_name: mut.snapshot.dish_name,
        veg_type: mut.snapshot.veg_type,
        jain_friendly: mut.snapshot.jain_friendly,
        jain_known: mut.snapshot.jain_known,
        spice_level: mut.snapshot.spice_level,
        allergens: mut.snapshot.allergens,
        unit_price: fromPaise(unitPaise),
        quantity: mut.targetQty,
        line_total: lineTotal,
        prep_minutes: mut.snapshot.prep_minutes,
      })
      if (!restaurantId && mut.snapshot.restaurant_id) {
        restaurantId = mut.snapshot.restaurant_id
        restaurantName = mut.snapshot.restaurant_name
        restaurantIsOpen = mut.snapshot.restaurant_is_open
      }
      if (!eta && mut.snapshot.eta) {
        eta = mut.snapshot.eta
      }
    }
  }

  if (items.length === 0) {
    return {
      cart_id: base?.cart_id ?? 'optimistic_cart',
      restaurant_id: null,
      restaurant_name: null,
      restaurant_is_open: null,
      version: base?.version ?? 0,
      items: [],
      item_count: 0,
      subtotal: '0.00',
      delivery_fee: '0.00',
      total_amount: '0.00',
      eta: null,
      warnings: [],
    }
  }

  const itemCount = items.reduce((sum, i) => sum + i.quantity, 0)
  const subtotalPaise = items.reduce((sum, i) => sum + toPaise(i.line_total), 0)
  const deliveryFeePaise = effectiveBase && effectiveBase.items.length > 0 ? toPaise(effectiveBase.delivery_fee) : 0
  const totalPaise = subtotalPaise + deliveryFeePaise

  return {
    cart_id: base?.cart_id ?? 'optimistic_cart',
    restaurant_id: restaurantId,
    restaurant_name: restaurantName,
    restaurant_is_open: restaurantIsOpen,
    version: base?.version ?? 0,
    items,
    item_count: itemCount,
    subtotal: fromPaise(subtotalPaise),
    delivery_fee: fromPaise(deliveryFeePaise),
    total_amount: fromPaise(totalPaise),
    eta,
    warnings: effectiveBase?.warnings ?? [],
  }
}

export interface CartApiAdapter {
  addCartItem: (dishId: string, quantity: number) => Promise<Cart>
  updateCartItem: (itemId: string, quantity: number) => Promise<Cart>
  deleteCartItem: (itemId: string) => Promise<Cart>
  clearCart: () => Promise<Cart>
}

interface DishQueueEntry {
  running: boolean
  desiredQty: number
  latestSeq: number
  resolvers: Array<{ resolve: () => void; reject: (err: unknown) => void }>
}

/**
 * Per-dish serialized, coalescing mutation coordinator.
 *
 * Guarantees:
 * - Immediate optimistic state emission before any network await (< 1 frame).
 * - Rapid clicks on the same dish coalesce into at most ONE in-flight request + ONE
 *   follow-up sync for the latest desired quantity (zero duplicate items, zero dropped clicks).
 * - Concurrent mutations on different dishes run independently without blocking each other.
 * - Stale out-of-order responses never downgrade `confirmedCart` (monotonic version guard).
 * - Server rejection rolls back the failed dish immediately and rejects callers with the real error.
 */
export class CartMutationCoordinator {
  private state: OptimisticCartState
  private readonly queues = new Map<string, DishQueueEntry>()
  private readonly inFlightDishRequests = new Set<Promise<void>>()
  private readonly api: CartApiAdapter
  private readonly onStateChange: (displayCart: Cart | null, pending: boolean) => void
  private clearGeneration = 0
  private resetGeneration = 0
  private activeClearCount = 0
  private clearTail: Promise<void> | null = null
  private currentClearPromise: Promise<void> | null = null
  private hadDishMutationSinceClear = false

  constructor(
    api: CartApiAdapter,
    onStateChange: (displayCart: Cart | null, pending: boolean) => void,
    initialCart: Cart | null = null,
  ) {
    this.api = api
    this.onStateChange = onStateChange
    this.state = createOptimisticCartState(initialCart)
  }

  getState(): OptimisticCartState {
    return this.state
  }

  getDisplayCart(): Cart | null {
    return deriveDisplayCart(this.state)
  }

  isPending(): boolean {
    return hasPendingCartMutations(this.state)
  }

  private emit(): void {
    this.onStateChange(deriveDisplayCart(this.state), hasPendingCartMutations(this.state))
  }

  private trackDishRequest<T>(promise: Promise<T>): Promise<T> {
    const settled = promise.then(
      () => undefined,
      () => undefined,
    )
    this.inFlightDishRequests.add(settled)
    void settled.finally(() => {
      this.inFlightDishRequests.delete(settled)
    })
    return promise
  }

  /**
   * Synchronize an authoritative Cart from external sources (initial load, SSE cart_update, order placed).
   */
  syncFromServer(serverCart: Cart, opts: { force?: boolean } = {}): void {
    this.state = applyAuthoritativeCart(this.state, serverCart, { force: opts.force })
    this.emit()
  }

  /**
   * Reset all cart state (e.g. on logout).
   */
  reset(): void {
    this.clearGeneration += 1
    this.resetGeneration += 1
    this.activeClearCount = 0
    this.clearTail = null
    this.currentClearPromise = null
    this.hadDishMutationSinceClear = false
    for (const q of this.queues.values()) {
      q.running = false
      const waiters = q.resolvers.splice(0, q.resolvers.length)
      for (const w of waiters) w.resolve()
    }
    this.queues.clear()
    this.state = createOptimisticCartState(null)
    this.emit()
  }

  /**
   * Optimistically set a dish's exact target quantity (0 removes it) and synchronize with server.
   */
  setDishQuantity(snapshot: OptimisticDishSnapshot, targetQty: number): Promise<void> {
    const dishId = normalizeDishId(snapshot.dish_id)
    const { state: nextState, seq, clampedQty } = enqueueOptimisticDishTarget(
      this.state,
      snapshot,
      targetQty,
    )
    this.state = nextState
    this.hadDishMutationSinceClear = true
    this.emit()

    const myGeneration = this.clearGeneration
    return new Promise<void>((resolve, reject) => {
      let q = this.queues.get(dishId)
      if (!q) {
        q = { running: false, desiredQty: clampedQty, latestSeq: seq, resolvers: [] }
        this.queues.set(dishId, q)
      } else {
        q.desiredQty = clampedQty
        q.latestSeq = seq
      }
      q.resolvers.push({ resolve, reject })
      if (!q.running) {
        void this.drainDishQueue(dishId, myGeneration)
      }
    })
  }

  /**
   * Execute an add directly without optimistic mutation (used when dish is already known to be
   * incompatible, from a closed restaurant, or from a conflicting restaurant so server policy
   * rejection surfaces cleanly without falsely showing a stepper).
   */
  async addDishDirect(dishId: string, quantity = 1): Promise<Cart> {
    this.hadDishMutationSinceClear = true
    while (this.activeClearCount > 0 && this.clearTail) {
      await this.clearTail
    }
    const updated = await this.trackDishRequest(this.api.addCartItem(normalizeDishId(dishId), quantity))
    this.state = applyAuthoritativeCart(this.state, updated)
    this.emit()
    return updated
  }

  /**
   * Optimistically clear the entire cart, wait for all earlier in-flight dish mutations to
   * settle BEFORE dispatching `DELETE /api/cart`, prevent newer mutations from overtaking
   * the clear, and roll back cleanly to the authoritative server cart on failure.
   */
  clearCart(): Promise<void> {
    // Coalesce rapid repeated clear clicks when no dish mutation occurred in between
    if (this.activeClearCount > 0 && this.currentClearPromise && !this.hadDishMutationSinceClear) {
      return this.currentClearPromise
    }

    this.clearGeneration += 1
    const myGeneration = this.clearGeneration
    const myResetGeneration = this.resetGeneration
    this.hadDishMutationSinceClear = false

    // Cancel any queued follow-up dish mutations from earlier generations and resolve their callers
    for (const [key, q] of this.queues.entries()) {
      q.desiredQty = 0
      q.running = false
      const waiters = q.resolvers.splice(0, q.resolvers.length)
      for (const w of waiters) w.resolve()
      this.queues.delete(key)
    }

    // Snapshot every already-dispatched dish HTTP request so DELETE strictly runs AFTER they settle
    const priorInFlight = Array.from(this.inFlightDishRequests)
    const prevClear = this.clearTail

    // Emit immediate optimistic empty cart (< 1 frame)
    const { state: nextState, seq } = enqueueOptimisticClear(this.state)
    this.state = nextState
    this.emit()

    this.activeClearCount += 1
    const clearPromise = (async () => {
      try {
        if (prevClear) {
          await prevClear
        }
        if (priorInFlight.length > 0) {
          await Promise.all(priorInFlight)
        }
        // If reset() or a newer clear superseded this one before DELETE fired, exit cleanly
        if (this.clearGeneration !== myGeneration) {
          return
        }
        const cleared = await this.api.clearCart()
        if (this.clearGeneration !== myGeneration) {
          this.state = applyAuthoritativeCart(this.state, cleared)
          this.emit()
          return
        }
        this.state = applyAuthoritativeCart(this.state, cleared, { settledClearSeq: seq })
        this.emit()
      } catch (err) {
        if (this.clearGeneration === myGeneration) {
          this.state = rollbackOptimisticClear(this.state, seq)
          this.emit()
        }
        throw err
      } finally {
        if (this.resetGeneration === myResetGeneration && this.activeClearCount > 0) {
          this.activeClearCount -= 1
        }
        if (this.resetGeneration === myResetGeneration && this.clearGeneration === myGeneration) {
          this.currentClearPromise = null
          this.clearTail = null
        }
      }
    })()

    this.currentClearPromise = clearPromise
    this.clearTail = clearPromise.then(
      () => undefined,
      () => undefined,
    )
    return clearPromise
  }

  private findConfirmedItem(dishId: string): CartItem | null {
    const items = this.state.confirmedCart?.items ?? []
    return items.find((i) => normalizeDishId(i.dish_id) === dishId) ?? null
  }

  private async drainDishQueue(dishId: string, generation: number): Promise<void> {
    const q = this.queues.get(dishId)
    if (!q || q.running) return
    q.running = true

    try {
      while (true) {
        // Never allow a new dish mutation to overtake any pending clearCart()
        while (this.activeClearCount > 0 && this.clearTail) {
          await this.clearTail
          if (this.clearGeneration !== generation) {
            return
          }
        }
        if (this.clearGeneration !== generation) {
          return
        }

        const sentQty = q.desiredQty
        const sentSeq = q.latestSeq
        const confirmedItem = this.findConfirmedItem(dishId)
        const confirmedQty = confirmedItem?.quantity ?? 0

        if (sentQty === confirmedQty) {
          this.state = applyAuthoritativeCart(
            this.state,
            this.state.confirmedCart ?? (deriveDisplayCart(this.state) as Cart),
            { settledDishId: dishId, settledSeq: sentSeq },
          )
          this.emit()
          if (q.latestSeq === sentSeq) {
            break
          }
          continue
        }

        try {
          let serverCart: Cart
          if (sentQty <= 0) {
            if (confirmedItem) {
              serverCart = await this.trackDishRequest(this.api.deleteCartItem(confirmedItem.id))
            } else {
              // Item never existed on server; nothing to delete
              this.state = rollbackOptimisticDish(this.state, dishId, sentSeq)
              this.emit()
              if (q.latestSeq === sentSeq) break
              continue
            }
          } else if (confirmedItem) {
            serverCart = await this.trackDishRequest(this.api.updateCartItem(confirmedItem.id, sentQty))
          } else {
            // Dish not yet in confirmed cart: send exact target quantity in ONE POST (coalesced!)
            serverCart = await this.trackDishRequest(this.api.addCartItem(dishId, sentQty))
          }

          if (this.clearGeneration !== generation) {
            // Record authoritative server result in `confirmedCart` without touching optimistic clear display,
            // so if the pending DELETE later fails, rollback restores the true server state!
            this.state = applyAuthoritativeCart(this.state, serverCart)
            this.emit()
            return
          }

          this.state = applyAuthoritativeCart(this.state, serverCart, {
            settledDishId: dishId,
            settledSeq: sentSeq,
          })
          this.emit()

          // If user clicked again while this request was in flight, loop and sync latest desiredQty
          if (q.latestSeq === sentSeq) {
            break
          }
        } catch (err) {
          if (this.clearGeneration !== generation) {
            return
          }
          // Server rejected or network failed: roll back immediately and surface real error
          this.state = rollbackOptimisticDish(this.state, dishId, sentSeq, true)
          this.emit()
          const waiters = q.resolvers.splice(0, q.resolvers.length)
          for (const w of waiters) w.reject(err)
          return
        }
      }

      const waiters = q.resolvers.splice(0, q.resolvers.length)
      for (const w of waiters) w.resolve()
    } finally {
      q.running = false
      if (this.queues.get(dishId) === q && q.resolvers.length === 0 && !this.state.pendingByDish[dishId]) {
        this.queues.delete(dishId)
      }
    }
  }
}
