import React, { useEffect, useState } from 'react'
import { ChevronRight, Clock, Minus, Plus, Search, ShieldAlert, ShoppingBag, Star, X } from 'lucide-react'
import { api, ApiError } from '../api'
import { canOptimisticallyAddDish } from '../cartOptimistic'
import { findCartItemForDish, getMenuStickyCartSummary } from '../cartUi'
import type { Cart, Dish, MenuResponse, RestaurantSummary, UserProfile } from '../types'
import { formatRupees, JainBadge, SpiceIndicator, VegIndicator } from './DietBadge'

const CITIES = ['', 'Bengaluru', 'Mumbai', 'Delhi', 'Hyderabad', 'Chennai', 'Pune']
const CUISINES = ['', 'South Indian', 'North Indian', 'Biryani', 'Chinese', 'Street Food', 'Desserts', 'Healthy', 'Seafood']

interface Props {
  token: string
  user: UserProfile
  cart: Cart | null
  onAddDish: (dish: Dish, restaurant: MenuResponse['restaurant']) => Promise<void>
  onUpdateCartQty: (
    itemId: string,
    qty: number,
    dish?: Dish,
    restaurant?: MenuResponse['restaurant'],
  ) => Promise<void>
  onOpenCart: () => void
}

export interface RestaurantMenuModalProps {
  menu: MenuResponse | null
  loading: boolean
  cart: Cart | null
  actionMsg: { type: 'ok' | 'err'; text: string } | null
  busyDishIds?: ReadonlySet<string>
  onClose: () => void
  onAddDish: (dish: Dish) => void | Promise<void>
  onUpdateDishQty: (dish: Dish, itemId: string, nextQty: number) => void | Promise<void>
  onOpenCart: () => void
}

export function RestaurantMenuModal({
  menu,
  loading,
  cart,
  actionMsg,
  busyDishIds,
  onClose,
  onAddDish,
  onUpdateDishQty,
  onOpenCart,
}: RestaurantMenuModalProps) {
  const stickyCart = getMenuStickyCartSummary(cart)

  return (
    <div
      data-testid="restaurant-menu-modal"
      className="fixed inset-0 z-40 flex items-end justify-center bg-black/40 p-2 sm:items-center sm:p-4 xl:absolute"
      onClick={onClose}
    >
      <div
        className="flex max-h-[90vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl bg-white shadow-xl sm:max-h-[85vh]"
        onClick={(e) => e.stopPropagation()}
      >
        {loading || !menu ? (
          <div className="p-10 text-center text-sm text-stone-500">Loading menu…</div>
        ) : (
          <>
            <div className="flex shrink-0 items-start justify-between border-b border-stone-200 px-5 py-4">
              <div>
                <div className="flex flex-wrap items-center gap-2">
                  <h2 className="text-base font-extrabold text-stone-900">{menu.restaurant.name}</h2>
                  <span className="font-mono text-xs text-stone-400">{menu.restaurant.id}</span>
                  {!menu.restaurant.is_open && (
                    <span className="rounded-full bg-rose-100 px-2 py-0.5 text-xs font-bold text-rose-700">
                      Closed — Ordering disabled
                    </span>
                  )}
                </div>
                <p className="mt-0.5 text-xs text-stone-500">
                  {menu.restaurant.cuisine} • {menu.restaurant.city} • Est.{' '}
                  {menu.restaurant.eta.total_minutes} min (simulated)
                </p>
              </div>
              <button
                type="button"
                aria-label="Close menu"
                onClick={onClose}
                className="rounded-lg p-1 text-stone-400 hover:bg-stone-100 hover:text-stone-700"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            {actionMsg && (
              <div
                data-testid="menu-action-message"
                className={`mx-5 mt-3 shrink-0 rounded-xl px-3.5 py-2 text-xs font-medium ${
                  actionMsg.type === 'ok'
                    ? 'border border-emerald-200 bg-emerald-50 text-emerald-800'
                    : 'border border-rose-200 bg-rose-50 text-rose-800'
                }`}
              >
                {actionMsg.text}
              </div>
            )}

            <div className="flex-1 divide-y divide-stone-100 overflow-y-auto px-5 py-2">
              {menu.dishes.map((dish) => {
                const cartItem = findCartItemForDish(cart, dish.id)
                const isBusy = Boolean(busyDishIds?.has(dish.id))

                return (
                  <div key={dish.id} className="flex items-center justify-between gap-4 py-3">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <VegIndicator vegType={dish.veg_type} />
                        <span className="text-sm font-bold text-stone-900">{dish.name}</span>
                        <span className="font-mono text-[10px] text-stone-400">{dish.id}</span>
                        {dish.jain_friendly && <JainBadge />}
                        <SpiceIndicator level={dish.spice_level} />
                      </div>
                      <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-stone-500">
                        <span className="font-semibold text-stone-800">{formatRupees(dish.price)}</span>
                        <span>• {dish.prep_minutes}m prep</span>
                        <span>• ★ {dish.rating}</span>
                        {dish.allergens && dish.allergens.length > 0 && (
                          <span className="rounded bg-stone-100 px-1.5 py-0.5 text-[11px] text-stone-600">
                            Allergens: {dish.allergens.join(', ')}
                          </span>
                        )}
                      </div>
                      {dish.compatible_with_profile === false && dish.incompatibility_reason && (
                        <div className="mt-1 flex items-center gap-1 text-[11px] font-medium text-rose-600">
                          <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
                          {dish.incompatibility_reason}
                        </div>
                      )}
                    </div>

                    {cartItem ? (
                      <div
                        data-testid={`dish-stepper-${dish.id}`}
                        className="inline-flex shrink-0 items-center overflow-hidden rounded-xl bg-saffron-600 text-xs font-bold text-white shadow-sm"
                      >
                        <button
                          type="button"
                          data-testid={`dish-dec-${dish.id}`}
                          disabled={isBusy}
                          onClick={() => onUpdateDishQty(dish, cartItem.id, cartItem.quantity - 1)}
                          aria-label={`Decrease quantity of ${dish.name}`}
                          className="inline-flex items-center justify-center px-2 py-1.5 transition hover:bg-saffron-700 disabled:opacity-60"
                        >
                          <Minus className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                        <span
                          data-testid={`dish-qty-${dish.id}`}
                          aria-live="polite"
                          className="min-w-[1.5rem] px-1 text-center tabular-nums"
                        >
                          {cartItem.quantity}
                        </span>
                        <button
                          type="button"
                          data-testid={`dish-inc-${dish.id}`}
                          disabled={isBusy}
                          onClick={() => onUpdateDishQty(dish, cartItem.id, cartItem.quantity + 1)}
                          aria-label={`Increase quantity of ${dish.name}`}
                          className="inline-flex items-center justify-center px-2 py-1.5 transition hover:bg-saffron-700 disabled:opacity-60"
                        >
                          <Plus className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        data-testid={`dish-add-${dish.id}`}
                        disabled={isBusy}
                        onClick={() => onAddDish(dish)}
                        className={`inline-flex shrink-0 items-center gap-1 rounded-xl px-3 py-1.5 text-xs font-bold transition disabled:opacity-60 ${
                          dish.compatible_with_profile
                            ? 'bg-saffron-600 text-white hover:bg-saffron-700'
                            : 'border border-stone-200 bg-stone-50 text-stone-500 hover:bg-rose-50 hover:text-rose-700'
                        }`}
                      >
                        <Plus className="h-3.5 w-3.5" /> Add
                      </button>
                    )}
                  </div>
                )
              })}
            </div>

            {stickyCart.visible && (
              <div
                data-testid="menu-sticky-cart-bar"
                className="sticky bottom-0 z-10 shrink-0 border-t border-stone-200 bg-white/95 px-4 py-3 backdrop-blur sm:px-5"
              >
                <button
                  type="button"
                  data-testid="menu-sticky-cart-button"
                  aria-label={stickyCart.ariaLabel}
                  onClick={onOpenCart}
                  className="flex w-full items-center justify-between gap-3 rounded-xl bg-saffron-600 px-4 py-2.5 text-left text-xs font-bold text-white shadow-sm transition hover:bg-saffron-700"
                >
                  <span className="flex min-w-0 items-center gap-2">
                    <ShoppingBag className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span data-testid="menu-sticky-cart-count">{stickyCart.itemLabel}</span>
                    {stickyCart.restaurantName && (
                      <span className="hidden truncate font-medium text-saffron-100 sm:inline">
                        • {stickyCart.restaurantName}
                      </span>
                    )}
                  </span>
                  <span className="flex shrink-0 items-center gap-2">
                    <span data-testid="menu-sticky-cart-total" className="text-sm font-extrabold tabular-nums">
                      {formatRupees(stickyCart.totalAmount)}
                    </span>
                    <span className="inline-flex items-center gap-0.5 rounded-lg bg-white/15 px-2 py-0.5 text-[11px] font-bold">
                      View Cart
                      <ChevronRight className="h-3.5 w-3.5" aria-hidden="true" />
                    </span>
                  </span>
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  )
}

export function DiscoverView({ token, user, cart, onAddDish, onUpdateCartQty, onOpenCart }: Props) {
  const [city, setCity] = useState(user.city || 'Bengaluru')
  const [cuisine, setCuisine] = useState('')
  const [query, setQuery] = useState('')
  const [openOnly, setOpenOnly] = useState(true)
  const [vegOnly, setVegOnly] = useState(user.diet === 'veg' || user.diet === 'jain')
  const [jainOnly, setJainOnly] = useState(user.diet === 'jain')
  const [maxPrice, setMaxPrice] = useState('')
  const [restaurants, setRestaurants] = useState<RestaurantSummary[]>([])
  const [loading, setLoading] = useState(false)
  const [selectedMenu, setSelectedMenu] = useState<MenuResponse | null>(null)
  const [menuLoading, setMenuLoading] = useState(false)
  const [actionMsg, setActionMsg] = useState<{ type: 'ok' | 'err'; text: string } | null>(null)
  const [busyDishIds, setBusyDishIds] = useState<Set<string>>(() => new Set())

  const fetchList = async () => {
    setLoading(true)
    try {
      const data = await api.searchRestaurants(token, {
        city: city || undefined,
        cuisine: cuisine || undefined,
        query: query.trim() || undefined,
        open_only: openOnly ? true : undefined,
        veg_only: vegOnly || undefined,
        jain_only: jainOnly || undefined,
        max_price: maxPrice ? Number(maxPrice) : undefined,
        limit: 40,
      })
      setRestaurants(data)
    } catch {
      setRestaurants([])
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    fetchList()
  }, [city, cuisine, openOnly, vegOnly, jainOnly])

  const openMenu = async (rid: string) => {
    setMenuLoading(true)
    setActionMsg(null)
    try {
      const menu = await api.getMenu(token, rid)
      setSelectedMenu(menu)
    } finally {
      setMenuLoading(false)
    }
  }

  const withDishBusy = async (dishId: string, fn: () => Promise<void>) => {
    setBusyDishIds((prev) => {
      const next = new Set(prev)
      next.add(dishId)
      return next
    })
    try {
      await fn()
    } finally {
      setBusyDishIds((prev) => {
        if (!prev.has(dishId)) return prev
        const next = new Set(prev)
        next.delete(dishId)
        return next
      })
    }
  }

  const handleAdd = async (dish: Dish) => {
    if (!selectedMenu) return
    setActionMsg(null)
    const optimisticAllowed = canOptimisticallyAddDish(cart, dish, selectedMenu.restaurant.is_open)
    const run = async () => {
      try {
        await onAddDish(dish, selectedMenu.restaurant)
      } catch (err) {
        setActionMsg({
          type: 'err',
          text:
            err instanceof ApiError
              ? `[${err.code}] ${err.message}`
              : err instanceof Error
                ? err.message
                : 'Could not add dish.',
        })
      }
    }

    if (optimisticAllowed) {
      // Optimistic add updates UI immediately without disabling subsequent +/- stepper clicks
      await run()
    } else {
      // Guardrail-blocked or cross-restaurant dish: keep direct busy guard against double-submit spam
      await withDishBusy(dish.id, run)
    }
  }

  const handleUpdateQty = async (dish: Dish, itemId: string, nextQty: number) => {
    if (!selectedMenu) return
    setActionMsg(null)
    try {
      await onUpdateCartQty(itemId, nextQty, dish, selectedMenu.restaurant)
    } catch (err) {
      setActionMsg({
        type: 'err',
        text:
          err instanceof ApiError
            ? `[${err.code}] ${err.message}`
            : err instanceof Error
              ? err.message
              : 'Could not update cart quantity.',
      })
    }
  }

  return (
    <div className="relative flex h-full flex-col overflow-hidden">
      <div className="border-b border-stone-200 bg-white px-6 py-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-lg font-extrabold text-stone-900">Discover Restaurants</h1>
            <p className="text-xs text-stone-500">
              Live seeded dataset (120 kitchens, 3,000 dishes) • Simulated Haversine delivery ETAs
            </p>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault()
              fetchList()
            }}
            className="flex items-center gap-2"
          >
            <div className="relative">
              <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-stone-400" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search dish or restaurant…"
                className="w-56 rounded-xl border border-stone-200 py-2 pl-9 pr-3 text-xs focus:border-saffron-500 focus:outline-none"
              />
            </div>
            <button
              type="submit"
              className="rounded-xl bg-saffron-600 px-3.5 py-2 text-xs font-bold text-white hover:bg-saffron-700"
            >
              Search
            </button>
          </form>
        </div>

        <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
          <select
            value={city}
            onChange={(e) => setCity(e.target.value)}
            className="rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 font-medium text-stone-700"
          >
            {CITIES.map((c) => (
              <option key={c} value={c}>
                {c || 'All Cities'}
              </option>
            ))}
          </select>
          <select
            value={cuisine}
            onChange={(e) => setCuisine(e.target.value)}
            className="rounded-lg border border-stone-200 bg-white px-2.5 py-1.5 font-medium text-stone-700"
          >
            {CUISINES.map((c) => (
              <option key={c} value={c}>
                {c || 'All Cuisines'}
              </option>
            ))}
          </select>
          <input
            type="number"
            min={50}
            placeholder="Max price ₹"
            value={maxPrice}
            onChange={(e) => setMaxPrice(e.target.value)}
            onBlur={fetchList}
            className="w-28 rounded-lg border border-stone-200 px-2.5 py-1.5"
          />
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-stone-200 bg-stone-50 px-2.5 py-1.5 font-medium">
            <input type="checkbox" checked={openOnly} onChange={(e) => setOpenOnly(e.target.checked)} />
            Open only
          </label>
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-stone-200 bg-stone-50 px-2.5 py-1.5 font-medium">
            <input type="checkbox" checked={vegOnly} onChange={(e) => setVegOnly(e.target.checked)} />
            Veg
          </label>
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-stone-200 bg-stone-50 px-2.5 py-1.5 font-medium">
            <input type="checkbox" checked={jainOnly} onChange={(e) => setJainOnly(e.target.checked)} />
            Jain
          </label>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-6">
        {loading ? (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="h-36 animate-pulse rounded-2xl bg-stone-200/70" />
            ))}
          </div>
        ) : restaurants.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-stone-300 bg-white p-10 text-center text-sm text-stone-500">
            No restaurants matched your filters. Try widening the city, cuisine, or price range.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            {restaurants.map((r) => (
              <div
                key={r.id}
                onClick={() => openMenu(r.id)}
                className="cursor-pointer rounded-2xl border border-stone-200 bg-white p-4 shadow-sm transition hover:border-saffron-400 hover:shadow-md"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2">
                      <h3 className="text-sm font-extrabold text-stone-900">{r.name}</h3>
                      <span className="font-mono text-[10px] text-stone-400">{r.id}</span>
                    </div>
                    <p className="mt-0.5 text-xs font-medium text-stone-500">
                      {r.cuisine} • {r.city} • {'₹'.repeat(r.price_band)}
                    </p>
                  </div>
                  <div className="flex flex-col items-end gap-1">
                    <span className="inline-flex items-center gap-1 rounded-lg bg-emerald-600 px-2 py-0.5 text-xs font-bold text-white">
                      <Star className="h-3 w-3 fill-white" />
                      {r.rating}
                    </span>
                    <span
                      className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                        r.is_open ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'
                      }`}
                    >
                      {r.is_open ? r.open_hours : 'Closed'}
                    </span>
                  </div>
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-3 text-xs text-stone-600">
                  <span className="inline-flex items-center gap-1">
                    <Clock className="h-3.5 w-3.5 text-saffron-600" />
                    {r.eta.total_minutes} min ({r.eta.distance_km} km)
                  </span>
                  <span>
                    {formatRupees(r.min_dish_price)}–{formatRupees(r.max_dish_price)}
                  </span>
                  <span className="text-emerald-700">{r.veg_dish_count} veg</span>
                  {r.jain_dish_count > 0 && <span className="text-emerald-800">{r.jain_dish_count} Jain</span>}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Menu Modal */}
      {(selectedMenu || menuLoading) && (
        <RestaurantMenuModal
          menu={selectedMenu}
          loading={menuLoading}
          cart={cart}
          actionMsg={actionMsg}
          busyDishIds={busyDishIds}
          onClose={() => setSelectedMenu(null)}
          onAddDish={handleAdd}
          onUpdateDishQty={handleUpdateQty}
          onOpenCart={onOpenCart}
        />
      )}
    </div>
  )
}
